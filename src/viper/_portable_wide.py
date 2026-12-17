"""Plan exact CPU dot products from integer operand bounds."""

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

LIMIT = (1 << 63) - 1
_Array = NDArray[np.int64]


@dataclass(frozen=True, slots=True)
class Dot:
    """Each block uses a direct dot or a residue and a coarse dot."""

    span: int
    left: int = 0
    right: int = 0
    direct: int = 0

    def calls(self, width: int) -> int:
        """Count reductions, including a partial final block."""
        blocks, tail = divmod(width, self.span)
        if not (self.left or self.right):
            return blocks + bool(tail)
        return 2 * blocks + bool(tail) + (tail > self.direct)

    def _block(self, x: _Array, y: _Array) -> int:
        if len(x) <= self.direct or not (self.left or self.right):
            return int(x @ y)
        # The low word is intentionally computed in the unsigned residue ring.
        low = int(x.view(np.uint64) @ y.view(np.uint64))
        a = x >> self.left if self.left else x
        b = y >> self.right if self.right else y
        high = int(a @ b) << (self.left + self.right)
        # The proved error bound identifies a unique signed correction.
        return high + ((low - high + (1 << 63)) % (1 << 64) - (1 << 63))

    def run(self, x: _Array, y: _Array) -> int:
        """Accumulate exact block answers in an unbounded Python integer."""
        if len(x) <= self.span:
            return self._block(x, y)
        k = self.span
        return sum(self._block(x[i : i + k], y[i : i + k]) for i in range(0, len(x), k))


def _bounds(a: int, b: int, p: int, q: int) -> tuple[int, int]:
    """Per-coordinate magnitude bounds for the coarse product and residual."""
    r, s = (1 << p) - 1, (1 << q) - 1
    coarse = ((a + r) >> p) * ((b + s) >> q)
    error = a * s + b * r + r * s
    return coarse, error


def plan_dot(width: int, a: int, b: int) -> Dot | None:
    """Minimize the number of bounded reductions. Prefer direct dots on ties."""
    if width * a * b <= LIMIT:
        return Dot(max(1, width))
    direct = LIMIT // (a * b)
    best = None
    # Move along the crossing of a decreasing product and an increasing error.
    # If product dominates, smaller q cannot help. Otherwise larger p cannot.
    p, q = 0, b.bit_length()
    while p <= a.bit_length() and q >= 0:
        coarse, error = _bounds(a, b, p, q)
        span = LIMIT // max(coarse, error, 1)
        if (p or q) and span and (best is None or span > best.span):
            best = Dot(span, p, q, direct)
        if coarse > error:
            p += 1
        else:
            q -= 1
    if direct and (best is None or Dot(direct).calls(width) <= best.calls(width)):
        return Dot(direct)
    return best
