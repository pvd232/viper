"""Packed exact diagnostic arithmetic and scoped reuse for admitted inputs."""

from __future__ import annotations

import ctypes as ct
import os
import sys
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from pathlib import Path
from threading import current_thread

import numpy as np

from viper import _portable_sharing as cs
from viper.evidence import VerificationError

_ACTIVE: ContextVar[object | None] = ContextVar(
    "packed_measurement_scope", default=None
)


def _load(path):
    if sys.byteorder != "little" or ct.sizeof(ct.c_size_t) != 8:
        raise RuntimeError("requires a little-endian 64-bit host")
    lib = ct.CDLL(str(Path(path).resolve()))
    ptr = ct.c_void_p
    lib.project_words.argtypes = [ct.c_size_t] * 5 + [ptr] * 4
    lib.project_words.restype = None
    lib.reduce_words.argtypes = [ct.c_size_t] * 4 + [ptr] * 7
    lib.reduce_words.restype = ct.c_int
    return lib


def frozen(a):
    """No writable parent. Retain a copy of the ordered layout."""
    a = np.ascontiguousarray(a)
    return np.frombuffer(a.tobytes(), dtype=a.dtype).reshape(a.shape)


def signed(buf):
    """Interpret little-endian signed limbs at the scalar boundary."""
    return int.from_bytes(buf.tobytes(), "little", signed=True)


def words(values, width=None):
    """Unbounded reference escape, including negative integers."""
    if width is None:
        width = max(
            1, (max((abs(x).bit_length() for x in values), default=0) + 64) // 64
        )
    return np.frombuffer(
        b"".join(v.to_bytes(8 * width, "little", signed=True) for v in values),
        dtype=np.uint64,
    ).reshape(len(values), width)


def _ptr(*arrays):
    return tuple(x.ctypes.data for x in arrays)


def _wide(a, nd):
    if (
        type(a) is not np.ndarray
        or a.dtype != np.uint64
        or a.ndim != nd
        or not a.flags.aligned
        or not a.flags.c_contiguous
        or a.shape[-1] == 0
    ):
        raise ValueError("invalid packed layout")


def projection(lib, batch, indices, coefficients, divisor):
    """Each row gathers a list of dot products and applies the same rational map.

    Coefficients use a common positive divisor. Changing a plan requires rebinding.
    """
    layout = batch.decision.selected if hasattr(batch, "decision") else None
    return _project(
        lib, batch.denominator, batch.run, layout, indices, coefficients, divisor
    )


def _project(lib, denominator, produce, layout, indices, coefficients, divisor):
    """Only a planned direct run certifies a tighter bound."""
    if type(divisor) is not int or divisor <= 0:
        raise ValueError("invalid divisor")
    if (
        type(indices) is not np.ndarray
        or indices.dtype != np.int64
        or indices.ndim != 2
    ):
        raise TypeError("expected an index matrix")
    indices = frozen(indices)
    coef = tuple(tuple(v for v in row) for row in coefficients)
    n, k = indices.shape
    if (
        not k
        or not coef
        or any(len(row) != k or any(type(v) is not int for v in row) for row in coef)
    ):
        raise ValueError("invalid linear map")
    if indices.size and indices.min() < 0:
        raise IndexError("negative index")
    max_id = int(indices.max(initial=-1))
    norm = max(sum(map(abs, row)) for row in coef)
    machine = all(-(1 << 63) <= v < 1 << 63 for row in coef for v in row)
    matrix = frozen(np.array(coef, np.int64)) if machine else None
    denom = denominator * divisor
    if type(denom) is not int or denom <= 0:
        raise ValueError("invalid scale")
    certified = (
        layout.bound
        if layout is not None and layout.mode == "direct" and layout.shift == 0
        else None
    )

    def run():
        raw = produce()
        if len(raw) <= max_id:
            raise IndexError("source index outside dot bank")
        if not isinstance(raw, tuple):
            _wide(raw, 2)
        if isinstance(raw, tuple) or not machine:
            vs = raw if isinstance(raw, tuple) else tuple(map(signed, raw))
            vals = [
                sum(c * vs[h] for c, h in zip(row, j, strict=True))
                for j in indices
                for row in coef
            ]
            data = words(vals)
            return data.reshape(n, len(coef), data.shape[-1])
        w = raw.shape[1]
        # For other routes the entire signed input interval is a safe envelope.
        peak = certified if certified is not None else 1 << (64 * w - 1)
        width = max(1, ((peak * norm).bit_length() + 64) // 64)
        out = np.empty((n, len(coef), width), np.uint64)
        lib.project_words(n, k, len(coef), w, width, *_ptr(raw, indices, matrix, out))
        return out

    return denom, run


@dataclass(frozen=True, slots=True)
class Grouping:
    offsets: np.ndarray
    indices: np.ndarray
    complement: np.ndarray
    lengths: np.ndarray

    def __init__(self, mask):
        if type(mask) is not np.ndarray or mask.ndim != 2 or mask.dtype != np.bool_:
            raise TypeError("expected one inclusion bit per group and observation")
        mask = frozen(mask)
        _g, n = mask.shape
        lengths = mask.sum(axis=1, dtype=np.int64)
        flip = lengths > n // 2
        lists = [
            np.flatnonzero(~v if c else v) for c, v in zip(flip, mask, strict=True)
        ]
        off = np.array([0] + [len(v) for v in lists], np.int64).cumsum()
        idx = np.concatenate(lists) if lists else np.empty(0, np.int64)
        for name, value in [
            ("offsets", frozen(off)),
            ("indices", frozen(idx.astype(np.int64))),
            ("complement", frozen(flip.astype(np.uint8))),
            ("lengths", frozen(np.r_[np.int64(n), lengths])),
        ]:
            object.__setattr__(self, name, value)


def summarize(lib, plan, table, field):
    """Return decisions, stable order, and sufficient statistics in packed form.

    Row zero covers the whole bank. Sum / (count*D) gives the mean,
    negatives / count gives the reversal rate and variance / (count*D)^2
    gives population variance. Zero counts mean undefined statistics.
    """
    _wide(table, 3)
    n, f, w = table.shape
    if type(plan) is not Grouping or type(field) is not int or not 0 <= field < f:
        raise ValueError("invalid diagnostic selection")
    g = len(plan.complement)
    # Metadata backed by bytes is read-only. Guard against ndarray header edits.
    for x, length, dtype in (
        (plan.complement, g, np.uint8),
        (plan.indices, plan.indices.size, np.int64),
        (plan.offsets, g + 1, np.int64),
        (plan.lengths, g + 1, np.int64),
    ):
        if (
            x.shape != (length,)
            or x.dtype != dtype
            or x.flags.writeable
            or not x.flags.c_contiguous
            or not x.flags.aligned
        ):
            raise ValueError("invalid grouping layout")
    # The first count always covers the full table, even for zero groups.
    if n != plan.lengths[0]:
        raise ValueError("invalid diagnostic selection")
    if plan.offsets[-1] != plan.indices.size:
        raise ValueError("incomplete grouping")
    counts = np.empty((g + 1, 3), np.int64)
    sums = np.empty((g + 1, w + 1), np.uint64)
    variance = np.empty((g + 1, 2 * w + 2), np.uint64)
    values = table[:, field, :]
    if lib.reduce_words(
        n,
        g,
        w,
        w * f,
        *_ptr(
            values, plan.offsets, plan.indices, plan.complement, counts, sums, variance
        ),
    ):
        raise MemoryError()
    if not np.array_equal(counts[:, 0], plan.lengths):
        raise ArithmeticError("inclusion mismatch")
    high = values[:, -1].view(np.int64)
    decision = np.where(high < 0, -1, np.bitwise_or.reduce(values, axis=1) != 0).astype(
        np.int8
    )
    # A strictly ordered signed top limb settles every comparison. If any
    # tie survives, use every remaining unsigned limb, preserving input order.
    rank = np.argsort(high, kind="stable")
    ordered = high[rank]
    if w > 1 and np.any(ordered[1:] == ordered[:-1]):
        rank = np.lexsort((*values[:, :-1].T, high)).astype(np.int64, copy=False)
    return decision, rank, counts, sums, variance


@contextmanager
def resident(scope, admit):
    """An admitted immutable plan is private to this worker and dynamic scope.

    The trusted admission callback owns its captured bytes. Reusing this handle
    recomputes all numerical answers. The handle accepts no replacement data.
    """
    if type(scope) is not cs.Scope or any(
        type(v) is not str or not v for v in vars(scope).values()
    ):
        raise VerificationError("invalid worker scope")
    saved = replace(scope)
    expected = tuple(vars(saved).items())
    pid, thread, key = os.getpid(), current_thread(), object()
    token = _ACTIVE.set(key)
    active = False

    def expired(_):
        raise VerificationError("expired diagnostic scope")

    dispatch = expired

    def guard(current):
        if (
            not active
            or current is not scope
            or _ACTIVE.get() is not key
            or os.getpid() != pid
            or current_thread() is not thread
            or type(current) is not cs.Scope
            or len(vars(current)) != len(expected)
            or any(vars(current).get(k) is not v for k, v in expected)
        ):
            raise VerificationError("expired, foreign or changed diagnostic scope")

    def run(current, request):
        nonlocal active
        guard(current)
        try:
            answer = dispatch(request)
            guard(current)
            return answer
        except BaseException:
            active = False
            raise

    try:
        dispatch = admit(saved)
        active = True
        guard(scope)
        yield run
    finally:
        active = False
        dispatch = expired
        _ACTIVE.reset(token)


def project_shared(lib, program, scope, indices, coefficients, divisor):
    """Import a fresh Program.shared result inside the caller's active worker.

    The producer validates the worker before and after evaluation. The consumer
    retains neither an authorization token nor a reusable numeric result.
    """
    shared = program.shared(scope)
    return project_values(lib, shared, indices, coefficients, divisor)


def project_values(lib, shared, indices, coefficients, divisor):
    """Apply the same map when only arbitrary-width numerators are available."""
    nums = shared.numerators
    if (
        type(shared.denominator) is not int
        or shared.denominator <= 0
        or type(nums) is not tuple
        or any(type(x) is not int for x in nums)
    ):
        raise ValueError("invalid shared program output")
    buf = words(nums)

    d, project = _project(
        lib, shared.denominator, lambda: buf, None, indices, coefficients, divisor
    )
    return d, project()
