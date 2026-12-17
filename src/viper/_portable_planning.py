"""Build one-dot alternatives inside an authenticated, shared v1 graph."""

from dataclasses import dataclass
from fractions import Fraction

from ._portable_sharing import Address, Graph, Node, Op, same
from .evidence import VerificationError

# Each term retains the original ordered pair of vector node IDs and its weight.
Terms = tuple[tuple[int, int, Fraction], ...]


@dataclass(frozen=True, slots=True)
class Factor:
    """Propose a scaled dot at one node. A two-ID operand denotes a difference."""

    node: int  # Original scalar node, including internal nodes.
    left: tuple[int, ...]
    right: tuple[int, ...]
    multiplier: Fraction
    checks: tuple[int, ...]  # Original vector visits, including repeated uses.


def _terms(node: Node, known: list[Terms]) -> Terms:
    """Collect signed dot products without expanding an unbounded shared subtree."""
    tag = node.op.tag
    if tag == "dot":
        x, y = node.children
        return ((x, y, Fraction(1)),)
    if tag == "scale" and node.op.factor is not None:
        (child,) = node.children
        return tuple((x, y, k * node.op.factor) for x, y, k in known[child])
    if tag not in ("add", "sub"):
        return ()
    a, b = (known[i] for i in node.children)
    # Two vector differences expand to at most four products. An empty
    # child means unsupported, so neither side may disappear from the sum.
    if not a or not b or len(a) + len(b) > 4:
        return ()
    return a + (b if tag == "add" else tuple((x, y, -k) for x, y, k in b))


def _factor(node: int, terms: Terms) -> Factor | None:
    """Require every coefficient of the proposed product to match exactly."""
    if len(terms) < 2:
        return None
    left = tuple(dict.fromkeys(x for x, _, _ in terms))
    right = tuple(dict.fromkeys(y for _, y, _ in terms))
    if len(left) > 2 or len(right) > 2:
        return None
    weights = {(x, y): k for x, y, k in terms}
    # Decline repeated cells and incomplete products. Never cancel a use.
    if len(weights) != len(terms) or len(weights) != len(left) * len(right):
        return None
    k = terms[0][2]
    for i, x in enumerate(left):
        for j, y in enumerate(right):
            if weights[x, y] != (k if i == j else -k):
                return None
    checks = tuple(v for x, y, _ in terms for v in (x, y))
    return Factor(node, left, right, k, checks)


def discover_factors(graph: Graph) -> tuple[Factor, ...]:
    """Scan every checked node once. Keep the original graph for every output."""
    known: list[Terms] = []
    found = []
    for index, node in enumerate(graph.nodes):
        terms = _terms(node, known)
        known.append(terms)
        if candidate := _factor(index, terms):
            found.append(candidate)
    return tuple(found)


@dataclass(frozen=True, slots=True)
class Guard:
    """Visit the original vector operands in order, then return the last child."""

    children: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class Program:
    """Index physical attempts separately from the immutable source graph."""

    nodes: tuple[Node | Guard, ...]
    roots: tuple[tuple[Address, int], ...]


def lower(graph: Graph, factors: tuple[Factor, ...] = ()) -> Program:
    """Rebuild only demanded work from a checked graph and verified proposals."""
    if type(factors) is not tuple or (factors and not graph.sharing):
        raise VerificationError("VR-PLAN expected a tuple of shared rewrites")
    if not factors:
        # Preserve reference node IDs, including intentionally unshared copies.
        return Program(graph.nodes, graph.roots)

    legal = {f.node: f for f in discover_factors(graph)}
    chosen: dict[int, Factor] = {}
    for f in factors:
        if (
            type(f) is not Factor
            or type(f.node) is not int
            or f.node in chosen
            or not same(legal.get(f.node), f)
        ):
            raise VerificationError("VR-PLAN invalid or repeated derivation")
        chosen[f.node] = legal[f.node]

    nodes: list[Node | Guard] = []
    ids: dict[Node | Guard, int] = {}
    mapped: dict[int, int] = {}

    def emit(step: Node | Guard) -> int:
        # Equal arithmetic can share a result even under different visit orders.
        index = ids.setdefault(step, len(nodes))
        if index == len(nodes):
            nodes.append(step)
        return index

    def visit(i: int) -> int:
        if i in mapped:
            return mapped[i]
        if i in chosen:
            rule = chosen[i]
            checks = tuple(visit(k) for k in rule.checks)
            axis = graph.nodes[rule.left[0]].op.axis

            def operand(side: tuple[int, ...]) -> int:
                args = tuple(mapped[k] for k in side)
                return args[0] if len(args) == 1 else emit(Node(Op("vsub", axis), args))

            args = (operand(rule.left), operand(rule.right))
            result = emit(Node(Op("dot", axis), args))
            if rule.multiplier != 1:
                scale = Op("scale", None, factor=rule.multiplier)
                result = emit(Node(scale, (result,)))
            mapped[i] = emit(Guard((*checks, result)))
        else:
            old = graph.nodes[i]
            mapped[i] = emit(Node(old.op, tuple(visit(k) for k in old.children)))
        return mapped[i]

    # A replaced parent can hide a child unless another field still needs it.
    roots = tuple((address, visit(i)) for address, i in graph.roots)
    if chosen.keys() - mapped.keys():
        raise VerificationError("VR-PLAN unreachable rewrite")
    return Program(tuple(nodes), roots)
