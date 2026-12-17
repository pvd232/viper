"""Prepare exact CPU Gram evaluations for authenticated direct dot requests."""

from array import array
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from fractions import Fraction
from math import isqrt

import numpy as np
from numpy.typing import NDArray

from . import _portable_energy as energy
from . import _portable_radix as radix
from . import _portable_sharing as cs
from ._portable_bank import Demand
from ._portable_planning import discover_factors
from ._portable_prepared import source_rows
from ._portable_wide import LIMIT

_EXACT = 1 << 53
_Integers = NDArray[np.int64]
_Rows = tuple[tuple[int, ...], ...]
_Pairs = tuple[tuple[int, int], ...]


@dataclass(frozen=True, slots=True)
class Prices:
    """Relative work units for one ordered panel, independent of legality."""

    integer: int = 128
    native: int = 1
    gather: int = 4
    plane: int = 192
    launch: int = 4096
    regroup: int = 1

    def __post_init__(self) -> None:
        """Require the natural-number prices used by the proof."""
        for v in (
            self.integer,
            self.native,
            self.gather,
            self.plane,
            self.launch,
            self.regroup,
        ):
            if type(v) is not int or v < 0:
                raise ValueError("prices must be nonnegative integers")


@dataclass(frozen=True, slots=True)
class Block:
    """Describe a coordinate group without retaining its operands."""

    width: int
    removed: int
    shift: int
    planes: int
    bound: int
    wide_total: bool


@dataclass(frozen=True, slots=True)
class Decision:
    """Keep checked layouts and scores in their original tie-breaking order."""

    layouts: tuple[tuple[str, tuple[Block, ...]], ...]
    costs: tuple[int, ...]
    winner: int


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
    decision: Decision | None = None
    energies: tuple[energy.Energy, energy.Energy] | None = None
    reduction_costs: tuple[int, int] | None = None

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


def _native(z: _Integers) -> tuple[_Integers, int, int] | None:
    """Try one exact plane, then two centered planes with a common radix."""
    peak = int(np.abs(z).max(initial=0))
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


_Packed = tuple[_Integers, int, int]


_Summary = tuple[tuple[int, ...], NDArray[np.float64 | np.int64] | None]


def _summary(z: _Integers, packed: _Packed) -> _Summary:
    """Price and execute the same guarded column sum for a complete panel."""
    x, k, bound = packed
    n = len(z)
    if n * int(np.abs(z).max(initial=0)) <= LIMIT:
        s = z.sum(axis=0, dtype=np.int64)
        combined = tuple(s.tolist())
    else:
        combined = tuple(sum(col) for col in zip(*z.tolist(), strict=True))
        return combined, None
    if (
        len(x) > 2 * n
        or n * bound > LIMIT
        or max(map(abs, combined), default=0) >= 1 << 62
    ):
        return combined, None
    if k:
        high = (s + (1 << (k - 1))) >> k
        parts = np.stack((high, s - (high << k)))
    else:
        parts = s[None, :]
    # The combined row can need more range than any of its constituents.
    # Widen just this small product. Keep the bank in its original format.
    energy = _norm(parts, int(np.abs(parts).max(initial=0)))
    if energy > LIMIT:
        return combined, None
    dtype = np.float64 if energy <= _EXACT else np.int64
    y = np.frombuffer(parts.astype(dtype).tobytes(), dtype=dtype).reshape(parts.shape)
    return combined, y


def _pair_total(
    rows: _Rows,
    complete: bool,
    summary: _Summary | None,
    x: NDArray[np.float64] | None,
    k: int,
    bound: int,
) -> Callable[[], int] | None:
    """For the complete graph, replace all pair products by row energies."""
    n = len(rows)
    if not complete:
        return None
    if x is None:
        sums = tuple(sum(column) for column in zip(*rows, strict=True))

        def integer_total() -> int:
            whole = sum(v * v for v in sums)
            diagonal = sum(v * v for row in rows for v in row)
            return (whole - diagonal) // 2

        return integer_total

    assert summary is not None
    combined, y = summary

    # Each plane dot is bounded. Combine cross terms in Python integers.
    def many_total() -> int:
        chunks = x.reshape(len(x) // n, n, x.shape[1])[::-1]
        diagonal = 0
        for i, a in enumerate(chunks):
            for j, b in enumerate(chunks[: i + 1]):
                terms = (a[:, None, :] @ b[:, :, None]).astype(np.int64).reshape(-1)
                subtotal = (
                    int(terms.sum()) if n * bound <= LIMIT else sum(terms.tolist())
                )
                diagonal += subtotal << ((i + j) * k + int(i != j))
        return (sum(v * v for v in combined) - diagonal) // 2

    if y is None:
        return many_total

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


_Group = tuple[int, _Integers, _Packed]


def _layouts(z: _Integers | None) -> Iterator[tuple[str, tuple[_Group, ...]]]:
    """Enumerate exact alternatives before consulting any prices."""
    yield "integer", ()
    if z is None:
        return
    packed = _native(z)
    if packed is not None:
        yield "split" if packed[1] else "direct", ((0, z, packed),)
        return

    # A set low bit anywhere in a column limits its lossless right shift.
    masks = np.bitwise_or.reduce(z, axis=0).tolist()
    orders = [(v & -v).bit_length() - 1 if v else 62 for v in masks]
    levels = sorted(set(orders))
    if len(levels) > 1:
        cut = levels[1]
        keep = np.asarray(orders) >= cut
        bulk = np.ascontiguousarray(z[:, keep] >> cut)
        tail = np.ascontiguousarray(z[:, ~keep])
        a, b = _native(bulk), _native(tail)
        if a is not None and b is not None:
            yield "columns", ((cut, bulk, a), (0, tail, b))

    # Shorter dots reduce the norm budget needed by each plane.
    width = z.shape[1]
    for count in (2, 4, 8):
        if count > width:
            break
        tiles: list[_Group] = []
        for tile in np.array_split(z, count, axis=1):
            block = np.ascontiguousarray(tile)
            packed = _native(block)
            if packed is None:
                break
            tiles.append((0, block, packed))
        else:
            yield "tiles", tuple(tiles)
            break

    # Centered digits fit this bound for any signs or accumulation order.
    k = isqrt(_EXACT // width).bit_length()
    if k < 2:
        return
    half = 1 << (k - 1)
    q = z
    digits = []
    while int(np.abs(q).max()) > half:
        high = (q + half) >> k
        digits.append(q - (high << k))
        q = high
    digits.append(q)
    planes = np.concatenate(digits[::-1])
    yield "radix", ((0, z, (planes, k, width * half * half)),)


def _cost(blocks: tuple[Block, ...], n: int, width: int, count: int, p: Prices) -> int:
    """Charge for the Gram products, requested gathers and extra setup."""
    if not blocks:
        return p.integer * count * width
    return (
        sum(
            b.planes**2 * (p.native * n * n * b.width + p.gather * count)
            for b in blocks
        )
        + p.plane * (sum(b.planes for b in blocks) - 1)
        + p.launch * (len(blocks) - 1)
        + (p.regroup * width if any(b.removed for b in blocks) else 0)
        + p.integer * sum(b.width for b in blocks if b.wide_total)
    )


def _compile(
    rows: _Rows, pairs: _Pairs, prices: Prices = Prices()
) -> tuple[int | None, int | None, _Kernel]:
    """Price linear reductions separately from materializing ordered entries."""
    n = len(rows)
    demand = len({(min(i, j), max(i, j)) for i, j in pairs})
    complete = (
        len(pairs) == n * (n - 1) // 2
        and demand == len(pairs)
        and all(i != j for i, j in pairs)
    )
    z = None
    if (
        4 * demand >= n * n
        and max((abs(v) for row in rows for v in row), default=0) < 1 << 62
    ):
        z = np.asarray(rows, dtype=np.int64)
    k, bound, base = _panel(rows, pairs, complete, z, prices)
    if not complete or z is None or not z.size or base.decision is None:
        return k, bound, base

    # A single aggregate may require more precision than the bank.
    if n * int(np.abs(z).max()) > LIMIT:
        return k, bound, base
    pair = energy.difference(
        z.sum(axis=0, dtype=np.int64), z, prices.native, prices.gather
    )
    if pair is None:
        return k, bound, base
    combined, bank, delta = pair

    blocks = base.decision.layouts[base.decision.winner][1]
    # For p planes the diagonal has p*(p+1)/2 distinct products.
    old = (
        sum(
            prices.native * n * b.width * (b.planes + b.planes * (b.planes + 1) // 2)
            + prices.launch * (1 + int(b.planes > 1))
            + prices.integer * b.width * b.wide_total
            for b in blocks
        )
        if blocks
        else prices.integer * z.size
    )
    new = prices.launch + sum(min(v for _, v in a.costs) for a in (bank, combined))
    costs = (old, new)

    def total() -> int:
        # Every unordered pair occurs twice in the square of the column sum.
        return delta() // 2

    if old <= new:
        return k, bound, replace(base, reduction_costs=costs)
    return (
        k,
        bound,
        replace(base, total=total, energies=(bank, combined), reduction_costs=costs),
    )


def _panel(
    rows: _Rows, pairs: _Pairs, complete: bool, z: _Integers | None, prices: Prices
) -> tuple[int | None, int | None, _Kernel]:
    """Select the ordered panel independently of the sum of its entries."""
    n = len(rows)
    options = tuple(_layouts(z))
    summaries = tuple(
        tuple(_summary(z, pack) if complete else None for _, z, pack in groups)
        for _, groups in options
    )
    layouts = tuple(
        (
            name,
            tuple(
                Block(z.shape[1], e, k, len(x) // n, b, s is not None and s[1] is None)
                for (e, z, (x, k, b)), s in zip(groups, aux, strict=True)
            ),
        )
        for (name, groups), aux in zip(options, summaries, strict=True)
    )
    costs = tuple(_cost(bs, n, len(rows[0]), len(pairs), prices) for _, bs in layouts)
    winner = costs.index(min(costs))
    choice = Decision(layouts, costs, winner)
    groups = options[winner][1]
    selected = summaries[winner]
    if len(groups) <= 1:
        packed = groups[0][2] if groups else None
        k, bound, kernel = _fixed(
            rows, pairs, complete, packed, selected[0] if selected else None
        )
        return k, bound, replace(kernel, decision=choice)

    # Each dot uses the scale twice. Combine groups before any nonlinear step.
    parts = tuple(
        (2 * e, _fixed(rows, pairs, complete, packed, s)[2])
        for (e, _, packed), s in zip(groups, selected, strict=True)
    )

    def stream() -> Iterator[int]:
        if len(parts) == 2:
            (s, left), (t, right) = parts
            for a, b in zip(left.stream(), right.stream(), strict=True):
                yield (a << s) + (b << t)
            return
        for values in zip(*(f.stream() for _, f in parts), strict=True):
            yield sum(v << s for v, (s, _) in zip(values, parts, strict=True))

    def total() -> int:
        return sum(f.total() << s for s, f in parts)

    return (
        None,
        max(b.bound for b in layouts[winner][1]),
        _Kernel(stream, total, choice),
    )


def _fixed(
    rows: _Rows,
    pairs: _Pairs,
    complete: bool,
    packed: _Packed | None,
    summary: _Summary | None,
) -> tuple[int | None, int | None, _Kernel]:
    """Bind a previously checked group to its executable kernel."""
    size = len(rows)
    if packed is None:

        def scalar() -> Iterator[int]:
            return (
                sum(a * b for a, b in zip(rows[i], rows[j], strict=True))
                for i, j in pairs
            )

        linear = _pair_total(rows, complete, summary, None, 0, 0)
        return None, None, _Kernel(scalar, linear or (lambda: sum(scalar())))

    z, k, bound = packed
    x = _immutable(z)
    linear = _pair_total(rows, complete, summary, x, k, bound)
    return k, bound, _planes(size, pairs, x, k, bound, linear)


def _immutable(z: _Integers) -> NDArray[np.float64]:
    """Back each exact plane with bytes which cannot be made writable."""
    return np.frombuffer(z.astype(np.float64).tobytes(), dtype=np.float64).reshape(
        z.shape
    )


def _planes(
    size: int,
    pairs: _Pairs,
    x: NDArray[np.float64],
    k: int,
    bound: int,
    linear: Callable[[], int] | None = None,
) -> _Kernel:
    """Bind a fresh request to a validated matrix of digit planes."""
    # Flat gather indices preserve order, repetitions, reversals and diagonals.
    width = len(x)
    base = np.array([i * width + j for i, j in pairs], dtype=np.intp)
    if width > 2 * size:
        # Multiply all digit planes once, then gather only requested positions.
        levels = width // size
        terms = tuple(
            (size * (i * width + j), (2 * levels - 2 - i - j) * k)
            for i in range(levels)
            for j in range(levels)
        )
        indices = base + np.array([t for t, _ in terms], dtype=np.intp)[:, None]

        def many_stream() -> Iterator[int]:
            values = (x @ x.T).take(indices).astype(np.int64).tolist()
            for group in zip(*values, strict=True):
                yield sum(v << s for v, (_, s) in zip(group, terms, strict=True))

        return _Kernel(many_stream, linear or (lambda: sum(many_stream())))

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

    return _Kernel(stream, linear or total)


def _match(request: cs.Request) -> cs.Graph | None:
    """Authenticate first. Leave other expressions to the ordinary evaluator."""
    return _eligible(cs.discover(request))


def _eligible(graph: cs.Graph) -> cs.Graph | None:
    """Recognize the same ordered dot shape for both input transports."""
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
    return graph


def prepare(request: cs.Request, *, prices: Prices = Prices()) -> Gram | None:
    """Retain the full ordered output interface."""
    graph = _match(request)
    return None if graph is None else _full(graph, prices)


def prepare_bank(
    scope: cs.Scope,
    calls: tuple[Demand, ...],
    batches: tuple[str, ...],
    packets: tuple[bytes, ...],
    *,
    prices: Prices = Prices(),
) -> Gram | None:
    """Use the existing exact optimizer after separate bank verification."""
    graph = _eligible(cs.discover_bank(scope, calls, batches, packets))
    return None if graph is None else _full(graph, prices)


def _full(graph: cs.Graph, prices: Prices) -> Gram:
    """Lower the admitted graph once, including the exact fallback."""
    sources, denominator = source_rows(graph)
    index = {node: i for i, node in enumerate(sources)}
    pairs = []
    for _, root in graph.roots:
        a, b = graph.nodes[root].children
        pairs.append((index[a], index[b]))
    k, bound, run = _compile(tuple(sources.values()), tuple(pairs), prices)
    return Gram(tuple(addr for addr, _ in graph.roots), denominator**2, k, bound, run)


def _words(rows: tuple[tuple[int, ...], ...]) -> NDArray[np.uint32]:
    """Pack authenticated native words once per row, with no float round trip."""
    if array("I").itemsize != 4:
        return np.asarray(rows, dtype=np.uint32)
    return np.stack([np.frombuffer(array("I", row), dtype=np.uint32) for row in rows])


def prepare_mean(request: cs.Request, *, uses: int = 1) -> energy.PairMean | None:
    """Prepare only the scalar mean when the caller consumes a complete panel."""
    graph = _match(request)
    if graph is None:
        return None
    if type(uses) is not int or uses < 1:
        raise ValueError("expected uses must be a positive integer")
    sources = {
        i: node.op.source for i, node in enumerate(graph.nodes) if node.op.source
    }
    n = len(sources)
    if (
        n >= 2
        and len(graph.roots) == n * (n - 1) // 2
        and all(len(source.members) == 1 for source in sources.values())
    ):
        # Distinct non-loop edges at this cardinality cover every unordered pair.
        seen = set()
        for _, root in graph.roots:
            a, b = graph.nodes[root].children
            if a == b or a not in sources or b not in sources:
                break
            seen.add((min(a, b), max(a, b)))
        if len(seen) == len(graph.roots):
            words = _words(tuple(s.members[0].words for s in sources.values()))
            selected = energy.prepare32(words, uses)
            if selected is not None:
                return selected
    # No second authentication. Preserve the same graph, roots and full evaluator.
    return energy.PairMean("panel", (), _full(graph, Prices()).mean)


def prepare_dots(
    rows: _Rows, prices: Prices = Prices()
) -> Callable[[_Pairs], Iterator[int]]:
    """Compile immutable operand planes once. Gather fresh ordered products per call."""
    size = len(rows)
    width = len(rows[0])
    peak = max((abs(x) for row in rows for x in row), default=0)
    z = np.asarray(rows, dtype=np.int64) if width and peak < 1 << 62 else None
    # Reuse the exact admissibility checks and adaptive decompositions. Only
    # numeric input planes survive. No previous Gram product is retained.
    options = []
    for _, groups in _layouts(z):
        blocks = tuple(
            Block(a.shape[1], e, k, len(planes) // size, bound, False)
            for e, a, (planes, k, bound) in groups
        )
        packed = tuple(
            (e, _immutable(planes), k, bound) for e, _, (planes, k, bound) in groups
        )
        options.append((blocks, packed))

    def compute(pairs: _Pairs) -> Iterator[int]:
        """Select the layout for this demand and work only on participating rows."""
        if not pairs:
            return iter(())
        order = tuple(dict.fromkeys(i for edge in pairs for i in edge))
        n = len(order)
        _, selected = min(
            options, key=lambda option: _cost(option[0], n, width, len(pairs), prices)
        )
        if not selected:
            return _fixed(rows, pairs, False, None, None)[2].stream()

        # A submatrix retains the original norm bound and exact radix.
        local = {old: i for i, old in enumerate(order)}
        edges = pairs if n == size else tuple((local[i], local[j]) for i, j in pairs)
        parts = []
        for removed, x, k, bound in selected:
            if n != size:
                pick = [i + base for base in range(0, len(x), size) for i in order]
                x = x[pick]
            kernel = _planes(n, edges, x, k, bound)
            parts.append((2 * removed, kernel.stream()))
        if len(parts) == 1 and not parts[0][0]:
            return parts[0][1]
        return (
            sum(v << s for v, (s, _) in zip(values, parts, strict=True))
            for values in zip(*(it for _, it in parts), strict=True)
        )

    return compute


@dataclass(frozen=True, slots=True)
class Ordered:
    """Exact coefficients and addresses stay separate from the numerical bank."""

    addresses: tuple[cs.Address, ...]
    weights: tuple[Fraction, ...]
    batch: radix.Batch

    def evaluate(self) -> tuple[tuple[cs.Address, Fraction], ...]:
        """Produce the reference value and original address of each occurrence."""
        return tuple(
            (addr, w * n / self.batch.denominator)
            for addr, w, n in zip(
                self.addresses, self.weights, self.batch.numerators(), strict=True
            )
        )


def prepare_ordered(
    request: cs.Request, *, uses: int = 1, lanes: int = 8
) -> Ordered | None:
    """Authenticate before lowering. Decline unsupported expressions as a whole.

    This entry point serves callers consuming individual results. prepare_mean
    retains its cheaper complete-panel reduction. Source IDs, never numerical
    equality, determine reuse. The kernel accepts only finite, total inputs.
    """
    graph = cs.discover(request)
    if not graph.roots or any(
        n.op.schema != 1
        or n.op.policy != "exact/binary64-nearest-even"
        or n.op.tag not in ("input", "mean", "dot", "vsub", "add", "sub", "scale")
        for n in graph.nodes
    ):
        return None
    groups: dict[int, radix.Group] = {}
    words: list[tuple[int, ...]] = []
    axes = set()
    for i, node in enumerate(graph.nodes):
        op = node.op
        if op.source is None:
            continue
        members = op.source.members
        if (
            op.tag not in ("input", "mean")
            or not op.axis
            or not members
            or (op.tag == "input" and len(members) != 1)
            or any(len(m.words) != len(op.axis) for m in members)
        ):
            return None
        axes.add(op.axis)
        groups[i] = tuple(range(len(words), len(words) + len(members)))
        words.extend(m.words for m in members)
    if len(axes) != 1:
        return None

    # Only use complete root derivations that the existing discovery pass found.
    rules = {f.node: f for f in discover_factors(graph)}

    def side(i: int) -> tuple[int, ...]:
        node = graph.nodes[i]
        return node.children if node.op.tag == "vsub" else (i,)

    indices: dict[tuple[int, ...], int] = {}
    jobs = []
    weights = []
    for _, root in graph.roots:
        node = graph.nodes[root]
        weight = Fraction(1)
        while node.op.tag == "scale" and node.op.factor is not None:
            weight *= node.op.factor
            root = node.children[0]
            node = graph.nodes[root]
        if node.op.tag == "dot":
            a, b = node.children
            operands = (side(a), side(b))
        elif root in rules:
            rule = rules[root]
            operands = (rule.left, rule.right)
            weight *= rule.multiplier
        else:
            return None
        if any(
            len(t) not in (1, 2) or any(i not in groups for i in t) for t in operands
        ):
            return None
        jobs.append(tuple(indices.setdefault(t, len(indices)) for t in operands))
        weights.append(weight)

    rows = tuple((groups[t[0]], groups[t[1]] if len(t) == 2 else None) for t in indices)
    # Projection authentication has already checked each source word.
    raw = _words(tuple(words)).view(np.float32)
    batch = radix.prepare32(
        raw, rows, np.asarray(jobs, dtype=np.int64), uses=uses, lanes=lanes
    )
    return Ordered(tuple(a for a, _ in graph.roots), tuple(weights), batch)
