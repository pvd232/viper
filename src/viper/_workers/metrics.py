"""Construct one restricted metric context and invoke its frozen callable."""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from types import MappingProxyType

from .._storage_locks import PayloadLocks, WorkflowReaders
from ..artifacts import ArtifactObject
from ..execution._metric import MetricWorkerContext, MetricWorkerResult
from ..metrics import (
    MetricContext,
    MetricExecutionReceipt,
    is_recomputed_metric,
    load_metric,
    validate_metric_definition,
)
from ..reuse import input_identity
from ..runtime import (
    apply_reproducibility,
    autocast_context,
    observe_execution,
    observe_process_startup,
    observe_python_env,
)
from .objects import local_object


def _write_result(path: Path, result: MetricWorkerResult) -> None:
    """Write the complete metric-worker result as one JSON document."""
    path.write_text(result.model_dump_json(), encoding="utf-8")


def _validated_paths(root: Path, paths: Mapping[str, Path]) -> dict[str, Path]:
    """Resolve metric dependency paths and reject workspace escape."""
    resolved: dict[str, Path] = {}
    for name, path in paths.items():
        value = path.resolve()
        if not value.is_relative_to(root):
            raise ValueError("metric dependency path escapes the repository root")
        if not value.exists():
            raise ValueError(f"metric dependency {name!r} is absent")
        resolved[name] = value
    return resolved


def main(argv: list[str] | None = None) -> int:
    """Apply controls, invoke one metric, and emit its execution receipt."""
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments:
        raise ValueError(
            "metric worker accepts context through VIPER_METRIC_CONTEXT_PATH"
        )
    context_value = os.environ.get("VIPER_METRIC_CONTEXT_PATH")
    if context_value is None:
        raise ValueError("VIPER_METRIC_CONTEXT_PATH is required")
    context = MetricWorkerContext.model_validate_json(
        Path(context_value).read_text(encoding="utf-8")
    )
    root = context.repository_root.resolve()
    started_at = datetime.now(UTC)
    readers = WorkflowReaders(PayloadLocks(root, context.reader_store))
    try:
        for dependency in context.dependencies:
            for reference in dependency.files:
                readers.hold(reference)
        if context.metric.metric_id not in context.stage.metric_ids:
            raise ValueError("metric is absent from the selected stage")
        if tuple(value.dependency for value in context.dependencies) != tuple(
            context.metric.dependencies
        ):
            raise ValueError("metric dependency bindings differ from MetricSpec")
        validate_metric_definition(root, context.metric)
        if not is_recomputed_metric(context.metric):
            raise ValueError("dedicated metric worker requires a recomputed metric")

        initialization = apply_reproducibility(
            context.run.seed,
            context.run.reproducibility,
        )
        effective_environment = context.stage.env or context.run.env
        python_env = observe_python_env()
        if python_env != effective_environment.python_env:
            raise ValueError("startup.python: installed Python env differs")
        execution_context = observe_execution(effective_environment)
        callable_metric = load_metric(
            root / context.metric.implementation.path,
            context.metric.implementation.symbol,
        )
        input_paths = _validated_paths(root, context.input_paths)
        artifact_paths = _validated_paths(root, context.artifact_paths)
        inputs: dict[str, ArtifactObject] = {}
        artifacts: dict[str, ArtifactObject] = {}
        for binding in context.dependencies:
            dependency = binding.dependency
            selected = input_paths if dependency.source == "input" else artifact_paths
            path = selected[dependency.name]
            identity = input_identity(dependency.name, dependency.data_role, path)
            if tuple((file.sha256, file.bytes) for file in identity.files) != tuple(
                (file.sha256, file.bytes) for file in binding.files
            ):
                raise ValueError("metric dependency bytes differ from their receipt")
            if any(
                file.relative_path is not None
                and not reference.stored_at.path.endswith(f"/{file.relative_path}")
                for file, reference in zip(identity.files, binding.files, strict=True)
            ):
                raise ValueError("metric bundle member differs from its receipt")
            values = inputs if dependency.source == "input" else artifacts
            values[dependency.name] = local_object(path, identity.files)
        with autocast_context(
            context.run.reproducibility, backend=effective_environment.compute.kind
        ):
            startup = observe_process_startup(
                initialization=initialization,
                reproducibility=context.run.reproducibility,
                backend=effective_environment.compute.kind,
            )
            value = float(
                callable_metric(
                    MetricContext(
                        inputs=MappingProxyType(inputs),
                        artifacts=MappingProxyType(artifacts),
                        config=context.metric.config,
                    )
                )
            )
        completed_at = datetime.now(UTC)
        receipt = MetricExecutionReceipt(
            run_id=context.run.run_id,
            attempt_id=context.attempt_id,
            metric_id=context.metric.metric_id,
            stage_id=context.stage_id,
            purpose=context.purpose,
            implementation=context.metric.implementation,
            config_type=context.metric.config_type,
            config=context.metric.config,
            dependencies=context.dependencies,
            startup=startup,
            execution_context=execution_context,
            python_env=python_env,
            value=value,
            started_at=started_at,
            completed_at=completed_at,
        )
    except Exception as exc:
        _write_result(
            context.result_path,
            MetricWorkerResult(error=f"{type(exc).__name__}: {exc}"),
        )
        return 1
    else:
        _write_result(context.result_path, MetricWorkerResult(receipt=receipt))
        return 0
    finally:
        readers.close()


if __name__ == "__main__":
    raise SystemExit(main())
