"""Prepare one authenticated v1 scalar for repeated exact CPU arithmetic."""

from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction
from math import gcd, lcm

import numpy as np
from numpy.typing import NDArray

from . import _portable_sharing as cs
from ._portable_planning import Candidate, Decision, Guard, Prices, Program, choose
from ._portable_wide import LIMIT, Dot, plan_dot
from .evidence import VerificationError

_Row = tuple[int, ...]
_Value = _Row | NDArray[np.int64] | Fraction


@dataclass(frozen=True, slots=True)
class Prepared:
    """Keep one decision and its closed evaluator local to the admitted request."""

    decision: Decision[Candidate]
    denominator: int
    int64: bool
    evaluate: Callable[[], Fraction]
    dots: tuple[Dot, ...]


def source_rows(program: Program | cs.Graph) -> tuple[dict[int, _Row], int]:
    """Express each input or mean in a common unit, preserving repeated members."""
    sources = {
        i: step.op.source.members
        for i, step in enumerate(program.nodes)
        if isinstance(step, cs.Node) and step.op.source is not None
    }
    count = lcm(*(len(rows) for rows in sources.values()))
    if not count:
        raise VerificationError("VR-MAP empty source")
    denominator = count << 149
    common = denominator
    packed = {}
    for i, rows in sources.items():
        factor = count // len(rows)
        columns = zip(*(row.words for row in rows), strict=True)
        nums = tuple(sum(map(cs.units, col)) * factor for col in columns)
        common = gcd(common, *nums)
        packed[i] = nums
    # Cancel only a divisor shared by every numerator and the denominator.
    reduced = {i: tuple(x // common for x in v) for i, v in packed.items()}
    return reduced, denominator // common


def _plans(program: Program, rows: dict[int, _Row]) -> dict[int, Dot] | None:
    """Bound every intermediate in Python integers before any narrow operation."""
    dots = {}
    bounds = {i: max(map(abs, v), default=0) for i, v in rows.items()}
    if any(b > LIMIT for b in bounds.values()):
        return None
    for i, step in enumerate(program.nodes):
        if isinstance(step, Guard) or step.op.tag not in ("vsub", "dot"):
            continue
        a, b = (bounds[k] for k in step.children)
        if step.op.tag == "vsub":
            bounds[i] = a + b
            if bounds[i] > LIMIT:
                return None
        else:
            width = len(step.op.axis or ())
            if width * a * b <= LIMIT:
                continue
            dot = plan_dot(width, a, b)
            if dot is None:
                return None
            dots[i] = dot
    return dots


def _freeze(row: _Row) -> NDArray[np.int64]:
    """Back a native vector with immutable bytes so writes cannot be re-enabled."""
    return np.frombuffer(np.asarray(row, dtype=np.int64).tobytes(), dtype=np.int64)


def prepare(request: cs.Request) -> Prepared:
    """Authenticate and select once. Each call computes the scalar from scratch."""
    graph = cs.discover(request)
    if len(graph.roots) != 1:
        raise VerificationError("VR-PLAN expected a single scalar")
    decision = choose(graph, Prices())
    program = decision.selected.program
    for step in program.nodes:
        if isinstance(step, Guard):
            continue
        op = step.op
        if (
            op.schema != 1
            or op.policy != "exact/binary64-nearest-even"
            or op.tag not in ("input", "mean", "dot", "vsub", "scale", "add", "sub")
        ):
            raise VerificationError("VR-PLAN unsupported prepared operation")
    rows, denominator = source_rows(program)
    plans = _plans(program, rows)
    dots = plans or {}
    narrow = plans is not None and not dots
    scale = denominator * denominator
    root = program.roots[0][1]
    # Each guard follows its checked dependencies in topological order.
    initial: list[_Value] = [()] * len(program.nodes)
    for i, row in rows.items():
        initial[i] = _freeze(row) if plans is not None else row
    frozen = tuple(initial)
    steps = tuple((i, s) for i, s in enumerate(program.nodes) if i not in rows)

    def evaluate() -> Fraction:
        """Use private scratch space. Share no intermediate or output across runs."""
        values = list(frozen)
        for i, step in steps:
            if isinstance(step, Guard):
                values[i] = values[step.children[-1]]
                continue
            tag = step.op.tag
            a = values[step.children[0]]
            if (
                tag == "scale"
                and isinstance(a, Fraction)
                and step.op.factor is not None
            ):
                values[i] = a * step.op.factor
                continue
            b = values[step.children[1]]
            if isinstance(a, Fraction) and isinstance(b, Fraction):
                values[i] = a + b if tag == "add" else a - b
            elif isinstance(a, np.ndarray) and isinstance(b, np.ndarray):
                values[i] = (
                    a - b
                    if tag == "vsub"
                    else Fraction(dots[i].run(a, b) if i in dots else int(a @ b), scale)
                )
            elif isinstance(a, tuple) and isinstance(b, tuple):
                pairs = zip(a, b, strict=True)
                if tag == "vsub":
                    values[i] = tuple(x - y for x, y in pairs)
                else:
                    values[i] = Fraction(sum(x * y for x, y in pairs), scale)
            else:
                raise VerificationError("VR-PLAN incompatible prepared operands")
        answer = values[root]
        if not isinstance(answer, Fraction):
            raise VerificationError("VR-PLAN expected an exact scalar")
        return answer

    return Prepared(decision, denominator, narrow, evaluate, tuple(dots.values()))
