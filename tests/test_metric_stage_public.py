"""Exercise the public workflow through the actual declared-access worker."""

from collections import Counter
from pathlib import Path

import numpy as np
import pytest

from tests.test_documentation_workflows import run_documented_script
from viper import _metric_numpy, _metric_records, metrics
from viper import _portable_rational_graph as graph
from viper.config import MetricConfig
from viper.evidence import VerificationError


def test_named_stage_and_catalog(tmp_path: Path) -> None:
    """The same occurrence survives recording, stage exit and catalog indexing."""
    run_documented_script(
        tmp_path,
        "named_stage",
        """
import numpy as np
from numpy.typing import NDArray
from viper import execution, metrics
from viper.authoring import stage, plan, input
from viper.config import BuildConfig
from viper.outputs import output
from viper.roles import DataRole
from viper.stages import build, StageContext
from examples.workflow_functions import load_text

@metrics.metric
def pair_score(x: NDArray[np.float32], y: NDArray[np.float32]):
    a, b = x.mean(axis=0), y.mean(axis=0)
    return {"dot": a @ b, "twice": (a @ b) * 2}

@metrics.metric
def scalar_score(x: NDArray[np.float32], y: NDArray[np.float32]):
    return x.mean(axis=0) @ y.mean(axis=0)

@build(config=BuildConfig)
def calculate(context: StageContext[BuildConfig]) -> None:
    source=context.input_file("matrix")
    assert not hasattr(source, "identity")
    data=source.read_bytes()
    groups=metrics.select_rows((data[:4],data[4:]),columns=("x",),
        selections={"x":(0,),"y":(1,)},source="matrix")
    result=context.metrics[pair_score].evaluate(**groups,epoch=1,step=2,require_certified=True)
    assert result["dot"]==4 and result.exact("twice")==8
    assert (result.metric_id, result.epoch, result.step)==("pair_score",1,2)
    repeated=[context.metrics[scalar_score].evaluate(**groups,epoch=1,step=2)
              for _ in range(2)]
    assert repeated[0].ref!=repeated[1].ref
    assert all(r.exact("value")==4 for r in repeated)
    context.outputs["score"].write_text(result.ref.model_dump_json())

selected=stage(calculate,stage_id="measure",file_access="declared",
    inputs=(input("matrix",path="matrix.bin",data_role=DataRole.TRAIN),),
    outputs={"score":output(relative_path="score.txt",loader=load_text,data_role=DataRole.TRAIN)},
    metrics=(metrics.measure(pair_score),metrics.measure(scalar_score)))
""",
        """
from viper.catalog import Catalog
from viper.metrics import RecordedMetric, stage_recording
from pathlib import Path

import pytest
from collections import Counter
import numpy as np
from viper import metrics, _metric_records, _portable_rational_graph as graph
from viper.evidence import VerificationError
outcome=execution.run(plan(stage=selected))
assert outcome.status=="succeeded",str(outcome.latest_attempt)[-2200:]
files=outcome.latest_attempt.measurement_files
assert len(files)==2
entries=[stage_recording(RecordedMetric.model_validate_json(line))
         for file in files
         for line in Path(file.stored_at.path).read_bytes().splitlines()]
assert len(entries)==3
assert all(entry.observation.status=="certified" for entry in entries)
ref,=[e.ref for e in entries if e.metric_id=="pair_score"]
named=metrics.load(ref)
assert named.exact("dot")==4
assert (named.metric_id,named.epoch,named.step)==("pair_score",1,2)
with pytest.raises(ValueError,match="named"):
    _=named.bits
changed=named.model_copy(update={"fields":named.fields[::-1]})
assert changed.status=="unverified"
assert (changed.metric_id,changed.epoch,changed.step)==(None,None,None)
catalog=Catalog()
items=catalog.measurements().items
item,=[i for i in items if i.metric_id=="pair_score"]
assert item.citation==ref and item.value=={"dot":4.0,"twice":8.0}
assert catalog.resolve(item.citation)==metrics.load(ref)
rows=sorted((i for i in items if i.metric_id=="scalar_score"),key=lambda i:i.position)
assert [(r.position,r.epoch,r.step,r.value) for r in rows]==[(0,1,2,4.),(1,1,2,4.)]
refs=[e.ref for e in entries if e.metric_id=="scalar_score"]
assert [r.citation for r in rows]==refs
left,right=(metrics.load(r.citation) for r in rows)
assert left.exact("value")==right.exact("value")==4
assert left.producer!=right.producer
assert left.bits==right.bits==0x4010000000000000
assert (left.metric_id,left.epoch,left.step)==("scalar_score",1,2)
assert set(left.model_dump())=={"producer","fields"}
changed=left.model_copy(update={"producer":right.producer})
assert changed.status=="unverified"
assert (changed.metric_id,changed.epoch,changed.step)==(None,None,None)
""",
        files={"matrix.bin": "\x00\x00\x00@" * 2},
    )


@pytest.mark.usefixtures("metric_workspace")
def test_recording_metadata(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Recover native scalar bits and reject invalid occurrence coordinates."""

    def reading(x):
        return x

    sink = metrics.MeasurementSink(
        tmp_path / "readings",
        run_id="01JABCDEFGHJKMNPQRSTVWXYZ0",
        attempt_id=1,
        stage_id="train",
        metric_id="loss",
    )
    handle = metrics.MetricHandle(reading, sink, metrics._MetricInputs(MetricConfig()))
    result = handle.evaluate(-0.0, epoch=0, step=42)
    assert result.bits == 1 << 63 and result.status == "native"
    saved = metrics.load(result.ref)
    assert saved.ref == result.ref
    assert result.model_dump() == saved.model_dump()
    assert saved.status == "native" and saved.bits == 1 << 63
    assert (saved.metric_id, saved.epoch, saved.step) == ("loss", 0, 42)
    assert set(saved.model_dump()) == {"producer", "fields"}
    altered = saved.model_copy(update={"fields": (("value", float(1 << 63)),)})
    assert altered.fields == saved.fields and altered.status == "unverified"
    with pytest.raises(ValueError, match="unchanged"):
        _ = altered.ref
    assert (altered.metric_id, altered.epoch, altered.step) == (None, None, None)
    coordinates = _metric_records._coordinates
    monkeypatch.setattr(
        _metric_records,
        "_coordinates",
        lambda records, stage: coordinates(records, (*stage[:4], -1, *stage[5:])),
    )
    forged = handle.evaluate(1.0, step=1).ref
    with pytest.raises(VerificationError, match="stage recording"):
        metrics.load(forged)


@pytest.mark.usefixtures("metric_workspace")
def test_log_observes_once_without_reload(tmp_path, monkeypatch):
    """Identical observed and computed scalars retain distinct provenance."""
    calls = []

    def loss(prediction, target):
        calls.append(1)
        return (prediction - target) ** 2

    sink = metrics.MeasurementSink(
        tmp_path / "observations",
        run_id="01JABCDEFGHJKMNPQRSTVWXYZ0",
        attempt_id=1,
        stage_id="train",
        metric_id="loss",
    )
    handle = metrics.MetricHandle(loss, sink, metrics._MetricInputs(MetricConfig()))
    assert not hasattr(handle, "record")
    value = loss(3.0, 1.0)
    with monkeypatch.context() as patch:
        patch.setattr(_metric_records, "load", lambda *a: pytest.fail("storage reload"))
        observed = handle.log(value, epoch=2, step=3)
        assert calls == [1]
        assert observed.value == 4 and observed.operation == "log"
        assert observed.status == "native" and observed.reason == "observed"
        assert (observed.metric_id, observed.epoch, observed.step) == ("loss", 2, 3)
        with pytest.raises(ValueError, match="exact"):
            observed.exact("value")
        computed = handle.evaluate(3.0, 1.0, epoch=2, step=3)
        assert calls == [1, 1]
        assert computed.value == observed.value and computed.ref != observed.ref
        assert computed.reason != observed.reason
    for result in (observed, computed):
        saved = metrics.load(result.ref)
        assert (saved.ref, saved.reason, saved.bits) == (
            result.ref,
            result.reason,
            result.bits,
        )
    with pytest.raises((metrics.MetricError, VerificationError, ValueError)):
        handle.evaluate(3.0, 1.0, require_certified=True)
    assert calls == [1, 1]
    for invalid in (True, "4", np.array([1.0]), float("nan"), float("inf")):
        with pytest.raises((TypeError, ValueError)):
            handle.log(invalid)
    assert len((tmp_path / "observations").read_text().splitlines()) == 2


@pytest.mark.usefixtures("metric_workspace")
def test_log_torch_training_loss(tmp_path):
    """Use the same loss for autograd and the recorded observation."""
    torch = pytest.importorskip("torch")

    def training_loss(predictions, target):
        return ((predictions - target) ** 2).mean()

    sink = metrics.MeasurementSink(
        tmp_path / "observations",
        run_id="01JABCDEFGHJKMNPQRSTVWXYZ0",
        attempt_id=1,
        stage_id="train",
        metric_id="training_loss",
    )
    handle = metrics.MetricHandle(
        training_loss, sink, metrics._MetricInputs(MetricConfig())
    )
    x = torch.tensor([3.0, 4.0], requires_grad=True)
    y = torch.tensor([2.0, 1.0])
    loss = training_loss(x, y)
    loss.backward()
    result = handle.log(loss.detach(), step=1)
    assert torch.equal(x.grad, torch.tensor([1.0, 3.0]))
    assert result.value == loss.item() == 5.0
    assert metrics.load(result.ref).reason == "observed"


def _comparison(x, y, z, w):
    a, b = x.mean(axis=0), y.mean(axis=0)
    c, d = z.mean(axis=0), w.mean(axis=0)
    ac, bd, ad, bc = a @ c, b @ d, a @ d, b @ c
    same, swapped = (ac + bd) / 2, (ad + bc) / 2
    return {
        "ac": ac,
        "bd": bd,
        "ad": ad,
        "bc": bc,
        "same": same,
        "swapped": swapped,
        "gap": same - swapped,
    }


def test_public_results_and_sharing(tmp_path, monkeypatch):
    """Verify selection privacy, sharing, fresh occurrences and independent replay."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "viper.toml").touch()
    data = np.arange(8, dtype="<f4").reshape(4, 2)
    groups = metrics.select_rows(
        tuple(row.tobytes() for row in data),
        columns=("a", "b"),
        selections={k: (i,) for i, k in enumerate("xyzw")},
        source="original",
    )
    assert all(
        not hasattr(x, "file") and not hasattr(x, "identity") for x in groups.values()
    )
    plan = metrics.compile(_comparison, **groups)
    assert plan.eligible and plan.fields[-1] == "gap"
    assert not any(hasattr(plan, x) for x in ("expression", "route", "sources"))
    assert plan._plan.expression is not None
    request = plan._plan.expression.request

    roots = tuple(n for _, n in request.fields)

    def worker(mode, expressions=roots):
        values, g = graph.compute_fields(
            expressions,
            request.inputs.axis,
            dict(zip(request.names, request.inputs.groups, strict=True)),
            {},
            mode,
        )
        return values, Counter(g.nodes[i][0] for _, i in g.visits)

    exact, counts = worker("shared")
    expected, linear = worker("reference")
    assert exact == expected
    assert (counts["dot"], counts["mean"]) == (4, 4)
    assert (linear["dot"], linear["mean"]) == (12, 24)
    # Recreate the former shared worker by compiling each output separately.
    prior = Counter()
    for root in roots:
        prior.update(worker("shared", (root,))[1])
    assert (prior["dot"], prior["mean"]) == (12, 20)
    ref = metrics.evaluate(plan)
    repeated = metrics.evaluate(_comparison, **groups)
    saved = metrics.load(ref)
    assert (saved.metric_id, saved.epoch, saved.step) == (None, None, None)
    assert ref != repeated and metrics.load(repeated).fields == saved.fields
    assert tuple(saved.exact(k) for k in plan.fields) == exact
    with pytest.raises(ValueError, match="named"):
        _ = saved.value
    altered = saved.model_copy(update={"fields": saved.fields[::-1]})
    assert altered.status == "unverified"
    with pytest.raises(ValueError, match="verified"):
        altered.exact("gap")
    check = metrics.audit(ref)
    assert check.fields.decision == "passed" and check.subject == ref
    with _metric_records._records() as records:
        observation = _metric_records.expression(records, ref)
        assert observation is not None and observation.traces is not None
        shared, reference = observation.traces

        def visits(trace, name):
            return sum(
                count
                for (op, _), count in zip(trace.nodes, trace.visits, strict=True)
                if op == name
            )

        assert (visits(shared, "dot"), visits(reference, "dot")) == (4, 12)
        assert shared.costs[shared.winner] < shared.costs[0]
        assert len(reference.plans) == 1 and set(reference.plans[0]) == {"fraction"}
        for (op, _), route in zip(
            shared.nodes, shared.plans[shared.winner], strict=True
        ):
            if op in ("mean", "dot"):
                assert route == "integer"
        # Replay must rebuild the alternatives from the original request.
        # Even a forged, internally consistent new minimum is inadmissible.
        job = _metric_numpy._Job(
            owner=observation.owner,
            plan=observation.plan,
            execution=observation.executions[0],
            mode="shared",
            request=request,
        )
        for change in (
            {"visits": (0, *shared.visits[1:])},
            {"plans": shared.plans[::-1]},
            {"costs": (0, 1), "winner": 0},
            {"winner": 0},
        ):
            with pytest.raises(VerificationError, match="worker response"):
                _metric_numpy._validate_trace(job, shared.model_copy(update=change))

    monkeypatch.setattr(_metric_numpy, "_checker_pin", lambda: None)
    blocked = metrics.compile(_comparison, **groups)
    assert not blocked.eligible and blocked.reason == "unavailable_checker"
    with pytest.raises(VerificationError, match="checker"):
        metrics.evaluate(blocked)
    monkeypatch.setattr(_metric_records, "_checker_pin", lambda: None)
    with pytest.raises(VerificationError, match="checker"):
        metrics.audit(ref)
    with _metric_records._records() as records:
        checks = records.checks(ref)
        assert len(checks) == 3 and len(records.checks(repeated)) == 1
        assert records.read(checks[-1], type(check)).fields.decision == "inconclusive"
