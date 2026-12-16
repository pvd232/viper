"""Independent small reference for the documented seven-field diagnostic."""

import hashlib
import json
import os
from dataclasses import replace
from fractions import Fraction
from io import BytesIO
from pathlib import Path
from struct import pack, unpack
from typing import cast

import numpy as np

from tests import _sharing_cases
from tests._sharing_cases import CHECKER, LABELS, SCOPE, call, pair, reject, repeated
from viper import _portable_sharing as sharing
from viper import _subprocess as subprocess
from viper import portable as p
from viper._portable_batch import evaluate_batch, verify_batch
from viper._portable_projection import BoundPin, Selection, project
from viper._portable_sharing import Op, Request, compute, discover, evaluate, expand
from viper._portable_types import Rational
from viper.references import FileIdentity

_setup = _sharing_cases.sharing_environment


def test_seven_field_occurrences():
    """Compare a hand-authored preorder oracle and compiled binary64 replay."""
    axis = ("x",)
    selections = {"a_r": (4, 7, 9), "a_s": (12,), "b_r": (16,), "b_s": (17,)}
    rows = ((1,), (1,), (0,), (1,), (0,), (0,))
    a, c, b, d = (p.mean(k, axis, tuple(range(len(v)))) for k, v in selections.items())
    ac, bd, ad, bc = p.dot(a, c), p.dot(b, d), p.dot(a, d), p.dot(b, c)
    half = Rational(numerator=1, denominator=2)
    same = p.scale(half, p.add(ac, bd))
    swapped = p.scale(half, p.add(ad, bc))
    names = (
        "a_r_a_s",
        "b_r_b_s",
        "a_r_b_s",
        "b_r_a_s",
        "same",
        "swapped",
        "same_minus_swapped",
    )
    expressions = (ac, bd, ad, bc, same, swapped, p.sub(same, swapped))
    c0 = call(41, zip(names, expressions), selections.items(), axis=axis, rows=rows)
    r = Request(SCOPE, (c0,), ("study",))
    g = discover(r, digest=lambda _: 0)
    expected = []
    pairs = (("a_r", "a_s"), ("b_r", "b_s"), ("a_r", "b_s"), ("b_r", "a_s"))

    def record(j, path, op, role=None):
        cols = tuple(LABELS.index(k) for k in selections[role]) if role else ()
        expected.append((j, names[j], path, op, role, cols))

    def dot(j, path, i):
        record(j, path, "dot")
        for side, role in enumerate(pairs[i]):
            record(j, path + (side,), "mean", role)

    def average(j, path, i):
        record(j, path, "scale")
        record(j, path + (0,), "add")
        dot(j, path + (0, 0), i)
        dot(j, path + (0, 1), i + 1)

    for i in range(4):
        dot(i, (), i)
    average(4, (), 0)
    average(5, (), 2)
    record(6, (), "sub")
    average(6, (0,), 0)
    average(6, (1,), 2)
    assert [
        (
            u.address.field,
            u.address.name,
            u.path,
            u.op.tag,
            u.role,
            tuple(m.column for _, m in u.reads),
        )
        for u in g.uses
    ] == expected
    assert len(expected) == 45 and sum(len(u.reads) for u in g.uses) == 36
    assert sum(n.op.tag == "dot" for n in g.nodes) == 4
    assert expand(r, g) == (c0.fields,)
    values = (Fraction(2, 3), 0, 0, 0, Fraction(1, 3), 0, Fraction(1, 3))
    assert tuple(x for _, x in evaluate(r, g)) == values
    wire = evaluate_batch((c0,), checker=CHECKER)
    decoded = verify_batch((c0,), wire, checker=CHECKER)
    assert decoded == (
        (
            41,
            tuple(
                (name, unpack(">Q", pack(">d", value))[0])
                for name, value in zip(names, values)
            ),
        ),
    )


def test_unknown_and_unsafe():
    """Reject unsupported arithmetic and malformed ordinals without fallback."""
    r = repeated()
    for ordinal in (-1, True, 1.0):
        reject(
            "VR-USE",
            discover,
            replace(r, calls=(replace(r.calls[0], ordinal=cast(int, ordinal)),)),
        )
    for op in (
        Op("unknown", None),
        Op("add", None, schema=2),
        Op("add", None, policy="fast"),
    ):
        reject("VR-GRAPH", compute, op, (Fraction(1), Fraction(2)))
    reject("VR-KEY", discover, r, sharing="unknown")
    reject(
        "VR-MAP",
        call,
        1,
        [("x", p.dot(p.input("x", ("x",)), p.input("x", ("x",))))],
        [("x", (4,))],
        axis=("x",),
        rows=((float("inf"),),) * 6,
    )


def test_tensor_assignments_and_subnormals():
    """Two restarts select identical signed-zero and subnormal words."""
    template = repeated().calls[0]
    labels = np.array([[3, 8, 3], [3, 8, 3]], dtype="<i4")
    bits = np.array([[[1, 0x80000000], [0, 0], [3, 0]]] * 2, dtype="<u4")
    stream = BytesIO()
    np.savez(stream, axis=np.array(["x", "y"]), labels=labels, values=bits.view("<f4"))
    raw = stream.getvalue()
    pin = BoundPin(
        template.pin.pin.model_copy(
            update=dict(
                interpretation="tensor-v1",
                shape=bits.shape,
                artifact=FileIdentity.from_bytes(raw),
                labels_sha256=hashlib.sha256(labels.tobytes()).hexdigest(),
                values_sha256=hashlib.sha256(bits.tobytes()).hexdigest(),
            )
        ),
        CHECKER,
    )
    selections = (Selection.tensor(1, 3), Selection.tensor(2, 3))
    x, y = (p.mean(role, ("x", "y"), (0, 1)) for role in ("x", "y"))
    field = template.fields[0].model_copy(update={"expression": p.dot(x, y)})
    c = replace(
        template,
        pin=pin,
        artifact=raw,
        fields=(field,),
        bindings=tuple(zip(("x", "y"), selections)),
        projection=project(pin, raw, selections).to_bytes(),
    )
    r = Request(SCOPE, (c,), ("A",))
    g = discover(r, digest=lambda _: 0)
    assert g.links[1] != g.links[2]
    assert [(m.restart, m.column, m.words) for u in g.uses for _, m in u.reads] == [
        (i, j, tuple(bits[i, j].tolist())) for i in (0, 1) for j in (0, 2)
    ]
    assert evaluate(r, g)[0][1] == Fraction(1, 2**296)


def test_axes_and_renumbering():
    """Independent topological numbering is valid. Reversed labels remain distinct."""
    calls = []
    for i, axis in enumerate((("x", "y"), ("y", "x"))):
        x = p.input("x", axis)
        calls.append(call(i, [("q", p.dot(x, x))], [("x", (4,))], axis=axis))
    r = Request(SCOPE, tuple(calls), ("a", "b"))
    g = discover(r, digest=lambda _: 0)
    assert len(g.nodes) == 4
    perm = (2, 3, 0, 1)
    reordered = replace(
        g,
        nodes=tuple(
            replace(g.nodes[i], children=tuple(perm[k] for k in g.nodes[i].children))
            for i in perm
        ),
        links=tuple(perm[k] for k in g.links),
        roots=tuple((a, perm[k]) for a, k in g.roots),
    )
    assert evaluate(r, reordered) == evaluate(r, g)


def test_lean_graph_replay():
    """Replay actual child IDs and a malformed graph against a separate Lean tree."""
    r = repeated()
    g = discover(r, digest=lambda _: 0)
    c = r.calls[0]
    with np.load(BytesIO(c.artifact), allow_pickle=False) as tables:
        raw = tables["values"].view("<u4").tolist()
        labels = tables["labels"].tolist()
    words = "[" + ",".join(f"#{row}" for row in raw) + "]"
    pin = json.dumps(c.pin.pin.model_dump_json())
    keys = {"mean": "km", "input": "ki", "vsub": "kd", "dot": "kp"}

    def encode(node):
        tag = keys[node.op.tag]
        if node.op.source:
            src = node.op.source
            assert src.pin == c.pin.pin
            assert src.selection.keys == ((4, 9) if tag == "km" else (7,))
            assert [m.column for m in src.members] == [
                labels.index(k) for k in src.selection.keys
            ]
            return f".leaf {tag}"
        i, j = node.children
        return f".binary {tag} {i} {j}"

    def use(u):
        path = json.dumps([bool(i) for i in u.path])
        role = "none" if u.role is None else f"some {json.dumps(u.role)}"
        return f"(address,{path},{role},{keys[u.op.tag]})"

    code = "[" + ",".join(map(encode, g.nodes)) + "]"
    uses = "[" + ",".join(map(use, g.uses)) + "]"
    result = evaluate(r, g)[0][1]
    assert result.denominator == 1
    lean = Path(__file__).absolute().parents[1] / "lean"
    source = (lean / "Portable/Certification/Sharing.lean").read_text()
    replay = f"""
open Portable Portable.Certification Portable.Certification.Sharing
open Portable.Certification.Sharing.P
def axis := ["x","y"]
def src : Projection.Source := ⟨"source",false,axis,6,[{labels}],[{words}]⟩
def sel (n : String) : Projection.Selection :=
  if n = "g" then ⟨0,[4,9]⟩ else ⟨0,[7]⟩
def pin := {pin}
def env : Env := [("g",some [0,1],pin,src,sel "g"),("u",none,pin,src,sel "u")]
def origin (n : String) : Origin := ⟨pin,sel n,Projection.members src (sel n)⟩
def km := key (.mean axis [0,1] (origin "g"))
def ki := key (.input axis (origin "u"))
def kd := key (.vsub axis)
def kp := key (.dot axis)
def address : Address :=
  ⟨"author","study","grant","worker-a","run-1",0,17,"A",0,"distance"⟩
def code : List (Instr Key) := {code}
def roots : Roots := [(address,{g.roots[0][1]})]
def uses : List Record := {uses}
def links : List Nat := {list(g.links)}
def delta := Expr.vsub (.mean "g" axis [0,1]) (.input "u" axis)
def fields : Fields := [(address,lower origin (.dot delta delta))]
def verifyGraph := audit (fun _ => env) fields
set_option maxRecDepth 8192 in
set_option maxHeartbeats 4000000 in
theorem observed_graph :
  (discover (fun _ => 0) (fun _ => env) fields).map
    (List.map fun item => item.2.2.2) = some (links.map links.eraseDups.idxOf) ∧
  discover (fun _ => 0) (fun _ => env.reverse) fields = none ∧
  verifyGraph code roots uses links = true ∧
  (results exactOps code (roots.map Prod.snd)).bind (List.mapM fun v =>
    match v with | .scalar q => some q | _ => none) = some [{result.numerator}] ∧
  verifyGraph (code.set 2 (.binary kd 1 0)) roots uses links = false ∧
  verifyGraph (code.set 2 (.binary kd 2 0)) roots uses links = false ∧
  verifyGraph code roots uses links.reverse = false ∧
  verifyGraph code roots uses.tail links = false := by
  decide +kernel
#print axioms observed_graph
"""
    proc = subprocess.run(
        ["lean", "-j1", "--stdin"],
        input=source + replay,
        cwd=lean,
        env={
            **os.environ,
            "LEAN_PATH": str(lean / ".lake/build/lib/lean"),
            "LEAN_NUM_THREADS": "1",
            "ELAN_TOOLCHAIN": "leanprover/lean4:v4.37.0",
        },
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "observed_graph" in proc.stdout and "sorryAx" not in proc.stdout


def test_recursive_key_oracle(monkeypatch):
    """Compare every pair of links with raw NPZ subtrees and observe hash hits."""
    r = pair()
    expected = []
    for c in r.calls:
        with np.load(BytesIO(c.artifact), allow_pickle=False) as src:
            labels = src["labels"].tolist()
            words = src["values"].view("<u4").tolist()
            axis = tuple(src["axis"].tolist())
        bindings = dict(c.bindings)

        def key(expr):
            if expr.op == "dot":
                return "dot", key(expr.left), key(expr.right)
            name = expr.role if expr.op == "input" else expr.collection_name
            q = bindings[name]
            members = tuple(
                (i, label, tuple(words[i]))
                for i, label in enumerate(labels)
                if label in q.keys
            )
            assert tuple(x[1] for x in members) == q.keys
            return (
                expr.op,
                axis,
                c.pin.pin.model_dump_json(),
                q.restart,
                q.keys,
                members,
            )

        for field in c.fields:
            tree = key(field.expression)
            expected.extend((tree, tree[1], tree[2]))
    hits = []
    compare = sharing.same

    def observe(a, b):
        result = compare(a, b)
        if isinstance(a, sharing.Node) and isinstance(b, sharing.Node):
            hits.append(result)
        return result

    monkeypatch.setattr(sharing, "same", observe)
    g = discover(r, digest=lambda _: 0)
    assert hits.count(True) == 1 and hits.count(False) == 11
    assert len(expected) == len(g.links)
    for i, first in enumerate(expected):
        for j, second in enumerate(expected):
            assert (first == second) == (g.links[i] == g.links[j])


def test_zero_weight_keeps_every_check():
    """A zero coefficient cannot remove a malformed or missing operand."""
    c = repeated().calls[0]
    zero = Rational(numerator=0, denominator=1)
    f = c.fields[0]
    x = p.scale(zero, f.expression)
    c = replace(c, fields=(f.model_copy(update={"expression": x}),))
    r = Request(SCOPE, (c,), ("A",))
    g = discover(r)
    assert len(g.uses) == 8 and evaluate(r, g)[0][1] == 0
    bad = replace(c, bindings=(("absent", c.bindings[0][1]), c.bindings[1]))
    reject("VR-MAP", evaluate, replace(r, calls=(bad,)), g)
    reject("VR-USE", discover, replace(r, calls=(replace(c, fields=(f, f)),)))
    reject("VR-MAP", discover, replace(r, calls=(replace(c, fields=()),)))
    reject("VR-MAP", discover, replace(r, calls=(replace(c, artifact=b""),)))


def test_projected_depth_boundary():
    """Check the installed v1 depth bound at the final vector occurrence."""
    c = repeated().calls[0]
    f = c.fields[0]
    x = f.expression
    unit = Rational(numerator=1, denominator=1)
    for _ in range(61):
        x = p.scale(unit, x)
    r = Request(
        SCOPE, (replace(c, fields=(f.model_copy(update={"expression": x}),)),), ("A",)
    )
    g = discover(r)
    assert max(len(u.path) for u in g.uses) == 63
    assert evaluate(r, g)[0][1] == 40
    bad = f.model_copy(update={"expression": p.scale(unit, x)})
    reject("VR-USE", discover, replace(r, calls=(replace(c, fields=(bad,)),)))


def test_exact_large_coefficients():
    """Separate exact neighbors even when both round to the original word."""
    r = repeated()
    c = r.calls[0]
    f = c.fields[0]
    d = 10**4300
    fields = tuple(
        f.model_copy(
            update={
                "name": name,
                "expression": p.scale(
                    Rational(numerator=n, denominator=d), f.expression
                ),
            }
        )
        for name, n in (("above", d + 1), ("below", d - 1), ("negative", -d - 1))
    )
    request = replace(r, calls=(replace(c, fields=fields),))
    g = discover(request, digest=lambda _: 0)
    assert len({i for _, i in g.roots}) == 3
    assert expand(request, g) == (fields,)
    assert [v for _, v in evaluate(request, g)] == [
        Fraction(40 * n, d) for n in (d + 1, d - 1, -d - 1)
    ]
    assert unpack(">Q", pack(">d", Fraction(40 * (d + 1), d)))[0] == 4630826316843712512


def test_invalid_nested_constructors():
    """Reject forged scalars without coercion or unbounded validator recursion."""
    r = repeated()
    c = r.calls[0]
    f = c.fields[0]
    unit = Rational(numerator=1, denominator=1)
    scaled = p.scale(unit, f.expression)
    for update in (
        {"numerator": True},
        {"denominator": 1.0},
        {"numerator": 10**5000, "denominator": 10},
        {"denominator": 0},
    ):
        x = scaled.model_copy(update={"factor": unit.model_copy(update=update)})
        bad = replace(c, fields=(f.model_copy(update={"expression": x}),))
        reject("VR-USE", discover, replace(r, calls=(bad,)))
    deep = scaled
    for _ in range(1500):
        deep = scaled.model_copy(update={"operand": deep})
    bad = replace(c, fields=(f.model_copy(update={"expression": deep}),))
    reject("VR-USE", discover, replace(r, calls=(bad,)))
    extra = replace(c, ordinal=33, fields=())
    reject("VR-MAP", discover, Request(SCOPE, (bad, extra), ("A", "B")))
