"""Evaluate a typed v2 expression over exact, authenticated rows.

Lean checks every original binding, axis and partial operation before evaluation.
Intern only structurally equal syntax. Each application gets a fresh local cache.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from functools import cached_property
from math import prod
from operator import add, mul, sub, truediv
from typing import Literal

import numpy as np
from pydantic import ConfigDict, StrictInt

from . import _portable_columns as columns
from . import _portable_scalar_inputs as inputs
from . import _portable_tree as tree
from ._portable_projection import Member, Projection
from ._portable_sharing import units
from ._portable_tree import Constant, ScalarInput
from ._schema import ProtocolModel
from .evidence import VerificationError

Mode = Literal["reference", "shared"]
Axis = tuple[str, ...]
Path = tuple[int, ...]


@dataclass(frozen=True)
class _Row:
    axis: Axis
    cells: tuple[Fraction, ...] = ()
    member: Member | None = None

    @cached_property
    def values(self) -> tuple[Fraction, ...]:
        """Expand authenticated source coordinates only on scalar access."""
        if self.member is None:
            return self.cells
        return tuple(Fraction(units(w), 1 << 149) for w in self.member.words)


_Item = Fraction | _Row
_Group = tuple[Member, ...]


@dataclass(frozen=True, slots=True)
class _Series:
    # An empty sequence still has an element type and possibly a vector width.
    axis: Axis | None
    items: tuple[_Item, ...]
    coordinates: _Row | None = None

    @property
    def values(self) -> tuple[_Item, ...]:
        return self.coordinates.values if self.coordinates is not None else self.items


_Value = _Item | _Series


class Graph(ProtocolModel):
    """Preserve the whole syntax and identify every executed cache miss."""

    model_config = ConfigDict(strict=True)
    mode: Mode
    occurrences: tuple[tuple[Path, StrictInt], ...]
    nodes: tuple[tuple[str, tuple[StrictInt, ...]], ...]
    visits: tuple[tuple[Path, StrictInt], ...]


def _scalar(value: _Value) -> Fraction:
    if not isinstance(value, Fraction):
        raise VerificationError("VR-V2 expected a scalar")
    return value


def _row(value: _Value) -> _Row:
    if not isinstance(value, _Row):
        raise VerificationError("VR-V2 expected a vector")
    return value


def _series(value: _Value) -> _Series:
    if not isinstance(value, _Series):
        raise VerificationError("VR-V2 expected a series")
    return value


def _read(axis: Axis, m: Member) -> _Row:
    return _Row(axis, member=m)


def _column(axis: Axis, member: Member) -> columns.Column:
    return columns.Column(
        np.asarray([member.words], np.uint32).view(np.float32), axis=axis
    )


def _exact(expr: tree.Node, args: dict[str, columns.Column]) -> Fraction:
    # The next node may depend on arbitrarily small residuals.
    out = columns.prepare(expr, args).run()
    if not isinstance(out, columns.Exact):
        raise VerificationError("VR-V2 missing exact result")
    return out.fractions()[0]


def _geometry(op: str, a: _Row, b: _Row) -> Fraction:
    """Use the same column compiler at a verified vector operation boundary."""
    if a.member is None or b.member is None:
        return _binary(op, a, b)
    x = tree.VectorInput(binding="left", axis=a.axis)
    y = tree.VectorInput(binding="right", axis=b.axis)
    expr = tree.Binary(op="dot" if op == "dot" else "squaredDistance", left=x, right=y)
    return _exact(
        expr,
        {x.binding: _column(a.axis, a.member), y.binding: _column(b.axis, b.member)},
    )


def _select(axis: Axis, group: _Group, positions: tuple[int, ...]) -> _Series:
    by_column = {m.column: m for m in group}
    return _Series(axis, tuple(_read(axis, by_column[i]) for i in positions))


def _reduce(op: str, series: _Series) -> _Item:
    row = series.coordinates
    if (
        row is not None
        and row.member is not None
        and (
            (len(row.axis) >= 64 and op in ("sum", "mean", "populationVariance"))
            or (1 <= len(row.axis) <= 16 and op == "product")
        )
    ):
        vector = tree.VectorInput(binding="input", axis=row.axis)
        expr = tree.Reduce(op=op, source=tree.Coordinates(vector=vector))
        return _exact(expr, {vector.binding: _column(row.axis, row.member)})
    values = series.values
    if op == "count":
        return Fraction(len(values))
    if series.axis is not None:
        rows = tuple(_row(v) for v in values)
        return _Row(
            series.axis,
            tuple(
                _scalar(_reduce(op, _Series(None, tuple(r.values[i] for r in rows))))
                for i in range(len(series.axis))
            ),
        )
    numbers = tuple(_scalar(v) for v in values)
    if op == "product":
        return prod(numbers, start=Fraction(1))
    total = sum(numbers, Fraction(0))
    if op == "sum":
        return total
    mean = total / len(numbers)
    if op == "mean":
        return mean
    if op != "populationVariance":
        raise VerificationError("VR-V2 unknown reduction")
    return sum(((x - mean) ** 2 for x in numbers), Fraction(0)) / len(numbers)


def _binary(op: str, a: _Value, b: _Value) -> Fraction:
    if op in ("dot", "squaredDistance"):
        left, right = _row(a), _row(b)
        pairs = zip(left.values, right.values, strict=True)
        return sum(
            (x * y if op == "dot" else (x - y) ** 2 for x, y in pairs), Fraction(0)
        )
    f = {"add": add, "sub": sub, "mul": mul, "div": truediv}[op]
    return f(_scalar(a), _scalar(b))


def _bindings(
    plan: inputs.ExpressionPlan, projection: Projection | None, mode: Mode
) -> tuple[dict[str, Fraction], dict[str, _Group]]:
    constants: dict[str, Fraction] = {}
    groups: dict[str, _Group] = {}
    if projection is None:
        return constants, groups
    axis = projection.axis
    members = iter(projection.groups)

    for name, binding in plan.bindings:
        if isinstance(binding, inputs.Binding):
            # The final schema represents every eager scalar by an expression
            # over its own ordered sources. Evaluate before the outer expression.
            local = {role: next(members) for role, _ in binding.sources}
            constants[name], _ = compute_bound(
                binding.expression, axis, local, {}, mode
            )
        else:
            groups[name] = next(members)
    if next(members, None) is not None:
        raise ValueError("unconsumed scalar input group")
    return constants, groups


def expression_children(node: tree.Node) -> tuple[tree.Node, ...]:
    """Return child expressions in the decoder’s source traversal order."""
    match node:
        case tree.Binary():
            return node.left, node.right
        case tree.Power():
            return (node.base,)
        case tree.Tabulate():
            return node.cells
        case tree.Coordinate() | tree.Coordinates():
            return (node.vector,)
        case tree.Reduce() | tree.Index():
            return (node.source,)
        case tree.Map():
            return node.source, node.body
        case tree.ZipWith():
            return node.left, node.right, node.body
        case _:
            return ()


def _axis(node: tree.Node, axis: Axis) -> Axis | None:
    """Recover the typed result of an empty map without executing its body."""
    if isinstance(node, (tree.Tabulate, tree.VectorInput)):
        return node.axis
    if isinstance(node, tree.Select):
        return axis
    if isinstance(node, (tree.Map, tree.ZipWith)):
        return _axis(node.body, axis)
    if (
        isinstance(node, tree.Index)
        or isinstance(node, tree.Reduce)
        and node.op != "count"
    ):
        return _axis(node.source, axis)
    return None


def compute(
    plan: inputs.ExpressionPlan, projection: Projection | None, mode: Mode
) -> tuple[Fraction, Graph]:
    """Keep paths separate from program slots and slots separate from visits."""
    constants, groups = _bindings(plan, projection, mode)
    axis = projection.axis if projection else ()
    return compute_bound(plan.expression, axis, groups, constants, mode)


def compute_bound(
    expression: tree.Node,
    axis: Axis,
    groups: dict[str, _Group],
    constants: dict[str, Fraction],
    mode: Mode,
) -> tuple[Fraction, Graph]:
    """Keep the original single-root occurrence addresses used in replay."""
    answers, graph = compute_fields((expression,), axis, groups, constants, mode)
    return answers[0], graph


def layout(
    expressions_in: tuple[tree.Node, ...], mode: Mode
) -> tuple[
    tuple[int, ...],
    list[tree.Node],
    list[tuple[Path, int]],
    list[tuple[str, tuple[int, ...]]],
]:
    """Compile one ordered forest and keep each original occurrence address."""
    if not expressions_in:
        raise VerificationError("VR-V2 empty field list")
    occurrences: list[tuple[Path, int]] = []
    nodes: list[tuple[str, tuple[int, ...]]] = []
    expressions: list[tree.Node] = []
    seen: dict[tree.Node, int] = {}

    def compile_node(node: tree.Node, path: Path) -> int:
        # Visit children even on a hit. Every original operand has an address.
        children = tuple(
            compile_node(child, (*path, i))
            for i, child in enumerate(expression_children(node))
        )
        slot = seen.get(node) if mode == "shared" else None
        if slot is None:
            slot = len(nodes)
            seen[node] = slot
            nodes.append((node.op, children))
            expressions.append(node)
        occurrences.append((path, slot))
        return slot

    roots = tuple(
        compile_node(node, () if len(expressions_in) == 1 else (index,))
        for index, node in enumerate(expressions_in)
    )
    return roots, expressions, occurrences, nodes


def compute_fields(
    expressions_in: tuple[tree.Node, ...],
    axis: Axis,
    groups: dict[str, _Group],
    constants: dict[str, Fraction],
    mode: Mode,
) -> tuple[tuple[Fraction, ...], Graph]:
    """Share identical roots and subexpressions within one ordered request."""
    roots, expressions, occurrences, nodes = layout(expressions_in, mode)
    visits: list[tuple[Path, int]] = []

    # Only roots share the same environment. Map and zip bodies bind fresh
    # variables at every position and always own an independent cache.
    shared: dict[int, _Value] = {}

    def run(root: int, env: dict[str, _Item], scope: Path) -> _Value:
        cache: dict[int, _Value] = shared if not scope and mode == "shared" else {}

        def get(slot: int) -> _Value:
            if slot not in cache:
                value = apply(slot)
                visits.append((scope, slot))
                cache[slot] = value
            return cache[slot]

        def apply(slot: int) -> _Value:
            node = expressions[slot]
            op, edges = nodes[slot]
            match node:
                case Constant():
                    return Fraction(node.value.numerator, node.value.denominator)
                case ScalarInput():
                    return (
                        env[node.binding]
                        if node.binding in env
                        else constants[node.binding]
                    )
                case tree.VectorInput():
                    if node.binding in env:
                        return env[node.binding]
                    (member,) = groups[node.binding]
                    return _read(axis, member)
                case tree.Select():
                    return _select(axis, groups[node.binding], node.positions)
                case tree.Binary():
                    left, right = get(edges[0]), get(edges[1])
                    if mode == "shared" and op in ("dot", "squaredDistance"):
                        return _geometry(op, _row(left), _row(right))
                    return _binary(op, left, right)
                case tree.Power():
                    return _scalar(get(edges[0])) ** node.exponent
                case tree.Tabulate():
                    return _Row(node.axis, tuple(_scalar(get(e)) for e in edges))
                case tree.Coordinate():
                    row = _row(get(edges[0]))
                    return row.values[row.axis.index(node.name)]
                case tree.Coordinates():
                    row = _row(get(edges[0]))
                    if mode == "shared" and row.member is not None:
                        # Preserve this visit. Expand only if a consumer needs scalars.
                        return _Series(None, (), row)
                    return _Series(None, row.values)
                case tree.Index():
                    return _series(get(edges[0])).values[node.index]
                case tree.Reduce():
                    return _reduce(op, _series(get(edges[0])))
                case tree.Map() | tree.ZipWith():
                    sources = [_series(get(e)).values for e in edges[:-1]]
                    items: list[_Item] = []
                    for i, args in enumerate(zip(*sources, strict=True)):
                        local = {**env, "x": args[0]}
                        if len(args) == 2:
                            local["y"] = args[1]
                        # Sibling applications cannot reuse each other's x or y.
                        result = run(edges[-1], local, (*scope, slot, i))
                        if isinstance(result, _Series):
                            raise VerificationError("VR-V2 invalid body")
                        items.append(result)
                    return _Series(_axis(node.body, axis), tuple(items))
            raise VerificationError("VR-V2 unsupported expression")

        return get(root)

    answers = tuple(_scalar(run(root, {}, ())) for root in roots)
    return answers, Graph(
        mode=mode,
        occurrences=tuple(occurrences),
        nodes=tuple(nodes),
        visits=tuple(visits),
    )
