"""Independently reconstruct every occurrence, including duplicate edges."""

from dataclasses import replace
from typing import Any, cast

import numpy as np

from tests import _compiler as p
from tests import _sharing_cases
from tests._sharing_cases import (
    AX,
    CHECKER,
    LABELS,
    ROWS,
    SCOPE,
    call,
    change,
    pair,
    reject,
    repeated,
)
from viper._portable_batch import evaluate_batch
from viper._portable_sharing import Request, Source, discover, evaluate, expand

_setup = _sharing_cases.sharing_environment


def test_trace_both_paths():
    """Derive paths and raw positions from the high-level squared distance."""
    r = repeated()
    g = discover(r)
    expected: list[tuple[tuple[int, ...], str, str | None, tuple[int, ...]]] = [
        ((), "dot", None, ())
    ]
    for i in (0, 1):
        expected.extend(
            [
                ((i,), "vsub", None, ()),
                ((i, 0), "mean", "g", (4, 9)),
                ((i, 1), "input", "u", (7,)),
            ]
        )
    assert len(g.uses) == len(expected)
    for u, (path, tag, role, keys) in zip(g.uses, expected, strict=True):
        a = u.address
        assert (a.scope, a.call, a.ordinal, a.batch, a.field, a.name) == (
            r.scope,
            0,
            17,
            "A",
            0,
            "distance",
        )
        assert (u.path, u.op.tag, u.role) == (path, tag, role)
        assert [(j, m.restart, m.column, m.label, m.words) for j, m in u.reads] == [
            (
                j,
                0,
                LABELS.index(k),
                k,
                tuple(np.array(ROWS[LABELS.index(k)], "<f4").view("<u4").tolist()),
            )
            for j, k in enumerate(keys)
        ]
    assert g.links[1:4] == g.links[4:7]
    assert g.nodes[g.links[0]].children == (g.links[1], g.links[1])
    assert evaluate(r, g)[0][1] == 40


def test_invalid_second_role():
    """A bad last projection prevents even the first candidate lookup."""
    r = pair()
    bad = replace(r.calls[1], projection=pair((4, 12)).calls[1].projection)
    seen = []
    reject(
        "VR-MAP",
        discover,
        replace(r, calls=(r.calls[0], bad)),
        digest=lambda n: seen.append(n),
    )
    assert not seen
    # Authenticate every source before checking call IDs or looking up a node.
    for ordinal in (r.calls[0].ordinal, -1):
        duplicate = replace(bad, ordinal=ordinal)
        reject(
            "VR-MAP",
            discover,
            replace(r, calls=(r.calls[0], duplicate)),
            digest=lambda node: seen.append(node),
        )
        assert not seen
    # Restore the projection alone. The duplicate ID must still stop discovery.
    duplicate = replace(r.calls[1], ordinal=r.calls[0].ordinal)
    reject(
        "VR-USE",
        discover,
        replace(r, calls=(r.calls[0], duplicate)),
        digest=lambda node: seen.append(node),
    )
    assert not seen
    g = discover(r, digest=lambda node: seen.append(node) or 0)
    assert seen and [address.ordinal for address, _ in g.roots] == [9, 4]
    forged = discover(pair((4, 12)))
    reject("VR-USE", expand, r, replace(g, uses=forged.uses))


def test_late_projection_before_first_ordinal():
    """Authenticate the final source even when the first call ID is negative."""
    r = pair()
    first = replace(r.calls[0], ordinal=-1)
    bad = replace(r.calls[1], projection=pair((4, 12)).calls[1].projection)
    for second, rule in ((bad, "VR-MAP"), (r.calls[1], "VR-USE")):
        seen = []
        reject(
            rule,
            discover,
            replace(r, calls=(first, second)),
            digest=lambda node: seen.append(node),
        )
        assert not seen


def test_dropped_repeated_use():
    """Reject dropped, invented, moved and readdressed records."""
    r = repeated()
    g = discover(r)
    u = g.uses[0]
    for uses in (
        g.uses[:-1],
        g.uses + (u,),
        g.uses[::-1],
        change(g.uses, 0, replace(u, address=replace(u.address, ordinal=0))),
    ):
        reject("VR-USE", expand, r, replace(g, uses=uses))
    for attr in vars(r.scope):
        reject(
            "VR-USE",
            expand,
            replace(r, scope=replace(r.scope, **{attr: "elsewhere"})),
            g,
        )


def test_binding_and_use_integrity():
    """Check source errors first, then binding order, paths and local positions."""
    r = repeated()
    c = r.calls[0]
    g = discover(r)
    hits = []
    malformed = replace(c, bindings=cast(Any, list(c.bindings)))
    reject(
        "VR-MAP",
        discover,
        replace(r, calls=(malformed,)),
        digest=lambda node: hits.append(node),
    )
    assert hits == []
    for bindings in (c.bindings[::-1], c.bindings[:1], c.bindings * 2):
        from_call = replace(c, bindings=bindings)
        reject("VR-MAP", discover, replace(r, calls=(from_call,)))
    for names in (("u", "g"), ("g", "g"), ("g", "other")):
        changed = tuple((n, b[1]) for n, b in zip(names, c.bindings, strict=True))
        reject("VR-MAP", discover, replace(r, calls=(replace(c, bindings=changed),)))
    leaf = g.uses[2]
    assert leaf.op.source is not None
    for bad in (
        replace(leaf, role="u"),
        replace(
            leaf,
            op=replace(
                leaf.op,
                source=replace(leaf.op.source, members=leaf.op.source.members[::-1]),
            ),
        ),
        replace(leaf, op=replace(leaf.op, positions=(1, *leaf.op.positions[1:]))),
        replace(leaf, path=(1, 0)),
        replace(leaf, address=replace(leaf.address, batch="other")),
        replace(leaf, address=replace(leaf.address, field=False)),
    ):
        reject("VR-USE", evaluate, r, replace(g, uses=change(g.uses, 2, bad)))
    bad_call = replace(c, projection=b"{}")
    reject("VR-MAP", evaluate, replace(r, calls=(bad_call,)), replace(g, uses=()))


def test_ordered_role_declarations():
    """Check the batch boundary and sharing with genuine singleton projections."""
    a, b = p.input("a", AX), p.mean("b", AX, (0,))
    m = p.mean("a", AX, (0,))
    valid = call(
        1, [("ab", p.dot(a, b)), ("ba", p.dot(b, a))], [("a", (4,)), ("b", (4,))]
    )
    r = Request(SCOPE, (valid,), ("A",))
    g = discover(r, digest=lambda _: 0)
    assert expand(r, g) == (valid.fields,)
    assert g.links[1] == g.links[5] != g.links[2] == g.links[4]
    assert evaluate_batch((valid,), checker=CHECKER)
    for fields, names in (
        ([("mixed", p.dot(a, m))], ["a"]),
        ([("mixed", p.dot(m, a))], ["a"]),
        ([("input", p.dot(a, a)), ("mean", p.dot(m, m))], ["a"]),
        ([("order", p.dot(a, b))], ["b", "a"]),
        ([("duplicate", p.dot(a, b))], ["a", "a"]),
        ([("extra", p.dot(a, a))], ["a", "b"]),
        ([("missing", p.dot(a, b))], ["a"]),
        ([("positions", p.dot(m, p.mean("a", AX, (0, 1))))], ["a"]),
    ):
        bad = call(2, fields, [(name, (4,)) for name in names])
        reject("VR-MAP", evaluate_batch, (bad,), checker=CHECKER)
        request = Request(SCOPE, (valid, bad), ("A", "B"))
        hits = []
        reject("VR-MAP", discover, request, digest=lambda node: hits.append(node))
        assert hits == []
        # Duplicate names in the same or an earlier call cannot mask a bad map.
        for calls in (
            (valid, replace(bad, fields=bad.fields * 2)),
            (replace(valid, fields=valid.fields * 2), bad),
        ):
            reject(
                "VR-MAP",
                discover,
                replace(request, calls=calls),
                digest=lambda node: hits.append(node),
            )
            assert not hits
        reject("VR-MAP", expand, request, replace(g, uses=()))
    # Role names are local to a call. A singleton mean still differs from input.
    other = call(2, [("mean", p.dot(m, m))], [("a", (4,))])
    both = Request(SCOPE, (valid, other), ("A", "B"))
    graph = discover(both, digest=lambda _: 0)
    assert graph.links[7] == graph.links[8] == graph.links[2] != graph.links[1]
    assert expand(both, graph) == (valid.fields, other.fields)


def test_missing_role_before_duplicate_field():
    """A self-consistent projection can still omit a required role."""
    a, b = p.input("a", AX), p.input("b", AX)
    c = call(1, [("d", p.dot(a, b))] * 2, [("a", (4,))])
    hits = []
    reject(
        "VR-MAP",
        discover,
        Request(SCOPE, (c,), ("A",)),
        digest=lambda n: hits.append(n),
    )
    assert not hits


def test_binding_errors_before_field_checks():
    """Check malformed containers, cardinality and positions before use errors."""
    c = repeated().calls[0]
    f = c.fields[0]
    x = p.input("g", AX)
    y = p.input("u", AX)
    wrong = f.model_copy(update={"expression": p.dot(x, y)})
    hits = []
    for bad in (
        replace(c, fields=(wrong, wrong)),
        replace(c, fields=(f, f), bindings=cast(Any, list(c.bindings))),
        replace(
            c, fields=(f, f), bindings=cast(Any, (list(c.bindings[0]), c.bindings[1]))
        ),
        replace(c, fields=(f, f), projection=b"{}"),
        replace(c, fields=cast(Any, list(c.fields)), bindings=()),
        replace(c, fields=(f, f), bindings=(("", c.bindings[0][1]), c.bindings[1])),
    ):
        reject(
            "VR-MAP",
            discover,
            Request(SCOPE, (bad,), ("A",)),
            digest=lambda node: hits.append(node),
        )
    assert not hits


def test_empty_declarations():
    """An empty declaration requires zero bindings before use checks run."""
    r = repeated()
    c = r.calls[0]
    extra = replace(c, fields=())
    blank = call(21, [], [])
    reject("VR-MAP", evaluate_batch, (extra,), checker=CHECKER)
    reject("VR-USE", discover, replace(r, calls=(blank,)))
    hits = []
    g = discover(r)
    for earlier in (blank, replace(c, ordinal=22, fields=c.fields * 2)):
        bad = Request(SCOPE, (earlier, extra), ("A", "B"))
        reject("VR-MAP", discover, bad, digest=lambda n: hits.append(n))
        reject("VR-MAP", evaluate, bad, replace(g, nodes=()))
    assert not hits


def test_preserve_original_bindings():
    """Require authentic reply bytes and exact types even for equal values."""
    r = repeated()
    c = r.calls[0]
    name, q = c.bindings[0]
    g = discover(r)
    for u in g.uses:
        if u.op.source is not None:
            assert u.role is not None
            assert isinstance(u.op.source, Source)
            assert isinstance(u.op.source.origin, tuple)
            pin, selection = u.op.source.origin
            assert pin is c.pin.pin
            assert selection is dict(c.bindings)[u.role]
    for update in ({"restart": False}, {"keys": [4, 9]}, {"keys": (4.0, 9)}):
        forged = (name, q.model_copy(update=update))
        bad = replace(c, bindings=(forged, c.bindings[1]))
        reject("VR-MAP", discover, replace(r, calls=(bad,)))
    for bad in (
        replace(c, projection=cast(Any, None)),
        replace(c, artifact=cast(Any, bytearray(c.artifact))),
        replace(
            c, pin=replace(c.pin, pin=c.pin.pin.model_copy(update={"attempt": True}))
        ),
    ):
        reject("VR-MAP", discover, replace(r, calls=(bad,)))
