"""Check equivalence classes and graph reconstruction independently."""

from dataclasses import replace
from fractions import Fraction
from typing import Any, cast

import pytest

from tests import _compiler as p
from tests import _sharing_cases
from tests._sharing_cases import (
    AX,
    SCOPE,
    call,
    change,
    corrupt_node,
    pair,
    reject,
    repeated,
)
from viper import _portable_sharing as cs
from viper._portable_projection import project
from viper._portable_sharing import Request, discover, evaluate, expand
from viper._portable_types import Rational

_setup = _sharing_cases.sharing_environment


def test_one_mean_two_roles():
    """Retain right and left names while evaluating one authenticated mean."""
    r = pair()
    g = discover(r)
    assert [(a.ordinal, x) for a, x in evaluate(r, g)] == [(9, 3), (4, 6)]
    assert [(u.role, k) for u, k in zip(g.uses, g.links) if u.op.tag == "mean"] == [
        ("right", 1),
        ("left", 1),
    ]
    assert expand(r, g) == tuple(c.fields for c in r.calls)


def test_collision():
    """Collapse all hash buckets and compare full classes and constants."""
    r = pair()
    seen = []

    def collide(n):
        seen.append(n)
        return 0

    g = discover(r, digest=collide)
    assert len(seen) == 6 and g.links == (2, 0, 1, 4, 1, 3)
    n = g.nodes[1]
    reject("VR-KEY", expand, r, corrupt_node(g, 1, op=replace(n.op, axis=AX[::-1])))
    for changed in ({"schema": 2}, {"schema": True}, {"policy": "fast"}):
        with pytest.raises(TypeError):
            cast(Any, replace)(n.op, **changed)


def test_unequal_source():
    """Rows 9 and 12 have identical values and distinct verified keys."""
    r = pair((4, 12))
    g = discover(r, digest=lambda _: 0)
    assert g.links[2] != g.links[4]
    bad = corrupt_node(g, 5, children=(1, 4))
    reject("VR-KEY", expand, r, replace(bad, links=change(g.links, 4, 1)))


def test_ordered_children():
    """Equal symmetric answers do not authorize swapping the dot operands."""
    a, b = p.input("a", AX), p.input("b", AX)
    c = call(3, [("ab", p.dot(a, b)), ("ba", p.dot(b, a))], [("a", (4,)), ("b", (9,))])
    r = Request(SCOPE, (c,), ("X",))
    g = discover(r, digest=lambda _: 0)
    assert g.nodes[2].children == (0, 1) and g.nodes[3].children == (1, 0)
    assert [x for _, x in evaluate(r, g)] == [40, 40]


def test_expand_every_root():
    """Check all seven operators and a non-dyadic weight before rounding."""
    m = p.mean("m", AX, (0, 1))
    d = p.vsub(m, p.input("u", AX))
    x = p.dot(d, d)
    y = p.dot(m, d)
    z = p.sub(p.add(x, y), x)
    fields = [("x", x), ("y", y)] + [
        (str(k), p.scale(Rational(numerator=k, denominator=11), z)) for k in (-2, 3)
    ]
    c = call(8, fields, [("m", (4, 9)), ("u", (7,))])
    r = Request(SCOPE, (c,), ("X",))
    for sharing in (False, True):
        g = discover(r, sharing=sharing, digest=lambda _: 0)
        assert expand(r, g, sharing=sharing) == (c.fields,)
        assert [v for _, v in evaluate(r, g, sharing=sharing)] == [
            40,
            42,
            Fraction(-84, 11),
            Fraction(126, 11),
        ]


def test_cycle():
    """Reject self-edges, negative indices and forward references."""
    r = repeated()
    g = discover(r)
    for k in (2, -1, 3, True):
        reject("VR-GRAPH", expand, r, corrupt_node(g, 2, children=(k, 1)))


def test_wrong_edge():
    """Detect both a reversed difference and missing duplicate edge."""
    r = repeated()
    g = discover(r)
    reject("VR-GRAPH", expand, r, corrupt_node(g, 2, children=(1, 0)))
    reject("VR-GRAPH", expand, r, corrupt_node(g, 3, children=(2,)))


def test_forged_output_map():
    """A root cannot be dropped, added, renamed or redirected."""
    r = pair()
    g = discover(r)
    assert g.roots == tuple(
        (u.address, g.links[i]) for i, u in enumerate(g.uses) if not u.path
    )
    for roots in (g.roots[:-1], g.roots * 2, g.roots[::-1]):
        with pytest.raises(TypeError):
            cast(Any, replace)(g, roots=roots)
    # Link substitution is still possible on an untrusted graph.
    reject("VR-KEY", expand, r, replace(g, links=change(g.links, 0, 0)))


def test_duplicate_class_and_surplus_node():
    """A split equivalence class fails even with a consistent use and root map."""
    r = repeated()
    g = discover(r)
    reject("VR-GRAPH", evaluate, r, replace(g, nodes=g.nodes + g.nodes[:1]))
    split = discover(r, sharing=False)
    reject("VR-KEY", evaluate, r, replace(split, sharing=True))
    reject("VR-KEY", evaluate, r, replace(g, sharing=False), sharing=False)
    reject("VR-GRAPH", evaluate, r, replace(g, links=change(g.links, 2, False)))
    reject("VR-GRAPH", evaluate, r, replace(g, links=change(g.links, 2, -1)))
    reject("VR-USE", evaluate, r, replace(g, links=g.links[:-1]))


def test_source_pin_and_coefficient_classes():
    """A different publication or exact coefficient cannot hit a prior class."""
    x = p.input("x", AX)
    d = p.dot(x, x)
    fields = [
        (str(i), p.scale(Rational(numerator=i, denominator=3), d)) for i in (1, 2)
    ]
    c = call(1, fields, [("x", (4,))])
    bound = replace(c.pin, pin=c.pin.pin.model_copy(update={"attempt": 2}))
    other = replace(
        c,
        ordinal=2,
        pin=bound,
        projection=project(
            bound, c.artifact, tuple(q for _, q in c.bindings)
        ).to_bytes(),
    )
    r = Request(SCOPE, (c, other), ("A", "A"))
    g = discover(r, digest=lambda _: 0)
    assert len(g.nodes) == 8
    assert len({i for _, i in g.roots}) == 4
    assert [v for _, v in evaluate(r, g)] == [Fraction(20, 3), Fraction(40, 3)] * 2


def test_intern_identity(monkeypatch):
    """Reuse immutable operands while preserving collision and strict type checks."""
    assert not cs.same((1,), (True,))
    assert not cs.same((1,), (1.0,))
    assert not cs.same(("7",), (7,))
    a, b = p.input("a", AX), p.input("b", AX)
    c = call(8, [("ab", p.dot(a, b)), ("ba", p.dot(b, a))], [("a", (4,)), ("b", (9,))])
    request = Request(SCOPE, (c,), ("X",))
    uses = cs.authenticate(request)
    original = cs.same

    def compare(left, right):
        if type(left) is cs.Source and left is right:
            raise AssertionError("traversed a repeated authenticated source")
        return original(left, right)

    with monkeypatch.context() as m:
        m.setattr(cs, "same", compare)
        shared = cs._intern(uses, True, lambda _: 0)
    assert shared.links == (2, 0, 1, 3, 1, 0)
    assert cs.expand(request, shared) == (c.fields,)
    assert len(cs._intern(uses, False, hash).nodes) == 6
