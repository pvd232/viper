"""Compare prepared v2 arithmetic with exact row-by-row Python references."""

from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction as Q

import numpy as np
import pytest

from viper import _portable_columns as cc
from viper import _portable_radix as radix
from viper import _portable_tree as t
from viper._portable_types import Rational

_X, _Y, _Z = (t.ScalarInput(binding=k) for k in "xyz")


def _op(op, x, y):
    return t.Binary(op=op, left=x, right=y)


def _ref(plan):
    value = plan.run()
    assert isinstance(value, cc.Exact)
    return value.fractions()


def _literal(q):
    return t.Constant(value=Rational(numerator=q.numerator, denominator=q.denominator))


def test_share_and_factor():
    """Both uses of x share a multiply after factoring, even across scales."""
    u = _op("add", _op("mul", _X, _Y), _op("mul", _Z, _X))
    col = cc.Column(np.arange(5), 7)
    p = cc.prepare(u, dict(x=col, y=col, z=col))
    assert p.operations == ("add", "mul")
    col.values[:] = -1
    answer = p.run()
    assert isinstance(answer, cc.Exact)
    answer.numerators[:] = 0
    assert _ref(p) == tuple(Q(2 * i * i, 49) for i in range(5))


@pytest.mark.parametrize("hidden", ["mul", "zero", "self", "sub", "nested"])
def test_strict(hidden):
    """Simplification preserves rejection of every original partial operand."""
    ratio = _op("div", _X, _Y)
    expr = {
        "mul": _op("mul", _literal(Q(0)), ratio),
        "zero": t.Power(base=ratio, exponent=0),
        "self": _op("div", _Y, _Y),
        "sub": _op("sub", ratio, ratio),
        "nested": t.Power(base=_Y, exponent=-2),
    }[hidden]
    with pytest.raises(ZeroDivisionError):
        cc.prepare(
            expr, dict(x=cc.Column(np.arange(3)), y=cc.Column(np.array([2, 0, 4])))
        )


def test_guard_before_reuse():
    """A validated nonzero divisor may be cancelled inside one snapshot."""
    a = np.array([1, -2, 3])
    p = cc.prepare(_op("div", _X, _X), {"x": cc.Column(a)})
    assert p.guards == 1 and p.operations == ()
    a[:] = 0
    assert _ref(p) == (1, 1, 1)


@pytest.mark.parametrize("d", [3, 2**31, 2**70])
def test_width_and_order(d):
    """Check mixed signed denominators, power, order, strict cutoffs and ties."""
    a, b = [np.asarray(v, dtype=object) for v in [[2, 1, -2, 0, 5], [2, 1, -2, -1, -5]]]
    cols = {"x": cc.Column(a, d), "y": cc.Column(b, 3)}
    expr = _op("div", _X, _Y)
    vals = [Q(x, d) / Q(y, 3) for x, y in zip(a, b, strict=True)]
    assert _ref(cc.prepare(expr, cols)) == tuple(vals)
    for out, arg, want in (
        ("sign", None, [1, 1, 1, 0, -1]),
        ("above", Q(3, d), [False] * 5),
        ("rank", None, [4, 3, 0, 1, 2]),
        ("top", 2, [True, True, False, False, False]),
        ("bottom", 2, [False, False, False, True, True]),
    ):
        res = cc.prepare(expr, cols, out, arg).run()
        assert isinstance(res, np.ndarray) and res.tolist() == want
    inv = t.Power(base=_Y, exponent=-3)
    assert _ref(cc.prepare(inv, cols)) == tuple(Q(3, j) ** 3 for j in b)


@pytest.mark.parametrize(
    "op",
    ["dot", "squaredDistance", "sum", "mean", "product", "count", "populationVariance"],
)
def test_vector(op):
    """Mean, geometry and variance agree with their exact definitions."""
    a = np.array([[1, 2, -3], [4, -5, 6]], np.int64)
    axis = ("a", "b", "c")
    u = t.VectorInput(binding="x", axis=axis)
    v = t.VectorInput(binding="y", axis=axis)
    args = dict(x=cc.Column(a, 3, axis), y=cc.Column(a, 4, axis))
    if op in ("dot", "squaredDistance"):
        node = _op(op, u, v)
    else:
        node = t.Reduce(op=op, source=t.Coordinates(vector=u))

    def one(row):
        x, y = ([Q(int(i), k) for i in row] for k in (3, 4))
        return dict(
            dot=sum(i * j for i, j in zip(x, y, strict=True)),
            squaredDistance=sum((i - j) ** 2 for i, j in zip(x, y, strict=True)),
            sum=sum(x),
            mean=sum(x) / 3,
            product=x[0] * x[1] * x[2],
            count=3,
            populationVariance=sum((j - sum(x) / 3) ** 2 for j in x) / 3,
        )[op]

    assert _ref(cc.prepare(node, args)) == tuple(map(one, a))


def test_guard_layout():
    """Reject incompatible axes, wrong shapes, changed records and invalid values."""
    u = t.VectorInput(binding="x", axis=("a", "b"))
    with pytest.raises(ValueError):
        cc.prepare(
            _op("dot", u, u), dict(x=cc.Column(np.ones((1, 2)), axis=("b", "a")))
        )
    for a in (
        np.ones((1, 2)),
        np.array([np.nan]),
        np.array([True]),
        np.array([True], object),
    ):
        with pytest.raises(ValueError):
            cc.prepare(_X, dict(x=cc.Column(a)))
    expr = _op("add", _X, _X)
    object.__setattr__(expr, "op", "substitute")
    with pytest.raises(ValueError):
        cc.prepare(expr, dict(x=cc.Column(np.ones(2))))
    with pytest.raises(ValueError):
        cc.prepare(_X, dict(x=cc.Column(np.ones(2))), "top", True)


@pytest.mark.parametrize(
    "op", ["count", "sum", "product", "mean", "populationVariance"]
)
def test_empty(op):
    """Keep the empty identities and the nonempty domain of mean and variance."""
    source = t.Coordinates(vector=t.VectorInput(binding="x", axis=()))
    expr = t.Reduce(op=op, source=source)
    args = dict(x=cc.Column(np.empty((2, 0)), axis=()))
    if op in ("mean", "populationVariance"):
        with pytest.raises(ZeroDivisionError):
            cc.prepare(expr, args)
    else:
        assert _ref(cc.prepare(expr, args)) == ((1, 1) if op == "product" else (0, 0))


@pytest.mark.parametrize("kind", [np.float32, np.float64])
@pytest.mark.parametrize("native", [False, True])
def test_cancellation(kind, native, monkeypatch):
    """Recover values hidden by cancellation, with and without compiled helpers."""
    if not native:
        monkeypatch.setattr(radix, "_LIB", None)
    axis = tuple(map(str, range(256)))
    x = t.VectorInput(binding="x", axis=axis)
    y = t.VectorInput(binding="y", axis=axis)
    a = np.zeros((32, 256), kind)
    a[:, :3] = [2.0**65, 1, -(2.0**65)]
    cols = dict(x=cc.Column(a, axis=axis), y=cc.Column(np.ones_like(a), axis=axis))
    fmt = "binary32" if kind == np.float32 else "binary64"
    for node in [_op("dot", x, y), t.Reduce(op="sum", source=t.Coordinates(vector=x))]:
        p = cc.prepare(node, cols, fmt)
        with ThreadPoolExecutor(3) as pool:
            assert all(
                np.array_equal(z, np.ones(32))
                for z in pool.map(lambda _: p.run(), range(6))
            )
        assert _ref(cc.prepare(node, cols)) == (Q(1),) * 32


@pytest.mark.parametrize(
    "kind,fmt", [(np.float32, "binary32"), (np.float64, "binary64")]
)
def test_primitive_and_circuit(kind, fmt):
    """Check the final rounding of fused and divided expressions on every row."""
    rng = np.random.default_rng(1777)
    a, b, z = (rng.normal(size=1031).astype(kind) for _ in range(3))
    a[:4] = [1, -1, 0, 1]
    b[:4] = [1, -2, 1, -0.5]
    z[:4] = [-1, -2, -1, 0.5]
    cols = {k: cc.Column(v) for k, v in zip("xyz", (a, b, z), strict=True)}
    term = _op("add", _op("mul", _X, _Y), _Z)
    ratio = _op("div", term, _op("add", _X, _Y))
    for node in [_op("mul", _X, _Y), term, ratio]:
        p = cc.prepare(node, cols, fmt)
        got = p.run()
        assert isinstance(got, np.ndarray)
        if radix._LIB is not None and node == ratio:
            assert "circuit" in p.route
        for i, (u, v, w) in enumerate(zip(a, b, z, strict=True)):
            x, y, d = map(lambda s: Q(float(s)), (u, v, w))
            q = x * y if node.op == "mul" else x * y + d
            if node == ratio:
                q /= x + y
            # Each representable neighbor has distance at least that of the result.
            val = Q(float(got[i]))
            if not q:
                assert val == 0 and not np.signbit(got[i])
            for direction in [-np.inf, np.inf]:
                adjacent = np.nextafter(got[i], kind(direction))
                assert abs(q - val) <= abs(q - Q(float(adjacent)))


def test_rounding_edges():
    """Resolve midpoint ties, one-bit perturbations, negative zero and overflow."""
    half = 1 + Q(1, 2**24)
    for q, z in [(half, 1.0), (half + Q(1, 2**110), 1 + 2**-23), (-Q(1, 2**150), -0.0)]:
        actual = cc.prepare(_literal(q), {}, "binary32").run()
        assert (
            isinstance(actual, np.ndarray)
            and actual.tobytes() == np.array([z], np.float32).tobytes()
        )
    with pytest.raises(OverflowError):
        cc.prepare(_literal(Q(2**128)), {}, "binary32").run()
    a = np.array([np.finfo(float).max, np.nextafter(0.0, 1.0), -0.0])
    result = cc.prepare(_X, dict(x=cc.Column(a)), "binary64").run()
    assert (
        isinstance(result, np.ndarray)
        and np.array_equal(result, a)
        and not np.signbit(result[2])
    )
