"""Prepare exact sums of squares for integer operands of any shape."""

import ctypes as ct
import hashlib
import platform
import sys
from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from numpy.typing import NDArray

from . import _subprocess as subprocess
from ._binaries import packaged
from .evidence import VerificationError

_SOURCE = Path(__file__).with_suffix(".c")
_U64 = (1 << 64) - 1
_Result = ct.c_uint64 * 2


class _Job(ct.Structure):
    """Hold the native arguments and retain every array backing a pointer."""

    _fields_ = [
        ("first", ct.c_void_p),
        ("second", ct.c_void_p),
        ("scales", ct.c_void_p),
        ("count", ct.c_uint64),
        ("batch", ct.c_uint64),
        ("shift", ct.c_uint64),
    ]
    owners: tuple[ct.c_void_p, ...]


def _target() -> tuple[Path, list[str]] | None:
    """Keep optional machine code in the checkout's ignored build directory."""
    if not _SOURCE.is_file() or sys.platform not in ("darwin", "linux"):
        return None
    flags = ["-O3", "-std=c11", "-fPIC"]
    machine = platform.machine()
    if sys.platform == "darwin":
        flags += ["-dynamiclib"]
    else:
        flags += ["-ffreestanding", "-nostdlib", "-shared", "-fuse-ld=lld"]
        cpu = Path("/proc/cpuinfo")
        if machine == "x86_64" and cpu.is_file() and "avx2" in cpu.read_text().split():
            flags += ["-mavx2"]
    key = hashlib.sha256(_SOURCE.read_bytes() + repr(flags).encode()).hexdigest()
    root = _SOURCE.parents[2] / "build" / "portable-energy"
    return root / f"{sys.platform}-{machine}-{key}.so", flags


def _build() -> None:
    """Explicit build only. Ordinary imports never invoke the compiler."""
    target = _target()
    if target is None:
        raise RuntimeError("This host has no local energy build target")
    path, flags = target
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as directory:
        tmp = Path(directory) / "energy.so"
        subprocess.run(["clang", *flags, str(_SOURCE), "-o", str(tmp)], check=True)
        tmp.replace(path)
    print(path)


def _load() -> ct.CDLL | None:
    """An absent accelerator leaves the existing exact evaluator in place."""
    path = packaged("energy.so")
    if path is None:
        target = _target()
        if target is None:
            return None
        path = target[0]
    if not path.is_file():
        return None
    lib = ct.CDLL(str(path))
    lib.energies.argtypes = [
        ct.POINTER(_Job),
        ct.POINTER(_Job),
        ct.POINTER(ct.c_uint64),
    ]
    lib.energies.restype = None
    ptr, size, word = ct.c_void_p, ct.c_uint64, ct.c_uint32
    lib.span32.argtypes = [ptr, size]
    lib.span32.restype = word
    lib.prefix32.argtypes = [ptr, size, size, word, ptr, ptr]
    lib.prefix32.restype = None
    lib.pack32.argtypes = [ptr, size, size, word, ptr, ptr, ptr]
    lib.pack32.restype = None
    lib.products.argtypes = [ptr, ptr, size, size, ptr, ptr, size, ptr, size]
    lib.products.restype = None
    return lib


_LIB = _load() if __name__ != "__main__" else None


def _mode(costs: tuple[tuple[str, int], ...]) -> str:
    """Preserve first-minimum order. The panel fallback has no native estimates."""
    return min(costs, key=lambda item: item[1])[0] if costs else "panel"


@dataclass(frozen=True, slots=True)
class Energy:
    """Keep the selected layout, safety bounds and immutable operands."""

    count: int
    batch: int
    digit: int
    bound: int
    costs: tuple[tuple[str, int], ...]
    run: Callable[[], int]

    @property
    def mode(self) -> str:
        """Read the route selected by the same ordering used at preparation."""
        return _mode(self.costs)


def _ptr(values: NDArray) -> ct.c_void_p:
    """Own an aligned, contiguous copy for the lifetime of the native pointer."""
    frozen = np.frombuffer(values.tobytes(), dtype=values.dtype)
    if not frozen.flags.aligned:
        frozen = frozen.copy()
    return frozen.ctypes.data_as(ct.c_void_p)


def prepare(values: NDArray[np.int64], native: int, fold: int) -> Energy | None:
    """Prepare an independent sum of squares without exposing native pointers."""
    item = _plan(values, native, fold)
    return item[0] if item else None


def _plan(
    values: NDArray[np.int64], native: int, fold: int
) -> tuple[Energy, _Job] | None:
    """Price a single scaled limb and a fused two-limb expansion independently."""
    if any(type(v) is not int or v < 0 for v in (native, fold)):
        raise ValueError("prices must be nonnegative integers")
    lib = _LIB
    if lib is None or type(values) is not np.ndarray or values.dtype != np.int64:
        return None
    n = values.size
    peak = max(-int(values.min(initial=0)), int(values.max(initial=0)))
    bound = n * peak * peak
    if not n or peak >= 1 << 62 or bound >= 1 << 128:
        return None
    # Squaring erases the sign. A balanced split bounds both unsigned limbs.
    z = np.abs(values).reshape(-1)
    k = max(1, (peak.bit_length() + 1) // 2)
    digit = (1 << k) - 1
    batch = min(n, _U64 // (digit * digit))
    costs = [("fused", 5 * n * native + fold * ((n + batch - 1) // batch))]

    # The lowest set bit is a power of two, exactly representable in binary64.
    # Zero can use any scale. Keep zero in the unshifted group.
    shifts = (np.frexp(z & -z)[1].clip(min=1) - 1).astype(np.uint8)
    odd = z >> shifts
    top = max(1, int(odd.max()))
    compact = None
    if top < 1 << 32:
        limit = min(n, _U64 // (top * top))
        counts = np.bincount(shifts)
        groups = np.flatnonzero(counts)
        lengths = counts[groups]
        chunks = sum((v + limit - 1) // limit for v in lengths.tolist())
        compact = limit, lengths, groups
        costs.append(("compact", 2 * n * native + fold * chunks))

    estimates = tuple(costs)
    if _mode(estimates) == "compact":
        assert compact is not None
        limit, lengths, groups = compact
        digit, batch = top, limit
        order = shifts.argsort(kind="stable")
        operands = (
            _ptr(odd[order].astype(np.uint32)),
            _ptr(np.cumsum(lengths, dtype=np.uint64)),
            _ptr(groups.astype(np.uint8)),
        )
        job = _Job(*operands, len(groups), batch, 0)
    else:
        operands = (
            _ptr((z >> k).astype(np.uint32)),
            _ptr((z & digit).astype(np.uint32)),
        )
        job = _Job(*operands, None, n, batch, k)

    # ctypes copies addresses into a structure. Keep the original owners alive.
    job.owners = operands
    evaluate = lib.energies

    def run() -> int:
        out = _Result()
        evaluate(job, None, out)
        return (out[1] << 64) + out[0]

    return Energy(n, batch, digit, bound, estimates, run), job


def difference(
    left: NDArray[np.int64], right: NDArray[np.int64], native: int, fold: int
) -> tuple[Energy, Energy, Callable[[], int]] | None:
    """Evaluate two exact energies in one call and subtract in signed integers."""
    if _LIB is None:
        return None
    lhs, rhs = _plan(left, native, fold), _plan(right, native, fold)
    if lhs is None or rhs is None:
        return None
    return lhs[0], rhs[0], _difference(lhs[1], rhs[1])


def _difference(a: _Job, b: _Job) -> Callable[[], int]:
    """Retain two prepared jobs and subtract after unsigned reconstruction."""
    assert _LIB is not None
    evaluate = _LIB.energies
    result = ct.c_uint64 * 4

    def run() -> int:
        out = result()
        evaluate(a, b, out)
        return ((out[1] - out[3]) << 64) + out[0] - out[2]

    return run


@dataclass(frozen=True, slots=True)
class PairMean:
    """A scalar reduction with its predicted work over the expected uses."""

    costs: tuple[tuple[str, int], ...]
    run: Callable[[], Fraction]

    @property
    def mode(self) -> str:
        """Read the route selected by the same ordering used at preparation."""
        return _mode(self.costs)


@lru_cache(maxsize=128)
def _work(rows: int, width: int, uses: int) -> tuple[tuple[str, int], ...]:
    """Cache dimension-only work estimates. Each input is checked afresh."""
    size = rows * width
    # Relative work units. A prefix product includes a wide multiply and decode.
    # Packing counts exponents, scatters digits, and plans the combined row.
    prefix = 12 * size * uses
    packed = 40 * size + 512 * width + (size + 5 * width) * uses
    return (("prefix", prefix), ("packed", packed))


def prepare32(values: NDArray[np.uint32], uses: int = 1) -> PairMean | None:
    """Mean of all distinct unordered row dots from finite binary32 encodings."""
    if type(uses) is not int or uses < 1:
        raise ValueError("expected uses must be a positive integer")
    lib = _LIB
    if lib is None or type(values) is not np.ndarray or values.dtype != np.uint32:
        return None
    if values.ndim != 2 or values.shape[0] < 2 or not values.shape[1]:
        return None

    # Capture bytes once. The range scan and both execution paths see the same bits.
    rows, width = values.shape
    x = _ptr(values)
    span = lib.span32(x, values.size)
    base, high = divmod(span, 256)
    if high == 255:
        raise VerificationError("VR-MAP invalid binary32")

    # Every scaled magnitude is strictly below 2**bits, including subnormals.
    bits = 24 + high - base
    peak = (1 << bits) - 1
    if rows * peak >= 1 << 62 or width * (rows * peak) ** 2 >= 1 << 127:
        return None

    # Each product has the scale twice. Positive scales go into the numerator.
    exponent = 2 * (base - 150)
    divisor = (rows * (rows - 1) // 2) << max(0, -exponent)
    shift = max(0, exponent)
    costs = _work(rows, width, uses)
    if _mode(costs) == "prefix":
        execute = lib.prefix32
        scratch = ct.c_int64 * width

        def direct() -> Fraction:
            # Call-local scratch makes simultaneous evaluations independent.
            out = _Result()
            execute(x, rows, width, base, scratch(), out)
            value = (ct.c_int64(out[1]).value << 64) + out[0]
            return Fraction(value << shift, divisor)

        return PairMean(costs, direct)

    # Bounded counting sort. Coefficients are at most 24 bits by construction.
    digits = np.empty(values.size, dtype=np.uint32)
    ends = np.zeros(64, dtype=np.uint64)
    sums = np.zeros(width, dtype=np.int64)
    lib.pack32(
        x, rows, width, base, digits.ctypes.data, ends.ctypes.data, sums.ctypes.data
    )
    combined = _plan(sums, 1, 4)
    if combined is None:
        return None
    groups = high - base + 1
    args = (_ptr(digits), _ptr(ends[:groups]), _ptr(np.arange(groups, dtype=np.uint8)))
    batch = min(values.size, _U64 // ((1 << 24) - 1) ** 2)
    bank = _Job(*args, groups, batch, 0)
    bank.owners = args
    delta = _difference(combined[1], bank)

    def packed() -> Fraction:
        # Each unordered pair occurs twice after diagonal subtraction.
        return Fraction((delta() // 2) << shift, divisor)

    return PairMean(costs, packed)


_Edges = tuple[tuple[int, int], ...]
_Schedule = Callable[[_Edges], Callable[[], tuple[int, ...]]]


def prepare_products(rows: tuple[tuple[int, ...], ...]) -> _Schedule | None:
    """Prepare an immutable signed panel or defer to arbitrary-width products."""
    lib = _LIB
    if lib is None or sys.byteorder != "little" or not rows or not rows[0]:
        return None
    size, width = len(rows), len(rows[0])
    if max(size, width) >= 1 << 32 or any(len(row) != width for row in rows):
        return None
    # Use Python integers for the certificate, before any narrowing.
    peak = max(abs(int(x)) for row in rows for x in row)
    if peak >= 1 << 63 or width * peak**2 >= 1 << 127:
        return None
    source = np.asarray(rows, dtype=np.int64)
    # The lowest bit present in any row divides the entire column.
    masks = np.bitwise_or.reduce(source, axis=0).tolist()
    shifts = np.asarray([(m & -m).bit_length() - 1 if m else 0 for m in masks])
    reduced = source >> shifts
    peaks = np.max(np.abs(reduced), axis=0)
    narrow = peaks < (1 << 30)
    columns: list[int] = []
    blocks: list[tuple[int, int]] = []
    for d in np.unique(shifts[narrow]):
        group = np.flatnonzero(narrow & (shifts == d))
        # Each subtotal has at most floor((2^63-1)/max^2) terms.
        step = ((1 << 63) - 1) // max(1, int(peaks[group].max()) ** 2)
        start = len(columns)
        columns.extend(group.tolist())
        for end in range(start, len(columns), step):
            blocks.append((min(end + step, len(columns)), 2 * int(d)))
    # All pointer owners survive every invocation, even for an empty panel.
    panel = _ptr(reduced[:, columns].astype(np.int32))
    layout = _ptr(np.asarray(blocks, dtype=np.uint32))
    wide = _ptr(source[:, ~narrow])
    count, packed = len(blocks), len(columns)

    def schedule(edges: _Edges) -> Callable[[], tuple[int, ...]]:
        """Validate the complete index array before the native boundary."""
        if type(edges) is not tuple or any(
            type(pair) is not tuple
            or len(pair) != 2
            or any(type(i) is not int or not 0 <= i < size for i in pair)
            for pair in edges
        ):
            raise VerificationError("VR-USE invalid product indices")
        n = len(edges)
        indices = _ptr(np.asarray(edges, dtype=np.uint32))
        result = ct.c_uint64 * (2 * n)

        def compute() -> tuple[int, ...]:
            """Reconstruct signed integers in edge order using private scratch."""
            out = result()
            lib.products(
                panel, indices, n, packed, out, layout, count, wide, width - packed
            )
            data = bytes(out)
            return tuple(
                int.from_bytes(data[i : i + 16], "little", signed=True)
                for i in range(0, len(data), 16)
            )

        return compute

    return schedule


if __name__ == "__main__":
    _build()
