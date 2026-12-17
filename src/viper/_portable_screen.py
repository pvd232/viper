"""Bind executable Lean validation to one immutable binary32 row batch."""

from __future__ import annotations

import struct
import subprocess
from pathlib import Path
from threading import Lock

import numpy as np

_CHECKER = (
    Path(__file__).resolve().parents[2]
    / "lean"
    / ".lake"
    / "build"
    / "bin"
    / "verifyScreen"
)


def available() -> bool:
    """A source export without the checker must decline the screen."""
    return _CHECKER.is_file()


def _verify(packet: bytes) -> None:
    # This executable reads stdin once. An exit code alone is insufficient.
    result = subprocess.run(
        [str(_CHECKER)], input=packet, capture_output=True, check=False
    )
    if result.returncode or result.stdout != b"VSC2\n" or result.stderr:
        raise ArithmeticError("Lean rejected binary32 screen evidence")


class Witness:
    """Cache only a successful transcript within a single prepared plan."""

    def __init__(self, op: str, raw: list[np.ndarray]) -> None:
        rows, width = raw[0].shape
        code = {"populationVariance": 0, "squaredDistance": 1}[op]
        if len(raw) != code + 1 or any(
            a.shape != (rows, width) or a.dtype != np.float32 for a in raw
        ):
            raise ValueError("binary32 source layout")
        self._rows = rows
        # The same byte strings back both the numerical operands and the
        # independent checker request. Writeability cannot be re-enabled.
        self._header = struct.pack("<4sIII", b"VSC2", code, rows, width)
        self._sources = tuple(a.astype("<f4", copy=False).tobytes() for a in raw)
        self.arrays = [
            np.frombuffer(s, dtype="<f4").reshape(rows, width) for s in self._sources
        ]
        self._last: bytes | None = None
        self._lock = Lock()

    def release(
        self, lo: np.ndarray, hi: np.ndarray, result: np.ndarray, screened: np.ndarray
    ) -> np.ndarray:
        """Require exact equality of both endpoints, every word and every flag."""
        columns = (lo, hi, result, screened)
        types = ("<f8", "<f8", "<f4", "u1")
        if any(a.shape != (self._rows,) for a in columns) or (
            lo.dtype != np.float64
            or hi.dtype != np.float64
            or result.dtype != np.float32
            or screened.dtype != np.bool_
        ):
            raise ArithmeticError("binary32 trace layout")
        trace = b"".join(
            a.astype(kind, copy=False).tobytes()
            for a, kind in zip(columns, types, strict=True)
        )
        with self._lock:
            if self._last != trace:
                _verify(b"".join((self._header, *self._sources, trace)))
                self._last = trace
        # Return a fresh copy of this call's checked word bytes. Even if
        # a caller mutates its result, the cache and next call are unchanged.
        return np.frombuffer(trace, "<f4", self._rows, 16 * self._rows).astype(
            np.float32, copy=True
        )
