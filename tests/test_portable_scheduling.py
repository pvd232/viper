"""Observe global discovery, physical evaluations and atomic publication."""

from dataclasses import replace
from typing import Any, cast

import pytest

from tests import _sharing_cases
from tests._sharing_cases import AX, call, pair, reject
from viper import _portable_scheduling as sc
from viper import _portable_sharing as cs
from viper import portable as p

_setup = _sharing_cases.sharing_environment


def _copies(n):
    source = pair()
    calls = tuple(replace(source.calls[0], ordinal=1000 - i) for i in range(n))
    return replace(source, calls=calls, batches=("A",) * n)


def _means(plan, result):
    return [a for a in result.attempts if plan.graph.nodes[a.node].op.tag == "mean"]


def _independent(ordinal):
    return call(
        ordinal, [("other", p.dot(p.input("x", AX), p.input("x", AX)))], [("x", (17,))]
    )


def test_cross_batch_sharing(monkeypatch):
    """Count real mean calls across incompatible batches with both sharing modes."""
    r = pair()
    compute = cs.compute
    seen = []

    def count(op, args):
        if op.tag == "mean":
            seen.append(op.source)
        return compute(op, args)

    monkeypatch.setattr(cs, "compute", count)
    for sharing, n in ((True, 1), (False, 2)):
        plan = sc.schedule(r, sharing=sharing, order=(1, 0))
        assert len(plan.tiles) == 2
        seen.clear()
        result = sc.execute(r, plan, sharing=sharing)
        assert len(seen) == len(_means(plan, result)) == n
        assert [a.ordinal for a, _ in result.fields] == [9, 4]
        assert result.fields == cs.evaluate(r, plan.graph, sharing=sharing)
        assert not result.failed


def test_batch_local_only():
    """Reject locally interned copies under a global sharing request."""
    r = pair()
    split = sc.schedule(r, sharing=False)
    forged = replace(split, graph=replace(split.graph, sharing=True))
    reject("VR-KEY", sc.execute, r, forged)
    reject("VR-BATCH", sc.schedule, replace(r, batches=("A", "A")))
    reject(
        "VR-TILE",
        sc.execute,
        r,
        replace(sc.schedule(r), tiles=((sc.Slot(0, 9), sc.Slot(1, 4)),)),
    )


@pytest.mark.parametrize(("last", "equal"), [(12, True), (16, False)])
def test_equal_shape_alias(last, equal):
    """A shared layout alone cannot merge different authenticated means."""
    r = pair()
    b = call(
        1,
        [("first", p.dot(p.input("u", AX), p.mean("right", AX, (0, 1))))],
        [("u", (7,)), ("right", (4, last))],
    )
    r = replace(r, calls=(r.calls[0], b), batches=("A", "A"))
    plan = sc.schedule(r)
    result = sc.execute(r, plan)
    assert len(plan.tiles) == 1 and len(_means(plan, result)) == 2
    # Labels 9 and 12 carry identical bits. Label 16 changes the answer.
    assert (result.fields[0][1] == result.fields[1][1]) is equal
    assert result.fields == cs.evaluate(r, plan.graph)
    other = sc.schedule(replace(r, batches=("A", "B")))
    assert (
        other.graph.nodes == plan.graph.nodes and other.graph.links == plan.graph.links
    )


@pytest.mark.parametrize("n", [1, 31, 32, 33, 65])
def test_split_65_calls(n):
    """Gather in reverse, ignore tail padding and scatter in caller order."""
    r = _copies(n)
    full = sc.schedule(r)
    split = sc.schedule(r, width=32, order=tuple(reversed(range(n))))
    padded = sc.schedule(r, width=32, pad=True, order=tuple(reversed(range(n))))
    assert [len(t) for t in split.tiles] == [min(32, n - i) for i in range(0, n, 32)]
    assert all(len(t) == 32 for t in padded.tiles)
    assert full.graph == split.graph == padded.graph
    ref = cs.evaluate(r, full.graph)
    assert sc.execute(r, full).fields == sc.execute(r, split).fields == ref
    assert sc.execute(r, padded).fields == ref
    assert [a.ordinal for a, _ in ref] == [c.ordinal for c in r.calls]


@pytest.mark.parametrize("reverse", [False, True])
def test_failed_tile(monkeypatch, reverse):
    """Fail the recomputed mean after one consumer finished and preserve C."""
    r = pair()
    extra = call(
        20,
        [("first", p.dot(p.input("u", AX), p.mean("right", AX, (0, 1))))],
        [("u", (7,)), ("right", (4, 12))],
    )
    r = replace(
        r, calls=(*r.calls, _independent(12), extra), batches=("A", "B", "C", "A")
    )
    order = (1, 0, 3, 2) if reverse else (0, 3, 1, 2)
    plan = sc.schedule(r, width=1, order=order)
    normal = cs.evaluate(r, plan.graph)
    count = 0
    compute = cs.compute

    def fail(op, args):
        nonlocal count
        if op.tag == "mean" and tuple(m.label for m in op.source.members) == (4, 9):
            count += 1
            if count == 2:
                raise ArithmeticError("evicted mean failed")
        return compute(op, args)

    monkeypatch.setattr(cs, "compute", fail)
    result = sc.execute(r, plan, flush_after=(0,))
    assert count == 2 and result.failed == ("A", "B")
    assert result.fields == (normal[2],)
    errors = [a for a in result.attempts if a.error]
    assert len(errors) == 1 and errors[0].node in result.evictions[0][1]
    assert errors[0].tile == (1 if reverse else 2)
    assert len([a for a in result.attempts if a.node == errors[0].node]) == 2


def test_last_tile_failure(monkeypatch):
    """A failed padded tail suppresses all 64 earlier successes in its batch."""
    r = _copies(65)
    plan = sc.schedule(r, width=32, pad=True, sharing=False)
    count = 0
    compute = cs.compute

    def fail(op, args):
        nonlocal count
        if op.tag == "dot":
            count += 1
            if count == 65:
                raise ArithmeticError("tail")
        return compute(op, args)

    monkeypatch.setattr(cs, "compute", fail)
    result = sc.execute(r, plan, sharing=False)
    assert count == 65 and result.failed == ("A",) and result.fields == ()
    assert result.attempts[-1].tile == 2 and result.attempts[-1].slot == 0


def test_padding_as_result():
    """Reject padded replies, even if the value matches the real one."""
    r = _copies(1)
    plan = sc.schedule(r, width=2, pad=True)
    result = sc.execute(r, plan)
    sc.check_replies(r, plan, result)
    a, v = result.fields[0]
    fake = replace(
        result, fields=(*result.fields, (replace(a, call=1, ordinal=999), v))
    )
    reject("VR-TILE", sc.check_replies, r, plan, fake)
    reject("VR-TILE", sc.check_replies, r, plan, replace(result, attempts=()))
    reject("VR-TILE", sc.check_replies, r, plan, replace(result, failed=("A",)))


def test_duplicate_call():
    """Reject missing, repeated, malformed and readdressed live slots."""
    r = _copies(2)
    plan = sc.schedule(r)
    a, b = plan.tiles[0]
    assert a is not None and b is not None
    for tile in (
        (a, a),
        (a,),
        (a, replace(b, ordinal=a.ordinal)),
        (a, None, b),
        (a, replace(b, call=True)),
        (a, replace(b, call=cast(Any, 1.0))),
        (a, sc.Slot(2, 998)),
        (None,),
        (),
        [a, b],
    ):
        reject("VR-TILE", sc.execute, r, replace(plan, tiles=(cast(Any, tile),)))
    for order in ((1, 1), (0,), (1, False), (0, 2)):
        reject("VR-TILE", sc.schedule, r, order=order)
    for width in (0, -1, True, 1.0):
        reject("VR-TILE", sc.schedule, r, width=width)
    for flush in ((0, 0), (True,), (1,)):
        reject("VR-TILE", sc.execute, r, plan, flush_after=flush)
    reject(
        "VR-USE",
        sc.execute,
        replace(r, scope=replace(r.scope, execution="other")),
        plan,
    )
