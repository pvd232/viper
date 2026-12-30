"""Compare prepared arithmetic with the original exact v1 evaluator."""

from dataclasses import replace
from fractions import Fraction
from operator import index

import numpy as np
import pytest

from tests import _compiler as p
from tests import _sharing_cases
from tests._sharing_cases import AX, ROWS, SCOPE, call
from tests.test_portable_planning import _contrast
from viper import _portable_prepared as fast
from viper import _portable_sharing as cs
from viper import _portable_wide as wide
from viper.evidence import VerificationError

_setup = _sharing_cases.sharing_environment


def _compare(request, narrow):
    """Check repeated calls against the unoptimized authenticated interpreter."""
    expected = cs.evaluate(request, cs.discover(request))
    ready = fast.prepare(request)
    assert ready.int64 is narrow
    assert ready.evaluate() == ready.evaluate() == expected[0][1]
    return ready


def test_prepared_scalar(monkeypatch):
    """Prepare once, then execute the selected one-dot graph without decoding."""
    ready = _compare(_contrast(), True)
    assert ready.decision.winner == 1

    def unexpected(_):
        raise AssertionError("decoded a prepared member again")

    monkeypatch.setattr(cs, "units", unexpected)
    assert ready.evaluate() == 16
    with pytest.raises(ValueError):
        fast._freeze((1, 2)).setflags(write=True)


@pytest.mark.parametrize(
    ("x", "y", "narrow"),
    [
        ((2**30, 2**30), (2**30, 2**30), True),
        # Both products fit, but their sum would wrap to a negative value.
        ((2**31, 2**31), (2**31, 2**31), False),
        # A zero result alone cannot justify a narrow accumulator.
        ((2**32, 2**32), (2**32, -(2**32)), False),
        ((2**-149, -(2**-149)), (2**-149, 0), True),
        ((2**-149, 2**127), (2**-149, -(2**127)), False),
    ],
)
def test_integer_range(x, y, narrow):
    """Cross the signed accumulator boundary and the binary32 exponent range."""
    field = p.dot(p.input("x", AX), p.input("y", AX))
    item = call(3, [("z", field)], [("x", (4,)), ("y", (7,))], rows=(x, y, *ROWS[2:]))
    ready = _compare(cs.Request(SCOPE, (item,), ("B",)), narrow)
    if x[0] == 2**32:
        assert ready.dots and ready.dots[0].calls(2) == 2
    if x[1] == 2**127:
        assert not ready.dots
    assert ready.evaluate() == sum(Fraction(a) * Fraction(b) for a, b in zip(x, y))


def test_mixed_means():
    """Use unequal group sizes and a negative scale with an odd denominator."""
    u, v = p.mean("u", AX, (0, 1, 2)), p.mean("v", AX, (0, 1))
    delta = p.vsub(u, v)
    score = p.scale(p.Rational(numerator=-3, denominator=7), p.dot(delta, delta))
    item = call(3, [("z", score)], [("u", (4, 7, 9)), ("v", (16, 17))])
    ready = _compare(cs.Request(SCOPE, (item,), ("B",)), True)
    assert ready.denominator == 6


def test_guarded_subtraction():
    """Route an oversized difference to Python even when the dot is zero."""
    x, y, z = (p.input(n, AX) for n in "xyz")
    rows = ((2**62, 0), (-(2**62), 0), (0, 0), *ROWS[3:])
    item = call(
        4,
        [("z", p.dot(p.vsub(x, y), z))],
        [("x", (4,)), ("y", (7,)), ("z", (9,))],
        rows=rows,
    )
    assert _compare(cs.Request(SCOPE, (item,), ("B",)), False).evaluate() == 0


def test_admission():
    """Reject changed evidence, multiple outputs and invalid binary32 words."""
    request = _contrast()
    (item,) = request.calls
    with pytest.raises(VerificationError):
        fast.prepare(replace(request, calls=(replace(item, projection=b"{}"),)))
    with pytest.raises(VerificationError, match="VR-PLAN"):
        fast.prepare(_contrast(5))
    for word in (0x7F800000, 0xFFC00000, -1, 2**32):
        with pytest.raises(VerificationError, match="VR-MAP"):
            cs.units(word)


@pytest.mark.parametrize("width", [1, 2000, 8657, 8658, 17315])
def test_residue_blocks(width):
    """Exercise wrap, negative floor division and both sides of a block boundary."""
    a, b = 132621795328, 127546433536
    dot = wide.plan_dot(width, a, b)
    assert dot is not None
    assert dot == wide.Dot(8657, 12, 12)
    assert dot.calls(width) == 2 * ((width + 8656) // 8657)
    rng = np.random.default_rng(width)
    x = rng.integers(-a, a + 1, width, dtype=np.int64)
    y = rng.integers(-b, b + 1, width, dtype=np.int64)
    assert dot.run(x, y) == sum(i * j for i, j in zip(x.tolist(), y.tolist()))
    # Opposite signs and negative residues can put every correction on one side.
    for i, j in [(a, -b), (-a + 4095, -b + 4095), (2**32, 2**32)]:
        x.fill(i)
        y.fill(j)
        assert dot.run(x, y) == width * i * j


def test_shift_search():
    """Compare the staircase against every shift pair and optimal block packing."""
    rng = np.random.default_rng(241717)
    for _ in range(80):
        a, b = (index(rng.integers(1, 1 << int(k))) for k in rng.integers(12, 61, 2))
        n = index(rng.integers(1, 20001))
        direct = wide.LIMIT // (a * b)
        capacity = 2 * direct
        for shift in range(a.bit_length() + 1):
            for q in range(b.bit_length() + 1):
                u, v = 1 << shift, 1 << q
                high = (-(-a // u)) * (-(-b // v))
                err = a * (v - 1) + b * (u - 1) + (u - 1) * (v - 1)
                capacity = max(capacity, wide.LIMIT // max(high, err))
        dot = wide.plan_dot(n, a, b)
        if not capacity:
            assert dot is None
            continue
        assert dot is not None
        # k pairs of calls cover k*capacity coordinates. One extra covers direct.
        k, tail = divmod(n, capacity)
        assert dot.calls(n) == 2 * k + (tail > 0) + (tail > direct)
        if dot.left or dot.right:
            assert dot.span == capacity
    assert wide.plan_dot(2, 1 << 60, 1 << 60) is None
