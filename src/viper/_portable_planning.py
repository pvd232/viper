"""Build one-dot alternatives inside an authenticated, shared v1 graph."""

from dataclasses import dataclass
from fractions import Fraction
from itertools import chain, combinations, islice
from typing import Generic, Self, TypeVar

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


@dataclass(frozen=True, slots=True)
class Candidate:
    """Pair a reachable derivation with the program it actually constructs."""

    factors: tuple[Factor, ...]
    program: Program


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

    option = _build(graph, chosen)
    if len(option.factors) != len(chosen):
        raise VerificationError("VR-PLAN unreachable rewrite")
    return option.program


def _build(graph: Graph, chosen: dict[int, Factor]) -> Candidate:
    """Lower discovered rules and report only those reached from a root."""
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
    used = tuple(rule for i, rule in chosen.items() if i in mapped)
    return Candidate(used, Program(tuple(nodes), roots))


# Bound the number of graphs built independently of coefficients and prices.
MAX_TRIALS = 32


def candidates(graph: Graph) -> tuple[Candidate, ...]:
    """Try the reference, all reachable rewrites, then subsets by size."""
    reference = Candidate((), Program(graph.nodes, graph.roots))
    rules = discover_factors(graph) if graph.sharing else ()
    if not rules:
        return (reference,)

    # The combined trial also covers large groups of independent matches.
    subsets = (s for n in range(1, len(rules)) for s in combinations(rules, n))
    trials = chain((rules,), islice(subsets, MAX_TRIALS - 2))
    unique: dict[tuple[Factor, ...], Candidate] = {(): reference}
    for trial in trials:
        option = _build(graph, {f.node: f for f in trial})
        unique.setdefault(option.factors, option)
    return tuple(unique.values())


@dataclass(frozen=True, slots=True)
class Prices:
    """Integer work units per dot coordinate, difference coordinate and scalar."""

    dot: int = 2
    vsub: int = 1
    scalar: int = 1

    def __post_init__(self) -> None:
        """Exclude negative weights, floating point values and boolean aliases."""
        if any(type(x) is not int or x < 0 for x in (self.dot, self.vsub, self.scalar)):
            raise VerificationError("VR-PLAN invalid prices")

    def work(self, step: Node | Guard) -> int:
        """Charge the lowered arithmetic and one read per source element."""
        if isinstance(step, Guard):
            return 0
        op = step.op
        width = len(op.axis or ())
        if op.tag == "dot":
            return width * self.dot
        if op.tag == "vsub":
            return width * self.vsub
        if op.tag in ("add", "sub", "scale"):
            return self.scalar
        if op.source and op.tag in ("input", "mean"):
            reads = width * len(op.source.members)
            # A mean adds each element starting from zero, then divides once.
            return reads if op.tag == "input" else reads + (reads + width) * self.scalar
        raise VerificationError("VR-PLAN unpriced operation")


def _cost(program: Program, prices: Prices, epochs: tuple[int, ...]) -> int:
    """Count each shared operation once between successive cache flushes."""
    if not epochs:
        return sum(prices.work(node) for node in program.nodes)

    # A bit per cache lifetime. Union counts overlapping demands only once.
    masks = [0] * len(program.nodes)
    for address, root in program.roots:
        masks[root] |= 1 << epochs[address.call]
    total = 0
    for i in reversed(range(len(program.nodes))):
        step = program.nodes[i]
        total += masks[i].bit_count() * prices.work(step)
        for child in step.children:
            masks[child] |= masks[i]
    return total


_Option = TypeVar("_Option")


@dataclass(frozen=True, slots=True)
class Decision(Generic[_Option]):
    """Record what actually ran, including its position in the candidate list.

    Replay compares the submitted winner with a fresh choice. Deriving the
    submitted index from the costs would mask a worker that used another plan.
    """

    options: tuple[_Option, ...]
    costs: tuple[int, ...]
    winner: int

    @classmethod
    def choose(cls, options: tuple[_Option, ...], costs: tuple[int, ...]) -> Self:
        """Select the first minimum without dropping repeated candidates."""
        if not options or len(options) != len(costs):
            raise ValueError("expected one cost per candidate")
        return cls(options, costs, costs.index(min(costs)))

    @property
    def selected(self) -> _Option:
        """Follow the recorded occurrence, even when two candidates agree."""
        return self.options[self.winner]


def choose(
    graph: Graph, prices: Prices, epochs: tuple[int, ...] = ()
) -> Decision[Candidate]:
    """Freeze eligibility first. The earliest minimum wins, reference first."""
    options = candidates(graph)
    if type(prices) is not Prices:
        raise VerificationError("VR-PLAN invalid cost profile")
    costs = tuple(_cost(option.program, prices, epochs) for option in options)
    return Decision.choose(options, costs)
