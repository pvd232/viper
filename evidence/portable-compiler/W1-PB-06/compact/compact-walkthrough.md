# VIPER · W1-PB-06 · Compact expression compilation

The compiler admits one authenticated collection of roles. Every field then refers to those roles by name. The opening request still checks the source, pin, rows, ordered positions and axis. The primary saving comes from omitting repeated declarations of a 2,000-label axis. A second saving comes from scheduling only products the caller needs. Arithmetic and scratch buffers are fresh on each run.

## Use in an authorized worker

```python
from viper import _portable_resident as resident

# The worker obtains these four arguments through its existing admission path.
with resident.compiler(scope, calls, batches, packets) as lower:
    # Each inner tuple describes one call. Here there is one call.
    fields = (resident.Dot("ab", "r0", "r1"),
              resident.Dot("ba", "r1", "r0"),
              resident.Dot("bb", "r1", "r1"))
    program = lower(scope, (fields,))
    # Choose one representation per run. Each of the following runs fresh arithmetic.
    shared = program.shared(scope)       # Integer tuple and one denominator
    exact = program.values(scope)        # Fractions in the same order
    results = program.evaluate(scope)    # Fresh addresses paired with fractions
```

The two symmetric requests share one multiplication within a run. Each retains its original position. A changed request gets a new program inside the same context. A changed authorized bank requires its own context. Typed v1 formulas remain available, including means, differences, scaling, addition and subtraction. The compact spelling refers to the already admitted role, so it cannot supply a replacement axis or different mean membership.

## Arithmetic and scope

For integer rows Z representing X = Z / D, every direct product has denominator D². For a column j, let d be the largest common power-of-two exponent available over all rows, with zero used for an all-zero column. If a reduced column fits the narrow layout, store its values divided by 2^d. Group columns with equal d. For each group with maximum absolute reduced coefficient M, take at most floor((2^63 − 1) / max(1, M²)) columns per block. Each prefix has absolute value bounded by its length times M², so signed accumulation is exact. Multiply the subtotal by 2^(2d) before restoring the next block. Wide columns use their original integers directly. The whole sum satisfies width × peak² < 2^127. Failing this sufficient test selects the existing exact fallback. The 30-bit cutoff selects a packing strategy and imposes no input restriction.

The Lean model proves preservation of field semantics, failure and ordered lists, including reversal, exact scale restoration, and absolute bounds. The Python scheduler, C implementation, memory and authentication boundaries are exercised by tests. Machine code has no end-to-end formal equivalence proof in this preview.

## How to interpret the timings

The synthetic bank contains 19 rows of 2,000 binary32 values with seed 241717. Requests k = 1 through 8 ask for (max(0, i−k), i) for i = 1 through 18. There are 144 ordered answers and 116 distinct unordered products in the union. The bank admission only sees the first 18 requested fields. The 128 new requests use a different seed and include diagonals, repeated products and reversals.

| Median in microseconds per 144 outputs | Apple arm64 | Linux x86-64 |
| --- | ---: | ---: |
| Previous resident implementation, prepared typed declarations, full addresses | 1387.81 | 2862.36 |
| Build compact names, compile eight requests, emit full addresses | 581.41 | 1070.76 |
| Eight reusable plans, full addresses | 275.05 | 443.96 |
| Eight reusable plans, ordered fractions | 196.26 | 312.13 |
| Eight reusable plans, shared scales | 132.15 | 202.49 |
| Eight NumPy binary64 Gram calls | 612.85 | 495.93 |
| 144 scalar NumPy binary64 dot calls | 130.85 | 199.54 |
| One grouped exact plan, shared scale | 84.58 | 132.80 |
| One NumPy binary64 Gram and gather | 77.69 | 63.78 |
| NumPy binary64 views using known lag pattern | 76.37 | 80.48 |
| One NumPy binary32 Gram and gather | 56.38 | 46.42 |
| NumPy binary32 views using known lag pattern | 47.16 | 50.13 |

The shared outputs and NumPy controls use 21 interleaved rounds of 12 executions each. The lag control exploits the synthetic pattern and returns pieces as views and arrays. The grouped case assumes every request is known at once. Numbers in the first four rows are separate medians. The 17.57 ms and 30.01 ms cold cases include worker admission, preparation, fresh compact declarations and addressed execution. They exclude fixture construction, proof issuance and process startup. The benchmark records declaration cost separately. The assessment uses warm numerical input on each side and calls out the difference in output precision. These figures describe these CPUs and this workload.

## Evidence and installation

Run the evidence directory's install.sh with --check to identify the verified baseline or --apply to install on the CPU VM. The installer checks the VM branch and HEAD, manifests, candidate patch and exact source inventory. Both the combined and incremental paths were exercised in separate temporary trees. The native accelerator is built explicitly on installation. The W1-PB-06 source is a guided preview. Independent workers, GPU execution and formal acceptance remain open.

The two machines passed 128 distinct cases apiece. The 106-case regression run contained 20 resident tests. The final shared-output change touched the resident module and compact tests. Both suites ran again on their final bytes. The 86 disjoint tests retain their passing evidence against unchanged code. See before.sha256 and after.sha256 for the exact difference. The additional differential script checks 10,080 products across 360 bank shapes and value ranges. Test logs, NumPy inputs and seeds, raw samples, manifest checks and the current contract mapping are included in the evidence bundle.

## Annotated source

The following sections reproduce the candidate code, including both runtime paths, edge checks, proof declarations and the test harness. The incremental patch is authoritative for the edits. Only changed sections of shared registration files and the preexisting native backend appear here.

### 1. Bind authorized roles and compile field programs

Read the context checks first. Inside the binder, read() assigns one slot per unordered pair. Only direct dots may bypass the scalar evaluator. This keeps zero-scaled or cancelled expressions subject to full validation. Each execution rebuilds output scratch and checks its owner at delivery.

`src/viper/_portable_resident.py`

```python
"""Bind changing v1 fields to private exact rows for one worker authorization."""

import os
from collections.abc import Callable, Generator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import replace
from fractions import Fraction
from math import lcm
from threading import current_thread
from typing import NamedTuple

import numpy as np

from . import _portable_energy as energy
from . import _portable_expression as ex
from . import _portable_gram as gram
from . import _portable_sharing as cs
from ._portable_bank import Demand
from ._portable_plan import Formula
from ._portable_prepared import source_rows
from .evidence import VerificationError


class Dot(NamedTuple):
    """Name two roles already resolved in this call's authenticated vocabulary."""

    name: str
    left: str
    right: str


_Fields = tuple[tuple[Formula | Dot, ...], ...]
_Values = tuple[Fraction, ...]
_Layout = tuple[int, int, str, tuple[str, ...]]
_Work = tuple[_Layout, Callable[[], _Values], Callable[[], tuple[int, ...]] | None]
_Answers = tuple[tuple[cs.Address, Fraction], ...]
_Run = Callable[[cs.Scope, _Fields], _Answers]
_active: ContextVar[object | None] = ContextVar("viper_active_bank", default=None)


class Shared(NamedTuple):
    """Keep every exact numerator in caller order, with one positive denominator."""

    numerators: tuple[int, ...]
    denominator: int


class Program(NamedTuple):
    """Run the same frozen instructions with fresh scratch on each invocation."""

    values: Callable[[cs.Scope], _Values]
    evaluate: Callable[[cs.Scope], _Answers]
    shared: Callable[[cs.Scope], Shared]


_Lower = Callable[[cs.Scope, _Fields], Program]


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
    compact: bool,
) -> Callable[[tuple[Formula | Dot, ...]], _Work]:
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
    schedule = energy.prepare_products(rows) if compact else None
    products = gram.prepare_dots(rows) if schedule is None else None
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

    def bind(fields: tuple[Formula | Dot, ...]) -> _Work:
        """Check new output addresses and lower the field tree before dispatch."""
        if type(fields) is not tuple or not fields:
            raise VerificationError("VR-USE missing fields")
        names: dict[str, None] = {}
        # Local instruction indices refer to THIS evaluation alone.
        pairs: dict[tuple[int, int], int] = {}
        differences: list[tuple[int, int]] = []
        steps: list[tuple[str, int, int, Fraction | None]] = []
        roots = []

        def read(a: int, b: int) -> int:
            # A reversed dot has the same numerator. Keep every output position.
            key = (b, a) if compact and b < a else (a, b)
            k = pairs.setdefault(key, len(pairs))
            steps.append(("read", k, 0, None))
            return len(steps) - 1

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
                    return read(a, b)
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

        for f in fields:
            if (
                (type(f) is not Formula and (not compact or type(f) is not Dot))
                or (
                    type(f) is Formula and vars(f).keys() != Formula.model_fields.keys()
                )
                or type(f.name) is not str
                or not f.name
                or f.name in names
            ):
                raise VerificationError("VR-USE missing or duplicate field")
            names[f.name] = None
            if isinstance(f, Dot):
                if (
                    type(f.left) is not str
                    or type(f.right) is not str
                    or f.left not in slots
                    or f.right not in slots
                ):
                    raise VerificationError("VR-MAP unknown bank role")
                roots.append(read(slots[f.left][0], slots[f.right][0]))
                continue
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

        # Freeze dispatch, indices and field names. No caller models survive.
        edges = tuple(pairs)
        layout = (call, ordinal, batch, tuple(names))
        if schedule is not None:
            compute = schedule(edges)
        else:
            assert products is not None

            def compute() -> tuple[int, ...]:
                return tuple(products(edges))

        direct = len(steps) == len(roots) and all(op == "read" for op, *_ in steps)
        order = (
            tuple(s[1] for s in steps) if direct and len(edges) != len(roots) else ()
        )

        def execute() -> _Values:
            """Allocate new scratch and reconstruct each requested rational exactly."""
            fresh = tuple(Fraction(num, scale) for num in compute())
            if direct:
                return tuple(fresh[i] for i in order) if order else fresh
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
            return tuple(values[i] for i in roots)

        def integers() -> tuple[int, ...]:
            """Use the same gather on integers before any rational allocation."""
            fresh = compute()
            return tuple(fresh[i] for i in order) if order else fresh

        return layout, execute, integers if direct else None

    return bind


@contextmanager
def compiler(
    scope: cs.Scope,
    calls: tuple[Demand, ...],
    batches: tuple[str, ...],
    packets: tuple[bytes, ...],
    *,
    compact: bool = True,
) -> Generator[_Lower, None, None]:
    """Admit the source once. Bind any number of independent field lists."""
    graph = cs.discover_bank(scope, calls, batches, packets)
    saved = replace(scope)
    rows, unit = _rows(graph)
    binders = tuple(
        _compile(graph, i, c.ordinal, batches[i], rows, unit, compact)
        for i, c in enumerate(calls)
    )
    owner, thread, key = os.getpid(), current_thread(), object()
    token = _active.set(key)

    # Authorized scope fields are immutable strings. Identity rejects replacement
    # without calling user-defined equality or walking the model on every read.
    expected = tuple(vars(saved).items())

    def check(current: cs.Scope) -> None:
        if (
            not binders
            or _active.get() is not key
            or current is not scope
            or type(current) is not cs.Scope
            or os.getpid() != owner
            or current_thread() is not thread
            or len(vars(current)) != len(expected)
            or any(vars(current).get(k) is not v for k, v in expected)
        ):
            raise VerificationError("VR-USE foreign or expired bank")

    def lower(current: cs.Scope, fields: _Fields) -> Program:
        """Validate every batch first. Return only after the closing scope check."""
        check(current)
        if type(fields) is not tuple or len(fields) != len(binders):
            raise VerificationError("VR-USE missing or extra call")
        try:
            work = tuple(bind(fs) for bind, fs in zip(binders, fields, strict=True))
        except VerificationError:
            raise
        except (AttributeError, TypeError, ValueError, RecursionError) as exc:
            raise VerificationError("VR-USE malformed field") from exc
        check(current)

        def values(now: cs.Scope) -> _Values:
            """Deliver in the compiled order without constructing address records."""
            check(now)
            answer = (
                work[0][1]()
                if len(work) == 1
                else tuple(v for _, fn, _ in work for v in fn())
            )
            check(now)
            return answer

        def evaluate(now: cs.Scope) -> _Answers:
            """Allocate independent addresses so a recipient cannot mutate the plan."""
            check(now)
            private = replace(saved)
            answer = tuple(
                (cs.Address(private, call, ordinal, batch, j, name), value)
                for (call, ordinal, batch, names), fn, _ in work
                for j, (name, value) in enumerate(zip(names, fn(), strict=True))
            )
            check(now)
            return answer

        streams = tuple(fn for _, _, fn in work if fn is not None)
        denominator = unit * unit

        def shared(now: cs.Scope) -> Shared:
            """Preserve the native scale for direct dots, including multiple calls."""
            check(now)
            if len(streams) == len(work):
                nums = (
                    streams[0]()
                    if len(streams) == 1
                    else tuple(x for fn in streams for x in fn())
                )
                answer = Shared(nums, denominator)
            else:
                # Scale and difference expressions can introduce other denominators.
                exact = values(now)
                common = lcm(*(x.denominator for x in exact))
                answer = Shared(
                    tuple(x.numerator * (common // x.denominator) for x in exact),
                    common,
                )
            check(now)
            return answer

        return Program(values, evaluate, shared)

    try:
        yield lower
    finally:
        binders = ()
        _active.reset(token)


@contextmanager
def session(
    scope: cs.Scope,
    calls: tuple[Demand, ...],
    batches: tuple[str, ...],
    packets: tuple[bytes, ...],
) -> Generator[_Run, None, None]:
    """Keep the original one-shot typed-field interface and dot routing."""
    with compiler(scope, calls, batches, packets, compact=False) as lower:

        def run(current: cs.Scope, fields: _Fields) -> _Answers:
            return lower(current, fields).evaluate(current)

        yield run
```

### 2. Certify and pack the panel

The pointer owners freeze the backing arrays. Index checks occur before conversion to unsigned words. Each call owns a separate signed output buffer.

`src/viper/_portable_energy.py`

```python
_Edges = tuple[tuple[int, int], ...]
_Schedule = Callable[[_Edges], Callable[[], tuple[int, ...]]]


def prepare_products(rows: tuple[tuple[int, ...], ...]) -> _Schedule | None:
    """Prepare an immutable signed panel or defer to arbitrary-width products."""
    lib = _LIB
    if lib is None or sys.byteorder != "little" or not rows or not rows[0]:
        return None
    size, width = len(rows), len(rows[0])
    if max(size, width) >= 1 << 32 or any(len(row) != width for row in rows):
        return None
    # Use Python integers for the certificate, before any narrowing.
    peak = max(abs(int(x)) for row in rows for x in row)
    if peak >= 1 << 63 or width * peak**2 >= 1 << 127:
        return None
    source = np.asarray(rows, dtype=np.int64)
    # The lowest bit present in any row divides the entire column.
    masks = np.bitwise_or.reduce(source, axis=0).tolist()
    shifts = np.asarray([(m & -m).bit_length() - 1 if m else 0 for m in masks])
    reduced = source >> shifts
    peaks = np.max(np.abs(reduced), axis=0)
    narrow = peaks < (1 << 30)
    columns: list[int] = []
    blocks: list[tuple[int, int]] = []
    for d in np.unique(shifts[narrow]):
        group = np.flatnonzero(narrow & (shifts == d))
        # Each subtotal has at most floor((2^63-1)/max^2) terms.
        step = ((1 << 63) - 1) // max(1, int(peaks[group].max()) ** 2)
        start = len(columns)
        columns.extend(group.tolist())
        for end in range(start, len(columns), step):
            blocks.append((min(end + step, len(columns)), 2 * int(d)))
    # All pointer owners survive every invocation, even for an empty panel.
    panel = _ptr(reduced[:, columns].astype(np.int32))
    layout = _ptr(np.asarray(blocks, dtype=np.uint32))
    wide = _ptr(source[:, ~narrow])
    count, packed = len(blocks), len(columns)

    def schedule(edges: _Edges) -> Callable[[], tuple[int, ...]]:
        """Validate the complete index array before the native boundary."""
        if type(edges) is not tuple or any(
            type(pair) is not tuple
            or len(pair) != 2
            or any(type(i) is not int or not 0 <= i < size for i in pair)
            for pair in edges
        ):
            raise VerificationError("VR-USE invalid product indices")
        n = len(edges)
        indices = _ptr(np.asarray(edges, dtype=np.uint32))
        result = ct.c_uint64 * (2 * n)

        def compute() -> tuple[int, ...]:
            """Reconstruct signed integers in edge order using private scratch."""
            out = result()
            lib.products(
                panel, indices, n, packed, out, layout, count, wide, width - packed
            )
            data = bytes(out)
            return tuple(
                int.from_bytes(data[i : i + 16], "little", signed=True)
                for i in range(0, len(data), 16)
            )

        return compute

    return schedule
```

### 3. Accumulate the certified products

The narrow loop multiplies signed 32-bit operands with 64-bit precision. A positive power-of-two multiplier restores each signed subtotal. The final wide sum is emitted as two words.

`src/viper/_portable_energy.c`

```c
/* Accumulate only the requested edges. Each block is certified to fit in
   signed 64 bits. The restored blocks and wide tail together fit in 128.
   Multiply negative subtotals by a positive scale (avoid signed left shift). */
typedef long long I64;
typedef __int128 I128;
_Static_assert(sizeof(int) == 4, "unsupported signed width");

void products(const int *rows, const U32 *pairs, U64 n, U64 width, U64 *out,
              const U32 *blocks, U64 count, const I64 *wide, U64 tail) {
    for (U64 p = 0; p < n; ++p) {
        U32 i = pairs[2*p], j = pairs[2*p+1];
        const int *a = rows + width*i, *b = rows + width*j;
        I128 sum = 0;
        U64 start = 0;
        for (U64 g = 0; g < count; ++g) {
            U64 end = blocks[2*g];
            I64 subtotal = 0;
            for (U64 t = start; t < end; ++t)
                subtotal += (I64)a[t] * b[t];
            sum += (I128)subtotal * ((I128)1 << blocks[2*g+1]);
            start = end;
        }
        for (U64 t = 0; t < tail; ++t)
            sum += (I128)wide[tail*i+t] * wide[tail*j+t];
        emit((U128)sum, out + 2*p);
    }
}
```

### 4. Prove the arithmetic model

The inductive argument covers all supported expression trees. The bound theorem takes the permitted bit count as a parameter and applies to both subtotal and final accumulator widths.

`lean/Portable/Certification/Compact.lean`

```lean
import Portable.Certification.Resident

/-! Compilation over the authorized roles of a single resident call. -/
namespace Portable.Certification.Compact
open Resident Prepared
variable {n : Nat} (u : Rat) (rows : Nat → Option (ZRow n))

/-- An instruction closes over its validated operands. A slot is an earlier action.
This is the functional interpretation of the evaluator's append-only value array. -/
inductive Code where
  | product (left right : Vec)
  | scale (k : Rat) (child : Code)
  | combine (op : Rat → Rat → Rat) (left right : Code)

def lower : Field → Code
  | .dot a b => .product a b
  | .scale k x => .scale k (lower x)
  | .add x y => .combine (· + ·) (lower x) (lower y)
  | .sub x y => .combine (· - ·) (lower x) (lower y)

/-- Emit dependencies before the consumer. Both operands must succeed. -/
def run : Code → Option Rat
  | .product a b => scalar rows (packed u) (.dot a b)
  | .scale k c => do return k * (← run c)
  | .combine op a b => do return op (← run a) (← run b)

theorem correct (f : Field) :
    run u rows (lower f) = scalar (source u rows) exact f := by
  rw [field_eq]
  induction f with
  | dot => rfl
  | scale k x hx => simp only [lower,run,hx,scalar]
  | add x y hx hy | sub x y hx hy => simp only [lower,run,hx,hy,scalar]

theorem ordered (fs : List Field) :
    (fs.map lower).mapM (run u rows) = fs.mapM (scalar (source u rows) exact) := by
  induction fs with
  | nil => rfl
  | cons f fs ih => simp only [List.map_cons,List.mapM_cons,correct,ih]

/-- An unordered dot may be shared even when one operand is missing. -/
theorem reverse (a b : Vec) :
    scalar rows (packed u) (.dot a b) = scalar rows (packed u) (.dot b a) := by
  simp only [scalar]
  cases vector rows a <;> cases vector rows b <;> simp [packed,dotZ,List.map_ofFn,
    Function.comp_def,Int.mul_comm]

/-- Restoring a common power of two after a column block is exact. -/
theorem restore (ps : List (Int × Int)) (d : Nat) :
    dotZ (ps.map fun p => (p.1 * 2^d, p.2 * 2^d)) = dotZ ps * 2^(2*d) := by
  induction ps with
  | nil => simp [dotZ]
  | cons p ps ih =>
    simp only [dotZ,List.map_cons,List.sum_cons] at ih ⊢
    rw [Int.add_mul, ih]
    simp only [Nat.two_mul,Int.pow_add]
    ac_rfl

/-- The same absolute bound covers each prefix and any permutation of a block. -/
theorem bound (ps : List (Int × Int)) (cap : Nat)
    (h : ∀ p ∈ ps, p.1.natAbs * p.2.natAbs ≤ cap) :
    (dotZ ps).natAbs ≤ ps.length * cap := by
  induction ps with
  | nil => simp [dotZ]
  | cons p ps ih =>
    have head := h p (by simp)
    have tail := ih (fun q hq => h q (by simp [hq]))
    rw [List.length_cons,Nat.succ_mul,Nat.add_comm]
    change (p.1 * p.2 + dotZ ps).natAbs ≤ _
    apply Nat.le_trans (Int.natAbs_add_le _ _)
    rw [Int.natAbs_mul]
    exact Nat.add_le_add head tail

theorem safe (ps : List (Int × Int)) (peak width bits : Nat)
    (count : ps.length ≤ width)
    (h : ∀ p ∈ ps, p.1.natAbs ≤ peak ∧ p.2.natAbs ≤ peak)
    (limit : width * (peak*peak) < 2^bits) :
    (dotZ ps).natAbs < 2^bits := by
  apply Nat.lt_of_le_of_lt _ limit
  exact Nat.le_trans (bound ps _ (fun p hp => Nat.mul_le_mul (h p hp).1 (h p hp).2))
    (Nat.mul_le_mul_right _ count)

end Portable.Certification.Compact
```

### 5. Adversarial and equivalence tests

These cases attempt forged slots and stale execution, exercise reversed and repeated outputs, and compare direct and composite results to independent evaluation.

`tests/test_portable_compact.py`

```python
"""Check compilation against exact Python operands and the authorized evaluator."""

from dataclasses import replace
from fractions import Fraction
from random import Random
from typing import Any, cast

import numpy as np
import pytest

from tests import _sharing_cases
from tests._sharing_cases import AX, pair, repeated
from tests.test_portable_bank import _open
from tests.test_portable_gram import _bank
from viper import _portable_energy as energy
from viper import _portable_resident as resident
from viper import _portable_sharing as cs
from viper import portable as p
from viper._portable_plan import Formula
from viper.evidence import VerificationError

_setup = _sharing_cases.sharing_environment
Dot = resident.Dot


def test_frozen_program(monkeypatch):
    """Validate once, preserve duplicates, and recompute on every invocation."""
    x = np.array([[1, -2, 4], [-4, 3, -1]], dtype="<f4")
    args = _open(_bank(x, [(0, 1)]))
    s = args[0]
    seen = []

    def watch(rows):
        def bind(edges):
            assert edges == ((0, 1), (1, 1))

            def compute():
                seen.append(edges)
                return tuple(
                    sum(a * b for a, b in zip(rows[i], rows[j], strict=True))
                    for i, j in edges
                )

            return compute

        return bind

    monkeypatch.setattr(energy, "prepare_products", watch)
    f = args[1][0].fields[0].model_copy(deep=True)
    fields = ((f, Dot("reverse", "r1", "r0"), Dot("self", "r1", "r1")),)
    with resident.compiler(*args) as lower:
        plan = lower(s, fields)
        old = f.name
        object.__setattr__(f, "name", "changed")
        assert isinstance(f.expression, cs.ex.Dot)
        object.__setattr__(f.expression.left, "role", "foreign")
        with pytest.raises(VerificationError):
            lower(s, fields)
        assert seen == []
        got = plan.evaluate(s)
        assert tuple(a.name for a, _ in got) == (old, "reverse", "self")
        object.__setattr__(got[0][0], "name", "forged")
        object.__setattr__(got[0][0].scope, "owner", "other")
        assert plan.evaluate(s)[0][0].name == old
        assert plan.values(s) == (-14, -14, 26)
        with pytest.raises(VerificationError):
            plan.evaluate(replace(s))
        with resident.compiler(*args), pytest.raises(VerificationError):
            plan.values(s)
    with pytest.raises(VerificationError):
        plan.values(s)
    with pytest.raises(VerificationError):
        lower(s, fields)
    assert len(seen) == 3


@pytest.mark.parametrize("native", [True, False])
def test_composite_and_mean(monkeypatch, native):
    """Compare mixed typed instructions and compact roles, including a zero scale."""
    if not native:
        monkeypatch.setattr(energy, "_LIB", None)
    s, calls, bs, packets = _open(repeated())
    a, b = p.mean("g", AX, (0, 1)), p.input("u", AX)
    d = p.vsub(a, b)
    expr = p.scale(
        p.Rational(numerator=-7, denominator=3),
        p.add(p.dot(d, d), p.sub(p.dot(a, b), p.dot(b, b))),
    )
    f = Formula(name="composite", expression=expr)
    typed = (f, Formula(name="other", expression=p.dot(b, a)))
    ref = cs.evaluate_bank(s, (replace(calls[0], fields=typed),), bs, packets)
    with resident.compiler(s, calls, bs, packets) as lower:
        program = lower(s, ((f, Dot("other", "u", "g")),))
        assert program.evaluate(s) == ref
        assert program.values(s) == tuple(v for _, v in ref)
        bad = p.scale(
            p.Rational(numerator=0, denominator=1), p.dot(p.input("x", AX), b)
        )
        with pytest.raises(VerificationError):
            lower(s, ((Formula(name="hidden", expression=bad),),))


@pytest.mark.parametrize(
    "bad",
    [
        Dot("", "g", "u"),
        Dot("q", "u", "foreign"),
        Dot("q", "u", cast(Any, True)),
        ("q", "g", "u"),
        Dot("q", cast(Any, 1), "g"),
    ],
)
def test_reject(bad):
    """Reject forged roles, empty names, plain tuples and duplicate declarations."""
    args = _open(repeated())
    with resident.compiler(*args) as lower:
        with pytest.raises(VerificationError):
            lower(args[0], ((bad,),))
        with pytest.raises(VerificationError):
            lower(args[0], ((Dot("q", "u", "u"), Dot("q", "g", "g")),))


def test_calls_and_integrity():
    """Keep two ordinal spaces separate and reject a damaged second proof."""
    s, calls, bs, packets = _open(pair())
    with resident.compiler(s, calls, bs, packets) as lower:
        fs = tuple(c.fields for c in calls)
        expected = cs.evaluate_bank(s, calls, bs, packets)
        assert lower(s, fs).evaluate(s) == expected
        with pytest.raises(VerificationError):
            lower(s, (fs[0], (Dot("q", "missing", "u"),)))
    with (
        pytest.raises(VerificationError),
        resident.compiler(s, calls, bs, (packets[0], packets[1][:-1])),
    ):
        pytest.fail("bad proof admitted")


@pytest.mark.parametrize("bits", [0, 12, 29, 30, 39, 55, 62, 63, 180])
def test_native_boundaries(bits):
    """Exercise mixed columns, large shifts, block splits and both overflow limits."""
    rng = Random(872)
    rows = tuple(
        tuple(
            (rng.randrange(-(1 << bits), 1 << bits) if bits else 0)
            if j % 3
            else (-1) ** i << min(bits, 62)
            for j in range(137)
        )
        for i in range(4)
    )
    prepare = energy.prepare_products(rows)
    if bits >= 62 or energy._LIB is None:
        assert prepare is None
        return
    assert prepare is not None
    pairs = tuple((i, j) for i in range(4) for j in range(4))
    expected = tuple(
        sum(x * y for x, y in zip(rows[i], rows[j], strict=True)) for i, j in pairs
    )
    compute = prepare(pairs)
    assert compute() == compute() == expected
    assert prepare(())() == ()
    for bad in [((-1, 0),), ((0, 4),), ((False, 0),), ((0,),), ((0, 1 << 32),)]:
        with pytest.raises(VerificationError):
            prepare(cast(Any, bad))


def test_extremes():
    """Handle subnormals and large exponents without losing a low-order bit."""
    x = np.asarray([[2**-149, 2**127, 0], [-(2**127), 2**-149, 1]], dtype="<f4")
    args = _open(_bank(x, [(0, 1), (0, 0), (1, 1)]))
    with resident.compiler(*args) as lower:
        assert lower(args[0], (args[1][0].fields,)).evaluate(
            args[0]
        ) == cs.evaluate_bank(*args)


def test_signed_limit():
    """Seven large terms fit. An eighth would reach the signed limit exactly."""
    z = 1 << 62
    assert energy.prepare_products(((z,) * 8,)) is None
    if energy._LIB is not None:
        prep = energy.prepare_products(((z,) * 7, (-z,) * 7, (0,) * 7))
        assert prep is not None
        assert prep(((0, 1), (0, 0), (2, 0)))() == (-7 * z * z, 7 * z * z, 0)


@pytest.mark.parametrize("native", [True, False])
def test_shared(native, monkeypatch):
    """Check integer output order, signs, means and general rational coefficients."""
    if not native:
        monkeypatch.setattr(energy, "_LIB", None)
    x = np.array([[0.125, -0.25], [-3, 1.5], [0, 0]], dtype="<f4")
    a, b = p.mean("g", AX, (0, 1)), p.input("u", AX)
    expr = p.scale(p.Rational(numerator=2, denominator=7), p.dot(a, b))
    mixed = ((Formula(name="scaled", expression=expr), Dot("u", "u", "u")),)
    for r, extra in [
        (_bank(x, [(1, 0), (2, 1), (0, 1), (0, 0)]), []),
        (pair(), []),
        (repeated(), [mixed]),
    ]:
        args = _open(r)
        s = args[0]
        fields = tuple(c.fields for c in args[1])
        with resident.compiler(*args) as lower:
            for ask in [fields, *extra]:
                program = lower(s, ask)
                nums, den = program.shared(s)
                assert den > 0 and tuple(
                    Fraction(n, den) for n in nums
                ) == program.values(s)
                assert program.shared(s) == (nums, den)
        with pytest.raises(VerificationError):
            program.shared(s)
```

### Registration · tests/conftest.py

These changes connect the test inventory, axiom auditor and native ABI to the new entry points.

`tests/conftest.py`

```diff
diff --git a/tests/conftest.py b/tests/conftest.py
index 1676ac32af6ebcdb3f7a26167197226871916bb6..7573513ddd35f887e02708be689c03047d0daa44 100644
--- a/tests/conftest.py
+++ b/tests/conftest.py
@@ -43,6 +43,7 @@ TIER_BY_MODULE = {
     "test_portable_gram": "integration",
     "test_portable_bank": "integration",
     "test_portable_resident": "integration",
+    "test_portable_compact": "integration",
     "test_portable_reuse": "integration",
     "test_portable_prepared": "integration",
     "test_portable_scheduling": "integration",
@@ -154,6 +155,7 @@ DOMAIN_BY_MODULE = {
     "test_portable_gram": "domain_artifacts",
     "test_portable_bank": "domain_artifacts",
     "test_portable_resident": "domain_artifacts",
+    "test_portable_compact": "domain_artifacts",
     "test_portable_reuse": "domain_artifacts",
     "test_portable_prepared": "domain_artifacts",
     "test_portable_scheduling": "domain_artifacts",
```

### Registration · lean/VerifyAxioms.lean

These changes connect the test inventory, axiom auditor and native ABI to the new entry points.

`lean/VerifyAxioms.lean`

```diff
diff --git a/lean/VerifyAxioms.lean b/lean/VerifyAxioms.lean
index feb4586752104c9efca4654e512e1181c95a257b..1d0e02933dacca71b39068dcdf98874b1beb6207 100644
--- a/lean/VerifyAxioms.lean
+++ b/lean/VerifyAxioms.lean
@@ -1,3 +1,4 @@
+import Portable.Certification.Compact
 import Portable.Certification.Resident
 import Portable.Certification.Bank
 import Portable.Certification.Reuse
@@ -41,6 +42,12 @@ open Lean in
 run_cmd do
   let allowed := #[``propext, ``Classical.choice, ``Quot.sound]
   let claims := #[
+    ``Portable.Certification.Compact.correct,
+    ``Portable.Certification.Compact.ordered,
+    ``Portable.Certification.Compact.reverse,
+    ``Portable.Certification.Compact.restore,
+    ``Portable.Certification.Compact.bound,
+    ``Portable.Certification.Compact.safe,
     ``Portable.Certification.Resident.decode,
     ``Portable.Certification.Resident.magnitude,
     ``Portable.Certification.Resident.product_eq,
```

### Registration · src/viper/_portable_energy.py

These changes connect the test inventory, axiom auditor and native ABI to the new entry points.

`src/viper/_portable_energy.py`

```diff
diff --git a/src/viper/_portable_energy.py b/src/viper/_portable_energy.py
index 62272d711cb18334e68cebe5e4c46e063de207f0..09a700ab43dde74848ab9167d04175160a48c528 100644
--- a/src/viper/_portable_energy.py
+++ b/src/viper/_portable_energy.py
@@ -87,6 +87,8 @@ def _load() -> ct.CDLL | None:
     lib.prefix32.restype = None
     lib.pack32.argtypes = [ptr, size, size, word, ptr, ptr, ptr]
     lib.pack32.restype = None
+    lib.products.argtypes = [ptr, ptr, size, size, ptr, ptr, size, ptr, size]
+    lib.products.restype = None
     return lib
```

### 6. Additional randomized checks

The seed fixes all signed operands. The Python integer oracle covers very wide inputs, fallback, zero width, and transitions at 128 and 256.

`differential.py`

```python
"""Differential checks for the signed product path in an isolated checkout."""

import json
import hashlib
from random import Random

from viper import _portable_energy as energy
from viper import _portable_gram as gram

rng = Random(987901)
assert energy._LIB is not None
h = hashlib.sha256()
native = fallback = count = 0

# Include empty layouts, vector tails and widths straddling 128 and 256.
for width in (0, 1, 2, 7, 8, 15, 23, 64, 127, 128, 129, 255, 256, 257, 2000):
    for bits in (0, 3, 28, 29, 30, 31, 35, 41, 53, 58, 62, 141):
        for factor in (False, True):
            # Cancel shared low bits independently in every column.
            shifts = [
                rng.randrange(min(bits, 28) + 1) if factor else 0 for _ in range(width)
            ]
            bank = tuple(
                tuple(
                    rng.randint(-((1 << (bits - d)) - 1), (1 << (bits - d)) - 1) << d
                    for d in shifts
                )
                for _ in range(5)
            )
            edges = tuple((i, j) for i in range(5) for j in range(5)) + (
                (1, 3),
                (3, 1),
                (1, 3),
            )
            want = tuple(
                sum(a * b for a, b in zip(bank[i], bank[j], strict=True))
                for i, j in edges
            )
            bind = energy.prepare_products(bank)
            if bind is None:
                fallback += 1
                out = tuple(gram.prepare_dots(bank)(edges))
            else:
                native += 1
                run = bind(edges)
                out = run()
                assert run() == out
            assert out == want, (width, bits, factor)
            count += len(edges)
            h.update(str(out).encode())
print(
    json.dumps(
        dict(native=native, fallback=fallback, products=count, sha256=h.hexdigest())
    )
)
```

### 7. Independent timing controls

Run baseline.json against the previous resident source and candidate.json against the new source. Each measurement checks the original output order. The interleaved section reduces timing bias by shuffling the control order.

`measure.py`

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


from viper import _portable_resident as resident, _portable_energy as energy

args = (bank.scope, (tasks[0],), bank.batches, (packet,))
s = bank.scope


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


if sys.argv[1] == "baseline.json":
    with resident.session(*args) as run:

        def hot():
            return tuple(v for fs in fields for _, v in run(s, (fs,)))

        times["resident"] = sample(hot, 11, expected, 4)
        times["resident_group"] = sample(
            lambda: tuple(v for _, v in run(s, (c.fields,))), 11, expected, 4
        )
        times["rebuild"] = sample(
            lambda: tuple(v for fs in rebuild() for _, v in run(s, (fs,))), 5, expected
        )
    finish()
    sys.exit(0)

assert energy._LIB is not None


def compact():
    return tuple(
        tuple(
            resident.Dot(f.name, f"r{i}", f"r{j}")
            for f, (i, j) in zip(fs, es, strict=True)
        )
        for fs, es in zip(fields, edges, strict=True)
    )


asks = compact()
all_fields = tuple(f for group in asks for f in group)


def cold():
    with resident.compiler(*args) as lower:
        return tuple(v for fs in compact() for _, v in lower(s, (fs,)).evaluate(s))


times["cold"] = sample(cold, 7, expected)
with resident.compiler(*args) as lower:

    def compile_all():
        return tuple(lower(s, (fs,)) for fs in asks)

    plans = compile_all()
    grouped = lower(s, (all_fields,))

    def typed():
        return tuple(v for fs in fields for _, v in lower(s, (fs,)).evaluate(s))

    def addresses():
        return tuple(v for plan in plans for _, v in plan.evaluate(s))

    def replay():
        return tuple(v for plan in plans for v in plan.values(s))

    def changing():
        return tuple(v for fs in compact() for _, v in lower(s, (fs,)).evaluate(s))

    def dynamic():
        return tuple(v for fs in compact() for v in lower(s, (fs,)).values(s))

    assert addresses() == replay() == typed() == changing() == dynamic() == expected
    assert [(a.field, a.name) for a, _ in grouped.evaluate(s)] == list(
        enumerate(f.name for f in c.fields)
    )
    times["compile"] = sample(compile_all, 15, None, 10)
    for name, fn in [
        ("typed", typed),
        ("changed", changing),
        ("new_values", dynamic),
        ("addressed", addresses),
        ("ordered", replay),
        ("grouped", lambda: grouped.values(s)),
        ("grouped_addr", lambda: tuple(v for _, v in grouped.evaluate(s))),
    ]:
        times[name] = sample(fn, 15, expected, 10)

    def separate_shared():
        return tuple(plan.shared(s) for plan in plans)

    def grouped_shared():
        return grouped.shared(s)

    def recover(blocks):
        return tuple(Fraction(a, b.denominator) for b in blocks for a in b.numerators)

    saved = separate_shared()
    block = grouped_shared()
    assert recover(saved) == recover([block]) == expected
    assert block.denominator == scale**2
    times["shared"] = sample(separate_shared, 15, saved, 15)
    times["shared_group"] = sample(grouped_shared, 15, block, 15)

    # Benchmark 128 unrelated requests with names, diagonals and reversals.
    queries = np.random.default_rng(727).integers(0, 19, size=(128, 18, 2)).tolist()
    oracle = [
        [
            Fraction(sum(a * b for a, b in zip(z[i], z[j], strict=True)), scale**2)
            for j in range(19)
        ]
        for i in range(19)
    ]
    latency = []
    values = []
    for q in queries:
        t = clock()
        fs = tuple(
            resident.Dot(f"q{i}", f"r{a}", f"r{b}") for i, (a, b) in enumerate(q)
        )
        got = lower(s, (fs,)).evaluate(s)
        latency.append(clock() - t)
        assert [v for _, v in got] == [oracle[i][j] for i, j in q]
        assert [a.name for a, _ in got] == [f"q{i}" for i in range(len(q))]
        values.extend(v for _, v in got)
    report.update(ordered=digest(tuple(values)), distinct=len(queries), latency=latency)
    print(
        "128 new sets median / p95 us",
        median(latency) / 1000,
        sorted(latency)[121] / 1000,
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


# Exploit this synthetic query pattern as a stronger NumPy control.
# A prefix uses row 0, and the other edges are views at lag k.
def lags(rows):
    return tuple(
        (rows[1:k] @ rows[0], np.vecdot(rows[:-k], rows[k:])) for k in range(1, 9)
    )


assert np.allclose(
    np.concatenate([a for pair in lags(xx) for a in pair]),
    n64(),
    rtol=1e-10,
    atol=1e-10,
)
assert np.array_equal(np.concatenate(eight64()), n64())
for k, fn in [
    ("numpy64", n64),
    ("numpy32", n32),
    ("numpy_eight", eight64),
    ("scalar64", scalar64),
    ("lags64", lambda: lags(xx)),
    ("lags32", lambda: lags(x)),
]:
    times[k] = sample(fn, 9, None, 25)
# Interleave the strongest numerical alternatives to reduce frequency bias.
# Every call, including the exact path, produces fresh results.
with resident.compiler(*args) as lower:
    grouped = lower(s, (all_fields,))
    plans = tuple(lower(s, (fs,)) for fs in asks)
    funcs = {
        "shared_group": grouped_shared,
        "shared": separate_shared,
        "numpy64": n64,
        "numpy32": n32,
        "lags64": lambda: lags(xx),
        "lags32": lambda: lags(x),
        "scalar64": scalar64,
        "numpy_eight": eight64,
    }
    rng = np.random.default_rng(1729)
    rounds = {key: [] for key in funcs}
    for r in range(21):
        for key in rng.permutation(list(funcs)):
            oracle_value = (
                block if key == "shared_group" else saved if key == "shared" else None
            )
            rounds[key].extend(sample(funcs[key], 1, oracle_value, 12))
    report["interleaved"] = rounds
    print(
        "Interleaved medians us",
        {k: round(median(v) / 1000, 2) for k, v in rounds.items()},
    )
report["unequal_exact"] = sum(
    Fraction(float(a)) != b for a, b in zip(n64(), expected, strict=True)
)
report["unequal_rounded"] = sum(
    float(a) != float(b) for a, b in zip(n64(), expected, strict=True)
)
finish()
```
