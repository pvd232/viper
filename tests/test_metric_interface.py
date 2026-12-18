"""Tests for project metric authoring, execution, and measurement output."""

import hashlib
import json
from copy import deepcopy
from dataclasses import replace
from fractions import Fraction
from pathlib import Path

import pytest
from pydantic import ValidationError

from tests.fixtures import metric_source, metric_spec
from viper import _methods, config, methods, metrics
from viper._verification.plan import verify_metric_signature
from viper.authoring import _compile_metric
from viper.benchmark import at_least
from viper.computations import Computation, Result
from viper.metrics import (
    FloatComparator,
    MetricDependency,
    MetricError,
    MetricSpec,
    StatefulMetric,
    compare_metric_values,
    is_recomputed_metric,
    load_metric,
    max,
    measure,
    observation,
    validate_metric_definition,
)


@observation
def mean_value(values: list[float]) -> float:
    """Return the arithmetic mean of the supplied observations."""
    return sum(values) / len(values)


@observation
class RunningMean(StatefulMetric):
    """Accumulate a scalar mean across training updates."""

    def __init__(self) -> None:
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


@pytest.mark.parametrize(
    "declaration", ["@metric", "@metric()", "@metric(specification=None)"]
)
def test_metric_without_specification(tmp_path: Path, declaration: str) -> None:
    """A Python-only metric freezes the existing optional array signature."""
    source = tmp_path / "unspecified.py"
    source.write_text(
        "from viper.metrics import metric\n"
        f"{declaration}\n"
        "def score(x: int) -> int:\n    return x\n"
    )
    fn = load_metric(source, "score")
    frozen = _compile_metric(tmp_path, measure(fn))
    assert "specification" not in frozen.model_dump()["signature"]
    assert MetricSpec.model_validate_json(frozen.model_dump_json()) == frozen
    verify_metric_signature(frozen, source.read_bytes())
    assert fn(3) == 3
    with pytest.raises(metrics.MetricError, match="Lean specification"):
        metrics.compile_many(fn)
    with pytest.raises(ValueError, match="signature"):
        metrics.check_source(
            source.read_bytes().replace(
                declaration.encode(), b"@metric(specification=spec)"
            ),
            frozen.implementation,
            frozen.signature,
        )


def test_unbound_metric_keeps_proof_requirements() -> None:
    """Reject unsupported declarations rather than silently dropping bindings."""
    assert observation is metrics.metric
    with pytest.raises(TypeError, match="rational"):
        metrics.metric(requires={})
    with pytest.raises(TypeError, match="rational"):
        metrics.metric(same_result=("a", "b"))
    with pytest.raises(TypeError, match="unsupported"):
        metrics.metric(specification=object())  # type: ignore[arg-type]


def test_decorators_define_stateless_and_stateful_metrics() -> None:
    """Match each declared mode to its function or accumulator shape."""
    assert mean_value.__viper_metric__.mode == "stateless"  # type: ignore[attr-defined]
    assert RunningMean.__viper_metric__.mode == "stateful"  # type: ignore[attr-defined]
    metric_value = RunningMean()
    metric_value.update(1.0)
    metric_value.update(3.0)
    assert metric_value.compute() == 2.0


def test_metric_modes_reject_the_wrong_implementation_shape() -> None:
    """Require every stateful implementation to derive from StatefulMetric."""
    with pytest.raises(MetricError, match="StatefulMetric"):
        observation(type("InvalidClass", (), {}))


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
        "def compute(*, config):\n"
        "    assert sys.modules[__name__].Observation is Observation\n"
        "    return Observation(float(config.value)).value\n",
        encoding="utf-8",
    )
    loaded = load_metric(implementation, "compute")
    options = config.MetricConfig.model_validate({"schema_version": 2, "value": 4.5})
    assert loaded(config=options) == 4.5


def test_frozen_metric_matches_decorator_metadata(tmp_path: Path) -> None:
    """Match the metric ID and mode declared in source and MetricSpec."""
    spec = metric_spec("accuracy", "evaluation")
    source = metric_source("accuracy", "evaluation")
    path = tmp_path / spec.implementation.path
    path.parent.mkdir(parents=True)
    path.write_bytes(source)

    validate_metric_definition(tmp_path, spec, committed_source=source)
    with pytest.raises(MetricError, match="decorator ID differs"):
        validate_metric_definition(
            tmp_path,
            spec.model_copy(update={"metric_id": "other_metric"}),
        )


@pytest.mark.parametrize("mode", ["stateless", "stateful"])
def test_reject_explicit_mode_in_pinned_source(tmp_path: Path, mode: str) -> None:
    """Pinning a source file cannot restore an obsolete decorator option."""
    spec = metric_spec("accuracy", "evaluation")
    source = metric_source("accuracy", "evaluation").replace(
        b"@observation(", f'@observation(mode="{mode}", '.encode()
    )
    path = tmp_path / spec.implementation.path
    path.parent.mkdir(parents=True)
    path.write_bytes(source)
    implementation = spec.implementation.model_copy(
        update={"bytes": len(source), "sha256": hashlib.sha256(source).hexdigest()}
    )
    with pytest.raises(TypeError, match="mode"):
        validate_metric_definition(
            tmp_path,
            spec.model_copy(update={"implementation": implementation}),
            committed_source=source,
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


def test_metric_comparator_applies_declared_tolerance() -> None:
    """Accept recomputed values within the declared absolute tolerance."""
    comparator = FloatComparator(mode="absolute", tolerance=0.01)

    assert compare_metric_values(1.0, 1.005, comparator)
    assert not compare_metric_values(1.0, 1.02, comparator)


def test_metric_drafts_freeze_through_public_constructors() -> None:
    """Build metric, objective, and criterion drafts from one decorated callable."""

    @observation
    def accuracy(predictions, *, config: config.MetricConfig) -> float:
        return float(predictions.read_text()) * float(config.model_dump()["value"])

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


def test_registered_kmeans() -> None:
    """Call the pinned Lean reference, including ties and the iteration limit."""
    fit = methods.kmeans
    assert isinstance(fit, Computation)
    assert deepcopy(fit) is fit
    assert fit.specification == "Methods.KMeans.fit" and fit.version == "1"
    assert "def fit " in fit.source
    result = fit([[0], [1]], [[0], [4]], max_iterations=3)
    assert isinstance(result, Result)
    assert result.assignments == (0, 0)
    assert result.centers == ((Fraction(1, 2),), (4,))
    assert result.inertia == Fraction(1, 2)
    assert result.iterations == 1 and result.converged
    with pytest.raises(ValueError):
        _ = result.ref
    tied = fit([[1]], [[0], [2]], max_iterations=0)
    assert tied.assignments == (0,) and not tied.converged
    moved = fit([[0], [4], [12]], [[0], [6]], max_iterations=1)
    assert moved.assignments == (0, 0, 1) and moved.inertia == 32
    with pytest.raises(ValueError):
        fit([[1], [2, 3]], [[0]], max_iterations=1)


def test_registered_scores() -> None:
    """Exercise direct scalar, structured and certified interval results."""
    mse = metrics.mean_squared_error
    assert mse([0, 1, 2], [1, 1, 2]).payload == Fraction(1, 3)
    assert mse([0.1], [0]).payload == Fraction(0.1) ** 2
    with pytest.raises(ValueError):
        mse([], [])
    with pytest.raises(ValueError):
        mse([0], [1, 2])
    score = metrics.silhouette_score
    points = [[0], [1], [4]]
    fit = methods.kmeans(points, [[0], [4]], max_iterations=3)
    assert score(points, fit.assignments).payload == Fraction(17, 36)
    square = score([[0, 0], [0, 1], [1, 0], [1, 1]], [0, 0, 1, 1])
    lo, hi = square.bounds
    assert 0 < lo < hi < 1 and float(lo) == square.value == float(hi)
    assert (3 - lo) ** 2 > 8 > (3 - hi) ** 2
    for labels in ([0, 0, 0], [0, 1, 2], [0, 1]):
        with pytest.raises(ValueError):
            score(points, labels)


def test_registered_packets() -> None:
    """Bind arguments by name and reject changed encodings before replay."""
    fit = methods.kmeans
    points = [[Fraction(1, 3)]]
    data = fit.encode(max_iterations=2, initial_centers=[[1]], points=points)
    assert tuple(json.loads(data)) == fit.inputs
    assert data == fit.encode(points, [[1]], max_iterations=2)
    assert fit.replay(data).centers == ((Fraction(1, 3),),)
    for bad in (data + b" ", data.replace(b'["1","3"]', b'["2","6"]')):
        with pytest.raises(ValueError):
            fit.replay(bad)
    with pytest.raises(TypeError):
        fit([[True]], [[0]], max_iterations=1)
    with pytest.raises(ValueError):
        fit([[float("inf")]], [[0]], max_iterations=1)


def test_registered_method_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reject an observation alias, a forged project declaration and source edits."""

    def custom(x: float) -> float:
        return x

    with pytest.raises(ValueError, match="reserved"):
        observation(metric_id="k_means")(custom)
    with pytest.raises(ValueError, match="reserved"):
        metrics.metric(
            specification=metrics.RationalSpec(
                root=tmp_path,
                module="Local",
                definition="Methods.KMeans.fit",
                inputs=("x",),
                sha256="0" * 64,
            )
        )(custom)
    with pytest.raises(ValueError, match="registered"):
        replace(methods.kmeans)([[1]], [[0]], max_iterations=1)
    edited = tmp_path / "KMeans.lean"
    edited.write_text(methods.kmeans.source + "\n")
    monkeypatch.setattr(_methods, "packaged", lambda _: edited)
    with pytest.raises(ValueError, match="changed"):
        methods.kmeans([[1]], [[0]], max_iterations=1)


def test_compile_registered_mse() -> None:
    """Bind an exact expression to MSE and reject changes in syntax or signature."""

    @metrics.metric(specification=metrics.mean_squared_error)
    def mse(predictions, targets):
        """An ordinary spelling of the supported expression."""
        return ((predictions - targets) ** 2).mean()

    @metrics.metric(specification=metrics.mean_squared_error)
    def wrong_operation(predictions, targets):
        return ((predictions + targets) ** 2).mean()

    @metrics.metric(specification=metrics.mean_squared_error)
    def wrong_order(targets, predictions):
        return ((predictions - targets) ** 2).mean()

    @metrics.metric(specification=metrics.mean_squared_error)
    def wrong_axis(predictions, targets):
        return ((predictions - targets) ** 2).mean(axis=0)

    @metrics.metric(specification=metrics.mean_squared_error)
    def wrong_power(predictions, targets):
        return ((predictions - targets) ** 2.0).mean()

    @metrics.metric(specification=metrics.mean_squared_error)
    def changed_input(predictions, targets):
        predictions = targets
        return ((predictions - targets) ** 2).mean()

    metrics.compile(mse)
    for invalid in (
        wrong_operation,
        wrong_order,
        wrong_axis,
        wrong_power,
        changed_input,
    ):
        with pytest.raises(ValueError):
            metrics.compile(invalid)
