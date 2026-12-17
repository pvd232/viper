"""Bind changing v1 fields to private exact rows for one worker authorization."""

import os
import sys
from collections.abc import Callable, Generator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import replace
from fractions import Fraction
from math import lcm
from threading import current_thread
from typing import NamedTuple

import numpy as np

from . import _packed_diagnostics as packed
from . import _portable_energy as energy
from . import _portable_expression as ex
from . import _portable_gram as gram
from . import _portable_radix as radix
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
_Work = tuple[
    _Layout,
    Callable[[], _Values],
    Callable[[], tuple[int, ...]] | None,
    Callable[[], radix.Batch | None] | None,
    tuple[int, ...],
]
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
    project: Callable[..., Callable[[cs.Scope], tuple[int, np.ndarray]]]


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
        known: cs.CheckedLeaves = {}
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
                cs.validate_formula(f, known)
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

        def panel() -> radix.Batch | None:
            """Only a bound linear consumer needs a native packed panel."""
            lanes = min(
                32, (os.cpu_count() or 1) * (2 if sys.platform == "darwin" else 1)
            )
            return radix.prepared_panel(rows, edges, scale, lanes)

        return (
            layout,
            execute,
            integers if direct else None,
            panel if direct else None,
            order,
        )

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
                else tuple(v for _, fn, *_ in work for v in fn())
            )
            check(now)
            return answer

        def evaluate(now: cs.Scope) -> _Answers:
            """Allocate independent addresses so a recipient cannot mutate the plan."""
            check(now)
            private = replace(saved)
            answer = tuple(
                (cs.Address(private, call, ordinal, batch, j, name), value)
                for (call, ordinal, batch, names), fn, *_ in work
                for j, (name, value) in enumerate(zip(names, fn(), strict=True))
            )
            check(now)
            return answer

        streams = tuple(fn for _, _, fn, *_ in work if fn is not None)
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

        def project(now: cs.Scope, lib, indices, coefficients, divisor):
            """Bind a rational linear output map without exposing the private panel."""
            check(now)
            from_panel = work[0][3] if len(work) == 1 else None
            batch = from_panel() if from_panel else None
            if batch is not None:
                # Map ordered logical outputs to their physical dot slots.
                order = work[0][4]
                if order:
                    if (
                        type(indices) is not np.ndarray
                        or indices.ndim != 2
                        or indices.dtype != np.int64
                    ):
                        raise TypeError("expected an index matrix")
                    if indices.size and (
                        indices.min() < 0 or indices.max() >= len(order)
                    ):
                        raise IndexError("invalid logical product index")
                    indices = np.asarray(order, dtype=np.int64)[indices]
                den, emit = packed.projection(
                    lib, batch, indices, coefficients, divisor
                )

                def run(active):
                    check(active)
                    table = emit()
                    check(active)
                    return den, table

            else:
                # Preserve the arbitrary-width and composite path. Freeze all map
                # metadata at binding time, with no access to a previous answer.
                frozen = packed.frozen(indices)
                matrix = tuple(tuple(row) for row in coefficients)

                def run(active):
                    check(active)
                    src = shared(active)
                    result = packed.project_values(lib, src, frozen, matrix, divisor)
                    check(active)
                    return result

            check(now)
            return run

        return Program(values, evaluate, shared, project)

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
