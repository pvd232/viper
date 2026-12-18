"""Compare NumPy capture with ordered source, exact answers and worker traces."""

from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest

from tests import _compiler as portable
from tests import test_portable_plan
from tests.test_entity_resolution import _fit, _source
from viper import _portable_columns as columns
from viper import _portable_execution as execution
from viper import _portable_numpy as frontend
from viper import _portable_tree as tree
from viper import diagnostics
from viper._file_identity import identify_path
from viper.evidence import VerificationError
from viper.references import _FileIdentity

checker = test_portable_plan.checker
AXIS = ("p", "q")
NAMES = (
    "a_r_a_s",
    "b_r_b_s",
    "a_r_b_s",
    "b_r_a_s",
    "same",
    "swapped",
    "same_minus_swapped",
)
V = np.array([2, 5], dtype="<f4")


def _restart(a, b, c, d):
    """Request the ordered products, scores and unrounded score difference."""
    a, b = a.mean(axis=0), np.mean(b, axis=0)
    c, d = np.mean(c, 0), d.mean(0)
    ac, bd, ad, bc = np.dot(a, c), b @ d, np.dot(a, d), b @ c
    same, swapped = (ac + bd) / 2, (ad + bc) / 2
    return {
        "a_r_a_s": ac,
        "b_r_b_s": bd,
        "a_r_b_s": ad,
        "b_r_a_s": bc,
        "same": same,
        "swapped": swapped,
        "same_minus_swapped": same - swapped,
    }


def _gap(rate, hedge, old, new):
    """Express a contrast under unrelated names and a different grouping."""
    x, y = np.mean(rate, axis=0), hedge.mean(axis=0)
    z, w = old.mean(axis=0), new.mean(axis=0)
    return (x @ z + y @ w - (x @ w + y @ z)) / 2


def _distance(x, y):
    """Exercise ufunc dispatch followed by an array-function reduction."""
    return np.sum((x - y) ** 2)


def _reference(groups):
    """Construct all seven exact values directly from the source integers."""

    def mean(group):
        """Average each column as a rational without calling either evaluator."""
        return tuple(
            Fraction(sum(map(int, col)), len(group)) for col in zip(*group, strict=True)
        )

    a, b, c, d = map(mean, groups)
    ac, bd, ad, bc = (
        sum(i * j for i, j in zip(x, y, strict=True))
        for x, y in ((a, c), (b, d), (a, d), (b, c))
    )
    same, swapped = (ac + bd) / 2, (ad + bc) / 2
    return ac, bd, ad, bc, same, swapped, same - swapped


@pytest.mark.parametrize("full", [True, False])
def test_distance_and_restart_dispatch(tmp_path: Path, checker: Path, full: bool):
    """Check both isolated workers and fresh audit against unequal-size groups."""
    distance = frontend.capture(_distance, {"x": V, "y": V[::-1]}, axis=AXIS)
    assert tuple(s.op for s in distance.operations) == ("subtract", "power", "sum")
    assert distance.fields == (
        (
            "value",
            tree.Binary(
                op="squaredDistance",
                left=tree.VectorInput(binding="x", axis=AXIS),
                right=tree.VectorInput(binding="y", axis=AXIS),
            ),
        ),
    )
    # Mean b and d are exact. Direct binary32 loses the unit in the first dot.
    rows = np.array(
        [[2**24, 1], [2**24, 0], [2**24, 0], [1, 1], [0, 0], [0, 0], [0, 0]],
        dtype="<f4",
    )
    groups = (rows[:1], rows[1:3], rows[3:4], rows[4:])
    values = _reference(groups)
    assert values[-1] == Fraction(1, 2) and _restart(*groups)["same_minus_swapped"] == 0
    bank = _fit(keys=tuple(range(10, 17)), words=rows.view("<u4"), genes=AXIS)
    file = tmp_path / "rows.npz"
    file.write_bytes(bank.read_bytes())
    names = ("a", "b", "c", "d") if full else ("rate", "hedge", "old", "new")
    trace, plan = frontend.plan(
        _restart if full else _gap,
        source=_source(bank),
        artifact=file,
        inventory=_FileIdentity._from_bytes(b"dispatch"),
        checker=identify_path(checker)[0],
        keys=dict(zip(names, ((10,), (11, 12), (13,), (14, 15, 16)), strict=True)),
    )
    expected = (
        tuple(zip(NAMES, values, strict=True)) if full else (("value", values[-1]),)
    )
    assert tuple(k for k, _ in trace.fields) == tuple(k for k, _ in expected)
    assert [s.op for s in trace.operations[:4]].count(".mean") >= 2
    if full:
        # Rebuild the seven original roots independently of source inspection,
        # including the selected producer positions and the order of every use.
        a, b, c, d = (
            portable.mean(name, AXIS, positions)
            for name, positions in zip(
                names, ((0,), (1, 2), (3,), (4, 5, 6)), strict=True
            )
        )
        ac, bd = portable.dot(a, c), portable.dot(b, d)
        ad, bc = portable.dot(a, d), portable.dot(b, c)
        half = portable.Rational(numerator=1, denominator=2)
        same = portable.scale(half, portable.add(ac, bd))
        swap = portable.scale(half, portable.add(ad, bc))
        assert tuple((f.name, f.expression) for f in plan.fields) == tuple(
            zip(
                NAMES,
                (ac, bd, ad, bc, same, swap, portable.sub(same, swap)),
                strict=True,
            )
        )
    else:
        # A reply containing the native tie must fail the real checker.
        with pytest.raises(VerificationError, match="result verification failed"):
            portable.verify(plan, b'[["value",0]]', artifact=file, checker=checker)
        with pytest.raises(ValueError, match="byte-count mismatch"):
            portable.verify(plan, b'[["value",0]]', artifact=file, checker=file)
    ref = execution.execute(
        plan,
        artifact=file,
        checker=checker,
        origin=diagnostics.new_origin("numpy"),
        store=tmp_path,
    )
    record = execution.audit(plan, ref, artifact=file, checker=checker, store=tmp_path)
    assert record.measurement.trace.execution != record.verification.trace.execution
    for worker in (record.measurement, record.verification):
        assert worker.exact == expected
        seen = worker.trace
        assert seen.selection and seen.selection.signs[-1] == 1
        assert sum(seen.nodes[i].tag == "dot" for _, _, i in seen.visits) == (
            4 if full else 1
        )


def _averaged(x):
    """Use an explicit option whose default happens to give the same rank."""
    y = x.mean(axis=0, keepdims=False)
    return np.dot(y, y)


@pytest.mark.parametrize("altered", [{}, {"axis": 1, "keepdims": False}, {"axis": 0}])
def test_lost_axis(monkeypatch, altered):
    """A missing or altered option fails even for a constant square matrix."""
    emit = frontend._Array._emit

    def changed(self, name, args, options):
        """Corrupt the observed dispatch independently of the source."""
        return emit(self, name, args, altered if name == ".mean" else options)

    monkeypatch.setattr(frontend._Array, "_emit", changed)
    with pytest.raises(VerificationError, match="dispatch differs"):
        frontend.capture(_averaged, {"x": np.ones((2, 2), dtype="<f4")}, axis=AXIS)


def test_out_write():
    """Decline writable outputs before the first operation touches the input."""

    def overwrite(x):
        """Write to an output supplied by the caller."""
        return np.add(x, x, out=x).sum()

    a = V.copy()
    with pytest.raises(frontend.Unsupported):
        frontend.capture(overwrite, {"x": a}, axis=AXIS)
    assert np.array_equal(a, V)


def test_coerced_proxy(monkeypatch):
    """Reject forced ndarray conversion before constructing a symbolic trace."""

    def convert(x):
        """Demand a concrete array."""
        return np.asarray(x).sum()

    monkeypatch.setattr(frontend._Array, "__array__", lambda *a: pytest.fail("coerced"))
    with pytest.raises(frontend.Unsupported):
        frontend.capture(convert, {"x": V}, axis=AXIS)


def test_variance_and_quotient():
    """Check population variance, a ratio, and coordinate order in the v2 evaluator."""

    def metric(x):
        """Keep the population correction explicit and select the second value."""
        return {
            "variance": np.var(x, ddof=0),
            "ratio": x[1] / x[0],
            "shift": x.sum() + 0.1,
        }

    trace = frontend.capture(metric, {"x": V}, axis=AXIS)
    results = []
    for _, node in trace.fields:
        out = columns.prepare(node, {"x": columns.Column(V[None, :], axis=AXIS)}).run()
        assert isinstance(out, columns.Exact)
        results.extend(out.fractions())
    assert results == [Fraction(9, 4), Fraction(5, 2), Fraction(7) + Fraction(0.1)]


def test_unmodeled_options_and_effects():
    """Decline a whole mixed call, unsupported defaults, branches and mutations."""
    touched = []

    def mixed(x):
        """Include an irrational expression beside a valid exact result."""
        return {"score": x.sum(), "root": np.sqrt(x.sum())}

    def masked(x):
        """Change membership in a reduction."""
        return np.sum(x, where=True)

    def sample(x):
        """Change the variance denominator."""
        return x.var(ddof=1)

    def cast(x):
        """Change an intermediate rounding boundary."""
        return np.sum(x, dtype=np.float64)

    def broadcast(x):
        """Introduce an unmodelled vector shift."""
        return (x + 1).sum()

    def branch(x):
        """Branch using a concrete value."""
        if x[0]:
            return x.sum()
        return x.mean()

    def effect(x):
        """Trigger a side effect if anyone executes the original function."""
        touched.append(x)
        return x.sum()

    def dead(x):
        """Prevent silent removal of a potentially undefined expression."""
        _unused = x[0] / x[1]
        return x.sum()

    for fn in (mixed, masked, sample, cast, broadcast, branch, effect, dead):
        with pytest.raises(frontend.Unsupported):
            frontend.capture(fn, {"x": V}, axis=AXIS)
    assert touched == []


def test_labels_shapes_and_source(monkeypatch):
    """Reject corrupted source and axes, and decline unsupported ndarray forms."""

    class Overridden(np.ndarray):
        """Stand in for an array with a different dispatch contract."""

    with pytest.raises(VerificationError, match="coordinate"):
        frontend.capture(_distance, {"x": V, "y": V}, axis=("p", "p"))
    for x in (V.view(Overridden), V.astype(float), V.reshape(1, 1, 2), V[:1]):
        with pytest.raises(frontend.Unsupported):
            frontend.capture(_distance, {"x": x, "y": V}, axis=AXIS)
    monkeypatch.setattr(
        frontend.inspect,
        "getsource",
        lambda _: "def other(x,y): return np.sum((y-x)**2)",
    )
    with pytest.raises(VerificationError, match="callable"):
        frontend.capture(_distance, {"x": V, "y": V}, axis=AXIS)


def _ratio(x):
    """Keep an explicitly partial operand under a zero multiplier."""
    return 0 * (x[1] / x[0])


def test_hidden_zero_and_nonfinite():
    """A domain failure cannot become a zero output or a native retry."""
    data = np.array([0, 4], dtype="<f4")
    node = frontend.capture(_ratio, {"x": data}, axis=AXIS).fields[0][1]
    with pytest.raises(ZeroDivisionError):
        columns.prepare(node, {"x": columns.Column(data[None, :], axis=AXIS)}).run()
    with pytest.raises(VerificationError, match="nonfinite"):
        frontend.capture(_ratio, {"x": np.array([1, np.nan], dtype="<f4")}, axis=AXIS)


def test_discarded_keyword_type(monkeypatch):
    """Reject a forged option even when its Python value compares equal."""
    emit = frontend._Array._emit

    def changed(self, name, args, options):
        """Replace a boolean option with an equal integer."""
        if name == ".mean":
            options["keepdims"] = 0
        return emit(self, name, args, options)

    monkeypatch.setattr(frontend._Array, "_emit", changed)
    with pytest.raises(VerificationError, match="dispatch differs"):
        frontend.capture(_averaged, {"x": V[None, :]}, axis=AXIS)


def test_swapped_operands(monkeypatch):
    """Equal-valued operands still have distinct source addresses."""
    emit = frontend._Array._emit

    def swapped(self, name, args, options):
        """Reverse subtraction while leaving the square unchanged."""
        return emit(self, name, args[::-1] if name == "subtract" else args, options)

    monkeypatch.setattr(frontend._Array, "_emit", swapped)
    with pytest.raises(VerificationError, match="dispatch differs"):
        frontend.capture(_distance, {"x": V, "y": V}, axis=AXIS)


def test_shapes_and_row_order():
    """Keep source row positions verbatim and reject duplicate selections."""
    x = np.stack([V, V])
    trace = frontend.capture(_averaged, {"x": x}, axis=AXIS, positions={"x": (9, 4)})
    term = trace.fields[0][1]
    assert isinstance(term, tree.Binary)
    assert (
        term.left
        == term.right
        == tree.Reduce(op="mean", source=tree.Select(binding="x", positions=(9, 4)))
    )
    for rows in ((9, 9), (9,), (-1, 3)):
        with pytest.raises(VerificationError, match="source rows"):
            frontend.capture(_averaged, {"x": x}, axis=AXIS, positions={"x": rows})


def test_renamed_field_and_distance():
    """Preserve an unrelated output name through exact distance evaluation."""

    def metric(x, y):
        """Expose the squared residual without a restart-specific label."""
        return {"residual": np.square(x - y).sum()}

    result = frontend.capture(metric, {"x": V, "y": V[::-1]}, axis=AXIS)
    ((label, node),) = result.fields
    assert label == "residual"
    values = {
        "x": columns.Column(V[None, :], axis=AXIS),
        "y": columns.Column(V[::-1].copy()[None, :], axis=AXIS),
    }
    exact = columns.prepare(node, values).run()
    assert isinstance(exact, columns.Exact)
    assert tuple(exact.fractions()) == (Fraction(18),)
