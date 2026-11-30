"""Verify connected VIPER provenance records."""

from __future__ import annotations

from collections.abc import Callable, Hashable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from typing import Generic, Literal, Protocol, TypeVar, runtime_checkable

from . import keys
from ._schema import RelPath
from ._verification.attempt import (
    attempt_snapshot_footprint,
    interrupted_metric_stage,
    verify_attempt_files,
    verify_attempt_journal,
    verify_attempt_stages,
    verify_download_retrieval,
    verify_external_inputs,
    verify_input_application,
    verify_measurement_stage_times,
    verify_producer_binding,
    verify_stage_application,
)
from ._verification.metrics import (
    benchmark_metric_results,
    benchmark_status,
    eval_metric_receipts,
    verify_recomputed_metrics,
)
from ._verification.paths import benchmark_spec_path, resolved_stage_spec_path, run_root
from ._verification.plan import verify_run_plan, verify_run_spec
from ._verification.storage import (
    RecordResolver,
    load_verified_artifact,
    read_attempt_reference,
    read_resolved_file,
    verify_run_attempt_references,
    verify_snapshot_artifact,
)
from .artifact_values import (
    ArtifactPointer,
    ResolvedArtifact,
    ResolvedSingleFileArtifact,
    StageArtifactRef,
    artifact_members,
)
from .benchmark import (
    ArtifactComparisonReceipt,
    BenchmarkMetricResult,
    BenchmarkResult,
    BenchmarkSpec,
)
from .evidence import (
    StorageFetcher,
    VerificationError,
    VerificationPolicy,
    VerifiedArtifact,
    VerifiedBenchmarkResult,
    VerifiedInput,
    VerifiedProducerRun,
    VerifiedRunPlan,
    VerifiedRunResult,
    build_stage_reuse_key,
    interrupted_recomputed_stage,
    verified_input_identity,
)
from .ids import InputName, MetricId, OutputName, StageId
from .inputs import (
    DownloadSourceClosureReceipt,
    DownloadSourceEdge,
    DownloadSourceNode,
    ExternalInputRef,
    FutureInputRef,
    InputRef,
    ResolvedInputRef,
    ResolvedProducerInputRef,
    StoredInputRef,
    VerifiedDownloadSource,
)
from .metrics import (
    Measurement,
    is_recomputed_metric,
)
from .outputs import OutputSpec
from .references import (
    FileIdentity,
    ResolvedBenchmarkResultRef,
    ResolvedFileRef,
    RunResultRef,
    SnapshotFileRef,
    StageResultRef,
    StageResultSnapshotRef,
    storage_file,
)
from .reuse import (
    ReusedMetricEvidence,
    ReusedStageCompletion,
    ReuseInputIdentity,
    StageReuseKey,
    StageReuseReceipt,
)
from .roles import DataRole
from .runs import ResolvedAttemptRef, RunAttempt, RunPlan, RunResult
from .serialization import (
    document_digest,
    load_stage_document,
    load_stage_result_document,
)
from .stages import (
    ComputationApplication,
    ComputationResult,
    DownloadApplication,
    DownloadResult,
    EvalApplication,
    StageApplication,
    StageResult,
    TrainApplication,
)

__all__ = [
    "verify_attempt_future_inputs",
    "verify_benchmark_result",
    "verify_download_source_closure",
    "verify_promoted_artifact",
    "verify_run_result",
    "verify_stage_reuse",
    "verify_stored_input_selections",
    "verify_stored_inputs",
]


_Key = TypeVar("_Key", bound=Hashable)
_Proof = TypeVar("_Proof")


class _ProofWalk(Generic[_Key, _Proof]):
    """Memoize completed recursive proofs, rejecting active dependency cycles."""

    def __init__(self, cycle_error: str) -> None:
        """Give this walk a distinct proof and cycle-detection scope."""
        self.cycle_error = cycle_error
        self.completed: dict[_Key, _Proof] = {}
        self.active: set[Hashable] = set()

    def walk(
        self,
        key: _Key,
        prove: Callable[[], _Proof],
        *,
        cycle_key: Hashable | None = None,
    ) -> _Proof:
        """Evaluate each proof once and cache successful complete results."""
        identity = key if cycle_key is None else cycle_key
        if identity in self.active:
            raise VerificationError(self.cycle_error)
        if key not in self.completed:
            self.active.add(identity)
            try:
                self.completed[key] = prove()
            finally:
                self.active.remove(identity)
        return self.completed[key]


@dataclass(frozen=True)
class _StageContext:
    """Access exact stage records within one selected attempt, on demand."""

    run: RunPlan
    attempt_id: int
    stage: Callable[[StageId], tuple[StageResultRef, StageApplication, StageResult]]


def _roots(
    roots: Sequence[VerifiedDownloadSource],
) -> tuple[VerifiedDownloadSource, ...]:
    """Retain the canonical ordering and uniqueness of Download root evidence."""
    unique = {
        (
            r.run_id,
            r.attempt_id,
            r.stage_id,
            r.input_name,
            r.stage_receipt.resolved_spec.sha256,
        ): r
        for r in roots
    }
    return tuple(unique[key] for key in sorted(unique))


def verify_download_source_closure(
    stage_id: StageId,
    stage: ComputationApplication,
    *,
    run: RunPlan,
    attempt_id: int,
    resolved_inputs: Mapping[InputName, ResolvedInputRef],
    stage_specs: Mapping[StageId, StageApplication],
    completed_stages: Mapping[StageId, StageResultRef],
    completed_results: Mapping[StageId, StageResult],
    policy: VerificationPolicy,
    fetcher: StorageFetcher | None = None,
) -> DownloadSourceClosureReceipt:
    """Prove that every transitive input ends at an immutable Download receipt."""
    return _verify_download_source_closure(
        stage_id,
        stage,
        run=run,
        attempt_id=attempt_id,
        resolved_inputs=resolved_inputs,
        stage_specs=stage_specs,
        completed_stages=completed_stages,
        completed_results=completed_results,
        policy=policy,
        fetcher=fetcher,
        records=RecordResolver(fetcher),
    )


def _verify_download_source_closure(
    stage_id: StageId,
    stage: ComputationApplication,
    *,
    run: RunPlan,
    attempt_id: int,
    resolved_inputs: Mapping[InputName, ResolvedInputRef],
    stage_specs: Mapping[StageId, StageApplication],
    completed_stages: Mapping[StageId, StageResultRef],
    completed_results: Mapping[StageId, StageResult],
    policy: VerificationPolicy,
    fetcher: StorageFetcher | None,
    records: RecordResolver,
) -> DownloadSourceClosureReceipt:
    """Prove that every transitive input ends at an immutable Download receipt."""
    if not stage.inputs:
        raise VerificationError(
            f"stage {stage_id!r} has no inputs to prove download-rooted"
        )
    if set(resolved_inputs) != set(stage.inputs):
        raise VerificationError("download source closure inputs differ from the stage")

    contexts: dict[tuple[RunResultRef, ResolvedAttemptRef], _StageContext] = {}
    proof = _ProofWalk[
        tuple[str, int, StageResultRef, str], tuple[VerifiedDownloadSource, ...]
    ]("download source graph contains a cycle")
    nodes: dict[str, DownloadSourceNode] = {}
    edges: dict[tuple[str, str, str], DownloadSourceEdge] = {}

    def stage_node(
        selected_run: RunPlan,
        selected_attempt: int,
        selected_stage: StageId,
        direction: str,
        name: str,
        receipt: StageResultRef | None = None,
    ) -> str:
        receipt_id = "current" if receipt is None else receipt.resolved_spec.sha256
        node_id = (
            f"run:{selected_run.run_id}/attempt:{selected_attempt}/"
            f"stage:{selected_stage}/receipt:{receipt_id}/{direction}:{name}"
        )
        kind = "stage_input" if direction == "input" else "stage_output"
        nodes[node_id] = DownloadSourceNode(node_id=node_id, kind=kind)
        return node_id

    def reference_node(kind: Literal["pointer", "reuse"], sha256: str) -> str:
        node_id = f"{kind}:{sha256}"
        nodes[node_id] = DownloadSourceNode(node_id=node_id, kind=kind)
        return node_id

    def connect(
        source: str,
        target: str,
        relation: Literal["future", "stored", "selects", "produced_from", "reuse"],
    ) -> None:
        identity = (source, target, relation)
        edges[identity] = DownloadSourceEdge(
            source=source,
            target=target,
            relation=relation,
        )

    def selected_context(
        run_result_ref: RunResultRef,
        selected_stage_id: StageId,
        *,
        attempt_reference: ResolvedAttemptRef | None = None,
    ) -> _StageContext:
        """Resolve only the selected attempt; its stages are loaded on demand."""
        run_result = records.resolve(
            run_result_ref,
            RunResult.model_validate,
            "download source run receipt is invalid",
        )
        selected_run = verify_run_spec(run_result, fetcher=fetcher, records=records)
        if run_result_ref.stored_at.path != f"{run_root(selected_run)}/resolved.yaml":
            raise VerificationError(
                "download source run receipt is outside its canonical path"
            )
        if not policy.permits_source(selected_run.source.repository):
            raise VerificationError("download source run repository is not trusted")
        if (
            attempt_reference is not None
            and attempt_reference not in run_result.attempts
        ):
            raise VerificationError("download source reuse attempt is unavailable")
        candidates = (
            (attempt_reference,)
            if attempt_reference is not None
            else reversed(run_result.attempts)
        )
        for candidate in candidates:
            attempt = read_attempt_reference(
                candidate, selected_run, fetcher=fetcher, records=records
            )
            if (
                attempt_reference is None
                and run_result.successful_attempt_id is not None
                and attempt.attempt_id != run_result.successful_attempt_id
            ):
                continue
            if any(
                ref.stage_id == selected_stage_id for ref in attempt.resolved_stages
            ):
                break
        else:
            raise VerificationError(
                f"download source stage {selected_stage_id!r} not found in run attempts"
            )

        key = (run_result_ref, candidate)
        if key not in contexts:
            planned = {ref.stage_id: ref for ref in selected_run.stages}
            completed = {ref.stage_id: ref for ref in attempt.resolved_stages}
            if (
                tuple(ref.stage_id for ref in attempt.resolved_stages)
                != tuple(planned)[: len(attempt.resolved_stages)]
            ):
                raise VerificationError(
                    "download source attempt stages do not form a plan prefix"
                )

            @cache
            def stage_at(
                stage_id: StageId,
            ) -> tuple[StageResultRef, StageApplication, StageResult]:
                """Load and check a reached result against its frozen application."""
                if stage_id not in planned or stage_id not in completed:
                    raise VerificationError("download source producer is unavailable")
                ref = completed[stage_id]
                if ref.resolved_spec.path != resolved_stage_spec_path(
                    selected_run, stage_id
                ):
                    raise VerificationError(
                        "download source stage receipt is outside its canonical path"
                    )
                application_ref = planned[stage_id].resolve(run_result.spec.stored_at)
                application = records.resolve(
                    application_ref,
                    load_stage_document,
                    "download source stage spec is invalid",
                )
                resolved = records.resolve(
                    ref,
                    load_stage_result_document,
                    "download source stage receipt is invalid",
                )
                verify_stage_application(resolved, application, application_ref)
                return ref, application, resolved

            contexts[key] = _StageContext(selected_run, attempt.attempt_id, stage_at)
        return contexts[key]

    def current_stage(
        stage_id: StageId,
    ) -> tuple[StageResultRef, StageApplication, StageResult]:
        """Select an already available occurrence from the consuming attempt."""
        if (
            stage_id not in completed_stages
            or stage_id not in completed_results
            or stage_id not in stage_specs
        ):
            raise VerificationError("download source producer is unavailable")
        return (
            completed_stages[stage_id],
            stage_specs[stage_id],
            completed_results[stage_id],
        )

    def walk_stage(
        context: _StageContext,
        producer_stage_id: StageId,
        selected_output: str,
    ) -> tuple[VerifiedDownloadSource, ...]:
        reference, spec, result = context.stage(producer_stage_id)
        key = (str(context.run.run_id), context.attempt_id, reference, selected_output)

        def prove() -> tuple[VerifiedDownloadSource, ...]:
            """Establish the Download roots of this selected output."""
            bind_producer(reference, spec, result, selected_output)
            if isinstance(result, DownloadResult):
                if not isinstance(spec, DownloadApplication):
                    raise VerificationError(
                        "download result differs from its application"
                    )
                retrieval = result.retrievals.get(selected_output)
                if retrieval is None or retrieval.request != spec.inputs.get(
                    selected_output
                ):
                    raise VerificationError(
                        "download source retrieval differs from its request"
                    )
                artifact = result.artifacts[selected_output]
                if (
                    not isinstance(artifact, ResolvedSingleFileArtifact)
                    or retrieval.body != artifact.file
                ):
                    raise VerificationError(
                        "download source body differs from its artifact receipt"
                    )
                return (
                    VerifiedDownloadSource(
                        run_id=context.run.run_id,
                        attempt_id=context.attempt_id,
                        stage_id=producer_stage_id,
                        stage_receipt=reference,
                        input_name=selected_output,
                        request=retrieval.request,
                        body=retrieval.body,
                    ),
                )
            if not isinstance(result, ComputationResult) or not isinstance(
                spec, ComputationApplication
            ):
                raise VerificationError("download source producer is not traversable")
            output_node = stage_node(
                context.run,
                context.attempt_id,
                producer_stage_id,
                "output",
                selected_output,
                reference,
            )
            if isinstance(result.completion, ReusedStageCompletion):
                reuse_node = reference_node("reuse", result.completion.receipt.sha256)
                connect(output_node, reuse_node, "reuse")
                receipt = records.resolve(
                    result.completion.receipt,
                    StageReuseReceipt.model_validate,
                    "download source reuse receipt is invalid",
                )
                source = selected_context(
                    receipt.source_run,
                    producer_stage_id,
                    attempt_reference=receipt.source_attempt,
                )
                source_ref, _, source_result = source.stage(producer_stage_id)
                if (
                    receipt.stage_id != producer_stage_id
                    or receipt.source_stage != source_ref
                ):
                    raise VerificationError(
                        "download source reuse receipt selects another stage"
                    )
                if tuple(
                    (f.artifact_name, f.source, f.target) for f in receipt.files
                ) != expected_reused_files(source_result.artifacts, result.artifacts):
                    raise VerificationError(
                        "download source reuse files differ from their source"
                    )
                connect(
                    reuse_node,
                    stage_node(
                        source.run,
                        source.attempt_id,
                        producer_stage_id,
                        "output",
                        selected_output,
                        source_ref,
                    ),
                    "selects",
                )
                return walk_stage(source, producer_stage_id, selected_output)
            if not result.inputs:
                raise VerificationError(
                    "download source internal producer has no transitive inputs"
                )
            roots = []
            for name, declared in spec.inputs.items():
                connect(
                    output_node,
                    stage_node(
                        context.run,
                        context.attempt_id,
                        producer_stage_id,
                        "input",
                        name,
                        reference,
                    ),
                    "produced_from",
                )
                roots.extend(
                    walk_input(
                        context, producer_stage_id, name, declared, result.inputs[name]
                    )
                )
            return _roots(roots)

        return proof.walk(key, prove)

    def walk_input(
        context: _StageContext,
        consumer_stage_id: StageId,
        name: InputName,
        declared: InputRef,
        binding: ResolvedInputRef,
    ) -> tuple[VerifiedDownloadSource, ...]:
        """Follow one verified input edge while retaining its selection evidence."""
        source_node = stage_node(
            context.run, context.attempt_id, consumer_stage_id, "input", name
        )
        if isinstance(declared, ExternalInputRef):
            raise VerificationError(
                f"input {name!r} originates from an external local file"
            )
        verify_input_application(name, declared, binding)
        assert isinstance(binding, ResolvedProducerInputRef)
        if isinstance(declared, FutureInputRef):
            producer_id, output = declared.producer_stage_id, declared.name
            relation: Literal["future", "selects"] = "future"
        else:
            pointer = _read_stored_pointer(
                name, declared, binding, fetcher=fetcher, records=records
            )
            assert binding.pointer is not None
            pointer_node = reference_node("pointer", binding.pointer.sha256)
            connect(source_node, pointer_node, "stored")
            source_node, relation = pointer_node, "selects"
            producer_id, output = (
                pointer.artifact.stage_id,
                pointer.artifact.artifact_name,
            )
            context = selected_context(pointer.run, producer_id)
        ref, spec, result = context.stage(producer_id)
        bind_producer(
            ref,
            spec,
            result,
            output,
            binding=binding,
            expected_data_role=declared.data_role
            if isinstance(declared, StoredInputRef)
            else None,
        )
        connect(
            source_node,
            stage_node(
                context.run, context.attempt_id, producer_id, "output", output, ref
            ),
            relation,
        )
        return walk_stage(context, producer_id, output)

    current = _StageContext(run, attempt_id, current_stage)
    roots_by_input = {
        name: _roots(
            walk_input(current, stage_id, name, declared, resolved_inputs[name])
        )
        for name, declared in stage.inputs.items()
    }
    return DownloadSourceClosureReceipt(
        roots=roots_by_input,
        nodes=tuple(nodes[key] for key in sorted(nodes)),
        edges=tuple(edges[key] for key in sorted(edges)),
    )


def _artifact_relative_path(path: str) -> str:
    """Return the stable portion of an artifact path after its run root."""
    marker = "/artifacts/"
    if marker not in path:
        raise VerificationError("reused artifact file has no artifact path boundary")
    return path.split(marker, 1)[1]


def expected_reused_files(
    source: Mapping[str, ResolvedArtifact],
    target: Mapping[str, ResolvedArtifact],
) -> tuple[tuple[str, SnapshotFileRef, SnapshotFileRef], ...]:
    """Join source and target files by artifact name and relative path."""
    source_files = {
        name: tuple(artifact_members(value).values()) for name, value in source.items()
    }
    target_files = {
        name: tuple(artifact_members(value).values()) for name, value in target.items()
    }
    if set(source_files) != set(target_files):
        raise VerificationError("reused source and target artifacts differ")

    pairs: list[tuple[str, SnapshotFileRef, SnapshotFileRef]] = []
    for artifact_name in sorted(source_files):
        if source[artifact_name].kind != target[artifact_name].kind:
            raise VerificationError("reused source and target artifact kinds differ")
        source_by_path = {
            _artifact_relative_path(str(file.path)): file
            for file in source_files[artifact_name]
        }
        target_by_path = {
            _artifact_relative_path(str(file.path)): file
            for file in target_files[artifact_name]
        }
        if set(source_by_path) != set(target_by_path):
            raise VerificationError("reused source and target file paths differ")
        pairs.extend(
            (artifact_name, source_by_path[path], target_by_path[path])
            for path in sorted(source_by_path)
        )
    return tuple(pairs)


def _metric_references(
    references: Sequence[ResolvedFileRef],
    *,
    stage_id: StageId,
    directory: str,
) -> dict[MetricId, ResolvedFileRef]:
    """Index one stage's measurement or verification references by metric ID."""
    selected: dict[MetricId, ResolvedFileRef] = {}
    prefix = f"/{directory}/{stage_id}."
    suffix = ".jsonl" if directory == "measurements" else ".yaml"
    for reference in references:
        path = str(reference.stored_at.path)
        if prefix not in path or not path.endswith(suffix):
            continue
        metric_id = path.split(prefix, 1)[1].removesuffix(suffix)
        if metric_id in selected:
            raise VerificationError("reused metric evidence is duplicated")
        selected[metric_id] = reference
    return selected


def executed_reuse_metric_evidence(
    source: VerifiedRunResult,
    attempt: RunAttempt,
    stage_id: StageId,
    metric_ids: Sequence[MetricId],
) -> tuple[ReusedMetricEvidence, ...]:
    """Derive verified rows and exact references from one executed occurrence."""
    measurements = _metric_references(
        attempt.measurement_files, stage_id=stage_id, directory="measurements"
    )
    verifications = _metric_references(
        attempt.metric_verification_files,
        stage_id=stage_id,
        directory="metric_verification",
    )
    source_metrics = {
        metric.metric_id: metric for metric in source.plan.experiment.metrics
    }
    if interrupted_recomputed_stage(attempt, stage_id, metric_ids, source_metrics):
        raise VerificationError("interrupted metric stage cannot supply reuse evidence")
    selected = set(metric_ids)
    found: dict[MetricId, ResolvedFileRef] = {}
    for row, reference in zip(
        source.measurements, source.measurement_references, strict=True
    ):
        if (
            row.attempt_id != attempt.attempt_id
            or row.stage_id != stage_id
            or row.metric_id not in selected
        ):
            continue
        if row.run_id != source.plan.run.run_id or reference != measurements.get(
            row.metric_id
        ):
            raise VerificationError("reuse receipt measurement differs")
        found[row.metric_id] = reference
    evidence = []
    for metric_id in metric_ids:
        if metric_id not in found:
            raise VerificationError("reuse receipt metric has no verified measurement")
        metric = source_metrics.get(metric_id)
        if metric is None:
            raise VerificationError("reuse receipt metric is absent from source plan")
        verification = (
            verifications.get(metric_id) if is_recomputed_metric(metric) else None
        )
        if is_recomputed_metric(metric) and verification is None:
            raise VerificationError("reused metric has no verification evidence")
        evidence.append(
            ReusedMetricEvidence(
                metric_id=metric_id,
                measurement=found[metric_id],
                verification=verification,
            )
        )
    return tuple(evidence)


def _rebuilt_reuse_key(
    plan: VerifiedRunPlan,
    stage_id: StageId,
    inputs: Sequence[ReuseInputIdentity],
    lockfile: FileIdentity,
) -> StageReuseKey:
    """Rebuild one stage key from its verified plan values and input files."""
    stage = plan.stages.get(stage_id)
    if not isinstance(stage, ComputationApplication):
        raise VerificationError("stage reuse requires an internal stage")
    metrics = {metric.metric_id: metric for metric in plan.experiment.metrics}
    try:
        return build_stage_reuse_key(
            stage_id=stage_id,
            stage=stage,
            inputs=inputs,
            seed=plan.run.seed,
            env=stage.env or plan.run.env,
            reproducibility=plan.run.reproducibility,
            metrics=metrics,
            lockfile=lockfile,
        )
    except (KeyError, ValueError) as exc:
        raise VerificationError("stage reuse key cannot be rebuilt") from exc


def verify_stage_reuse(
    receipt: StageReuseReceipt,
    *,
    source_reference: RunResultRef,
    source: VerifiedRunResult,
    source_inputs: Sequence[ReuseInputIdentity],
    target_plan: VerifiedRunPlan,
    target_stage: StageResultRef,
    target_result: StageResult,
    target_inputs: Sequence[ReuseInputIdentity],
) -> StageReuseReceipt:
    """Verify one reuse receipt across its source, key, files, and metrics."""
    if receipt.stage_id != target_stage.stage_id:
        raise VerificationError("reuse receipt and target stage IDs differ")
    if receipt.source_run != source_reference:
        raise VerificationError("reuse receipt selects a different source run")
    expected_source_path = f"{run_root(source.plan.run)}/resolved.yaml"
    if source_reference.stored_at.path != expected_source_path:
        raise VerificationError("reuse receipt source run path differs")

    try:
        attempt_index = source.result.attempts.index(receipt.source_attempt)
    except ValueError as exc:
        raise VerificationError("reuse receipt source attempt is absent") from exc
    source_attempt = source.attempts[attempt_index]

    source_stage = next(
        (
            stage
            for stage in source_attempt.resolved_stages
            if stage.stage_id == receipt.stage_id
        ),
        None,
    )
    if source_stage is None or receipt.source_stage != source_stage:
        raise VerificationError("reuse receipt selects a different source stage")
    source_results = source.attempt_stages.get(source_attempt.attempt_id)
    if source_results is None and (
        source_attempt.attempt_id == source.result.successful_attempt_id
    ):
        source_results = source.resolved_stages
    source_result = (
        None if source_results is None else source_results.get(receipt.stage_id)
    )
    if source_result is None:
        raise VerificationError("reused source stage has no verified result")
    source_reuse = source.attempt_reuse.get(source_attempt.attempt_id, {}).get(
        receipt.stage_id
    )
    if not isinstance(source_result, ComputationResult):
        raise VerificationError("reuse source must be a computation result")
    if isinstance(source_result.completion, ReusedStageCompletion):
        if source_reuse is None:
            raise VerificationError("reused source stage has no verified reuse receipt")
        source_key = source_reuse.key
    else:
        source_key = _rebuilt_reuse_key(
            source.plan,
            receipt.stage_id,
            source_inputs,
            source_result.completion.env.lockfile,
        )
    if not isinstance(target_result, ComputationResult) or not isinstance(
        target_result.completion, ReusedStageCompletion
    ):
        raise VerificationError("reuse target must contain a reuse completion")
    target_key = _rebuilt_reuse_key(
        target_plan, receipt.stage_id, target_inputs, target_result.completion.lockfile
    )
    target_spec = target_plan.stages[receipt.stage_id]
    target_application = next(
        item for item in target_plan.run.stages if item.stage_id == receipt.stage_id
    ).resolve(target_plan.reference.stored_at)
    if target_result.application != target_application:
        raise VerificationError("reuse target result differs from its plan")
    if receipt.key != source_key or receipt.key != target_key:
        raise VerificationError("reuse receipt key differs from source or target")

    expected_files = expected_reused_files(
        source_result.artifacts, target_result.artifacts
    )
    received_files = tuple(
        (file.artifact_name, file.source, file.target) for file in receipt.files
    )
    if received_files != expected_files:
        raise VerificationError("reuse receipt file remapping differs")

    expected_metric_ids = tuple(target_spec.metric_ids)
    received_metric_ids = tuple(metric.metric_id for metric in receipt.metrics)
    if received_metric_ids != expected_metric_ids:
        raise VerificationError("reuse receipt metric coverage differs")
    if source_reuse is not None:
        if receipt.metrics != source_reuse.metrics:
            raise VerificationError(
                "reuse receipt metric evidence differs from source reuse"
            )
        return receipt

    expected_metrics = executed_reuse_metric_evidence(
        source, source_attempt, receipt.stage_id, expected_metric_ids
    )
    for received, expected in zip(receipt.metrics, expected_metrics, strict=True):
        if received.measurement != expected.measurement:
            raise VerificationError("reuse receipt measurement differs")
        if received.verification != expected.verification:
            raise VerificationError("reuse receipt metric verification differs")
    return receipt


def _merge_stage_inputs(
    *groups: Mapping[StageId, Mapping[InputName, VerifiedInput]],
) -> dict[StageId, dict[InputName, VerifiedInput]]:
    """Combine independently verified input kinds and reject name collisions."""
    merged: dict[StageId, dict[InputName, VerifiedInput]] = {}
    for group in groups:
        for stage_id, inputs in group.items():
            stage_inputs = merged.setdefault(stage_id, {})
            duplicate = set(stage_inputs) & set(inputs)
            if duplicate:
                raise VerificationError("verified stage input appears more than once")
            stage_inputs.update(inputs)
    return merged


def _input_identities(
    inputs: Mapping[InputName, VerifiedInput],
) -> tuple[ReuseInputIdentity, ...]:
    """Convert verified input bytes into the stable identity used by reuse."""
    return tuple(
        verified_input_identity(input_name, value)
        for input_name, value in sorted(inputs.items())
    )


def _verify_reused_stages(
    *,
    plan: VerifiedRunPlan,
    attempts: tuple[RunAttempt, ...],
    stages: Mapping[int, Mapping[StageId, StageResult]],
    inputs: Mapping[int, Mapping[StageId, Mapping[InputName, VerifiedInput]]],
    session: VerificationSession,
) -> dict[int, dict[StageId, StageReuseReceipt]]:
    """Follow and verify every reuse receipt in every recorded attempt."""
    receipts_by_attempt: dict[int, dict[StageId, StageReuseReceipt]] = {}
    for attempt in attempts:
        attempt_stages = stages.get(attempt.attempt_id, {})
        attempt_inputs = inputs.get(attempt.attempt_id, {})
        receipts: dict[StageId, StageReuseReceipt] = {}
        for stage_reference in attempt.resolved_stages:
            target = attempt_stages[stage_reference.stage_id]
            if not isinstance(target, ComputationResult) or not isinstance(
                target.completion, ReusedStageCompletion
            ):
                continue
            receipt = session.records.resolve(
                target.completion.receipt,
                StageReuseReceipt.model_validate,
                "stage reuse receipt is invalid",
            )
            source = session.verify_run_reference(receipt.source_run)
            source_attempt_id = next(
                (
                    source_attempt.attempt_id
                    for source_attempt, reference in zip(
                        source.attempts,
                        source.result.attempts,
                        strict=True,
                    )
                    if reference == receipt.source_attempt
                ),
                None,
            )
            if source_attempt_id is None:
                raise VerificationError("reuse receipt source attempt is absent")
            verify_stage_reuse(
                receipt,
                source_reference=receipt.source_run,
                source=source,
                source_inputs=_input_identities(
                    source.attempt_inputs.get(source_attempt_id, {}).get(
                        stage_reference.stage_id, {}
                    )
                ),
                target_plan=plan,
                target_stage=stage_reference,
                target_result=target,
                target_inputs=_input_identities(
                    attempt_inputs.get(stage_reference.stage_id, {})
                ),
            )
            receipts[stage_reference.stage_id] = receipt
        receipts_by_attempt[attempt.attempt_id] = receipts
    return receipts_by_attempt


def verify_run_result(
    resolved_run: RunResult,
    *,
    policy: VerificationPolicy,
    fetcher: StorageFetcher | None = None,
) -> VerifiedRunResult:
    """Verify a terminal run from its RunPlan through every completed attempt."""
    return VerificationSession(policy, RecordResolver(fetcher)).verify_run(resolved_run)


def verify_promoted_artifact(
    pointer: ArtifactPointer,
    *,
    policy: VerificationPolicy,
    expected_data_role: DataRole | None = None,
    materialization_path: RelPath | None = None,
    fetcher: StorageFetcher | None = None,
) -> VerifiedArtifact:
    """Follow a promoted artifact pointer through its completed producer run."""
    session = VerificationSession(policy, RecordResolver(fetcher))
    verified_run = session.verify_run_reference(pointer.run)
    return verify_artifact_in_run(
        pointer,
        verified_run=verified_run,
        policy=policy,
        expected_data_role=expected_data_role,
        materialization_path=materialization_path,
        fetcher=fetcher,
        session=session,
    )


def verify_pointer_run(
    pointer: ArtifactPointer,
    *,
    policy: VerificationPolicy,
    fetcher: StorageFetcher | None,
) -> VerifiedRunResult:
    """Load and verify the completed run selected by one artifact pointer."""
    return VerificationSession(policy, RecordResolver(fetcher)).verify_run_reference(
        pointer.run
    )


@runtime_checkable
class _VerifiedProducerCache(Protocol):
    """Reuse producer structure proven earlier in one execution process."""

    def read_verified_producer(
        self,
        reference: RunResultRef,
        policy: VerificationPolicy,
    ) -> VerifiedProducerRun | None:
        """Return cached producer evidence when available."""
        ...

    def remember_verified_producer(
        self,
        reference: RunResultRef,
        policy: VerificationPolicy,
        producer: VerifiedProducerRun,
    ) -> None:
        """Retain producer metadata separately from artifact payload bytes."""
        ...


def _verified_producer_cache(
    fetcher: StorageFetcher | None,
) -> _VerifiedProducerCache | None:
    """Return the cache owner behind a callable storage fetcher."""
    owner = None if fetcher is None else getattr(fetcher, "__self__", fetcher)
    return owner if isinstance(owner, _VerifiedProducerCache) else None


def verify_pointer_producer(
    pointer: ArtifactPointer,
    *,
    policy: VerificationPolicy,
    fetcher: StorageFetcher | None,
) -> VerifiedProducerRun:
    """Verify the selected producer's immutable execution structure."""
    return VerificationSession(policy, RecordResolver(fetcher)).verify_producer(
        pointer.run
    )


class VerificationSession:
    """Own shared records and distinct completed proofs for one verification audit."""

    def __init__(self, policy: VerificationPolicy, records: RecordResolver) -> None:
        """Bind the proof caches to a single retrieval and policy scope."""
        self.policy = policy
        self.records = records
        self.fetcher = records.fetcher
        self.cache = _verified_producer_cache(self.fetcher)
        self.structural_proofs = _ProofWalk[RunResultRef, VerifiedProducerRun](
            "cycle in stored producer relationships"
        )
        self.execution_proofs = _ProofWalk[RunResultRef, VerifiedRunResult](
            "stage reuse sources form a cycle"
        )

        self.benchmark_proofs = _ProofWalk[
            ResolvedBenchmarkResultRef, VerifiedBenchmarkResult
        ]("cycle in benchmark proof dependencies")

    def verify_benchmark(self, result: BenchmarkResult) -> VerifiedBenchmarkResult:
        """Verify the candidate and its independent confirmation in one audit."""
        return verify_benchmark_evidence(
            result,
            self.verify_run_reference(result.run),
            policy=self.policy,
            fetcher=self.fetcher,
            session=self,
        )

    def verify_benchmark_reference(
        self, reference: ResolvedBenchmarkResultRef
    ) -> VerifiedBenchmarkResult:
        """Establish the complete benchmark proof once per exact reference."""
        return self.benchmark_proofs.walk(
            reference,
            lambda: self.verify_benchmark(
                self.records.resolve(
                    reference,
                    BenchmarkResult.model_validate,
                    "artifact pointer benchmark result is invalid",
                )
            ),
            cycle_key=reference.sha256,
        )

    def verify_run(self, run_result: RunResult) -> VerifiedRunResult:
        """Verify a complete run, including the scientific evidence."""
        return _verify_run_result(run_result, session=self)

    def verify_run_reference(self, run_result_ref: RunResultRef) -> VerifiedRunResult:
        """Recursively verify the historical source of a reused computation."""
        return self.execution_proofs.walk(
            run_result_ref,
            lambda: self.verify_run(
                self.records.resolve(
                    run_result_ref,
                    RunResult.model_validate,
                    "artifact pointer or reuse source run is not a valid "
                    "RunResult document",
                )
            ),
            cycle_key=run_result_ref.sha256,
        )

    def verify_producer(self, reference: RunResultRef) -> VerifiedProducerRun:
        """Recursively verify the structural proof required by stored inputs."""
        return self.structural_proofs.walk(
            reference,
            lambda: self._prove_producer(reference),
            cycle_key=reference.sha256,
        )

    def _prove_producer(self, reference: RunResultRef) -> VerifiedProducerRun:
        """Reuse or establish a structural proof under this session's policy."""
        if self.cache is not None:
            cached = self.cache.read_verified_producer(reference, self.policy)
            if cached is not None:
                return cached
        producer = _verify_pointer_producer_structure(reference, session=self)
        if self.cache is not None:
            self.cache.remember_verified_producer(reference, self.policy, producer)
        return producer


def _verify_pointer_producer_structure(
    reference: RunResultRef,
    *,
    session: VerificationSession,
) -> VerifiedProducerRun:
    """Verify producer structure and its stored-input selection metadata."""
    policy, fetcher, records = session.policy, session.fetcher, session.records
    resolved_run = records.resolve(
        reference,
        RunResult.model_validate,
        "artifact pointer run is not a valid RunResult document",
    )
    plan = verify_run_plan(resolved_run, fetcher=fetcher, records=records)
    attempts = verify_run_attempt_references(
        resolved_run,
        plan.run,
        fetcher=fetcher,
        records=records,
    )
    resolved_stages: dict[StageId, StageResult] = {}
    for attempt in attempts:
        verify_attempt_journal(attempt, plan.run, fetcher=fetcher)
        stages = verify_attempt_stages(
            attempt,
            plan.run,
            plan.stages,
            require_complete=attempt.status == "succeeded",
            plan_reference=plan.reference,
            policy=policy,
            fetcher=fetcher,
            verify_payloads=False,
            records=records,
        )

        _verify_producer_inputs(
            stages,
            plan.stages,
            run=plan.run,
            attempt=attempt,
            session=session,
            verify_payloads=False,
        )
        resolved_stages.update(stages)

    if resolved_run.status == "succeeded":
        estimator_stage = resolved_stages.get(plan.run.estimator.stage_id)
        if estimator_stage is None:
            raise VerificationError("successful run has no estimator-producing stage")
        if plan.run.estimator.artifact_name not in estimator_stage.artifacts:
            raise VerificationError("successful run has no selected estimator artifact")

    return VerifiedProducerRun(
        result=resolved_run,
        plan=plan,
        attempts=attempts,
        resolved_stages=resolved_stages,
    )


def _verify_benchmark_plan_pointers(
    plan: VerifiedRunPlan,
    session: VerificationSession,
) -> None:
    """Verify benchmark pointer payloads reachable before their eval executes."""
    policy, fetcher, records = session.policy, session.fetcher, session.records
    if plan.benchmark is None or getattr(fetcher, "read_plan_source", None) is None:
        return
    references = (plan.benchmark.test, *plan.benchmark.splits.values())
    for reference in references:
        pointer = records.resolve(
            reference,
            ArtifactPointer.model_validate,
            "benchmark input pointer is not a valid ArtifactPointer document",
        )
        verify_artifact_in_run(
            pointer,
            verified_run=session.verify_producer(pointer.run),
            policy=policy,
            expected_data_role=None,
            materialization_path=None,
            fetcher=fetcher,
            session=session,
        )


def bind_producer(
    producer: StageResultRef,
    spec: StageApplication,
    result: StageResult,
    name: OutputName,
    *,
    binding: ResolvedProducerInputRef | None = None,
    expected_data_role: DataRole | None = None,
) -> tuple[OutputSpec, ResolvedArtifact]:
    """Join one exact producer occurrence to its declared and realized output."""
    if binding is not None:
        verify_producer_binding(binding, producer, name)
    if name not in spec.outputs.keys() or name not in result.artifacts:
        raise VerificationError("producer selects an undeclared artifact")
    output = spec.outputs[name]
    if expected_data_role is not None and spec.kind == "diagnostic":
        raise VerificationError("diagnostic outputs cannot feed another stage")
    if expected_data_role is not None and output.data_role != expected_data_role:
        raise VerificationError(
            f"selected artifact data_role {str(output.data_role)!r} does not "
            f"match stored input data_role {str(expected_data_role)!r}"
        )
    return output, result.artifacts[name]


def _select_artifact_occurrence(
    pointer: ArtifactPointer,
    verified_run: VerifiedRunResult | VerifiedProducerRun,
    *,
    binding: ResolvedProducerInputRef | None = None,
    expected_data_role: DataRole | None = None,
) -> tuple[RunAttempt, StageResultRef, StageResult, OutputSpec, ResolvedArtifact]:
    """Select the exact producing occurrence from its structural evidence."""
    expected_run_path = f"{run_root(verified_run.plan.run)}/resolved.yaml"
    if pointer.run.stored_at.path != expected_run_path:
        raise VerificationError(
            "artifact pointer run reference is outside the canonical run path"
        )

    if (
        verified_run.plan.run.benchmark_id is not None
        and pointer.artifact == verified_run.plan.run.estimator
        and pointer.benchmark_result is None
    ):
        raise VerificationError(
            "promotion of a benchmarked estimator requires a benchmark result"
        )

    producer_spec = verified_run.resolved_stages.get(pointer.artifact.stage_id)
    if producer_spec is None:
        raise VerificationError("artifact pointer selects an absent producer stage")

    producer_attempt = next(
        attempt
        for attempt in (
            [
                a
                for a in verified_run.attempts
                if a.attempt_id == verified_run.result.successful_attempt_id
            ]
            or reversed(verified_run.attempts)
        )
        if any(
            stage.stage_id == pointer.artifact.stage_id
            for stage in attempt.resolved_stages
        )
    )

    producer_stage = next(
        stage
        for stage in producer_attempt.resolved_stages
        if stage.stage_id == pointer.artifact.stage_id
    )
    declaration, artifact = bind_producer(
        producer_stage,
        verified_run.plan.stages[pointer.artifact.stage_id],
        producer_spec,
        pointer.artifact.artifact_name,
        binding=binding,
        expected_data_role=expected_data_role,
    )
    return producer_attempt, producer_stage, producer_spec, declaration, artifact


def select_artifact_in_run(
    pointer: ArtifactPointer,
    *,
    verified_run: VerifiedRunResult | VerifiedProducerRun,
    policy: VerificationPolicy,
    fetcher: StorageFetcher | None,
    binding: ResolvedProducerInputRef | None = None,
    expected_data_role: DataRole | None = None,
    session: VerificationSession | None = None,
) -> tuple[RunAttempt, StageResultRef, StageResult, OutputSpec, ResolvedArtifact]:
    """Check producer and benchmark selection before opening the artifact."""
    selected = _select_artifact_occurrence(
        pointer, verified_run, binding=binding, expected_data_role=expected_data_role
    )
    if pointer.benchmark_result is not None:
        if session is None:
            session = VerificationSession(policy, RecordResolver(fetcher))
        elif session.policy != policy or session.fetcher is not fetcher:
            raise VerificationError("benchmark verification session scope differs")
        verified_benchmark = session.verify_benchmark_reference(
            pointer.benchmark_result
        )
        benchmark_result = verified_benchmark.result
        expected_result_path = (
            f"{run_root(verified_run.plan.run)}/benchmark.result.yaml"
        )
        if pointer.benchmark_result.stored_at.path != expected_result_path:
            raise VerificationError(
                "artifact pointer benchmark result is outside the canonical run path"
            )
        if benchmark_result.status != "passed":
            raise VerificationError(
                "artifact pointer benchmark result must have passed"
            )
        if (
            benchmark_result.run.sha256 != pointer.run.sha256
            or benchmark_result.run.bytes != pointer.run.bytes
            or verified_benchmark.run.result != verified_run.result
        ):
            raise VerificationError(
                "artifact pointer and benchmark result select different runs"
            )
        if benchmark_result.run != pointer.run:
            copied_run = read_resolved_file(pointer.run, fetcher=fetcher)
            if copied_run != read_resolved_file(benchmark_result.run, fetcher=fetcher):
                raise VerificationError(
                    "artifact pointer and benchmark result select different runs"
                )
        if pointer.artifact != verified_run.plan.run.estimator:
            raise VerificationError("benchmark promotion must select the run estimator")

    return selected


def verify_artifact_in_run(
    pointer: ArtifactPointer,
    *,
    verified_run: VerifiedRunResult | VerifiedProducerRun,
    policy: VerificationPolicy,
    expected_data_role: DataRole | None,
    materialization_path: RelPath | None,
    fetcher: StorageFetcher | None,
    session: VerificationSession | None = None,
) -> VerifiedArtifact:
    """Verify one pointer selection against its already verified producer run."""
    _, artifact = verify_producer_artifact(
        pointer,
        verified_run=verified_run,
        policy=policy,
        expected_data_role=expected_data_role,
        materialization_path=materialization_path,
        fetcher=fetcher,
        session=session,
    )
    return artifact


def verify_producer_artifact(
    pointer: ArtifactPointer,
    *,
    verified_run: VerifiedRunResult | VerifiedProducerRun,
    policy: VerificationPolicy,
    expected_data_role: DataRole | None,
    materialization_path: RelPath | None,
    fetcher: StorageFetcher | None,
    binding: ResolvedProducerInputRef | None = None,
    session: VerificationSession | None = None,
) -> tuple[StageResultRef, VerifiedArtifact]:
    """Verify one selection and return its exact producing occurrence."""
    producer_attempt, producer_stage, producer_spec, declaration, artifact = (
        select_artifact_in_run(
            pointer,
            verified_run=verified_run,
            policy=policy,
            fetcher=fetcher,
            binding=binding,
            expected_data_role=expected_data_role,
            session=session,
        )
    )
    verified_artifact = verify_snapshot_artifact(
        producer_stage,
        artifact,
        data_role=declaration.data_role,
        fetcher=fetcher,
    )
    if isinstance(producer_spec, DownloadResult):
        stage = verified_run.plan.stages[pointer.artifact.stage_id]
        assert isinstance(stage, DownloadApplication)
        verify_download_retrieval(
            producer_attempt,
            verified_run.plan.run,
            producer_spec,
            stage,
            producer_stage.snapshot,
            pointer.artifact.artifact_name,
            body_raw=verified_artifact.files[0].content,
            fetcher=fetcher,
        )
    if materialization_path is not None:
        load_verified_artifact(
            verified_run.plan.run,
            declaration,
            pointer.artifact.artifact_name,
            verified_artifact,
            policy=policy,
            materialization_path=materialization_path,
            fetcher=fetcher,
        )
    return producer_stage, verified_artifact


def verify_stored_input_selections(
    stage_id: StageId,
    stage_spec: ComputationApplication,
    pointers: Mapping[InputName, ArtifactPointer],
) -> None:
    """Verify relationships among stored pointers consumed by one stage."""
    if isinstance(stage_spec, TrainApplication):
        model_input = stage_spec.inputs.get(keys.Train.MODEL)
        state_input = stage_spec.inputs.get(keys.Train.RESUME_STATE)
        if isinstance(model_input, StoredInputRef) and isinstance(
            state_input,
            StoredInputRef,
        ):
            model_pointer = pointers[keys.Train.MODEL]
            state_pointer = pointers[keys.Train.RESUME_STATE]
            if model_pointer.run != state_pointer.run:
                raise VerificationError(
                    f"stored checkpoint inputs of stage {stage_id!r} must select "
                    "one resolved run"
                )
            if model_pointer.artifact.stage_id != state_pointer.artifact.stage_id:
                raise VerificationError(
                    f"stored checkpoint inputs of stage {stage_id!r} must select "
                    "one producer stage"
                )
            if model_pointer.artifact.artifact_name != keys.Train.MODEL:
                raise VerificationError(
                    f"stored checkpoint model input of stage {stage_id!r} must "
                    "select model"
                )
            if state_pointer.artifact.artifact_name != keys.Train.RESUME_STATE:
                raise VerificationError(
                    f"stored checkpoint state input of stage {stage_id!r} must "
                    "select resume_state"
                )

    if isinstance(stage_spec, EvalApplication):
        model_input = stage_spec.inputs[keys.Eval.MODEL]
        if isinstance(model_input, StoredInputRef):
            model_pointer = pointers[keys.Eval.MODEL]
            if model_pointer.artifact.artifact_name != keys.Train.MODEL:
                raise VerificationError(
                    f"stored eval model input of stage {stage_id!r} must select model"
                )


def _read_stored_pointer(
    name: InputName,
    declared: StoredInputRef,
    binding: ResolvedProducerInputRef,
    *,
    fetcher: StorageFetcher | None,
    records: RecordResolver | None = None,
) -> ArtifactPointer:
    """Read the exact pointer authorized by the frozen application."""
    verify_input_application(name, declared, binding)
    assert binding.pointer is not None
    return (records or RecordResolver(fetcher)).resolve(
        binding.pointer,
        ArtifactPointer.model_validate,
        f"stored input {name!r} pointer is not a valid ArtifactPointer document",
    )


def _dependencies(
    stage: ComputationApplication,
    result: ComputationResult,
    *,
    kind: Literal["future", "stored"] | None = None,
) -> Iterator[
    tuple[InputName, FutureInputRef | StoredInputRef, ResolvedProducerInputRef]
]:
    """Enumerate realized producer edges, excluding captured local inputs."""
    for name, declared in stage.inputs.items():
        if isinstance(declared, ExternalInputRef) or (
            kind is not None and declared.kind != kind
        ):
            continue
        binding = result.inputs.get(name)
        if not isinstance(binding, ResolvedProducerInputRef):
            raise VerificationError(
                f"input {name!r} has no resolved producer reference"
            )
        verify_input_application(name, declared, binding)
        yield name, declared, binding


def _verify_producer_inputs(
    resolved_stages: Mapping[StageId, StageResult],
    stage_specs: Mapping[StageId, StageApplication],
    *,
    run: RunPlan | None = None,
    attempt: RunAttempt | None = None,
    fetcher: StorageFetcher | None = None,
    kind: Literal["future", "stored"] | None = None,
    verify_payloads: bool = True,
    session: VerificationSession | None = None,
) -> dict[StageId, dict[InputName, VerifiedInput]]:
    """Verify declared producer edges; retrieve payloads only at the full boundary."""
    positions = (
        {} if run is None else {ref.stage_id: i for i, ref in enumerate(run.stages)}
    )
    completed = (
        {}
        if attempt is None
        else {ref.stage_id: ref for ref in attempt.resolved_stages}
    )
    verified_inputs: dict[StageId, dict[InputName, VerifiedInput]] = {}
    if session is not None:
        fetcher = session.fetcher
    for stage_id, result in resolved_stages.items():
        if not isinstance(result, ComputationResult):
            continue
        stage = stage_specs[stage_id]
        assert isinstance(stage, ComputationApplication)
        inputs: dict[InputName, VerifiedInput] = {}
        pointers: dict[InputName, ArtifactPointer] = {}
        for name, declared, binding in _dependencies(stage, result, kind=kind):
            if isinstance(declared, FutureInputRef):
                producer_id = declared.producer_stage_id
                if (
                    producer_id not in positions
                    or stage_id not in positions
                    or positions[producer_id] >= positions[stage_id]
                ):
                    raise VerificationError(
                        f"future input {name!r} must name an earlier stage"
                    )
                reference = completed.get(producer_id)
                producer = resolved_stages.get(producer_id)
                if reference is None or producer is None:
                    raise VerificationError("future input producer is unavailable")
                output, artifact = bind_producer(
                    reference,
                    stage_specs[producer_id],
                    producer,
                    declared.name,
                    binding=binding,
                )
                if not verify_payloads:
                    continue
                verified = verify_snapshot_artifact(
                    reference, artifact, data_role=output.data_role, fetcher=fetcher
                )
                path = output.path
            else:
                assert session is not None
                pointer = _read_stored_pointer(
                    name, declared, binding, fetcher=fetcher, records=session.records
                )
                pointers[name] = pointer
                source = session.verify_producer(pointer.run)
                if not verify_payloads:
                    _select_artifact_occurrence(
                        pointer,
                        source,
                        binding=binding,
                        expected_data_role=declared.data_role,
                    )
                    continue
                _, verified = verify_producer_artifact(
                    pointer,
                    verified_run=source,
                    policy=session.policy,
                    expected_data_role=declared.data_role,
                    materialization_path=declared.path,
                    fetcher=fetcher,
                    binding=binding,
                    session=session,
                )
                path = declared.path
            inputs[name] = VerifiedInput(
                path=path,
                data_role=verified.data_role,
                artifact=verified.artifact,
                files=verified.files,
                references=verified.references,
            )
        if kind != "future":
            verify_stored_input_selections(stage_id, stage, pointers)
        if inputs:
            verified_inputs[stage_id] = inputs
    return verified_inputs


def verify_stored_inputs(
    resolved_stages: Mapping[StageId, StageResult],
    stage_specs: Mapping[StageId, StageApplication],
    *,
    policy: VerificationPolicy,
    fetcher: StorageFetcher | None = None,
) -> dict[StageId, dict[InputName, VerifiedInput]]:
    """Verify the stored subset of the canonical producer input relationships."""
    return _verify_producer_inputs(
        resolved_stages,
        stage_specs,
        session=VerificationSession(policy, RecordResolver(fetcher)),
        kind="stored",
    )


def verify_attempt_future_inputs(
    attempt: RunAttempt,
    run: RunPlan,
    resolved_stages: Mapping[StageId, StageResult],
    stage_specs: Mapping[StageId, StageApplication],
    *,
    fetcher: StorageFetcher | None = None,
) -> dict[StageId, dict[InputName, VerifiedInput]]:
    """Verify the same-attempt subset of the canonical producer relationships."""
    return _verify_producer_inputs(
        resolved_stages,
        stage_specs,
        run=run,
        attempt=attempt,
        fetcher=fetcher,
        kind="future",
    )


def verify_benchmark_result(
    result: BenchmarkResult,
    *,
    policy: VerificationPolicy,
    fetcher: StorageFetcher | None = None,
) -> VerifiedBenchmarkResult:
    """Verify benchmark parity and metric criteria across two executions."""
    return VerificationSession(policy, RecordResolver(fetcher)).verify_benchmark(result)


def benchmark_artifact_comparisons(
    verified_run: VerifiedRunResult,
    selected_attempt: RunAttempt,
    confirmation: RunAttempt,
    confirmation_stages: Mapping[StageId, StageResult],
    eval_stage_id: StageId,
) -> tuple[ArtifactComparisonReceipt, ...]:
    """Derive model and prediction comparisons from distinct attempt evidence."""
    selectors = (
        verified_run.plan.run.estimator,
        StageArtifactRef(stage_id=eval_stage_id, artifact_name=keys.Eval.PREDICTIONS),
    )
    selected_refs = {
        stage.stage_id: stage for stage in selected_attempt.resolved_stages
    }
    confirmation_refs = {
        stage.stage_id: stage for stage in confirmation.resolved_stages
    }
    receipts = []
    for selector in selectors:
        candidate_digest = document_digest(
            verified_run.resolved_stages[selector.stage_id].artifacts[
                selector.artifact_name
            ]
        )
        confirmation_digest = document_digest(
            confirmation_stages[selector.stage_id].artifacts[selector.artifact_name]
        )
        receipts.append(
            ArtifactComparisonReceipt(
                artifact=selector,
                candidate_stage=selected_refs[selector.stage_id],
                confirmation_stage=confirmation_refs[selector.stage_id],
                candidate_digest=candidate_digest,
                confirmation_digest=confirmation_digest,
                passed=candidate_digest == confirmation_digest,
            )
        )
    return tuple(receipts)


def benchmark_comparisons(
    benchmark: BenchmarkSpec,
    candidate: VerifiedRunResult,
    confirmation: RunAttempt,
    confirmation_stages: Mapping[StageId, StageResult],
    *,
    session: VerificationSession,
) -> tuple[tuple[ArtifactComparisonReceipt, ...], tuple[BenchmarkMetricResult, ...]]:
    """Build comparison receipts from independently checked occurrences."""
    selected = next(
        (
            attempt
            for attempt in candidate.attempts
            if attempt.attempt_id == candidate.result.successful_attempt_id
        ),
        None,
    )
    if selected is None:
        raise VerificationError("benchmark requires a successful candidate")
    eval_ids = [
        stage_id
        for stage_id, stage in candidate.plan.stages.items()
        if isinstance(stage, EvalApplication)
    ]
    if len(eval_ids) != 1:
        raise VerificationError("benchmark requires one eval stage")
    eval_id = eval_ids[0]
    artifacts = benchmark_artifact_comparisons(
        candidate, selected, confirmation, confirmation_stages, eval_id
    )
    candidate_metrics = eval_metric_receipts(
        selected,
        eval_id,
        reused=candidate.reuse.get(eval_id),
        fetcher=session.fetcher,
        records=session.records,
    )
    confirmation_metrics = eval_metric_receipts(
        confirmation,
        eval_id,
        reused=None,
        fetcher=session.fetcher,
        records=session.records,
    )
    return artifacts, benchmark_metric_results(
        benchmark, candidate_metrics, confirmation_metrics
    )


def _verify_benchmark_fixed_inputs(
    candidate: VerifiedRunResult,
    confirmation_stages: Mapping[StageId, StageResult],
    confirmation_inputs: Mapping[StageId, Mapping[InputName, VerifiedInput]],
) -> None:
    """Compare verified fixed input values and exact stored producer occurrences."""
    for stage_id, stage in candidate.plan.stages.items():
        if not isinstance(stage, ComputationApplication):
            continue
        original = candidate.resolved_stages[stage_id]
        replay = confirmation_stages[stage_id]
        assert isinstance(original, ComputationResult)
        assert isinstance(replay, ComputationResult)
        for name, declared in stage.inputs.items():
            if isinstance(declared, FutureInputRef) and not isinstance(
                candidate.plan.stages[declared.producer_stage_id], DownloadApplication
            ):
                continue
            if isinstance(declared, StoredInputRef) and (
                original.inputs[name] != replay.inputs[name]
            ):
                raise VerificationError(
                    f"benchmark fixed input {stage_id}.{name} "
                    "producer occurrence differs"
                )
            if verified_input_identity(
                name, candidate.inputs[stage_id][name]
            ) != verified_input_identity(name, confirmation_inputs[stage_id][name]):
                raise VerificationError(
                    f"benchmark fixed input {stage_id}.{name} content differs"
                )


def verify_benchmark_evidence(
    result: BenchmarkResult,
    verified_run: VerifiedRunResult,
    *,
    policy: VerificationPolicy,
    fetcher: StorageFetcher | None,
    verified_confirmation: tuple[RunAttempt, dict[StageId, StageResult]] | None = None,
    session: VerificationSession | None = None,
) -> VerifiedBenchmarkResult:
    """Check assembled evidence using records verified in this invocation.

    The caller binds result.run to verified_run and uses the same policy and
    fetcher for both prior checks. Optional confirmation stages must belong to
    the supplied attempt. Independently supplied results enter through
    verify_benchmark_result(), which begins a fresh verification session.
    """
    if session is None:
        session = VerificationSession(policy, RecordResolver(fetcher))
    elif session.policy != policy or session.fetcher is not fetcher:
        raise VerificationError("benchmark verification session scope differs")
    resolved_run = verified_run.result
    if resolved_run.status != "succeeded":
        raise VerificationError("benchmark requires a successful candidate")
    benchmark = session.records.resolve(
        result.benchmark,
        BenchmarkSpec.model_validate,
        "benchmark result does not reference a valid BenchmarkSpec",
    )

    if result.completed_at < resolved_run.completed_at:
        raise VerificationError(
            "benchmark result cannot precede the selected run completion"
        )

    expected_run_location = f"{run_root(verified_run.plan.run)}/resolved.yaml"
    if result.run.stored_at.path != expected_run_location:
        raise VerificationError(
            "benchmark result run reference is outside the canonical run path"
        )

    expected_benchmark_location = storage_file(
        resolved_run.spec.stored_at,
        benchmark_spec_path(benchmark.benchmark_id),
    )
    if result.benchmark.stored_at != expected_benchmark_location:
        raise VerificationError(
            "benchmark result reference does not match the immutable run plan"
        )

    if verified_run.plan.benchmark != benchmark:
        raise VerificationError(
            "benchmark result and run plan select different benchmark specs"
        )

    confirmation = read_attempt_reference(
        result.confirmation,
        verified_run.plan.run,
        fetcher=fetcher,
        records=session.records,
    )
    if confirmation.status != "succeeded":
        raise VerificationError("benchmark confirmation attempt must succeed")
    if confirmation.purpose != "benchmark_confirmation":
        raise VerificationError("benchmark confirmation has the wrong purpose")
    if result.completed_at < confirmation.completed_at:
        raise VerificationError(
            "benchmark result cannot precede confirmation completion"
        )

    original_attempt_ids = {attempt.attempt_id for attempt in verified_run.attempts}
    if confirmation.attempt_id in original_attempt_ids:
        raise VerificationError("benchmark confirmation must use a new attempt ID")
    if confirmation.attempt_id <= max(original_attempt_ids):
        raise VerificationError(
            "benchmark confirmation attempt ID must follow the candidate history"
        )

    confirmation_snapshots, confirmation_files = attempt_snapshot_footprint(
        confirmation
    )
    for attempt in verified_run.attempts:
        original_snapshots, original_files = attempt_snapshot_footprint(attempt)
        if original_snapshots & confirmation_snapshots:
            raise VerificationError(
                "benchmark confirmation must use new stage-result snapshots"
            )
        if original_files & confirmation_files:
            raise VerificationError(
                "benchmark confirmation must use a new measurement and log snapshot"
            )
        if (
            original_snapshots & confirmation_files
            or original_files & confirmation_snapshots
        ):
            raise VerificationError(
                "benchmark candidate and confirmation cross-category snapshots "
                "must be distinct"
            )
    if confirmation_snapshots & confirmation_files:
        raise VerificationError(
            "benchmark confirmation stage-result and attempt-file snapshots "
            "must be distinct"
        )

    confirmation_stages = None
    if verified_confirmation is not None:
        checked_attempt, confirmation_stages = verified_confirmation
        if checked_attempt != confirmation:
            raise VerificationError("verified confirmation differs from its reference")
    confirmation_stages, confirmation_inputs, confirmation_measurements = (
        _verify_attempt_evidence(
            confirmation,
            verified_run.plan,
            session=session,
            verified_stages=confirmation_stages,
        )
    )

    _verify_benchmark_fixed_inputs(
        verified_run, confirmation_stages, confirmation_inputs
    )
    artifacts, expected_metrics = benchmark_comparisons(
        benchmark, verified_run, confirmation, confirmation_stages, session=session
    )
    expected_artifacts = {
        (receipt.artifact.stage_id, receipt.artifact.artifact_name): receipt
        for receipt in artifacts
    }
    received_artifacts = {
        (receipt.artifact.stage_id, receipt.artifact.artifact_name): receipt
        for receipt in result.artifacts
    }
    if set(received_artifacts) != set(expected_artifacts):
        raise VerificationError(
            "benchmark.artifacts: result must compare model and predictions"
        )
    for artifact_key, expected in expected_artifacts.items():
        if received_artifacts[artifact_key] != expected:
            raise VerificationError(
                "benchmark.artifacts: artifact comparison receipt differs"
            )

    received_metrics = {receipt.metric_id: receipt for receipt in result.metrics}
    if set(received_metrics) != set(benchmark.metric_ids):
        raise VerificationError(
            "benchmark.metrics: result metric IDs differ from the benchmark"
        )
    for expected in expected_metrics:
        received = received_metrics[expected.metric_id]
        if received.criterion != expected.criterion:
            raise VerificationError(
                "benchmark.metrics: metric criterion result differs"
            )
        if received != expected:
            raise VerificationError("benchmark.metrics: metric result differs")
    expected_status = benchmark_status(benchmark, result.artifacts, expected_metrics)
    if result.status != expected_status:
        raise VerificationError(
            "benchmark result status does not match parity and metric checks"
        )

    return VerifiedBenchmarkResult(
        result=result,
        run=verified_run,
        confirmation=confirmation,
        confirmation_stages=confirmation_stages,
        confirmation_measurements=confirmation_measurements,
    )


def _verify_attempt_evidence(
    attempt: RunAttempt,
    plan: VerifiedRunPlan,
    *,
    session: VerificationSession,
    verified_stages: dict[StageId, StageResult] | None = None,
    measurement_references: list[ResolvedFileRef] | None = None,
) -> tuple[
    dict[StageId, StageResult],
    dict[StageId, dict[InputName, VerifiedInput]],
    tuple[Measurement, ...],
]:
    """Apply the same evidence obligations to candidate and confirmation attempts."""
    policy, fetcher, records = session.policy, session.fetcher, session.records
    complete = attempt.status == "succeeded"
    journal = verify_attempt_journal(attempt, plan.run, fetcher=fetcher)
    if verified_stages is None:
        verified_stages = verify_attempt_stages(
            attempt,
            plan.run,
            plan.stages,
            require_complete=complete,
            plan_reference=plan.reference,
            policy=policy,
            fetcher=fetcher,
            records=records,
        )
    if attempt.purpose == "benchmark_confirmation" and any(
        isinstance(stage, ComputationResult)
        and isinstance(stage.completion, ReusedStageCompletion)
        for stage in verified_stages.values()
    ):
        raise VerificationError(
            "benchmark confirmation must execute every computation independently"
        )
    producer_inputs = _verify_producer_inputs(
        verified_stages,
        plan.stages,
        run=plan.run,
        attempt=attempt,
        session=session,
    )
    external_inputs: dict[StageId, dict[InputName, VerifiedInput]] = {}
    stage_references = {item.stage_id: item for item in attempt.resolved_stages}
    for stage_id, resolved_stage in verified_stages.items():
        if not isinstance(resolved_stage, ComputationResult):
            continue
        stage = plan.stages[stage_id]
        assert isinstance(stage, ComputationApplication)
        verified_external = verify_external_inputs(
            attempt,
            plan.run,
            stage_id,
            resolved_stage,
            stage,
            stage_references[stage_id].snapshot,
            fetcher=fetcher,
        )
        if verified_external:
            external_inputs[stage_id] = verified_external
    current_inputs = _merge_stage_inputs(producer_inputs, external_inputs)
    if plan.benchmark is not None:
        for stage_id, resolved in verified_stages.items():
            if not isinstance(plan.stages[stage_id], EvalApplication):
                continue
            assert isinstance(resolved, ComputationResult)
            for name, reference in (
                (keys.Eval.TEST, plan.benchmark.test),
                *plan.benchmark.splits.items(),
            ):
                binding = resolved.inputs[name]
                if (
                    not isinstance(binding, ResolvedProducerInputRef)
                    or binding.pointer != reference
                ):
                    raise VerificationError(
                        f"benchmark eval input {name!r} pointer identity differs"
                    )
    for stage_id, resolved_stage in verified_stages.items():
        stage = plan.stages[stage_id]
        if (
            not isinstance(resolved_stage, ComputationResult)
            or not isinstance(stage, ComputationApplication)
            or stage.input_roots != "download"
        ):
            continue
        rebuilt_closure = _verify_download_source_closure(
            stage_id,
            stage,
            run=plan.run,
            attempt_id=attempt.attempt_id,
            resolved_inputs=resolved_stage.inputs,
            stage_specs=plan.stages,
            completed_stages=stage_references,
            completed_results=verified_stages,
            policy=policy,
            fetcher=fetcher,
            records=records,
        )
        if rebuilt_closure != resolved_stage.download_source_closure:
            raise VerificationError(
                f"stage {stage_id!r} download source closure receipt differs"
            )
    attempt_measurements = verify_attempt_files(
        attempt,
        plan.run,
        plan.experiment,
        plan.stages,
        resolved_stages=verified_stages,
        fetcher=fetcher,
        measurement_references=measurement_references,
    )
    verify_measurement_stage_times(
        verified_stages,
        attempt_measurements,
        plan.experiment,
    )
    verify_recomputed_metrics(
        attempt,
        plan,
        verified_stages,
        attempt_measurements,
        current_inputs,
        policy=policy,
        fetcher=fetcher,
        records=records,
        interrupted_stage=interrupted_metric_stage(attempt, journal),
    )
    return verified_stages, current_inputs, attempt_measurements


def _verify_run_result(
    run_result: RunResult,
    *,
    session: VerificationSession,
) -> VerifiedRunResult:
    """Verify one run while retaining the reuse chain already visited."""
    fetcher, records = session.fetcher, session.records
    plan = verify_run_plan(run_result, fetcher=fetcher, records=records)
    _verify_benchmark_plan_pointers(plan, session)
    attempts = verify_run_attempt_references(
        run_result,
        plan.run,
        fetcher=fetcher,
        records=records,
    )
    all_measurements: list[Measurement] = []
    measurement_references: list[ResolvedFileRef] = []
    successful_stages: dict[StageId, StageResult] = {}
    successful_inputs: dict[StageId, dict[InputName, VerifiedInput]] = {}
    attempt_stages: dict[int, dict[StageId, StageResult]] = {}
    all_attempt_inputs: dict[int, dict[StageId, dict[InputName, VerifiedInput]]] = {}
    stage_result_snapshots: set[StageResultSnapshotRef] = set()
    attempt_file_snapshots: set[StageResultSnapshotRef] = set()

    for attempt in attempts:
        current_stage_result_snapshots, current_attempt_file_snapshots = (
            attempt_snapshot_footprint(attempt)
        )
        if stage_result_snapshots & current_stage_result_snapshots:
            raise VerificationError(
                "run attempts must use distinct stage-result snapshots"
            )
        stage_result_snapshots.update(current_stage_result_snapshots)

        if attempt_file_snapshots & current_attempt_file_snapshots:
            raise VerificationError(
                "run attempts must use distinct measurement and log snapshots"
            )
        attempt_file_snapshots.update(current_attempt_file_snapshots)

    if stage_result_snapshots & attempt_file_snapshots:
        raise VerificationError(
            "stage-result and attempt-file snapshots must be distinct"
        )

    for attempt in attempts:
        verified_stages, current_inputs, attempt_measurements = (
            _verify_attempt_evidence(
                attempt,
                plan,
                session=session,
                measurement_references=measurement_references,
            )
        )
        attempt_stages[attempt.attempt_id] = verified_stages
        all_attempt_inputs[attempt.attempt_id] = current_inputs
        all_measurements.extend(attempt_measurements)
        if attempt.attempt_id == run_result.successful_attempt_id:
            successful_stages = verified_stages
            successful_inputs = current_inputs

    if run_result.status == "succeeded":
        estimator_stage = successful_stages.get(plan.run.estimator.stage_id)
        if estimator_stage is None:
            raise VerificationError("successful run has no estimator-producing stage")
        if plan.run.estimator.artifact_name not in estimator_stage.artifacts:
            raise VerificationError("successful run has no selected estimator artifact")

    attempt_reuse = _verify_reused_stages(
        plan=plan,
        attempts=attempts,
        stages=attempt_stages,
        inputs=all_attempt_inputs,
        session=session,
    )
    reuse = (
        attempt_reuse.get(run_result.successful_attempt_id, {})
        if run_result.successful_attempt_id is not None
        else {}
    )

    return VerifiedRunResult(
        result=run_result,
        plan=plan,
        attempts=attempts,
        resolved_stages=successful_stages,
        measurements=tuple(all_measurements),
        measurement_references=tuple(measurement_references),
        inputs=successful_inputs,
        reuse=reuse,
        attempt_stages=attempt_stages,
        attempt_inputs=all_attempt_inputs,
        attempt_reuse=attempt_reuse,
    )
