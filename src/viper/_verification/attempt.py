"""Verify stage execution and durable evidence for one run attempt."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import cast

import yaml

from .._config.validation import ConfigValidationError, verify_config_type_bytes
from .._schema import RelPath, repo_file_paths_overlap
from ..artifacts import ResolvedSingleFileArtifact
from ..evidence import (
    StorageFetcher,
    VerificationError,
    VerificationPolicy,
    VerifiedInput,
    VerifiedSnapshotFile,
)
from ..experiments import ExperimentSpec
from ..http import (
    HttpRetrievalError,
    WorkspaceHttpImplementationSpec,
    validate_request_policy,
)
from ..ids import InputName, OutputName, StageId
from ..inputs import (
    ExternalInputRef,
    FutureInputRef,
    InputRef,
    ResolvedExternalInputRef,
    ResolvedInputRef,
    ResolvedProducerInputRef,
    pointer_location_matches,
)
from ..journal import parse_journal_bytes
from ..metrics import Measurement, is_recomputed_metric
from ..references import (
    GcsFileRef,
    GitFileRef,
    HuggingFaceFileRef,
    LocalFileRef,
    ResolvedArtifactPointerRef,
    ResolvedFileRef,
    ResolvedStageInvocationRef,
    RunPlanRef,
    StageResultRef,
    StageResultSnapshotRef,
    resolve_snapshot_file_ref,
)
from ..reuse import ExecutedStageCompletion, ReusedStageCompletion
from ..runs import RunAttempt, RunPlan
from ..runtime import (
    ComputeBackendContext,
    ComputeSpec,
    CPUBackendContext,
    CUDABackendContext,
    EnvSpec,
    ExecutionContext,
    GCEEnvSpec,
    GCEHostContext,
    LocalHostContext,
    ResolvedEnv,
    ResolvedGCEEnv,
    process_environment,
)
from ..serialization import (
    document_digest,
    load_stage_result_document,
    parse_yaml_bytes,
    semantic_document_digest,
)
from ..stages import (
    ComputationApplication,
    ComputationApplicationUnion,
    ComputationResult,
    DownloadApplication,
    DownloadResult,
    EvalApplication,
    StageApplication,
    StageContextBinding,
    StageFileAccessReceipt,
    StageInvocationReceipt,
    StageResult,
)
from ..workspace import (
    captured_input_path,
    captured_input_snapshot_path,
    stored_input_path,
)
from . import storage
from .paths import (
    resolved_stage_spec_path,
    run_root,
    stage_invocation_path,
)
from .runtime import verify_runtime_controls


def unique_json_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Construct one JSON object while rejecting duplicate field names."""
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key!r}")
        result[key] = value
    return result


def _logical_input_paths(
    run: RunPlan,
    attempt_id: int,
    stage_id: StageId,
    stage: StageApplication,
    stage_specs: Mapping[StageId, StageApplication],
) -> dict[InputName, RelPath]:
    """Reconstruct the repository-relative input paths delivered to one stage."""
    if not isinstance(stage, ComputationApplication):
        return {}
    paths: dict[InputName, RelPath] = {}
    for name, reference in stage.inputs.items():
        if isinstance(reference, FutureInputRef):
            producer = stage_specs[reference.producer_stage_id]
            paths[name] = producer.outputs[reference.name].path
        elif isinstance(reference, ExternalInputRef):
            paths[name] = captured_input_path(
                run_id=run.run_id,
                attempt_id=attempt_id,
                stage_id=stage_id,
                input_name=name,
                source_path=reference.source.path,
            )
        else:
            paths[name] = stored_input_path(
                run_id=run.run_id,
                attempt_id=attempt_id,
                stage_id=stage_id,
                input_name=name,
                declared_path=reference.path,
            )

    return paths


def _verify_effective_env(
    stage_id: StageId,
    requested: EnvSpec,
    resolved: ResolvedEnv,
    context: ExecutionContext,
) -> None:
    """Join the frozen env to its resolved and observed evidence."""
    if resolved.kind != requested.kind:
        raise VerificationError(
            f"env.kind: stage {stage_id!r} realized another host kind"
        )
    if resolved.compute != requested.compute:
        raise VerificationError(
            f"env.compute: stage {stage_id!r} realized another compute request"
        )
    if resolved.lockfile.stored_at != requested.lockfile:
        raise VerificationError(
            f"env.lockfile: stage {stage_id!r} resolved another lockfile"
        )
    if resolved.python_env != requested.python_env:
        raise VerificationError(
            f"env.python: stage {stage_id!r} observed another Python env"
        )
    if context.host.provider != requested.kind:
        raise VerificationError(
            f"env.host: stage {stage_id!r} ran on another host kind"
        )
    if isinstance(requested, GCEEnvSpec):
        if not isinstance(resolved, ResolvedGCEEnv):
            raise VerificationError(f"gce.env: stage {stage_id!r} omitted its GCE env")
        if not isinstance(context.host, GCEHostContext):
            raise VerificationError(
                f"gce.host: stage {stage_id!r} omitted its GCE host evidence"
            )
        if (
            resolved.provisioning != requested.provisioning
            or context.host.provisioning != requested.provisioning
        ):
            raise VerificationError(
                f"gce.provisioning: stage {stage_id!r} used another provisioning source"
            )
        if (
            resolved.machine_type != requested.machine_type
            or context.host.machine_type != requested.machine_type
        ):
            raise VerificationError(
                f"gce.machine_type: stage {stage_id!r} used another machine type"
            )
    elif not isinstance(context.host, LocalHostContext):
        raise VerificationError(
            f"env.host: stage {stage_id!r} omitted its local host evidence"
        )
    _verify_startup_backend(stage_id, requested.compute, context.backend)


def _executed_completion(
    resolved: ComputationResult,
) -> ExecutedStageCompletion:
    """Return workspace-process evidence or reject a reused stage on this path."""
    if not isinstance(resolved.completion, ExecutedStageCompletion):
        raise VerificationError("workspace stage did not execute")
    return resolved.completion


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


def _verify_stage_invocation(
    reference: ResolvedStageInvocationRef,
    *,
    attempt: RunAttempt,
    run: RunPlan,
    stage_id: StageId,
    stage: ComputationApplicationUnion,
    stage_specs: Mapping[StageId, StageApplication],
    resolved_stage: ComputationResult,
    fetcher: StorageFetcher | None,
) -> StageInvocationReceipt:
    """Verify one invocation receipt against its plan, context, and startup facts."""
    if reference.stored_at.path != stage_invocation_path(
        run, attempt.attempt_id, stage_id
    ):
        raise VerificationError(
            f"stage {stage_id!r} invocation receipt is outside its canonical path"
        )
    raw = storage.read_resolved_file(reference, fetcher=fetcher)
    try:
        receipt = StageInvocationReceipt.model_validate(parse_yaml_bytes(raw))
    except (yaml.YAMLError, ValueError) as exc:
        raise VerificationError(
            f"stage {stage_id!r} invocation receipt is invalid"
        ) from exc
    expected_binding = StageContextBinding(
        run_id=run.run_id,
        attempt_id=attempt.attempt_id,
        stage_id=stage_id,
        config_type=stage.config_type,
        config_digest=document_digest(stage.config),
        inputs=_logical_input_paths(
            run,
            attempt.attempt_id,
            stage_id,
            stage,
            stage_specs,
        ),
        outputs={name: value.path for name, value in stage.outputs.items()},
        metric_ids=stage.metric_ids,
        numpy_generator_names=tuple(
            sorted(run.reproducibility.numpy_randomness.generators)
        ),
    )
    if receipt.implementation != stage.implementation:
        raise VerificationError(
            f"stage {stage_id!r} invocation used a different implementation"
        )
    if receipt.context != expected_binding:
        raise VerificationError(
            f"stage {stage_id!r} invocation context differs from the plan"
        )
    expected_digest = semantic_document_digest(expected_binding)
    if receipt.context_digest != expected_digest:
        raise VerificationError(f"stage {stage_id!r} invocation context digest differs")
    if stage.file_access == "declared":
        _verify_declared_file_access(
            stage_id=stage_id,
            access=receipt.file_access,
            input_paths=tuple(Path(path) for path in expected_binding.inputs.values()),
            output_paths=tuple(
                Path(path) for path in expected_binding.outputs.values()
            ),
            measurement_paths=tuple(
                Path(
                    f"experiments/{run.experiment_id}/runs/{run.variant_id}/"
                    f"{run.run_id}/attempts/{attempt.attempt_id}/measurements/"
                    f"{stage_id}.{metric_id}.jsonl"
                )
                for metric_id in stage.metric_ids
            ),
        )
    if receipt.outcome != "succeeded":
        raise VerificationError(
            f"resolved stage {stage_id!r} requires a successful invocation"
        )
    if not (
        attempt.started_at
        <= receipt.started_at
        < receipt.completed_at
        <= resolved_stage.completed_at
    ):
        raise VerificationError(
            f"stage {stage_id!r} invocation timing falls outside its stage"
        )

    completion = _executed_completion(resolved_stage)
    startup = completion.startup
    if startup.reproducibility != run.reproducibility:
        raise VerificationError(
            f"stage {stage_id!r} startup controls differ from the run plan"
        )
    compute = (stage.env or run.env).compute
    try:
        verify_runtime_controls(
            observed=startup.observed_controls,
            reproducibility=run.reproducibility,
            backend=compute.kind,
        )

    except ValueError as exc:
        raise VerificationError(str(exc)) from exc

    recorded_cuda = startup.env.get("CUDA_VISIBLE_DEVICES")
    if compute.kind == "cuda":
        if recorded_cuda is None or not recorded_cuda.isdigit():
            raise VerificationError(
                f"stage {stage_id!r} startup omitted its selected CUDA device"
            )
        expected_environment = process_environment(
            run.seed,
            run.reproducibility,
            compute,
            cuda_ordinal=int(recorded_cuda),
        )
    else:
        expected_environment = process_environment(
            run.seed,
            run.reproducibility,
            compute,
        )
    if startup.env != expected_environment:
        raise VerificationError(f"stage {stage_id!r} startup env differs from the plan")
    _verify_startup_backend(
        stage_id,
        compute,
        completion.execution_context.backend,
    )

    generators = startup.generators
    if any(generator.seed != run.seed for generator in generators):
        raise VerificationError(
            f"stage {stage_id!r} generator receipt uses a different seed"
        )
    family_counts = Counter(generator.family for generator in generators)
    if family_counts["python"] != 1 or family_counts["torch_cpu"] != 1:
        raise VerificationError(
            f"stage {stage_id!r} startup requires one Python and one CPU Torch "
            "generator receipt"
        )
    configured_names = set(expected_binding.numpy_generator_names)
    received_names = {
        generator.name
        for generator in generators
        if generator.family == "numpy_generator"
    }
    if received_names != configured_names:
        raise VerificationError(
            f"stage {stage_id!r} named NumPy generator receipts differ"
        )
    if family_counts["numpy_generator"] != len(configured_names):
        raise VerificationError(
            f"stage {stage_id!r} named NumPy generator receipts are duplicated"
        )
    legacy_count = sum(generator.family == "numpy_legacy" for generator in generators)
    if legacy_count != int(run.reproducibility.numpy_randomness.capture_legacy_global):
        raise VerificationError(
            f"stage {stage_id!r} legacy NumPy generator receipt differs"
        )
    cuda_receipts = tuple(
        generator for generator in generators if generator.family == "torch_cuda"
    )
    if compute.kind == "cpu" and cuda_receipts:
        raise VerificationError(
            f"stage {stage_id!r} CPU startup includes a CUDA generator receipt"
        )
    if compute.kind == "cuda" and (
        len(cuda_receipts) != 1 or cuda_receipts[0].device_index != 0
    ):
        raise VerificationError(
            f"stage {stage_id!r} CUDA startup requires one visible-device receipt"
        )
    return receipt


def _verify_startup_backend(
    stage_id: StageId,
    compute: ComputeSpec,
    backend: ComputeBackendContext,
) -> None:
    """Apply the named startup.backend rule to observed stage evidence."""
    if compute.kind != backend.kind:
        raise VerificationError(
            f"startup.backend: stage {stage_id!r} observed another backend kind"
        )
    if compute.kind == "cpu":
        if not isinstance(backend, CPUBackendContext):
            raise VerificationError(
                f"startup.backend: stage {stage_id!r} omitted its CPU context"
            )
        return
    if not isinstance(backend, CUDABackendContext):
        raise VerificationError(
            f"startup.backend: stage {stage_id!r} omitted its CUDA context"
        )
    if len(backend.gpu_devices) != compute.count:
        raise VerificationError(
            f"startup.backend: stage {stage_id!r} observed another CUDA device count"
        )
    if any(device.model != compute.model for device in backend.gpu_devices):
        raise VerificationError(
            f"startup.backend: stage {stage_id!r} observed another CUDA model"
        )


def _verify_unresolved_stage_invocation(
    reference: ResolvedStageInvocationRef,
    *,
    attempt: RunAttempt,
    run: RunPlan,
    stage_id: StageId,
    stage: ComputationApplicationUnion,
    stage_specs: Mapping[StageId, StageApplication],
    fetcher: StorageFetcher | None,
) -> None:
    """Verify the terminal receipt for a started stage that did not resolve."""
    raw = storage.read_resolved_file(reference, fetcher=fetcher)
    try:
        receipt = StageInvocationReceipt.model_validate(parse_yaml_bytes(raw))
    except (yaml.YAMLError, ValueError) as exc:
        raise VerificationError(
            f"stage {stage_id!r} invocation receipt is invalid"
        ) from exc
    expected_binding = StageContextBinding(
        run_id=run.run_id,
        attempt_id=attempt.attempt_id,
        stage_id=stage_id,
        config_type=stage.config_type,
        config_digest=document_digest(stage.config),
        inputs=_logical_input_paths(
            run, attempt.attempt_id, stage_id, stage, stage_specs
        ),
        outputs={name: value.path for name, value in stage.outputs.items()},
        metric_ids=stage.metric_ids,
        numpy_generator_names=tuple(
            sorted(run.reproducibility.numpy_randomness.generators)
        ),
    )
    if receipt.implementation != stage.implementation:
        raise VerificationError(
            f"stage {stage_id!r} invocation used a different implementation"
        )
    if receipt.context != expected_binding:
        raise VerificationError(
            f"stage {stage_id!r} invocation context differs from the plan"
        )
    if receipt.context_digest != semantic_document_digest(expected_binding):
        raise VerificationError(f"stage {stage_id!r} invocation context digest differs")
    allowed_outcomes = (
        {"succeeded", "failed"} if attempt.status == "failed" else {attempt.status}
    )
    if receipt.outcome not in allowed_outcomes:
        raise VerificationError(
            f"stage {stage_id!r} invocation outcome differs from its attempt"
        )
    if not (
        attempt.started_at
        <= receipt.started_at
        < receipt.completed_at
        <= attempt.completed_at
    ):
        raise VerificationError(
            f"stage {stage_id!r} invocation timing falls outside its attempt"
        )


def verify_download_retrieval(
    attempt: RunAttempt,
    run: RunPlan,
    resolved: DownloadResult,
    stage: DownloadApplication,
    snapshot: StageResultSnapshotRef,
    input_name: InputName,
    *,
    body_raw: bytes | None = None,
    fetcher: StorageFetcher | None,
) -> None:
    """Verify one selected HTTP retrieval and its exact artifact body."""
    retrieval = resolved.retrievals[input_name]
    try:
        validate_request_policy(retrieval.request, stage.policy)
        terminal_request = retrieval.request.model_copy(
            update={"url": retrieval.response.response_url}
        )
        validate_request_policy(terminal_request, stage.policy)
    except HttpRetrievalError as exc:
        raise VerificationError(
            f"HTTP retrieval {input_name!r} violates its frozen policy"
        ) from exc
    if retrieval.response.status not in stage.policy.accepted_statuses:
        raise VerificationError(
            f"HTTP retrieval {input_name!r} has an unaccepted status"
        )
    expected_path = stage.outputs[input_name].path
    if retrieval.body.path != expected_path:
        raise VerificationError(f"HTTP retrieval {input_name!r} body uses another path")
    if body_raw is None:
        resolved_body = resolve_snapshot_file_ref(snapshot, retrieval.body)
        path_reader = getattr(fetcher, "path", None)
        if path_reader is None:
            body_raw = storage.read_snapshot_file(
                snapshot,
                retrieval.body,
                fetcher=fetcher,
            )
        else:
            observer = getattr(fetcher, "observe_snapshot", None)
            if observer is not None:
                observer(snapshot, retrieval.body)
            path_reader(resolved_body)
    artifact = resolved.artifacts[input_name]
    if artifact.kind != "file" or artifact.file != retrieval.body:
        raise VerificationError(
            f"HTTP retrieval {input_name!r} differs from its artifact"
        )
    body_sha256 = (
        retrieval.body.sha256
        if body_raw is None
        else hashlib.sha256(body_raw).hexdigest()
    )
    body_bytes = retrieval.body.bytes if body_raw is None else len(body_raw)
    if (
        body_sha256 != retrieval.request.expected_body_sha256
        or body_bytes != retrieval.request.expected_body_bytes
    ):
        raise VerificationError(
            f"HTTP retrieval {input_name!r} body differs from its request"
        )
    if not (
        attempt.started_at
        <= retrieval.started_at
        < retrieval.completed_at
        <= resolved.completed_at
    ):
        raise VerificationError(
            f"HTTP retrieval {input_name!r} timing falls outside its stage"
        )

    http = retrieval.http
    if isinstance(http.spec, WorkspaceHttpImplementationSpec):
        retrieve = storage.fetch_storage_bytes if fetcher is None else fetcher
        implementation = http.spec.implementation
        implementation_raw = retrieve(
            GitFileRef(
                repository=run.source.repository,
                commit=run.source.commit,
                path=implementation.path,
            )
        )
        if (
            len(implementation_raw) != implementation.bytes
            or hashlib.sha256(implementation_raw).hexdigest() != implementation.sha256
        ):
            raise VerificationError(
                f"HTTP retrieval {input_name!r} implementation source differs"
            )
        config_reference = http.spec.config_type
        config_raw = retrieve(
            GitFileRef(
                repository=run.source.repository,
                commit=run.source.commit,
                path=config_reference.path,
            )
        )
        try:
            verify_config_type_bytes(config_reference, config_raw)
        except ConfigValidationError as exc:
            raise VerificationError(
                f"HTTP retrieval {input_name!r} HTTP config type differs"
            ) from exc
        bundle_reader = getattr(fetcher, "read_external_executable", None)
        if bundle_reader is None:
            return
        for executable in http.external_executables:
            executable_raw = bundle_reader(executable)
            if (
                len(executable_raw) != executable.spec.bytes
                or hashlib.sha256(executable_raw).hexdigest() != executable.spec.sha256
            ):
                raise VerificationError(
                    f"HTTP retrieval {input_name!r} executable identity differs"
                )


def _verify_download_retrievals(
    attempt: RunAttempt,
    run: RunPlan,
    stage_id: StageId,
    resolved: DownloadResult,
    stage: DownloadApplication,
    snapshot: StageResultSnapshotRef,
    *,
    fetcher: StorageFetcher | None,
) -> None:
    """Verify each HTTP request, response, implementation, and artifact body."""
    for input_name in resolved.retrievals:
        verify_download_retrieval(
            attempt,
            run,
            resolved,
            stage,
            snapshot,
            input_name,
            fetcher=fetcher,
        )


def verify_input_application(
    name: InputName, declared: InputRef, resolved: ResolvedInputRef
) -> None:
    """Check the binding form and any pinned selection evidence without fetching."""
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
    if isinstance(declared, FutureInputRef):
        if resolved.pointer is not None:
            raise VerificationError(
                f"future input {name!r} cannot retain a stored pointer"
            )
        if resolved.name != declared.name:
            raise VerificationError(
                f"future input {name!r} selects a different producer output"
            )
        return
    pointer = resolved.pointer
    if pointer is None or not pointer_location_matches(
        declared.pointer, pointer.stored_at
    ):
        raise VerificationError(
            f"resolved input {name!r} pointer location must match "
            "the stage spec pointer location"
        )
    if (
        isinstance(declared.pointer, ResolvedArtifactPointerRef)
        and pointer != declared.pointer
    ):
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
    """Bind a result to the selected application and verify its declared contract."""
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

        if declared_artifact.kind == "file" and resolved_artifact.kind == "file":
            if (
                resolved_artifact.relative_path != declared_artifact.relative_path
                or resolved_artifact.file.path != declared_artifact.path
            ):
                raise VerificationError(
                    f"resolved artifact {name!r} paths must match its declaration"
                )
            continue

        if declared_artifact.kind == "bundle" and resolved_artifact.kind == "bundle":
            if resolved_artifact.relative_path != declared_artifact.relative_path:
                raise VerificationError(
                    f"resolved artifact {name!r} path must match its declaration"
                )
            for member in resolved_artifact.members:
                expected_path = f"{declared_artifact.path}/{member.relative_path}"
                if member.file.path != expected_path:
                    raise VerificationError(
                        f"resolved artifact {name!r} member path must equal "
                        "its declared bundle root plus relative path"
                    )

    if isinstance(result, DownloadResult) and isinstance(stage, DownloadApplication):
        if stage.env is not None:
            _verify_effective_env(
                "download", stage.env, result.env, result.execution_context
            )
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
    plan_reference: RunPlanRef,
    policy: VerificationPolicy,
    fetcher: StorageFetcher | None = None,
    verify_payloads: bool = True,
    records: storage.RecordResolver | None = None,
) -> dict[StageId, StageResult]:
    """Verify the ordered resolved-stage prefix retained by one attempt.

    ``verify_payloads=False`` verifies the immutable execution structure without
    fetching every artifact body.  A consumer uses that bounded path before it
    separately verifies and materializes the one artifact selected by its
    pointer.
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
    planned_invocation_stage_ids = tuple(
        stage_id
        for stage_id in expected_stage_ids
        if isinstance(stage_specs[stage_id], ComputationApplication)
    )
    if len(attempt.invocations) > len(planned_invocation_stage_ids):
        raise VerificationError("attempt contains more invocations than planned stages")

    verified_stages: dict[StageId, StageResult] = {}
    completed_refs: dict[StageId, StageResultRef] = {}
    invocation_index = 0
    records = records or storage.RecordResolver(fetcher)

    for stage_index, stage_reference in enumerate(attempt.resolved_stages):
        expected_resolved_path = resolved_stage_spec_path(
            run,
            stage_reference.stage_id,
        )
        if stage_reference.resolved_spec.path != expected_resolved_path:
            raise VerificationError(
                f"stage {stage_reference.stage_id!r} resolved spec is outside "
                "its canonical run path"
            )

        resolved_spec = records.resolve(
            stage_reference,
            load_stage_result_document,
            f"stage {stage_reference.stage_id!r} file is not a valid "
            "resolved stage spec",
        )

        stage_spec = stage_specs[stage_reference.stage_id]

        for artifact_name, artifact_spec in stage_spec.outputs.items():
            if repo_file_paths_overlap(
                stage_reference.resolved_spec.path,
                artifact_spec.path,
            ):
                raise VerificationError(
                    f"stage {stage_reference.stage_id!r} resolved spec collides "
                    f"with artifact {artifact_name!r}"
                )

        verify_stage_application(
            resolved_spec,
            stage_spec,
            run.stages[stage_index].resolve(plan_reference.stored_at),
        )

        if isinstance(stage_spec, ComputationApplication):
            if not isinstance(resolved_spec, ComputationResult):
                raise VerificationError("workspace stage omitted invocation evidence")
            for name, declared in stage_spec.inputs.items():
                if isinstance(declared, FutureInputRef):
                    binding = resolved_spec.inputs[name]
                    assert isinstance(binding, ResolvedProducerInputRef)
                    producer = completed_refs.get(declared.producer_stage_id)
                    if producer is None:
                        raise VerificationError(
                            "future input producer must name an earlier completed stage"
                        )
                    verify_producer_binding(binding, producer, declared.name)
            if resolved_spec.completion.kind == "reused":
                if attempt.purpose == "benchmark_confirmation":
                    raise VerificationError(
                        "benchmark confirmation must execute every "
                        "computation independently"
                    )
                invocation_reference = None
            elif invocation_index >= len(attempt.invocations):
                raise VerificationError(
                    "executed workspace stage omitted its invocation receipt"
                )
            else:
                invocation_reference = attempt.invocations[invocation_index]
                invocation_index += 1
            if invocation_reference is not None and (
                _executed_completion(resolved_spec).invocation != invocation_reference
            ):
                raise VerificationError(
                    f"stage {stage_reference.stage_id!r} invocation reference differs "
                    "from its attempt"
                )
            if invocation_reference is not None:
                expected_path = stage_invocation_path(
                    run,
                    attempt.attempt_id,
                    stage_reference.stage_id,
                )
                if invocation_reference.stored_at.path != expected_path:
                    raise VerificationError(
                        "attempt invocation receipt does not match its executed stage"
                    )
                _verify_stage_invocation(
                    invocation_reference,
                    attempt=attempt,
                    run=run,
                    stage_id=stage_reference.stage_id,
                    stage=cast(ComputationApplicationUnion, stage_spec),
                    stage_specs=stage_specs,
                    resolved_stage=resolved_spec,
                    fetcher=fetcher,
                )
                completion = _executed_completion(resolved_spec)
                source_location = completion.source.stored_at
                if (
                    source_location.repository != run.source.repository
                    or source_location.commit != run.source.commit
                ):
                    raise VerificationError(
                        f"stage {stage_reference.stage_id!r} source does not match the "
                        "run source snapshot"
                    )

        if not (
            attempt.started_at < resolved_spec.completed_at <= attempt.completed_at
        ):
            raise VerificationError(
                f"stage {stage_reference.stage_id!r} completion time falls outside "
                "its containing attempt"
            )

        if verify_payloads and isinstance(resolved_spec, DownloadResult):
            assert isinstance(stage_spec, DownloadApplication)
            _verify_download_retrievals(
                attempt,
                run,
                stage_reference.stage_id,
                resolved_spec,
                stage_spec,
                stage_reference.snapshot,
                fetcher=fetcher,
            )

        if verified_stages:
            previous_completed_at = next(
                reversed(verified_stages.values())
            ).completed_at
            if resolved_spec.completed_at < previous_completed_at:
                raise VerificationError(
                    f"stage {stage_reference.stage_id!r} completed before its "
                    "preceding stage"
                )

        if isinstance(resolved_spec, DownloadResult):
            resolved_environment = resolved_spec.env
            execution_context = resolved_spec.execution_context
        elif isinstance(resolved_spec, ComputationResult):
            if resolved_spec.completion.kind == "reused":
                lockfile = resolved_spec.completion.lockfile
                if lockfile.stored_at != (stage_spec.env or run.env).lockfile:
                    raise VerificationError(
                        "reuse target lockfile differs from the plan"
                    )
                storage.read_resolved_file(lockfile, fetcher=fetcher)
                resolved_environment = None
                execution_context = None
            else:
                completion = _executed_completion(resolved_spec)
                storage.read_resolved_file(completion.source, fetcher=fetcher)
                resolved_environment = completion.env
                execution_context = completion.execution_context
        else:
            resolved_environment = None
            execution_context = None

        if resolved_environment is not None and execution_context is not None:
            storage.read_resolved_file(resolved_environment.lockfile, fetcher=fetcher)
            _verify_effective_env(
                stage_reference.stage_id,
                stage_spec.env or run.env,
                resolved_environment,
                execution_context,
            )

        if (
            isinstance(resolved_spec, ComputationResult)
            and resolved_spec.completion.kind == "executed"
        ):
            expected_command = (
                "python",
                "-m",
                "viper._workers.stages",
            )
            if resolved_spec.completion.command != expected_command:
                raise VerificationError(
                    f"stage {stage_reference.stage_id!r} command does not match "
                    "the run plan"
                )

        if verify_payloads:
            for artifact_name, artifact in resolved_spec.artifacts.items():
                declaration = stage_spec.outputs[artifact_name]
                verified_artifact = storage.verify_snapshot_artifact(
                    stage_reference,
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

        verified_stages[stage_reference.stage_id] = resolved_spec
        completed_refs[stage_reference.stage_id] = stage_reference

    remaining_invocations = len(attempt.invocations) - invocation_index
    if require_complete and remaining_invocations:
        raise VerificationError("successful attempt contains an unused invocation")
    if remaining_invocations > 1:
        raise VerificationError("attempt contains invocations after its active stage")
    if remaining_invocations == 1:
        stage_id = expected_stage_ids[len(attempt.resolved_stages)]
        stage_spec = stage_specs[stage_id]
        if not isinstance(stage_spec, ComputationApplication):
            raise VerificationError("unresolved stage invocation is not parameterized")
        _verify_unresolved_stage_invocation(
            attempt.invocations[invocation_index],
            attempt=attempt,
            run=run,
            stage_id=stage_id,
            stage=cast(ComputationApplicationUnion, stage_spec),
            stage_specs=stage_specs,
            fetcher=fetcher,
        )

    return verified_stages


def verify_attempt_journal(
    attempt: RunAttempt,
    run: RunPlan,
    *,
    fetcher: StorageFetcher | None = None,
) -> None:
    """Verify one terminal attempt journal and its canonical identity."""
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


def verify_attempt_files(
    attempt: RunAttempt,
    run: RunPlan,
    experiment: ExperimentSpec,
    stage_specs: Mapping[StageId, StageApplication],
    *,
    resolved_stages: Mapping[StageId, StageResult],
    fetcher: StorageFetcher | None = None,
    measurement_references: list[ResolvedFileRef] | None = None,
) -> tuple[Measurement, ...]:
    """Verify an attempt's measurements and logs against their file identities."""
    attempt_file_snapshots = {
        identity
        for reference in (
            *attempt.measurement_files,
            *attempt.metric_verification_files,
            *attempt.log_files,
        )
        if (identity := storage.artifact_revision_identity(reference.stored_at))
        is not None
    }
    if len(attempt_file_snapshots) > 1:
        raise VerificationError(
            "attempt measurement and log files must use one immutable snapshot"
        )

    completed_stage_ids = {stage.stage_id for stage in attempt.resolved_stages}
    planned_stage_ids = tuple(stage.stage_id for stage in run.stages)
    permitted_log_stage_ids = set(completed_stage_ids)
    if attempt.status != "succeeded" and len(completed_stage_ids) < len(
        planned_stage_ids
    ):
        permitted_log_stage_ids.add(planned_stage_ids[len(completed_stage_ids)])
    permitted_metrics = {metric.metric_id for metric in experiment.metrics}
    measurements: list[Measurement] = []
    root = run_root(run)
    for reference in attempt.measurement_files:
        if not isinstance(
            reference.stored_at,
            (HuggingFaceFileRef, LocalFileRef, GcsFileRef),
        ):
            raise VerificationError(
                "measurement files must use immutable artifact storage"
            )
        measurement_root = f"{root}/attempts/{attempt.attempt_id}/measurements"
        if not str(reference.stored_at.path).startswith(f"{measurement_root}/"):
            raise VerificationError(
                "measurement file is outside the canonical run path"
            )

        raw = storage.read_resolved_file(reference, fetcher=fetcher)
        try:
            lines = raw.decode("utf-8").splitlines()
        except UnicodeDecodeError as exc:
            raise VerificationError("measurement file is not valid UTF-8") from exc

        for line in lines:
            if not line.strip():
                continue
            try:
                measurement = Measurement.model_validate(
                    json.loads(line, object_pairs_hook=unique_json_object)
                )
            except ValueError as exc:
                raise VerificationError(
                    "measurement file contains an invalid Measurement row"
                ) from exc

            if measurement.run_id != run.run_id:
                raise VerificationError("measurement run ID does not match the run")
            if measurement.attempt_id != attempt.attempt_id:
                raise VerificationError(
                    "measurement attempt ID does not match its containing attempt"
                )
            if measurement.stage_id not in completed_stage_ids:
                raise VerificationError(
                    "measurement stage is absent from its containing attempt"
                )
            if measurement.metric_id not in permitted_metrics:
                raise VerificationError(
                    "measurement metric is absent from the experiment"
                )
            stage_spec = stage_specs.get(measurement.stage_id)
            if stage_spec is None:
                raise VerificationError(
                    "measurement stage has no loaded stage specification"
                )
            if measurement.metric_id not in stage_spec.metric_ids:
                raise VerificationError(
                    "measurement metric is absent from its stage spec"
                )
            expected_path = (
                f"{measurement_root}/{measurement.stage_id}."
                f"{measurement.metric_id}.jsonl"
            )
            if reference.stored_at.path != expected_path:
                raise VerificationError(
                    "measurement file path does not match its stage and metric"
                )
            if not (
                attempt.started_at <= measurement.measured_at <= attempt.completed_at
            ):
                raise VerificationError(
                    "measurement timestamp falls outside its containing attempt"
                )
            measurements.append(measurement)
            # A JSONL file may contain many rows. Retain each row's source
            # while reading it, so cataloging never guesses file ownership.
            if measurement_references is not None:
                measurement_references.append(reference)

    if attempt.status == "succeeded":
        for stage_id in completed_stage_ids:
            stage_spec = stage_specs[stage_id]
            if not isinstance(stage_spec, EvalApplication):
                continue
            if isinstance(
                getattr(resolved_stages[stage_id], "completion", None),
                ReusedStageCompletion,
            ):
                continue
            for metric_id in stage_spec.metric_ids:
                matches = [
                    measurement
                    for measurement in measurements
                    if measurement.stage_id == stage_id
                    and measurement.metric_id == metric_id
                ]
                if len(matches) != 1:
                    raise VerificationError(
                        f"successful evaluation stage {stage_id!r} must record "
                        f"exactly one measurement for metric {metric_id!r}"
                    )

    for reference in attempt.log_files:
        if not isinstance(
            reference.stored_at,
            (HuggingFaceFileRef, LocalFileRef, GcsFileRef),
        ):
            raise VerificationError("log files must use immutable artifact storage")
        log_pattern = re.compile(
            rf"^{re.escape(root)}/attempts/{attempt.attempt_id}/logs/"
            r"([a-z][a-z0-9_]*)\.(stdout|stderr)\.log$"
        )
        match = log_pattern.fullmatch(str(reference.stored_at.path))
        if match is None or match.group(1) not in permitted_log_stage_ids:
            raise VerificationError(
                "log file path does not match its attempt and stage"
            )
        storage.read_resolved_file(reference, fetcher=fetcher)

    return tuple(measurements)


def verify_measurement_stage_times(
    resolved_stages: Mapping[StageId, StageResult],
    measurements: tuple[Measurement, ...],
    experiment: ExperimentSpec,
) -> None:
    """Place stage-recorded and recomputed measurements correctly in time."""
    metrics = {metric.metric_id: metric for metric in experiment.metrics}
    for measurement in measurements:
        resolved_stage = resolved_stages.get(measurement.stage_id)
        if resolved_stage is None:
            raise VerificationError("measurement stage has no resolved stage result")
        metric = metrics[measurement.metric_id]
        if (
            not is_recomputed_metric(metric)
            and measurement.measured_at > resolved_stage.completed_at
        ):
            raise VerificationError(
                "stage-recorded measurement follows its named stage completion"
            )
        if (
            is_recomputed_metric(metric)
            and measurement.measured_at < resolved_stage.completed_at
        ):
            raise VerificationError(
                "recomputed measurement timestamp precedes stage completion"
            )


def verify_external_inputs(
    attempt: RunAttempt,
    run: RunPlan,
    stage_id: StageId,
    resolved: ComputationResult,
    stage: ComputationApplication,
    snapshot: StageResultSnapshotRef,
    *,
    fetcher: StorageFetcher | None,
) -> dict[InputName, VerifiedInput]:
    """Verify and return each local input captured by one completed stage."""
    verified: dict[InputName, VerifiedInput] = {}
    for input_name, resolved_input in resolved.inputs.items():
        if not isinstance(resolved_input, ResolvedExternalInputRef):
            continue
        planned_input = stage.inputs[input_name]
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
            stage_id=stage_id,
            input_name=input_name,
            source_path=planned_input.source.path,
        )
        if resolved_input.file.path != expected_path:
            raise VerificationError("input.local.identity: path differs")
        try:
            content = storage.read_snapshot_file(
                snapshot, resolved_input.file, fetcher=fetcher
            )
        except VerificationError as exc:
            raise VerificationError(
                f"input.local.identity: captured input {input_name!r} differs"
            ) from exc
        verified[input_name] = VerifiedInput(
            path=captured_input_path(
                run_id=run.run_id,
                attempt_id=attempt.attempt_id,
                stage_id=stage_id,
                input_name=input_name,
                source_path=planned_input.source.path,
            ),
            data_role=planned_input.data_role,
            artifact=ResolvedSingleFileArtifact(
                relative_path=planned_input.source.path,
                file=resolved_input.file,
            ),
            files=(
                VerifiedSnapshotFile(
                    reference=resolved_input.file,
                    content=content,
                ),
            ),
            references=(resolve_snapshot_file_ref(snapshot, resolved_input.file),),
        )
    return verified
