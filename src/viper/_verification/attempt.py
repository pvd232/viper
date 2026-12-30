"""Check what ran during an experiment attempt and the files it produced."""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Generator, Mapping
from contextlib import ExitStack, closing, contextmanager
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from typing import Protocol

from .._measurement import (
    citations,
    metric_evidence,
    metric_evidence_path,
    metric_snapshot,
)
from .._metric_call import SpecificationObservation
from .._storage_registry import StorageRegistryError
from ..artifact_values import (
    ResolvedSingleFileArtifact,
    StageArtifactRef,
    artifact_members,
)
from ..evidence import (
    StorageFetcher,
    VerificationError,
    VerificationPolicy,
    VerifiedArtifact,
)
from ..experiments import ExperimentSpec
from ..http import (
    HttpRetrievalError,
    validate_request_policy,
)
from ..ids import InputName, MetricId, OutputName, StageId
from ..inputs import (
    ExternalInputRef,
    InputRef,
    ResolvedExternalInputRef,
    ResolvedInputRef,
    ResolvedProducerInputRef,
)
from ..journal import JournalEntry, parse_journal_bytes
from ..metrics import (
    MetricSpec,
    RecordedMetric,
    is_recomputed_metric,
    recorded_id,
    stage_recording,
)
from ..ontology import ArtifactRef, PublicationError, Records
from ..references import (
    PlanFile,
    ResolvedFileRef,
    StageResultRef,
    StageResultSnapshotRef,
    StoredFile,
    is_local_file,
    mismatch,
    same_git_repository,
)
from ..reuse import ExecutedStageCompletion, ReusedStageCompletion
from ..runs import RunAttempt, RunPlan
from ..runtime import (
    EnvSpec,
    ExecutionContext,
    ResolvedEnv,
    RuntimeSpec,
    validate_execution_environment,
)
from ..serialization import (
    load_stage_result_document,
    semantic_document_digest,
    unique_json_object,
)
from ..stages import (
    ComputationApplication,
    ComputationResult,
    DownloadApplication,
    DownloadResult,
    EvalApplication,
    StageApplication,
    StageFileAccessReceipt,
    StageInvocationReceipt,
    StageResult,
)
from ..storage import (
    ArtifactStore,
    LocalStoreError,
    local_artifact_store,
    snapshot_file,
)
from ..workspace import (
    captured_input_snapshot_path,
    stage_context_binding,
)
from . import storage
from .paths import (
    resolved_stage_spec_path,
    run_root,
    stage_invocation_path,
)
from .runtime import verify_process_startup


def _verify_effective_env(
    stage_id: StageId,
    requested: EnvSpec,
    resolved: ResolvedEnv,
    context: ExecutionContext,
    reproducibility: RuntimeSpec | None = None,
) -> None:
    """Check that the actual execution environment matches the requested settings."""
    realized = resolved.model_dump()
    realized["lockfile"] = resolved.lockfile.stored_at.model_dump()
    for field, value in requested.model_dump().items():
        if realized.get(field) != value:
            scope = "gce" if field in {"provisioning", "machine_type"} else "env"
            label = "python" if field == "python_env" else field
            raise VerificationError(
                f"{scope}.{label}: stage {stage_id!r} realized another {label}"
            )
    try:
        validate_execution_environment(requested, context, reproducibility)
    except ValueError as exc:
        raise VerificationError(f"stage {stage_id!r} {exc}") from exc


def _verify_declared_file_access(
    *,
    stage_id: StageId,
    access: StageFileAccessReceipt | None,
    input_paths: tuple[Path, ...],
    output_paths: tuple[Path, ...],
    measurement_paths: tuple[Path, ...],
) -> None:
    """Match recorded file-open events to the stage's frozen path declarations."""
    if access is None:
        raise VerificationError(
            f"stage {stage_id!r} omitted declared file-access evidence"
        )
    read_paths = tuple(Path(path) for path in access.reads)
    write_paths = tuple(Path(path) for path in access.writes)
    allowed_reads = (*input_paths, *output_paths)
    if any(
        not any(path == root or root in path.parents for root in allowed_reads)
        for path in read_paths
    ):
        raise VerificationError(f"stage {stage_id!r} recorded an undeclared file read")
    allowed_writes = (*output_paths, *measurement_paths)
    if any(
        not any(path == root or root in path.parents for root in allowed_writes)
        for path in write_paths
    ):
        raise VerificationError(f"stage {stage_id!r} recorded an undeclared file write")
    if any(
        not any(path == root or root in path.parents for path in read_paths)
        for root in input_paths
    ):
        raise VerificationError(
            f"stage {stage_id!r} did not open every declared input for reading"
        )


def _verify_invocations(
    attempt: RunAttempt,
    run: RunPlan,
    stage_specs: Mapping[StageId, StageApplication],
    resolved_stages: Mapping[StageId, StageResult],
    *,
    records: storage.RecordResolver,
) -> None:
    """Bind completed and interrupted invocations through one receipt path."""
    expected: dict[StageId, ComputationResult | None] = {
        stage_id: result
        for stage_id, result in resolved_stages.items()
        if isinstance(result, ComputationResult)
        and isinstance(result.completion, ExecutedStageCompletion)
    }
    required = len(expected)
    if len(resolved_stages) < len(run.stages):
        active_stage = run.stages[len(resolved_stages)].stage_id
        if isinstance(stage_specs[active_stage], ComputationApplication):
            expected[active_stage] = None
    if len(attempt.invocations) < required:
        raise VerificationError(
            "executed workspace stage omitted its invocation receipt"
        )
    if len(attempt.invocations) > len(expected):
        raise VerificationError("attempt contains more invocations than planned stages")

    for (stage_id, result), reference in zip(expected.items(), attempt.invocations):
        stage = stage_specs[stage_id]
        assert isinstance(stage, ComputationApplication)
        if reference.stored_at.path != stage_invocation_path(
            run, attempt.attempt_id, stage_id
        ):
            raise VerificationError(
                f"stage {stage_id!r} invocation receipt is outside its canonical path"
            )
        receipt = records.resolve(
            reference,
            StageInvocationReceipt.model_validate,
            f"stage {stage_id!r} invocation receipt is invalid",
        )
        binding = stage_context_binding(
            run, attempt.attempt_id, stage_id, stage, stage_specs
        )
        if receipt.implementation != stage.implementation:
            raise VerificationError(
                f"stage {stage_id!r} invocation used a different implementation"
            )
        if receipt.context != binding:
            raise VerificationError(
                f"stage {stage_id!r} invocation context differs from the plan"
            )
        if receipt.context_digest != semantic_document_digest(binding):
            raise VerificationError(
                f"stage {stage_id!r} invocation context digest differs"
            )
        outcomes = (
            {"succeeded"}
            if result is not None
            else (
                {"succeeded", "failed"}
                if attempt.status == "failed"
                else {attempt.status}
            )
        )
        if receipt.outcome not in outcomes:
            raise VerificationError(
                f"stage {stage_id!r} invocation outcome differs from its completion"
            )
        completed_at = attempt.completed_at if result is None else result.completed_at
        if (
            receipt.started_at < attempt.started_at
            or receipt.completed_at > completed_at
        ):
            raise VerificationError(
                f"stage {stage_id!r} invocation timing falls outside its completion"
            )
        if result is None:
            continue
        completion = result.completion
        assert isinstance(completion, ExecutedStageCompletion)
        if completion.invocation != reference:
            raise VerificationError(
                f"stage {stage_id!r} invocation reference differs from its attempt"
            )
        source = completion.source.stored_at
        if (
            not same_git_repository(source.repository, run.source.repository)
            or source.commit != run.source.commit
        ):
            raise VerificationError(
                f"stage {stage_id!r} source does not match the run source snapshot"
            )
        verify_process_startup(
            stage_id,
            run.seed,
            run.reproducibility,
            (stage.env or run.env).compute,
            completion.startup,
        )
        if stage.file_access == "declared":
            _verify_declared_file_access(
                stage_id=stage_id,
                access=receipt.file_access,
                input_paths=tuple(Path(path) for path in binding.inputs.values()),
                output_paths=tuple(Path(path) for path in binding.outputs.values()),
                measurement_paths=tuple(
                    Path(
                        f"{run_root(run)}/attempts/{attempt.attempt_id}/measurements/{stage_id}.{metric_id}.jsonl"
                    )
                    for metric_id in stage.metric_ids
                ),
            )


def verify_download_retrieval(
    attempt: RunAttempt,
    resolved: DownloadResult,
    stage: DownloadApplication,
    input_name: InputName,
    *,
    fetcher: StorageFetcher | None,
) -> None:
    """Check HTTP policy and executable evidence after artifact verification."""
    retrieval = resolved.retrievals[input_name]
    try:
        validate_request_policy(retrieval.request, stage.policy)
        validate_request_policy(
            retrieval.request,
            stage.policy,
            redirect_url=retrieval.response.response_url,
        )
    except HttpRetrievalError as exc:
        raise VerificationError(
            f"HTTP retrieval {input_name!r} violates its frozen policy"
        ) from exc
    if retrieval.response.status not in stage.policy.accepted_statuses:
        raise VerificationError(
            f"HTTP retrieval {input_name!r} has an unaccepted status"
        )
    if retrieval.body.bytes > stage.policy.max_body_bytes:
        raise VerificationError(
            f"HTTP retrieval {input_name!r} exceeds its frozen limit"
        )
    if retrieval.started_at < attempt.started_at:
        raise VerificationError(
            f"HTTP retrieval {input_name!r} timing falls outside its stage"
        )

    http = retrieval.http
    bundle_reader = getattr(fetcher, "read_external_executable", None)
    if bundle_reader is not None:
        for executable, path in zip(
            http.spec.executables, http.executable_paths, strict=True
        ):
            executable_raw = bundle_reader(executable, path)
            if mismatch(executable_raw, executable.bytes, executable.sha256):
                raise VerificationError(
                    f"HTTP retrieval {input_name!r} executable identity differs"
                )


def verify_download_identities(
    established: dict[StageId, DownloadResult],
    current: Mapping[StageId, StageResult],
) -> None:
    """Enforce the first sealed download identity across attempts of one plan."""
    for stage_id, result in current.items():
        if not isinstance(result, DownloadResult):
            continue
        previous = established.setdefault(stage_id, result)
        if previous.artifacts != result.artifacts:
            raise VerificationError(
                f"download stage {stage_id!r} differs from sealed acquisition"
            )


def verify_input_application(
    name: InputName, declared: InputRef, resolved: ResolvedInputRef
) -> None:
    """Check the binding form and pinned selection metadata."""
    if isinstance(declared, ExternalInputRef):
        if not isinstance(resolved, ResolvedExternalInputRef):
            raise VerificationError(
                f"resolved input {name!r} kind must match the stage spec input"
            )
        return
    if not isinstance(resolved, ResolvedProducerInputRef):
        raise VerificationError(
            f"resolved input {name!r} kind must match the stage spec input"
        )
    if isinstance(declared, StageArtifactRef):
        if resolved.pointer is not None:
            raise VerificationError(
                f"future input {name!r} cannot retain a stored pointer"
            )
        if resolved.name != declared.artifact_name:
            raise VerificationError(
                f"future input {name!r} selects a different producer output"
            )
        return
    pointer = resolved.pointer
    if pointer is None or declared.pointer.stored_at != pointer.stored_at:
        raise VerificationError(
            f"resolved input {name!r} pointer location must match "
            "the stage spec pointer location"
        )
    if pointer != declared.pointer:
        raise VerificationError(
            f"resolved input {name!r} pointer identity differs from the stage spec"
        )


def verify_producer_binding(
    binding: ResolvedProducerInputRef, producer: StageResultRef, name: OutputName
) -> None:
    """Require the exact producing occurrence and selected output."""
    if binding.producer != producer:
        raise VerificationError(
            "resolved input does not identify the completed producer stage"
        )
    if binding.name != name:
        raise VerificationError("resolved input selects a different producer output")


def verify_stage_application(
    result: StageResult, stage: StageApplication, application: ResolvedFileRef
) -> None:
    """Check that a stage result matches its specification and declared outputs."""
    if result.application != application:
        raise VerificationError("resolved stage application differs from its plan")
    if result.kind != stage.kind:
        raise VerificationError("resolved stage kind differs from its specification")
    if set(result.artifacts) != set(stage.outputs.keys()):
        raise VerificationError(
            "resolved artifact names must match declared output names"
        )

    for name, resolved_artifact in result.artifacts.items():
        declared_artifact = stage.outputs[name]

        if resolved_artifact.kind != declared_artifact.kind:
            raise VerificationError(
                f"resolved artifact {name!r} kind must match its declaration"
            )

        if resolved_artifact.relative_path != declared_artifact.relative_path:
            raise VerificationError(
                f"resolved artifact {name!r} path must match its declaration"
            )
        for relative, member in artifact_members(resolved_artifact).items():
            expected = (
                declared_artifact.path
                if relative is None
                else f"{declared_artifact.path}/{relative}"
            )
            if member.path != expected:
                raise VerificationError(
                    f"resolved artifact {name!r} member path must match its declaration"
                )

    if isinstance(result, DownloadResult) and isinstance(stage, DownloadApplication):
        if set(result.retrievals) != set(stage.inputs):
            raise VerificationError(
                "resolved retrieval names must match download inputs"
            )
        for name, retrieval in result.retrievals.items():
            if retrieval.request != stage.inputs[name]:
                raise VerificationError(
                    "resolved retrieval request differs from download input"
                )
            if retrieval.http.spec != stage.http:
                raise VerificationError(
                    "resolved HTTP implementation differs from stage spec"
                )
        return

    if not isinstance(result, ComputationResult) or not isinstance(
        stage, ComputationApplication
    ):
        raise VerificationError("result kind does not match its application")
    if isinstance(result.completion, ExecutedStageCompletion) and (
        result.completion.source.stored_at.path != stage.implementation.path
    ):
        raise VerificationError(
            "resolved source entrypoint must match the stage implementation path"
        )
    if set(result.inputs) != set(stage.inputs):
        raise VerificationError(
            "resolved input names must match the stage spec input names"
        )
    for name, resolved in result.inputs.items():
        verify_input_application(name, stage.inputs[name], resolved)
    if stage.input_roots == "download" and result.download_source_closure is None:
        raise VerificationError("download-rooted stage omitted its closure receipt")
    if stage.input_roots != "download" and result.download_source_closure is not None:
        raise VerificationError(
            "unrestricted stage cannot retain a download closure receipt"
        )


def verify_attempt_stages(
    attempt: RunAttempt,
    run: RunPlan,
    stage_specs: Mapping[StageId, StageApplication],
    *,
    require_complete: bool,
    plan_reference: PlanFile,
    policy: VerificationPolicy,
    fetcher: StorageFetcher | None = None,
    verify_payloads: bool = True,
    records: storage.RecordResolver | None = None,
) -> dict[StageId, StageResult]:
    """Check completed stages in plan order and optionally verify their output files.

    A caller using one saved output can verify the execution records first,
    then retrieve only the selected output file or bundle.
    """
    expected_stage_ids = tuple(stage.stage_id for stage in run.stages)
    resolved_stage_ids = tuple(stage.stage_id for stage in attempt.resolved_stages)
    if resolved_stage_ids != expected_stage_ids[: len(resolved_stage_ids)]:
        raise VerificationError(
            "attempt resolved stages must form an ordered run-stage prefix"
        )
    if require_complete and resolved_stage_ids != expected_stage_ids:
        raise VerificationError("successful attempt must contain every run stage")
    if set(stage_specs) != set(expected_stage_ids):
        raise VerificationError("loaded stage specs do not match the run stage plan")

    verified_stages: dict[StageId, StageResult] = {}
    completed_refs: dict[StageId, StageResultRef] = {}
    records = records or storage.RecordResolver(fetcher)
    for stage_index, reference in enumerate(attempt.resolved_stages):
        stage_id = reference.stage_id
        if reference.resolved_spec.path != resolved_stage_spec_path(run, stage_id):
            raise VerificationError(
                f"stage {stage_id!r} resolved spec is outside its canonical run path"
            )
        result = records.resolve(
            reference,
            load_stage_result_document,
            f"stage {stage_id!r} file is not a valid resolved stage spec",
        )
        stage = stage_specs[stage_id]
        verify_stage_application(
            result, stage, run.stages[stage_index].resolve(plan_reference.stored_at)
        )
        if isinstance(stage, ComputationApplication):
            assert isinstance(result, ComputationResult)
            for name, declared in stage.inputs.items():
                if isinstance(declared, StageArtifactRef):
                    binding = result.inputs[name]
                    assert isinstance(binding, ResolvedProducerInputRef)
                    producer = completed_refs.get(declared.stage_id)
                    if producer is None:
                        raise VerificationError(
                            "future input producer must name an earlier completed stage"
                        )
                    verify_producer_binding(binding, producer, declared.artifact_name)
            if (
                result.completion.kind == "reused"
                and attempt.purpose == "benchmark_confirmation"
            ):
                raise VerificationError(
                    "benchmark confirmation must execute every computation "
                    "independently"
                )
        if not (attempt.started_at < result.completed_at <= attempt.completed_at):
            raise VerificationError(
                f"stage {stage_id!r} completion time falls outside "
                "its containing attempt"
            )

        if isinstance(result, ComputationResult) and result.completion.kind == "reused":
            lockfile = result.completion.lockfile
            if lockfile.stored_at != (stage.env or run.env).lockfile:
                raise VerificationError("reuse target lockfile differs from the plan")
            storage.read_resolved_file(lockfile, fetcher=fetcher)
        else:
            execution = result
            if isinstance(result, ComputationResult):
                execution = result.completion
                assert isinstance(execution, ExecutedStageCompletion)
                storage.read_resolved_file(execution.source, fetcher=fetcher)
            assert isinstance(execution, (DownloadResult, ExecutedStageCompletion))
            storage.read_resolved_file(execution.env.lockfile, fetcher=fetcher)
            _verify_effective_env(
                stage_id,
                stage.env or run.env,
                execution.env,
                execution.execution_context,
                run.reproducibility,
            )
        verified_stages[stage_id] = result
        completed_refs[stage_id] = reference

    _verify_invocations(attempt, run, stage_specs, verified_stages, records=records)
    if verify_payloads:
        for reference in attempt.resolved_stages:
            result = verified_stages[reference.stage_id]
            stage = stage_specs[reference.stage_id]
            for artifact_name, artifact in result.artifacts.items():
                declaration = stage.outputs[artifact_name]
                if isinstance(result, DownloadResult):
                    assert isinstance(stage, DownloadApplication)
                    verify_download_retrieval(
                        attempt,
                        result,
                        stage,
                        artifact_name,
                        fetcher=fetcher,
                    )
                verified_artifact = storage.verify_snapshot_artifact(
                    reference.snapshot,
                    artifact,
                    data_role=declaration.data_role,
                    fetcher=fetcher,
                )
                storage.load_verified_artifact(
                    run,
                    declaration,
                    artifact_name,
                    verified_artifact,
                    policy=policy,
                    fetcher=fetcher,
                )
    return verified_stages


def verify_attempt_journal(
    attempt: RunAttempt,
    run: RunPlan,
    *,
    fetcher: StorageFetcher | None = None,
) -> tuple[JournalEntry, ...]:
    """Verify one terminal attempt journal and return its ordered entries."""
    expected_path = f"{run_root(run)}/attempts/{attempt.attempt_id}/journal.jsonl"
    if attempt.journal.stored_at.path != expected_path:
        raise VerificationError("attempt journal path is not canonical")
    try:
        entries = parse_journal_bytes(
            storage.read_resolved_file(attempt.journal, fetcher=fetcher)
        )
    except ValueError as exc:
        raise VerificationError("attempt journal is invalid") from exc
    if not entries or entries[-1].state != "terminal":
        raise VerificationError("published attempt journal is not terminal")
    return entries


def interrupted_metric_stage(
    attempt: RunAttempt, entries: tuple[JournalEntry, ...]
) -> StageId | None:
    """Identify a published active stage interrupted before the next transition."""
    failure = attempt.failure
    if (
        failure is None
        or failure.stage_id is None
        or not attempt.resolved_stages
        or len(entries) < 2
        or entries[-2].state != "publishing_stage"
        or entries[-2].details.get("stage_id") != failure.stage_id
        or entries[-1].recorded_at != failure.occurred_at
        or entries[-1].details.get("stage_id") != failure.stage_id
        or attempt.resolved_stages[-1].stage_id != failure.stage_id
    ):
        return None
    return failure.stage_id


@contextmanager
def stage_metric_records(
    refs: tuple[ArtifactRef, ...],
    location: StoredFile,
    fetcher: StorageFetcher | None,
) -> Generator[Records]:
    """Verify one sealed stream before retaining its original owners locally."""
    root = getattr(fetcher, "repository_root", None)
    store = getattr(fetcher, "store", None)
    if store is None:
        store = (
            local_artifact_store(location)
            if root is None and is_local_file(location)
            else ArtifactStore(root)
        )
    path = metric_evidence_path(location.path)
    inventory = getattr(fetcher, "snapshot_files", store.snapshot_files)
    members = inventory(location.snapshot)
    member = next((item for item in members if item.path == path), None)
    if member is None:
        raise VerificationError("missing stage metric evidence in attempt snapshot")

    # A warm registry can supply the exact sealed bytes without another transfer.
    with ExitStack() as stack:
        try:
            current = stack.enter_context(store.transaction())
            candidate = metric_evidence(current, refs)
        except (StorageRegistryError, PublicationError, sqlite3.OperationalError):
            # A new workspace may have only the storage inventory so far.
            pass
        else:
            if snapshot_file(path, candidate) == member:
                yield current
                return

    raw = storage.read_snapshot_file(location.snapshot, member, fetcher=fetcher)
    with closing(sqlite3.connect(":memory:")) as db:
        recovered = metric_snapshot(db, raw)
        if metric_evidence(recovered, refs) != raw:
            raise PublicationError("different metric evidence or publication order")
        # The caller checks every occurrence against the original stream. Any
        # exception here discards the scratch database without publishing it.
        yield recovered
        with store.transaction(write=True) as destination:
            destination.retain(db)


def _verify_measurement_stream(
    stream: tuple[RecordedMetric, ...],
    metric: MetricSpec,
    location: StoredFile,
    fetcher: StorageFetcher | None,
) -> None:
    """Authenticate each recorded occurrence in its original file order."""
    if is_recomputed_metric(metric):
        # Independent file computations have a separate production/replay receipt.
        if len(stream) != 1 or stage_recording(stream[0]) is not None:
            raise VerificationError("expected one independent metric measurement")
        return
    if stage_recording(stream[0]) is None:
        raise VerificationError("missing stage metric receipt")
    try:
        refs = citations(stream, metric)
        # Bundle verification must never fall through to the ambient registry.
        reader = getattr(fetcher, "metric_records", None)
        source = (
            reader(refs, location)
            if reader is not None
            else stage_metric_records(refs, location, fetcher)
        )
        with source as records:
            citations(stream, metric, records)
    except VerificationError:
        raise
    except PublicationError as exc:
        raise VerificationError(f"invalid stage metric occurrence: {exc}") from exc
    except (StorageRegistryError, LocalStoreError, OSError, ValueError) as exc:
        raise VerificationError("stage metric registry unavailable or invalid") from exc


def require_stage_measurements(
    stage_id: StageId,
    stage: StageApplication,
    counts: Mapping[MetricId, int],
) -> None:
    """Require a completed measurement for each declared stream, exactly one at eval."""
    for metric_id, count in counts.items():
        if isinstance(stage, EvalApplication) and count != 1:
            raise VerificationError(
                f"evaluation stage {stage_id!r} must record exactly one measurement "
                f"for metric {metric_id!r}"
            )
        if count < 1:
            raise VerificationError(
                f"stage {stage_id!r} must record at least one measurement "
                f"for metric {metric_id!r}"
            )


def _verify_stage_dependencies(
    rows: list[RecordedMetric],
    links: frozenset[tuple[StageId, StageId]] = frozenset(),
) -> None:
    """Require one feasible ordering of the sealed streams and cited results."""
    parents = {}
    positions = {}
    for row in rows:
        entry = stage_recording(row)
        if entry is None or not isinstance(entry.observation, SpecificationObservation):
            continue
        if entry.ref.digest in parents:
            raise VerificationError("repeated stage result citation")
        stream = (
            row.producer.run_id,
            row.producer.attempt_id,
            row.producer.stage_id,
            entry.metric_id,
        )
        if (stream, entry.position) in positions:
            raise VerificationError("repeated stage stream position")
        positions[stream, entry.position] = entry.ref.digest
        parents[entry.ref.digest] = (
            stream,
            entry.position,
            entry.observation.dependencies,
        )
    # Each verified stream is dense. Add its adjacent pairs only to the
    # schedule, keeping these constraints out of scientific lineage.
    graph: TopologicalSorter[str] = TopologicalSorter()
    for digest, (stream, position, dependencies) in parents.items():
        arguments: set[str] = set()
        sources: set[str] = set()
        if position:
            predecessor = positions.get((stream, position - 1))
            if predecessor is None:
                raise VerificationError("missing stage stream predecessor")
            sources.add(predecessor)
        for argument, parent, field in dependencies:
            if not argument or not field or argument in arguments:
                raise VerificationError("invalid or repeated stage dependency argument")
            arguments.add(argument)
            previous = parents.get(parent)
            if (
                previous is None
                or previous[0][:2] != stream[:2]
                or (
                    previous[0][2] != stream[2]
                    and (previous[0][2], stream[2]) not in links
                )
            ):
                raise VerificationError("missing or detached stage dependency")
            # Separate arguments may select different fields of one parent.
            sources.add(parent)
        graph.add(digest, *sources)
    try:
        graph.prepare()
    except CycleError as exc:
        raise VerificationError("cyclic stage result dependencies") from exc


def _read_measurements(
    reference: ResolvedFileRef,
    attempt: RunAttempt,
    run: RunPlan,
    stage_specs: Mapping[StageId, StageApplication],
    completed_stage_ids: set[StageId],
    root: str,
    fetcher: StorageFetcher | None,
) -> tuple[StoredFile, tuple[RecordedMetric, ...]]:
    """Read one immutable stream and match every row to its attempt and stage."""
    if not isinstance(reference.stored_at, StoredFile):
        raise VerificationError("measurement files must use immutable artifact storage")
    measurement_root = f"{root}/attempts/{attempt.attempt_id}/measurements"
    if not reference.stored_at.path.startswith(f"{measurement_root}/"):
        raise VerificationError("measurement file is outside the canonical run path")

    raw = storage.read_resolved_file(reference, fetcher=fetcher)
    try:
        lines = raw.decode("utf-8").splitlines()
    except UnicodeDecodeError as exc:
        raise VerificationError("measurement file is not valid UTF-8") from exc

    stream: list[RecordedMetric] = []
    for line in lines:
        if not line.strip():
            continue
        try:
            measurement = RecordedMetric.model_validate(
                json.loads(line, object_pairs_hook=unique_json_object)
            )
        except ValueError as exc:
            raise VerificationError(
                "measurement file contains an invalid RecordedMetric row"
            ) from exc

        if measurement.producer.run_id != run.run_id:
            raise VerificationError("measurement run ID does not match the run")
        if measurement.producer.attempt_id != attempt.attempt_id:
            raise VerificationError(
                "measurement attempt ID does not match its containing attempt"
            )
        if measurement.producer.stage_id not in completed_stage_ids:
            raise VerificationError(
                "measurement stage is absent from its containing attempt"
            )
        stage_spec = stage_specs[measurement.producer.stage_id]
        metric_id = recorded_id(measurement)
        if metric_id not in stage_spec.metric_ids:
            raise VerificationError("measurement metric is absent from its stage spec")
        expected_path = (
            f"{measurement_root}/{measurement.producer.stage_id}.{metric_id}.jsonl"
        )
        if reference.stored_at.path != expected_path:
            raise VerificationError(
                "measurement file path does not match its stage and metric"
            )
        if not (
            attempt.started_at
            <= measurement.producer.measured_at
            <= attempt.completed_at
        ):
            raise VerificationError(
                "measurement timestamp falls outside its containing attempt"
            )
        stream.append(measurement)

    if not stream:
        raise VerificationError("empty measurement file")
    return reference.stored_at, tuple(stream)


def _stage_links(
    planned_stage_ids: tuple[StageId, ...],
    permitted_log_stage_ids: set[StageId],
    stage_specs: Mapping[StageId, StageApplication],
    completed_stage_ids: set[StageId],
    resolved_stages: Mapping[StageId, StageResult],
) -> frozenset[tuple[StageId, StageId]]:
    """Derive permitted metric dependencies from the frozen stage prefix."""
    # Rebuild permissions from the frozen plan and completed prefix. Never
    # take a claim about the producing stage from a consumer's evidence.
    earlier: set[StageId] = set()
    links = set()
    for child in planned_stage_ids:
        # A failed attempt may include the final worker's partial stream.
        if child not in permitted_log_stage_ids:
            break
        application = stage_specs[child]
        if not isinstance(application, ComputationApplication):
            continue
        links.update(
            (source.stage_id, child)
            for source in application.inputs.values()
            if isinstance(source, StageArtifactRef) and source.stage_id in earlier
        )
        if child in completed_stage_ids and not isinstance(
            getattr(resolved_stages.get(child), "completion", None),
            ReusedStageCompletion,
        ):
            earlier.add(child)
    return frozenset(links)


def _verify_completeness(
    attempt: RunAttempt,
    stage_specs: Mapping[StageId, StageApplication],
    resolved_stages: Mapping[StageId, StageResult],
    metrics: Mapping[MetricId, MetricSpec],
    counts: Mapping[tuple[StageId, MetricId], int],
) -> None:
    """Require the declared measurements of every completed non-reused stage."""
    # Completed stages can supply reuse evidence even when a later stage failed.
    # Reuse receipts and independent recomputation have their own verifiers.
    for completed in attempt.resolved_stages:
        stage_id = completed.stage_id
        stage_spec = stage_specs[stage_id]
        if isinstance(
            getattr(resolved_stages.get(stage_id), "completion", None),
            ReusedStageCompletion,
        ):
            continue
        required = {}
        for metric_id in stage_spec.metric_ids:
            metric = metrics.get(metric_id)
            if metric is None:
                raise VerificationError("stage metric has no definition")
            if is_recomputed_metric(metric) and not (
                isinstance(stage_spec, EvalApplication)
                and attempt.status == "succeeded"
            ):
                continue
            required[metric_id] = counts.get((stage_id, metric_id), 0)
        require_stage_measurements(stage_id, stage_spec, required)


def _verify_logs(
    attempt: RunAttempt,
    root: str,
    permitted_log_stage_ids: set[StageId],
    fetcher: StorageFetcher | None,
) -> None:
    """Authenticate log contents and require their canonical attempt paths."""
    for reference in attempt.log_files:
        if not isinstance(reference.stored_at, StoredFile):
            raise VerificationError("log files must use immutable artifact storage")
        log_pattern = re.compile(
            rf"^{re.escape(root)}/attempts/{attempt.attempt_id}/logs/"
            r"([a-z][a-z0-9_]*)\.(stdout|stderr)\.log$"
        )
        match = log_pattern.fullmatch(reference.stored_at.path)
        if match is None or match.group(1) not in permitted_log_stage_ids:
            raise VerificationError(
                "log file path does not match its attempt and stage"
            )
        storage.read_resolved_file(reference, fetcher=fetcher)


def verify_attempt_files(
    attempt: RunAttempt,
    run: RunPlan,
    stage_specs: Mapping[StageId, StageApplication],
    *,
    resolved_stages: Mapping[StageId, StageResult],
    metric_specs: tuple[MetricSpec, ...],
    fetcher: StorageFetcher | None = None,
    measurement_references: list[ResolvedFileRef] | None = None,
) -> tuple[RecordedMetric, ...]:
    """Verify an attempt's measurements and logs against their file identities."""
    completed_stage_ids = {stage.stage_id for stage in attempt.resolved_stages}
    planned_stage_ids = tuple(stage.stage_id for stage in run.stages)
    permitted_log_stage_ids = set(completed_stage_ids)
    if attempt.status != "succeeded" and len(completed_stage_ids) < len(
        planned_stage_ids
    ):
        permitted_log_stage_ids.add(planned_stage_ids[len(completed_stage_ids)])
    measurements: list[RecordedMetric] = []
    counts: dict[tuple[StageId, MetricId], int] = {}
    metrics = {metric.metric_id: metric for metric in metric_specs}
    root = run_root(run)
    for reference in attempt.measurement_files:
        location, stream = _read_measurements(
            reference, attempt, run, stage_specs, completed_stage_ids, root, fetcher
        )
        metric = metrics.get(recorded_id(stream[0]))
        if metric is None:
            raise VerificationError("measurement metric has no definition")
        stage_id = stream[0].producer.stage_id
        if isinstance(
            getattr(resolved_stages.get(stage_id), "completion", None),
            ReusedStageCompletion,
        ):
            raise VerificationError("reused stage cannot record fresh measurements")
        key = (stage_id, metric.metric_id)
        if key in counts:
            raise VerificationError("duplicate stage measurement stream")
        _verify_measurement_stream(stream, metric, location, fetcher)
        counts[key] = len(stream)
        measurements.extend(stream)
        # Keep a source per row, only after authenticating the complete stream.
        if measurement_references is not None:
            measurement_references.extend([reference] * len(stream))

    _verify_stage_dependencies(
        measurements,
        _stage_links(
            planned_stage_ids,
            permitted_log_stage_ids,
            stage_specs,
            completed_stage_ids,
            resolved_stages,
        ),
    )

    _verify_completeness(attempt, stage_specs, resolved_stages, metrics, counts)

    _verify_logs(attempt, root, permitted_log_stage_ids, fetcher)
    return tuple(measurements)


def verify_measurement_stage_times(
    resolved_stages: Mapping[StageId, StageResult],
    measurements: tuple[RecordedMetric, ...],
    experiment: ExperimentSpec,
) -> None:
    """Place stage-recorded and recomputed measurements correctly in time."""
    metrics = {metric.metric_id: metric for metric in experiment.metrics}
    for measurement in measurements:
        resolved_stage = resolved_stages.get(measurement.producer.stage_id)
        if resolved_stage is None:
            raise VerificationError("measurement stage has no resolved stage result")
        metric = metrics[recorded_id(measurement)]
        if (
            not is_recomputed_metric(metric)
            and measurement.producer.measured_at > resolved_stage.completed_at
        ):
            raise VerificationError(
                "stage-recorded measurement follows its named stage completion"
            )
        if (
            is_recomputed_metric(metric)
            and measurement.producer.measured_at < resolved_stage.completed_at
        ):
            raise VerificationError(
                "recomputed measurement timestamp precedes stage completion"
            )


class _StageSnapshot(Protocol):
    """Identify the stage and snapshot that hold its captured inputs."""

    @property
    def stage_id(self) -> StageId:
        """Identify the stage in the captured input path."""
        ...

    @property
    def snapshot(self) -> StageResultSnapshotRef:
        """Locate the files captured by that stage."""
        ...


def verify_external_inputs(
    stage_ref: _StageSnapshot,
    *,
    declared_inputs: Mapping[InputName, InputRef],
    resolved_inputs: Mapping[InputName, ResolvedInputRef],
    fetcher: StorageFetcher | None,
) -> dict[InputName, VerifiedArtifact]:
    """Verify and return each local input captured by one completed stage."""
    verified: dict[InputName, VerifiedArtifact] = {}
    for input_name, resolved_input in resolved_inputs.items():
        if not isinstance(resolved_input, ResolvedExternalInputRef):
            continue
        planned_input = declared_inputs[input_name]
        if not isinstance(planned_input, ExternalInputRef):
            raise VerificationError(
                "input.local.identity: resolved input differs from its plan"
            )
        if (
            resolved_input.source != planned_input.source
            or resolved_input.data_role != planned_input.data_role
        ):
            raise VerificationError(
                "input.local.identity: resolved input provenance differs"
            )
        expected_path = captured_input_snapshot_path(
            stage_id=stage_ref.stage_id,
            input_name=input_name,
            source_path=planned_input.source,
        )
        if resolved_input.file.path != expected_path:
            raise VerificationError("input.local.identity: path differs")
        # Retain a verified path when available. Several stages can read the
        # same large source without keeping its full payload in memory per stage.
        try:
            verified[input_name] = storage.verify_snapshot_artifact(
                stage_ref.snapshot,
                ResolvedSingleFileArtifact(
                    relative_path=planned_input.source,
                    file=resolved_input.file,
                ),
                data_role=planned_input.data_role,
                fetcher=fetcher,
            )
        except VerificationError as exc:
            raise VerificationError(
                f"input.local.identity: captured input {input_name!r} differs"
            ) from exc
    return verified
