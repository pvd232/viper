"""Exercise direct recorded values, file dependencies and frozen metric config."""

from pathlib import Path

import pytest

from viper import metrics
from viper._file_identity import identify_path
from viper._metric_signature import ArraySignature
from viper.artifact_values import _FileObject
from viper.authoring import _compile_metric
from viper.config import MetricConfig
from viper.metrics import (
    FloatComparator,
    MeasurementSink,
    MetricDependency,
    MetricError,
    MetricHandle,
    MetricSpec,
    StatefulMetric,
    _MetricInputs,
    bind_stage_metric,
    invoke_metric,
    load_metric_object,
    measure,
    observation,
)


class Scale(MetricConfig):
    """Configure a fixed multiplicative factor."""

    factor: float


def _sink(root: Path) -> MeasurementSink:
    return MeasurementSink(
        root / "measurements.jsonl",
        run_id="01JABCDEFGHJKMNPQRSTVWXYZ0",
        attempt_id=1,
        stage_id="measure",
        metric_id="score",
    )


@pytest.mark.usefixtures("metric_workspace")
def test_direct_values_with_frozen_config(tmp_path: Path) -> None:
    """Bind one frozen keyword-only config independently of ordinary arguments."""
    path = tmp_path / "study.py"
    path.write_text("""from viper.metrics import observation
from viper.config import MetricConfig

class Scale(MetricConfig):
    factor: float

@observation
def score(a: tuple[float, ...], b: list[float], offset: float = 0.0, *, config: Scale):
    return (sum(a) + sum(b)) * config.factor + offset
""")
    fn = load_metric_object(path, "score")
    config = fn.__globals__["Scale"](factor=3)
    spec = _compile_metric(tmp_path, measure(fn, config=config))
    sink = _sink(tmp_path)
    handle = bind_stage_metric(tmp_path, spec, sink, _MetricInputs(config))
    with pytest.raises(MetricError, match="config is frozen"):
        handle.evaluate((2.0,), [3.0], config=Scale(factor=4))
    assert not sink.path.exists()
    assert handle.evaluate((2.0,), [3.0]).value == 15.0


@pytest.mark.usefixtures("metric_workspace")
def test_configured_stateful_constructor(tmp_path: Path) -> None:
    """Provide only the declared config to an accumulator, exactly once."""

    @observation
    class Running(StatefulMetric):
        def __init__(self, *, config: Scale):
            self.factor = config.factor
            self.total = 0

        def update(self, x):
            self.total += x * self.factor

        def compute(self):
            return self.total

    handle = MetricHandle(Running, _sink(tmp_path), _MetricInputs(Scale(factor=2)))
    handle.update(2)
    handle.update(3)
    assert handle.evaluate().value == 10.0


def test_file_bindings_checked_before_entry(tmp_path: Path) -> None:
    """Input and artifact bindings share one unambiguous Python namespace."""
    path = tmp_path / "study.py"
    path.write_text("""from viper.metrics import observation
from viper.artifact_values import Readable
from viper.config import MetricConfig

@observation
def score(prior: Readable, model: Readable, *, config: MetricConfig):
    return (float(model.read_text()) - float(prior.read_text())) * config.factor
""")
    fn = load_metric_object(path, "score")
    config = MetricConfig.model_validate({"factor": 3})
    draft = measure(
        fn,
        config=config,
        dependencies=(
            MetricDependency(source="artifact", name="model", data_role="test"),
            MetricDependency(source="input", name="prior", data_role="test"),
        ),
        comparator=FloatComparator(),
    )
    spec = _compile_metric(tmp_path, draft)
    assert isinstance(spec.signature, ArraySignature)
    assert spec.signature.names == ("prior", "model", "config")
    prior, model = tmp_path / "prior", tmp_path / "model"
    prior.write_text("2")
    model.write_text("6")
    context = _MetricInputs(
        config,
        inputs={
            "prior": _FileObject(identify_path(prior)[0], lambda: prior.open("rb"))
        },
        artifacts={
            "model": _FileObject(identify_path(model)[0], lambda: model.open("rb"))
        },
    )
    assert invoke_metric(fn, context) == 12
    for name in ("model", "unknown", "config"):
        changed = spec.model_dump()
        changed["dependencies"][1]["name"] = name
        with pytest.raises(ValueError, match="dependency names"):
            MetricSpec.model_validate(changed)


def test_context_import_is_removed(tmp_path: Path) -> None:
    """Workspace code cannot import the removed metric context."""
    path = tmp_path / "legacy.py"
    path.write_text("""from viper.metrics import MetricContext, observation

@observation
def score(c: MetricContext):
    return c.config.factor
""")
    assert not hasattr(metrics, "MetricContext")
    with pytest.raises(ImportError, match="MetricContext"):
        load_metric_object(path, "score")


@pytest.mark.parametrize(
    "source",
    (
        'def score(c: "MetricContext"):\n    return 1.0',
        """class score(StatefulMetric):
    def __init__(self, context):
        raise AssertionError("constructor must not run")

    def update(self, x):
        pass

    def compute(self):
        return 1.0""",
    ),
)
def test_no_injected_context_for_new_declarations(tmp_path: Path, source: str) -> None:
    """Reject old calling conventions before entering a new metric."""
    path = tmp_path / "study.py"
    path.write_text(
        f"from viper.metrics import StatefulMetric, observation\n@observation\n{source}"
    )
    fn = load_metric_object(path, "score")
    with pytest.raises(MetricError, match="signature"):
        _compile_metric(tmp_path, measure(fn))
