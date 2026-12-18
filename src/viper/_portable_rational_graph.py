"""Evaluate a typed v2 expression over exact, authenticated rows.

Lean checks every original binding, axis and partial operation before evaluation.
Intern only structurally equal syntax. Each application gets a fresh local cache.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from functools import cached_property
from itertools import product
from math import prod
from operator import add, mul, sub, truediv
from typing import Literal

import numpy as np
from pydantic import ConfigDict, StrictInt

from . import _portable_columns as columns
from . import _portable_scalar_inputs as inputs
from . import _portable_tree as tree
from ._portable_planning import Decision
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
    scaled: tuple[int, ...] = ()
    denominator: int = 1

    @cached_property
    def numerators(self) -> tuple[int, ...]:
        """Decode each authenticated row once in units of its denominator."""
        if self.member is not None:
            return tuple(units(w) for w in self.member.words)
        if not self.scaled:
            raise VerificationError("VR-PLAN row has no common denominator")
        return self.scaled

    @cached_property
    def values(self) -> tuple[Fraction, ...]:
        """Expand authenticated source coordinates only on scalar access."""
        if self.member is None and not self.scaled:
            return self.cells
        return tuple(Fraction(w, self.denominator) for w in self.numerators)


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
    return _Row(axis, member=m, denominator=1 << 149)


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
        raise VerificationError("VR-PLAN expected authenticated columns")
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


def _group_sum(op: str, series: _Series) -> _Row:
    """Keep all coordinates in original binary32 units until scalar access."""
    rows = tuple(_row(item) for item in series.values)
    if not rows or series.axis is None or any(r.member is None for r in rows):
        raise VerificationError("VR-PLAN expected a nonempty source group")
    sums = tuple(sum(col) for col in zip(*(r.numerators for r in rows), strict=True))
    size = len(rows) if op == "mean" else 1
    return _Row(series.axis, scaled=sums, denominator=size << 149)


def _integer_geometry(op: str, left: _Row, right: _Row) -> Fraction:
    """Accumulate exactly and divide once, including unequal group sizes."""
    a, b = left.denominator, right.denominator
    pairs = zip(left.numerators, right.numerators, strict=True)
    if op == "dot":
        return Fraction(sum(x * y for x, y in pairs), a * b)
    if a == b:
        return Fraction(sum((x - y) ** 2 for x, y in pairs), a * b)
    return Fraction(sum((x * b - y * a) ** 2 for x, y in pairs), (a * b) ** 2)


def _reduce(op: str, series: _Series, route: str = "fraction") -> _Item:
    row = series.coordinates
    if route == "integer":
        return _group_sum(op, series)
    if route == "column":
        if (
            row is None
            or row.member is None
            or op not in ("sum", "mean", "populationVariance", "product")
        ):
            raise VerificationError("VR-PLAN expected an authenticated column")
        vector = tree.VectorInput(binding="input", axis=row.axis)
        expr = tree.Reduce(op=op, source=tree.Coordinates(vector=vector))
        return _exact(expr, {vector.binding: _column(row.axis, row.member)})
    if row is not None and op == "count":
        return Fraction(len(row.axis))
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


_Prices = tuple[int, int, int, int]
# Fraction arithmetic and normalization, integer work, column work, setup.
_PRICES: _Prices = (8, 1, 1, 256)
_Strategy = tuple[str, ...]


def _length(node: tree.Node, axis: Axis) -> int:
    """Count the positions visited by a map without evaluating its body."""
    if isinstance(node, tree.Select):
        return len(node.positions)
    if isinstance(node, tree.Coordinates):
        return len(_axis(node.vector, axis) or ())
    if isinstance(node, tree.Map):
        return _length(node.source, axis)
    if isinstance(node, tree.ZipWith):
        return _length(node.left, axis)
    raise VerificationError("VR-V2 expected a sequence")


def _candidates(
    expressions: list[tree.Node],
    nested: set[int],
    mode: Mode,
    nodes: list[tuple[str, tuple[int, ...]]],
) -> tuple[_Strategy, ...]:
    """Enumerate legal whole-forest policies before consulting prices."""

    def grouped(x: tree.Node) -> bool:
        return (
            isinstance(x, tree.Reduce)
            and x.op in ("sum", "mean")
            and isinstance(x.source, tree.Select)
            and bool(x.source.positions)
        )

    def family(i: int, node: tree.Node) -> int:
        # In a map body a vector name may be local to one invocation. Keep
        # that entire scope on the independent rational implementation.
        if i in nested:
            return 0
        if grouped(node):
            return 2
        if isinstance(node, tree.Binary) and node.op in ("dot", "squaredDistance"):
            args = (node.left, node.right)
            if all(isinstance(x, tree.VectorInput) for x in args):
                return 1
            if any(j in nested for j in nodes[i][1]):
                return 0
            if all(isinstance(x, tree.VectorInput) or grouped(x) for x in args):
                return 2
        if (
            isinstance(node, tree.Reduce)
            and isinstance(node.source, tree.Coordinates)
            and isinstance(node.source.vector, tree.VectorInput)
            and (
                node.op in ("sum", "mean", "populationVariance")
                or node.op == "product"
                and len(node.source.vector.axis) <= 16
            )
        ):
            return 3
        return 0

    if mode == "reference":
        return (("fraction",) * len(expressions),)
    # At most twelve policies, irrespective of the number of fields. A
    # grouped reduction and its consumers must agree on representation.
    strategy = tuple(family(i, node) for i, node in enumerate(expressions))
    choices = (
        ("fraction",),  # general and scoped expressions
        ("fraction", "integer", "column"),  # raw vector geometry
        ("fraction", "integer"),  # grouped sums, means and geometry
        ("fraction", "column"),  # raw coordinate reductions
    )
    policies = product(
        *(
            options if i in strategy else options[:1]
            for i, options in enumerate(choices)
        )
    )
    return tuple(tuple(policy[i] for i in strategy) for policy in policies)


def plan_fields(
    roots: tuple[int, ...],
    expressions: list[tree.Node],
    nodes: list[tuple[str, tuple[int, ...]]],
    axis: Axis,
    mode: Mode,
    *,
    prices: _Prices = _PRICES,
    force: int | None = None,
) -> tuple[Decision[_Strategy], tuple[int, ...]]:
    """Price one materialization per shared slot and one per local use scope."""
    visits = [0] * len(nodes)
    nested: set[int] = set()

    def visit(slot: int, count: int, seen: set[int], local: bool) -> None:
        if slot in seen:
            return
        seen.add(slot)
        visits[slot] += count
        if local:
            nested.add(slot)
        node = expressions[slot]
        _, edges = nodes[slot]
        if isinstance(node, (tree.Map, tree.ZipWith)):
            # The body has a fresh cache at each position, even when empty.
            visit(edges[-1], count * _length(expressions[edges[0]], axis), set(), True)
            edges = edges[:-1]
        for child in edges:
            visit(child, count, seen, local)

    shared: set[int] = set()
    for root in roots:
        visit(root, 1, shared, False)
    options = _candidates(expressions, nested, mode, nodes)
    if (
        type(prices) is not tuple
        or len(prices) != 4
        or any(type(v) is not int or v < 0 for v in prices)
    ):
        raise VerificationError("VR-PLAN invalid work prices")
    fraction, integer, column, launch = prices

    def cost(strategy: _Strategy) -> int:
        total = sum(visits)
        materialized: set[tuple[int, str]] = set()
        for i, (node, route, uses) in enumerate(
            zip(expressions, strategy, visits, strict=True)
        ):
            if not uses:
                continue
            op, edges = nodes[i]
            rows: tuple[int, ...] = ()
            if isinstance(node, tree.Binary) and op in ("dot", "squaredDistance"):
                width = len(_axis(node.left, axis) or ())
                work = width * (2 if op == "dot" else 3)
                rows = edges
            elif isinstance(node, tree.Reduce) and op != "count":
                size = _length(node.source, axis)
                work = size * (len(_axis(node.source, axis) or ()) or 1)
                if op == "populationVariance":
                    work *= 4
                if isinstance(node.source, tree.Coordinates):
                    rows = nodes[edges[0]][1]
                else:
                    rows = edges
            elif isinstance(node, tree.Coordinate):
                rows = edges
                work = 0
            elif isinstance(node, (tree.Index, tree.Map, tree.ZipWith)):
                for child in edges[:2] if isinstance(node, tree.ZipWith) else edges[:1]:
                    if isinstance(expressions[child], tree.Coordinates):
                        rows += nodes[child][1]
                work = 0
            elif isinstance(node, (tree.Binary, tree.Power)):
                work = 1
            else:
                continue
            if route == "column":
                # Every column launch packs each input into its own snapshot.
                packed = sum(len(_axis(expressions[row], axis) or ()) for row in rows)
                total += uses * (launch + column * (work + packed))
                continue
            price = integer if route == "integer" else fraction
            total += uses * price * work
            for row in rows:
                source = expressions[row]
                if (row, route) in materialized:
                    continue
                materialized.add((row, route))
                # Decoding raw words is shared across consumers. A grouped
                # integer mean already owns its scaled coordinates.
                if isinstance(source, tree.VectorInput):
                    total += visits[row] * price * len(source.axis)
                elif isinstance(source, tree.Select):
                    total += visits[row] * price * len(axis) * len(source.positions)
                elif strategy[row] == "integer" and route == "fraction":
                    total += visits[row] * fraction * len(axis)
        return total

    decision = Decision.choose(options, tuple(map(cost, options)))
    if force is not None:
        if type(force) is not int or not 0 <= force < len(options):
            raise VerificationError("VR-PLAN invalid forced strategy")
        decision = Decision(options, decision.costs, force)
    return decision, tuple(visits)


def compute_fields(
    expressions_in: tuple[tree.Node, ...],
    axis: Axis,
    groups: dict[str, _Group],
    constants: dict[str, Fraction],
    mode: Mode,
) -> tuple[tuple[Fraction, ...], Graph]:
    """Share identical roots and subexpressions within one ordered request."""
    answers, graph, _ = evaluate_fields(expressions_in, axis, groups, constants, mode)
    return answers, graph


def evaluate_fields(
    expressions_in: tuple[tree.Node, ...],
    axis: Axis,
    groups: dict[str, _Group],
    constants: dict[str, Fraction],
    mode: Mode,
    *,
    prices: _Prices = _PRICES,
    force: int | None = None,
) -> tuple[tuple[Fraction, ...], Graph, Decision[_Strategy]]:
    """Execute one selected schedule, keeping an independent rational reference."""
    roots, expressions, occurrences, nodes = layout(expressions_in, mode)
    decision, _ = plan_fields(
        roots, expressions, nodes, axis, mode, prices=prices, force=force
    )
    routes = decision.selected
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
                    if routes[slot] == "column":
                        return _geometry(op, _row(left), _row(right))
                    if routes[slot] == "integer":
                        return _integer_geometry(op, _row(left), _row(right))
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
                    return _reduce(op, _series(get(edges[0])), routes[slot])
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
    return (
        answers,
        Graph(
            mode=mode,
            occurrences=tuple(occurrences),
            nodes=tuple(nodes),
            visits=tuple(visits),
        ),
        decision,
    )
