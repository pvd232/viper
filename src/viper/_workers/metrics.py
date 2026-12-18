"""Construct one restricted metric context and invoke its frozen callable."""

from __future__ import annotations

import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import MappingProxyType

from .._config.validation import config_type_path, instantiate_config
from .._metric_signature import MetricSignature
from .._source import RunFetcher
from .._storage_locks import PayloadLocks, WorkflowReaders
from ..artifact_values import _ArtifactObject
from ..config import MetricConfig
from ..evidence import MetricExecutionReceipt
from ..execution._metric import MetricWorkerContext
from ..metrics import (
    _MetricInputs,
    _validated_metric,
    invoke_metric,
    is_recomputed_metric,
)
from ..reuse import ReuseFileIdentity, ReuseInputIdentity
from ..runtime import (
    apply_reproducibility,
    autocast_context,
    backend_kind,
    observe_execution,
    observe_process_startup,
    observe_python_env,
)
from ..storage import ArtifactStore
from ..worker import WorkerOutcome
from .objects import reference_object


def _write_result(path: Path, result: WorkerOutcome[MetricExecutionReceipt]) -> None:
    """Write the complete metric-worker result as one JSON document."""
    path.write_text(result.model_dump_json(), encoding="utf-8")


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
    if isinstance(context.metric.signature, MetricSignature):
        raise ValueError("bound signature requires verified metric inputs")
    root = context.repository_root.resolve()
    started_at = datetime.now(UTC)
    readers = WorkflowReaders(PayloadLocks(root, context.reader_store))
    fetcher: RunFetcher | None = None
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
        callable_metric = _validated_metric(root, context.metric)
        if isinstance(callable_metric, type):
            raise ValueError("recomputed metric requires a function")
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
        execution_context = observe_execution(
            effective_environment, context.run.reproducibility
        )
        config = instantiate_config(
            config_type_path(root, context.metric.config_type),
            context.metric.config_type,
            context.metric.config,
            MetricConfig,
        )
        if not isinstance(config, MetricConfig):
            raise ValueError("expected a metric config")
        fetcher = RunFetcher(
            root,
            ArtifactStore(root, context.reader_store, targets=context.targets),
            str(context.run.source.repository),
        )
        inputs: dict[str, _ArtifactObject] = {}
        artifacts: dict[str, _ArtifactObject] = {}
        for binding, names in zip(
            context.dependencies, context.member_names, strict=True
        ):
            dependency = binding.dependency
            identity = ReuseInputIdentity(
                input_name=dependency.name,
                data_role=dependency.data_role,
                files=tuple(
                    ReuseFileIdentity(
                        relative_path=name, sha256=ref.sha256, bytes=ref.bytes
                    )
                    for name, ref in zip(names, binding.files, strict=True)
                ),
            )
            values = inputs if dependency.source == "input" else artifacts
            values[dependency.name] = reference_object(
                identity.files,
                tuple((ref, None) for ref in binding.files),
                fetcher.open,
            )
            # Each independent measurement still verifies every dependency.
            for ref in binding.files:
                fetcher.path(ref)
        with autocast_context(
            context.run.reproducibility,
            backend=backend_kind(effective_environment.compute),
        ):
            startup = observe_process_startup(
                initialization=initialization,
                reproducibility=context.run.reproducibility,
                backend=backend_kind(effective_environment.compute),
            )
            value = invoke_metric(
                callable_metric,
                _MetricInputs(
                    inputs=MappingProxyType(inputs),
                    artifacts=MappingProxyType(artifacts),
                    config=config,
                ),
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
            WorkerOutcome[MetricExecutionReceipt](error=f"{type(exc).__name__}: {exc}"),
        )
        return 1
    else:
        _write_result(
            context.result_path, WorkerOutcome[MetricExecutionReceipt](value=receipt)
        )
        return 0
    finally:
        if fetcher is not None:
            fetcher.close()
        readers.close()


if __name__ == "__main__":
    raise SystemExit(main())
