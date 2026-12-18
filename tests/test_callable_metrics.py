"""Bind stage metrics to the exact declared functions while preserving stored IDs."""

import hashlib
from pathlib import Path

import pytest

from viper._verification.plan import verify_metric_signature
from viper.authoring import _compile_metric
from viper.config import BuildConfig, MetricConfig
from viper.metrics import (
    MeasurementSink,
    MetricError,
    MetricHandle,
    MetricSpec,
    RecordedMetric,
    StatefulMetric,
    _MetricInputs,
    bind_stage_metric,
    load_metric_object,
    measure,
    metric,
    metric_definition,
    recorded_value,
)
from viper.stages import StageContext, StageImplementationRef, load_stage_callable


def _sink(root: Path, metric_id: str) -> MeasurementSink:
    return MeasurementSink(
        root / "measured.jsonl",
        run_id="01JABCDEFGHJKMNPQRSTVWXYZ0",
        attempt_id=1,
        stage_id="measure",
        metric_id=metric_id,
    )


@pytest.mark.parametrize(
    "declaration", ["@metric", "@metric()", '@metric(metric_id="stable")']
)
@pytest.mark.parametrize("separate", [False, True])
def test_call_by_declaration(tmp_path: Path, declaration: str, separate: bool) -> None:
    """Honor the actual stage import and reject a copied name or a second import."""
    metric_source = f"""from viper.metrics import metric

{declaration}
def score(x):
    return x + 1
"""
    filename = "scores.py" if separate else "study.py"
    if separate:
        (tmp_path / filename).write_text(metric_source)
    stage_source = (
        "from scores import score as chosen\n"
        if separate
        else metric_source + "\nchosen = score\n"
    )
    stage_source += """from viper.config import BuildConfig
from viper.stages import build

@build(config=BuildConfig)
def run(context):
    context.metrics[chosen].record(2.0, step=4)
"""
    path = tmp_path / "study.py"
    path.write_text(stage_source)
    raw = path.read_bytes()
    stage = load_stage_callable(
        path,
        StageImplementationRef(
            path=path.name,
            symbol="run",
            sha256=hashlib.sha256(raw).hexdigest(),
            bytes=len(raw),
        ),
        import_root=tmp_path,
    )
    score = stage.__globals__["chosen"]
    frozen = _compile_metric(tmp_path, measure(score))
    spec = MetricSpec.model_validate_json(frozen.model_dump_json())
    verify_metric_signature(spec, (tmp_path / filename).read_bytes())
    assert spec.metric_id == ("stable" if "stable" in declaration else "score")
    assert spec.mode == "stateless"
    sink = _sink(tmp_path, spec.metric_id)
    handle = bind_stage_metric(
        tmp_path, spec, sink, _MetricInputs(MetricConfig()), stage_function=stage
    )
    context = StageContext(BuildConfig(), {}, {}, {score: handle}, {})
    assert tuple(context.metrics) == (score,)
    alias = score
    assert context.metrics[alias] is handle
    clone = load_metric_object(tmp_path / filename, "score")
    for invalid in (spec.metric_id, clone):
        with pytest.raises(KeyError):
            context.metrics[invalid].record(42)
    assert not sink.path.exists()
    stage(context)
    row = RecordedMetric.model_validate_json(sink.path.read_bytes())
    assert row.fields[0][0] == spec.metric_id
    assert row.producer.step == 4
    assert recorded_value(row) == 3.0


def test_accumulator_identity(tmp_path: Path) -> None:
    """A class requests one accumulator and requires no lifecycle switch."""

    @metric
    class RunningMean(StatefulMetric):
        def __init__(self):
            self.samples = []

        def update(self, x):
            self.samples.append(x)

        def compute(self):
            return sum(self.samples) / len(self.samples)

    definition = metric_definition(RunningMean)
    assert (definition.metric_id, definition.mode) == ("running_mean", "stateful")
    sink = _sink(tmp_path, definition.metric_id)
    handle = MetricHandle(RunningMean, sink, _MetricInputs(MetricConfig()))
    context = StageContext(BuildConfig(), {}, {}, {RunningMean: handle}, {})
    context.metrics[RunningMean].update(1)
    context.metrics[RunningMean].update(5)
    assert recorded_value(context.metrics[RunningMean].record()) == 3
    with pytest.raises(KeyError):
        context.metrics["running_mean"].record()


def test_reject_ambiguous_registry(tmp_path: Path) -> None:
    """One stored identifier can only bind one implementation in a stage."""

    @metric(metric_id="score")
    def left(x):
        return x

    @metric(metric_id="score")
    def right(x):
        return -x

    config = _MetricInputs(MetricConfig())
    sink = _sink(tmp_path, "score")
    a, b = MetricHandle(left, sink, config), MetricHandle(right, sink, config)
    with pytest.raises(MetricError, match="duplicate stage metric"):
        StageContext(BuildConfig(), {}, {}, {left: a, right: b}, {})
    for wrong in (right, "score"):
        with pytest.raises(MetricError, match="metric key"):
            StageContext(BuildConfig(), {}, {}, {wrong: a}, {})
    assert not sink.path.exists()
