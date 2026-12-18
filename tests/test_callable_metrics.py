"""Bind stage metrics to the exact declared functions while preserving stored IDs."""

import hashlib
import os
import py_compile
from pathlib import Path
from typing import Any, cast

import numpy as np
import pytest

from viper import metrics as public_metrics
from viper import publication
from viper._metric_records import stage_results
from viper._verification.plan import verify_metric_signature
from viper.authoring import _compile_metric
from viper.config import BuildConfig, MetricConfig
from viper.evidence import VerificationError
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
    metric_definition,
    observation,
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
    "declaration",
    [
        "@observation",
        "@observation()",
        '@observation(metric_id="stable")',
        "@metric",
        "@metric()",
        '@metric(metric_id="stable")',
    ],
)
@pytest.mark.parametrize("separate", [False, True])
@pytest.mark.usefixtures("metric_workspace")
def test_call_by_declaration(tmp_path: Path, declaration: str, separate: bool) -> None:
    """Honor the actual stage import and reject a copied name or a second import."""
    metric_source = f"""from viper.metrics import metric, observation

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
    context.metrics[chosen].evaluate(2.0, step=4)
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
            context.metrics[cast(Any, invalid)].evaluate(42)
    assert not sink.path.exists()
    stage(context)
    row = RecordedMetric.model_validate_json(sink.path.read_bytes())
    assert public_metrics.recorded_id(row) == spec.metric_id
    assert row.fields[0][0] == "value"
    assert row.producer.step == 4
    assert recorded_value(row) == 3.0


@pytest.mark.usefixtures("metric_workspace")
def test_plain_metric_native_policy(tmp_path: Path) -> None:
    """Unsupported calls keep their native status through reload and publication."""

    @public_metrics.metric
    def score(x):
        return np.abs(x).mean()

    sink = _sink(tmp_path, "score")
    handle = MetricHandle(score, sink, _MetricInputs(MetricConfig()))
    x = np.array([-1, 3], dtype=np.float32)
    with pytest.raises(MetricError, match="unsupported_operation"):
        handle.evaluate(x, require_certified=True)
    assert not sink.path.exists()
    result = handle.evaluate(x)
    loaded = public_metrics.load(result.ref)
    assert (loaded.value, loaded.status, loaded.reason) == (
        2.0,
        "native",
        "unsupported_operation",
    )
    with pytest.raises(VerificationError, match="requires a Lean specification"):
        publication.verify_result(computation=score, result=loaded)


@pytest.mark.usefixtures("metric_workspace")
def test_accumulator_identity(tmp_path: Path) -> None:
    """A class requests one accumulator and requires no lifecycle switch."""

    @observation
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
    assert context.metrics[RunningMean].evaluate().value == 3
    with pytest.raises(KeyError):
        context.metrics[cast(Any, "running_mean")].evaluate()


def test_reject_ambiguous_registry(tmp_path: Path) -> None:
    """One stored identifier can only bind one implementation in a stage."""

    @observation(metric_id="score")
    def left(x):
        return x

    @observation(metric_id="score")
    def right(x):
        return -x

    config = _MetricInputs(MetricConfig())
    sink = _sink(tmp_path, "score")
    a, b = MetricHandle(left, sink, config), MetricHandle(right, sink, config)
    with pytest.raises(MetricError, match="duplicate stage metric"):
        StageContext(BuildConfig(), {}, {}, {left: a, right: b}, {})
    for wrong in (right, "score"):
        with pytest.raises(MetricError, match="metric key"):
            StageContext(BuildConfig(), {}, {}, {cast(Any, wrong): a}, {})
    assert not sink.path.exists()


@pytest.mark.parametrize("member", ["update", "compute", "compute_code", "source"])
@pytest.mark.usefixtures("metric_workspace")
def test_stateful_declaration_pinned_at_entry(tmp_path: Path, member: str) -> None:
    """Reject changed methods before executing an update or persisting a value."""
    path = tmp_path / "state.py"
    path.write_text("""from viper.metrics import observation, StatefulMetric

@observation
class Mean(StatefulMetric):
    def update(self, value):
        self.total = value

    def compute(self):
        return self.total
""")
    fn = load_metric_object(path, "Mean")
    spec = _compile_metric(tmp_path, measure(fn))
    verify_metric_signature(spec, path.read_bytes())
    sink = _sink(tmp_path, "mean")
    handle = bind_stage_metric(tmp_path, spec, sink, _MetricInputs(MetricConfig()))
    handle.update(3)

    def substituted(self, *args):
        raise AssertionError("changed method executed")

    if member == "source":
        path.write_text(path.read_text() + "\n# changed\n")
    elif member == "compute_code":
        assert isinstance(handle._implementation, type)
        assert issubclass(handle._implementation, StatefulMetric)
        handle._implementation.compute.__code__ = substituted.__code__
    else:
        setattr(handle._implementation, member, substituted)

    with pytest.raises(MetricError, match="changed after binding"):
        if member == "update":
            handle.update(4)
        else:
            handle.evaluate()
    assert not sink.path.exists()


@pytest.mark.parametrize("stage", ["direct", "same_file", "import"])
def test_stale_bytecode_cannot_replace_source(tmp_path: Path, stage: str) -> None:
    """Same timestamp and source length must never authorize a cached program."""
    path = tmp_path / "scores.py"
    source = """from viper.metrics import observation
from viper.config import BuildConfig
from viper.stages import build

@observation
def score(x):
    return x + 1

@build(config=BuildConfig)
def run(context):
    context.metrics[score].evaluate(1)
"""
    path.write_text(source)
    timestamp = path.stat().st_mtime_ns
    py_compile.compile(
        str(path),
        doraise=True,
        invalidation_mode=py_compile.PycInvalidationMode.TIMESTAMP,
    )
    path.write_text(source.replace("x + 1", "x + 9"))
    os.utime(path, ns=(timestamp, timestamp))
    raw = path.read_bytes()
    fn = load_metric_object(path, "score")
    assert fn(1) == 10
    spec = _compile_metric(tmp_path, measure(fn))
    function = None
    if stage != "direct":
        if stage == "import":
            path = tmp_path / "stage.py"
            path.write_text(
                "from scores import score\nfrom viper.stages import build\n"
                "from viper.config import BuildConfig\n"
                "@build(config=BuildConfig)\n"
                "def run(context):\n"
                "    context.metrics[score].evaluate(1)\n"
            )
            raw = path.read_bytes()
        function = load_stage_callable(
            path,
            StageImplementationRef(
                path=path.name,
                symbol="run",
                sha256=hashlib.sha256(raw).hexdigest(),
                bytes=len(raw),
            ),
            import_root=tmp_path,
        )
    handle = bind_stage_metric(
        tmp_path,
        spec,
        _sink(tmp_path, "score"),
        _MetricInputs(MetricConfig()),
        stage_function=function,
    )
    with stage_results(tmp_path):
        handle.evaluate(1)
    row = RecordedMetric.model_validate_json((tmp_path / "measured.jsonl").read_bytes())
    assert recorded_value(row) == 10
