"""Check exact factor discovery on resolved graph nodes before cost selection."""

from dataclasses import replace
from fractions import Fraction

import pytest

from tests import _compiler as p
from tests import _sharing_cases
from tests._sharing_cases import AX, SCOPE, call
from viper import _portable_scheduling as sc
from viper import _portable_sharing as sharing
from viper._portable_planning import Prices, choose, discover_factors, lower, operands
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
    ((factor, terms),) = discover_factors(g).items()
    left, right = operands(terms)
    total, part = (root for _, root in g.roots)
    assert g.nodes[total].children == (factor, part)
    x, y = g.nodes[part].children
    u, v = g.nodes[g.nodes[factor].children[1]].children
    assert tuple(k for a, b, _ in terms for k in (a, b)) == (x, y, u, v)
    if shared_left:
        assert left == (x,) and right == (y, v)
    else:
        assert left == (x, u) and right == (y,)


@pytest.mark.parametrize("names", ["acbd", "wxyz"])
def test_scaled_contrast(names: str):
    """Find the same exact factor under new labels and different grouping."""
    a, c, b, d = (p.input(name, AX) for name in names)
    ac, bd, ad, bc = p.dot(a, c), p.dot(b, d), p.dot(a, d), p.dot(b, c)
    k = p.Rational(numerator=-3, denominator=7)
    direct = p.sub(p.scale(k, p.add(ac, bd)), p.scale(k, p.add(ad, bc)))
    grouped = p.scale(k, p.add(p.sub(ac, ad), p.sub(bd, bc)))
    g = _graph(names, [(names, direct), (names[::-1], grouped)], [4, 9, 7, 16])
    proposals = discover_factors(g)
    first, second = (proposals[root] for _, root in g.roots)
    assert first[0][2] == second[0][2] == Fraction(-3, 7)
    assert operands(first) == operands(second)
    (x, y), (z, w) = operands(first)
    assert tuple(k for a, b, _ in first for k in (a, b)) == (x, z, y, w, x, w, y, z)
    assert tuple(k for a, b, _ in second for k in (a, b)) == (x, z, x, w, y, w, y, z)

    # Compare both original roots with one dot on the proposed differences.
    values: list[sharing.Value] = []
    for node in g.nodes:
        values.append(sharing.compute(node.op, tuple(values[i] for i in node.children)))
    sub = sharing.Op("vsub", AX)
    left = sharing.compute(sub, (values[x], values[y]))
    right = sharing.compute(sub, (values[z], values[w]))
    dot = sharing.compute(sharing.Op("dot", AX), (left, right))
    assert isinstance(dot, Fraction)
    assert values[g.roots[0][1]] == values[g.roots[1][1]] == first[0][2] * dot
    assert values[g.roots[0][1]] == Fraction(-96, 7)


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
    original = replace(sc.schedule(request), factors=())
    alternative = replace(original, factors=tuple(discover_factors(original.graph)))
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
        assert plan.factors is not None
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
    rules = tuple(discover_factors(plan.graph))
    roots = {i for _, i in plan.graph.roots}
    factors = tuple(f for f in rules if f in roots)
    program = lower(plan.graph, factors)
    guards = [s for s in program.nodes if s.op.tag == "guard"]
    assert len(guards) == 2 and guards[0].children[-1] == guards[1].children[-1]
    result = sc.execute(request, replace(plan, factors=factors))
    assert result.fields == sharing.evaluate(request, plan.graph)
    assert sum(a.node == guards[0].children[-1] for a in result.attempts) == 1
    # Inner rewrites hidden by the grouped root cannot be claimed as executed.
    with pytest.raises(VerificationError, match="unreachable"):
        sc.execute(request, replace(plan, factors=rules))


def test_invalid_factors():
    """Reject foreign, repeated and malformed proposals before evaluating."""
    request = _contrast()
    plan = sc.schedule(request)
    (f,) = discover_factors(plan.graph)
    for bad in ((-1,), (True,), (0,), (len(plan.graph.nodes),), (f, f)):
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
    for factors in ((), tuple(discover_factors(plan.graph))):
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
    plan = replace(plan, factors=tuple(discover_factors(plan.graph)))
    result = sc.execute(request, plan, flush_after=(0,))
    assert visits == 3 and result.failed == ("A", "B")
    assert result.fields == (expected[2],)


@pytest.mark.parametrize(
    ("width", "costs", "dots"), [(1, (29, 17), 1), (5, (29, 33), 4), (7, (29, 37), 4)]
)
def test_automatic_dispatch(width, costs, dots, monkeypatch):
    """Measure the chosen program at the actual arithmetic boundary."""
    request = _contrast(width)
    plan = sc.schedule(request)
    expected = sharing.evaluate(request, plan.graph)
    calls = []
    compute = sharing.compute

    def observe(op, args):
        calls.append(op.tag)
        return compute(op, args)

    monkeypatch.setattr(sharing, "compute", observe)
    result = sc.execute(request, plan)
    assert result.fields == expected and not result.failed
    assert calls.count("dot") == dots
    decision = result.decision
    assert decision and decision.costs == costs
    assert decision.winner == costs.index(min(costs))
    sc.check_replies(request, plan, result)


def test_cost_changes_legality():
    """Reject changed eligibility or a nonminimal winner, even for equal answers."""
    request = _contrast()
    plan = sc.schedule(request)
    run = sc.execute(request, plan)
    normal = run.decision
    assert normal and normal.winner == 1
    for price, score in ((4, 29), (5, 33)):
        other = sc.execute(request, replace(plan, prices=Prices(vsub=price)))
        assert other.fields == run.fields
        d = other.decision
        assert d and d.options == normal.options
        assert d.costs == (29, score) and d.winner == 0

    original, alternative = normal.options
    (rule,) = alternative.factors
    forged = replace(alternative, factors=(rule + 1,))
    guard = alternative.nodes[-1]
    assert guard.op.tag == "guard"

    def substitute(node):
        return replace(
            normal,
            options=(
                original,
                replace(alternative, nodes=(*alternative.nodes[:-1], node)),
            ),
        )

    for bad in (
        replace(normal, options=(original, forged)),
        substitute(replace(guard, children=guard.children[::-1])),
        substitute(replace(guard, children=guard.children[1:])),
        substitute(replace(guard, op=replace(guard.op, factor=Fraction(9)))),
        replace(normal, options=(alternative,), costs=(17,), winner=0),
        replace(normal, costs=(0, 17)),
        replace(normal, winner=0),
    ):
        with pytest.raises(VerificationError, match="VR-PLAN"):
            sc.check_replies(request, plan, replace(run, decision=bad))
    with pytest.raises(VerificationError, match="VR-PLAN"):
        Prices(dot=-1)


def test_premature_rounding():
    """Both averages round to the same binary64 value. The exact gap survives."""
    request = _contrast(7)
    (sample,) = request.calls
    rows = ((2**53, 1), (2**53, 0), (1, 1), (1, 1), (0, 0), (-1, 3))
    bindings = [(name, sel.keys) for name, sel in sample.bindings]
    fields = [(f.name, f.expression) for f in sample.fields]
    fresh = call(9, fields, bindings, rows=rows)
    for width in (1, 7):
        item = replace(fresh, fields=fresh.fields[:width])
        current = replace(request, calls=(item,))
        plan = sc.schedule(current)
        result = sc.execute(current, plan)
        assert result.fields == sharing.evaluate(current, plan.graph)
        address, gap = result.fields[0]
        assert gap == Fraction(1, 2)
        if width == 7:
            assert float(result.fields[-2][1]) == float(result.fields[-1][1]) == 2**52
        wrong = ((address, Fraction(0)), *result.fields[1:])
        with pytest.raises(VerificationError, match="VR-TILE"):
            sc.check_replies(current, plan, replace(result, fields=wrong))


def test_reprice_eviction():
    """One shared gap costs twice as much across a cache flush."""
    request = _contrast()
    (a,) = request.calls
    request = replace(request, calls=(a, replace(a, ordinal=2)), batches=("A", "B"))
    plan = sc.schedule(request, order=(1, 0))
    resident = sc.execute(request, plan)
    flushed = sc.execute(request, plan, flush_after=(0,))
    assert resident.fields == flushed.fields
    assert resident.decision and resident.decision.costs == (29, 17)
    assert flushed.decision and flushed.decision.costs == (58, 34)
    assert len(flushed.attempts) == 2 * len(resident.attempts)


def test_fallback_and_nested_search():
    """Keep squared distance intact and search inside an unfamiliar outer sum."""
    x, y, z = (p.input(n, AX) for n in "xyz")
    delta = p.vsub(x, y)
    distance = p.dot(delta, delta)
    base = _graph("xy", [("distance", distance)], [4, 7])
    assert len(choose(base, Prices()).options) == 1
    gap = p.sub(p.dot(x, z), p.dot(y, z))
    total = p.add(distance, gap)
    g = _graph("xyz", [("risk", total)], [4, 7, 9])
    decision = choose(g, Prices())
    assert decision.winner == 1
    # The difference already exists for distance. Reuse it in the new dot.
    steps = decision.options[1].nodes
    assert sum(isinstance(s, sharing.Node) and s.op.tag == "vsub" for s in steps) == 1


@pytest.mark.parametrize("width", (1, 5, 7))
def test_force_all_legal_plans(width):
    """Compare each forced program to the original interpreter on identical rows."""
    request = _contrast(width)
    plan = sc.schedule(request)
    reference = sharing.evaluate(request, plan.graph)
    automatic = sc.execute(request, plan)
    decision = automatic.decision
    assert decision and len(decision.options) == 2
    for i, candidate in enumerate(decision.options):
        forced = replace(plan, factors=candidate.factors)
        run = sc.execute(request, forced)
        assert run.decision is None and not run.failed
        assert run.fields == reference == automatic.fields
        assert run.attempts == automatic.attempts or i != decision.winner
        visited = [candidate.nodes[a.node] for a in run.attempts]
        assert all(isinstance(node, sharing.Node) for node in visited)
        assert sum(
            node.op.tag == "dot" for node in visited if isinstance(node, sharing.Node)
        ) == (4 if i == 0 else 1 if width == 1 else 5)
        sc.check_replies(request, forced, run)


def test_wrong_multiplier():
    """A tiny rational change can survive display rounding and still be wrong."""
    request = _contrast()
    plan = sc.schedule(request)
    run = sc.execute(request, plan)
    assert run.decision
    ref, opt = run.decision.options
    i = next(i for i, node in enumerate(opt.nodes) if node.op.factor is not None)
    node = opt.nodes[i]
    assert node.op.factor is not None
    changed = node.op.factor + Fraction(1, 2**100)
    assert float(changed) == float(node.op.factor)
    altered = replace(node, op=replace(node.op, factor=changed))
    bad = replace(opt, nodes=(*opt.nodes[:i], altered, *opt.nodes[i + 1 :]))
    forged = replace(run.decision, options=(ref, bad))
    with pytest.raises(VerificationError, match="VR-PLAN"):
        sc.check_replies(request, plan, replace(run, decision=forged))


def test_wrong_field_order():
    """The same expression inventory cannot authorize a reordered publication."""
    request = _contrast(7)
    stale = sc.schedule(request)
    (item,) = request.calls
    fields = item.fields[:1] + item.fields[1:][::-1]
    changed = replace(request, calls=(replace(item, fields=fields),))
    fresh = sc.schedule(changed)
    assert sc.execute(changed, fresh).fields == sharing.evaluate(changed, fresh.graph)
    with pytest.raises(VerificationError):
        sc.execute(changed, stale)


def test_template_only_dispatch():
    """Factor a difference nested inside a differently named three-input metric."""
    x, z, y = (p.input(role, AX) for role in ("rate", "hedge", "baseline"))
    base = p.dot(x, x)
    exposure = p.add(base, p.sub(p.dot(x, z), p.dot(y, z)))
    item = call(
        3, [("risk", exposure)], [("rate", (4,)), ("hedge", (9,)), ("baseline", (7,))]
    )
    request = sharing.Request(SCOPE, (item,), ("portfolio",))
    plan = sc.schedule(request)
    run = sc.execute(request, plan)
    assert run.fields == sharing.evaluate(request, plan.graph)
    assert run.decision and run.decision.winner == 1
    program = run.decision.options[1]
    visited = [program.nodes[a.node] for a in run.attempts]
    assert (
        sum(isinstance(step, sharing.Node) and step.op.tag == "dot" for step in visited)
        == 2
    )
    # A selector that only knows complete application templates misses this rule.
    omitted = replace(
        run.decision,
        options=run.decision.options[:1],
        costs=run.decision.costs[:1],
        winner=0,
    )
    with pytest.raises(VerificationError, match="VR-PLAN"):
        sc.check_replies(request, plan, replace(run, decision=omitted))


def test_hidden_domain_failure_in_dead_code(monkeypatch):
    """Even a zero weight must observe the failure of its last source."""
    request = _contrast()
    (item,) = request.calls
    (field,) = item.fields
    zero = p.Rational(numerator=0, denominator=1)
    field = field.model_copy(update={"expression": p.scale(zero, field.expression)})
    request = replace(request, calls=(replace(item, fields=(field,)),))
    plan = sc.schedule(request)
    compute = sharing.compute

    def fail(op, args):
        if op.source and op.source.members[0].label == 16:
            raise ArithmeticError("last source failed")
        return compute(op, args)

    monkeypatch.setattr(sharing, "compute", fail)
    options = choose(plan.graph, Prices()).options
    assert len(options) >= 2
    for option in options:
        run = sc.execute(request, replace(plan, factors=option.factors))
        assert not run.fields and run.failed == ("A",)


def test_forged_rewrite_derivation():
    """Replace only the final proof edge, preserving both prices and answers."""
    request = _contrast()
    plan = sc.schedule(request)
    run = sc.execute(request, plan)
    decision = run.decision
    assert decision
    ref, opt = decision.options
    i = next(i for i, node in enumerate(opt.nodes) if node.op.tag == "guard")
    guard = opt.nodes[i]
    edges = guard.children
    altered = replace(guard, children=(*edges[:-2], edges[0], edges[-1]))
    bad = replace(opt, nodes=(*opt.nodes[:i], altered, *opt.nodes[i + 1 :]))
    forged = replace(decision, options=(ref, bad))
    with pytest.raises(VerificationError, match="VR-PLAN"):
        sc.check_replies(request, plan, replace(run, decision=forged))
