# W1-PB-06 · Annotated implementation

This walkthrough includes all eight changes in reading order. New files appear in full. Updated files show each diff hunk with its surrounding context. The final section gives the independent optimizer used to check the layout. The installable patch is pb06-bank.patch.

## Admit the complete source once

`src/viper/_portable_projection.py`

The previous source validator already computes the decoded source. Retaining it avoids a second archive parse. The ordinary projection and verification entry points keep their original return type. The empty selection still goes through full source checking.

```diff
@@ -216,7 +216,7 @@ def _checked(
     reply: bytes | None,
     inventory: bytes | None = None,
     checker: Path | None = None,
-) -> Projection:
+) -> tuple[Projection, _Source]:
     """Compare Python enumeration and the independent Lean source-order scan."""
     try:
         publication = (
@@ -284,7 +284,12 @@ def _checked(
     )
     if proposal != expected:
         raise VerificationError("VR-MAP divergent source interpretation")
-    return expected
+    return expected, source
+
+
+def checked_source(pin: BoundPin, artifact: bytes) -> _Source:
+    """Run the original source checks in Lean with an empty selection list."""
+    return _checked(pin, artifact, (), None)[1]


 def project(
@@ -296,7 +301,7 @@ def project(
     checker: Path | None = None,
 ) -> Projection:
     """Return complete checked groups for an independently authorized selection."""
-    return _checked(pin, artifact, selection, None, inventory, checker)
+    return _checked(pin, artifact, selection, None, inventory, checker)[0]


 def verify_projection(
@@ -311,4 +316,4 @@ def verify_projection(
     """Reload a canonical wire reply from untrusted storage before any reuse."""
     if type(reply) is not bytes:
         raise VerificationError("VR-MAP missing projection")
-    return _checked(pin, artifact, selection, reply, inventory, checker)
+    return _checked(pin, artifact, selection, reply, inventory, checker)[0]
```

## Build a portable proof

`src/viper/_portable_bank.py`

The authority supplies Demand independently of the packet. A key is a restart and label. Each group stores all source columns, followed by their words, in order. The sender deduplicates only the transport. The receiver checks position, length, tree and pin before it constructs any numerical member. The dense shortcut reconstructs the same leaf messages from implicit ranks.

```python
"""Authenticate complete groups from a checked source using a detached Merkle root."""

from collections.abc import Callable
from dataclasses import dataclass
from hashlib import sha256
from struct import Struct

import numpy as np

from ._cloud import canonical_json_bytes
from ._portable_plan import Formula
from ._portable_projection import (
    BoundPin,
    Member,
    Pin,
    Projection,
    Selection,
    checked_source,
)
from .evidence import VerificationError

_N = Struct("<Q")
_Key = tuple[int, int]
_Queries = tuple[Selection, ...]
_Missing = Callable[[int, int], bytes]


@dataclass(frozen=True, slots=True)
class Demand:
    """Trusted call description. Only the separate proof comes from the supplier."""

    ordinal: int
    pin: Pin
    root: bytes
    fields: tuple[Formula, ...]
    bindings: tuple[tuple[str, Selection], ...]


def _keys(qs: _Queries, tensor: bool) -> list[_Key]:
    """Deduplicate transport only. The outer selection sequence remains untouched."""
    if type(qs) is not tuple:
        raise VerificationError("VR-MAP invalid selections")
    found: set[_Key] = set()
    for q in qs:
        if (
            type(q) is not Selection
            or type(q.restart) is not int
            or not 0 <= q.restart < (1 << 64)
            or type(q.keys) is not tuple
            or not q.keys
            or any(
                type(k) is not int or not -(1 << 63) <= k < (1 << 64) for k in q.keys
            )
            or (tensor and len(q.keys) != 1)
            or len(set(q.keys)) != len(q.keys)
        ):
            raise VerificationError("VR-MAP invalid selection")
        found.update((q.restart, k) for k in q.keys)
    return sorted(found)


def _leaf(key: _Key, data: bytes) -> bytes:
    """Bind restart and label to one complete sequence of column and word records."""
    h = sha256(f"VIPER/bank/1/leaf/{key[0]}/{key[1]}/".encode("ascii"))
    h.update(data)
    return h.digest()


def _root(identity: str, count: int, tree: bytes) -> bytes:
    """Bind the checked producer, interpretation and tree size to the root."""
    return sha256(
        b"VIPER/bank/1/root/" + bytes.fromhex(identity) + _N.pack(count) + tree
    ).digest()


def _fold(
    n: int,
    leaves: dict[int, bytes],
    missing: _Missing,
    save: dict[tuple[int, int], bytes] | None = None,
) -> bytes:
    """Visit a covered leaf or consume exactly one digest per untouched subtree."""
    positions = iter(leaves)
    cursor = next(positions, n)

    def walk(lo: int, hi: int) -> bytes:
        """Use two adjacent leaf depths. Place the deeper leaves on the right."""
        nonlocal cursor
        if lo == hi:
            return sha256(b"VIPER/bank/1/empty").digest()
        if cursor >= hi:
            return missing(lo, hi)
        if hi - lo == 1:
            digest = leaves[lo]
            cursor = next(positions, n)
        else:
            # Start from a perfect tree, expanding its rightmost leaves first.
            # The right half can hold at most half_capacity leaves.
            half_capacity = 1 << ((hi - lo - 1).bit_length() - 1)
            mid = lo + max(half_capacity // 2, hi - lo - half_capacity)
            digest = sha256(
                b"VIPER/bank/1/node/" + walk(lo, mid) + walk(mid, hi)
            ).digest()
        if save is not None:
            save[lo, hi] = digest
        return digest

    return walk(0, n)


def issue(pin: BoundPin, artifact: bytes) -> tuple[bytes, Callable[[_Queries], bytes]]:
    """Replay the complete source once. Retain the returned root independently."""
    source = checked_source(pin, artifact)
    groups: dict[_Key, bytearray] = {}
    for r, (labels, rows) in enumerate(zip(source.labels, source.words, strict=True)):
        for j, (label, row) in enumerate(zip(labels, rows, strict=True)):
            body = groups.setdefault((r, label), bytearray())
            body.extend(_N.pack(j))
            body.extend(np.asarray(row, dtype="<u4").tobytes())

    keys = sorted(groups)
    n = len(keys)
    payloads = {k: (i, bytes(groups[k])) for i, k in enumerate(keys)}
    nodes: dict[tuple[int, int], bytes] = {}
    leaves = {i: _leaf(k, data) for k, (i, data) in payloads.items()}
    tree = _fold(n, leaves, lambda i, j: nodes[i, j], nodes)
    root = _root(source.identity, n, tree)
    tensor, stride = source.tensor, 8 + 4 * len(source.axis)

    # When sorted matrix keys already name columns in order, the worker can
    # derive every column number from the request. Keep one canonical encoding.
    ordered = not tensor and all(
        _N.unpack_from(data)[0] == i for i, data in payloads.values()
    )

    def disclose(qs: _Queries) -> bytes:
        """Send the union once, followed by the canonical frontier in tree order."""
        selected = _keys(qs, tensor)
        if ordered and selected == keys:
            return b"".join(payloads[k][1][8:] for k in selected)
        chunks = [_N.pack(n)]
        chosen = {}
        for k in selected:
            if k not in payloads:
                raise VerificationError("VR-MAP absent bank key")
            i, data = payloads[k]
            chosen[i] = leaves[i]
            if len(selected) < n:
                chunks.append(_N.pack(i))
            if tensor:
                chunks.append(_N.pack(len(data) // stride))
            chunks.append(data)

        def emit(i: int, j: int) -> bytes:
            """Supply the unique omitted subtree digest without disclosing its data."""
            chunks.append(nodes[i, j])
            return nodes[i, j]

        if len(chosen) < n:
            _fold(n, chosen, emit)
        return b"".join(chunks)

    return root, disclose


def verify(pin: Pin, root: bytes, qs: _Queries, packet: bytes) -> Projection:
    """Open only the requested complete groups against a separately trusted root."""
    if (
        type(pin) is not Pin
        or type(root) is not bytes
        or len(root) != 32
        or type(packet) is not bytes
    ):
        raise VerificationError("VR-MAP invalid bank evidence")
    tensor = pin.interpretation == "tensor-v1"
    selected = _keys(qs, tensor)
    identity = sha256(canonical_json_bytes(pin)).hexdigest()
    stride = 8 + 4 * len(pin.axis)
    pos = 0

    def take(size: int) -> bytes:
        """Reject impossible lengths before allocating or decoding any row."""
        nonlocal pos
        if size > len(packet) - pos:
            raise VerificationError("VR-MAP truncated bank packet")
        pos += size
        return packet[pos - size : pos]

    def number() -> int:
        """Read one unsigned little-endian 64-bit field."""
        return int(_N.unpack(take(8))[0])

    # The expected payload length distinguishes the dense encoding. A false
    # guess must still reproduce the original independently issued root.
    dense = (
        not tensor
        and len(selected) == pin.shape[0]
        and len(packet) == len(selected) * (stride - 8)
    )
    n = len(selected) if dense else number()
    if n < len(selected):
        raise VerificationError("VR-MAP impossible group count")
    last = -1
    leaves: dict[int, bytes] = {}
    bodies = {}
    for rank, k in enumerate(selected):
        i = number() if len(selected) < n else rank
        if not last < i < n:
            raise VerificationError("VR-MAP unordered leaf position")
        last = i
        count = number() if tensor else 1
        if count == 0:
            raise VerificationError("VR-MAP empty group")
        data = _N.pack(rank) + take(stride - 8) if dense else take(count * stride)
        leaves[i] = _leaf(k, data)
        bodies[k] = data

    tree = _fold(n, leaves, lambda _i, _j: take(32))
    if pos != len(packet) or _root(identity, n, tree) != root:
        raise VerificationError("VR-MAP wrong bank proof")

    if (
        not tensor
        and not dense
        and len(selected) == n
        and all(_N.unpack_from(data)[0] == i for i, data in enumerate(bodies.values()))
    ):
        raise VerificationError("VR-MAP redundant bank metadata")

    # No untrusted group becomes a numerical operand before root comparison.
    decoded: dict[_Key, tuple[Member, ...]] = {}
    for (restart, label), data in bodies.items():
        decoded[restart, label] = tuple(
            Member(
                restart=restart,
                column=_N.unpack_from(data, j)[0],
                label=label,
                words=tuple(
                    np.frombuffer(
                        data, dtype="<u4", count=len(pin.axis), offset=j + 8
                    ).tolist()
                ),
            )
            for j in range(0, len(data), stride)
        )
    groups = []
    for q in qs:
        group = tuple(m for k in q.keys for m in decoded[q.restart, k])
        if any(a.column >= b.column for a, b in zip(group, group[1:])):
            raise VerificationError("VR-MAP keys outside source order")
        groups.append(group)
    return Projection(
        identity=identity, axis=pin.axis, selection=qs, groups=tuple(groups)
    )
```

## Keep the request fresh

`src/viper/_portable_sharing.py`

The shared validation pass checks scope, role order, ordinals and the formula tree. Each use keeps its own address. The packet provider supplies no graph or result. evaluate_bank handles the general v1 expressions and computes ordered exact answers.

```diff
@@ -10,6 +10,7 @@ from typing import TypeAlias

 from pydantic import BaseModel, TypeAdapter

+from . import _portable_bank as bank
 from . import _portable_expression as ex
 from ._portable_batch import ProjectedCall
 from ._portable_plan import Formula, Plan, Rows
@@ -147,7 +148,7 @@ def _children(x: Expr) -> tuple[Expr, ...]:
     raise VerificationError("VR-USE unknown or unsafe expression")


-def _check_bindings(c: ProjectedCall, p: Projection) -> None:
+def _check_bindings(c: ProjectedCall | bank.Demand, p: Projection) -> None:
     """Resolve declarations before field validation, even across calls."""
     names = tuple(n for n, _ in c.bindings)
     if len(set(names)) != len(names):
@@ -260,13 +261,23 @@ def authenticate(request: Request) -> tuple[Use, ...]:
         _check_bindings(c, p)
         projections.append(p)

-    if any(type(c.ordinal) is not int or c.ordinal < 0 for c in request.calls) or len(
-        {c.ordinal for c in request.calls}
-    ) != len(request.calls):
+    return _uses(request.scope, request.calls, request.batches, projections)
+
+
+def _uses(
+    scope: Scope,
+    calls: tuple[ProjectedCall | bank.Demand, ...],
+    batches: tuple[str, ...],
+    projections: list[Projection],
+) -> tuple[Use, ...]:
+    """Check every ordinal, field and original path after all source checks."""
+    if any(type(c.ordinal) is not int or c.ordinal < 0 for c in calls) or len(
+        {c.ordinal for c in calls}
+    ) != len(calls):
         raise VerificationError("VR-USE invalid ordinal")

     uses: list[Use] = []
-    for i, (c, p) in enumerate(zip(request.calls, projections, strict=True)):
+    for i, (c, p) in enumerate(zip(calls, projections, strict=True)):
         if (
             type(c.fields) is not tuple
             or not c.fields
@@ -277,7 +288,11 @@ def authenticate(request: Request) -> tuple[Use, ...]:
             raise VerificationError("VR-USE missing or duplicate field")

         sources = {
-            role: Source(c.pin.pin, selection, p.groups[j])
+            role: Source(
+                c.pin.pin if isinstance(c, ProjectedCall) else c.pin,
+                selection,
+                p.groups[j],
+            )
             for j, (role, selection) in enumerate(c.bindings)
         }
         for j, f in enumerate(c.fields):
@@ -287,9 +302,7 @@ def authenticate(request: Request) -> tuple[Use, ...]:
                 raise VerificationError("VR-USE invalid typed field") from exc
             if not same(checked, f):
                 raise VerificationError("VR-USE noncanonical field")
-            address = Address(
-                request.scope, i, c.ordinal, request.batches[i], j, f.name
-            )
+            address = Address(scope, i, c.ordinal, batches[i], j, f.name)
             uses.extend(_field_uses(f.expression, address, p.axis, sources))
     return tuple(uses)

@@ -383,6 +396,56 @@ def discover(
     return _intern(authenticate(request), sharing, digest)


+def discover_bank(
+    scope: Scope,
+    calls: tuple[bank.Demand, ...],
+    batches: tuple[str, ...],
+    packets: tuple[bytes, ...],
+) -> Graph:
+    """Independently derive a new graph from trusted demands and untrusted openings."""
+    if (
+        type(scope) is not Scope
+        or type(calls) is not tuple
+        or not calls
+        or type(batches) is not tuple
+        or type(packets) is not tuple
+        or not len(calls) == len(batches) == len(packets)
+        or any(type(s) is not str or not s for s in (*vars(scope).values(), *batches))
+    ):
+        raise VerificationError("VR-USE invalid bank scope")
+    projections = []
+    for c, packet in zip(calls, packets, strict=True):
+        if (
+            type(c) is not bank.Demand
+            or type(c.bindings) is not tuple
+            or any(
+                type(b) is not tuple
+                or len(b) != 2
+                or type(b[0]) is not str
+                or not b[0]
+                or type(b[1]) is not Selection
+                for b in c.bindings
+            )
+        ):
+            raise VerificationError("VR-MAP invalid bank binding")
+        try:
+            if type(c.pin) is not Pin or not same(
+                c.pin, Pin.model_validate(_data(c.pin), strict=True)
+            ):
+                raise ValueError("invalid pin")
+            if any(
+                not same(q, Selection.model_validate(_data(q), strict=True))
+                for _, q in c.bindings
+            ):
+                raise ValueError("invalid selection")
+        except (AttributeError, ValueError, TypeError) as exc:
+            raise VerificationError("VR-MAP invalid bank input") from exc
+        p = bank.verify(c.pin, c.root, tuple(q for _, q in c.bindings), packet)
+        _check_bindings(c, p)
+        projections.append(p)
+    return _intern(_uses(scope, calls, batches, projections), True, hash)
+
+
 def _intern(
     uses: tuple[Use, ...], sharing: bool, digest: Callable[[Node], int]
 ) -> Graph:
@@ -591,6 +654,21 @@ def evaluate(
 ) -> tuple[tuple[Address, Fraction], ...]:
     """Evaluate each checked node exactly once in topological order."""
     expand(request, g, sharing=sharing)
+    return _values(g)
+
+
+def evaluate_bank(
+    scope: Scope,
+    calls: tuple[bank.Demand, ...],
+    batches: tuple[str, ...],
+    packets: tuple[bytes, ...],
+) -> tuple[tuple[Address, Fraction], ...]:
+    """Compute the full ordered answer from a freshly constructed private graph."""
+    return _values(discover_bank(scope, calls, batches, packets))
+
+
+def _values(g: Graph) -> tuple[tuple[Address, Fraction], ...]:
+    """Compute only after original replay or independent local construction."""
     values: list[Value] = []
     for n in g.nodes:
         values.append(compute(n.op, tuple(values[k] for k in n.children)))
```

## Reuse the existing exact optimizer

`src/viper/_portable_gram.py`

The same eligibility predicate and arithmetic compiler serve both source routes. Unsupported shapes can use the general evaluator. The optimization never uses an approximate answer.

```diff
@@ -11,6 +11,7 @@ from numpy.typing import NDArray

 from . import _portable_energy as energy
 from . import _portable_sharing as cs
+from ._portable_bank import Demand
 from ._portable_prepared import source_rows
 from ._portable_wide import LIMIT

@@ -545,7 +546,11 @@ def _fixed(

 def _match(request: cs.Request) -> cs.Graph | None:
     """Authenticate first. Leave other expressions to the ordinary evaluator."""
-    graph = cs.discover(request)
+    return _eligible(cs.discover(request))
+
+
+def _eligible(graph: cs.Graph) -> cs.Graph | None:
+    """Recognize the same ordered dot shape for both input transports."""
     if any(
         node.op.schema != 1
         or node.op.policy != "exact/binary64-nearest-even"
@@ -566,6 +571,19 @@ def prepare(request: cs.Request, *, prices: Prices = Prices()) -> Gram | None:
     return None if graph is None else _full(graph, prices)


+def prepare_bank(
+    scope: cs.Scope,
+    calls: tuple[Demand, ...],
+    batches: tuple[str, ...],
+    packets: tuple[bytes, ...],
+    *,
+    prices: Prices = Prices(),
+) -> Gram | None:
+    """Use the existing exact optimizer after separate bank verification."""
+    graph = _eligible(cs.discover_bank(scope, calls, batches, packets))
+    return None if graph is None else _full(graph, prices)
+
+
 def _full(graph: cs.Graph, prices: Prices) -> Gram:
     """Lower the admitted graph once, including the exact fallback."""
     sources, denominator = source_rows(graph)
```

## Prove the tree and selection properties

`lean/Portable/Certification/Bank.lean`

The soundness theorem compares a full tree with a partial opening. The cut model then proves a matching lower and upper bound. Finally regrouping connects complete keyed leaves to the original matrix or tensor scan for valid selections.

```lean
import Portable.Certification.Reuse

/-! Authenticated openings. The trusted issuer commits to one leaf per complete
restart and label group. The verifier compares this tree with a partial opening. -/
namespace Portable.Certification.Bank

/-- The branches carry the two child digests in order. -/
inductive Message (A H : Type) where
  | data (a : A)
  | node (left right : H)

inductive Tree (A : Type) where
  | leaf (a : A)
  | pair (l r : Tree A)

inductive Opening (A H : Type) where
  | hidden (d : H)
  | reveal (a : A)
  | pair (l r : Opening A H)

variable {A H : Type} (hash : Message A H → H)

def input : Tree A → Message A H
  | .leaf a => .data a
  | .pair l r => .node (hash (input l)) (hash (input r))

def digest : Opening A H → H
  | .hidden d => d
  | .reveal a => hash (.data a)
  | .pair l r => hash (.node (digest l) (digest r))

def originals : Tree A → List (Message A H)
  | .leaf a => [.data a]
  | .pair l r => input hash (.pair l r) :: (originals l ++ originals r)

def supplied : Opening A H → List (Message A H)
  | .hidden _ => []
  | .reveal a => [.data a]
  | .pair l r => .node (digest hash l) (digest hash r) :: (supplied l ++ supplied r)

/-- Only compare the finite messages encountered in this verification.
No global injectivity assumption about a fixed-width hash. -/
def Separate (t : Tree A) (p : Opening A H) : Prop :=
  ∀ m ∈ originals hash t, ∀ n ∈ supplied hash p, hash m = hash n → m = n

def Agrees : Tree A → Opening A H → Prop
  | t, .hidden d => hash (input hash t) = d
  | .leaf a, .reveal b => a = b
  | .pair l r, .pair x y => Agrees l x ∧ Agrees r y
  | _, _ => False

/-- Equality at the root authenticates every revealed payload at its position. -/
theorem root_sound (t : Tree A) (p : Opening A H)
    (sep : Separate hash t p) (eq : hash (input hash t) = digest hash p) :
    Agrees hash t p := by
  induction p generalizing t with
  | hidden d => cases t <;> exact eq
  | reveal a =>
    have h := sep (input hash t) (by cases t <;> simp [originals,input])
      (.data a) (by simp [supplied]) eq
    cases t <;> simp_all only [input,Message.data.injEq,Agrees,reduceCtorEq]
  | pair x y ix iy =>
    have h := sep (input hash t) (by cases t <;> simp [originals,input])
      (.node (digest hash x) (digest hash y)) (by simp [supplied]) eq
    cases t with
    | leaf a => cases h
    | pair l r =>
      obtain ⟨hl,hr⟩ := Message.node.inj h
      constructor
      · apply ix l _ hl
        intro m hm n hn
        exact sep m (by simp [originals,hm]) n (by simp [supplied,hn])
      · apply iy r _ hr
        intro m hm n hn
        exact sep m (by simp [originals,hm]) n (by simp [supplied,hn])

/-- A mask identifies precisely the demanded leaves in an arbitrary binary tree. -/
inductive Mask where
  | leaf (needed : Bool)
  | pair (l r : Mask)

def active : Mask → Bool
  | .leaf b => b
  | .pair l r => active l || active r

def frontier : Mask → Nat
  | .leaf b => if b then 0 else 1
  | .pair l r => if active l || active r then frontier l + frontier r else 1

/-- Cost counts opaque subtree digests only. Unrequested leaves may never
be sent as plaintext. The receiver begins without cached child digests. -/
inductive Cut : Mask → Nat → Prop where
  | data : Cut (.leaf true) 0
  | skip (t) : active t = false → Cut t 1
  | join {l r i j} : Cut l i → Cut r j → Cut (.pair l r) (i+j)

theorem achievable (t : Mask) : Cut t (frontier t) := by
  induction t with
  | leaf b => cases b
              · exact Cut.skip _ rfl
              · exact Cut.data
  | pair l r a b =>
    simp only [frontier]
    split
    · exact Cut.join a b
    · apply Cut.skip
      simp_all [active]

theorem minimum (t : Mask) (n : Nat) (proof : Cut t n) : frontier t ≤ n := by
  induction proof with
  | data => exact Nat.le_refl 0
  | skip t h => cases t <;> simp_all [frontier,active]
  | @join l r i j _ _ il ir =>
    simp only [frontier]
    split
    · exact Nat.add_le_add il ir
    · rename_i h
      have off : active l = false := by simp_all
      have one : frontier l = 1 := by cases l <;> simp_all [frontier,active]
      omega

/-- Including the s selected leaves, the pruned tree has exactly s + f - 1
internal nodes. This counts binary digest combinations, excluding the outer pin. -/
def selected : Mask → Nat
  | .leaf b => if b then 1 else 0
  | .pair l r => selected l + selected r

def joins : Mask → Nat
  | .leaf _ => 0
  | .pair l r => if active l || active r then joins l + joins r + 1 else 0

theorem join_count (t : Mask) :
    joins t + 1 = selected t + frontier t := by
  have empty (x : Mask) (h : active x = false) : selected x = 0 := by
    induction x with
    | leaf b => simp_all [active,selected]
    | pair a b ha hb => simp_all [active,selected]
  induction t with
  | leaf b => cases b <;> rfl
  | pair l r a b =>
    by_cases h : (active l || active r) = true
    · simp [joins,selected,frontier,h]
      omega
    · have e := empty (.pair l r) (by simpa [active] using h)
      simp [joins,frontier,h,e]


open Projection

/-- The issuer buckets by restart and label before any requests are known. -/
def keyed (s : Source) (q : Selection) : List Member :=
  q.keys.flatMap fun k => members s ⟨q.restart, [k]⟩

private theorem regroup (ms : List Member) (unique : (ms.map Member.label).Nodup) :
    (ms.map Member.label).flatMap (fun k => ms.filter (fun x => x.label == k)) = ms := by
  induction ms with
  | nil => rfl
  | cons a xs ih =>
    simp only [List.map_cons, List.nodup_cons] at unique
    have head : xs.filter (fun x => x.label == a.label) = [] := by
      apply List.filter_eq_nil_iff.mpr
      intro x hx he
      exact unique.1 (List.mem_map.mpr ⟨x,hx,beq_iff_eq.mp he⟩)
    have tail : (xs.map Member.label).flatMap (fun k =>
        (a :: xs).filter (fun x => x.label == k)) = xs := by
      refine Eq.trans ?_ (ih unique.2)
      simp only [List.flatMap_def]
      apply congrArg List.flatten
      apply List.map_congr_left
      intro k hk
      have neq : a.label ≠ k := by
        intro e
        exact unique.1 (e.symm ▸ hk)
      simp [neq]
    rw [List.map_cons, List.flatMap_cons, tail]
    simp [head]

/-- A tensor returns all members of one label. Matrix keys are unique and
already in the order of the source scan by the authorization predicate. -/
theorem keyed_eq (s : Source) (q : Selection) (ok : Authorized s q) :
    keyed s q = members s q := by
  have h := ok.2
  split at h
  · obtain ⟨k,hk⟩ := List.length_eq_one_iff.mp h.1
    cases q with
    | mk r ks =>
      change ks = [k] at hk
      subst ks
      simp [keyed]
  · obtain ⟨_,unique,labels⟩ := h
    have group (k : Int) (hk : k ∈ q.keys) :
        members s ⟨q.restart, [k]⟩ = (members s q).filter (fun x => x.label == k) := by
      unfold members
      simp only [List.filter_map, List.filter_filter, Function.comp_def]
      congr 2
      funext p
      by_cases hp : p.1.1 = k <;> simp [hp,hk]
    have same := List.map_congr_left group
    unfold keyed
    rw [List.flatMap_def, same, ← List.flatMap_def, ← labels]
    exact regroup _ (by rwa [labels])

/-- Keyed lookup preserves the entire checked reply for every valid use list. -/
theorem keyed_accepted (s : Source) (qs : List Selection) (ok : Valid s qs) :
    accept s qs ⟨s.identity, s.axis, qs, qs.map (keyed s)⟩ = true := by
  have groups := List.map_congr_left (fun q h => keyed_eq s q (ok.2 q h))
  simp only [accept, Bool.and_eq_true, List.all_eq_true, decide_eq_true_eq, groups]
  exact ⟨ok,True.intro⟩

end Portable.Certification.Bank
```

## Audit the six theorem entry points

`lean/VerifyAxioms.lean`

Register the new declarations in the existing axiom audit so dependencies are checked alongside the earlier portable proofs.

```diff
@@ -1,3 +1,4 @@
+import Portable.Certification.Bank
 import Portable.Certification.Reuse
 import Portable.Certification.Direct
 import Portable.Certification.Energy
@@ -39,6 +40,12 @@ open Lean in
 run_cmd do
   let allowed := #[``propext, ``Classical.choice, ``Quot.sound]
   let claims := #[
+    ``Portable.Certification.Bank.keyed_eq,
+    ``Portable.Certification.Bank.keyed_accepted,
+    ``Portable.Certification.Bank.root_sound,
+    ``Portable.Certification.Bank.achievable,
+    ``Portable.Certification.Bank.minimum,
+    ``Portable.Certification.Bank.join_count,
     ``Portable.Certification.Reuse.reuse_exact,
     ``Portable.Certification.Reuse.reject_changed,
     ``Portable.Certification.Reuse.run_again,
```

## Stress completeness, framing and exact output

`tests/test_portable_bank.py`

These cases change the artifact, requested ordering, group contents, ordinal, formulas, physical columns and proof bytes. A separate bottom-up counter checks every subset for nine keys. The final tests measure actual packets for 19 and 128 keys.

```python
"""Exercise detached complete-group proofs against the production source scan."""

from dataclasses import replace
from typing import cast

import numpy as np
import pytest

from tests import _sharing_cases
from tests._sharing_cases import CHECKER, call, pair, repeated
from tests.test_portable_gram import _bank
from tests.test_portable_projection import USES, _fixture
from viper import _portable_bank as bank
from viper import _portable_gram as gram
from viper import _portable_sharing as cs
from viper import portable as p
from viper._portable_plan import Formula
from viper._portable_projection import BoundPin, Selection, project
from viper.evidence import VerificationError

_setup = _sharing_cases.sharing_environment


@pytest.mark.parametrize("tensor", [True, False])
def test_original_scan(tensor):
    """Preserve every original column, signed zero, subnormal and repeated use."""
    pin, raw = _fixture(CHECKER, tensor=tensor)
    bound = BoundPin(pin, CHECKER)
    qs = (
        (*USES, Selection(restart=0, keys=(13,)))
        if tensor
        else tuple(
            Selection(restart=0, keys=ks) for ks in [(4, 9), (9,), (4, 12), (4, 9)]
        )
    )
    root, give = bank.issue(bound, raw)
    expected = project(bound, raw, qs)
    assert give(qs) == give(tuple(reversed(qs)) * 2)
    assert bank.verify(pin, root, qs, give(qs)).to_bytes() == expected.to_bytes()
    assert bank.verify(pin, root, (), give(())).groups == ()
    if tensor:
        assert [x.column for x in expected.groups[0]] == [0, 2]
    else:
        q = (Selection(restart=0, keys=(9, 4)),)
        with pytest.raises(VerificationError):
            bank.verify(pin, root, q, give(q))


@pytest.mark.parametrize("fault", ["axis", "duplicate", "shape", "nan", "dtype"])
def test_reject_source(fault):
    """Reject malformed archives even when the offending row would stay hidden."""
    pin, raw = _fixture(CHECKER, tensor=fault != "duplicate", fault=fault)
    with pytest.raises(VerificationError, match="VR-MAP"):
        bank.issue(BoundPin(pin, CHECKER), raw)


def test_packet_integrity():
    """Flip every byte in turn, truncate at each boundary and swap authorities."""
    pin, raw = _fixture(CHECKER)
    root, give = bank.issue(BoundPin(pin, CHECKER), raw)
    qs = USES[:1]
    packet = give(qs)
    for i in range(len(packet)):
        for bad in (packet[:i], packet[:i] + bytes([packet[i] ^ 1]) + packet[i + 1 :]):
            with pytest.raises(VerificationError):
                bank.verify(pin, root, qs, bad)
    for bad in [
        packet + b"x",
        cast(bytes, bytearray(packet)),
        give(USES[1:2]),
        give((Selection(restart=0, keys=(13,)),)),
        packet[:16] + (1).to_bytes(8, "little") + packet[24:40] + packet[56:],
    ]:
        with pytest.raises(VerificationError):
            bank.verify(pin, root, qs, bad)
    other = pin.model_copy(update={"attempt": 2})
    foreign, disclose = bank.issue(BoundPin(other, CHECKER), raw)
    assert disclose(qs) == packet and foreign != root
    for identity, anchor in [(other, root), (pin, foreign), (pin, b"")]:
        with pytest.raises(VerificationError):
            bank.verify(identity, anchor, qs, packet)


def test_unknown_keys():
    """Reject nonexistent keys, missing restarts and ambiguous tensor selections."""
    pin, raw = _fixture(CHECKER)
    root, give = bank.issue(BoundPin(pin, CHECKER), raw)
    for r, ks in [
        (9, (13,)),
        (0, (99,)),
        (1, ()),
        (1, (13, 13)),
        (1, (13, 15)),
        (1, (1 << 90,)),
    ]:
        qs = (Selection(restart=r, keys=ks),)
        with pytest.raises(VerificationError):
            give(qs)
        with pytest.raises(VerificationError):
            bank.verify(pin, root, qs, give(USES[:1]))


def _siblings(mask):
    """Collapse only the deepest pairs, then count upwards on a perfect tree."""
    if not any(mask):
        return 1
    shallow = (1 << (len(mask) - 1).bit_length()) - len(mask)
    deep = mask[shallow:]
    total = sum(a != b for a, b in zip(deep[::2], deep[1::2], strict=True))
    mask = mask[:shallow] + [a or b for a, b in zip(deep[::2], deep[1::2], strict=True)]
    while len(mask) > 1:
        total += sum(a != b for a, b in zip(mask[::2], mask[1::2]))
        mask = [any(mask[i : i + 2]) for i in range(0, len(mask), 2)]
    return total


def test_all_subsets():
    """Independently count positions, rows and sibling digests on an uneven tree."""
    source = _bank(np.arange(18).reshape(9, 2), [(0, 1)]).calls[0]
    root, give = bank.issue(source.pin, source.artifact)
    for bits in range(512):
        mask = [bool(bits & 1 << j) for j in range(9)]
        chosen = [j for j in range(9) if mask[j]]
        qs = tuple(Selection(restart=0, keys=(j + 1,)) for j in chosen)
        packet = give(qs)
        size = len(chosen)
        assert len(packet) == (
            8 * size if size == 9 else 8 + size * 24 + 32 * _siblings(mask)
        )
        groups = bank.verify(source.pin.pin, root, qs, packet).groups
        assert [g[0].column for g in groups] == chosen
        assert [g[0].words for g in groups] == [
            tuple(np.array([2 * j, 2 * j + 1], dtype="<f4").view("<u4").tolist())
            for j in chosen
        ]


def _open(r):
    """Derive trusted calls separately from the transport for the test."""
    calls = []
    packets = []
    for c in r.calls:
        root, give = bank.issue(c.pin, c.artifact)
        calls.append(bank.Demand(c.ordinal, c.pin.pin, root, c.fields, c.bindings))
        packets.append(give(tuple(q for _, q in c.bindings)))
    return r.scope, tuple(calls), r.batches, tuple(packets)


def test_fresh_expression():
    """Reuse evidence across a changed formula, never its previous answer."""
    r = repeated()
    scope, calls, batches, packets = _open(r)
    c = calls[0]
    assert cs.evaluate_bank(scope, calls, batches, packets)[0][1] == 40
    assert gram.prepare_bank(scope, calls, batches, packets) is None
    new = Formula(
        name="scaled",
        expression=p.scale(
            p.Rational(numerator=3, denominator=1), c.fields[0].expression
        ),
    )
    result = cs.evaluate_bank(scope, (replace(c, fields=(new,)),), batches, packets)
    assert result[0][0].name == "scaled" and result[0][1] == 120
    for invalid in (
        replace(c, fields=c.fields * 2),
        replace(c, bindings=c.bindings[::-1]),
        replace(c, ordinal=True),
    ):
        with pytest.raises(VerificationError):
            cs.evaluate_bank(scope, (invalid,), batches, packets)


def test_exact_dispatch():
    """Check arbitrary dot order, repeated roots, multiple batches and late failure."""
    x = np.random.default_rng(241717).standard_normal((19, 2000)).astype("<f4")
    for r in [
        _bank(x, [(i, j) for i in range(19) for j in range(i)] + [(0, 1), (0, 1)]),
        pair(),
    ]:
        args = _open(r)
        new, old = gram.prepare_bank(*args), gram.prepare(r)
        assert new is not None and old is not None
        assert new.evaluate() == old.evaluate()
    scope, calls, batches, packets = args
    with pytest.raises(VerificationError, match="VR-MAP"):
        cs.evaluate_bank(
            scope,
            (replace(calls[0], ordinal=-1), calls[1]),
            batches,
            (packets[0], packets[1][:-1]),
        )


def test_dense_packet():
    """Reach raw payload size and reject a duplicate representation or changed bits."""
    x = np.array([[0.0, -0.0], [3.0, 1.0], [-1.0, 1.0]], dtype="<f4")
    c = _bank(x, [(2, 1), (0, 1)]).calls[0]
    root, give = bank.issue(c.pin, c.artifact)
    qs = tuple(q for _, q in c.bindings)
    packet = give(qs)
    assert packet == x.tobytes()
    assert bank.verify(c.pin.pin, root, qs, packet).to_bytes() == c.projection
    framed = len(x).to_bytes(8, "little") + b"".join(
        i.to_bytes(8, "little") + row.tobytes() for i, row in enumerate(x)
    )
    for bad in [
        framed,
        packet[:-1],
        packet + b"x",
        packet[:-1] + bytes([packet[-1] ^ 1]),
    ]:
        with pytest.raises(VerificationError):
            bank.verify(c.pin.pin, root, qs, bad)


def test_scrambled_storage():
    """Retain physical positions when the matrix label permutation is unknown."""
    c = call(
        2,
        [("s", p.dot(p.input("a", ("x", "y")), p.input("b", ("x", "y"))))],
        [("a", (5,)), ("b", (2,))],
        rows=((1, 2), (3, 4)),
        labels=(5, 2),
    )
    root, give = bank.issue(c.pin, c.artifact)
    qs = tuple(q for _, q in c.bindings)
    packet = give(qs)
    assert len(packet) == 40
    assert bank.verify(c.pin.pin, root, qs, packet).to_bytes() == c.projection
    with pytest.raises(VerificationError):
        bank.verify(c.pin.pin, root, qs, packet[-16:])


@pytest.mark.parametrize("n", [19, 128])
def test_minimum_uniform_cost(n):
    """Read each emitted proof size and match the uniform binary tree lower bound."""
    c = _bank(np.arange(2 * n).reshape(n, 2), [(0, 1)]).calls[0]
    root, give = bank.issue(c.pin, c.artifact)
    qs = tuple(Selection(restart=0, keys=(i + 1,)) for i in range(n))

    def hashes(batch):
        packet = give(batch)
        assert bank.verify(c.pin.pin, root, batch, packet).selection == batch
        if len(batch) == n:
            assert len(packet) == 8 * n
            return 0
        count, rem = divmod(len(packet) - 8 - 24 * len(batch), 32)
        assert rem == 0
        return count

    h = (n - 1).bit_length()
    counts = [hashes((q,)) for q in qs]
    assert max(counts) == h and sum(counts) == n * (h + 1) - 2**h
    assert sum(hashes(qs[:k]) for k in range(1, n + 1)) == {19: 37, 128: 448}[n]
```

## Register the suite

`tests/conftest.py`

The bank cases run as artifact integration tests. All baseline test selections are preserved.

```diff
@@ -41,6 +41,7 @@ TIER_BY_MODULE = {
     "test_portable_sharing": "integration",
     "test_portable_planning": "integration",
     "test_portable_gram": "integration",
+    "test_portable_bank": "integration",
     "test_portable_reuse": "integration",
     "test_portable_prepared": "integration",
     "test_portable_scheduling": "integration",
@@ -150,6 +151,7 @@ DOMAIN_BY_MODULE = {
     "test_portable_sharing": "domain_artifacts",
     "test_portable_planning": "domain_artifacts",
     "test_portable_gram": "domain_artifacts",
+    "test_portable_bank": "domain_artifacts",
     "test_portable_reuse": "domain_artifacts",
     "test_portable_prepared": "domain_artifacts",
     "test_portable_scheduling": "domain_artifacts",
```

## Optimize the tree across workloads

The interval recurrence admits arbitrary subset traces. An independent enumeration checks the optimizer for every ordered shape with up to eight leaves. The final comparison reads child ranges recorded by the implementation itself.

```python
"""Exact offline comparison of ordered proof trees. No requests are sampled."""

import json
from functools import cache
from pathlib import Path
from viper import _portable_bank as auth


# A nonnegative integer is a leaf index. Pairs denote ordered branches.
def fixed(i, j):
    if j - i == 1:
        return i
    m = i + (1 << ((j - i - 1).bit_length() - 1))
    return fixed(i, m), fixed(m, j)


def count(tree, mask):
    """Independent top-down proof count. A missing child contributes one."""
    if isinstance(tree, int):
        return int(not (mask >> tree) & 1)
    l, r = tree
    return (
        (count(l, mask) if covered(l, mask) else 1)
        + (count(r, mask) if covered(r, mask) else 1)
        if covered(tree, mask)
        else 1
    )


def covered(tree, mask):
    if isinstance(tree, int):
        return (mask >> tree) & 1
    return covered(tree[0], mask) or covered(tree[1], mask)


def cost(tree, qs):
    return sum(count(tree, q) for q in qs)


def best(n, queries):
    """Minimize total hashes for any nonempty trace of subsets in a fixed key order."""
    # A query contributes a bit to the coverage of every leaf that it reads.
    seen = [sum(1 << i for i, q in enumerate(queries) if q >> j & 1) for j in range(n)]
    dp = {}
    splits = {}
    for i in reversed(range(n)):
        hit = seen[i]
        dp[i, i + 1] = len(queries) - hit.bit_count()
        for j in range(i + 2, n + 1):
            hit |= seen[j - 1]
            empty = len(queries) - hit.bit_count()
            # If this whole interval is absent, both children charged one.
            # Replace those two opaque hashes with a single parent digest.
            dp[i, j], splits[i, j] = min(
                (dp[i, m] + dp[m, j] - empty, m) for m in range(i + 1, j)
            )

    def build(i, j):
        if j - i == 1:
            return i
        m = splits[i, j]
        return build(i, m), build(m, j)

    t = build(0, n)
    assert cost(t, queries) == dp[0, n]
    return dp[0, n], t


@cache
def all_trees(i, j):
    if j - i == 1:
        return (i,)
    return tuple(
        (l, r)
        for m in range(i + 1, j)
        for l in all_trees(i, m)
        for r in all_trees(m, j)
    )


@cache
def frontier(n):
    """Exact Pareto costs for uniform singleton vs uniform nonempty prefix queries."""
    if n == 1:
        return ((0, 0),)
    pairs = set()
    for m in range(1, n):
        for a, b in frontier(m):
            for c, d in frontier(n - m):
                # All n singletons gain one edge. Only the first m prefixes
                # need a hidden right subtree. A full left child costs zero.
                pairs.add((a + c + n, b + d + m))
    out = []
    for x, y in sorted(pairs):
        if not out or y < out[-1][1]:
            out.append((x, y))
    return tuple(out)


def queries(n):
    return [1 << i for i in range(n)], [(1 << i) - 1 for i in range(1, n + 1)]


def solve(n):
    single, prefix = queries(n)
    tree = fixed(0, n)
    old = [cost(tree, single), cost(tree, prefix)]
    a, t = best(n, single)
    b, _ = best(n, prefix)
    c, mixed = best(n, single + prefix)
    h = (n - 1).bit_length()
    assert a == n * (h + 1) - (1 << h) and b == n - 1
    assert max(count(tree, q) for q in single) == h
    assert cost(tree, [(1 << n) - 1]) == 0
    return dict(
        n=n,
        previous=old,
        best_singletons=a,
        best_prefixes=b,
        best_equal_mixture=c,
        optimal_equal_split=[cost(mixed, single), cost(mixed, prefix)],
        worst_singleton=h,
        uniform_tree=t,
        mixed_tree=mixed,
    )


tested = 0
for n in range(1, 9):
    trees = all_trees(0, n)
    single, prefix = queries(n)
    for qs in [
        single,
        prefix,
        single + prefix,
        list(range(1 << n)),
        [0, 1, 1, (1 << n) - 1, ((1 << n) - 1) // 3],
    ]:
        assert best(n, qs)[0] == min(cost(t, qs) for t in trees)
    attainable = {(cost(t, single), cost(t, prefix)) for t in trees}
    assert set(frontier(n)) == {
        (a, b)
        for a, b in attainable
        if not any((x < a and y <= b) or (x <= a and y < b) for x, y in attainable)
    }
    tested += len(trees)
panels = [solve(n) for n in [19, 128]]
pareto = frontier(19)
assert min(a + b for a, b in pareto) == panels[0]["best_equal_mixture"]
for p in panels:
    print({k: v for k, v in p.items() if not k.endswith("tree")})
print("Ordered trees exhaustively checked", tested, "frontier", pareto)
# Record the actual child ranges once for each size.
# The interval frontier predicted from those child ranges is then compared
# with the independent optimizer's exact solution for singleton requests.

for p in panels:
    n = p["n"]
    received = {}
    auth._fold(n, {i: bytes(32) for i in range(n)}, lambda i, j: b"", received)

    def build(i, j):
        if j - i == 1:
            return i
        m = next(
            k for k in range(i + 1, j) if (i, k) in received and (k, j) in received
        )
        return build(i, m), build(m, j)

    t = build(0, n)
    assert t == p["uniform_tree"]
    p["implemented"] = [cost(t, qs) for qs in queries(n)]
    print(n, "actual tree costs", p["implemented"])
assert tuple(panels[0]["implemented"]) == pareto[0]

Path("layouts.json").write_text(
    json.dumps(
        dict(panels=panels, frontier19=pareto, checked_trees=tested),
        separators=(",", ":"),
    )
    + "\n"
)
```
