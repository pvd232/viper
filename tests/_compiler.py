"""Exercise the low-level planning, evidence and worker protocols in isolation."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from viper._metric_call import (
    BoundPlan,
    Group,
    execute_bound,
    inspect_metric,
    prepare,
)
from viper._metric_call import Result as _Evaluation
from viper._ontology import Result
from viper._plan_formulas import add, dot, input, mean, scale, sub, vsub
from viper._portable_plan import InputUse, Plan, plan, verify
from viper._portable_results import audit, diagnose, load, project, report, selections
from viper._portable_run import MetricEvidence, cite, evidence, exact, value
from viper._portable_summary import classify
from viper._portable_types import Rational
from viper.evidence import VerificationError

__all__ = [
    "Group",
    "InputUse",
    "MetricEvidence",
    "Result",
    "Plan",
    "Rational",
    "add",
    "audit",
    "cite",
    "classify",
    "compile",
    "diagnose",
    "dot",
    "evaluate",
    "evidence",
    "exact",
    "input",
    "load",
    "mean",
    "plan",
    "project",
    "report",
    "scale",
    "selections",
    "sub",
    "value",
    "verify",
    "vsub",
]


def compile(fn: Callable[..., Any], /, **inputs: Any) -> BoundPlan:
    """Inspect reusable bindings through the same checks as public evaluation."""
    inspect_metric(fn)
    return prepare(fn, (), inputs, reusable=True)


def evaluate(fn: Callable[..., Any] | BoundPlan, /, **inputs: Any) -> _Evaluation:
    """Execute one bound request with a fresh owner and no automatic retries."""
    if isinstance(fn, BoundPlan):
        if inputs:
            raise VerificationError("VR-TOOLS: cannot rebind a compiled plan")
        return execute_bound(fn, reusable=True)
    inspect_metric(fn)
    return execute_bound(prepare(fn, (), inputs))
