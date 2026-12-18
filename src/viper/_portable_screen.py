"""Bind executable Lean validation to one immutable binary32 row batch."""

from __future__ import annotations

import struct
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from threading import Lock

import numpy as np

from . import _subprocess as subprocess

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


@dataclass(frozen=True, slots=True)
class Attempt:
    """An observed attempt belongs to one invocation and an ordered row subset."""

    owner: str
    execution: str
    path: str
    rows: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class Device:
    """An explicit policy supplied by the caller after a capability check.

    A missing launcher represents a known pre-dispatch miss. A failed
    launcher must raise. It cannot decline a request after receiving it.
    """

    launch: Callable[[bytes], bytes] | None
    allow_cpu: bool
    observe: Callable[[Attempt], None] | None = None

    def __post_init__(self) -> None:
        if type(self.allow_cpu) is not bool or (
            self.launch is not None and not callable(self.launch)
        ):
            raise ValueError("invalid device policy")

    def attempt(self, owner: str, path: str, rows: tuple[int, ...]) -> bytes:
        execution = uuid.uuid4()
        if self.observe is not None:
            self.observe(Attempt(owner, execution.hex, path, rows))
        return execution.bytes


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

    def propose(
        self, launch: Callable[[bytes], bytes], execution: bytes
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """Independently check even those intervals whose casts disagree."""
        source = b"".join((self._header, *self._sources))
        reply = launch(execution + source)
        n = self._rows
        if (
            type(reply) is not bytes
            or len(reply) != 16 + 24 * n
            or reply[:16] != execution
        ):
            raise ArithmeticError("invalid CUDA execution or reply layout")
        # The checker sees our original sources. No device-supplied mask or
        # error estimate can authorize a retry on an invalid enclosure.
        trace = reply[16:]
        result = subprocess.run(
            [str(_CHECKER), "--proposal"],
            input=source + trace,
            capture_output=True,
            timeout=120,
            check=False,
        )
        if result.returncode or result.stdout != b"bounds\n" or result.stderr:
            raise ArithmeticError("Lean rejected CUDA enclosure or endpoint casts")
        lo, hi = np.frombuffer(trace, "<f8", 2 * n).reshape(2, n)
        low, high = np.frombuffer(trace, "<u4", 2 * n, 16 * n).reshape(2, n)
        return lo, hi, low.view("<f4").copy(), low == high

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
