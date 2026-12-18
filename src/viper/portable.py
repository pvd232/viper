"""Build portable formulas and reuse verified measurements, findings and reports."""

from __future__ import annotations

from collections.abc import Callable
from types import FunctionType
from typing import Any

from . import _portable_expression as _expr
from ._metric_call import BoundPlan, Group, Result, execute_bound, prepare
from ._ontology import MetricResult
from ._portable_plan import InputUse, Plan, plan, verify
from ._portable_results import audit, diagnose, load, project, report, selections
from ._portable_run import MetricEvidence, cite, evidence, exact, value
from ._portable_summary import classify
from ._portable_types import Axis, Positions, Rational
from .evidence import VerificationError
from .metrics import MetricDefinition

__all__ = [
    "BoundPlan",
    "Group",
    "Result",
    "compile",
    "evaluate",
    "InputUse",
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


def compile(fn: Callable[..., Any], /, **inputs: Any) -> BoundPlan:
    """Inspect a stateless function without executing it or publishing a result."""
    if type(fn) is not FunctionType:
        raise TypeError("VR-TOOLS: expected an ordinary stateless function")
    definition = vars(fn).get("__viper_metric__")
    if definition is not None and (
        type(definition) is not MetricDefinition
        or definition.mode != "stateless"
        or definition.joint is not None
    ):
        raise TypeError("VR-TOOLS: entity roles require diagnostic bindings")
    return prepare(fn, (), inputs)


def evaluate(fn: Callable[..., Any] | BoundPlan, /, **inputs: Any) -> Result:
    """Execute one bound request with a fresh owner and no automatic retries."""
    if isinstance(fn, BoundPlan):
        if inputs:
            raise VerificationError("VR-TOOLS: cannot rebind a compiled plan")
        return execute_bound(fn, reusable=True)
    return execute_bound(compile(fn, **inputs))
