"""Check per-call parameter reuse against strict whole-formula validation."""

from fractions import Fraction

import pytest

from tests import _compiler as p
from viper import _portable_sharing as cs
from viper._portable_expression import Scale
from viper._portable_plan import Formula
from viper.evidence import VerificationError


def _case():
    axis = ("a", "b")
    left = p.mean("l", axis, (0, 1))
    right = p.input("r", axis)
    d = p.dot(p.vsub(left, right), left)
    term = p.scale(p.Rational(numerator=1, denominator=2), p.add(d, d))
    return left, right, d, term, Formula(name="gap", expression=p.sub(term, term))


def test_compound_parameters(monkeypatch):
    """Every field validates its operators while vector schemas run once per call."""
    left, right, d, _, f = _case()
    seen = []
    original = cs._data

    def capture(model, *args, **kwargs):
        if model is left or model is right:
            seen.append(model)
        return original(model, *args, **kwargs)

    monkeypatch.setattr(cs, "_data", capture)
    for _ in range(2):
        known = {}
        cs.validate_formula(f, known)
        cs.validate_formula(Formula(name="again", expression=d), known)
        assert set(known) == {id(left), id(right)}
    assert [id(x) for x in seen] == [id(left), id(right)] * 2


@pytest.mark.parametrize(
    ("part", "attr", "value"),
    [
        (0, "axis", ("a", 1)),
        (0, "expected_positions", (False, 1)),
        (0, "expected_positions", (1, 1)),
        (0, "collection_name", ""),
        (1, "axis", ("b", "a")),
        (1, "op", "mean"),
        (2, "op", "add"),
        (3, "factor", Fraction(1, 2)),
        (4, "name", ""),
        (4, "fake", True),
        (0, "extra", ()),
    ],
)
def test_compound_substitution(part, attr, value):
    """A stale binding or malformed parent fails the same way on both paths."""
    parts = _case()
    f = parts[-1]
    known = {}
    cs.validate_formula(f, known)
    object.__setattr__(parts[part], attr, value)
    for cache in (known, {}, None):
        with pytest.raises(VerificationError, match="VR-USE"):
            cs.validate_formula(f, cache)


def test_scale_and_axis_rechecks():
    """An updated operand must align and a mutated factor must still be reduced."""
    _, _, d, scale, f = _case()
    known = {}
    cs.validate_formula(f, known)
    object.__setattr__(d, "right", p.input("another", ("a", "b")))
    cs.validate_formula(f, known)
    assert isinstance(scale, Scale)
    object.__setattr__(scale.factor, "numerator", 2)
    with pytest.raises(VerificationError, match="VR-USE"):
        cs.validate_formula(f, known)


def test_depth_limit():
    """A cached leaf at excessive depth remains ineligible."""
    a = p.input("x", ("0",))
    root = p.dot(a, a)
    f = Formula(name="value", expression=root)
    known = {}
    cs.validate_formula(f, known)
    for _ in range(63):
        root = p.add(root, p.dot(a, a))
    f = Formula(name="deep", expression=root)
    for cache in (None, known):
        with pytest.raises(VerificationError, match="VR-USE"):
            cs.validate_formula(f, cache)


def test_cached_axes_must_agree():
    """Two individually checked operands may still form an invalid new pair."""
    a, b = p.input("a", ("x",)), p.input("b", ("y",))
    known = {}
    first = Formula(name="aa", expression=p.dot(a, a))
    second = Formula(name="bb", expression=p.dot(b, b))
    for item in (first, second):
        cs.validate_formula(item, known)
    object.__setattr__(first.expression, "right", b)
    for cache in (known, {}, None):
        with pytest.raises(VerificationError, match="VR-USE"):
            cs.validate_formula(first, cache)
