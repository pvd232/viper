"""Compare prepared v2 arithmetic with exact row-by-row Python references."""

import ctypes
import struct
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction as Q

import numpy as np
import pytest

from viper import _portable_columns as cc
from viper import _portable_radix as radix
from viper import _portable_screen as screen
from viper import _portable_tree as t
from viper import _subprocess as subprocess
from viper._portable_types import Rational

_X, _Y, _Z = (t.ScalarInput(binding=k) for k in "xyz")


def _op(op, x, y):
    return t.Binary(op=op, left=x, right=y)


def _array(plan: cc.Program) -> np.ndarray:
    """Binary-output programs must return an array, even for exact inputs."""
    result = plan.run()
    assert isinstance(result, np.ndarray)
    return result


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
                for z in pool.map(lambda _: _array(p), range(6))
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


@pytest.mark.parametrize(
    "kind,fmt", [(np.float32, "binary32"), (np.float64, "binary64")]
)
def test_total_unary_plans(kind, fmt):
    """Dispatch single-round powers and preserve the strict reciprocal domain."""
    a = np.array([-2.0, 0.0, 3.0, 1.25], kind)
    expr = t.Power(base=_X, exponent=2)
    plan = cc.prepare(expr, {"x": cc.Column(a)}, fmt)
    assert plan.route == "single-" + fmt
    expected = np.square(a)
    a[:] = 0
    assert np.array_equal(_array(plan), expected)
    inv = t.Power(base=_X, exponent=-1)
    with pytest.raises(ZeroDivisionError):
        cc.prepare(inv, {"x": cc.Column(a)}, fmt)
    b = np.array([-4, 7, 9], kind)
    plan = cc.prepare(inv, {"x": cc.Column(b)}, fmt)
    assert plan.route == "direct-reciprocal"
    assert np.array_equal(_array(plan), kind(1) / b)


@pytest.mark.parametrize(
    "kind,fmt", [(np.float32, "binary32"), (np.float64, "binary64")]
)
@pytest.mark.parametrize("width", [1, 3, 64, 129])
@pytest.mark.parametrize("op", ["mean", "squaredDistance", "populationVariance"])
def test_digit_reductions(kind, fmt, width, op):
    """Exercise zero planes, cancellation and repetition on private snapshots."""
    axis = tuple(map(str, range(width)))
    rng = np.random.default_rng(318 + width)
    x, y = [rng.normal(size=(9, width)).astype(kind) for _ in range(2)]
    x[0] = 0
    x[1] = np.nextafter(kind(1), kind(2))
    x[1, ::2] = 1
    y[2] = x[2]
    x[3] = kind(2.0**-42)
    y[3] = kind(2.0**-41)
    u = t.VectorInput(binding="x", axis=axis)
    v = t.VectorInput(binding="y", axis=axis)
    node = (
        _op("squaredDistance", u, v)
        if op == "squaredDistance"
        else t.Reduce(op=op, source=t.Coordinates(vector=u))
    )
    cols = {"x": cc.Column(x, axis=axis), "y": cc.Column(y, axis=axis)}
    p = cc.prepare(node, cols, fmt)
    if op != "mean" and kind == np.float32:
        assert p.route == "screen32-refine"
    if kind == np.float64 and width == 129:
        assert p.route.startswith("digits-")
    want = _ref(cc.prepare(node, cols))
    x[:] = 0
    y[:] = 2
    result = p.run()
    assert isinstance(result, np.ndarray)
    assert result.dtype == kind
    for z, q in zip(result, want, strict=True):
        val = Q(float(z))
        for direction in (kind(np.inf), kind(-np.inf)):
            near = Q(float(np.nextafter(z, direction)))
            assert abs(val - q) <= abs(near - q)
            if abs(val - q) == abs(near - q):
                assert int.from_bytes(z.tobytes(), "little") % 2 == 0
    original = result.tobytes()
    result[:] = 13
    with ThreadPoolExecutor(3) as pool:
        assert all(
            isinstance(r, np.ndarray) and r.tobytes() == original
            for r in pool.map(lambda _: p.run(), range(4))
        )


def test_empty_and_subnormal_means():
    """Rounding negative half a subnormal retains its negative zero."""
    for kind, fmt in [(np.float32, "binary32"), (np.float64, "binary64")]:
        for width in (0, 2):
            axis = tuple(map(str, range(width)))
            v = t.VectorInput(binding="x", axis=axis)
            mean = t.Reduce(op="mean", source=t.Coordinates(vector=v))
            a = np.zeros((1, width), kind)
            if width == 0:
                with pytest.raises(ZeroDivisionError):
                    cc.prepare(mean, {"x": cc.Column(a, axis=axis)}, fmt)
            else:
                a[0, 0] = -np.finfo(kind).smallest_subnormal
                z = cc.prepare(mean, {"x": cc.Column(a, axis=axis)}, fmt).run()
                assert isinstance(z, np.ndarray) and z[0] == 0 and np.signbit(z[0])


def test_fusions_match_only_bound_variables():
    """Reject a captured parameter and a mismatch of named axes."""
    axis = ("a", "b")
    u = t.VectorInput(binding="u", axis=axis)
    v = t.VectorInput(binding="v", axis=axis)
    a, b = t.Coordinates(vector=u), t.Coordinates(vector=v)
    cols = {
        "u": cc.Column(np.array([[1.0, 2.0]]), axis=axis),
        "v": cc.Column(np.array([[3.0, 5.0]]), axis=axis),
    }
    mapped = t.Map(source=a, body=t.Power(base=_X, exponent=2))
    zipped = t.ZipWith(left=a, right=b, body=_op("mul", _X, _Y))
    for series, want in [(mapped, 5), (zipped, 13)]:
        node = t.Reduce(op="sum", source=series)
        assert _ref(cc.prepare(node, cols)) == (Q(want),)
        assert np.array_equal(_array(cc.prepare(node, cols, "binary64")), [want])
    bad = t.Coordinates(vector=t.VectorInput(binding="v", axis=axis[::-1]))
    for src in (
        t.Map(source=a, body=t.Power(base=_Z, exponent=2)),
        t.ZipWith(left=a, right=bad, body=_op("mul", _X, _Y)),
    ):
        with pytest.raises(ValueError):
            cc.prepare(t.Reduce(op="sum", source=src), cols, "binary64")


def test_denominator_evidence_and_mutation():
    """Skip normalization only for positive denominators in validated inputs."""
    a, b = [np.array(v, np.int64) for v in ((2, -3, 5), (4, 3, 2))]
    expr = _op("mul", _op("div", _X, _Y), _op("div", _Z, _Y))
    cols = {"x": cc.Column(a), "y": cc.Column(b), "z": cc.Column(a)}
    plan = cc.prepare(expr, cols)
    assert plan.route.startswith("positive-")
    b[1] = -3
    unknown = cc.prepare(expr, cols)
    assert not unknown.route.startswith("positive-")
    b[:] = 0
    assert _ref(plan) == _ref(unknown) == (Q(1, 4), Q(1), Q(25, 4))
    with pytest.raises(ZeroDivisionError):
        cc.prepare(expr, cols)


def test_projection_keeps_fresh_outputs_and_axis_checks():
    """Preserve requested labels, immutability and output ownership."""
    axis = ("a", "b")
    u = t.VectorInput(binding="x", axis=axis)
    node = t.Coordinate(vector=u, name="a")
    source = np.array([[1.0, 3.0], [2.0, 5.0]])
    plan = cc.prepare(node, {"x": cc.Column(source, axis=axis)}, "binary64")
    assert plan.route == "coordinate-copy"
    z = plan.run()
    assert isinstance(z, np.ndarray)
    z[:] = 0
    source[:] = 3
    assert np.array_equal(_array(plan), [1.0, 2.0])
    with pytest.raises(ValueError):
        cc.prepare(node, {"x": cc.Column(source, axis=axis[::-1])}, "binary64")


def _packet32(x, y, lo, hi, word, flag=1):
    """Write the format independently of the production serializer."""
    head = struct.pack("<4sIII", b"VSC2", int(y is not None), 1, len(x))
    values = x if y is None else x + y
    return head + struct.pack(f"<{len(values)}fddIB", *values, lo, hi, word, flag)


@pytest.mark.parametrize(
    "x,y,target,word",
    [
        ([0.0], [-0.0], 0.0, 0),
        ([2.0**-75], [0.0], 2.0**-150, 0),
        ([2.0**-75] * 3, [0.0] * 3, 3.0 * 2**-150, 2),
        ([1.0, 2.0**-12], [0.0, 0.0], 1.0 + 2.0**-24, 0x3F800000),
        ([1.0] + [2.0**-12] * 3, [0.0] * 4, 1.0 + 3.0 * 2**-24, 0x3F800002),
        ([1.0, 3.0], None, 1.0, 0x3F800000),
        ([-1.0, 0.0, 1.0], None, 2.0 / 3.0, 0x3F2AAAAB),
    ],
)
def test_screen_accepts_only_nearest_even(x, y, target, word):
    """Verify exact ties in both directions and an inexact binary64 bracket."""
    if len(x) == 3 and y is None:
        lo, hi = target, np.nextafter(target, np.inf)
    else:
        lo = hi = target
    screen._verify(_packet32(x, y, lo, hi, word))
    screen._verify(_packet32(x, y, 0, 0, word, 0))
    for wrong in (word ^ 1, word | 0x80000000, 0x7F800000, 0x7FC00001):
        for branch in (0, 1):
            with pytest.raises(ArithmeticError):
                screen._verify(_packet32(x, y, lo, hi, wrong, branch))


def test_reject_bad_screen_packets():
    """Equal endpoint casts cannot rescue an invalid enclosure or layout."""
    one = 0x3F800000
    packet = _packet32([1.0], [0.0], 1.0, 1.0, one)
    screen._verify(packet)
    above = np.nextafter(1.0, np.inf)
    below = np.nextafter(1.0, -np.inf)
    for data in (
        b"",
        packet[:-1],
        packet + b"\x00",
        b"VSC1" + packet[4:],
        packet[:4] + b"\x02" + packet[5:],
        packet[:8] + bytes(4) + packet[12:],
        packet[:12] + bytes(4) + packet[16:],
        packet[:-1] + b"\x02",
        _packet32([1.0], [0.0], above, above, one),
        _packet32([1.0], [0.0], below, below, one),
        _packet32([1.0], [0.0], above, below, one),
        _packet32([1.0], [0.0], 0.0, 2.0, one),
        _packet32([1.0], [0.0], 1.0, np.inf, one),
        _packet32([1.0], [0.0], np.nan, 1.0, one),
        _packet32([np.inf], [0.0], 1.0, 1.0, one),
        _packet32([0.0], [np.nan], 0.0, 0.0, 0),
        _packet32([2.0**64], [0.0], 0.0, 0.0, 0x7F7FFFFF, 0),
    ):
        with pytest.raises(ArithmeticError):
            screen._verify(data)


def test_trace_reuse_and_rejection(monkeypatch):
    """A rejected recheck leaves the last good transcript intact."""
    x = np.asarray([[1.0], [2.0]], np.float32)
    y = np.zeros_like(x)
    w = screen.Witness("squaredDistance", [x, y])
    x[:] = 0
    with pytest.raises(ValueError):
        w.arrays[0].setflags(write=True)
    verify = screen._verify
    calls = []

    def checked(packet):
        calls.append(packet)
        verify(packet)

    monkeypatch.setattr(screen, "_verify", checked)
    endpoints = np.asarray([1.0, 4.0], np.float64)
    words = endpoints.astype(np.float32)
    flags = np.ones(2, bool)

    def run():
        return w.release(endpoints, endpoints, words, flags)

    with ThreadPoolExecutor(4) as pool:
        outputs = list(pool.map(lambda _: run(), range(6)))
    outputs[0][:] = -10
    assert np.array_equal(run(), words)
    assert len(calls) == 1
    for _ in range(2):
        with pytest.raises(ArithmeticError):
            w.release(endpoints, endpoints, words[::-1], flags)
    assert len(calls) == 3
    run()
    assert len(calls) == 3
    w.release(endpoints, np.nextafter(endpoints, np.inf), words, flags)
    w.release(endpoints, endpoints, words, ~flags)
    assert len(calls) == 5
    with pytest.raises(ArithmeticError):
        w.release(endpoints[:-1], endpoints, words, flags)


def test_wrong_machine_result_after_warmup(monkeypatch):
    """Corrupt the reduction itself after a successful plan execution."""
    x = np.asarray([[1.0, 2.0]], np.float32)

    def unexpected(*args):
        pytest.fail("well-separated rows should not need refinement")

    plan = cc.moments.plan("squaredDistance", [x, np.zeros_like(x)], unexpected)
    assert plan is not None and plan[0] == "screen32-refine"
    assert plan[1]()[0] == 5.0
    monkeypatch.setattr(np, "einsum", lambda *args: np.array([6.0]))
    with pytest.raises(ArithmeticError, match="Lean rejected"):
        plan[1]()


def test_missing_checker_declines_screen(monkeypatch):
    """Without the executable the compiler can still use integer digits."""
    monkeypatch.setattr(screen, "available", lambda: False)
    x = np.asarray([[1.0, 2.0]], np.float32)

    def finish(nums, den):
        return np.asarray(nums / den, np.float32)

    plan = cc.moments.plan("squaredDistance", [x, np.zeros_like(x)], finish)
    assert plan is not None and plan[0].startswith("digits-")
    assert plan[1]()[0] == 5.0


def test_binary_snapshot_zero_and_subnormal_bits():
    """Canonicalize only the two encodings of exact zero."""
    bits = np.asarray([0, 0x80000000, 1, 0x80000001], np.uint32)
    saved = cc._snapshot(cc.Column(bits.view(np.float32)))
    assert saved.values.view(np.uint32).tolist() == [0, 0, 1, 0x80000001]


@pytest.mark.parametrize("width", [3, 8, 31, 32, 33, 64, 65])
def test_product_refinement_and_range(width):
    """Exercise exact zero, negative underflow, scale cancellation and tails."""
    rng = np.random.default_rng(width)
    x = rng.uniform(0.875, 1.125, (65, width)).astype(np.float32)
    x[0, :2] = [-3, 0]
    x[1, :] = 1
    x[1, :2] = [2**-9, -(2**9)]
    axis = tuple(map(str, range(width)))
    expr = t.Reduce(
        op="product", source=t.Coordinates(vector=t.VectorInput(binding="x", axis=axis))
    )

    def build():
        return cc.prepare(expr, {"x": cc.Column(x, axis=axis)}, "binary32")

    plan = build()
    if radix._LIB is not None:
        if width <= 16 and radix._LIB.adaptive_ready():
            assert plan.route == "adaptive-product-binary32"
        else:
            assert (plan.route == "product-binary32") == (width <= 64)
    exact = _ref(cc.prepare(expr, {"x": cc.Column(x, axis=axis)}))
    got = plan.run()
    assert isinstance(got, np.ndarray)
    assert (
        got.tobytes()
        == np.array(
            [cc._round32(q.numerator, q.denominator) for q in exact], np.float32
        ).tobytes()
    )
    x[0] = 1
    x[0, :3] = [-(2**-50), 2**-50, 2**-50]
    y = build().run()
    assert isinstance(y, np.ndarray) and y[0] == 0 and np.signbit(y[0])
    x[0, :3] = [2**50, 2**50, 2**50]
    with pytest.raises(OverflowError):
        build().run()


@pytest.mark.parametrize(
    "op", ["dot", "sum", "mean", "populationVariance", "squaredDistance"]
)
def test_long_binary32_reductions(op):
    """Cross the native size guard, including tail lanes and severe cancellation."""
    width = 257 if op != "mean" else 256
    rng = np.random.default_rng(8134)
    a, b = [rng.standard_normal((19, width)).astype(np.float32) for _ in range(2)]
    a[0] = 0
    a[0, :3] = [2**65, 1, -(2**65)]
    b[0] = 1
    if op in ("populationVariance", "squaredDistance"):
        a[0, :3] = [2**28, 1, -(2**28)]
    a[1] = b[1]
    a[2] = 1
    a[3] = 0
    a[3, :2] = [1, 2**-24]
    b[3] = 1
    axis = tuple(map(str, range(width)))
    u, v = (t.VectorInput(binding=k, axis=axis) for k in ("x", "y"))
    expr = (
        _op(op, u, v)
        if op in ("dot", "squaredDistance")
        else t.Reduce(op=op, source=t.Coordinates(vector=u))
    )
    cols = dict(x=cc.Column(a, axis=axis), y=cc.Column(b, axis=axis))
    expected = _ref(cc.prepare(expr, cols))
    bits = np.array(
        [cc._round32(q.numerator, q.denominator) for q in expected], np.float32
    ).tobytes()
    plan = cc.prepare(expr, cols, "binary32")
    a[:] = 0
    b[:] = 1
    with ThreadPoolExecutor(3) as pool:
        assert all(
            isinstance(z, np.ndarray) and z.tobytes() == bits
            for z in pool.map(lambda _: plan.run(), range(5))
        )


def test_machine_moment_fault(monkeypatch):
    """A damaged native estimate must fail the unchanged executable check."""
    if radix._LIB is None:
        pytest.skip("requires compiled radix")
    x = np.ones((32, 128), np.float32)

    class Bad:
        @staticmethod
        def moments32(*args):
            for ptr in args[-2:]:
                np.ctypeslib.as_array((ctypes.c_double * 32).from_address(ptr))[:] = 257

    monkeypatch.setattr(radix, "_LIB", Bad())
    plan = cc.moments.plan(
        "squaredDistance",
        [x, np.zeros_like(x)],
        lambda *_: pytest.fail("unexpected refinement"),
    )
    assert plan is not None
    with pytest.raises(ArithmeticError, match="Lean rejected"):
        plan[1]()


@pytest.mark.parametrize("op", ["cube", "ratio", "literal", "factor"])
def test_signed_circuit_tails(op):
    """Compare circuit tails and signed zero with exact rational evaluation."""
    rng = np.random.default_rng(19)
    a, b, d = [rng.normal(size=1037).astype(np.float32) for _ in range(3)]
    a[:6] = [0, 2**-51, -(2**-51), -1, 1, 2**-25]
    b[:6] = [1, 1, 1, np.nextafter(np.float32(1), np.float32(0)), 2, 1]
    d[:6] = [1, 0, 1, -1, -2, -1]
    expr = {
        "cube": t.Power(base=_X, exponent=3),
        "ratio": _op("div", _op("add", _op("mul", _X, _Y), _Z), _op("add", _X, _Y)),
        "literal": _op("add", _X, _literal(Q(1, 3))),
        "factor": _op("mul", _X, _op("add", _Y, _Z)),
    }[op]
    cols = {k: cc.Column(x) for k, x in zip("xyz", [a, b, d], strict=True)}
    want = _ref(cc.prepare(expr, cols))
    out = cc.prepare(expr, cols, "binary32").run()
    assert isinstance(out, np.ndarray)
    assert (
        out.tobytes()
        == np.array(
            [cc._round32(q.numerator, q.denominator) for q in want], np.float32
        ).tobytes()
    )


def test_signed_audit_packets():
    """Exercise the audit binary on midpoint parity, underflow, sign and framing."""
    checker = screen._CHECKER.with_name("verifyColumns32")

    def audit(code, values, result, ok, suffix=b""):
        packet = struct.pack("<4sIII", b"VCA1", code, 1, len(values))
        packet += np.asarray(values, "<f4").tobytes() + struct.pack("<I", result)
        r = subprocess.run([str(checker)], input=packet + suffix, capture_output=True)
        assert (r.returncode, r.stdout, r.stderr) == (
            (0, b"VCA1\n", b"") if ok else (1, b"", b"")
        )

    audit(0, [1, 2**-24], 0x3F800000, True)
    audit(0, [1, 2**-24], 0x3F800001, False)
    audit(4, [-2], 0xC1000000, True)
    audit(4, [-2], 0x41000000, False)
    audit(3, [-(2**-75), 2**-75], 0x80000000, True)
    audit(3, [-(2**-75), 2**-75], 0, False)
    audit(5, [1, -1, 1], 0, False)
    audit(7, [np.inf], 0, False)
    audit(2, [1, 2, 3], 0, False)
    audit(9, [0], 0, False)
    audit(0, [0], 0, False, b"x")
