"""Prepare exact CPU Gram evaluations for authenticated direct dot requests."""

from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction
from math import isqrt

import numpy as np
from numpy.typing import NDArray

from . import _portable_sharing as cs
from ._portable_prepared import source_rows
from ._portable_wide import LIMIT

_EXACT = 1 << 53
_Integers = NDArray[np.int64]
_Rows = tuple[tuple[int, ...], ...]
_Pairs = tuple[tuple[int, int], ...]


@dataclass(frozen=True, slots=True)
class Gram:
    """Bind the caller's ordered addresses to one shared exact scale."""

    addresses: tuple[cs.Address, ...]
    denominator: int
    shift: int | None
    norm_bound: int | None
    numerators: Callable[[], tuple[int, ...]]

    def evaluate(self) -> tuple[tuple[cs.Address, Fraction], ...]:
        """Restore the rational scale once for each requested output."""
        return tuple(
            (address, Fraction(value, self.denominator))
            for address, value in zip(self.addresses, self.numerators(), strict=True)
        )


def _norm(x: _Integers, peak: int) -> int:
    """Bound all squared row norms before any conversion to binary64."""
    bound = x.shape[1] * peak * peak
    if bound <= _EXACT or peak > isqrt(_EXACT):
        return bound
    if bound <= LIMIT:
        return int((x * x).sum(axis=1).max())
    # The norm test itself must remain exact on unusually long rows.
    return max(sum(v * v for v in row.tolist()) for row in x)


def _pack(rows: _Rows) -> tuple[_Integers, int, int] | None:
    """Try one exact plane, then two centered planes with a common radix."""
    peak = max((abs(v) for row in rows for v in row), default=0)
    if peak >= 1 << 62:
        return None
    z = np.asarray(rows, dtype=np.int64)
    bound = _norm(z, peak)
    if bound <= _EXACT:
        return z, 0, bound

    # Start near a balanced split. Try remaining feasible shifts if needed.
    bits = peak.bit_length()
    first = (bits + 1) // 2
    for k in (first, *(i for i in range(max(1, bits - 27), 63) if i != first)):
        half = 1 << (k - 1)
        high = (z + half) >> k
        low = z - (high << k)
        lower = _norm(low, int(np.abs(low).max()))
        bound = max(lower, _norm(high, int(np.abs(high).max())))
        if bound <= _EXACT:
            return np.concatenate((high, low)), k, bound
        # Distance to a coarser radix cannot decrease. Smaller shifts
        # remain candidates after the initial balanced trial.
        if k != first and lower > _EXACT:
            break
    return None


def _compile(
    rows: _Rows, pairs: _Pairs
) -> tuple[int | None, int | None, Callable[[], tuple[int, ...]]]:
    """Use dense storage only for a dense set of requested unordered pairs."""
    size = len(rows)
    demand = len({(min(i, j), max(i, j)) for i, j in pairs})
    packed = _pack(rows) if 4 * demand >= size * size else None
    if packed is None:

        def scalar() -> tuple[int, ...]:
            return tuple(
                sum(a * b for a, b in zip(rows[i], rows[j], strict=True))
                for i, j in pairs
            )

        return None, None, scalar

    z, k, bound = packed
    # Immutable bytes contain operands only. Every call allocates fresh results.
    x = np.frombuffer(z.astype(np.float64).tobytes(), dtype=np.float64).reshape(z.shape)
    take = np.array([i * size + j for i, j in pairs], dtype=np.intp)

    def multiply() -> tuple[int, ...]:
        # In one Gram product, the four quadrants are HH, HL, LH and LL.
        g = (x @ x.T).astype(np.int64)
        if not k:
            return tuple(g.take(take).tolist())
        hi = g[:size, :size].take(take).tolist()
        lo = g[size:, size:].take(take).tolist()
        # Convert to integer before adding cross terms. Their sum can exceed 2^53.
        cross = (g[:size, size:] + g[size:, :size]).take(take).tolist()
        return tuple(
            (a << (2 * k)) + (b << k) + c for a, b, c in zip(hi, cross, lo, strict=True)
        )

    return k, bound, multiply


def prepare(request: cs.Request) -> Gram | None:
    """Authenticate first. Leave other expressions to the ordinary evaluator."""
    graph = cs.discover(request)
    if any(
        node.op.schema != 1
        or node.op.policy != "exact/binary64-nearest-even"
        or node.op.tag not in ("input", "mean", "dot")
        for node in graph.nodes
    ):
        return None
    if len({node.op.axis for node in graph.nodes}) != 1:
        return None
    if any(graph.nodes[i].op.tag != "dot" for _, i in graph.roots):
        return None
    sources, denominator = source_rows(graph)
    index = {node: i for i, node in enumerate(sources)}
    pairs = []
    for _, root in graph.roots:
        a, b = graph.nodes[root].children
        pairs.append((index[a], index[b]))
    k, bound, run = _compile(tuple(sources.values()), tuple(pairs))
    return Gram(tuple(addr for addr, _ in graph.roots), denominator**2, k, bound, run)
