"""Compile two Boolean array means against a Lean decision table."""

from __future__ import annotations

import ast
import hashlib
import inspect
import json
from collections.abc import Callable
from dataclasses import dataclass, replace
from fractions import Fraction
from types import FunctionType
from typing import Any

import numpy as np

from . import _ontology as o
from ._metric_call import Result
from ._spec_compiler import issue, publish, source_of
from .specifications import BooleanRates, _Contract, checked_contract

_FORMAT = "viper/boolean-column/1"
_SCOPE = "viper/boolean-rates/1"
_OPS: dict[type[ast.operator], str] = {
    ast.BitAnd: "and",
    ast.BitOr: "or",
    ast.BitXor: "xor",
}


def _lower(f: ast.FunctionDef, contract: _Contract) -> str:
    from ._portable_checker import specification  # noqa: PLC0415

    calls: list[dict[str, Any]] = []
    env = dict(zip(contract.inputs, range(2), strict=True))

    def emit(op: str, *slots: int) -> int:
        args = [{"ref": {"slot": i}} for i in slots]
        calls.append(dict(op=op, args=args, options=[]))
        return len(contract.inputs) + len(calls) - 1

    def expression(node: ast.expr) -> int:
        if isinstance(node, ast.Name) and node.id in env:
            return env[node.id]
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Invert):
            return emit("invert", expression(node.operand))
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            return emit(
                _OPS[type(node.op)], expression(node.left), expression(node.right)
            )
        raise ValueError(f"unsupported Boolean expression at line {node.lineno}")

    params = f.args
    if (
        tuple(a.arg for a in params.args) != contract.inputs
        or params.vararg
        or params.kwarg
        or params.kwonlyargs
        or params.posonlyargs
        or params.defaults
    ):
        raise ValueError(f"expected ordered inputs {contract.inputs}")
    body = f.body[1:] if ast.get_docstring(f) is not None else f.body
    guard = ast.parse(f"if {contract.inputs[0]}.size == 0: return None").body[0]
    if not body or ast.dump(body[0]) != ast.dump(guard):
        raise ValueError("empty population must explicitly return None")
    for step in body[1:-1]:
        if (
            not isinstance(step, ast.Assign)
            or len(step.targets) != 1
            or not isinstance(step.targets[0], ast.Name)
            or step.targets[0].id in env
        ):
            raise ValueError("expected a fresh Boolean local")
        env[step.targets[0].id] = expression(step.value)
    end = body[-1]
    if not isinstance(end, ast.Return) or not isinstance(end.value, ast.Dict):
        raise ValueError("expected a named result")
    fields = tuple(
        k.value if isinstance(k, ast.Constant) else None for k in end.value.keys
    )
    if fields != contract.fields:
        raise ValueError(f"expected ordered fields {contract.fields}")
    outputs = []
    for field, expr in zip(contract.fields, end.value.values, strict=True):
        if (
            not isinstance(expr, ast.Call)
            or expr.args
            or expr.keywords
            or not isinstance(expr.func, ast.Attribute)
            or expr.func.attr != "mean"
        ):
            raise ValueError(f"{field} requires a Boolean mean")
        outputs.append((field, emit("mean", expression(expr.func.value))))
    program = dict(
        named=True,
        framework="NumPy",
        specialization="boolean-means",
        inputs=[(k, []) for k in contract.inputs],
        axis=[],
        calls=calls,
        outputs=outputs,
    )
    spec = dict(
        inputs=contract.inputs,
        fields=contract.fields,
        tables=[
            dict(zip(("ff", "ft", "tf", "tt"), t, strict=True)) for t in contract.tables
        ],
    )
    reply, binary = specification(dict(program=program, specification=spec))
    if reply is True:
        return binary
    if isinstance(reply, dict):
        inputs = ", ".join(
            f"{k}={v}" for k, v in zip(contract.inputs, reply["inputs"], strict=True)
        )
        for name, a, b in zip(
            contract.fields, reply["actual"], reply["expected"], strict=True
        ):
            if a != b:
                raise ValueError(f"{name}: {inputs} gives {int(a)}, expected {int(b)}")
    raise ValueError("invalid Lean specification response")


def _snapshot(value: object) -> bytes:
    if type(value) is not np.ndarray or value.ndim != 1 or value.dtype != np.bool_:
        raise ValueError("expected a one-dimensional NumPy Boolean array")
    return value.astype(np.uint8).tobytes()


def _exact(data: tuple[bytes, bytes], contract: _Contract):
    a, b = data
    if not a or len(a) != len(b) or max(a) > 1 or max(b) > 1:
        raise ValueError("invalid Boolean columns")
    # Count the four joint states independently of the user implementation.
    keys = 2 * np.frombuffer(a, np.uint8) + np.frombuffer(b, np.uint8)
    counts = np.bincount(keys, minlength=4).tolist()
    return tuple(
        (
            name,
            Fraction(
                sum(n for n, keep in zip(counts, table, strict=True) if keep), len(a)
            ),
        )
        for name, table in zip(contract.fields, contract.tables, strict=True)
    )


@dataclass(frozen=True)
class RatePlan:
    """A checked Boolean-rate implementation with optional frozen columns."""

    fn: Callable[..., Any]
    spec: BooleanRates
    contract: _Contract
    identity: str
    checker: str
    columns: tuple[bytes, bytes] | None = None

    @property
    def fields(self) -> tuple[str, str]:
        return self.contract.fields

    @property
    def eligible(self) -> bool:
        return True

    @property
    def reason(self) -> None:
        return None

    def _definition(self) -> o.Definition:
        return o.Definition(
            purpose="metric",
            implementation=self.identity,
            inputs=self.contract.inputs,
            outputs=self.fields,
        )

    def _scope(self) -> o.Data:
        return o.Data(
            format=_SCOPE,
            content=json.dumps(
                [
                    self.spec.definition,
                    self.contract.theorem,
                    self.contract.inputs,
                    self.contract.fields,
                    self.contract.tables,
                    self.spec.sha256,
                    self.identity,
                ]
            ).encode(),
        )

    def _replay(self, columns: tuple[o.Data, ...]):
        if len(columns) != 2 or any(col.format != _FORMAT for col in columns):
            raise ValueError("invalid column evidence")
        return _exact((columns[0].content, columns[1].content), self.contract)

    def _bind(self, args, kwargs):
        bound = inspect.signature(self.fn, follow_wrapped=False).bind(*args, **kwargs)
        left, right = (_snapshot(bound.arguments[k]) for k in self.contract.inputs)
        if len(left) != len(right):
            raise ValueError("columns must have the same length")
        return left, right

    def evaluate(self, *args: Any, **kwargs: Any) -> o.MetricResult | None:
        """Compare live NumPy outputs to exact Lean-derived counts and persist them."""
        if check(self.fn) != replace(self, columns=None):
            raise ValueError("stale compiled metric")
        result = self._evaluate(args, kwargs, None)
        assert result is None or isinstance(result, o.MetricResult)
        return result

    def evaluate_stage(
        self, args, kwargs, coordinates: tuple[Any, ...]
    ) -> tuple[o.MetricResult, Result]:
        """Run the bound plan in the stage's transactional measurement store."""
        result = self._evaluate(args, kwargs, coordinates)
        if not isinstance(result, tuple):
            raise ValueError("undefined metric has no stage measurement")
        return result

    def _evaluate(
        self, args, kwargs, stage: tuple[Any, ...] | None
    ) -> tuple[o.MetricResult, Result] | o.MetricResult | None:
        if self.columns is not None and (args or kwargs):
            raise TypeError("cannot rebind a compiled plan")
        columns = self.columns if self.columns is not None else self._bind(args, kwargs)
        if not columns[0]:
            return None
        request = issue(
            self._definition(),
            {
                k: o.Data(format=_FORMAT, content=b)
                for k, b in zip(self.contract.inputs, columns, strict=True)
            },
            stage,
        )
        result = self.fn(*(np.frombuffer(b, np.bool_) for b in columns))
        values = _exact(columns, self.contract)

        def verify(rows):
            if (
                rows != (values,)
                or type(result) is not dict
                or tuple(result) != self.fields
                or any(
                    type(result[k]) is not np.float64
                    or result[k].tobytes() != np.float64(float(q)).tobytes()
                    for k, q in values
                )
            ):
                raise ValueError("NumPy output differs from exact reference")
            return self._scope()

        return publish(request, values, self.checker, verify, _SCOPE, stage)


def check(fn: Callable[..., Any], *args, **kwargs) -> RatePlan:
    """Reject unsupported syntax and give a concrete counterexample on disagreement."""
    if type(fn) is not FunctionType:
        raise ValueError("expected a function")
    declaration = getattr(fn, "__viper_metric__", None)
    spec = getattr(declaration, "specification", None)
    if declaration is None or not isinstance(spec, BooleanRates):
        raise ValueError("metric needs a Lean specification")
    contract = checked_contract(spec)
    syntax, source = source_of(fn)
    checker = _lower(syntax, contract)
    key = json.dumps(
        [_SCOPE, spec.sha256, spec.definition, declaration.metric_id, source]
    )
    plan = RatePlan(
        fn, spec, contract, hashlib.sha256(key.encode()).hexdigest(), checker
    )
    return replace(plan, columns=plan._bind(args, kwargs)) if args or kwargs else plan
