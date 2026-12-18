"""Check compilation against exact Python operands and the authorized evaluator."""

from dataclasses import replace
from fractions import Fraction
from random import Random
from typing import Any, cast

import numpy as np
import pytest

from tests import _compiler as p
from tests import _sharing_cases
from tests._sharing_cases import AX, pair, repeated
from tests.test_portable_bank import _open
from tests.test_portable_gram import _bank
from viper import _portable_energy as energy
from viper import _portable_resident as resident
from viper import _portable_sharing as cs
from viper._portable_plan import Formula
from viper.evidence import VerificationError

_setup = _sharing_cases.sharing_environment
Dot = resident.Dot


def test_frozen_program(monkeypatch):
    """Validate once, preserve duplicates, and recompute on every invocation."""
    x = np.array([[1, -2, 4], [-4, 3, -1]], dtype="<f4")
    args = _open(_bank(x, [(0, 1)]))
    s = args[0]
    seen = []

    def watch(rows):
        def bind(edges):
            assert edges == ((0, 1), (1, 1))

            def compute():
                seen.append(edges)
                return tuple(
                    sum(a * b for a, b in zip(rows[i], rows[j], strict=True))
                    for i, j in edges
                )

            return compute

        return bind

    monkeypatch.setattr(energy, "prepare_products", watch)
    f = args[1][0].fields[0].model_copy(deep=True)
    fields = ((f, Dot("reverse", "r1", "r0"), Dot("self", "r1", "r1")),)
    with resident.compiler(*args) as lower:
        plan = lower(s, fields)
        old = f.name
        object.__setattr__(f, "name", "changed")
        assert isinstance(f.expression, cs.ex.Dot)
        object.__setattr__(f.expression.left, "role", "foreign")
        with pytest.raises(VerificationError):
            lower(s, fields)
        assert seen == []
        got = plan.evaluate(s)
        assert tuple(a.name for a, _ in got) == (old, "reverse", "self")
        object.__setattr__(got[0][0], "name", "forged")
        object.__setattr__(got[0][0].scope, "owner", "other")
        assert plan.evaluate(s)[0][0].name == old
        assert plan.values(s) == (-14, -14, 26)
        with pytest.raises(VerificationError):
            plan.evaluate(replace(s))
        with resident.compiler(*args), pytest.raises(VerificationError):
            plan.values(s)
    with pytest.raises(VerificationError):
        plan.values(s)
    with pytest.raises(VerificationError):
        lower(s, fields)
    assert len(seen) == 3


@pytest.mark.parametrize("native", [True, False])
def test_composite_and_mean(monkeypatch, native):
    """Compare mixed typed instructions and compact roles, including a zero scale."""
    if not native:
        monkeypatch.setattr(energy, "_LIB", None)
    s, calls, bs, packets = _open(repeated())
    a, b = p.mean("g", AX, (0, 1)), p.input("u", AX)
    d = p.vsub(a, b)
    expr = p.scale(
        p.Rational(numerator=-7, denominator=3),
        p.add(p.dot(d, d), p.sub(p.dot(a, b), p.dot(b, b))),
    )
    f = Formula(name="composite", expression=expr)
    typed = (f, Formula(name="other", expression=p.dot(b, a)))
    ref = cs.evaluate_bank(s, (replace(calls[0], fields=typed),), bs, packets)
    with resident.compiler(s, calls, bs, packets) as lower:
        program = lower(s, ((f, Dot("other", "u", "g")),))
        assert program.evaluate(s) == ref
        assert program.values(s) == tuple(v for _, v in ref)
        bad = p.scale(
            p.Rational(numerator=0, denominator=1), p.dot(p.input("x", AX), b)
        )
        with pytest.raises(VerificationError):
            lower(s, ((Formula(name="hidden", expression=bad),),))


@pytest.mark.parametrize(
    "bad",
    [
        Dot("", "g", "u"),
        Dot("q", "u", "foreign"),
        Dot("q", "u", cast(Any, True)),
        ("q", "g", "u"),
        Dot("q", cast(Any, 1), "g"),
    ],
)
def test_reject(bad):
    """Reject forged roles, empty names, plain tuples and duplicate declarations."""
    args = _open(repeated())
    with resident.compiler(*args) as lower:
        with pytest.raises(VerificationError):
            lower(args[0], ((bad,),))
        with pytest.raises(VerificationError):
            lower(args[0], ((Dot("q", "u", "u"), Dot("q", "g", "g")),))


def test_calls_and_integrity():
    """Keep two ordinal spaces separate and reject a damaged second proof."""
    s, calls, bs, packets = _open(pair())
    with resident.compiler(s, calls, bs, packets) as lower:
        fs = tuple(c.fields for c in calls)
        expected = cs.evaluate_bank(s, calls, bs, packets)
        assert lower(s, fs).evaluate(s) == expected
        with pytest.raises(VerificationError):
            lower(s, (fs[0], (Dot("q", "missing", "u"),)))
    with (
        pytest.raises(VerificationError),
        resident.compiler(s, calls, bs, (packets[0], packets[1][:-1])),
    ):
        pytest.fail("bad proof admitted")


@pytest.mark.parametrize("bits", [0, 12, 29, 30, 39, 55, 62, 63, 180])
def test_native_boundaries(bits):
    """Exercise mixed columns, large shifts, block splits and both overflow limits."""
    rng = Random(872)
    rows = tuple(
        tuple(
            (rng.randrange(-(1 << bits), 1 << bits) if bits else 0)
            if j % 3
            else (-1) ** i << min(bits, 62)
            for j in range(137)
        )
        for i in range(4)
    )
    prepare = energy.prepare_products(rows)
    if bits >= 62 or energy._LIB is None:
        assert prepare is None
        return
    assert prepare is not None
    pairs = tuple((i, j) for i in range(4) for j in range(4))
    expected = tuple(
        sum(x * y for x, y in zip(rows[i], rows[j], strict=True)) for i, j in pairs
    )
    compute = prepare(pairs)
    assert compute() == compute() == expected
    assert prepare(())() == ()
    for bad in [((-1, 0),), ((0, 4),), ((False, 0),), ((0,),), ((0, 1 << 32),)]:
        with pytest.raises(VerificationError):
            prepare(cast(Any, bad))


def test_extremes():
    """Handle subnormals and large exponents without losing a low-order bit."""
    x = np.asarray([[2**-149, 2**127, 0], [-(2**127), 2**-149, 1]], dtype="<f4")
    args = _open(_bank(x, [(0, 1), (0, 0), (1, 1)]))
    with resident.compiler(*args) as lower:
        assert lower(args[0], (args[1][0].fields,)).evaluate(
            args[0]
        ) == cs.evaluate_bank(*args)


def test_signed_limit():
    """Seven large terms fit. An eighth would reach the signed limit exactly."""
    z = 1 << 62
    assert energy.prepare_products(((z,) * 8,)) is None
    if energy._LIB is not None:
        prep = energy.prepare_products(((z,) * 7, (-z,) * 7, (0,) * 7))
        assert prep is not None
        assert prep(((0, 1), (0, 0), (2, 0)))() == (-7 * z * z, 7 * z * z, 0)


@pytest.mark.parametrize("native", [True, False])
def test_shared(native, monkeypatch):
    """Check integer output order, signs, means and general rational coefficients."""
    if not native:
        monkeypatch.setattr(energy, "_LIB", None)
    x = np.array([[0.125, -0.25], [-3, 1.5], [0, 0]], dtype="<f4")
    a, b = p.mean("g", AX, (0, 1)), p.input("u", AX)
    expr = p.scale(p.Rational(numerator=2, denominator=7), p.dot(a, b))
    mixed = ((Formula(name="scaled", expression=expr), Dot("u", "u", "u")),)
    for r, extra in [
        (_bank(x, [(1, 0), (2, 1), (0, 1), (0, 0)]), []),
        (pair(), []),
        (repeated(), [mixed]),
    ]:
        args = _open(r)
        s = args[0]
        fields = tuple(c.fields for c in args[1])
        with resident.compiler(*args) as lower:
            for ask in [fields, *extra]:
                program = lower(s, ask)
                nums, den = program.shared(s)
                assert den > 0 and tuple(
                    Fraction(n, den) for n in nums
                ) == program.values(s)
                assert program.shared(s) == (nums, den)
        with pytest.raises(VerificationError):
            program.shared(s)
