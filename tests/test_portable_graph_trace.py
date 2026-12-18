"""Exercise actual worker node visits and independently checked execution traces."""

import json
from pathlib import Path

import pytest

from tests import test_portable_sharing_replay as replay
from viper import _portable_execution as execution
from viper import _portable_sharing as sharing
from viper import _portable_trace as tracing
from viper import diagnostics
from viper.evidence import VerificationError

checker = replay.checker
publication = replay.publication
saved = replay.saved


def test_actual_worker_visits(saved, tmp_path: Path, checker: Path, monkeypatch):
    """Compare physical calls to the two verified traces of a real publication."""
    plan, reference, expected = saved
    record = execution.load(plan, reference, expected=expected, store=tmp_path)
    left, right = record.measurement.trace, record.verification.trace
    assert left.execution != right.execution
    assert left.nodes == right.nodes
    assert left.uses == right.uses
    assert left.visits == right.visits
    assert len(left.visits) == len(left.nodes) < len(left.uses)
    means = [i for i, node in enumerate(left.nodes) if node.tag == "mean"]
    assert len(means) == 1
    assert [k for _, _, role, k in left.uses if role == "A"] == means * 2

    observed = []
    compute = sharing.compute

    def count(op, args):
        """Record arithmetic operations performed by the actual scheduler."""
        observed.append(op.tag)
        return compute(op, args)

    monkeypatch.setattr(sharing, "compute", count)
    job = execution._Job(
        plan=plan,
        artifact=tmp_path / "bank.npz",
        checker=checker,
        authorization=diagnostics._authorize(
            diagnostics.new_origin("observed"), reference.authorization.plan
        ),
        purpose="measurement",
    )
    execution.run_worker(job.model_dump_json().encode())
    assert observed == [left.nodes[k].tag for _, _, k in left.visits]
    assert observed.count("mean") == 1


def _reseal(worker) -> None:
    """Recalculate the digest to force structural replay to catch the change."""
    parsed = execution._Execution.model_validate_json(json.dumps(worker))
    worker["trace_sha256"] = tracing.digest(parsed.trace, parsed.result)


@pytest.mark.parametrize(
    "change",
    [
        "other_worker",
        "missing_visit",
        "swapped_use",
        "wrong_root",
        "wrong_row",
        "edge",
        "extra_visit",
        "wrong_tile",
        "stale_digest",
    ],
)
def test_forged_graph(saved, tmp_path: Path, checker: Path, change: str):
    """Reject a modified execution trace even when the exact answers still agree."""
    plan, reference, _ = saved
    path = tmp_path / reference.authorization.origin.file
    record = json.loads(path.read_bytes())
    worker = record["verification"]
    trace = worker["trace"]
    if change == "other_worker":
        worker["trace"] = record["measurement"]["trace"]
    elif change == "missing_visit":
        trace["visits"].pop()
    elif change == "swapped_use":
        uses = trace["uses"]
        uses[0], uses[1] = uses[1], uses[0]
    elif change == "wrong_root":
        trace["roots"].reverse()
    elif change == "wrong_row":
        next(n for n in trace["nodes"] if n["rows"])["rows"][0][1] += 1
    elif change == "edge":
        next(n for n in trace["nodes"] if n["children"])["children"][0] += 1
    elif change == "extra_visit":
        trace["visits"].append(trace["visits"][0])
    elif change == "wrong_tile":
        trace["visits"][0][0] = 1
    else:
        worker["trace_sha256"] = "0" * 64

    if change != "stale_digest":
        _reseal(worker)
    forged = replay._replace_record(tmp_path, reference, record)
    with pytest.raises(VerificationError, match="VR-REPLAY"):
        execution.audit(
            plan,
            forged,
            artifact=tmp_path / "bank.npz",
            checker=checker,
            store=tmp_path,
        )


def test_renumbered_graph(saved, tmp_path: Path, checker: Path):
    """Graph-local IDs may change when all operations and links move together."""
    plan, reference, _ = saved
    path = tmp_path / reference.authorization.origin.file
    record = json.loads(path.read_bytes())
    worker = record["verification"]
    trace = worker["trace"]
    last = len(trace["nodes"]) - 1
    trace["nodes"].reverse()
    for node in trace["nodes"]:
        node["children"] = [last - k for k in node["children"]]
    for table in ("roots", "visits", "uses"):
        for entry in trace[table]:
            entry[-1] = last - entry[-1]
    _reseal(worker)
    relabeled = replay._replace_record(tmp_path, reference, record)
    checked = execution.audit(
        plan, relabeled, artifact=tmp_path / "bank.npz", checker=checker, store=tmp_path
    )
    assert checked.measurement.result == checked.verification.result


def test_wrong_graph_before_publication(tmp_path: Path, checker: Path, monkeypatch):
    """Both workers omit the same operation. The publisher must reject both."""
    artifact = tmp_path / "bank.npz"
    plan = replay.examples._example(checker, artifact)
    owner = diagnostics.new_origin("portable")
    original = diagnostics._worker_bytes

    def truncate(job, *options):
        """Leave answers intact and remove one recorded arithmetic operation."""
        reply = json.loads(original(job, *options))
        reply["trace"]["visits"].pop()
        _reseal(reply)
        return json.dumps(reply).encode()

    monkeypatch.setattr(diagnostics, "_worker_bytes", truncate)
    with pytest.raises(VerificationError, match="VR-REPLAY"):
        execution.execute(
            plan, artifact=artifact, checker=checker, origin=owner, store=tmp_path
        )
    assert not (tmp_path / owner.file).exists()


@pytest.mark.parametrize(("width", "winner", "dots"), [(1, 1, 1), (5, 0, 4), (7, 0, 4)])
def test_selected_dispatch(tmp_path: Path, checker: Path, width, winner, dots):
    """Audit two real children against independent exact Lean output verification."""
    p = replay.examples.portable
    axis = replay.examples.COLUMNS
    artifact = tmp_path / "bank.npz"
    base = replay.examples._example(checker, artifact)
    a = p.mean("A", axis, (0, 1, 2))
    b, c, d = (p.input(role, axis) for role in "BCD")
    ac, bd, ad, bc = p.dot(a, c), p.dot(b, d), p.dot(a, d), p.dot(b, c)
    half = p.Rational(numerator=1, denominator=2)
    match, cross = p.scale(half, p.add(ac, bd)), p.scale(half, p.add(ad, bc))
    fields = [
        ("gap", p.sub(match, cross)),
        ("first", ac),
        ("second", bd),
        ("third", ad),
        ("fourth", bc),
        ("direct", match),
        ("crossed", cross),
    ]
    plan = p.plan(
        source=base.source,
        inventory=base.inventory,
        checker=base.checker,
        fields=dict(fields[:width]),
        keys={"A": (13, 15, 21), "B": 40, "C": 50, "D": 60},
    )
    reference = execution.execute(
        plan,
        artifact=artifact,
        checker=checker,
        origin=diagnostics.new_origin("planned"),
        store=tmp_path,
    )
    record = execution.audit(
        plan, reference, artifact=artifact, checker=checker, store=tmp_path
    )
    assert record.measurement.trace.execution != record.verification.trace.execution
    for worker in (record.measurement, record.verification):
        trace = worker.trace
        cert = trace.selection
        assert cert and cert.winner == winner and len(cert.costs) == 2
        assert cert.signs == (1, 1, 0, 0, 0, 1, 0)[:width]
        assert sum(node.tag == "dot" for node in cert.original_nodes) == 4
        assert sum(trace.nodes[k].tag == "dot" for _, _, k in trace.visits) == dots
        assert [name for name, _ in worker.result] == [
            name for name, _ in fields[:width]
        ]
        assert worker.result[0][1] == replay.examples.THIRD


@pytest.mark.parametrize("change", ["sign", "cost", "proof", "occurrence", "node"])
def test_forged_selection(saved, tmp_path: Path, checker: Path, change):
    """Reseal stale evidence and require the auditor to derive the plan again."""
    plan, reference, _ = saved
    record = json.loads((tmp_path / reference.authorization.origin.file).read_bytes())
    worker = record["verification"]
    cert = worker["trace"]["selection"]
    if change == "sign":
        cert["signs"][0] = -1
    elif change == "cost":
        cert["costs"][0] += 1
    elif change == "proof":
        cert["alternatives"][1][0]["checks"].pop()
    elif change == "occurrence":
        cert["occurrences"].pop()
    else:
        cert["original_nodes"][-1]["tag"] = "scale"
    _reseal(worker)
    forged = replay._replace_record(tmp_path, reference, record)
    with pytest.raises(VerificationError, match="VR-PLAN"):
        execution.audit(
            plan,
            forged,
            artifact=tmp_path / "bank.npz",
            checker=checker,
            store=tmp_path,
        )
