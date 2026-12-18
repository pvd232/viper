"""Attack the parent and fresh reader with resealed replies and false intervals."""

import json
from dataclasses import replace
from fractions import Fraction
from typing import Any

import numpy as np
import pytest

from tests import test_portable_sharing_replay as fixtures
from tests.test_portable_tree import _q
from viper import _portable_checker as verifier
from viper import _portable_columns as columns
from viper import _portable_execution as execution
from viper import _portable_independent as independent
from viper import _portable_plan as plans
from viper import _portable_planning as planning
from viper import _portable_sharing as sharing
from viper import _portable_trace as trace
from viper import _portable_tree as tree
from viper._file_identity import identify_path
from viper.evidence import VerificationError

checker = fixtures.checker
publication = fixtures.publication
saved = fixtures.saved


def _reject(saved, tmp_path, checker, attack, reason):
    plan, ref, _ = saved
    obj = json.loads((tmp_path / ref.authorization.origin.file).read_bytes())
    attack(obj)
    new_ref = fixtures._replace_record(tmp_path, ref, obj)
    with pytest.raises(VerificationError, match=reason):
        execution.audit(
            plan,
            new_ref,
            artifact=tmp_path / "bank.npz",
            checker=checker,
            store=tmp_path,
        )


def test_prove_checked_bounds_and_exact_retry(saved, tmp_path, checker):
    """Force a zero crossing while a sibling root stays in one rounding cell."""
    plan, ref, _ = saved
    path = tmp_path / "bank.npz"
    checked = execution.audit(plan, ref, artifact=path, checker=checker, store=tmp_path)
    _, _, rows = plans.resolve(plan, path)
    graph = sharing.keyed_graph(
        trace.scope(ref.authorization, "measurement"), plan, rows
    )
    left = checked.measurement
    assert checked.numerical == independent.audit(graph, left.exact, left.result)
    assert checked.numerical and checked.numerical[2] == 0
    # Subtract a quantity from itself using one shared dot. Bounds must still
    # trigger refinement because equality cannot follow from overlapping ranges.
    a, i = graph.roots[0]
    node = sharing.Node(sharing.Op("sub", None), (i, i))
    graph = replace(
        graph,
        nodes=graph.nodes + (node,),
        uses=graph.uses
        + (
            sharing.Use(
                replace(a, field=len(graph.roots), name="zero"), (), None, node.op
            ),
        ),
        links=graph.links + (len(graph.nodes),),
    )
    exact = left.exact + (("zero", Fraction()),)
    words = left.result + (("zero", 0),)
    work = independent.audit(graph, exact, words)
    assert work[1] == len(graph.nodes) and 0 < work[2] <= work[1]
    assert [row[2] for row in work[3]] == [False, False, True]
    items = independent.packet(work, exact, words)
    verifier.confirm("VR-PLAN", checker, plan.checker, ([4, 2, 2], (1, items)))
    for index in (0, 2, 3):
        with pytest.raises(VerificationError):
            verifier.confirm(
                "VR-PLAN", checker, plan.checker, ([4, 2, 2], (index, items))
            )
    zero = independent.audit(graph, exact, words, shift=0)
    assert all(low == high and not retry for low, high, retry in zero[3])


def test_forged_narrow_interval(saved, tmp_path, checker):
    """A tighter interval containing the correct word is still false evidence."""

    def mutate(raw):
        raw["numerical"][3][0][:2] = [[1, 3], [1, 3]]

    _reject(saved, tmp_path, checker, mutate, "VR-INDEPENDENT")


def test_identical_bad_workers(saved, tmp_path, checker):
    """Replace both rational answers and legitimate hashes while preserving bits."""

    def mutate(raw):
        for name in ("measurement", "verification"):
            raw[name]["exact"][0][1] = str(Fraction(1, 3) + Fraction(1, 1 << 70))

    _reject(saved, tmp_path, checker, mutate, "exact|verification")


def test_stale_group(saved, tmp_path, checker):
    """A different key with equal values cannot inherit a saved calculation."""

    def mutate(raw):
        raw["plan"]["keys"][0] = 15

    _reject(
        saved, tmp_path, checker, mutate, "different portable plan|invalid portable"
    )


def test_dropped_use(saved, tmp_path, checker):
    """Omit one identical operand occurrence in both replies."""

    def mutate(raw):
        for name in ("measurement", "verification"):
            raw[name]["trace"]["uses"].pop()

    _reject(saved, tmp_path, checker, mutate, "input uses")


def test_negative_block_shift():
    """Cover signed floor division, including negative nonmultiples."""
    for k in (0, 1, 5, 151):
        for n in (-129, -32, -1, 0, 1, 31, 33):
            low, high = independent.block(n, k)
            assert low == n // (1 << k) * (1 << k)
            assert low <= n <= high and high - low == (1 << k) - 1
    invalid: tuple[Any, ...] = (-1, True, 0.5)
    for bad in invalid:
        with pytest.raises(VerificationError):
            independent.block(1, bad)


def _verify(binary, expr, width, n, d, negative, bits, *, accepted):
    document = [{"version": 2, "expression": expr.model_dump(mode="json")}, [], None]
    request = [("answer", (width, (True, document)))]
    reply = [("answer", (bits, (n, (d, negative))))]
    args = (binary, identify_path(binary)[0], (request, (reply, reply)))
    if accepted:
        verifier.confirm("VR-OUTPUT", *args)
    else:
        with pytest.raises(VerificationError):
            verifier.confirm("VR-OUTPUT", *args)


@pytest.mark.parametrize(
    "width,precision,word", [(32, 24, 0x3F800000), (64, 53, 0x3FF0000000000000)]
)
def test_midpoint_tie(checker, width, precision, word):
    """Halfway between one and its successor, only the even word is eligible."""
    d = 1 << precision
    expr = tree.Binary(op="div", left=_q(d + 1), right=_q(d))
    for proposed in (word, word + 1):
        _verify(
            checker, expr, width, d + 1, d, False, proposed, accepted=proposed == word
        )


@pytest.mark.parametrize("width,exponent", [(32, 150), (64, 1075)])
def test_negative_tie_sign_lost(checker, width, exponent):
    """Retain exact negativity even when the rounded magnitude vanishes."""
    expr = tree.Binary(op="div", left=_q(-1), right=_q(1 << exponent))
    for bits in (0, 1 << (width - 1)):
        _verify(
            checker, expr, width, -1, 1 << exponent, True, bits, accepted=bool(bits)
        )


def test_changed_sign(checker):
    """Matching words do not let either worker change the mathematical sign."""
    _verify(checker, _q(-1), 32, -1, 1, False, 0xBF800000, accepted=False)


def test_unguarded_denominator(checker):
    """A zero factor never authorizes a failed quotient or a malformed witness."""
    bad = tree.Binary(op="div", left=_q(1), right=_q(0))
    hidden = tree.Binary(op="mul", left=_q(0), right=bad)
    _verify(checker, hidden, 64, 0, 1, False, 0, accepted=False)
    _verify(checker, _q(0), 64, 0, 0, False, 0, accepted=False)


@pytest.mark.parametrize("width,kind", [(32, np.float32), (64, np.float64)])
def test_column_execution(checker, monkeypatch, width, kind):
    """Recompute from immutable original operands, including later batch rows."""
    x = tree.ScalarInput(binding="x")
    third = tree.Binary(op="div", left=_q(1), right=_q(3))
    expr = tree.Binary(op="add", left=tree.Power(base=x, exponent=2), right=third)
    values = np.arange(-33, 34, dtype=kind)

    def run():
        return columns.checked_run(
            expr,
            {"x": columns.Column(values, 3)},
            f"binary{width}",
            binary=checker,
            expected=identify_path(checker)[0],
        )

    got = run()
    expected = [kind(Fraction(int(n) ** 2, 9) + Fraction(1, 3)) for n in values]
    assert got.tolist() == expected
    original = columns.prepare

    def corrupted(*args, **kw):
        prepared = original(*args, **kw)

        def wrong():
            out = prepared.run()
            assert isinstance(out, np.ndarray)
            out[-1] = 0
            return out

        return replace(prepared, run=wrong)

    monkeypatch.setattr(columns, "prepare", corrupted)
    with pytest.raises(VerificationError, match="VR-WORDS"):
        run()


@pytest.mark.parametrize("width,kind", [(32, np.float32), (64, np.float64)])
def test_lexical_binding(checker, width, kind):
    """A local scalar x in a map shadows the vector x that feeds the map."""
    axis = ("a", "b")
    v = tree.VectorInput(binding="x", axis=axis)
    power = tree.Power(base=tree.ScalarInput(binding="x"), exponent=2)
    expr = tree.Reduce(
        op="sum", source=tree.Map(source=tree.Coordinates(vector=v), body=power)
    )
    raw = np.array([[1, -2], [3, -4]], dtype=kind)
    got = columns.checked_run(
        expr,
        {"x": columns.Column(raw, 1, axis)},
        f"binary{width}",
        binary=checker,
        expected=identify_path(checker)[0],
    )
    assert got.tolist() == [5, 25]


def test_replay_does_not_trust_selector(saved, tmp_path, checker, monkeypatch):
    """An audit can detect a common discovery bug even if both workers share it."""
    plan, ref, _ = saved
    source = tmp_path / "bank.npz"

    def forbidden(*_args):
        raise AssertionError("a replay must not rerun the optimizer's winner selection")

    monkeypatch.setattr(planning, "choose", forbidden)
    execution.audit(plan, ref, artifact=source, checker=checker, store=tmp_path)
    original = planning.discover_factors

    def altered(graph):
        factors = original(graph)
        assert factors
        return {
            i: tuple((a, b, 2 * k) for a, b, k in terms) for i, terms in factors.items()
        }

    monkeypatch.setattr(planning, "discover_factors", altered)
    with pytest.raises(VerificationError, match="proof changes coefficients"):
        execution.audit(plan, ref, artifact=source, checker=checker, store=tmp_path)


def test_field_ownership_and_width(checker):
    """An identical value cannot hide reordered, missing or duplicated fields."""
    pin = identify_path(checker)[0]
    doc = [{"version": 2, "expression": _q(1).model_dump(mode="json")}, [], None]
    fields = [("a", (32, (False, doc))), ("b", (64, (False, doc)))]
    a, b = ("a", (0x3F800000, None)), ("b", (0x3FF0000000000000, None))
    pair = [a, b]
    verifier.confirm("VR-OUTPUT", checker, pin, (fields, (pair, pair)))
    for left, right in (
        (pair, [a]),
        (pair, [b, a]),
        ([b, a], [b, a]),
        ([a, a], [a, a]),
        ([a], [a]),
    ):
        with pytest.raises(VerificationError):
            verifier.confirm("VR-OUTPUT", checker, pin, (fields, (left, right)))
    bad = [("a", b[1]), b]
    with pytest.raises(VerificationError):
        verifier.confirm("VR-OUTPUT", checker, pin, (fields, (bad, bad)))
    with pytest.raises(VerificationError):
        verifier.confirm("VR-OUTPUT", checker, pin, ([fields[0]] * 2, ([a, a], [a, a])))


@pytest.mark.parametrize("width, exponent", [(32, 128), (64, 1024)])
def test_no_infinite_output(checker, width, exponent):
    """At overflow, even the worker's largest finite substitute must fail."""
    q = 1 << exponent
    largest = 0x7F7FFFFF if width == 32 else 0x7FEFFFFFFFFFFFFF
    for word in (largest, largest + 1):
        _verify(checker, _q(q), width, q, 1, False, word, accepted=False)


def test_common_missing_plan(saved, tmp_path, checker, monkeypatch):
    """Reproduce an omitted discovery with a valid but more expensive reference."""
    plan, ref, _ = saved
    path = tmp_path / "bank.npz"
    request, _, rows = plans.resolve(plan, path)
    g = sharing.keyed_graph(trace.scope(ref.authorization, "measurement"), plan, rows)
    correct = trace.reconstruct(g, checker, request, plan)
    assert len(correct.options) > 1
    monkeypatch.setattr(planning, "discover_factors", lambda _: ())
    assert len(planning.choose(g, planning.Prices()).options) == 1
    with pytest.raises(VerificationError, match="VR-PLAN-INVENTORY rejected by Lean"):
        trace.reconstruct(g, checker, request, plan)
    with pytest.raises(VerificationError, match="VR-PLAN-INVENTORY rejected by Lean"):
        execution.audit(plan, ref, artifact=path, checker=checker, store=tmp_path)


@pytest.mark.parametrize("case", ["price", "source", "root", "guard", "duplicate"])
def test_inventory_replay(saved, tmp_path, checker, case):
    """Mutate the checker packet after host verification of all proof edges."""
    plan, ref, _ = saved
    request, _, rows = plans.resolve(plan, tmp_path / "bank.npz")
    g = sharing.keyed_graph(trace.scope(ref.authorization, "measurement"), plan, rows)
    decision = planning.choose(g, planning.Prices())
    packet = json.loads(json.dumps(trace.inventory_packet(g, decision, request, plan)))
    verifier.confirm("VR-PLAN-INVENTORY", checker, plan.checker, packet)
    keys, (programs, (prices, _)) = packet[1]
    if case == "price":
        prices[0] += 1
    elif case == "source":
        keys[-1] = keys[-2]
    elif case == "root":
        programs[0]["roots"].reverse()
    elif case == "guard":
        next(n for n in programs[1]["nodes"] if n["tag"] == "guard")["args"].pop(0)
    else:
        programs.append(programs[0])
        prices.append(prices[0])
    with pytest.raises(VerificationError, match="VR-PLAN-INVENTORY rejected by Lean"):
        verifier.confirm("VR-PLAN-INVENTORY", checker, plan.checker, packet)


def test_capped_unfamiliar_inventory(tmp_path, checker):
    """Compare every program after the bounded search truncates 64 choices."""
    p = fixtures.examples.portable
    path = tmp_path / "bank.npz"
    base = fixtures.examples._example(checker, path)
    roles = ("wind", "tide", "rain", "air", "ice", "sun")
    vectors = tuple(p.input(role, fixtures.examples.COLUMNS) for role in roles)
    fields = {}
    for i, current in enumerate(vectors):
        other = vectors[(i + 1) % len(roles)]
        ref = vectors[(i + 2) % len(roles)]
        fields[f"delta_{i}"] = p.sub(p.dot(current, ref), p.dot(other, ref))
    plan = p.plan(
        source=base.source,
        inventory=base.inventory,
        checker=base.checker,
        fields=fields,
        keys=dict(zip(roles, (13, 15, 21, 40, 50, 60), strict=True)),
    )
    request, _, rows = plans.resolve(plan, path)
    from_scope = sharing.Scope("source", "wind", "inventory", "review", "control")
    g = sharing.keyed_graph(from_scope, plan, rows)
    dec = trace.reconstruct(g, checker, request, plan)
    assert len(dec.options) == planning.MAX_TRIALS == 32
    assert len(dec.options[1].factors) == len(roles)
    assert dec.costs[dec.winner] == min(dec.costs)
