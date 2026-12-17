"""Resolve typed v1 requests before interning any pure operation."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, fields, is_dataclass
from fractions import Fraction
from pathlib import Path
from typing import TypeAlias

from pydantic import BaseModel, TypeAdapter

from . import _portable_bank as bank
from . import _portable_expression as ex
from ._portable_batch import ProjectedCall
from ._portable_plan import Formula, Plan, Rows
from ._portable_projection import (
    BoundPin,
    Member,
    Pin,
    Projection,
    Selection,
    verify_projection,
)
from .evidence import VerificationError

Expr: TypeAlias = ex.VectorExpr | ex.ScalarExpr
_expr = TypeAdapter(Expr)
Value: TypeAlias = Fraction | tuple[Fraction, ...]


@dataclass(frozen=True)
class Scope:
    """One externally authorized workload in one worker invocation."""

    owner: str
    workload: str
    authorization: str
    purpose: str
    execution: str


@dataclass(frozen=True)
class Request:
    """Keep logical failure boundaries independent of physical tiles."""

    scope: Scope
    calls: tuple[ProjectedCall, ...]
    batches: tuple[str, ...]


@dataclass(frozen=True)
class Source:
    """Full producer, assignment and member identity, independent of role."""

    pin: Pin
    selection: Selection
    members: tuple[Member, ...]


@dataclass(frozen=True)
class KeyedSource:
    """Rows from one authenticated plan, including equal values at distinct keys."""

    plan: str
    members: tuple[Member, ...]


@dataclass(frozen=True)
class Op:
    """A frontend-independent resolved operator with ordered vector labels."""

    tag: str
    axis: tuple[str, ...] | None
    source: Source | KeyedSource | None = None
    factor: Fraction | None = None
    positions: tuple[int, ...] = ()
    schema: int = 1
    policy: str = "exact/binary64-nearest-even"


@dataclass(frozen=True)
class Address:
    """A field address in caller order, even for nonmonotone ordinals."""

    scope: Scope
    call: int
    ordinal: int
    batch: str
    field: int
    name: str


@dataclass(frozen=True)
class Use:
    """One original operand path with all its ordered local source reads."""

    address: Address
    path: tuple[int, ...]
    role: str | None
    op: Op
    reads: tuple[tuple[int, Member], ...]


@dataclass(frozen=True)
class Node:
    """Local child IDs refer only to earlier nodes."""

    op: Op
    children: tuple[int, ...]


@dataclass(frozen=True)
class Graph:
    """Preorder use trace, topological nodes and explicitly addressed roots."""

    uses: tuple[Use, ...]
    links: tuple[int, ...]
    nodes: tuple[Node, ...]
    roots: tuple[tuple[Address, int], ...]
    sharing: bool


def same(a: object, b: object) -> bool:
    """Compare records without accepting Python's True == 1 or 1.0 == 1."""
    if type(a) is not type(b):
        return False
    # The strict validator can return an already checked, immutable vector
    # parameter verbatim. Its identity establishes equality of this leaf only.
    if a is b and type(a) in (ex.Input, ex.Mean):
        return True
    # Axis labels and encoded words dominate repeated structural comparisons.
    # After the type check these builtins need no dataclass or model dispatch.
    if type(a) is str or type(a) is int:
        return a == b
    if isinstance(a, tuple) and isinstance(b, tuple):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    if is_dataclass(a) and not isinstance(a, type):
        return all(same(getattr(a, f.name), getattr(b, f.name)) for f in fields(a))
    if isinstance(a, BaseModel):
        return all(same(getattr(a, k), getattr(b, k)) for k in type(a).model_fields)
    return a == b


def _children(x: Expr) -> tuple[Expr, ...]:
    if type(x) in (ex.Input, ex.Mean):
        return ()
    if isinstance(x, ex.Scale):
        return (x.operand,)
    if isinstance(x, (ex.VectorSub, ex.Dot, ex.Add, ex.Sub)):
        return x.left, x.right
    raise VerificationError("VR-USE unknown or unsafe expression")


def _check_bindings(c: ProjectedCall | bank.Demand, p: Projection) -> None:
    """Resolve declarations before field validation, even across calls."""
    names = tuple(n for n, _ in c.bindings)
    if len(set(names)) != len(names):
        raise VerificationError("VR-MAP ambiguous roles")
    if not isinstance(c.fields, (tuple, list)):
        return  # Unknown field container. Reject at the use boundary.
    pending = [
        getattr(f, "expression", None)
        for f in reversed(c.fields)
        if isinstance(f, Formula)
    ]
    complete = len(pending) == len(c.fields)
    seen: dict[str, tuple[int, ...] | None] = {}
    visited: set[int] = set()
    while pending:
        x = pending.pop()
        # Only first declarations matter here. The use pass visits every path.
        if id(x) in visited:
            continue
        visited.add(id(x))
        if isinstance(x, (ex.Input, ex.Mean)):
            role = getattr(
                x, "role" if isinstance(x, ex.Input) else "collection_name", None
            )
            if type(role) is not str or role not in names:
                raise VerificationError("VR-MAP missing projected role")
            declared = (
                None
                if isinstance(x, ex.Input)
                else getattr(x, "expected_positions", None)
            )
            expected = tuple(range(len(p.groups[names.index(role)])))
            if isinstance(x, ex.Input):
                if expected != (0,):
                    raise VerificationError("VR-MAP expected one vector")
            elif not same(declared, expected):
                raise VerificationError("VR-MAP wrong member positions")
            if seen.setdefault(role, declared) != declared:
                raise VerificationError("VR-MAP conflicting role declarations")
        elif isinstance(x, ex.Scale):
            pending.append(getattr(x, "operand", None))
        elif isinstance(x, (ex.VectorSub, ex.Dot, ex.Add, ex.Sub)):
            pending.extend((getattr(x, "right", None), getattr(x, "left", None)))
        else:
            complete = False
    if complete and tuple(seen) != names:
        raise VerificationError("VR-MAP missing, extra or reordered binding")


CheckedLeaves: TypeAlias = dict[int, tuple[object, type, dict[str, object]]]


def _parameter(leaf: ex.Input | ex.Mean, known: CheckedLeaves) -> ex.Input | ex.Mean:
    """Validate a vector parameter once within this call's ordered field pass."""
    cached = known.get(id(leaf))
    if cached and cached[0] is leaf and cached[1] is type(leaf):
        state = cached[2]
        current = vars(leaf)
        if current.keys() == state.keys():
            for key, original in state.items():
                if current[key] is not original:
                    break
            else:
                return leaf
    # Rebuild from the original record before trusting its contents. These two
    # schemas contain only strings and tuples of primitive strings or integers.
    checked = type(leaf).model_validate(_data(leaf), strict=True)
    if not same(checked, leaf):
        raise ValueError("noncanonical vector parameter")
    known[id(leaf)] = (leaf, type(leaf), vars(leaf).copy())
    return leaf


def _data(
    model: BaseModel, depth: int = 0, known: CheckedLeaves | None = None
) -> dict[str, object]:
    """Expose nested records to strict validation without serializing integers."""
    # Formula at level zero, then at most 64 levels including the leaves.
    # Bound descent before invoking a recursive serializer or validator.
    if depth > 64 or vars(model).keys() != type(model).model_fields.keys():
        raise ValueError("invalid record layout or excessive nesting")
    result: dict[str, object] = {}
    for name, value in vars(model).items():
        if known is not None and depth < 64 and type(value) in (ex.Input, ex.Mean):
            result[name] = _parameter(value, known)
        elif isinstance(value, BaseModel):
            result[name] = _data(value, depth + 1, known)
        else:
            result[name] = value
    return result


def authenticate(request: Request) -> tuple[Use, ...]:
    """Check all projections and all paths before creating the first hash bucket."""
    if (
        type(request) is not Request
        or type(request.scope) is not Scope
        or type(request.calls) is not tuple
        or type(request.batches) is not tuple
        or any(type(c) is not ProjectedCall for c in request.calls)
        or not request.calls
        or len(request.calls) != len(request.batches)
        or any(
            type(s) is not str or not s
            for s in (*vars(request.scope).values(), *request.batches)
        )
    ):
        raise VerificationError("VR-USE invalid authorization")
    projections = []
    for c in request.calls:
        if (
            type(c.bindings) is not tuple
            or type(c.artifact) is not bytes
            or type(c.projection) is not bytes
            or type(c.pin) is not BoundPin
            or type(c.pin.pin) is not Pin
            or not isinstance(c.pin.checker, Path)
            or any(
                type(b) is not tuple
                or len(b) != 2
                or type(b[0]) is not str
                or not b[0]
                or type(b[1]) is not Selection
                for b in c.bindings
            )
        ):
            raise VerificationError("VR-MAP malformed source binding")
        try:
            pin = Pin.model_validate(_data(c.pin.pin), strict=True)
            if not same(pin, c.pin.pin) or any(
                not same(q, Selection.model_validate(_data(q), strict=True))
                for _, q in c.bindings
            ):
                raise ValueError("noncanonical source")
        except (ValueError, TypeError, AttributeError) as exc:
            raise VerificationError("VR-MAP invalid source binding") from exc
        selections = tuple(q for _, q in c.bindings)
        p = verify_projection(c.pin, c.artifact, selections, c.projection)
        if not same(p.selection, selections):
            raise VerificationError("VR-MAP changed projected selection")
        _check_bindings(c, p)
        projections.append(p)

    return _uses(request.scope, request.calls, request.batches, projections)


def _uses(
    scope: Scope,
    calls: tuple[ProjectedCall | bank.Demand, ...],
    batches: tuple[str, ...],
    projections: list[Projection],
) -> tuple[Use, ...]:
    """Check every ordinal, field and original path after all source checks."""
    if any(type(c.ordinal) is not int or c.ordinal < 0 for c in calls) or len(
        {c.ordinal for c in calls}
    ) != len(calls):
        raise VerificationError("VR-USE invalid ordinal")

    uses: list[Use] = []
    for i, (c, p) in enumerate(zip(calls, projections, strict=True)):
        if (
            type(c.fields) is not tuple
            or not c.fields
            or any(type(f) is not Formula for f in c.fields)
            or any(type(getattr(f, "name", None)) is not str for f in c.fields)
            or len({f.name for f in c.fields}) != len(c.fields)
        ):
            raise VerificationError("VR-USE missing or duplicate field")

        sources = {
            role: Source(
                c.pin.pin if isinstance(c, ProjectedCall) else c.pin,
                selection,
                p.groups[j],
            )
            for j, (role, selection) in enumerate(c.bindings)
        }
        known: CheckedLeaves = {}
        for j, f in enumerate(c.fields):
            validate_formula(f, known)
            address = Address(scope, i, c.ordinal, batches[i], j, f.name)
            uses.extend(_field_uses(f.expression, address, p.axis, sources))
    return tuple(uses)


def validate_formula(f: Formula, known: CheckedLeaves | None = None) -> None:
    """Validate every scalar operator and binding, sharing only immutable leaves."""
    # A direct dot has a fixed two-parameter schema. Validate the join even
    # when both operands have already appeared under other, aligned dots.
    x = getattr(f, "expression", None)
    try:
        if (
            known is not None
            and type(f) is Formula
            and vars(f).keys() == Formula.model_fields.keys()
            and type(f.name) is str
            and bool(f.name)
            and type(x) is ex.Dot
            and vars(x).keys() == ex.Dot.model_fields.keys()
            and type(x.op) is str
            and x.op == "dot"
            and (type(x.left) is ex.Input or type(x.left) is ex.Mean)
            and (type(x.right) is ex.Input or type(x.right) is ex.Mean)
        ):
            left = _parameter(x.left, known)
            right = _parameter(x.right, known)
            if left.axis != right.axis:
                raise ValueError("vector axes differ")
            return
        checked = Formula.model_validate(_data(f, known=known), strict=True)
    except (ValueError, TypeError) as exc:
        raise VerificationError("VR-USE invalid typed field") from exc
    if not same(checked, f):
        raise VerificationError("VR-USE noncanonical field")


def _field_uses(
    expression: Expr,
    field: Address,
    axis_labels: tuple[str, ...] | None,
    sources: Mapping[str, Source | KeyedSource],
) -> tuple[Use, ...]:
    """Preserve each path and role before sharing any arithmetic."""
    uses: list[Use] = []

    def visit(x: Expr, path: tuple[int, ...], address: Address) -> None:
        if len(path) >= 64 or type(x) not in (
            ex.Input,
            ex.Mean,
            ex.VectorSub,
            ex.Dot,
            ex.Add,
            ex.Sub,
            ex.Scale,
        ):
            raise VerificationError("VR-USE unsupported expression")
        role = None
        reads: tuple[tuple[int, Member], ...] = ()
        source: Source | KeyedSource | None = None
        positions: tuple[int, ...] = ()
        if isinstance(x, (ex.Input, ex.Mean)):
            role = x.role if isinstance(x, ex.Input) else x.collection_name
            positions = (0,) if isinstance(x, ex.Input) else x.expected_positions
            if axis_labels is not None and x.axis != axis_labels:
                raise VerificationError("VR-USE unresolved axis")
            source = sources[role]
            reads = tuple(zip(positions, source.members, strict=True))
        axis = (
            x.left.axis
            if isinstance(x, ex.Dot)
            else x.axis
            if isinstance(x, (ex.Input, ex.Mean, ex.VectorSub))
            else None
        )
        weight = (
            Fraction(x.factor.numerator, x.factor.denominator)
            if isinstance(x, ex.Scale)
            else None
        )
        uses.append(
            Use(
                address,
                path,
                role,
                Op(x.op, axis, source, weight, positions),
                reads,
            )
        )
        for k, y in enumerate(_children(x)):
            visit(y, (*path, k), address)

    visit(expression, (), field)
    return tuple(uses)


def keyed_graph(scope: Scope, plan: Plan, rows: Rows) -> Graph:
    """Build and reconstruct a single plan using original NPZ row positions."""
    members: dict[str, list[Member]] = {}
    for arg, (row, words) in zip(plan.arguments, rows, strict=True):
        item = Member(restart=0, column=row, label=arg.key, words=tuple(words))
        members.setdefault(arg.role, []).append(item)

    sources = {
        role: KeyedSource(scope.workload, tuple(group))
        for role, group in members.items()
    }
    uses: list[Use] = []
    for index, field in enumerate(plan.fields):
        address = Address(scope, 0, 0, "single", index, field.name)
        # resolve has checked each leaf against the original source columns.
        uses.extend(_field_uses(field.expression, address, None, sources))

    expected = tuple(uses)
    graph = _intern(expected, True, hash)
    _reconstruct(scope, ((0, "single", plan.fields),), expected, graph, True)
    return graph


def discover(
    request: Request, *, sharing: bool = True, digest: Callable[[Node], int] = hash
) -> Graph:
    """Intern only after all reads succeed. A digest selects a candidate list."""
    return _intern(authenticate(request), sharing, digest)


def discover_bank(
    scope: Scope,
    calls: tuple[bank.Demand, ...],
    batches: tuple[str, ...],
    packets: tuple[bytes, ...],
) -> Graph:
    """Independently derive a new graph from trusted demands and untrusted openings."""
    if (
        type(scope) is not Scope
        or type(calls) is not tuple
        or not calls
        or type(batches) is not tuple
        or type(packets) is not tuple
        or not len(calls) == len(batches) == len(packets)
        or any(type(s) is not str or not s for s in (*vars(scope).values(), *batches))
    ):
        raise VerificationError("VR-USE invalid bank scope")
    projections = []
    for c, packet in zip(calls, packets, strict=True):
        if (
            type(c) is not bank.Demand
            or type(c.bindings) is not tuple
            or any(
                type(b) is not tuple
                or len(b) != 2
                or type(b[0]) is not str
                or not b[0]
                or type(b[1]) is not Selection
                for b in c.bindings
            )
        ):
            raise VerificationError("VR-MAP invalid bank binding")
        try:
            if type(c.pin) is not Pin or not same(
                c.pin, Pin.model_validate(_data(c.pin), strict=True)
            ):
                raise ValueError("invalid pin")
            if any(
                not same(q, Selection.model_validate(_data(q), strict=True))
                for _, q in c.bindings
            ):
                raise ValueError("invalid selection")
        except (AttributeError, ValueError, TypeError) as exc:
            raise VerificationError("VR-MAP invalid bank input") from exc
        p = bank.verify(c.pin, c.root, tuple(q for _, q in c.bindings), packet)
        _check_bindings(c, p)
        projections.append(p)
    return _intern(_uses(scope, calls, batches, projections), True, hash)


def _intern(
    uses: tuple[Use, ...], sharing: bool, digest: Callable[[Node], int]
) -> Graph:
    """Use a local table for the complete set of authenticated occurrences."""
    if type(sharing) is not bool:
        raise VerificationError("VR-KEY unknown sharing mode")
    nodes: list[Node] = []
    buckets: dict[int, list[int]] = {}
    op_fields = tuple(f.name for f in fields(Op))
    links = [-1] * len(uses)
    cursor = 0

    def intern() -> int:
        nonlocal cursor
        pos = cursor
        cursor += 1
        op = uses[pos].op
        n = 0 if op.source else 1 if op.tag == "scale" else 2
        key = Node(op, tuple(intern() for _ in range(n)))
        if not sharing:
            links[pos] = len(nodes)
            nodes.append(key)
            return links[pos]
        bucket = buckets.setdefault(digest(key), [])
        for idx in bucket:
            prior = nodes[idx]
            # These operations have already passed authentication. Identical
            # immutable fields need no traversal of the same axis and words.
            # Children are local integer IDs. Preserve their order.
            identical = prior.children == key.children and all(
                getattr(prior.op, name) is getattr(op, name) for name in op_fields
            )
            if identical or same(prior, key):
                links[pos] = idx
                return idx
        idx = len(nodes)
        nodes.append(key)
        bucket.append(idx)
        links[pos] = idx
        return idx

    roots = []
    while cursor < len(uses):
        roots.append((uses[cursor].address, intern()))
    return Graph(uses, tuple(links), tuple(nodes), tuple(roots), sharing)


def expand(
    request: Request, g: Graph, *, sharing: bool = True
) -> tuple[tuple[Formula, ...], ...]:
    """Rebuild original expressions along checked paths, allowing renumbering."""
    uses = authenticate(request)
    calls = tuple(
        (c.ordinal, batch, c.fields)
        for c, batch in zip(request.calls, request.batches, strict=True)
    )
    return _reconstruct(request.scope, calls, uses, g, sharing)


def _reconstruct(
    scope: Scope,
    calls: tuple[tuple[int, str, tuple[Formula, ...]], ...],
    uses: tuple[Use, ...],
    g: Graph,
    sharing: bool,
) -> tuple[tuple[Formula, ...], ...]:
    """Check every edge and recover each authorized formula from the graph."""
    if type(g) is not Graph:
        raise VerificationError("VR-GRAPH malformed graph")
    if (
        not same(uses, g.uses)
        or type(g.links) is not tuple
        or len(g.links) != len(uses)
    ):
        raise VerificationError("VR-USE missing, moved or substituted occurrence")
    if type(sharing) is not bool or g.sharing is not sharing:
        raise VerificationError("VR-KEY sharing control changed")
    if type(g.nodes) is not tuple or type(g.roots) is not tuple:
        raise VerificationError("VR-GRAPH malformed tables")
    for i, node in enumerate(g.nodes):
        if (
            type(node) is not Node
            or type(node.children) is not tuple
            or any(type(k) is not int or not 0 <= k < i for k in node.children)
        ):
            raise VerificationError("VR-GRAPH cycle or forward edge")
    touched: set[int] = set()
    classes: dict[Node, int] = {}
    cursor = 0

    def walk(address: Address, path: tuple[int, ...], idx: int) -> Expr:
        nonlocal cursor
        if cursor >= len(uses) or type(idx) is not int or not 0 <= idx < len(g.nodes):
            raise VerificationError("VR-GRAPH invalid reference")
        u = uses[cursor]
        if u.address != address or u.path != path or not same(g.links[cursor], idx):
            raise VerificationError("VR-GRAPH inconsistent use edge")
        cursor += 1
        node = g.nodes[idx]
        if not same(u.op, node.op):
            raise VerificationError("VR-KEY forged structural merge")
        if (sharing and classes.setdefault(node, idx) != idx) or (
            not sharing and idx in touched
        ):
            raise VerificationError("VR-KEY invalid equivalence class")
        touched.add(idx)
        op = node.op
        arity = 0 if op.source else 1 if op.tag == "scale" else 2
        if len(node.children) != arity:
            raise VerificationError("VR-GRAPH incorrect multiplicity")
        children = tuple(
            walk(address, (*path, k), v) for k, v in enumerate(node.children)
        )
        data: dict[str, object] = {"op": op.tag}
        if op.tag == "input":
            data.update(role=u.role, axis=op.axis)
        elif op.tag == "mean":
            data.update(
                collection_name=u.role, axis=op.axis, expected_positions=op.positions
            )
        elif op.tag == "scale" and op.factor is not None:
            data.update(
                factor=dict(
                    numerator=op.factor.numerator, denominator=op.factor.denominator
                ),
                operand=children[0],
            )
        else:
            data.update(left=children[0], right=children[1])
        return _expr.validate_python(data, strict=True)

    output = []
    root = 0
    for i, (ordinal, batch, formulas) in enumerate(calls):
        rebuilt = []
        for j, f in enumerate(formulas):
            a = Address(scope, i, ordinal, batch, j, f.name)
            if (
                root >= len(g.roots)
                or type(g.roots[root]) is not tuple
                or len(g.roots[root]) != 2
                or not same(g.roots[root][0], a)
            ):
                raise VerificationError("VR-GRAPH wrong root address")
            x = walk(a, (), g.roots[root][1])
            if not isinstance(x, (ex.Add, ex.Sub, ex.Dot, ex.Scale)):
                raise VerificationError("VR-GRAPH wrong result type")
            rebuilt.append(Formula(name=a.name, expression=x))
            root += 1
        if not same(tuple(rebuilt), formulas):
            raise VerificationError("VR-GRAPH reconstruction mismatch")
        output.append(tuple(rebuilt))
    if root != len(g.roots) or cursor != len(uses) or len(touched) != len(g.nodes):
        raise VerificationError("VR-GRAPH surplus nodes or roots")
    return tuple(output)


def units(w: int) -> int:
    """Decode a finite binary32 word in exact units of 2**-149."""
    if type(w) is not int or not 0 <= w < 2**32 or (w >> 23) & 255 == 255:
        raise VerificationError("VR-MAP invalid binary32")
    e = (w >> 23) & 255
    m = (w & 0x7FFFFF) + (1 << 23 if e else 0)
    return (-m if w >> 31 else m) << max(e - 1, 0)


def _word(w: int) -> Fraction:
    return Fraction(units(w), 1 << 149)


def compute(op: Op, args: tuple[Value, ...]) -> Value:
    """Evaluate strict partial operations without rounding or cancellation."""
    if op.schema != 1 or op.policy != "exact/binary64-nearest-even":
        raise VerificationError("VR-GRAPH unsupported semantics")
    if op.source and op.tag in ("input", "mean") and not args:
        rows = op.source.members
        if rows and (op.tag == "mean" or len(rows) == 1):
            return tuple(
                sum((_word(w) for w in col), Fraction()) / len(rows)
                for col in zip(*(r.words for r in rows), strict=True)
            )
    if (
        op.tag == "scale"
        and len(args) == 1
        and isinstance(args[0], Fraction)
        and op.factor is not None
    ):
        return op.factor * args[0]
    if len(args) == 2:
        a, b = args
        if isinstance(a, tuple) and isinstance(b, tuple) and len(a) == len(b):
            if op.tag == "vsub":
                return tuple(x - y for x, y in zip(a, b))
            if op.tag == "dot":
                return sum((x * y for x, y in zip(a, b)), Fraction())
        if isinstance(a, Fraction) and isinstance(b, Fraction):
            if op.tag == "add":
                return a + b
            if op.tag == "sub":
                return a - b
    raise VerificationError("VR-GRAPH unknown or ill-typed operation")


def evaluate(
    request: Request, g: Graph, *, sharing: bool = True
) -> tuple[tuple[Address, Fraction], ...]:
    """Evaluate each checked node exactly once in topological order."""
    expand(request, g, sharing=sharing)
    return original_values(g)


def evaluate_bank(
    scope: Scope,
    calls: tuple[bank.Demand, ...],
    batches: tuple[str, ...],
    packets: tuple[bytes, ...],
) -> tuple[tuple[Address, Fraction], ...]:
    """Compute the full ordered answer from a freshly constructed private graph."""
    return original_values(discover_bank(scope, calls, batches, packets))


def original_values(g: Graph) -> tuple[tuple[Address, Fraction], ...]:
    """Compute only after original replay or independent local construction."""
    """Evaluate each original node independently of any rewrite or price."""
    values: list[Value] = []
    for n in g.nodes:
        values.append(compute(n.op, tuple(values[k] for k in n.children)))
    out = []
    for a, k in g.roots:
        value = values[k]
        if not isinstance(value, Fraction):
            raise VerificationError("VR-GRAPH expected scalar")
        out.append((a, value))
    return tuple(out)
