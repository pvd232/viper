"""Tests for project metric authoring, execution, and measurement output."""

import hashlib
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from tests.fixtures import metric_source, metric_spec
from viper import config, metrics
from viper.benchmark import at_least
from viper.metrics import (
    FloatComparator,
    MeasurementSink,
    MetricContext,
    MetricDependency,
    MetricError,
    MetricSpec,
    StatefulMetric,
    compare_metric_values,
    is_recomputed_metric,
    load_metric,
    max,
    measure,
    metric,
    validate_metric_definition,
)
from viper.references import CallableRef


@metric(metric_id="mean_value", mode="stateless")
def mean_value(context: MetricContext) -> float:
    """Return the frozen scalar supplied through metric parameters."""
    return float(context.config.model_dump()["value"])


@metric(metric_id="running_mean", mode="stateful")
class RunningMean(StatefulMetric):
    """Accumulate a scalar mean across training updates."""

    def __init__(self, _context: MetricContext) -> None:
        """Initialize an empty accumulator."""
        self.total = 0.0
        self.count = 0

    def update(self, value: float) -> None:
        """Add one scalar observation."""
        self.total += value
        self.count += 1

    def compute(self) -> float:
        """Return the accumulated arithmetic mean."""
        return self.total / self.count


def test_metric_dependency_uses_data_role_in_schema_and_serialization() -> None:
    """Expose the same role field in Python, stored declarations, and JSON Schema."""
    dependency = MetricDependency(
        source="artifact", name="predictions", data_role="test"
    )
    payload = {"source": "artifact", "name": "predictions", "data_role": "test"}
    assert dependency.model_dump() == payload
    assert (
        MetricDependency.model_validate_json(dependency.model_dump_json()) == dependency
    )
    schema = MetricDependency.model_json_schema()
    assert set(schema["properties"]) == set(payload)
    assert "data_role" in schema["required"]


def test_decorators_define_stateless_and_stateful_metrics() -> None:
    """Match each declared mode to its function or accumulator shape."""
    assert mean_value.__viper_metric__.mode == "stateless"  # type: ignore[attr-defined]
    assert RunningMean.__viper_metric__.mode == "stateful"  # type: ignore[attr-defined]
    metric_value = RunningMean(MetricContext(config=config.MetricConfig()))
    metric_value.update(1.0)
    metric_value.update(3.0)
    assert metric_value.compute() == 2.0


def test_metric_modes_reject_the_wrong_implementation_shape() -> None:
    """Require stateful classes and stateless functions."""
    with pytest.raises(MetricError, match="stateful metrics must subclass"):

        @metric(metric_id="invalid_function", mode="stateful")
        def invalid_function(_context: MetricContext) -> float:
            return 0.0

    with pytest.raises(MetricError, match="stateless metrics must be functions"):

        @metric(metric_id="invalid_class", mode="stateless")
        class InvalidClass(StatefulMetric):
            def __init__(self, _context: MetricContext) -> None:
                pass

            def update(self, value: float) -> None:
                pass

            def compute(self) -> float:
                return 0.0


@pytest.mark.parametrize(
    ("stateful", "duplicates", "has_dependency", "has_comparator", "message"),
    [
        (False, True, True, True, "dependencies must be unique"),
        (True, False, True, False, "stateful metrics do not declare"),
        (True, False, False, True, "stateful metrics do not declare"),
        (False, False, True, False, "require dependencies and a comparator"),
        (False, False, False, True, "require dependencies and a comparator"),
    ],
)
def test_metric_lifecycle_rejections_match_authoring_and_protocol(
    stateful,
    duplicates,
    has_dependency,
    has_comparator,
    message,
) -> None:
    """Preserve the predicates and boundary-specific exception classes."""
    dependency = MetricDependency(
        source="artifact", name="predictions", data_role="test"
    )
    dependencies = (
        (dependency, dependency)
        if duplicates
        else ((dependency,) if has_dependency else ())
    )
    comparator = FloatComparator() if has_comparator else None
    with pytest.raises(MetricError, match=message):
        measure(
            RunningMean if stateful else mean_value,
            dependencies=dependencies,
            comparator=comparator,
        )
    payload = metric_spec("accuracy", "evaluation").model_dump(mode="json")
    payload.update(
        mode="stateful" if stateful else "stateless",
        dependencies=dependencies,
        comparator=comparator,
    )
    with pytest.raises(ValidationError, match=message):
        MetricSpec.model_validate(payload)


def test_metric_loader_invokes_top_level_symbol(tmp_path: Path) -> None:
    """Load and invoke a metric from one selected repository-relative file."""
    implementation = tmp_path / "project_metric.py"
    implementation.write_text(
        "from __future__ import annotations\n"
        "from dataclasses import dataclass\n"
        "import sys\n"
        "@dataclass\n"
        "class Observation:\n"
        "    value: float\n"
        "def compute(context):\n"
        "    assert sys.modules[__name__].Observation is Observation\n"
        "    return Observation(float(context.config.value)).value\n",
        encoding="utf-8",
    )
    loaded = load_metric(implementation, "compute")
    context = MetricContext(
        config=config.MetricConfig.model_validate({"schema_version": 2, "value": 4.5})
    )

    assert loaded(context) == 4.5


def test_frozen_metric_matches_decorator_metadata(tmp_path: Path) -> None:
    """Match the metric ID and mode declared in source and MetricSpec."""
    source = (
        b"from viper.metrics import metric\n\n"
        b'@metric(metric_id="accuracy", mode="stateless")\n'
        b"def compute(context):\n"
        b"    return 1.0\n"
    )
    path = tmp_path / "accuracy.py"
    path.write_bytes(source)
    spec = MetricSpec(
        config_type=config.type_ref(config.MetricConfig),
        metric_id="accuracy",
        implementation=CallableRef(
            path="accuracy.py",
            symbol="compute",
            sha256=hashlib.sha256(source).hexdigest(),
            bytes=len(source),
        ),
        config=config.MetricConfig(),
        mode="stateless",
        dependencies=(
            MetricDependency(
                source="artifact",
                name="predictions",
                data_role="test",
            ),
        ),
        comparator=FloatComparator(),
    )

    validate_metric_definition(tmp_path, spec, committed_source=source)
    with pytest.raises(MetricError, match="decorator ID differs"):
        validate_metric_definition(
            tmp_path,
            spec.model_copy(update={"metric_id": "other_metric"}),
        )


def test_metric_validation_rejects_changed_source_before_import(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Keep Git equality and frozen-byte validation ahead of execution."""
    spec = metric_spec("accuracy", "evaluation")
    source = metric_source("accuracy", "evaluation")
    path = tmp_path / spec.implementation.path
    path.parent.mkdir(parents=True)
    path.write_bytes(source)

    def unexpected_import(*args: object, **kwargs: object) -> None:
        """Fail if invalid source reaches the module loader."""
        pytest.fail("invalid metric source was imported")

    monkeypatch.setattr(metrics, "load_metric_object", unexpected_import)
    with pytest.raises(MetricError, match="differs from committed source"):
        validate_metric_definition(tmp_path, spec, committed_source=source + b"x")
    path.write_bytes(source + b"x")
    with pytest.raises(MetricError, match="byte count differs"):
        validate_metric_definition(tmp_path, spec, committed_source=source)
    path.write_bytes(b"x" + source[1:])
    with pytest.raises(MetricError, match="SHA-256 differs"):
        validate_metric_definition(tmp_path, spec, committed_source=source)


def test_measurement_sink_writes_verifier_compatible_jsonl(tmp_path: Path) -> None:
    """Write one complete Measurement row and synchronize its bytes."""
    path = tmp_path / "evaluate.mean_value.jsonl"
    sink = MeasurementSink(
        path,
        run_id="01JABCDEFGHJKMNPQRSTVWXYZ0",
        attempt_id=1,
        stage_id="evaluate",
        metric_id="mean_value",
    )

    measurement = sink.append(2.5)
    row = json.loads(path.read_text(encoding="utf-8"))

    assert measurement.value == 2.5
    assert row["metric_id"] == "mean_value"


def test_metric_comparator_applies_declared_tolerance() -> None:
    """Accept recomputed values within the declared absolute tolerance."""
    comparator = FloatComparator(mode="absolute", tolerance=0.01)

    assert compare_metric_values(1.0, 1.005, comparator)
    assert not compare_metric_values(1.0, 1.02, comparator)


def test_metric_drafts_freeze_through_public_constructors() -> None:
    """Build metric, objective, and criterion drafts from one decorated callable."""

    @metric(metric_id="accuracy", mode="stateless")
    def accuracy(context: MetricContext[config.MetricConfig]) -> float:
        return float(context.config.model_dump()["value"])

    draft = measure(
        accuracy,
        config=config.MetricConfig.model_validate({"value": 0.9}),
        dependencies=(
            MetricDependency(
                source="artifact",
                name="predictions",
                data_role="test",
            ),
        ),
        comparator=FloatComparator(),
    )
    recorded = measure(mean_value, config=config.MetricConfig())
    stateful = measure(RunningMean, config=config.MetricConfig())

    assert is_recomputed_metric(draft)
    assert not is_recomputed_metric(recorded)
    assert not is_recomputed_metric(stateful)
    assert max(draft).metric == draft
    assert at_least(draft, 0.8).threshold == 0.8
    assert draft.implementation is accuracy
