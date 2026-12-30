"""Differential tests for fused dyadic reductions and lane-local projection."""

from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction

import numpy as np
import pytest

from viper import _portable_columns as cc
from viper import _portable_tree as tree

_native = pytest.mark.skipif(cc.radix._LIB is None, reason="optional native kernel")


def _plan(a, op):
    axis = tuple(map(str, range(a.shape[1])))
    source = tree.Coordinates(vector=tree.VectorInput(binding="a", axis=axis))
    node = tree.Reduce(op=op, source=source)
    return cc.prepare(node, {"a": cc.Column(a, axis=axis)}, "binary64")


def _check(a, op, expected):
    """Independently round exact rationals and check the entire result bit pattern."""
    width = a.shape[1]
    target = np.array(
        [
            float(sum(map(Fraction, row), Fraction()) / (width if op == "mean" else 1))
            for row in a.tolist()
        ]
    )
    plan = _plan(a, op)
    if expected is not None:
        assert plan.route.startswith("planes64-") == expected
    a[:] = 0
    answer = plan.run()
    assert isinstance(answer, np.ndarray) and answer.tobytes() == target.tobytes()
    answer[:] = 7
    fresh = plan.run()
    assert isinstance(fresh, np.ndarray) and np.array_equal(fresh, target)


@_native
@pytest.mark.parametrize("width", [4, 5, 7, 8, 9, 15, 16, 31, 64, 127, 512, 1024, 2003])
@pytest.mark.parametrize("op", ["sum", "mean"])
def test_fused_rows(width, op):
    """Check tails, scales, cancellation, ties, all-zero rows and input ownership."""
    rng = np.random.default_rng(712 + width)
    a = rng.uniform(-1, 1, (11, width))
    a[:5] = -0.0
    a[1, :4] = [1, -1, 0.75, -0.75]
    a[2, :4] = [1, -1, np.nextafter(0.5, 1.0), -0.5]
    a[3, :2] = [1, np.nextafter(1.0, 2.0)]
    a[4, :2] = [1, 1 + 3 * 2.0**-52]
    a[5] *= 2.0**340
    a[6] *= 2.0**-340
    _check(a, op, op == "sum" or width & (width - 1) == 0)


@_native
@pytest.mark.parametrize("exp, admitted", [(-32, True), (-33, False), (-400, False)])
def test_capacity_boundary(exp, admitted):
    """At s = 10 the largest legal exponent span is exactly 32."""
    a = np.ones((2, 1024))
    a[0, 0] = 2.0**exp
    _check(a, "sum", admitted)


@_native
def test_subnormal_and_fallback(monkeypatch):
    """A subnormal declines the split. Absence of the optional library is legal."""
    _check(np.array([[2.0**-1074, 0, -1, 1]]), "sum", False)
    monkeypatch.setattr(cc.radix, "_LIB", None)
    _check(np.array([[0.25, 0.5, 0.75, -0.25]]), "mean", False)


@_native
def test_worker_rounding_failure(monkeypatch):
    """Never publish a partially filled output when a worker rejects its environment."""
    plan = _plan(np.ones((2, 32)), "sum")
    monkeypatch.setattr(cc.radix._LIB, "planes64", lambda *args: 0)
    with pytest.raises(ArithmeticError):
        plan.run()


@_native
def test_concurrent_reduction():
    """Each invocation owns its return buffer and all worker scratch."""
    a = np.random.default_rng(5).normal(size=(129, 1024))
    plan = _plan(a, "mean")
    assert plan.route == "planes64-mean"
    with ThreadPoolExecutor(3) as pool:
        xs = list(pool.map(lambda _: plan.run(), range(6)))
    first = xs[0]
    assert isinstance(first, np.ndarray)
    assert all(isinstance(x, np.ndarray) and np.array_equal(x, first) for x in xs)
    assert len({id(x) for x in xs}) == len(xs)


@_native
@pytest.mark.parametrize("n", [64, 65, 127, 129, 513])
def test_division_projection(n):
    """Exercise SIMD and scalar remainders, exact zero and signed denominators."""
    a, b, d = np.random.default_rng(n).normal(size=(3, n))
    a[::3] = 0
    b[1::7] = np.nextafter(1.0, 2.0)
    d[2::5] = -1
    x, y, z = (tree.ScalarInput(binding=k) for k in "xyz")
    expr = tree.Binary(op="div", left=tree.Binary(op="mul", left=x, right=y), right=z)
    plan = cc.prepare(
        expr, dict(x=cc.Column(a), y=cc.Column(b), z=cc.Column(d)), "binary64"
    )
    assert plan.route == "screen-circuit-binary64"
    ref = np.array(
        [
            float(Fraction(x0) * Fraction(y0) / Fraction(z0))
            for x0, y0, z0 in zip(a, b, d, strict=True)
        ]
    )
    out = plan.run()
    assert isinstance(out, np.ndarray) and out.tobytes() == ref.tobytes()
