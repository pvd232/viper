"""Exercise rational constants and packed products against exact scalar arithmetic."""

import ctypes
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction as Q

import numpy as np
import pytest

from viper import _portable_columns as c
from viper import _portable_rational_graph as graph
from viper import _portable_tree as t
from viper._portable_projection import Member, Projection, Selection
from viper._portable_types import Rational
from viper.references import _FileIdentity

_X = t.ScalarInput(binding="x")


def _literal(value):
    return t.Constant(
        value=Rational(numerator=value.numerator, denominator=value.denominator)
    )


def _op(op, x, y):
    return t.Binary(op=op, left=x, right=y)


@pytest.mark.parametrize("p,q", [(1, 3), (-7, 13), (59, 7), (1, 2**78), (2**61, 11)])
def test_chain(p, q):
    """Normalize constants without losing a hidden division error."""
    x = np.array([7, 0, -100, 123456], np.int64)
    inputs = {"x": c.Column(x, 19)}
    shift = _op("add", _X, _literal(Q(p, q)))
    scaled = _op("mul", _literal(q), shift)
    expr = _op("sub", scaled, _literal(p))
    plan = c.prepare(expr, inputs)
    result = plan.run()
    assert isinstance(result, c.Exact)
    assert result.fractions() == tuple(Q(int(v) * q, 19) for v in x)
    assert "add" not in plan.operations and "sub" not in plan.operations
    bad = _op("mul", _literal(0), _op("div", expr, _X))
    with pytest.raises(ZeroDivisionError):
        c.prepare(bad, inputs)


@pytest.mark.parametrize(
    "kind,fmt", [(np.float32, "binary32"), (np.float64, "binary64")]
)
@pytest.mark.parametrize(
    "constant",
    [Q(1, 3), Q(-7, 11), Q(5, 8), Q(1, 2**76), Q(2**65, 3), Q(1, 3) + Q(1, 2**94)],
)
@pytest.mark.parametrize("op", ["add", "sub"])
def test_shift(kind, fmt, constant, op):
    """Independent adjacent-candidate selection catches midpoint and double rounding."""
    x = np.random.default_rng(119).normal(size=513).astype(kind)
    c0 = constant if op == "add" else -constant
    v = kind(-float(c0))
    x[:7] = [
        v,
        np.nextafter(v, kind(np.inf)),
        np.nextafter(v, kind(-np.inf)),
        0,
        1,
        -1,
        2**-82,
    ]
    plan = c.prepare(_op(op, _X, _literal(constant)), {"x": c.Column(x)}, fmt)
    if c.radix._LIB is not None:
        assert plan.route == "rational-shift-" + fmt

    def rounded(q):
        if kind == np.float64 or q == 0:
            return float(q)
        nearest = kind(float(q))
        return min(
            [
                nearest,
                np.nextafter(nearest, kind(np.inf)),
                np.nextafter(nearest, kind(-np.inf)),
            ],
            key=lambda r: (abs(Q(float(r)) - q), int(r.view(np.uint32)) % 2),
        )

    expected = np.array([rounded(Q(float(a)) + c0) for a in x], kind)
    x[:] = 0
    for _ in range(2):
        got = plan.run()
        assert isinstance(got, np.ndarray) and got.tobytes() == expected.tobytes()


@pytest.mark.parametrize("kind", [np.float32, np.float64, np.int64, np.uint64])
@pytest.mark.parametrize("width", [63, 64, 65, 129, 1024])
@pytest.mark.parametrize("op", ["dot", "squaredDistance", "populationVariance"])
def test_inside_parent(kind, width, op):
    """Use the exact result after multiplication, division and a further shift."""
    rng = np.random.default_rng(123 + width)
    if kind in (np.int64, np.uint64):
        a, b = [rng.bit_generator.random_raw((3, width)).view(kind) for _ in range(2)]
    else:
        a, b = [rng.normal(size=(3, width)).astype(kind) for _ in range(2)]
    b[0] = a[0]
    axis = tuple(map(str, range(width)))
    u, v = (t.VectorInput(binding=s, axis=axis) for s in "ab")
    node = (
        t.Reduce(op=op, source=t.Coordinates(vector=u))
        if op == "populationVariance"
        else _op(op, u, v)
    )
    root = _op("sub", _op("mul", node, _literal(Q(-3, 7))), _literal(Q(1, 3)))
    cols = dict(a=c.Column(a, axis=axis), b=c.Column(b, axis=axis))
    plan = c.prepare(root, cols)

    def value(x, y):
        xs, ys = [list(map(Q, r.tolist())) for r in (x, y)]
        if op == "dot":
            return sum(i * j for i, j in zip(xs, ys, strict=True))
        if op == "squaredDistance":
            return sum((i - j) ** 2 for i, j in zip(xs, ys, strict=True))
        total = sum(xs)
        return (width * sum(i * i for i in xs) - total * total) / (width * width)

    ref = tuple(-Q(3, 7) * value(x, y) - Q(1, 3) for x, y in zip(a, b, strict=True))
    a[:] = 0
    b[:] = 0
    z = plan.run()
    assert isinstance(z, c.Exact) and z.fractions() == ref
    z.numerators[:] = 0
    fresh = plan.run()
    assert isinstance(fresh, c.Exact) and fresh.fractions() == ref


@pytest.mark.parametrize("native", [True, False])
def test_exact_worker_geometry(monkeypatch, native):
    """Retain a small residual in the shared worker."""
    if not native:
        monkeypatch.setattr(c.radix, "_LIB", None)
    elif c.radix._LIB is None:
        pytest.skip("requires the optional native kernel")
    hits = []
    original = c.moments.plane_dot

    def watch(*args):
        hits.append(args[0].shape)
        return original(*args)

    monkeypatch.setattr(c.moments, "plane_dot", watch)
    x = np.zeros(257, np.float32)
    y = np.ones(257, np.float32)
    # The third product is zero. Its scale makes both lattices wide.
    y[2] = 2**-52
    x[:3] = [1, 2**-54, 0]
    axis = tuple(map(str, range(len(x))))

    def make(a, idx):
        m = Member(
            restart=0, column=idx, label=idx, words=tuple(a.view(np.uint32).tolist())
        )
        return graph._read(axis, m)

    left, right = make(x, 0), make(y, 1)
    for op in ("dot", "squaredDistance"):
        assert graph._geometry(op, left, right) == graph._binary(op, left, right)
    assert graph._geometry("dot", left, right) - 1 == Q(1, 2**54)
    assert len(hits) == 3


def test_fallback_and_thread_ownership():
    """Check the wide fallback and private output buffers."""
    x = np.ones((3, 129))
    x[0, :3] = [2.0**400, 2.0**-400, -(2.0**400)]
    axis = tuple(map(str, range(129)))
    u = t.VectorInput(binding="u", axis=axis)
    expr = _op("dot", u, u)
    for a in (x, np.random.default_rng(4).normal(size=(3, 129))):
        p = c.prepare(expr, {"u": c.Column(a, axis=axis)})
        ref = tuple(sum(Q(v) ** 2 for v in row) for row in a.tolist())
        with ThreadPoolExecutor(3) as workers:
            values = list(workers.map(lambda _: p.run(), range(6)))
        assert len({id(z.numerators) for z in values if isinstance(z, c.Exact)}) == 6
        assert all(isinstance(v, c.Exact) and v.fractions() == ref for v in values)


@pytest.mark.parametrize(
    "operation",
    ["sum", "mean", "populationVariance", "count", "product", "short_product", "index"],
)
def test_shared_graph(operation, monkeypatch):
    """Keep source visits and compare both graph routes at a rational parent."""
    short = operation == "short_product"
    width = 8 if short else 257
    axis = tuple(f"c{i}" for i in range(width))
    arr = np.ones(width, np.float32)
    if short:
        arr[:3] = [1.25, -1.5, 2**-70]
    else:
        arr[:4] = [1, 2**-54, -1, 0]
    words = tuple(arr.view(np.uint32).tolist())
    m = Member(restart=0, column=0, label=5, words=words)
    sel = Selection(restart=0, keys=(5,))
    projection = Projection(
        identity="0" * 64, axis=axis, selection=(sel,), groups=((m,),)
    )
    u = t.VectorInput(binding="u", axis=axis)
    source = t.Coordinates(vector=u)
    expr = (
        t.Index(source=source, index=1)
        if operation == "index"
        else t.Reduce(op="product" if short else operation, source=source)
    )
    root = _op("sub", expr, _literal(253))
    plan = graph.inputs.ExpressionPlan(
        version=2,
        bindings=(("u", sel),),
        source=None,
        checker=_FileIdentity._from_bytes(b"graph test"),
        expression=root,
    )
    original = c.prepare
    routes = []

    def watched(*args, **kwargs):
        result = original(*args, **kwargs)
        routes.append(result.output)
        return result

    monkeypatch.setattr(c, "prepare", watched)
    expected, original_graph = graph.compute(plan, projection, "reference")
    assert not routes
    actual, shared_graph = graph.compute(plan, projection, "shared")
    assert routes == (
        ["exact"] if operation in ("sum", "mean", "populationVariance") else []
    )
    if short:
        # This tiny product avoids the column setup cost. Force the alternative
        # independently to keep coverage of exact packed product execution.
        forced, _, choice = graph.evaluate_fields(
            (root,), axis, {"u": (m,)}, {}, "shared", force=1
        )
        assert "column" in choice.selected and routes == ["exact"]
        assert forced == (expected,)
    assert actual == expected
    if operation == "sum":
        assert actual == Q(1, 2**54)
    assert original_graph.occurrences == shared_graph.occurrences
    assert original_graph.visits == shared_graph.visits


@pytest.mark.parametrize("op", ["add", "sub"])
def test_shift_retries_and_declines(op, monkeypatch):
    """Force a full retry and a tiny operand, with a signed rational offset."""
    expr = _op(op, _X, _literal(Q(-5, 13)))
    x = np.array([0.0, 1.0, 2.0**-80, -3.0])
    shift = Q(-5, 13) if op == "add" else Q(5, 13)

    def check():
        result = c.prepare(expr, {"x": c.Column(x)}, "binary64").run()
        assert isinstance(result, np.ndarray)
        assert result.tobytes() == np.array([float(Q(v) + shift) for v in x]).tobytes()

    if c.radix._LIB is not None:

        def retry(*args):
            ctypes.memset(args[-1], 1, len(x))

        monkeypatch.setattr(c.radix._LIB, "round_columns", retry)
        check()
    x[0] = 2.0**-1074
    assert not c.prepare(expr, {"x": c.Column(x)}, "binary64").route.startswith(
        "rational-shift-"
    )
    check()


@pytest.mark.parametrize("planes", [1, 2, 3, 4, 5, 6, 7])
def test_capacity_and_symmetry(planes, monkeypatch):
    """Check every diagonal against Python integers, including an odd tail."""
    a = (
        np.random.default_rng(planes)
        .integers(-(2**20), 2**20, size=(2, planes, 129))
        .astype(np.float64)
    )
    b = -a.copy()
    weights = [1 << (20 * k) for k in reversed(range(planes))]
    raw = [sum(int(x) * w for x, w in zip(row, weights, strict=True)) for row in a[0].T]
    expected = sum(x * x for x in raw)
    for native in [True, False]:
        if not native:
            monkeypatch.setattr(c.radix, "_LIB", None)
        assert c.moments.plane_dot(a, a, 20)[0] == expected
        assert c.moments.plane_dot(a, b, 20)[0] == -expected


@pytest.mark.parametrize("op", ["dot", "squaredDistance"])
def test_plan_cost_and_exact_alternatives(op):
    """Count each shared slot once and compare every forced implementation."""
    axis = tuple("abcd")
    u, v = (t.VectorInput(binding=k, axis=axis) for k in ("u", "v"))
    root = _op(op, u, v)
    sources: dict[str, tuple[Member, ...]] = {
        name: (
            Member(
                restart=0,
                column=i,
                label=i,
                words=tuple(np.array(values, np.float32).view(np.uint32).tolist()),
            ),
        )
        for i, (name, values) in enumerate(
            (("u", (1, -1, 2**-149, 2**119)), ("v", (2, 2, 2**-100, 0)))
        )
    }

    def evaluate(**options):
        return graph.evaluate_fields(
            (root, root), axis, sources, {}, "shared", **options
        )

    exact, _, default = evaluate()
    assert (
        exact == graph.compute_fields((root, root), axis, sources, {}, "reference")[0]
    )
    assert default.selected[-1] == "integer"
    single = graph.evaluate_fields((root,), axis, sources, {}, "shared")[2]
    assert default == single
    for index, route in enumerate(("fraction", "integer", "column")):
        values, _, selection = evaluate(force=index)
        assert values == exact and selection.selected[-1] == route
    assert evaluate(prices=(0, 0, 0, 0))[2].winner == 0
    cheap_column = evaluate(prices=(8, 1, 0, 0))[2]
    assert cheap_column.options == default.options
    assert cheap_column.selected[-1] == "column"
    with pytest.raises(ValueError, match="forced strategy"):
        evaluate(force=3)
    with pytest.raises(ValueError, match="work prices"):
        evaluate(prices=(1, 1, 1, -1))


def test_grouped_unequal_scales():
    """Keep a subnormal residual and different denominators across group means."""
    axis = ("a", "b")
    groups = {
        name: tuple(
            Member(
                restart=0,
                column=i,
                label=i,
                words=tuple(np.array(row, np.float32).view(np.uint32).tolist()),
            )
            for i, row in enumerate(rows)
        )
        for name, rows in (
            ("u", ((2**100, 1), (-(2**100), 3), (2**-149, 0))),
            ("v", ((2, -1), (3, 1))),
        )
    }
    u, v = (
        t.Reduce(
            op="mean", source=t.Select(binding=k, positions=tuple(range(len(rows))))
        )
        for k, rows in groups.items()
    )
    roots = (_op("dot", u, v), _op("squaredDistance", u, v))
    values, _, choice = graph.evaluate_fields(roots, axis, groups, {}, "shared")
    assert choice.selected.count("integer") == 4
    assert values[0] == Q(5, 6 << 149)
    assert graph.compute_fields(roots, axis, groups, {}, "reference")[0] == values
    assert (
        graph.evaluate_fields(roots, axis, groups, {}, "shared", force=0)[0] == values
    )
