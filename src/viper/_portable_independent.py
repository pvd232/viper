"""Check the original graph once per audit, independently of physical rewrites.

All bounds are exact fractions. The source is an authenticated binary32 word,
including inside a mean. No operator accepts a worker-provided enclosure.
"""

from __future__ import annotations

import struct
from fractions import Fraction
from functools import cache
from typing import TypeAlias

from pydantic import StrictBool, StrictInt

from . import _portable_sharing as sharing
from ._portable_types import ExactFields, FieldBits
from .evidence import VerificationError

_Range: TypeAlias = tuple[Fraction, Fraction]
_Row: TypeAlias = tuple[_Range, ...]
_Ratio: TypeAlias = tuple[StrictInt, StrictInt]
_Decision: TypeAlias = tuple[_Ratio, _Ratio, StrictBool]
# Shift, distinct bounded nodes, distinct refined nodes, per-root intervals.
Audit: TypeAlias = tuple[StrictInt, StrictInt, StrictInt, tuple[_Decision, ...]]


def block(integer: int, shift: int) -> tuple[int, int]:
    """Floor towards minus infinity. A zero shift retains every input bit."""
    if type(shift) is not int or shift < 0:
        raise VerificationError("VR-INDEPENDENT invalid block shift")
    low = (integer >> shift) << shift
    return low, low + (1 << shift) - 1


def _times(a: _Range, b: _Range) -> _Range:
    products = tuple(x * y for x in a for y in b)
    return min(products), max(products)


def _sum(terms: _Row, divisor: int = 1) -> _Range:
    if divisor <= 0:
        raise VerificationError("VR-INDEPENDENT nonpositive denominator")
    return (
        sum((a for a, _ in terms), Fraction()) / divisor,
        sum((b for _, b in terms), Fraction()) / divisor,
    )


def _step(op: sharing.Op, args: tuple[_Row, ...], shift: int) -> _Row:
    if op.source and op.tag in ("mean", "input"):
        rows = op.source.members
        if not rows or (op.tag == "input" and len(rows) != 1):
            raise VerificationError("VR-INDEPENDENT invalid group")
        return tuple(
            _sum(
                tuple(
                    (Fraction(lo), Fraction(hi))
                    for w in cells
                    for lo, hi in (block(sharing.units(w), shift),)
                ),
                len(rows) << 149,
            )
            for cells in zip(*(m.words for m in rows), strict=True)
        )
    if op.tag == "scale" and op.factor is not None:
        ((x,),) = args
        return (_times(x, (op.factor, op.factor)),)
    a, b = args
    pairs = zip(a, b, strict=True)
    if op.tag == "dot":
        return (_sum(tuple(_times(x, y) for x, y in pairs)),)
    if op.tag in ("vsub", "sub"):
        return tuple((x[0] - y[1], x[1] - y[0]) for x, y in pairs)
    if op.tag == "add":
        return tuple((x[0] + y[0], x[1] + y[1]) for x, y in pairs)
    raise VerificationError("VR-INDEPENDENT unknown operation")


def _decision(x: Fraction) -> tuple[int, int] | None:
    try:
        word = int.from_bytes(struct.pack(">d", float(x)), "big")
    except OverflowError:
        return None
    return word, (x > 0) - (x < 0)


def audit(
    graph: sharing.Graph,
    exact: ExactFields,
    output: FieldBits,
    *,
    shift: int = 64,
) -> Audit:
    """Recover only ambiguous dependencies, keeping the two caches local."""
    block(0, shift)
    bounded: list[_Row] = []
    for node in graph.nodes:
        args = tuple(bounded[i] for i in node.children)
        bounded.append(_step(node.op, args, shift))

    @cache
    def refine(index: int) -> sharing.Value:
        node = graph.nodes[index]
        return sharing.compute(node.op, tuple(refine(i) for i in node.children))

    decisions: list[_Decision] = []
    if len(exact) != len(graph.roots) or len(output) != len(exact):
        raise VerificationError("VR-INDEPENDENT incomplete output")
    for (address, i), (name, q), (label, bits) in zip(
        graph.roots, exact, output, strict=True
    ):
        ((low, high),) = bounded[i]
        want = bits, (q > 0) - (q < 0)
        if name != address.name or label != name or not low <= q <= high:
            raise VerificationError("VR-INDEPENDENT wrong root or enclosure")
        first, last = _decision(low), _decision(high)
        retry = first is None or first != last
        if retry:
            value = refine(i)
            if not isinstance(value, Fraction) or value != q:
                raise VerificationError("VR-INDEPENDENT failed refinement")
            first = _decision(value)
        if first != want:
            raise VerificationError("VR-INDEPENDENT changed word or sign")
        decisions.append((low.as_integer_ratio(), high.as_integer_ratio(), retry))
    return shift, len(bounded), refine.cache_info().misses, tuple(decisions)


def packet(audit: Audit, exact: ExactFields, words: FieldBits) -> list[object]:
    """Send the same bounds, decisions and original exact claims to Lean."""
    return [
        (q.as_integer_ratio(), (lo, (hi, (bits, ((q > 0) - (q < 0), retry)))))
        for (_, q), (_, bits), (lo, hi, retry) in zip(
            exact, words, audit[3], strict=True
        )
    ]
