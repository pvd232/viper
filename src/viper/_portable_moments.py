"""Bounded digit products and selective exact refinement for row reductions.

All inputs are immutable snapshots of finite, unscaled binary values with a
shared nonempty axis. A declined plan falls through to the rational compiler.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from fractions import Fraction
from typing import TypeAlias

import numpy as np

from . import _portable_radix as radix
from . import _portable_screen as screen

_Array: TypeAlias = np.ndarray
_Plan: TypeAlias = tuple[str, Callable[[], _Array]]
_Round: TypeAlias = Callable[[_Array, int], _Array]


def digit_planes(a: _Array, top: int, bits: int, count: int) -> list[_Array]:
    # Scale by powers of two. Subtracting the nearest integer leaves an exact
    # residual in [-1/2, 1/2]. The final residual is integral by construction.
    z = np.ldexp(a.astype(np.float64, copy=False), bits - top)
    planes = []
    for _ in range(count - 1):
        digit = np.rint(z)
        planes.append(digit)
        z -= digit
        z *= 1 << bits
    if not np.array_equal(z, np.rint(z)):
        raise ArithmeticError("nonintegral final digit")
    planes.append(z)
    return planes


def _restore_planes(values: _Array, bits: int) -> _Array:
    """Horner reconstruction in unbounded integers, largest digit first."""
    integers = values.astype(np.int64).astype(object)
    result = integers[:, 0].copy()
    for col in range(1, integers.shape[1]):
        result = (result << bits) + integers[:, col]
    return result


def plane_sum(a: _Array, bits: int) -> _Array:
    """The caller bounds every partial sum in integral binary64 units."""
    return _restore_planes(np.sum(a, axis=2), bits)


def plane_dot(a: _Array, b: _Array, bits: int) -> _Array:
    """Contract every pair of bounded digit planes in one batched operation."""
    rows, count, width = a.shape
    lib = radix._LIB
    if (
        lib is not None
        and count <= 6
        and a.shape == b.shape
        and a.dtype == b.dtype == np.float64
        and a.flags.c_contiguous
        and b.flags.c_contiguous
        and rows > 0
    ):
        coeff = np.empty((rows, 2 * count - 1), np.int64)
        lanes = radix.column_lanes(rows, width * count, 32768)
        if lib.digit_products(
            rows, width, count, lanes, a.ctypes.data, b.ctypes.data, coeff.ctypes.data
        ):
            return _restore_planes(coeff, bits)
    # Each partial product and sum is an exactly representable integer.
    products = np.einsum("rik,rjk->rij", a, b)
    left, right = products.shape[1:]
    inner = _restore_planes(products.reshape(rows * left, right), bits)
    inner = inner.reshape(rows, left)
    result = inner[:, 0].copy()
    for col in range(1, left):
        result = (result << bits) + inner[:, col]
    return result


def _integers(z: _Array) -> _Array:
    # Convert before shifting. Object arrays here have one integer per row.
    return z.astype(np.int64).astype(object)


def _radix(op: str, raw: list[_Array], finish: _Round) -> _Plan | None:
    width = int(raw[0].shape[1])
    lg = width.bit_length()
    exponents = [np.frexp(x)[1] for x in raw]
    top = max(int(e.max()) for e in exponents)
    low = min(int(e.min()) for e in exponents)
    if low < -300 or top > 300:
        return None
    precision = np.finfo(raw[0].dtype).nmant + 1
    # A difference needs one extra bit. Every partial sum, irrespective of
    # reduction order, has magnitude strictly below 2^53. Cross terms are doubled
    # only after conversion to integers. Six products fit each signed diagonal.
    bits = 53 - lg if op == "mean" else (53 - lg) // 2 - int(op == "squaredDistance")
    count = max(1, (top - low + precision + bits - 1) // bits)
    if count > 7:
        return None
    digits = digit_planes(raw[0], top, bits, count)
    if op == "squaredDistance":
        right = digit_planes(raw[1], top, bits, count)
        for left, other in zip(digits, right, strict=True):
            left -= other
    active = [(i, a) for i, a in enumerate(reversed(digits)) if a.any()]
    degree = 1 if op == "mean" else 2
    shift = degree * (bits * count - top)
    divisor = {
        "mean": width,
        "squaredDistance": 1,
        "populationVariance": width * width,
    }[op]
    denominator = divisor << max(0, shift)
    # A dense set of active digits favors one batched contraction. Keep
    # sparse plans when zero planes can be skipped altogether.
    dense = (
        2 <= count <= 6
        and len(active) == count
        and op != "mean"
        and width >= 64
        and radix._LIB is not None
    )
    panel = np.stack(digits, axis=1) if dense else None
    jobs = [
        (bits * (i + j) + int(i != j), a, b)
        for i, a in active
        for j, b in active
        if j <= i and op != "mean" and not dense
    ]
    sums = [(bits * i, a) for i, a in active if op != "squaredDistance" and not dense]
    rows = len(raw[0])

    def evaluate() -> _Array:
        if panel is not None:
            second = plane_dot(panel, panel, bits)
        else:
            second = np.zeros(rows, dtype=object)
            for weight, x, y in jobs:
                second += _integers(np.einsum("ij,ij->i", x, y)) << weight
        if op == "squaredDistance":
            numerator = second
        else:
            if panel is not None:
                total = plane_sum(panel, bits)
            else:
                total = np.zeros(rows, dtype=object)
                for weight, x in sums:
                    total += _integers(np.einsum("ij->i", x)) << weight
            numerator = total if op == "mean" else width * second - total * total
        if shift < 0:
            numerator <<= -shift
        return finish(numerator, denominator)

    return f"digits-{count}", evaluate


def _refine(op: str, raw: list[_Array], finish: _Round) -> _Array:
    plan = _radix(op, raw, finish)
    if plan is not None:
        return plan[1]()

    # Wide exponent spreads occasionally require more than seven planes.
    def row(i: int) -> Fraction:
        xs = [Fraction(float(x)) for x in raw[0][i]]
        if op == "squaredDistance":
            return sum(
                (
                    (a - Fraction(float(b))) ** 2
                    for a, b in zip(xs, raw[1][i], strict=True)
                ),
                Fraction(),
            )
        mean = sum(xs, Fraction()) / len(xs)
        return sum(((a - mean) ** 2 for a in xs), Fraction()) / len(xs)

    out = np.empty(len(raw[0]), np.float32)
    for i in range(len(out)):
        value = row(i)
        out[i] = finish(np.asarray([value.numerator], object), value.denominator)[0]
    return out


def _screen(op: str, raw: list[_Array], finish: _Round) -> _Plan:
    witness = screen.Witness(op, raw)
    raw = witness.arrays
    width = raw[0].shape[1]
    # This radius is a heuristic for finding cheap certificates. An invalid
    # interval cannot authorize release even if the two casts agree.
    radius_scale = 32 * (width + 8) * 2.0**-53
    rows = len(raw[0])
    lib = radix._LIB if rows and rows * width >= 4096 else None
    lanes = radix.column_lanes(rows, width, 32768)
    x = (
        raw[0].astype(np.float64)
        if lib is None and op == "populationVariance"
        else raw[0]
    )
    y = raw[1].ctypes.data if op == "squaredDistance" else None

    def evaluate() -> _Array:
        if lib is not None:
            moment = np.empty(rows, np.float64)
            estimate = np.empty_like(moment)
            lib.moments32(
                rows,
                width,
                lanes,
                x.ctypes.data,
                y,
                moment.ctypes.data,
                estimate.ctypes.data,
            )
        elif op == "squaredDistance":
            delta = np.subtract(x, raw[1], dtype=np.float64)
            moment = estimate = np.einsum("ij,ij->i", delta, delta)
        else:
            mean = np.einsum("ij->i", x) / width
            moment = np.einsum("ij,ij->i", x, x) / width
            estimate = moment - mean * mean
        radius = radius_scale * moment
        with np.errstate(under="ignore", over="ignore"):
            lo = np.maximum(np.nextafter(estimate - radius, -np.inf), 0.0)
            hi = np.maximum(np.nextafter(estimate + radius, np.inf), 0.0)
            low, high = lo.astype(np.float32), hi.astype(np.float32)
        screened = (low == high) & np.isfinite(low)
        at = np.flatnonzero(~screened)
        if at.size:
            low[at] = _refine(op, [a[at] for a in raw], finish)
        return witness.release(lo, hi, low, screened)

    return "screen32-refine", evaluate


def device_plan(
    op: str, raw: list[_Array], finish: _Round, device: screen.Device
) -> _Plan:
    """Perform a checked GPU attempt and refine only inconclusive rows."""
    if op not in ("squaredDistance", "populationVariance") or not screen.available():
        raise ValueError("CUDA moment checker or operation unavailable")
    rows, width = raw[0].shape
    if not (
        0 < width <= 1 << 20
        and 0 < rows <= 1 << 20
        and rows * width * len(raw) <= 1 << 28
    ):
        raise ValueError("unsupported CUDA batch")
    witness = screen.Witness(op, raw)
    if device.launch is None and not device.allow_cpu:
        raise ArithmeticError("no authorized moment backend")

    def evaluate() -> _Array:
        owner = uuid.uuid4().hex
        if device.launch is None:
            lo = hi = np.zeros(rows, np.float64)
            words = np.zeros(rows, np.float32)
            screened = np.zeros(rows, np.bool_)
        else:
            execution = device.attempt(owner, "cuda-screen", tuple(range(rows)))
            lo, hi, words, screened = witness.propose(device.launch, execution)
        at = np.flatnonzero(~screened)
        if at.size:
            if not device.allow_cpu:
                raise ArithmeticError("exact CPU refinement unauthorized")
            device.attempt(owner, "exact-cpu", tuple(map(int, at)))
            words[at] = _refine(op, [a[at] for a in witness.arrays], finish)
        return witness.release(lo, hi, words, screened)

    return (
        "cuda-screen32" if device.launch is not None else "exact-host-miss"
    ), evaluate


def plan(op: str, raw: list[_Array], finish: _Round) -> _Plan | None:
    """Select an exact digit plan or a binary32 screen with exact fallback."""
    if not 0 < raw[0].shape[1] <= 1 << 20:
        return None
    if raw[0].dtype == np.float32 and op in ("populationVariance", "squaredDistance"):
        if screen.available():
            return _screen(op, raw, finish)
    return _radix(op, raw, finish)
