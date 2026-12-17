"""Discover one-dot alternatives inside an authenticated, shared v1 graph."""

from dataclasses import dataclass
from fractions import Fraction

from ._portable_sharing import Graph, Node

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
