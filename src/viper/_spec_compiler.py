"""Check the active Python implementation before sending typed expressions to Lean."""

from __future__ import annotations

import ast
import inspect
import textwrap
from collections.abc import Callable
from fractions import Fraction
from types import CodeType, FunctionType
from typing import Any

from . import _ontology as o
from ._metric_call import Result

_Fields = tuple[tuple[str, Fraction], ...]
_Stage = tuple[Any, ...]


def source_of(fn: FunctionType) -> tuple[ast.FunctionDef, str]:
    """Read and authenticate the Python syntax without evaluating user code."""
    if hasattr(fn, "__wrapped__") or hasattr(fn, "__signature__"):
        raise ValueError("expected the original metric function and signature")
    # Compare the live code with the parsed declaration without executing source.
    source = textwrap.dedent(inspect.getsource(fn))
    tree = ast.parse(source)
    if len(tree.body) != 1 or not isinstance(tree.body[0], ast.FunctionDef):
        raise ValueError("expected one ordinary function")
    f = tree.body[0]
    live = fn.__code__
    if fn.__name__ != live.co_name or live.co_name != f.name:
        raise ValueError("metric name differs from its active declaration")
    code = compile(tree, live.co_filename, "exec", dont_inherit=True)
    candidates = [
        c for c in code.co_consts if isinstance(c, CodeType) and c.co_name == f.name
    ]
    if len(candidates) != 1 or live.co_freevars or live.co_cellvars:
        raise ValueError("expected a self-contained metric")
    compiled = candidates[0]
    attrs = (
        "co_code",
        "co_names",
        "co_varnames",
        "co_argcount",
        "co_posonlyargcount",
        "co_kwonlyargcount",
        "co_exceptiontable",
    )
    if any(getattr(live, k) != getattr(compiled, k) for k in attrs) or (
        repr(live.co_consts) != repr(compiled.co_consts)
        or (live.co_flags ^ compiled.co_flags)
        & (
            inspect.CO_VARARGS
            | inspect.CO_VARKEYWORDS
            | inspect.CO_GENERATOR
            | inspect.CO_COROUTINE
            | inspect.CO_ASYNC_GENERATOR
            | inspect.CO_ITERABLE_COROUTINE
        )
        or fn.__defaults__
        or fn.__kwdefaults__
    ):
        raise ValueError("Python source differs from the active implementation")
    return f, source


def issue(
    definition: o.Definition, inputs: dict[str, o.Data], stage: _Stage | None
) -> o.ArtifactRef:
    """Bind the same inputs and definition in either the stage or workspace store."""
    if stage is not None:
        from . import _metric_records as records  # noqa: PLC0415

        return records.issue_stage_batch(definition, inputs, stage)
    from . import diagnostics  # noqa: PLC0415

    return diagnostics.issue_batch(metric=definition, workers=1, arguments=(inputs,))


def publish(
    owner: o.ArtifactRef,
    fields: _Fields,
    checker: str,
    verify: Callable[[tuple[_Fields, ...]], o.Data],
    reason: str,
    stage: _Stage | None,
) -> tuple[o.MetricResult, Result] | o.MetricResult:
    """Keep the verification callback and exact fields identical for both routes."""
    if stage is not None:
        from . import _metric_records as records  # noqa: PLC0415

        return records.publish_stage_batch(
            owner, (fields,), checker, verify, reason, stage
        )
    from . import diagnostics, metrics  # noqa: PLC0415

    with diagnostics.publish_batch(
        owner, values=(fields,), checker=checker, verify=verify, reason=reason
    ) as batch:
        (ref,) = batch.measurements
    return metrics.load(ref)
