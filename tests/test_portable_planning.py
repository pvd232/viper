"""Check exact factor discovery on resolved graph nodes before cost selection."""

from fractions import Fraction

import pytest

from tests import _sharing_cases
from tests._sharing_cases import AX, SCOPE, call
from viper import _portable_sharing as sharing
from viper import portable as p
from viper._portable_planning import discover_factors

_setup = _sharing_cases.sharing_environment


def _graph(names, fields, keys) -> sharing.Graph:
    """Bind distinct source keys in first-use order and authenticate the graph."""
    bindings = [(name, (key,)) for name, key in zip(names, keys, strict=True)]
    request = sharing.Request(SCOPE, (call(0, fields, bindings),), ("batch",))
    return sharing.discover(request)


@pytest.mark.parametrize("shared_left", [False, True])
def test_nested_difference(shared_left: bool):
    """Find the inner subtraction while preserving a separate requested product."""
    a, c, b = (p.input(name, AX) for name in "acb")
    first = p.dot(a, c)
    other = p.dot(a, b) if shared_left else p.dot(b, c)
    inner = p.sub(first, other)
    g = _graph("acb", [("total", p.add(inner, first)), ("part", first)], [4, 9, 7])
    (factor,) = discover_factors(g)
    total, part = (root for _, root in g.roots)
    assert g.nodes[total].children == (factor.node, part)
    x, y = g.nodes[part].children
    u, v = g.nodes[g.nodes[factor.node].children[1]].children
    assert factor.checks == (x, y, u, v)
    if shared_left:
        assert factor.left == (x,) and factor.right == (y, v)
    else:
        assert factor.left == (x, u) and factor.right == (y,)


@pytest.mark.parametrize("names", ["acbd", "wxyz"])
def test_scaled_contrast(names: str):
    """Find the same exact factor under new labels and different grouping."""
    a, c, b, d = (p.input(name, AX) for name in names)
    ac, bd, ad, bc = p.dot(a, c), p.dot(b, d), p.dot(a, d), p.dot(b, c)
    k = p.Rational(numerator=-3, denominator=7)
    direct = p.sub(p.scale(k, p.add(ac, bd)), p.scale(k, p.add(ad, bc)))
    grouped = p.scale(k, p.add(p.sub(ac, ad), p.sub(bd, bc)))
    g = _graph(names, [(names, direct), (names[::-1], grouped)], [4, 9, 7, 16])
    proposals = {f.node: f for f in discover_factors(g)}
    first, second = (proposals[root] for _, root in g.roots)
    assert first.multiplier == second.multiplier == Fraction(-3, 7)
    assert first.left == second.left and first.right == second.right
    x, y = first.left
    z, w = first.right
    assert first.checks == (x, z, y, w, x, w, y, z)
    assert second.checks == (x, z, x, w, y, w, y, z)

    # Compare both original roots with one dot on the proposed differences.
    values: list[sharing.Value] = []
    for node in g.nodes:
        values.append(sharing.compute(node.op, tuple(values[i] for i in node.children)))
    sub = sharing.Op("vsub", AX)
    left = sharing.compute(sub, (values[x], values[y]))
    right = sharing.compute(sub, (values[z], values[w]))
    dot = sharing.compute(sharing.Op("dot", AX), (left, right))
    assert isinstance(dot, Fraction)
    assert values[first.node] == values[second.node] == first.multiplier * dot
    assert values[first.node] == Fraction(-96, 7)


def test_keep_reference():
    """Reject false matches from unequal weights, duplicate uses or equal rows."""
    a, c, b, d = (p.input(name, AX) for name in "acbd")
    x, y = p.dot(a, c), p.dot(b, c)
    two = p.Rational(numerator=2, denominator=1)
    fields = [
        ("weight", p.sub(x, p.scale(two, y))),
        ("repeat", p.sub(x, x)),
        ("key", p.sub(x, p.dot(b, d))),
        ("sign", p.sub(p.add(x, p.dot(b, d)), p.sub(p.dot(a, d), y))),
    ]
    # Rows 9 and 12 have equal bits but distinct authenticated identities.
    assert not discover_factors(_graph("acbd", fields, [4, 9, 7, 12]))
