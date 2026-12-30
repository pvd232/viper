"""Construct one typed stage context and invoke its frozen callable once."""

from __future__ import annotations

import os
import sys
from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager, nullcontext
from datetime import UTC, datetime
from pathlib import Path
from types import MappingProxyType, ModuleType
from typing import cast

import viper._subprocess as subprocess

from .._config.validation import config_type_path, instantiate_config
from .._metric_numpy import check_registered_evaluator, stage_service
from .._metric_records import stage_results
from .._metric_signature import ArraySignature
from .._registered import RegisteredPlan
from .._source import RunFetcher
from .._storage_locks import PayloadLocks, WorkflowReaders
from .._verification.attempt import require_stage_measurements
from .._verification.paths import experiment_spec_path, run_root
from ..artifact_values import StageArtifactRef, _ArtifactObject
from ..config import Config, MetricConfig
from ..execution._stage import StageWorkerContext, StageWorkerResult
from ..experiments import ExperimentSpec
from ..metrics import (
    DecoratedMetric,
    MeasurementSink,
    MetricHandle,
    _MetricInputs,
    bind_stage_metrics,
    is_recomputed_metric,
    validate_metric_definitions,
)
from ..references import mismatch, same_git_repository
from ..repository import read_source, resolve_path
from ..runs import RunPlan
from ..runtime import (
    ProcessStartupReceipt,
    RuntimeInitialization,
    apply_reproducibility,
    autocast_context,
    backend_kind,
    observe_execution,
    observe_process_startup,
    observe_python_env,
)
from ..serialization import (
    parse_yaml_bytes,
    semantic_document_digest,
)
from ..stages import (
    ComputationApplication,
    ComputationApplicationUnion,
    EvalApplication,
    StageContext,
    StageContextBinding,
    StageInvocationReceipt,
    validate_stage_definition,
)
from ..storage import ArtifactStore
from ..workspace import attempt_output_paths
from ..workspace import planned_stage_context as _planned_stage_context
from .file_access import StageFileAccessObserver
from .objects import LiveOutputObjects, local_object, reference_object

_MISSING_MODULE = object()


@contextmanager
def _activate_workspace_modules(function: object) -> Generator[None]:
    """Expose the exact workspace modules loaded with one stage callable."""
    modules = getattr(function, "__viper_workspace_modules__", {})
    if not isinstance(modules, Mapping) or not all(
        isinstance(name, str) and isinstance(module, ModuleType)
        for name, module in modules.items()
    ):
        raise ValueError("startup.callable: workspace module closure is invalid")
    previous: dict[str, ModuleType | object] = {
        name: sys.modules[name] if name in sys.modules else _MISSING_MODULE
        for name in modules
    }
    try:
        sys.modules.update(modules)
        yield
    finally:
        for name, module in previous.items():
            if module is _MISSING_MODULE:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = cast(ModuleType, module)


def _frozen_python_sources(root: Path, commit: str) -> tuple[Path, ...]:
    """Return tracked Python files whose working bytes match the source commit."""
    subprocess.run(
        ("git", "-C", str(root), "diff", "--quiet", commit, "--", "*.py"),
        check=True,
    )
    completed = subprocess.run(
        ("git", "-C", str(root), "ls-tree", "-r", "--name-only", "-z", commit),
        check=True,
        capture_output=True,
    )
    sources: list[Path] = []
    for raw_path in completed.stdout.split(b"\0"):
        if not raw_path:
            continue
        relative_path = Path(os.fsdecode(raw_path))
        if relative_path.suffix != ".py":
            continue
        candidate = root / relative_path
        if candidate.is_symlink():
            continue
        source = candidate.resolve()
        if not source.is_relative_to(root) or not source.is_file():
            raise ValueError(
                "startup.source: frozen Python source is unavailable: "
                f"{relative_path.as_posix()}"
            )
        sources.append(source)
    return tuple(sources)


def _workspace_paths(
    root: Path,
    paths: dict[str, str],
) -> dict[str, Path]:
    """Resolve logical context paths beneath the selected repository root."""
    resolved: dict[str, Path] = {}
    for name, relative_path in paths.items():
        value = (root / relative_path).resolve()
        if not value.is_relative_to(root):
            raise ValueError("stage context path escapes the repository root")
        resolved[name] = value
    return resolved


def _write_result(path: Path, result: StageWorkerResult) -> None:
    """Write the complete child result as one UTF-8 JSON document."""
    path.write_text(result.model_dump_json(), encoding="utf-8")


def _stage_metric_handles(
    root: Path,
    run: RunPlan,
    experiment: ExperimentSpec,
    stage: ComputationApplication,
    binding: StageContextBinding,
    inputs: Mapping[str, _ArtifactObject],
    artifact_paths: Mapping[str, Path],
    function: Callable[..., None],
) -> dict[DecoratedMetric, MetricHandle]:
    """Bind every stage-recorded metric to frozen config and stage paths."""
    if not stage.metric_ids:
        return {}

    metrics = {metric.metric_id: metric for metric in experiment.metrics}
    outputs = LiveOutputObjects(artifact_paths)
    handles: dict[DecoratedMetric, MetricHandle] = {}
    jobs = []
    for metric_id in stage.metric_ids:
        spec = metrics.get(metric_id)
        if spec is None:
            raise ValueError("startup.plan: stage selects an undeclared metric")
        if is_recomputed_metric(spec):
            continue
        values = instantiate_config(
            config_type_path(root, spec.config_type),
            spec.config_type,
            spec.config,
            MetricConfig,
        )
        path = (
            root
            / run_root(run)
            / f"attempts/{binding.attempt_id}/measurements"
            / f"{binding.stage_id}.{metric_id}.jsonl"
        )
        jobs.append(
            (
                spec,
                MeasurementSink(
                    path,
                    run_id=run.run_id,
                    attempt_id=binding.attempt_id,
                    stage_id=binding.stage_id,
                    metric_id=metric_id,
                ),
                _MetricInputs(
                    inputs=inputs, artifacts=outputs, config=cast(MetricConfig, values)
                ),
            )
        )
    for handle in bind_stage_metrics(root, *jobs, stage_function=function):
        if handle._implementation in handles:
            raise ValueError("startup.plan: duplicate metric declaration")
        handles[handle._implementation] = handle
    return handles


def _load_plan(
    root: Path, worker_context: StageWorkerContext
) -> tuple[RunPlan, ExperimentSpec, ComputationApplicationUnion]:
    """Read the frozen plan and authenticate the worker's selected binding."""
    binding = worker_context.binding
    plan_raw = worker_context.run_spec_path.read_bytes()
    if mismatch(
        plan_raw,
        worker_context.plan_identity.bytes,
        worker_context.plan_identity.sha256,
    ):
        raise ValueError("startup.plan: run plan identity differs")
    run = RunPlan.model_validate(parse_yaml_bytes(plan_raw))
    run_directory = run_root(run)
    if worker_context.run_spec_path.resolve() != root / run_directory / "spec.yaml":
        raise ValueError("startup.plan: run plan path differs")
    if not same_git_repository(read_source(root).repository, run.source.repository):
        raise ValueError("startup.plan: workspace origin differs")
    experiment_raw = (root / experiment_spec_path(run.experiment_id)).read_bytes()
    if mismatch(
        experiment_raw,
        worker_context.experiment_identity.bytes,
        worker_context.experiment_identity.sha256,
    ):
        raise ValueError("startup.plan: experiment identity differs")
    experiment = ExperimentSpec.model_validate(parse_yaml_bytes(experiment_raw))
    if experiment.experiment_id != run.experiment_id:
        raise ValueError("startup.plan: experiment ID differs from RunPlan")
    stage, expected_binding = _planned_stage_context(
        root, run, binding.stage_id, binding.attempt_id
    )
    if stage.implementation != worker_context.implementation:
        raise ValueError("startup.plan: selected implementation differs")
    if binding != expected_binding:
        raise ValueError("startup.context: binding differs from the frozen plan")
    return run, experiment, stage


def _bind_context(
    root: Path,
    run: RunPlan,
    experiment: ExperimentSpec,
    stage: ComputationApplication,
    binding: StageContextBinding,
    config: Config,
    input_objects: Mapping[str, _ArtifactObject],
    initialization: RuntimeInitialization,
    function: Callable[..., None],
) -> StageContext[Config]:
    """Bind declared outputs, metrics and generators to the stage context."""
    output_paths = {
        name: resolve_path(root, path, operation="write")
        for name, path in attempt_output_paths(
            run.run_id,
            binding.attempt_id,
            binding.stage_id,
            stage.outputs,
        ).items()
    }
    for output_path in output_paths.values():
        output_path.parent.mkdir(parents=True, exist_ok=True)
    return StageContext(
        config=config,
        inputs=input_objects,
        outputs=MappingProxyType(output_paths),
        metrics=MappingProxyType(
            _stage_metric_handles(
                root,
                run,
                experiment,
                stage,
                binding,
                input_objects,
                output_paths,
                function,
            )
        ),
        numpy_generators=MappingProxyType(initialization.numpy_generators),
        jax_keys=MappingProxyType(initialization.jax_keys),
    )


def _bind_upstream(
    root: Path,
    experiment: ExperimentSpec,
    stage: ComputationApplication,
    result_streams: Mapping[str, Mapping[str, tuple[str, ...]]],
    function: Callable[..., None],
) -> dict[str, tuple[str, dict[DecoratedMetric, tuple[str, ...]]]]:
    """Bind upstream metric callables to the selected immutable result streams."""
    ids = {key for streams in result_streams.values() for key in streams}
    specs = [spec for spec in experiment.metrics if spec.metric_id in ids]
    declarations = validate_metric_definitions(root, *specs, stage_function=function)
    functions = {
        spec.metric_id: fn for spec, fn in zip(specs, declarations, strict=True)
    }
    return {
        name: (
            source.stage_id,
            {
                functions[key]: refs
                for key, refs in result_streams[source.stage_id].items()
            },
        )
        for name, source in stage.inputs.items()
        if isinstance(source, StageArtifactRef) and source.stage_id in result_streams
    }


def main(argv: list[str] | None = None) -> int:
    """Apply controls, construct the typed context, and invoke one callable."""
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments:
        raise ValueError("stage worker accepts its context through VIPER_CONTEXT_PATH")
    context_path_value = os.environ.get("VIPER_CONTEXT_PATH")
    if context_path_value is None:
        raise ValueError("VIPER_CONTEXT_PATH is required")
    worker_context = StageWorkerContext.model_validate_json(
        Path(context_path_value).read_text(encoding="utf-8")
    )
    root = worker_context.repository_root.resolve()
    binding = worker_context.binding
    started_at = datetime.now(UTC)
    startup: ProcessStartupReceipt | None = None
    initialization = None
    execution_context = None
    python_env = None
    file_access = None
    readers = WorkflowReaders(PayloadLocks(root, worker_context.reader_store))
    fetcher: RunFetcher | None = None

    def finish(error: str | None) -> int:
        """Write actual child evidence before releasing its input readers."""
        _write_result(
            worker_context.result_path,
            StageWorkerResult(
                execution_context=execution_context,
                python_env=python_env,
                startup=startup,
                invocation=StageInvocationReceipt(
                    implementation=worker_context.implementation,
                    context=binding,
                    context_digest=semantic_document_digest(binding),
                    started_at=started_at,
                    completed_at=datetime.now(UTC),
                    outcome="succeeded" if error is None else "failed",
                    file_access=file_access,
                ),
                error=error,
            ),
        )
        return int(error is not None)

    try:
        for identity in worker_context.input_identities:
            for reference in identity.files:
                readers.hold(reference)
        run, experiment, stage = _load_plan(root, worker_context)

        effective_environment = stage.env or run.env
        initialization = apply_reproducibility(run.seed, run.reproducibility)
        generator_names = tuple(sorted(initialization.numpy_generators))
        if generator_names != binding.numpy_generator_names:
            raise ValueError("startup.context: NumPy generator names differ")
        if tuple(sorted(initialization.jax_keys)) != binding.jax_key_names:
            raise ValueError("startup.context: JAX key names differ")
        python_env = observe_python_env()
        if python_env != effective_environment.python_env:
            raise ValueError("startup.python: installed Python env differs")
        execution_context = observe_execution(
            effective_environment, run.reproducibility
        )

        config = instantiate_config(
            config_type_path(root, stage.config_type),
            stage.config_type,
            stage.config,
            type(stage.config),
        )
        function = validate_stage_definition(root, stage)

        input_paths = _workspace_paths(root, worker_context.physical_inputs)
        identities = {item.input_name: item for item in worker_context.input_identities}
        producers = worker_context.producer_inputs
        if (
            len(identities) != len(worker_context.input_identities)
            or set(identities) != set(binding.inputs)
            or set(identities) != set(input_paths) | set(producers)
        ):
            raise ValueError("startup.context: input identities differ")
        if stage.file_access == "declared" and (
            set(producers) - set(input_paths)
            or any(
                observed is None for refs in producers.values() for _, observed in refs
            )
        ):
            raise ValueError(
                "startup.context: declared file access requires local inputs"
            )
        values = {
            name: local_object(path, identities[name].files)
            for name, path in input_paths.items()
            if name not in producers
        }
        if producers:
            fetcher = RunFetcher(
                root,
                ArtifactStore(
                    root, worker_context.reader_store, targets=worker_context.targets
                ),
                str(run.source.repository),
            )
            values.update(
                {
                    name: reference_object(
                        identities[name].files,
                        refs,
                        fetcher.open,
                    )
                    for name, refs in producers.items()
                }
            )
        input_objects = MappingProxyType(values)
        context = _bind_context(
            root,
            run,
            experiment,
            stage,
            binding,
            config,
            input_objects,
            initialization,
            function,
        )
        runtime_temp_path = Path(os.environ["TMPDIR"]).resolve()
        if not runtime_temp_path.is_relative_to(root):
            raise ValueError("startup.runtime: temporary directory escapes repository")
        with (
            _activate_workspace_modules(function),
            autocast_context(
                run.reproducibility, backend=backend_kind(effective_environment.compute)
            ),
        ):
            startup = observe_process_startup(
                initialization,
                run.reproducibility,
                backend_kind(effective_environment.compute),
            )

            sinks = {h._sink.metric_id: h._sink for h in context.metrics.values()}
            observer = None
            service = nullcontext()
            if stage.file_access == "declared":
                measurement_paths = tuple(
                    root / f"experiments/{run.experiment_id}/runs/{run.variant_id}/"
                    f"{run.run_id}/attempts/{binding.attempt_id}/measurements/"
                    f"{binding.stage_id}.{metric_id}.jsonl"
                    for metric_id in binding.metric_ids
                )
                observer = StageFileAccessObserver(
                    root,
                    input_paths,
                    context.outputs,
                    measurement_paths,
                    _frozen_python_sources(root, run.source.commit),
                    (runtime_temp_path,),
                    logical_inputs=binding.inputs,
                    logical_outputs=binding.outputs,
                )
                # A stage cannot launch child processes. Prepare only the typed
                # metric service before entering the existing file boundary.
                if any(
                    m.metric_id in binding.metric_ids
                    and not is_recomputed_metric(m)
                    and isinstance(m.signature, ArraySignature)
                    for m in experiment.metrics
                ):
                    service = stage_service()
            pinned = {
                h._proof.checker
                for h in context.metrics.values()
                if isinstance(h._proof, RegisteredPlan)
            }
            upstream = _bind_upstream(
                root, experiment, stage, worker_context.result_streams, function
            )
            try:
                with stage_results(
                    root,
                    scope=(run.run_id, binding.attempt_id, binding.stage_id),
                    upstream=upstream,
                ):
                    with service:
                        if pinned:
                            for expected in pinned:
                                check_registered_evaluator(expected)
                        with observer if observer is not None else nullcontext():
                            function(context)
                    require_stage_measurements(
                        binding.stage_id,
                        {
                            name: sink._position if sink.path.is_file() else 0
                            for name, sink in sinks.items()
                        },
                        is_evaluation=isinstance(stage, EvalApplication),
                    )
            finally:
                if observer is not None:
                    file_access = observer.receipt()
    except Exception as exc:
        return finish(f"{type(exc).__name__}: {exc}")
    else:
        assert initialization is not None
        assert startup is not None
        assert execution_context is not None
        assert python_env is not None
        return finish(None)
    finally:
        if fetcher is not None:
            fetcher.close()
        readers.close()


if __name__ == "__main__":
    raise SystemExit(main())
