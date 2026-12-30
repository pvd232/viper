"""Choose an exact ordered dot kernel after admission. No build at import time.

The graph adapter owns authentication. This module accepts finite binary32 rows,
nonempty mean groups, optional differences and ordered row indices. It has no
knowledge of applications, labels or expected results. See docs/engineering/radix.md.
"""

from __future__ import annotations

import ctypes as ct
import hashlib
import math
import operator
import platform
import sys
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from numpy.typing import NDArray

from . import _subprocess as subprocess
from ._binaries import packaged
from ._portable_planning import Decision
from ._portable_sharing import units
from .evidence import VerificationError

Group = tuple[int, ...]
Row = tuple[Group, Group | None]
Results = NDArray[np.uint64] | tuple[int, ...]
_I64 = (1 << 63) - 1
_I128 = (1 << 127) - 1
_SOURCE = Path(__file__).with_suffix(".c")
_MODES = ("direct", "two", "toom", "wide", "matrix", "sparse")


def _target() -> tuple[Path, list[str]] | None:
    """Allow a missing optional library and restrict the ABI to supported targets."""
    if (
        not _SOURCE.is_file()
        or sys.platform not in ("linux", "darwin")
        or sys.byteorder != "little"
        or ct.sizeof(ct.c_void_p) != 8
    ):
        return None
    flags = [
        "-O3",
        "-ffp-contract=off",
        "-fno-fast-math",
        "-fPIC",
        "-std=c11",
        "-Wall",
        "-Wextra",
        "-Werror",
    ]
    flags += (
        ["-dynamiclib"] if sys.platform == "darwin" else ["-shared", "-pthread", "-lm"]
    )
    digest = hashlib.sha256(_SOURCE.read_bytes() + repr(flags).encode()).hexdigest()
    return (
        _SOURCE.parents[2]
        / "build"
        / "portable-radix"
        / f"{sys.platform}-{platform.machine()}-{digest}.so",
        flags,
    )


def column_lanes(rows: int, width: int, grain: int) -> int:
    """Keep short jobs serial on hosts that spawn fresh pthreads per call."""
    if sys.platform != "darwin":
        grain = max(grain, 1 << 19)
    return min(8, rows, 1 + (rows * width) // grain)


def _build() -> None:
    """Explicit, atomic installation. The next Python process loads this build."""
    target = _target()
    if target is None:
        raise RuntimeError("unsupported native radix host or missing source")
    path, flags = target
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as temp:
        out = Path(temp) / "radix.so"
        subprocess.run(["clang", *flags, str(_SOURCE), "-o", str(out)], check=True)
        out.replace(path)
    print(path)


def _load() -> ct.CDLL | None:
    """Configure every pointer argument before a call can release the GIL."""
    path = packaged("radix.so")
    if path is None:
        target = _target()
        if target is None:
            return None
        path = target[0]
    if not path.is_file():
        return None
    try:
        lib = ct.CDLL(str(path))
        p = ct.c_void_p
        lib.inspect32.argtypes = [p, ct.c_size_t, ct.c_size_t, p]
        lib.inspect32.restype = ct.c_uint32
        lib.mean_bank.argtypes = [p] * 5
        lib.mean_bank.restype = None
        lib.survey.argtypes = [p] * 4
        lib.survey.restype = None
        lib.pack32.argtypes = [p] * 7
        lib.pack32.restype = None
        lib.execute.argtypes = [p] * 6
        lib.execute.restype = None
        lib.moments32.argtypes = [ct.c_size_t] * 3 + [p] * 4
        lib.moments32.restype = None
        lib.digit_products.argtypes = [ct.c_size_t] * 4 + [p] * 3
        lib.digit_products.restype = ct.c_int
        lib.plane_bias.argtypes = [ct.c_size_t, ct.c_size_t, p, p]
        lib.plane_bias.restype = ct.c_int
        lib.planes64.argtypes = [ct.c_size_t] * 3 + [p, p, ct.c_double, p]
        lib.planes64.restype = ct.c_int
        lib.round_columns.argtypes = (
            [ct.c_size_t] * 3 + [ct.c_int] * 2 + [ct.c_double] * 2 + [p] * 5
        )
        lib.round_columns.restype = None
        lib.run_columns.argtypes = [
            p,
            p,
            p,
            ct.c_double,
            ct.c_double,
            ct.c_double,
            ct.c_int,
            p,
            p,
        ]
        lib.run_columns.restype = None
        lib.adaptive_ready.argtypes = []
        lib.adaptive_ready.restype = ct.c_int
        if hasattr(lib, "adaptive_products"):
            size, flag = ct.c_size_t, ct.c_int
            lib.adaptive_products.argtypes = [p, p, p, size, flag, flag]
            lib.adaptive_words.argtypes = [p, p, size, flag, flag]
            lib.adaptive_shift.argtypes = [p, p, size, flag, ct.c_double, ct.c_double]
            lib.adaptive_quotient.argtypes = [p, p, size, flag, p]
            for fn in (
                lib.adaptive_products,
                lib.adaptive_words,
                lib.adaptive_shift,
                lib.adaptive_quotient,
            ):
                fn.restype = flag
        return lib
    except (AttributeError, OSError) as exc:
        # A missing optional build is a capability miss. A selected binary
        # that fails to load or lacks required symbols is a broken installation.
        raise RuntimeError("VR-STOP invalid installed radix library") from exc


_LIB = _load() if __name__ != "__main__" else None


@dataclass(frozen=True, slots=True)
class Layout:
    """One feasible layout. Capacity checks use unbounded Python integers."""

    mode: str
    shift: int = 0
    bulk: int = 0
    bits: int = 1
    digits: int = 1
    bound: int = 0
    workspace: int = 0
    nnz: int = 0
    visits: int = 0

    @property
    def planes(self) -> int:
        """Count symmetric matrix products or polynomial evaluation points."""
        return _planes(self.mode, self.digits)


@dataclass(frozen=True, slots=True)
class Batch:
    """Private operands, fresh numerators per run, one rational unit per batch."""

    decision: Decision[Layout]
    denominator: int
    run: Callable[[], Results]

    def numerators(self) -> Iterator[int]:
        """Decode at the consumer boundary. The last word carries the sign."""
        result = self.run()
        if isinstance(result, tuple):
            return iter(result)
        buf = memoryview(result).cast("B")
        size = result.shape[1] * 8
        return (
            int.from_bytes(buf[i : i + size], "little", signed=True)
            for i in range(0, len(buf), size)
        )

    def values(self, weight: Fraction = Fraction(1)) -> Iterator[Fraction]:
        """Apply the outer rational weight exactly once to each requested result."""
        scale = weight / self.denominator
        return (v * scale for v in self.numerators())


def _digits(peak: int, bits: int, digits: int, toom: bool) -> int:
    """Largest component or sum used by the selected interpolation formula."""
    bounds = []
    for _ in range(digits - 1):
        half = 1 << (bits - 1)
        bounds.append(half)
        peak = (peak + half) >> bits
    bounds.append(peak)
    if toom:
        return bounds[0] + 2 * bounds[1] + 4 * bounds[2]
    return sum(sorted(bounds, reverse=True)[:2])


def _planes(mode: str, digits: int) -> int:
    """Matrix products use the upper triangle. Other products have degree 2d−2."""
    return digits * (digits + 1) // 2 if mode == "matrix" else 2 * digits - 1


def _layouts(
    width: int, count: int, jobs: int, peak: int, orders: NDArray[np.int64], budget: int
) -> Iterator[Layout]:
    """Generate candidates before pricing. Matrix work is quadratic in row count."""
    yield Layout("python")
    if peak >= 1 << 116 or budget <= 0 or not width or not jobs:
        return
    # A bound for the exceptional columns, independent of their signs.
    residual = ((1 << 58) - 1 + (peak >> 58)) ** 2

    def bulk(shift: int) -> int:
        return width if not shift else operator.index(np.count_nonzero(orders >= shift))

    # Prefer one product. If the envelope is too large, restrict this route
    # to columns in which all sources really are divisible by the same power.
    shift = 0
    while peak >> shift > _I64 or width * (peak >> shift) ** 2 > _I128:
        shift += 1
    u = bulk(shift)
    mem = count * (8 * u + 16 * (width - u))
    if u and (width - u) * residual <= _I128 and mem <= budget:
        yield Layout(
            "direct", shift, u, bound=width * (peak >> shift) ** 2, workspace=mem
        )

    # Three-product Karatsuba with two wide dots and byte-sized high digits.
    bits = min(61, math.isqrt(_I128 // width).bit_length() - 1)
    if bits > 0:
        high = peak >> bits
        bound = width * ((1 << bits) - 1 + high) ** 2
        mem = 17 * width * count
        if (
            high <= 127
            and width * high**2 < 1 << 31
            and bound <= _I128
            and mem <= budget
        ):
            yield Layout("wide", 0, width, bits, 2, bound, mem)
    # Choose a radix from the reduction length, not a fixture-specific exponent.
    base = min(29, math.isqrt(_I64 // width).bit_length() - 1)
    for mode, d in (("two", 2), ("toom", 3)):
        t = _planes(mode, d)
        bits = base - int(mode == "toom")
        if bits < 1:
            continue
        shift = 0
        while True:
            m = _digits(peak >> shift, bits, d, mode == "toom")
            if m < 1 << 31 and width * m * m <= _I64:
                break
            if shift >= peak.bit_length():
                break
            shift += 1
        u = bulk(shift)
        mem = count * (4 * t * u + 16 * (width - u))
        if (
            u
            and m < 1 << 31
            and width * m * m <= _I64
            and (width - u) * residual <= _I128
            and mem <= budget
        ):
            yield Layout(mode, shift, u, bits, d, width * m * m, mem)

    # Dense Gram candidate only. Require an exact product envelope for each
    # plane before converting a single value to double. Cap allocation upfront.
    bits = min(29, math.isqrt(((1 << 53) - 1) // width).bit_length() - 1)
    if bits < 1 or count * count > 4 * jobs:
        return
    for d in range(1, 5):
        t = _planes("matrix", d)
        m = _digits(peak, bits, d, False)
        mem = 8 * t * (count * width + count * count + 3 * jobs)
        if m < 1 << 31 and width * m * m < 1 << 53 and mem <= budget:
            yield Layout("matrix", 0, width, bits, d, width * m * m, mem)
            break


def _sparse_shift(
    width: int, count: int, peak: int, budget: int, layouts: tuple[Layout, ...]
) -> int:
    """Smallest safe shift for a signed quotient dot. Zero skips the survey."""
    if peak >= 1 << 116 or budget < count * (8 * width + 8):
        return 0
    if any(z.mode == "direct" and 32 * (width - z.bulk) <= width for z in layouts):
        return 0  # A short whole-column tail is already cheap.
    cap = min(_I64, math.isqrt(_I128 // width))
    if peak <= cap:
        return 0
    shift = ((peak - 1) // cap).bit_length()
    if shift > 62:
        return 0
    q = (peak + (1 << shift) - 1) >> shift
    low = (1 << shift) - 1
    # The sum of BOTH signed cross terms must fit before exact recombination.
    if max(2 * width * q * low, width * low**2) > _I128:
        return 0
    return shift


def _price(x: Layout, width: int, count: int, jobs: int, uses: int) -> int:
    """Integer work units. Preparation is charged once and output work per use."""
    if x.mode == "python":
        return 20000 * width * (count + uses * jobs)
    if x.mode == "sparse":
        # Every ordered use of a row visits its residuals, including self pairs.
        return 270 * count * width + uses * (
            jobs * (102 * width + 900) + 220 * x.visits
        )
    if x.mode == "matrix":
        return x.planes * (
            600 * count * width + uses * (15 * count * count * width + 1200 * jobs)
        )
    prep, mac = {
        "direct": (100, 100),
        "two": (1200, 90),
        "toom": (1750, 155),
        "wide": (210, 210),
    }[x.mode]
    return prep * count * width + uses * jobs * (
        mac * x.bulk + 400 * (width - x.bulk) + 300 * x.planes
    )


def _choose(
    layouts: tuple[Layout, ...], width: int, count: int, jobs: int, uses: int
) -> Decision[Layout]:
    """Stable minimum of a nonempty checked list, including the reference."""
    costs = tuple(_price(x, width, count, jobs, uses) for x in layouts)
    return Decision.choose(layouts, costs)


def _validate(
    rows: Sequence[Row], count: int
) -> tuple[tuple[Group, ...], list[int], int]:
    """Intern mean addresses, preserving repetitions, differences and source order."""
    ids: dict[Group, int] = {}
    take = []
    for a, b in rows:
        if not a:
            raise ValueError("empty source")
        for group in (a, b):
            if group is None:
                take.append(-1)
                continue
            if (
                type(group) is not tuple
                or not group
                or any(type(i) is not int or not 0 <= i < count for i in group)
            ):
                raise ValueError("invalid mean members")
            take.append(ids.setdefault(group, len(ids)))
    lengths = tuple(len(g) for g in ids)
    return tuple(ids), take, math.lcm(*lengths)


def _reference(
    raw: NDArray[np.float32],
    groups: tuple[Group, ...],
    take: list[int],
    pairs: NDArray[np.int64],
    lcm: int,
    plan: Decision[Layout],
) -> Batch:
    """Portable arbitrary precision for every finite binary32 exponent."""
    words = raw.view(np.uint32)
    sums = []
    for g in groups:
        factor = lcm // len(g)
        selected = words[list(g)].tolist()
        sums.append(
            tuple(sum(map(units, col)) * factor for col in zip(*selected, strict=True))
        )
    values = []
    for a, b in zip(take[::2], take[1::2], strict=True):
        values.append(
            sums[a]
            if b < 0
            else tuple(x - y for x, y in zip(sums[a], sums[b], strict=True))
        )
    jobs = tuple(map(tuple, pairs.tolist()))

    def run() -> tuple[int, ...]:
        return tuple(
            sum(x * y for x, y in zip(values[i], values[j], strict=True))
            for i, j in jobs
        )

    return Batch(plan, (lcm << 149) ** 2, run)


def _native(
    lib: ct.CDLL,
    raw: NDArray[np.float32],
    groups: tuple[Group, ...],
    take: list[int],
    pairs: NDArray[np.int64],
    lcm: int,
    k: int,
    peak: int,
    orders: NDArray[np.int64],
    decision: Decision[Layout],
    lanes: int,
    shift: int,
    budget: int,
    uses: int,
) -> Batch:
    """Pack only the winner. All borrowed pointers have private, live owners."""
    n = raw.shape[1]
    r = len(take) // 2
    words = max(2, ((n * peak**2).bit_length() + 64) // 64)
    # Shared survey metadata. Fill in the physical layout after pricing.
    cfg = np.array(
        [n, len(groups), r, lanes, lcm, k, 1, n, shift, 1, 0, words, len(pairs)],
        np.int64,
    )
    ends = np.empty(len(groups) + 1, np.int64)
    ends[0] = 0
    np.cumsum(tuple(map(len, groups)), dtype=np.int64, out=ends[1:])
    members = np.fromiter((i for g in groups for i in g), np.int64, count=int(ends[-1]))
    route = np.array(take, np.int64)
    bank = np.empty((len(groups), n, 2), np.uint64)
    if bank.ctypes.data % 16:
        return _reference(
            raw,
            groups,
            take,
            pairs,
            lcm,
            Decision.choose((Layout("python"),), (decision.costs[0],)),
        )
    lib.mean_bank(*(v.ctypes.data for v in (raw, cfg, ends, members, bank)))
    entries = low_size = 0
    counts = np.empty(0, np.int64)
    if shift:
        counts = np.empty(r, np.int64)
        lib.survey(*(v.ctypes.data for v in (cfg, route, bank, counts)))
        nnz = int(counts.sum())
        entries = r + 1 + nnz
        # Round the number of bytes per remainder to 1, 2, 4 or 8.
        low_size = r * n * (1 << ((shift - 1) // 8).bit_length())
        mem = 8 * (r * n + entries) + 9 * r + low_size
        if mem <= budget and 8 * (r + pairs.size) <= budget:
            # Each dimension and the number of jobs are strictly below 2^31.
            visits = int(counts[pairs].sum())
            q = (peak + (1 << shift) - 1) >> shift
            option = Layout(
                "sparse",
                shift,
                n,
                bound=n * q * q,
                workspace=mem,
                nnz=nnz,
                visits=visits,
            )
            decision = _choose((*decision.options, option), n, r, len(pairs), uses)
    x = decision.selected
    if x.mode == "python":
        del bank
        return _reference(raw, groups, take, pairs, lcm, decision)
    cfg[6:11] = (x.bits, x.bulk, x.shift, x.digits, _MODES.index(x.mode))
    sparse = x.mode == "sparse"
    if sparse:
        cols = np.empty(0, np.int64)
    else:
        counts = None
        aligned = orders >= x.shift
        cols = np.concatenate(
            (np.flatnonzero(aligned), np.flatnonzero(~aligned))
        ).astype(np.int64, copy=False)
        if int(aligned.sum()) != x.bulk:
            raise RuntimeError("inconsistent partition")
    wide = x.mode == "wide"
    dtype = {
        "direct": np.int64,
        "wide": np.int64,
        "sparse": np.int64,
        "two": np.int32,
        "toom": np.int32,
        "matrix": np.float64,
    }[x.mode]
    data = np.empty((2 if wide else x.planes, r, x.bulk), dtype=dtype)
    if counts is not None:
        tail = np.empty(entries, np.int64)
        tail[0] = 0
        np.cumsum(counts, dtype=np.int64, out=tail[1 : r + 1])
        top = np.empty(r + low_size, np.int8)
    else:
        tail = np.empty((2, r, n - x.bulk), np.int64)
        top = np.empty((r, x.bulk) if wide else (0, 0), np.int8)
    lib.pack32(*(v.ctypes.data for v in (cfg, route, bank, cols, data, tail, top)))
    if sparse and np.any(top[:r]):
        raise RuntimeError("inconsistent residual support")
    owners = (cfg, pairs, tail, data, top)
    for v in owners:
        v.flags.writeable = False
    c, p, t, d, h = (v.ctypes.data for v in owners)

    def run() -> NDArray[np.uint64]:
        # Ownership must span the foreign call even after this frame returns.
        with_owners = owners
        out = np.empty((len(pairs), words), np.uint64)
        if x.mode == "matrix":
            # Gather after GEMM so arbitrary order, reversal and duplication survive.
            gram = data @ data.swapaxes(1, 2)
            gathered = np.ascontiguousarray(
                gram[:, pairs[:, 0], pairs[:, 1]], dtype=np.int64
            )
            lib.execute(c, p, t, gathered.ctypes.data, h, out.ctypes.data)
        else:
            lib.execute(c, p, t, d, h, out.ctypes.data)
        del with_owners
        return out

    return Batch(decision, (lcm << k) ** 2, run)


def prepared_panel(
    rows: tuple[tuple[int, ...], ...],
    pairs: tuple[tuple[int, int], ...],
    denominator: int,
    lanes: int,
) -> Batch | None:
    """Schedule integer products on an authenticated panel."""
    lib = _LIB
    if lib is None or not rows or not rows[0] or not pairs:
        return None
    n = len(rows[0])
    if (
        type(lanes) is not int
        or not 1 <= lanes <= 32
        or type(denominator) is not int
        or denominator <= 0
        or max(n, len(rows), len(pairs)) >= 1 << 31
        or any(len(row) != n for row in rows)
        or any(
            len(edge) != 2
            or any(type(i) is not int or not 0 <= i < len(rows) for i in edge)
            for edge in pairs
        )
    ):
        raise VerificationError("invalid packed dot schedule")
    # Every product, partial sum and reordered sum is within this same envelope.
    peak = max(abs(x) for row in rows for x in row)
    bound = n * peak**2
    if peak > _I64 or bound > _I128:
        return None
    data = np.asarray(rows, dtype=np.int64)
    edges = np.asarray(pairs, dtype=np.int64)
    # Small schedules stay serial. Dispatch only independent disjoint ranges.
    parts = min(lanes, len(pairs), max(1, n * len(pairs) // 65536))
    meta = np.array(
        [
            n,
            len(rows),
            len(rows),
            parts,
            1,
            0,
            1,
            n,
            0,
            1,
            _MODES.index("direct"),
            2,
            len(pairs),
        ],
        np.int64,
    )
    for owner in (data, edges, meta):
        owner.flags.writeable = False
    layout = Layout("direct", bulk=n, bound=bound, workspace=data.nbytes + edges.nbytes)
    decision = Decision.choose((layout,), (n * len(pairs),))

    def run() -> NDArray[np.uint64]:
        # Direct plans have no tail, high plane or borrowed caller metadata.
        out = np.empty((len(edges), 2), np.uint64)
        lib.execute(
            meta.ctypes.data,
            edges.ctypes.data,
            None,
            data.ctypes.data,
            None,
            out.ctypes.data,
        )
        return out

    return Batch(decision, denominator, run)


def prepare32(
    raw: NDArray[np.float32],
    rows: Sequence[Row],
    pairs: NDArray[np.int64],
    *,
    uses: int = 1,
    lanes: int = 8,
    workspace: int = 512 << 20,
) -> Batch:
    """Lower already admitted rows. Invalid inputs fail before any native dispatch.

    rows[i] represents mean(left) minus mean(right), or just mean(left) if the
    right group is None. Pairs index those rows in the original output order.
    Workspace bounds the native bank, planes, output and matrix intermediates.
    """
    if (
        type(uses) is not int
        or uses < 1
        or type(lanes) is not int
        or not 1 <= lanes <= 32
    ):
        raise ValueError("positive integer uses and 1..32 lanes required")
    if type(workspace) is not int or not 0 <= workspace <= sys.maxsize:
        raise ValueError("invalid workspace")
    if (
        type(raw) is not np.ndarray
        or raw.ndim != 2
        or raw.dtype != np.dtype(np.float32)
    ):
        raise TypeError("expected native binary32 source matrix")
    if (
        type(pairs) is not np.ndarray
        or pairs.dtype != np.dtype(np.int64)
        or pairs.ndim != 2
        or pairs.shape[1] != 2
    ):
        raise TypeError("expected signed int64 pair matrix")
    # One immutable view for the bound scan AND the packing pass. A read-only
    # NumPy view can still have a writable parent, so check its ultimate owner.
    owner: object = raw
    while type(owner) is np.ndarray:
        owner = owner.base
    if type(owner) is not bytes or not raw.flags.c_contiguous or not raw.flags.aligned:
        raw = np.frombuffer(raw.tobytes(), dtype=np.float32).reshape(raw.shape)
    else:
        raw = raw.view()  # keep private shape metadata for this immutable storage
    pairs = pairs.copy(order="C")
    groups, take, lcm = _validate(rows, raw.shape[0])
    width = raw.shape[1]
    r = len(take) // 2
    if pairs.size and (pairs.min() < 0 or pairs.max() >= r):
        raise IndexError("row outside prepared bank")
    jobs = len(pairs)
    lib = _LIB
    baseline = _choose((Layout("python"),), width, r, jobs, uses)
    if (
        lib is None
        or not width
        or not jobs
        or lcm > _I64
        or max(raw.shape[0], width, jobs, r, len(groups)) >= 1 << 31
        or 16 * len(groups) * width > workspace
    ):
        if not np.isfinite(raw).all():
            raise VerificationError("VR-MAP invalid binary32")
        return _reference(raw, groups, take, pairs, lcm, baseline)
    floors = np.empty(width, np.uint32)
    word = int(lib.inspect32(raw.ctypes.data, len(raw), width, floors.ctypes.data))
    # units rejects infinity and NaN. The absolute maximum word catches either.
    k = max(0, 150 - int(floors.min()))
    peak = (
        (units(word) >> (149 - k)) * lcm * (2 if any(i >= 0 for i in take[1::2]) else 1)
    )
    orders = floors.astype(np.int64) + k - 150
    words = max(2, ((width * peak**2).bit_length() + 64) // 64)
    budget = workspace - 16 * len(groups) * width - 8 * jobs * words
    layouts = tuple(_layouts(width, r, jobs, peak, orders, budget))
    decision = _choose(layouts, width, r, jobs, uses)
    shift = _sparse_shift(width, r, peak, budget, layouts)
    if decision.selected.mode == "python" and not shift:
        return _reference(raw, groups, take, pairs, lcm, decision)
    return _native(
        lib,
        raw,
        groups,
        take,
        pairs,
        lcm,
        k,
        peak,
        orders,
        decision,
        lanes,
        shift,
        budget,
        uses,
    )


if __name__ == "__main__":
    _build()
