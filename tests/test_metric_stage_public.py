"""Exercise the public workflow through the actual declared-access worker."""

from collections import Counter
from pathlib import Path

import numpy as np
import pytest

from tests.test_documentation_workflows import run_documented_script
from viper import _metric_numpy, _metric_records, metrics
from viper import _portable_rational_graph as graph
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
    ref=context.metrics[pair_score].record(**groups,epoch=1,step=2)
    result=metrics.load(ref)
    assert result["dot"]==4 and result.exact("twice")==8
    handle=context.metrics[scalar_score]
    repeated=[handle.record(**groups,epoch=1,step=2) for _ in range(2)]
    assert repeated[0]!=repeated[1]
    assert all(metrics.load(r).exact("value")==4 for r in repeated)
    context.outputs["score"].write_text(ref.model_dump_json())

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
assert metrics.load(ref).exact("dot")==4
catalog=Catalog()
items=catalog.measurements().items
item,=[i for i in items if i.metric_id=="pair_score"]
assert item.citation==ref and item.value=={"dot":4.0,"twice":8.0}
assert catalog.resolve(item.citation)==metrics.load(ref)
rows=sorted((i for i in items if i.metric_id=="scalar_score"),key=lambda i:i.position)
assert [(r.position,r.epoch,r.step,r.value) for r in rows]==[(0,1,2,4.),(1,1,2,4.)]
refs=[e.ref for e in entries if e.metric_id=="scalar_score"]
assert [r.citation for r in rows]==refs
assert all(metrics.load(r.citation).exact("value")==4 for r in rows)
""",
        files={"matrix.bin": "\x00\x00\x00@" * 2},
    )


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
        shared, reference = _metric_records.expression(records, ref).traces

        def visits(trace, name):
            return sum(
                count
                for (op, _), count in zip(trace.nodes, trace.visits, strict=True)
                if op == name
            )

        assert (visits(shared, "dot"), visits(reference, "dot")) == (4, 12)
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
