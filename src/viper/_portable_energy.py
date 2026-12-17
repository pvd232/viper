"""Prepare exact sums of squares for integer operands of any shape."""

import ctypes as ct
import hashlib
import platform
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from numpy.typing import NDArray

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
    target = _target()
    if target is None or not target[0].is_file():
        return None
    lib = ct.CDLL(str(target[0]))
    lib.energies.argtypes = [
        ct.POINTER(_Job),
        ct.POINTER(_Job),
        ct.POINTER(ct.c_uint64),
    ]
    lib.energies.restype = None
    return lib


_LIB = _load() if __name__ != "__main__" else None


@dataclass(frozen=True, slots=True)
class Energy:
    """Keep the selected layout, safety bounds and immutable operands."""

    mode: str
    count: int
    batch: int
    digit: int
    bound: int
    costs: tuple[tuple[str, int], ...]
    run: Callable[[], int]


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

    mode = min(costs, key=lambda t: t[1])[0]
    if mode == "compact":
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

    return Energy(mode, n, batch, digit, bound, tuple(costs), run), job


def difference(
    left: NDArray[np.int64], right: NDArray[np.int64], native: int, fold: int
) -> tuple[Energy, Energy, Callable[[], int]] | None:
    """Evaluate two exact energies in one call and subtract in signed integers."""
    if _LIB is None:
        return None
    lhs, rhs = _plan(left, native, fold), _plan(right, native, fold)
    if lhs is None or rhs is None:
        return None
    evaluate = _LIB.energies
    result = ct.c_uint64 * 4
    a, b = lhs[1], rhs[1]

    def run() -> int:
        out = result()
        evaluate(a, b, out)
        return ((out[1] - out[3]) << 64) + out[0] - out[2]

    return lhs[0], rhs[0], run


if __name__ == "__main__":
    _build()
