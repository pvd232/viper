"""Check exact factor discovery on resolved graph nodes before cost selection."""

from dataclasses import replace
from fractions import Fraction

import pytest

from tests import _sharing_cases
from tests._sharing_cases import AX, SCOPE, call
from viper import _portable_scheduling as sc
from viper import _portable_sharing as sharing
from viper import portable as p
from viper._portable_planning import Guard, discover_factors, lower
from viper.evidence import VerificationError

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


def _contrast(width=1):
    """Expose the gap alone, with its products, or with both component scores."""
    a, c, b, d = (p.input(name, AX) for name in "acbd")
    ac, bd, ad, bc = p.dot(a, c), p.dot(b, d), p.dot(a, d), p.dot(b, c)
    half = p.Rational(numerator=1, denominator=2)
    match = p.scale(half, p.add(ac, bd))
    cross = p.scale(half, p.add(ad, bc))
    fields = [
        ("gap", p.sub(match, cross)),
        ("ac", ac),
        ("bd", bd),
        ("ad", ad),
        ("bc", bc),
        ("match", match),
        ("cross", cross),
    ]
    bindings = [("a", (4,)), ("c", (9,)), ("b", (7,)), ("d", (16,))]
    return sharing.Request(SCOPE, (call(9, fields[:width], bindings),), ("A",))


@pytest.mark.parametrize("width", [1, 5, 7])
def test_executed_products(width, monkeypatch):
    """Count real dot calls. Forcing the scalar rewrite can add a fifth dot."""
    request = _contrast(width)
    original = sc.schedule(request)
    alternative = replace(original, factors=discover_factors(original.graph))
    expected = sharing.evaluate(request, original.graph)
    assert tuple(v for _, v in expected) == (16, 40, 0, 4, 4, 20, 4)[:width]

    calls = []
    compute = sharing.compute

    def observe(op, args):
        calls.append(op.tag)
        return compute(op, args)

    monkeypatch.setattr(sharing, "compute", observe)
    for plan, dots in ((original, 4), (alternative, 1 if width == 1 else 5)):
        calls.clear()
        result = sc.execute(request, plan)
        assert not result.failed and result.fields == expected
        assert calls.count("dot") == dots
        program = lower(plan.graph, plan.factors)
        steps = [program.nodes[a.node] for a in result.attempts]
        assert [s.op.tag for s in steps if isinstance(s, sharing.Node)] == calls
        assert len(steps) == len(calls)
        sc.check_replies(request, plan, result)
    with pytest.raises(VerificationError, match="VR-TILE"):
        sc.check_replies(
            request,
            alternative,
            replace(result, fields=result.fields[::-1] if width > 1 else ()),
        )


def test_shared_replacements():
    """Two differently grouped outputs share one dot under distinct guards."""
    a, c, b, d = (p.input(name, AX) for name in "acbd")
    ac, bd, ad, bc = p.dot(a, c), p.dot(b, d), p.dot(a, d), p.dot(b, c)
    direct = p.sub(p.add(ac, bd), p.add(ad, bc))
    grouped = p.add(p.sub(ac, ad), p.sub(bd, bc))
    fields = [("first", direct), ("second", grouped)]
    bindings = [("a", (4,)), ("c", (9,)), ("b", (7,)), ("d", (16,))]
    request = sharing.Request(SCOPE, (call(5, fields, bindings),), ("A",))
    plan = sc.schedule(request)
    rules = discover_factors(plan.graph)
    roots = {i for _, i in plan.graph.roots}
    factors = tuple(f for f in rules if f.node in roots)
    program = lower(plan.graph, factors)
    guards = [s for s in program.nodes if isinstance(s, Guard)]
    assert len(guards) == 2 and guards[0].children[-1] == guards[1].children[-1]
    result = sc.execute(request, replace(plan, factors=factors))
    assert result.fields == sharing.evaluate(request, plan.graph)
    assert sum(a.node == guards[0].children[-1] for a in result.attempts) == 1
    # Inner rewrites hidden by the grouped root cannot be claimed as executed.
    with pytest.raises(VerificationError, match="unreachable"):
        sc.execute(request, replace(plan, factors=rules))


def test_invalid_factors():
    """Reject changed coefficients, source edges, guard order and duplicates."""
    request = _contrast()
    plan = sc.schedule(request)
    (f,) = discover_factors(plan.graph)
    for bad in (
        (replace(f, multiplier=-f.multiplier),),
        (replace(f, left=f.left[::-1]),),
        (replace(f, checks=f.checks[::-1]),),
        (replace(f, checks=f.checks[:-1]),),
        (f, f),
    ):
        with pytest.raises(VerificationError, match="VR-PLAN"):
            sc.execute(request, replace(plan, factors=bad))


def test_guard_order(monkeypatch):
    """A failing second read must precede the new left difference."""
    request = _contrast()
    plan = sc.schedule(request)
    reads = []
    compute = sharing.compute

    def fail(op, args):
        if op.source:
            reads.append(op.source.members[0].label)
            if reads[-1] == 9:
                raise ArithmeticError("invalid second operand")
        return compute(op, args)

    monkeypatch.setattr(sharing, "compute", fail)
    for factors in ((), discover_factors(plan.graph)):
        reads.clear()
        result = sc.execute(request, replace(plan, factors=factors))
        assert reads == [4, 9]
        assert result.failed == ("A",) and not result.fields


def test_shared_rewrite_failure(monkeypatch):
    """A late failure in new arithmetic invalidates all and only its consumers."""
    request = _contrast()
    (first,) = request.calls
    z = p.input("z", AX)
    extra = call(11, [("other", p.dot(z, z))], [("z", (17,))])
    calls = (first, replace(first, ordinal=4), extra)
    request = replace(request, calls=calls, batches=("A", "B", "C"))
    plan = sc.schedule(request)
    expected = sharing.evaluate(request, plan.graph)
    compute = sharing.compute
    visits = 0

    def fail(op, args):
        nonlocal visits
        if op.tag == "dot":
            visits += 1
            if visits == 2:
                raise ArithmeticError("recomputed dot failed")
        return compute(op, args)

    monkeypatch.setattr(sharing, "compute", fail)
    plan = replace(plan, factors=discover_factors(plan.graph))
    result = sc.execute(request, plan, flush_after=(0,))
    assert visits == 3 and result.failed == ("A", "B")
    assert result.fields == (expected[2],)
