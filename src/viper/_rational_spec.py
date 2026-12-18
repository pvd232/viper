"""Require a kernel-checked identity for the exact scalar program before dispatch."""

from __future__ import annotations

import ast
import hashlib
import inspect
import json
import os
import re
import struct
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, replace
from fractions import Fraction
from functools import lru_cache
from types import FunctionType
from typing import Any

from . import _ontology as o
from ._metric_call import Result
from ._spec_compiler import issue, publish, source_of
from .specifications import RationalSpec

_OPS: dict[type[ast.operator], str] = {
    ast.Add: "add",
    ast.Sub: "sub",
    ast.Mult: "mul",
    ast.Div: "div",
}
_FORMAT = "viper/rational-specification/1"


def _scalar(f: ast.FunctionDef, spec: RationalSpec) -> str:
    args = f.args
    if (
        tuple(a.arg for a in args.args) != spec.inputs
        or args.vararg
        or args.kwarg
        or args.defaults
        or args.kwonlyargs
        or args.posonlyargs
    ):
        raise ValueError(f"expected ordered inputs {spec.inputs}")
    body = f.body[1:] if ast.get_docstring(f) is not None else f.body
    if len(body) != 1 or not isinstance(body[0], ast.Return) or body[0].value is None:
        raise ValueError("expected a single rational return expression")

    def lower(n: ast.expr) -> dict[str, Any]:
        if isinstance(n, ast.Name) and n.id in spec.inputs:
            return dict(op="scalarInput", binding=n.id)
        if isinstance(n, ast.Constant) and type(n.value) is int:
            return dict(op="literal", value=dict(numerator=n.value, denominator=1))
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
            return dict(op="sub", left=lower(ast.Constant(0)), right=lower(n.operand))
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            if isinstance(n.op, ast.Div) and not any(
                isinstance(node, ast.Name) for node in ast.walk(n)
            ):
                raise ValueError(
                    "literal division introduces Python binary64 arithmetic"
                )
            return dict(op=_OPS[type(n.op)], left=lower(n.left), right=lower(n.right))
        raise ValueError("unsupported rational syntax")

    return json.dumps(
        dict(
            inputs=spec.inputs, scalar=dict(version=2, expression=lower(body[0].value))
        )
    )


def _checked_source(spec: RationalSpec):
    if not re.fullmatch(
        r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)*", spec.module
    ) or not re.fullmatch(
        re.escape(spec.module) + r"\.[A-Za-z][A-Za-z0-9_]*", spec.definition
    ):
        raise ValueError("invalid Lean declaration")
    if not all(re.fullmatch("[a-zA-Z_][a-zA-Z0-9_]*", name) for name in spec.inputs):
        raise ValueError("invalid input name")
    if spec.sha256 != spec.fingerprint():
        raise ValueError("Lean source changed, regenerate the specification")


@lru_cache(maxsize=64)
def _prove(spec: RationalSpec, packet: str, checker: str) -> str:
    from ._binaries import proof_modules  # noqa: PLC0415
    from ._portable_checker import specification  # noqa: PLC0415

    term, pin = specification(json.loads(packet), rational=True)
    if pin != checker or type(term) is not str:
        raise ValueError("invalid Lean scalar compiler reply")
    # Check the emitted Lean term against the original named IR before proving it.
    wire = json.dumps(json.dumps(json.loads(packet)["scalar"]))
    names = " ".join(f"x{i}" for i in range(len(spec.inputs)))
    env = (
        "".join(
            f'if i = "{name}" then some x{i} else '
            for i, name in enumerate(spec.inputs)
        )
        + "none"
    )
    theorem = f"""import Portable.Certification.Specification
import {spec.module}
import Lean
open Portable.Certification.Specification Portable.Rational
set_option linter.unusedSimpArgs false
set_option maxHeartbeats 120000
private def viperTerm : Scalar := {term}
open Lean in
run_cmd do
  let .ok wire := Json.parse {wire} | throwError "invalid expression"
  unless encodeScalar viperTerm == wire do throwError "different expression"
theorem viperMatch ({names} : Rat) :
    interpret (fun i => {env}) viperTerm = {spec.definition} {names} := by
  simp [viperTerm, interpret, {spec.definition}, over, plus, minus, times,
        Portable.Rational.quotient]
  <;> grind (branches := 6)
open Lean in
run_cmd do
  for ax in ← collectAxioms ``viperMatch do
    unless [``propext, ``Classical.choice, ``Quot.sound].contains ax do
      throwError "unexpected axiom {{ax}}"
  logInfo "verified"
"""
    subprocess.run(
        ["lake", "build", spec.module],
        cwd=spec.root,
        timeout=90,
        capture_output=True,
        check=True,
    )
    paths = os.pathsep.join(
        (str(proof_modules()), str(spec.root / ".lake/build/lib/lean"))
    )
    try:
        run = subprocess.run(
            ["lean", "--stdin"],
            cwd=spec.root,
            input=theorem,
            text=True,
            timeout=20,
            env={**os.environ, "LEAN_PATH": paths},
            capture_output=True,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError(
            "Lean proof timed out, specification remains unproved"
        ) from exc
    if run.returncode or run.stdout.strip() != "verified" or run.stderr:
        raise ValueError(
            f"Lean could not prove equality including definedness: {run.stdout[:450]}"
        )
    _checked_source(spec)
    return theorem


@dataclass(frozen=True)
class RationalPlan:
    """A checked exact scalar formula, including its domain of definition."""

    fn: Callable[..., Any]
    spec: RationalSpec
    packet: str
    proof: str
    identity: str
    checker: str
    arguments: tuple[Fraction, ...] | None = None
    eligible = True
    reason = None
    fields = ("value",)

    def _bind(self, args, kwargs) -> tuple[Fraction, ...]:
        bound = inspect.signature(self.fn, follow_wrapped=False).bind(*args, **kwargs)
        values = tuple(bound.arguments[n] for n in self.spec.inputs)
        if any(type(x) not in (int, Fraction) for x in values):
            raise TypeError("expected exact integers or Fractions")
        return tuple(map(Fraction, values))

    def _definition(self) -> o.Definition:
        return o.Definition(
            purpose="metric",
            implementation=self.identity,
            inputs=self.spec.inputs,
            outputs=self.fields,
        )

    def _scope(self) -> o.Data:
        return o.Data(
            format=_FORMAT,
            content=json.dumps(
                [
                    self.spec.definition,
                    self.spec.sha256,
                    self.identity,
                    self.packet,
                    self.proof,
                ]
            ).encode(),
        )

    def _exact(self, values: tuple[Fraction, ...]) -> Fraction | None:
        from ._metric_numpy import rational_values  # noqa: PLC0415

        job = json.loads(self.packet)
        job["values"] = [(str(q.numerator), str(q.denominator)) for q in values]
        reply = rational_values(job, self.checker)
        if reply is None:
            return None
        if not isinstance(reply, list) or len(reply) != 3:
            raise ValueError("invalid Lean evaluation")
        num, den, bits = map(int, reply)
        q = Fraction(num, den)
        if struct.pack(">d", float(q)) != bits.to_bytes(8, "big"):
            raise ValueError("binary64 encoding differs")
        return q

    def _replay(self, columns: tuple[o.Data, ...]):
        if len(columns) != len(self.spec.inputs) or any(
            c.format != "viper/rational-input/1" for c in columns
        ):
            raise ValueError("invalid rational inputs")
        values = tuple(Fraction(c.content.decode()) for c in columns)
        if tuple(str(v).encode() for v in values) != tuple(c.content for c in columns):
            raise ValueError("noncanonical rational inputs")
        q = self._exact(values)
        if q is None:
            raise ValueError("undefined rational result")
        return (("value", q),)

    def evaluate(self, *args: Any, **kwargs: Any) -> o.MetricResult | None:
        """Run the exact IR in Lean and check the Python calculation."""
        if check(self.fn) != replace(self, arguments=None):
            raise ValueError("stale rational plan")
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
        if self.arguments is not None and (args or kwargs):
            raise TypeError("cannot rebind a compiled plan")
        values = (
            self.arguments if self.arguments is not None else self._bind(args, kwargs)
        )
        request = issue(
            self._definition(),
            {
                k: o.Data(format="viper/rational-input/1", content=str(v).encode())
                for k, v in zip(self.spec.inputs, values, strict=True)
            },
            stage,
        )
        q = self._exact(values)
        if q is None:
            return None
        actual = self.fn(*values)

        def verify(rows):
            if (
                type(actual) not in (int, Fraction)
                or actual != q
                or rows != ((("value", q),),)
            ):
                raise ValueError("live exact execution disagrees with Lean")
            return self._scope()

        return publish(request, (("value", q),), self.checker, verify, _FORMAT, stage)


def check(fn: Callable[..., Any], *args, **kwargs) -> RationalPlan:
    """Prove the compiled function for every rational input, or fail closed."""
    from ._metric_numpy import _checker_pin  # noqa: PLC0415

    if type(fn) is not FunctionType:
        raise ValueError("expected a rational function")
    declaration = getattr(fn, "__viper_metric__")
    spec = declaration.specification
    _checked_source(spec)
    syntax, source = source_of(fn)
    packet = _scalar(syntax, spec)
    pin = _checker_pin()
    if pin is None:
        raise ValueError("missing VIPER Lean compiler")
    proof = _prove(spec, packet, pin.sha256)
    data = json.dumps(
        [_FORMAT, spec.sha256, spec.definition, packet, declaration.metric_id, source]
    )
    plan = RationalPlan(
        fn, spec, packet, proof, hashlib.sha256(data.encode()).hexdigest(), pin.sha256
    )
    return replace(plan, arguments=plan._bind(args, kwargs)) if args or kwargs else plan
