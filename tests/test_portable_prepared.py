"""Compare prepared arithmetic with the original exact v1 evaluator."""

from dataclasses import replace
from fractions import Fraction

import pytest

from tests import _sharing_cases
from tests._sharing_cases import AX, ROWS, SCOPE, call
from tests.test_portable_planning import _contrast
from viper import _portable_prepared as fast
from viper import _portable_sharing as cs
from viper import portable as p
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
