"""Exercise exact v2 worker execution, trusted loads and independent replay."""

import json
import multiprocessing
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pytest

from tests import test_portable_projection as sources
from tests.test_portable_tree import _q
from viper import _portable_rational_replay as replay
from viper import _portable_scalar_inputs as inputs
from viper import _portable_tree as tree
from viper import diagnostics
from viper._file_identity import identify_path
from viper._portable_projection import Selection
from viper._portable_tree import ScalarInput
from viper.evidence import VerificationError

checker = sources.checker


def _bank(binary, folder):
    """Authorize three rows and ask for two uses of one strict mean quotient."""
    pin, raw = sources._fixture(binary, tensor=False)
    artifact = folder / "bank.npz"
    inventory = folder / "inventory"
    artifact.write_bytes(raw)
    inventory.write_bytes(sources.INVENTORY)
    files = replay.Files(binary=binary, artifact=artifact, inventory=inventory)
    xs = tree.Select(binding="rates", positions=(2, 0))
    average = tree.Reduce(op="mean", source=xs)
    cell = tree.Coordinate(vector=average, name="a")
    third = tree.Binary(op="div", left=cell, right=_q(3))
    root = tree.Binary(op="add", left=third, right=third)
    source = ("rates", Selection(restart=0, keys=(4, 9, 12)))
    plan = inputs.ExpressionPlan(
        version=2, source=pin, checker=pin.checker, expression=root, bindings=(source,)
    )
    return replay.Request(plan=plan), files


@pytest.mark.parametrize("mode", ["reference", "shared"])
def test_eager_scalar_replay(checker, tmp_path, mode):
    """Bind a mean quotient to a scalar and authenticate both workers' exact result."""
    request, files = _bank(checker, tmp_path)
    ((name, selection),) = request.plan.bindings
    assert isinstance(selection, Selection)
    source = inputs.Binding(
        sources=((name, selection),), expression=request.plan.expression
    )
    plan = request.plan.model_copy(
        update={
            "bindings": (("value", source),),
            "expression": ScalarInput(binding="value"),
        }
    )
    job = replay.Request(plan=plan, mode=mode)
    ref = _publish(job, files, tmp_path)
    result = _fresh(job, ref, replay.receipt_identity(ref), files, tmp_path)
    assert (result.value.numerator, result.value.denominator) == (1, 3)
    assert result.bits == 0x3FD5555555555555


def _literal(binary, root):
    plan = inputs.ExpressionPlan(
        version=2,
        source=None,
        checker=identify_path(binary)[0],
        expression=root,
        bindings=(),
    )
    return replay.Request(plan=plan), replay.Files(binary=binary)


def _publish(request, files, store):
    return replay.execute(
        request, files=files, origin=diagnostics.new_origin("v2"), store=store
    )


def _fresh(request, ref, pin, files, store):
    """Start from bytes in a fresh process with no in-memory graph."""
    record = replay.audit(request, ref, expected=pin, files=files, store=store)
    return record.measurement.result


def test_nested_formula_shares(tmp_path: Path, checker: Path, monkeypatch):
    """Force both routes, check real visits, reload ten times, then rebuild."""
    request, files = _bank(checker, tmp_path)
    paths = []
    for mode, count in (("reference", 2), ("shared", 1)):
        job = request.model_copy(update={"mode": mode})
        ref = _publish(job, files, tmp_path)
        pin = replay.receipt_identity(ref)
        with monkeypatch.context() as patch:
            patch.setattr(
                replay, "_calculate", lambda *a: pytest.fail("load evaluated")
            )
            for _ in range(10):
                record = replay.load(job, ref, expected=pin, store=tmp_path)
        assert record.measurement.execution != record.verification.execution
        for worker in (record.measurement, record.verification):
            result = worker.result
            assert (result.value.numerator, result.value.denominator) == (1, 3)
            assert result.bits == 0x3FD5555555555555 and not result.negative
            trace = result.trace
            ops = [trace.nodes[k][0] for _, k in trace.visits]
            assert ops.count("div") == ops.count("mean") == count
            paths.append(tuple(path for path, _ in trace.occurrences))
        with ProcessPoolExecutor(
            max_workers=1, mp_context=multiprocessing.get_context("spawn")
        ) as executor:
            fresh = executor.submit(_fresh, job, ref, pin, files, tmp_path).result(
                timeout=120
            )
        assert fresh == record.measurement.result
    assert len(set(paths)) == 1 and len(paths[0]) == 11


@pytest.mark.parametrize("case", ["self", "zero", "missing", "ignored"])
def test_hidden_failure(tmp_path: Path, checker: Path, case):
    """Every invalid original fails before publication, even with a zero factor."""
    x = _q(0)
    if case == "missing":
        x = ScalarInput(binding="missing")
    quotient = tree.Binary(op="div", left=x if case == "self" else _q(1), right=x)
    root = tree.Binary(op="mul", left=_q(0), right=quotient)
    if case == "ignored":
        xs = tree.Coordinates(vector=tree.Tabulate(axis=("x",), cells=(_q(1),)))
        root = tree.Reduce(op="count", source=tree.Map(source=xs, body=root))
    request, files = _literal(checker, root)
    for mode in ("reference", "shared"):
        owner = diagnostics.new_origin("undefined")
        with pytest.raises(VerificationError, match="VR-V2"):
            replay.execute(
                request.model_copy(update={"mode": mode}),
                files=files,
                origin=owner,
                store=tmp_path,
            )
        assert not (tmp_path / owner.file).exists()


def test_stale_v2_binding(tmp_path: Path, checker: Path):
    """Equal input bits at a new source position still require a fresh receipt."""
    request, files = _bank(checker, tmp_path)
    ref = _publish(request, files, tmp_path)
    expected = replay.receipt_identity(ref)
    (arg,) = request.plan.bindings
    altered = (arg[0], Selection(restart=0, keys=(9, 4, 12)))
    changed = request.model_copy(
        update={"plan": request.plan.model_copy(update={"bindings": (altered,)})}
    )
    with pytest.raises(VerificationError, match="stale"):
        replay.audit(changed, ref, expected=expected, files=files, store=tmp_path)
    assert files.inventory
    files.inventory.write_bytes(b"replacement")
    with pytest.raises(VerificationError, match="VR-MAP"):
        replay.audit(request, ref, expected=expected, files=files, store=tmp_path)


@pytest.mark.parametrize("case", ["value", "occurrence", "visit", "route"])
def test_agreeing_forgery(tmp_path, checker, monkeypatch, case):
    """Two matching false replies cannot bypass independent parent reconstruction."""
    request, files = _literal(checker, tree.Binary(op="div", left=_q(7), right=_q(7)))
    original = diagnostics._worker_bytes

    def altered(job, *options):
        raw = json.loads(original(job, *options))
        result = raw["result"]
        if case == "value":
            # Adjacent rationals round to the same display value.
            result["value"] = {"numerator": 2**60 + 1, "denominator": 2**60}
        elif case == "route":
            result["route"] = "explicit-host-fallback"
        else:
            result["trace"][case + "s"].pop()
        return json.dumps(raw).encode()

    monkeypatch.setattr(diagnostics, "_worker_bytes", altered)
    owner = diagnostics.new_origin("tamper")
    with pytest.raises(VerificationError, match="reconstructed"):
        replay.execute(request, files=files, origin=owner, store=tmp_path)
    assert not (tmp_path / owner.file).exists()


def test_scope_and_route(tmp_path, checker):
    """Reuse within a bound body while keeping each application independent."""
    row = tree.Tabulate(axis=("a", "b", "c"), cells=(_q(1), _q(2), _q(3)))
    xs = tree.Coordinates(vector=row)
    x, y = ScalarInput(binding="x"), ScalarInput(binding="y")
    pair = tree.ZipWith(left=xs, right=xs, body=tree.Binary(op="add", left=x, right=y))
    squares = tree.Map(source=pair, body=tree.Power(base=x, exponent=2))
    request, files = _literal(checker, tree.Reduce(op="sum", source=squares))
    with pytest.raises(VerificationError, match="no certified device"):
        _publish(request.model_copy(update={"backend": "gpu"}), files, tmp_path)
    fallback = request.model_copy(update={"backend": "gpu-or-host"})
    ref = _publish(fallback, files, tmp_path)
    record = replay.audit(
        fallback,
        ref,
        expected=replay.receipt_identity(ref),
        store=tmp_path,
        files=files,
    )
    result = record.measurement.result
    assert result.route == "explicit-host-fallback"
    assert (result.value.numerator, result.value.denominator) == (56, 1)
    assert len({path for path, _ in result.trace.visits}) == 7


def test_empty_and_underflow(checker):
    """An absent body has no visits and a tiny negative keeps its exact sign."""
    empty = tree.Coordinates(vector=tree.Tabulate(axis=(), cells=()))
    invalid = tree.Binary(op="div", left=_q(1), right=_q(0))
    xs = tree.Map(source=empty, body=invalid)
    request, files = _literal(checker, tree.Reduce(op="count", source=xs))
    result = replay._calculate(request, files)
    assert result.bits == 0
    assert all(result.trace.nodes[i][0] != "div" for _, i in result.trace.visits)
    tiny = tree.Power(base=_q(-2), exponent=-1077)
    request, files = _literal(checker, tiny)
    result = replay._calculate(request, files)
    assert result.negative and result.bits == 1 << 63


@pytest.mark.parametrize("op", ["dot", "squaredDistance"])
def test_shared_geometry(op, tmp_path: Path, checker: Path, monkeypatch):
    """Use the lower-cost integer path for a two-element authenticated dot."""
    request, files = _bank(checker, tmp_path)
    args = tuple(
        (name, Selection(restart=0, keys=(key,))) for name, key in [("u", 4), ("v", 12)]
    )
    left, right = (tree.VectorInput(binding=name, axis=("a", "b")) for name, _ in args)
    root = tree.Binary(op=op, left=left, right=right)
    request = request.model_copy(
        update={
            "plan": request.plan.model_copy(
                update={"expression": root, "bindings": args}
            )
        }
    )
    expected = replay._calculate(
        request.model_copy(update={"mode": "reference"}), files
    )
    routes = []
    before = replay.graph._integer_geometry

    def watch(operation, left, right):
        routes.append(operation)
        return before(operation, left, right)

    monkeypatch.setattr(replay.graph, "_integer_geometry", watch)
    result = replay._calculate(request, files)
    assert routes == [op]
    assert expected.value == result.value and expected.bits == result.bits
    ref = _publish(request, files, tmp_path)
    assert _fresh(request, ref, replay.receipt_identity(ref), files, tmp_path) == result


@pytest.mark.parametrize("case", ["occurrences", "nodes", "visits", "scope", "edge"])
def test_common_trace_omission(tmp_path, checker, monkeypatch, case):
    """A common Python failure must be visible in the independently derived tape."""
    expr = tree.Binary(op="div", left=_q(7), right=_q(7))
    request, files = _literal(checker, expr)
    real_worker = diagnostics._worker_bytes
    real_compute = replay.graph.compute

    def mutate(trace):
        if case == "scope":
            trace["visits"][0][0].append(1)
        elif case == "edge":
            trace["nodes"][-1][1][0] = 1
        else:
            trace[case].pop()

    def altered(job, *options):
        raw = json.loads(real_worker(job, *options))
        mutate(raw["result"]["trace"])
        return json.dumps(raw).encode()

    def faulty(*args):
        value, trace = real_compute(*args)
        raw = trace.model_dump(mode="json")
        mutate(raw)
        return value, replay.graph.Graph.model_validate_json(json.dumps(raw))

    monkeypatch.setattr(diagnostics, "_worker_bytes", altered)
    monkeypatch.setattr(replay.graph, "compute", faulty)
    owner = diagnostics.new_origin("common")
    with pytest.raises(VerificationError, match="VR-V2 reconstructed") as error:
        replay.execute(request, files=files, origin=owner, store=tmp_path)
    assert "VR-V2-REPLAY rejected by Lean" in str(error.value.__cause__)
    assert not (tmp_path / owner.file).exists()


def test_empty_body_and_nested_application(tmp_path, checker):
    """The body is present on the syntax tape, even when it has zero visits."""
    empty = tree.Coordinates(vector=tree.Tabulate(axis=(), cells=()))
    invalid = tree.Binary(op="div", left=_q(1), right=_q(0))
    count = tree.Reduce(op="count", source=tree.Map(source=empty, body=invalid))
    x = ScalarInput(binding="x")
    xs = tree.Coordinates(vector=tree.Tabulate(axis=("a", "b"), cells=(_q(3), _q(5))))
    inner = tree.Reduce(op="sum", source=tree.Map(source=xs, body=x))
    total = tree.Reduce(op="sum", source=tree.Map(source=xs, body=inner))
    expr = tree.Binary(op="add", left=count, right=total)
    request, files = _literal(checker, expr)
    ref = _publish(request, files, tmp_path)
    pin = replay.receipt_identity(ref)
    result = _fresh(request, ref, pin, files, tmp_path)
    assert result.value.numerator == 16
    trace = result.trace
    assert "div" in [op for op, _ in trace.nodes]
    assert "div" not in [trace.nodes[i][0] for _, i in trace.visits]
    assert len({scope for scope, _ in trace.visits}) == 7
