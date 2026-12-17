# W1-PB-06 · Annotated implementation

The complete [candidate patch](pb06-resident.patch) changes seven files. This walkthrough includes every new file in full and every edited hunk in the existing files. A final section gives the benchmark code. Read the [measurement notes](README.md) for the scope of the claims.

## Validate repeated typed leaves once

`src/viper/_portable_sharing.py`

Within a single call, the validated input or mean object, type, complete layout and individual field references must match the retained record. Missing or changed values go through full typed validation. The existing occurrence walk still visits every path and checks the axis against that call’s projection.

```diff
@@ -295,18 +295,57 @@ def _uses(
             )
             for j, (role, selection) in enumerate(c.bindings)
         }
+        known: dict[int, tuple[object, type, dict[str, object]]] = {}
         for j, f in enumerate(c.fields):
-            try:
-                checked = Formula.model_validate(_data(f), strict=True)
-            except (ValueError, TypeError) as exc:
-                raise VerificationError("VR-USE invalid typed field") from exc
-            if not same(checked, f):
-                raise VerificationError("VR-USE noncanonical field")
+            validate_formula(f, known)
             address = Address(scope, i, c.ordinal, batches[i], j, f.name)
             uses.extend(_field_uses(f.expression, address, p.axis, sources))
     return tuple(uses)


+def validate_formula(
+    f: Formula, known: dict[int, tuple[object, type, dict[str, object]]] | None = None
+) -> None:
+    """Require a strict typed v1 expression, including the original record layout."""
+    # Keep checked immutable leaves only during this pass. A changed field,
+    # different layout, missing record or new leaf requires the full validator.
+    x = getattr(f, "expression", None)
+    direct = (
+        known is not None
+        and type(f) is Formula
+        and type(f.name) is str
+        and bool(f.name)
+        and type(x) is ex.Dot
+        and type(getattr(x, "op", None)) is str
+        and x.op == "dot"
+        and vars(f).keys() == Formula.model_fields.keys()
+        and vars(x).keys() == ex.Dot.model_fields.keys()
+        and type(x.left) in (ex.Input, ex.Mean)
+        and type(x.right) in (ex.Input, ex.Mean)
+    )
+    if direct and known is not None and isinstance(x, ex.Dot):
+        for leaf in (x.left, x.right):
+            cached = known.get(id(leaf))
+            if cached is None or cached[0] is not leaf or cached[1] is not type(leaf):
+                break
+            state = cached[2]
+            if vars(leaf).keys() != state.keys() or any(
+                getattr(leaf, k) is not v for k, v in state.items()
+            ):
+                break
+        else:
+            return
+    try:
+        checked = Formula.model_validate(_data(f), strict=True)
+    except (ValueError, TypeError) as exc:
+        raise VerificationError("VR-USE invalid typed field") from exc
+    if not same(checked, f):
+        raise VerificationError("VR-USE noncanonical field")
+    if direct and known is not None and isinstance(x, ex.Dot):
+        for leaf in (x.left, x.right):
+            known[id(leaf)] = (leaf, type(leaf), vars(leaf).copy())
+
+
 def _field_uses(
     expression: Expr,
     field: Address,
```

## Separate immutable operands from requested edges

`src/viper/_portable_gram.py`

The existing exact plane builder still determines admissibility. The new binder prices each request using its participating rows and distinct edges. Compacting the rows preserves a plane’s norm bound. The radix shifts add twice for a dot product. Only operand planes survive between requests. The integer route handles coefficients outside the native representation.

```diff
@@ -487,10 +487,29 @@ def _fixed(
         return None, None, _Kernel(scalar, linear or (lambda: sum(scalar())))

     z, k, bound = packed
-    # Immutable bytes contain operands only. Every call allocates fresh results.
-    x = np.frombuffer(z.astype(np.float64).tobytes(), dtype=np.float64).reshape(z.shape)
+    x = _immutable(z)
+    linear = _pair_total(rows, complete, summary, x, k, bound)
+    return k, bound, _planes(size, pairs, x, k, bound, linear)
+
+
+def _immutable(z: _Integers) -> NDArray[np.float64]:
+    """Back each exact plane with bytes which cannot be made writable."""
+    return np.frombuffer(z.astype(np.float64).tobytes(), dtype=np.float64).reshape(
+        z.shape
+    )
+
+
+def _planes(
+    size: int,
+    pairs: _Pairs,
+    x: NDArray[np.float64],
+    k: int,
+    bound: int,
+    linear: Callable[[], int] | None = None,
+) -> _Kernel:
+    """Bind a fresh request to a validated matrix of digit planes."""
     # Flat gather indices preserve order, repetitions, reversals and diagonals.
-    width = len(z)
+    width = len(x)
     base = np.array([i * width + j for i, j in pairs], dtype=np.intp)
     if width > 2 * size:
         # Multiply all digit planes once, then gather only requested positions.
@@ -507,8 +526,7 @@ def _fixed(
             for group in zip(*values, strict=True):
                 yield sum(v << s for v, (_, s) in zip(group, terms, strict=True))

-        linear = _pair_total(rows, complete, summary, x, k, bound)
-        return k, bound, _Kernel(many_stream, linear or (lambda: sum(many_stream())))
+        return _Kernel(many_stream, linear or (lambda: sum(many_stream())))

     offsets = (0, size, size * width, size * (width + 1)) if k else (0,)
     take = base + np.array(offsets, dtype=np.intp)[:, None]
@@ -540,8 +558,7 @@ def _fixed(
         a, b, c, d = sums
         return (a << (2 * k)) + ((b + c) << k) + d

-    linear = _pair_total(rows, complete, summary, x, k, bound)
-    return k, bound, _Kernel(stream, linear or total)
+    return _Kernel(stream, linear or total)


 def _match(request: cs.Request) -> cs.Graph | None:
@@ -633,3 +650,56 @@ def prepare_mean(request: cs.Request, *, uses: int = 1) -> energy.PairMean | Non
                 return selected
     # No second authentication. Preserve the same graph, roots and full evaluator.
     return energy.PairMean("panel", (), _full(graph, Prices()).mean)
+
+
+def prepare_dots(
+    rows: _Rows, prices: Prices = Prices()
+) -> Callable[[_Pairs], Iterator[int]]:
+    """Compile immutable operand planes once. Gather fresh ordered products per call."""
+    size = len(rows)
+    width = len(rows[0])
+    peak = max((abs(x) for row in rows for x in row), default=0)
+    z = np.asarray(rows, dtype=np.int64) if width and peak < 1 << 62 else None
+    # Reuse the exact admissibility checks and adaptive decompositions. Only
+    # numeric input planes survive. No previous Gram product is retained.
+    options = []
+    for _, groups in _layouts(z):
+        blocks = tuple(
+            Block(a.shape[1], e, k, len(planes) // size, bound, False)
+            for e, a, (planes, k, bound) in groups
+        )
+        packed = tuple(
+            (e, _immutable(planes), k, bound) for e, _, (planes, k, bound) in groups
+        )
+        options.append((blocks, packed))
+
+    def compute(pairs: _Pairs) -> Iterator[int]:
+        """Select the layout for this demand and work only on participating rows."""
+        if not pairs:
+            return iter(())
+        order = tuple(dict.fromkeys(i for edge in pairs for i in edge))
+        n = len(order)
+        _, selected = min(
+            options, key=lambda option: _cost(option[0], n, width, len(pairs), prices)
+        )
+        if not selected:
+            return _fixed(rows, pairs, False, None, None)[2].stream()
+
+        # A submatrix retains the original norm bound and exact radix.
+        local = {old: i for i, old in enumerate(order)}
+        edges = pairs if n == size else tuple((local[i], local[j]) for i, j in pairs)
+        parts = []
+        for removed, x, k, bound in selected:
+            if n != size:
+                pick = [i + base for base in range(0, len(x), size) for i in order]
+                x = x[pick]
+            kernel = _planes(n, edges, x, k, bound)
+            parts.append((2 * removed, kernel.stream()))
+        if len(parts) == 1 and not parts[0][0]:
+            return parts[0][1]
+        return (
+            sum(v << s for v, (s, _) in zip(values, parts, strict=True))
+            for values in zip(*(it for _, it in parts), strict=True)
+        )
+
+    return compute
```

## Open a worker-local session

`src/viper/_portable_resident.py`

Read _rows first. It uses the binary32 significand and exponent directly. If a nonzero row needs a shift wider than 38 bits, the original arbitrary-width conversion handles the entire bank. Multi-member means also use that implementation. _compile binds names to exact row indices. Each invocation builds ordered addresses, local dot slots, vector differences and scalar operations. Each session checks the execution scope before binding, before computing and before returning.

```python
"""Bind changing v1 fields to private exact rows for one worker authorization."""

import os
from collections.abc import Callable, Generator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import replace
from fractions import Fraction
from threading import current_thread

import numpy as np

from . import _portable_expression as ex
from . import _portable_gram as gram
from . import _portable_sharing as cs
from ._portable_bank import Demand
from ._portable_plan import Formula
from ._portable_prepared import source_rows
from .evidence import VerificationError

_Fields = tuple[tuple[Formula, ...], ...]
_Answers = tuple[tuple[cs.Address, Fraction], ...]
_Run = Callable[[cs.Scope, _Fields], _Answers]
_active: ContextVar[object | None] = ContextVar("viper_active_bank", default=None)


def _rows(graph: cs.Graph) -> tuple[dict[int, tuple[int, ...]], int]:
    """Decode singleton rows together or use arbitrary-width arithmetic."""
    members = {i: n.op.source.members for i, n in enumerate(graph.nodes) if n.op.source}
    if (
        any(len(group) != 1 for group in members.values())
        or len({len(g[0].words) for g in members.values()}) != 1
    ):
        return source_rows(graph)
    # Source admission already checked the original finite binary32 words.
    words = np.asarray([group[0].words for group in members.values()], dtype=np.uint32)
    exp = ((words >> 23) & 255).astype(np.int64)
    m = (words & 0x7FFFFF).astype(np.int64)
    m[exp != 0] += 1 << 23
    np.maximum(exp, 1, out=exp)
    exp[m == 0] = 150
    # A nonzero value equals ±m * 2^(exp-150). Choose the finest needed
    # unit, clamped to one so the denominator stays integral.
    start = int(exp.min(initial=150))
    shift = 150 - start
    exp[m == 0] = start
    if int(exp.max(initial=start)) - start > 38:
        return source_rows(graph)
    z = m << (exp - start)
    # The gcd with a power of two depends only on the lowest occupied bit.
    mask = int(np.bitwise_or.reduce(z, axis=None, initial=0)) | (1 << shift)
    cancel = (mask & -mask).bit_length() - 1
    z >>= cancel
    z[words >> 31 != 0] *= -1
    return {i: tuple(row) for i, row in zip(members, z.tolist(), strict=True)}, 1 << (
        shift - cancel
    )


def _compile(
    graph: cs.Graph,
    call: int,
    ordinal: int,
    batch: str,
    numerators: dict[int, tuple[int, ...]],
    unit: int,
) -> Callable[[cs.Scope, tuple[Formula, ...]], Callable[[], _Answers]]:
    """Fix authorized roles and original row positions. Retain no numerical output."""
    indices: dict[int, int] = {}
    slots: dict[str, tuple[int, str, tuple[int, ...]]] = {}
    axis: tuple[str, ...] = ()
    for use, node in zip(graph.uses, graph.links, strict=True):
        if use.address.call == call and use.role is not None:
            axis = use.op.axis or ()
            slots[use.role] = (
                indices.setdefault(node, len(indices)),
                use.op.tag,
                use.op.positions,
            )
    rows = tuple(numerators[node] for node in indices)
    products = gram.prepare_dots(rows)
    scale = unit * unit
    # At most one immutable, fully checked axis per role. Retaining the tuple
    # protects the identity comparison against object ID recycling.
    axes: dict[str, tuple[str, ...]] = {}

    def leaf(x: ex.VectorExpr) -> int:
        """Check every role, including uses under a zero scale or a cancellation."""
        if type(x) is ex.Input:
            name, kind, positions = x.role, "input", (0,)
        elif type(x) is ex.Mean:
            name, kind, positions = x.collection_name, "mean", x.expected_positions
        else:
            raise VerificationError("VR-USE expected a bound input or mean")
        if type(name) is not str or name not in slots:
            raise VerificationError("VR-MAP unknown bank role")
        index, tag, expected = slots[name]
        if (
            vars(x).keys() != type(x).model_fields.keys()
            or type(x.op) is not str
            or x.op != kind
            or kind != tag
            or (kind == "mean" and not cs.same(positions, expected))
        ):
            raise VerificationError("VR-MAP changed role declaration")
        labels = x.axis
        if axes.get(name) is not labels or labels is None:
            # Check the full type boundary once, then use native tuple equality.
            if (
                type(labels) is not tuple
                or len(labels) != len(axis)
                or any(type(label) is not str for label in labels)
                or labels != axis
            ):
                raise VerificationError("VR-USE changed axis")
            axes[name] = labels
        return index

    def bind(scope: cs.Scope, fields: tuple[Formula, ...]) -> Callable[[], _Answers]:
        """Check new output addresses and lower the field tree before dispatch."""
        if type(fields) is not tuple or not fields:
            raise VerificationError("VR-USE missing fields")
        names: set[str] = set()
        addresses = []
        # Local instruction indices refer to THIS evaluation alone.
        pairs: dict[tuple[int, int], int] = {}
        differences: list[tuple[int, int]] = []
        steps: list[tuple[str, int, int, Fraction | None]] = []
        roots = []

        def vector(v: ex.VectorExpr) -> int:
            if not isinstance(v, ex.VectorSub):
                return leaf(v)
            a, b = vector(v.left), vector(v.right)
            differences.append((a, b))
            return len(rows) + len(differences) - 1

        def scalar(s: ex.ScalarExpr) -> int:
            if isinstance(s, ex.Dot):
                a, b = vector(s.left), vector(s.right)
                if a < len(rows) and b < len(rows):
                    # Repeated dot uses receive the same local slot.
                    k = pairs.setdefault((a, b), len(pairs))
                    steps.append(("read", k, 0, None))
                else:
                    steps.append(("dot", a, b, None))
            elif isinstance(s, ex.Scale):
                k = scalar(s.operand)
                steps.append(
                    ("scale", k, 0, Fraction(s.factor.numerator, s.factor.denominator))
                )
            else:
                i, j = scalar(s.left), scalar(s.right)
                steps.append((s.op, i, j, None))
            return len(steps) - 1

        for j, f in enumerate(fields):
            if (
                type(f) is not Formula
                or vars(f).keys() != Formula.model_fields.keys()
                or type(f.name) is not str
                or not f.name
                or f.name in names
            ):
                raise VerificationError("VR-USE missing or duplicate field")
            names.add(f.name)
            addresses.append(cs.Address(scope, call, ordinal, batch, j, f.name))
            x = f.expression
            # The direct dot grammar has only two already typed leaf positions.
            # Composite fields retain the full recursive schema and depth checks.
            if (
                type(x) is ex.Dot
                and type(x.left) in (ex.Input, ex.Mean)
                and type(x.right) in (ex.Input, ex.Mean)
            ):
                if (
                    vars(x).keys() != ex.Dot.model_fields.keys()
                    or type(x.op) is not str
                    or x.op != "dot"
                ):
                    raise VerificationError("VR-USE invalid dot")
            else:
                cs.validate_formula(f)
            roots.append(scalar(x))

        def execute() -> _Answers:
            """Allocate new scratch and reconstruct each requested rational exactly."""
            fresh = tuple(Fraction(num, scale) for num in products(tuple(pairs)))
            vectors = list(rows) if differences else []
            for a, b in differences:
                vectors.append(
                    tuple(x - y for x, y in zip(vectors[a], vectors[b], strict=True))
                )
            values: list[Fraction] = []
            for op, a, b, k in steps:
                if op == "read":
                    value = fresh[a]
                elif op == "dot":
                    value = Fraction(
                        sum(x * y for x, y in zip(vectors[a], vectors[b], strict=True)),
                        scale,
                    )
                elif op == "scale" and k is not None:
                    value = k * values[a]
                elif op == "add":
                    value = values[a] + values[b]
                elif op == "sub":
                    value = values[a] - values[b]
                else:
                    raise VerificationError("VR-USE invalid scalar instruction")
                values.append(value)
            return tuple((a, values[i]) for a, i in zip(addresses, roots, strict=True))

        return execute

    return bind


@contextmanager
def session(
    scope: cs.Scope,
    calls: tuple[Demand, ...],
    batches: tuple[str, ...],
    packets: tuple[bytes, ...],
) -> Generator[_Run, None, None]:
    """Authorize one vocabulary. Each request supplies new fields for each call."""
    graph = cs.discover_bank(scope, calls, batches, packets)
    saved = replace(scope)
    rows, unit = _rows(graph)
    binders = tuple(
        _compile(graph, i, c.ordinal, batches[i], rows, unit)
        for i, c in enumerate(calls)
    )
    owner, thread, key = os.getpid(), current_thread(), object()
    token = _active.set(key)

    def check(current: cs.Scope) -> None:
        if (
            not binders
            or _active.get() is not key
            or current is not scope
            or type(current) is not cs.Scope
            or os.getpid() != owner
            or current_thread() is not thread
            or vars(current).keys() != vars(saved).keys()
            or not cs.same(current, saved)
        ):
            raise VerificationError("VR-USE foreign or expired bank")

    def run(current: cs.Scope, fields: _Fields) -> _Answers:
        """Validate every batch first. Return only after the closing scope check."""
        check(current)
        if type(fields) is not tuple or len(fields) != len(binders):
            raise VerificationError("VR-USE missing or extra call")
        try:
            private = replace(saved)
            work = [bind(private, fs) for bind, fs in zip(binders, fields, strict=True)]
        except VerificationError:
            raise
        except (AttributeError, TypeError, ValueError, RecursionError) as exc:
            raise VerificationError("VR-USE malformed field") from exc
        check(current)
        answer = tuple(item for compute in work for item in compute())
        check(current)
        return answer

    try:
        yield run
    finally:
        binders = ()
        _active.reset(token)
```

## Prove the arithmetic for changing fields

`lean/Portable/Certification/Resident.lean`

The two integer lemmas cover a selected shift and power-of-two cancellation under their explicit premises. The vector, product and scalar lemmas prove the homomorphism from integer rows with unit u to rational coordinates. A missing role stays missing. The final statements cover ordered batches and reindexing.

```lean
import Portable.Certification.Direct
import Portable.Certification.Bank

/-! Arithmetic after a worker has resolved its authorized inputs and means.
The same private integer bank can serve any sequence of new fields. -/
namespace Portable.Certification.Resident

open Prepared

/-- Removing the shared exponent and then a common power of two
preserves every original signed unit, even for subnormals. -/
theorem decode (w base cancel : Nat) (v : Int)
    (span : base ≤ (w / 2^23) % 256 - 1 ∨
      ((w / 2^23) % 256 = 0 ∧ w % 2^23 = 0))
    (divides : directUnits w base = v * (2:Int)^cancel) :
    units32 w = v * (2:Int)^(cancel+base) := by
  rw [direct_units w base span, divides, Int.mul_assoc, Int.pow_add]

/-- The vectorized decoder uses at most 24 significand bits plus 38 shifts. -/
theorem magnitude (m d : Nat) (mantissa : m < 2^24) (shift : d ≤ 38) :
    m * 2^d < 2^62 := by
  have h : 2^d ≤ 2^38 := Nat.pow_le_pow_right (by decide) shift
  exact Nat.lt_of_le_of_lt (Nat.mul_le_mul_left m h) (by omega)

variable {n : Nat}
abbrev ZRow (n : Nat) := Fin n → Int
abbrev QRow (n : Nat) := Fin n → Rat

def unpack (u : Rat) (a : ZRow n) : QRow n := fun i => (a i : Rat) * u

/-- Leaves include both checked singletons and complete checked means. -/
inductive Vec where
  | role (r : Nat)
  | sub (x y : Vec)

inductive Field where
  | dot (x y : Vec)
  | scale (k : Rat) (x : Field)
  | add (x y : Field)
  | sub (x y : Field)

def vector {A : Type} [Sub A] (lookup : Nat → Option (Fin n → A)) :
    Vec → Option (Fin n → A)
  | .role r => lookup r
  | .sub a b => do
      let x ← vector lookup a
      let y ← vector lookup b
      return fun i => x i - y i

def scalar {A : Type} [Sub A] (lookup : Nat → Option (Fin n → A))
    (product : (Fin n → A) → (Fin n → A) → Rat) : Field → Option Rat
  | .dot a b => do return product (← vector lookup a) (← vector lookup b)
  | .scale k x => do return k * (← scalar lookup product x)
  | .add x y => do return (← scalar lookup product x) + (← scalar lookup product y)
  | .sub x y => do return (← scalar lookup product x) - (← scalar lookup product y)

def exact (a b : QRow n) : Rat := (List.ofFn fun i => a i * b i).sum
def packed (u : Rat) (a b : ZRow n) : Rat :=
  (dotZ (List.ofFn fun i => (a i,b i)) : Rat) * (u*u)

theorem product_eq (u : Rat) (a b : ZRow n) :
    exact (unpack u a) (unpack u b) = packed u a b := by
  unfold packed
  rw [← restore_scale]
  simp [exact,unpack,List.map_ofFn,Function.comp_def]

variable (u : Rat) (rows : Nat → Option (ZRow n))

def source (i : Nat) := (rows i).map (unpack u)

theorem vector_eq (v : Vec) :
    vector (source u rows) v = (vector rows v).map (unpack u) := by
  induction v with
  | role => rfl
  | sub a b ia ib =>
    simp only [vector,ia,ib]
    cases vector rows a <;> cases vector rows b <;> simp [unpack]
    funext i
    simp only [unpack, Rat.intCast_sub]
    grind

/-- A change of formula needs no hypothesis about a previous answer.
A missing role still fails under cancellation or a zero multiplier. -/
theorem field_eq (f : Field) :
    scalar (source u rows) exact f = scalar rows (packed u) f := by
  induction f with
  | dot a b =>
    simp only [scalar,vector_eq]
    cases vector rows a <;> cases vector rows b <;> simp [product_eq]
  | scale k x ix => simp only [scalar,ix]
  | add x y ix iy | sub x y ix iy => simp only [scalar,ix,iy]

/-- Check every field in order and reject the whole list if any field fails. -/
theorem batch_eq (fs : List Field) :
    fs.mapM (scalar (source u rows) exact) = fs.mapM (scalar rows (packed u)) := by
  rw [show scalar (source u rows) exact = scalar rows (packed u) from funext (field_eq u rows)]

/-- Remapping an arbitrary subset into a compact panel preserves dot positions,
including repeated, reversed and diagonal pairs. -/
theorem gather {α β : Type} (bank : α → ZRow n) (localRows : β → ZRow n)
    (index : β → α) (bound : ∀ j, localRows j = bank (index j))
    (pairs : List (β × β)) :
    pairs.map (fun p => packed u (localRows p.1) (localRows p.2)) =
    pairs.map (fun p => packed u (bank (index p.1)) (bank (index p.2))) := by
  simp only [bound]

end Portable.Certification.Resident
```

## Audit the proof dependencies

`lean/VerifyAxioms.lean`

The existing Lean audit now checks every new public theorem.

```diff
@@ -1,3 +1,4 @@
+import Portable.Certification.Resident
 import Portable.Certification.Bank
 import Portable.Certification.Reuse
 import Portable.Certification.Direct
@@ -40,6 +41,13 @@ open Lean in
 run_cmd do
   let allowed := #[``propext, ``Classical.choice, ``Quot.sound]
   let claims := #[
+    ``Portable.Certification.Resident.decode,
+    ``Portable.Certification.Resident.magnitude,
+    ``Portable.Certification.Resident.product_eq,
+    ``Portable.Certification.Resident.vector_eq,
+    ``Portable.Certification.Resident.field_eq,
+    ``Portable.Certification.Resident.batch_eq,
+    ``Portable.Certification.Resident.gather,
     ``Portable.Certification.Bank.keyed_eq,
     ``Portable.Certification.Bank.keyed_accepted,
     ``Portable.Certification.Bank.root_sound,
```

## Exercise both fast execution and rejection

`tests/test_portable_resident.py`

The tests count physical opening, preparation and product calls. They check changes of expression, role, scope and worker, failure before dispatch, subnormal values, very wide rows, sparse requests and repeated or reversed edges.

```python
"""Check exact field changes, isolation and source reuse inside a resident worker."""

from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import replace
from random import Random

import numpy as np
import pytest

from tests import _sharing_cases
from tests._sharing_cases import AX, pair, repeated
from tests.test_portable_bank import _open
from tests.test_portable_gram import _bank
from viper import _portable_bank as auth
from viper import _portable_gram as gram
from viper import _portable_resident as resident
from viper import _portable_sharing as cs
from viper import portable as p
from viper._portable_plan import Formula
from viper._portable_prepared import source_rows
from viper.evidence import VerificationError

_setup = _sharing_cases.sharing_environment


def _fields(calls):
    return tuple(c.fields for c in calls)


def test_change_fields(monkeypatch):
    """Count source checks and require new products even for repeated requests."""
    x = np.arange(20, dtype="<f4").reshape(5, 4)
    r = _bank(x, [(0, 1), (2, 3), (4, 0)])
    args = _open(r)
    history = []
    verify, bind = auth.verify, gram.prepare_dots

    def opened(*args):
        history.append("open")
        return verify(*args)

    def prepare(rows):
        history.append("prepare")
        calc = bind(rows)

        def execute(edges):
            history.append(edges)
            return calc(edges)

        return execute

    monkeypatch.setattr(auth, "verify", opened)
    monkeypatch.setattr(gram, "prepare_dots", prepare)
    axis = tuple(f"x{i}" for i in range(4))
    a, b = p.input("r4", axis), p.input("r1", axis)
    ask = (
        (
            Formula(name="rev", expression=p.dot(a, b)),
            Formula(name="self", expression=p.dot(b, b)),
            Formula(name="again", expression=p.dot(a, b)),
        ),
    )
    with resident.session(*args) as run:
        for _ in range(2):
            got = run(r.scope, ask)
            assert tuple(a.name for a, _ in got) == ("rev", "self", "again")
            assert tuple(v for _, v in got) == (
                int(x[4] @ x[1]),
                int(x[1] @ x[1]),
                int(x[4] @ x[1]),
            )
    assert history == ["open", "prepare", ((4, 1), (1, 1)), ((4, 1), (1, 1))]


def test_composite():
    """Rebind a mean in new nested formulas and compare the exact reference."""
    scope, calls, batches, packets = _open(repeated())
    c = calls[0]
    a, b = p.mean("g", AX, (0, 1)), p.input("u", AX)
    d = p.vsub(a, b)
    base = p.dot(d, d)
    value = p.scale(
        p.Rational(numerator=-7, denominator=3),
        p.add(base, p.sub(p.dot(a, b), p.dot(b, b))),
    )
    changed = (Formula(name="new", expression=value),)
    with resident.session(scope, calls, batches, packets) as run:
        assert run(scope, _fields(calls))[0][1] == 40
        expected = cs.evaluate_bank(
            scope, (replace(c, fields=changed),), batches, packets
        )
        assert run(scope, (changed,)) == expected and expected[0][1] == -98
        bad = p.scale(
            p.Rational(numerator=0, denominator=1), p.dot(p.input("foreign", AX), b)
        )
        with pytest.raises(VerificationError, match="VR-MAP"):
            run(scope, ((Formula(name="hidden", expression=bad),),))


@pytest.mark.parametrize(
    "case",
    ["missing", "duplicate", "axis", "role", "op", "layout", "positions", "order"],
)
def test_fail_before_dispatch(case, monkeypatch):
    """A bad second batch must prevent even the first multiplication."""
    r = pair()
    s, cs0, bs, packets = _open(r)
    reference = cs.evaluate_bank(s, cs0, bs, packets)
    called = []
    prepare = gram.prepare_dots

    def watch(rows):
        f = prepare(rows)

        def compute(pairs):
            called.append(pairs)
            return f(pairs)

        return compute

    monkeypatch.setattr(gram, "prepare_dots", watch)
    with resident.session(s, cs0, bs, packets) as run:
        fields = _fields(cs0)
        assert run(s, fields) == reference
        called.clear()
        first, second = fields
        f = second[0].model_copy(deep=True)
        x = f.expression
        assert isinstance(x, cs.ex.Dot)
        bad = (first, (f,))
        if case == "missing":
            bad = (first, ())
        elif case == "duplicate":
            bad = (first, (f, f))
        elif case == "axis":
            object.__setattr__(x.left, "axis", AX[::-1])
        elif case == "role":
            object.__setattr__(x.right, "role", "u")
        elif case == "op":
            object.__setattr__(x, "op", "sub")
        elif case == "layout":
            object.__setattr__(x.right, "extra", 3)
        elif case == "positions":
            object.__setattr__(x.left, "expected_positions", (False, 1))
        else:
            bad = fields[::-1]
        with pytest.raises(VerificationError):
            run(s, bad)
        assert called == []


def test_worker_lifetime(monkeypatch):
    """Disallow another execution, inherited contexts, other threads and stale calls."""
    r = repeated()
    args = _open(r)
    fields = _fields(args[1])
    with resident.session(*args) as run:
        saved = copy_context()
        with pytest.raises(VerificationError):
            run(replace(r.scope), fields)
        with ThreadPoolExecutor(1) as pool, pytest.raises(VerificationError):
            pool.submit(saved.run, run, r.scope, fields).result()
        with monkeypatch.context() as m:
            m.setattr(resident.os, "getpid", lambda: -1)
            with pytest.raises(VerificationError):
                run(r.scope, fields)
        with resident.session(*args) as inner:
            with pytest.raises(VerificationError):
                run(r.scope, fields)
            assert inner(r.scope, fields)[0][1] == 40
        original = r.scope.owner
        try:
            object.__setattr__(r.scope, "owner", "foreign")
            with pytest.raises(VerificationError):
                run(r.scope, fields)
        finally:
            object.__setattr__(r.scope, "owner", original)
    with pytest.raises(VerificationError):
        saved.run(run, r.scope, fields)


def test_scope_at_delivery(monkeypatch):
    """Changing authorization during arithmetic cannot release an answer."""
    r = pair()
    s = replace(r.scope)
    args = _open(replace(r, scope=s))
    make = gram.prepare_dots

    def changed(rows):
        execute = make(rows)

        def compute(pairs):
            object.__setattr__(s, "execution", "other")
            return execute(pairs)

        return compute

    monkeypatch.setattr(gram, "prepare_dots", changed)
    with (
        resident.session(*args) as run,
        pytest.raises(VerificationError, match="foreign"),
    ):
        run(s, _fields(args[1]))


def test_source_rejection():
    """Check proof integrity before opening a resident context."""
    scope, calls, batches, packets = _open(pair())
    with (
        pytest.raises(VerificationError, match="VR-MAP"),
        resident.session(scope, calls, batches, (packets[0], packets[1][:-1])),
    ):
        pytest.fail("invalid source admitted")


@pytest.mark.parametrize("case", ["zero", "edge", "fallback", "subnormal", "random"])
def test_integer_units(case):
    """Compare zero, exponent boundaries and wide values to the exact decoder."""
    x = np.array([[0.0, -0.0], [-0.0, 0.0]], dtype="<f4")
    if case == "edge":
        x[:] = [[1, 2**38], [-3, 0]]
    elif case == "fallback":
        x[:] = [[1, 2**39], [2**-149, -(2**127)]]
    elif case == "subnormal":
        x[:] = [[2**-149, -3 * 2**-149], [2**-126, 0]]
    elif case == "random":
        x = np.random.default_rng(1345).standard_normal((2, 2000)).astype("<f4")
    args = _open(_bank(x, [(1, 0), (0, 0), (1, 1)]))
    g = cs.discover_bank(*args)
    assert resident._rows(g) == source_rows(g)
    ready = gram.prepare_bank(*args)
    assert ready is not None
    with resident.session(*args) as run:
        assert run(args[0], _fields(args[1])) == ready.evaluate()


def test_random_subsets():
    """Price and gather sparse, repeated and full requests at different widths."""
    rng = Random(1567)
    for width in [0, 1, 7, 129]:
        for bits in [6, 38, 55, 63, 145]:
            rows = tuple(
                tuple(rng.randrange(-(1 << bits), 1 << bits) for _ in range(width))
                for _ in range(8)
            )
            kernel = gram.prepare_dots(rows)
            for count in [0, 1, 6, 8]:
                pairs = tuple(
                    (j, i) for i in range(count) for j in range(count) if j <= i
                )
                assert tuple(kernel(pairs)) == tuple(
                    sum(x * y for x, y in zip(rows[i], rows[j], strict=True))
                    for i, j in pairs
                )


def test_leaf_replacement():
    """Changing an admitted leaf invalidates the short validation path."""
    a, b = p.input("x", AX), p.input("y", AX)
    f = Formula(name="d", expression=p.dot(a, b))
    known = {}
    cs.validate_formula(f, known)
    cs.validate_formula(f, known)
    object.__setattr__(a, "axis", (1, 2))
    with pytest.raises(VerificationError):
        cs.validate_formula(f, known)
```

## Register the new suite

`tests/conftest.py`

The bank and its resident evaluator belong to the same integration tier and artifact domain.

```diff
@@ -42,6 +42,7 @@ TIER_BY_MODULE = {
     "test_portable_planning": "integration",
     "test_portable_gram": "integration",
     "test_portable_bank": "integration",
+    "test_portable_resident": "integration",
     "test_portable_reuse": "integration",
     "test_portable_prepared": "integration",
     "test_portable_scheduling": "integration",
@@ -152,6 +153,7 @@ DOMAIN_BY_MODULE = {
     "test_portable_planning": "domain_artifacts",
     "test_portable_gram": "domain_artifacts",
     "test_portable_bank": "domain_artifacts",
+    "test_portable_resident": "domain_artifacts",
     "test_portable_reuse": "domain_artifacts",
     "test_portable_prepared": "domain_artifacts",
     "test_portable_scheduling": "domain_artifacts",
```

## Reproduce the numerical comparisons

The script opens the session with the first 18 outputs. The other seven batches change the edges. The extra 128 requests use previously unseen field lists and include diagonals and repeats. The oracle uses exact integer products and Python fractions.

```python
"""Compare changing v1 expressions on the same authorized binary32 source."""

import json, sys, platform, hashlib
from statistics import median
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
from time import perf_counter_ns as clock
import numpy as np
from tests.test_portable_gram import _bank
from viper import _portable_bank as auth, _portable_gram as gram
from viper import portable as p
from viper._portable_plan import Formula

x = np.random.default_rng(241717).standard_normal((19, 2000)).astype("f4")
# Each round connects every new vertex to an earlier one. The selectors,
# archive, checker and first-use order stay fixed, while the edges change.
edges = [[(max(0, i - k), i) for i in range(1, len(x))] for k in range(1, 9)]
bank = _bank(x, [edge for group in edges for edge in group])
c = bank.calls[0]
width = len(edges[0])
requests = [
    replace(bank, calls=(replace(c, fields=c.fields[j * width : (j + 1) * width]),))
    for j in range(8)
]
scale = max(float(v).as_integer_ratio()[1] for v in x.flat)
z = [[int(float(v) * scale) for v in row] for row in x]
expected = tuple(
    Fraction(sum(a * b for a, b in zip(z[i], z[j], strict=True)), scale**2)
    for group in edges
    for i, j in group
)
assert (
    len(set(tuple(expected[i : i + width]) for i in range(0, len(expected), width)))
    == 8
)


# Issuance and the archive fixture are identical for both versions.
root, give = auth.issue(c.pin, c.artifact)
packet = give(tuple(q for _, q in c.bindings))


def demand(f):
    return auth.Demand(c.ordinal, c.pin.pin, root, f, c.bindings)


fields = tuple(r.calls[0].fields for r in requests)
tasks = tuple(demand(fs) for fs in fields)
union = demand(c.fields)


def open_one(task):
    return gram.prepare_bank(bank.scope, (task,), bank.batches, (packet,))


def separate():
    return tuple(v for t in tasks for _, v in open_one(t).evaluate())


def combined():
    return tuple(v for _, v in open_one(union).evaluate())


def sample(fn, count, oracle=None, inner=1):
    times = []
    for _ in range(count):
        t = clock()
        for _ in range(inner):
            y = fn()
        times.append(round((clock() - t) / inner))
        if oracle is not None:
            assert y == oracle
    return times


def digest(y):
    return hashlib.sha256(str(y).encode()).hexdigest()


times = {}
report = dict(
    digest=digest(expected),
    answers=len(expected),
    machine=platform.machine(),
    python=platform.python_version(),
    numpy=np.__version__,
    ns=times,
)


def finish():
    print(
        "Median ms",
        {k: round(median(v) / 1e6, 6) for k, v in times.items()},
        flush=True,
    )
    Path(sys.argv[1]).write_text(json.dumps(report, separators=(",", ":")) + "\n")


times["eight"] = sample(separate, 5, expected)
times["grouped"] = sample(combined, 5, expected)
if sys.argv[1] == "baseline.json":
    finish()
    sys.exit(0)

from viper import _portable_resident as resident


def admission():
    # The opening request knows only the first 18 outputs. Every row is used.
    return resident.session(bank.scope, (tasks[0],), bank.batches, (packet,))


def first():
    with admission() as run:
        return tuple(v for _, v in run(bank.scope, (fields[0],)))


def fresh():
    with admission() as run:
        return tuple(v for fs in fields for _, v in run(bank.scope, (fs,)))


def together():
    with admission() as run:
        return tuple(v for _, v in run(bank.scope, (c.fields,)))


times["first_fresh"] = sample(
    lambda: tuple(v for _, v in open_one(tasks[0]).evaluate()), 7, expected[:18]
)
times["first_session"] = sample(first, 7, expected[:18])
times["eight_session"] = sample(fresh, 7, expected)
times["grouped_session"] = sample(together, 7, expected)
plan = open_one(union)


def numeric():
    return tuple(v for _, v in plan.evaluate())


times["numeric"] = sample(numeric, 9, expected, 20)


# Use different input objects to distinguish genuinely new declarations.
def rebuild():
    axis = c.pin.pin.axis
    return tuple(
        tuple(
            Formula(
                name=f.name,
                expression=p.dot(p.input(f"r{i}", axis), p.input(f"r{j}", axis)),
            )
            for (i, j), f in zip(es, fs, strict=True)
        )
        for es, fs in zip(edges, fields, strict=True)
    )


with admission() as run:

    def hot():
        return tuple(v for fs in fields for _, v in run(bank.scope, (fs,)))

    def grouped_hot():
        return tuple(v for _, v in run(bank.scope, (c.fields,)))

    def independent():
        return tuple(v for fs in rebuild() for _, v in run(bank.scope, (fs,)))

    assert hot() == expected
    times["eight_hot"] = sample(hot, 11, expected, 3)
    times["grouped_hot"] = sample(grouped_hot, 11, expected, 4)
    times["rebuilt"] = sample(independent, 5, expected)
    assert hot() == expected
    # New formula and new edge order on every call, reusing typed input records.
    pool = {}
    for fs in fields:
        for f in fs:
            for operand in (f.expression.left, f.expression.right):
                pool[operand.role] = operand
    rng = np.random.default_rng(727)
    queries = rng.integers(0, 19, size=(128, 18, 2)).tolist()
    lists = [
        tuple(
            Formula(name=f"q{i}", expression=p.dot(pool[f"r{a}"], pool[f"r{b}"]))
            for i, (a, b) in enumerate(q)
        )
        for q in queries
    ]
    # Build the reference outside the timing loop and check each order.
    oracle = [
        [
            Fraction(sum(a * b for a, b in zip(z[i], z[j], strict=True)), scale**2)
            for j in range(19)
        ]
        for i in range(19)
    ]
    latency = []
    values = []
    for fs, q in zip(lists, queries, strict=True):
        t = clock()
        got = run(bank.scope, (fs,))
        latency.append(clock() - t)
        assert [v for _, v in got] == [oracle[i][j] for i, j in q]
        assert [a.name for a, _ in got] == [f.name for f in fs]
        values.extend(v for _, v in got)
    report.update(ordered=digest(tuple(values)), distinct=len(lists), latency=latency)
    print(
        "128 new sets median / p95 us",
        median(latency) / 1e3,
        sorted(latency)[121] / 1e3,
        flush=True,
    )

xx = x.astype("f8")
ix = np.asarray([edge for group in edges for edge in group], dtype=np.intp).T.copy()
groups = [np.asarray(es, dtype=np.intp).T.copy() for es in edges]


def n64():
    return (xx @ xx.T)[ix[0], ix[1]]


def n32():
    return (x @ x.T)[ix[0], ix[1]]


def eight64():
    return tuple((xx @ xx.T)[i, j] for i, j in groups)


def scalar64():
    return [np.dot(xx[i], xx[j]) for es in edges for i, j in es]


assert np.array_equal(np.concatenate(eight64()), n64())
for k, fn in [
    ("numpy64", n64),
    ("numpy32", n32),
    ("numpy_eight", eight64),
    ("scalar64", scalar64),
]:
    times[k] = sample(fn, 9, None, 25)
report["unequal_exact"] = sum(
    Fraction(float(a)) != b for a, b in zip(n64(), expected, strict=True)
)
report["unequal_rounded"] = sum(
    float(a) != float(b) for a, b in zip(n64(), expected, strict=True)
)
finish()
```
