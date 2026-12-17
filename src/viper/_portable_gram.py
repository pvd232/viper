"""Prepare exact CPU Gram evaluations for authenticated direct dot requests."""

from collections.abc import Callable, Iterator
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
class Moments:
    """Store exact sufficient statistics in one common unit."""

    count: int
    denominator: int
    first: int
    second: int

    def total(self) -> Fraction:
        """Restore the scale of the sum once."""
        return Fraction(self.first, self.denominator)

    def mean(self) -> Fraction:
        """Include every occurrence in the divisor."""
        return Fraction(self.first, self.count * self.denominator)

    def population_variance(self) -> Fraction:
        """The second moment carries two factors of the common scale."""
        return Fraction(
            self.count * self.second - self.first * self.first,
            (self.count * self.denominator) ** 2,
        )


@dataclass(frozen=True, slots=True)
class _Kernel:
    """Keep extraction and linear reduction bound to the same prepared input."""

    stream: Callable[[], Iterator[int]]
    total: Callable[[], int]

    def __call__(self) -> tuple[int, ...]:
        """Materialize only when the caller requests the individual numerators."""
        return tuple(self.stream())


@dataclass(frozen=True, slots=True)
class Gram:
    """Bind the caller's ordered addresses to one shared exact scale."""

    addresses: tuple[cs.Address, ...]
    denominator: int
    shift: int | None
    norm_bound: int | None
    numerators: _Kernel

    def total(self) -> Fraction:
        """Reduce each quadrant first and reconstruct just one sum."""
        return Fraction(self.numerators.total(), self.denominator)

    def mean(self) -> Fraction:
        """Divide once after the linear reduction."""
        return Fraction(self.numerators.total(), len(self.addresses) * self.denominator)

    def moments(self) -> Moments:
        """Accumulate both integer moments as each requested value is rebuilt."""
        first = second = 0
        for value in self.numerators.stream():
            first += value
            second += value * value
        return Moments(len(self.addresses), self.denominator, first, second)

    def population_variance(self) -> Fraction:
        """Compute an exact population variance from one pass."""
        return self.moments().population_variance()

    def evaluate(self) -> tuple[tuple[cs.Address, Fraction], ...]:
        """Restore the rational scale once for each requested output."""
        return tuple(
            (address, Fraction(value, self.denominator))
            for address, value in zip(
                self.addresses, self.numerators.stream(), strict=True
            )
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


def _pair_total(
    rows: _Rows,
    pairs: _Pairs,
    demand: int,
    x: NDArray[np.float64] | None,
    k: int,
    bound: int,
) -> Callable[[], int] | None:
    """For the complete graph, replace all pair products by row energies."""
    n = len(rows)
    if (
        len(pairs) != n * (n - 1) // 2
        or demand != len(pairs)
        or any(i == j for i, j in pairs)
    ):
        return None

    # Prepare just the column sum. The row energies are computed on every call.
    combined = tuple(sum(column) for column in zip(*rows, strict=True))

    def integer_total() -> int:
        # Keep linear work even if the bank has no safe machine representation.
        whole = sum(v * v for v in combined)
        diagonal = sum(v * v for row in rows for v in row)
        return (whole - diagonal) // 2

    if x is None or n * bound > LIMIT or max(map(abs, combined), default=0) >= 1 << 62:
        return integer_total
    s = np.asarray(combined, dtype=np.int64)
    if k:
        high = (s + (1 << (k - 1))) >> k
        parts = np.stack((high, s - (high << k)))
    else:
        parts = s[None, :]
    # The combined row can need more range than any of its constituents.
    # Widen just this small product. Keep the bank in its original format.
    energy = _norm(parts, int(np.abs(parts).max(initial=0)))
    if energy > LIMIT:
        return integer_total
    dtype = np.float64 if energy <= _EXACT else np.int64
    y = np.frombuffer(parts.astype(dtype).tobytes(), dtype=dtype).reshape(parts.shape)

    def total() -> int:
        # Subtract diagonal energies to leave two copies of each unordered pair.
        whole = (y @ y.T).astype(np.int64)
        diag = (x[:, None, :] @ x[:, :, None]).astype(np.int64).reshape(-1)
        a = int(whole[0, 0]) - int(diag[:n].sum())
        if not k:
            return a // 2
        mixed = (x[:n, None, :] @ x[n:, :, None]).astype(np.int64)
        b = int(whole[0, 1]) - int(mixed.sum())
        c = int(whole[1, 1]) - int(diag[n:].sum())
        return ((a << (2 * k)) + (b << (k + 1)) + c) // 2

    return total


def _compile(rows: _Rows, pairs: _Pairs) -> tuple[int | None, int | None, _Kernel]:
    """Use dense storage only for a dense set of requested unordered pairs."""
    size = len(rows)
    demand = len({(min(i, j), max(i, j)) for i, j in pairs})
    packed = _pack(rows) if 4 * demand >= size * size else None
    if packed is None:

        def scalar() -> Iterator[int]:
            return (
                sum(a * b for a, b in zip(rows[i], rows[j], strict=True))
                for i, j in pairs
            )

        linear = _pair_total(rows, pairs, demand, None, 0, 0)
        return None, None, _Kernel(scalar, linear or (lambda: sum(scalar())))

    z, k, bound = packed
    # Immutable bytes contain operands only. Every call allocates fresh results.
    x = np.frombuffer(z.astype(np.float64).tobytes(), dtype=np.float64).reshape(z.shape)
    # Flat gather indices preserve order, repetitions, reversals and diagonals.
    width = len(z)
    base = np.array([i * width + j for i, j in pairs], dtype=np.intp)
    offsets = (0, size, size * width, size * (width + 1)) if k else (0,)
    take = base + np.array(offsets, dtype=np.intp)[:, None]

    def extract() -> _Integers:
        # Convert only requested entries. Each original block fits exactly.
        return (x @ x.T).take(take).astype(np.int64)

    def stream() -> Iterator[int]:
        planes = extract()
        if not k:
            return iter(planes[0].tolist())
        hi, hl, lh, lo = planes
        # The two cross terms together fit in 54 magnitude bits.
        triples = zip(hi.tolist(), (hl + lh).tolist(), lo.tolist(), strict=True)
        return ((a << (2 * k)) + (b << k) + c for a, b, c in triples)

    narrow = len(pairs) * bound <= LIMIT

    def total() -> int:
        planes = extract()
        # The guard counts requested occurrences, including repeated entries.
        if narrow:
            sums = planes.sum(axis=1, dtype=np.int64).tolist()
        else:
            sums = [sum(row.tolist()) for row in planes]
        if not k:
            return sums[0]
        a, b, c, d = sums
        return (a << (2 * k)) + ((b + c) << k) + d

    complete = _pair_total(rows, pairs, demand, x, k, bound)
    return k, bound, _Kernel(stream, complete or total)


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
