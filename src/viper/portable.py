"""Build portable formulas and retrieve or audit a previously verified metric."""

from __future__ import annotations

from . import _portable_expression as _expr
from ._ontology import MetricResult
from ._portable_plan import InputUse, Plan, plan, verify
from ._portable_results import audit, diagnose, load, project, report, selections
from ._portable_run import MetricEvidence, cite, evidence, exact, value
from ._portable_summary import Observation, classify
from ._portable_types import Axis, Positions, Rational

__all__ = [
    "InputUse",
    "Observation",
    "MetricResult",
    "MetricEvidence",
    "cite",
    "classify",
    "diagnose",
    "evidence",
    "exact",
    "value",
    "Plan",
    "Rational",
    "add",
    "audit",
    "dot",
    "input",
    "load",
    "mean",
    "plan",
    "project",
    "report",
    "selections",
    "scale",
    "sub",
    "verify",
    "vsub",
]


def input(
    role: str,
    axis: Axis,
) -> _expr.VectorExpr:
    """Name the input vector and list its columns in order."""
    return _expr.Input(role=role, axis=axis)


def add(
    left: _expr.ScalarExpr,
    right: _expr.ScalarExpr,
) -> _expr.ScalarExpr:
    """Build left + right. Both expressions must produce one number."""
    return _expr.Binary(op="add", left=left, right=right)


def sub(
    left: _expr.ScalarExpr,
    right: _expr.ScalarExpr,
) -> _expr.ScalarExpr:
    """Build left - right. Swapping the arguments reverses the sign."""
    return _expr.Binary(op="sub", left=left, right=right)


def scale(
    factor: Rational,
    operand: _expr.ScalarExpr,
) -> _expr.ScalarExpr:
    """Multiply a scalar expression by an exact fraction.

    For the restart score, use Rational(numerator=1, denominator=2).
    """
    return _expr.Scale(factor=factor, operand=operand)


def vsub(
    left: _expr.VectorExpr,
    right: _expr.VectorExpr,
) -> _expr.VectorExpr:
    """Subtract right from left in each column, preserving column order."""
    return _expr.VectorSub(left=left, right=right)


def dot(
    left: _expr.VectorExpr,
    right: _expr.VectorExpr,
) -> _expr.ScalarExpr:
    """Multiply weights in matching columns and sum the products."""
    return _expr.Dot(left=left, right=right)


def mean(
    collection_name: str,
    axis: Axis,
    expected_positions: Positions,
) -> _expr.VectorExpr:
    """Average the selected rows one column at a time.

    Equal weights from two distinct rows count twice. Each row number
    may appear only once.
    """
    return _expr.Mean(
        collection_name=collection_name,
        axis=axis,
        expected_positions=expected_positions,
    )
