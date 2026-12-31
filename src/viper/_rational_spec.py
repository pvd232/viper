"""Require a kernel-checked identity for the exact scalar program before dispatch."""

from __future__ import annotations

import ast
import hashlib
import inspect
import json
import os
import re
import struct
from collections.abc import Callable
from dataclasses import dataclass, replace
from fractions import Fraction
from functools import lru_cache
from types import FunctionType
from typing import Any

from . import _ontology as o
from . import _result
from . import _subprocess as subprocess
from ._binaries import proof_modules
from ._deferred import _metric_numpy, _portable_checker, metrics
from ._deferred import _metric_records as store
from ._metric_call import Result
from ._spec_compiler import issue, publish, source_of
from .specifications import RationalSpec, verify_projects

_FORMAT = "viper/rational-specification/2"
_INPUT = "viper/rational-input/1"
_Bindings = tuple[tuple[str, str, str, Callable[..., Any]], ...]


def _identity(digest, name, packet, metric_id, source_digest, policy):
    raw = json.dumps([_FORMAT, digest, name, packet, metric_id, source_digest, policy])
    return hashlib.sha256(raw.encode()).hexdigest()


def _selected_scalar(records, ref, coords, expected):
    """Recover a scalar from its exact proof, never the binary64 field index."""
    observation, _, value = store.selected_parent(records, ref, coords)
    field = ref.selector[0]
    if expected is not None and (observation.plan, field) != expected:
        raise ValueError("wrong producer or field for required argument")
    if observation.kind == "registered":
        if isinstance(value, _result.Clustering):
            if field == "iterations":
                return Fraction(value.iterations)
            if field == "inertia":
                return value.inertia
        if type(value) is Fraction and field == "value":
            return value
        raise ValueError("expected an exact scalar, not a bounded or structured result")
    if field not in observation.fields:
        raise ValueError("unknown scalar field")
    return dict(observation.exact)[field]


def resolve_inputs(records, arguments, coords, policy):
    """Check each required edge and normalize exact values for the Lean evaluator."""
    required, same = policy
    rules = {key: (plan, field) for key, plan, field in required}
    if len(rules) != len(required) or tuple(rules) != tuple(
        k for k, _ in arguments if k in rules
    ):
        raise ValueError("invalid required argument policy")
    if tuple(same) != tuple(k for k in rules if k in same):
        raise ValueError("noncanonical same-result argument order")
    if same and (
        len(same) < 2 or len(set(same)) != len(same) or not set(same) <= rules.keys()
    ):
        raise ValueError("invalid same-result group")
    values = []
    dependencies = []
    shared = set()
    for key, ref in arguments:
        if isinstance(ref, o.ArtifactRef) and ref.selector:
            value = _selected_scalar(records, ref, coords, rules.get(key))
            dependencies.append((key, ref.digest, ref.selector[0]))
            if key in same:
                shared.add(ref.digest)
        else:
            if key in rules:
                raise ValueError(f"{key} requires a selected result field")
            data = ref if isinstance(ref, o.Data) else records.read(ref, o.Data)
            if data.format != _INPUT:
                raise ValueError("expected a rational literal")
            value = Fraction(data.content.decode())
            if str(value).encode() != data.content:
                raise ValueError("noncanonical rational input")
        values.append(value)
    if same and len(shared) != 1:
        raise ValueError("selected fields must belong to the same result")
    return tuple(values), tuple(dependencies)


def validate(records, app, coords, body, *, follow=True):
    """Reconstruct the pinned argument contract from a sealed verification scope."""
    name, digest, identity, packet, _, source_digest, policy = body
    if identity != _identity(digest, name, packet, coords[3], source_digest, policy):
        raise ValueError("different rational argument policy")
    if not follow:
        return ()
    _, dependencies = resolve_inputs(records, app.arguments[:-1], coords, policy)
    return dependencies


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

    def project(n: ast.expr) -> list[Any]:
        # Preserve Python node and operator names. Lean owns promotion and lowering.
        if isinstance(n, ast.Name) and n.id in spec.inputs:
            return ["Name", n.id]
        if isinstance(n, ast.Constant) and type(n.value) is int:
            return ["Constant", str(n.value)]
        if isinstance(n, ast.UnaryOp):
            return ["UnaryOp", type(n.op).__name__, project(n.operand)]
        if isinstance(n, ast.BinOp):
            return ["BinOp", type(n.op).__name__, project(n.left), project(n.right)]
        raise ValueError("unsupported rational syntax")

    return json.dumps(dict(inputs=spec.inputs, python=project(body[0].value)))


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
def _prove(spec: RationalSpec, source: str, checker: str) -> tuple[str, str]:
    request = json.loads(source)
    reply, pin = _portable_checker.specification(request, rational=True)
    if (
        pin != checker
        or not isinstance(reply, dict)
        or set(reply) != {"source", "scalar"}
        or type(reply["source"]) is not str
        or not isinstance(reply["scalar"], dict)
    ):
        raise ValueError("invalid Lean scalar compiler reply")
    # Bind both sides of the proof to the projected tree and the stored v2 IR.
    tree = json.dumps(json.dumps(request["python"]))
    wire = json.dumps(json.dumps(reply["scalar"]))
    packet = json.dumps(dict(inputs=spec.inputs, scalar=reply["scalar"]))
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
private def viperSource : PythonScalar.Expr := {reply["source"]}
private def viperTerm : Scalar := PythonScalar.lower viperSource
private theorem viperValid :
    PythonScalar.valid {json.dumps(spec.inputs)} viperSource = true := by
  decide
open Lean in
run_cmd do
  let .ok tree := Json.parse {tree} | throwError "invalid Python tree"
  unless PythonScalar.encode viperSource == tree do throwError "different Python tree"
  let .ok wire := Json.parse {wire} | throwError "invalid expression"
  unless encodeScalar viperTerm == wire do throwError "different expression"
theorem viperMatch ({names} : Rat) :
    interpret (fun i => {env}) viperTerm = {spec.definition} {names} := by
  simp [viperTerm, viperSource, PythonScalar.lower, interpret,
        {spec.definition}, over, plus, minus, times, Portable.Rational.quotient,
        Rat.sub_eq_add_neg, Rat.zero_add]
  <;> grind (branches := 6)
theorem viperSourceMatch ({names} : Rat) :
    (PythonScalar.eval (fun i => {env}) viperSource).map PythonScalar.Value.rat =
      {spec.definition} {names} := by
  rw [PythonScalar.lower_correct _ _ _ viperValid]
  exact viperMatch {names}
open Lean in
run_cmd do
  for ax in ← collectAxioms ``viperSourceMatch do
    unless [``propext, ``Classical.choice, ``Quot.sound].contains ax do
      throwError "unexpected axiom {{ax}}"
  logInfo "verified"
"""
    paths = os.pathsep.join(
        (str(proof_modules()), str(spec.root / ".lake/build/lib/lean"))
    )
    run = subprocess.run(
        ["lean", "--stdin"],
        cwd=spec.root,
        input=theorem,
        text=True,
        env={**os.environ, "LEAN_PATH": paths},
        capture_output=True,
    )
    if run.returncode or run.stdout.strip() != "verified" or run.stderr:
        raise ValueError(
            f"Lean could not prove equality including definedness: {run.stdout[:450]}"
        )
    _checked_source(spec)
    return packet, theorem


@dataclass(frozen=True)
class RationalPlan:
    """A checked exact scalar formula, including its domain of definition."""

    fn: Callable[..., Any]
    spec: RationalSpec
    packet: str
    proof: str
    identity: str
    checker: str
    source_digest: str
    bindings: _Bindings
    same_result: tuple[str, ...]
    arguments: tuple[Fraction, ...] | None = None
    eligible = True
    reason = None
    fields = ("value",)

    @property
    def parents(self) -> dict[str, Callable[..., Any]]:
        """Resolve only producer functions from the trusted local declaration."""
        return {plan: fn for _, plan, _, fn in self.bindings}

    @property
    def policy(self):
        return (
            tuple((key, plan, name) for key, plan, name, _ in self.bindings),
            self.same_result,
        )

    def _bind(self, args, kwargs) -> tuple[Fraction, ...]:
        if self.bindings:
            raise ValueError("required result arguments need a stage evaluation")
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
                    self.source_digest,
                    self.policy,
                ]
            ).encode(),
        )

    def _exact(self, values: tuple[Fraction, ...]) -> Fraction | None:

        job = json.loads(self.packet)
        job["values"] = [(str(q.numerator), str(q.denominator)) for q in values]
        reply = _metric_numpy.rational_values(job, self.checker)
        if reply is None:
            return None
        if not isinstance(reply, list) or len(reply) != 3:
            raise ValueError("invalid Lean evaluation")
        num, den, bits = map(int, reply)
        q = Fraction(num, den)
        if struct.pack(">d", float(q)) != bits.to_bytes(8, "big"):
            raise ValueError("binary64 encoding differs")
        return q

    def replay(self, records, app, coords, scope):
        """Check the pinned contract before evaluating the exact saved operands."""
        if scope != self._scope():
            raise ValueError("different rational verification scope")
        values, dependencies = resolve_inputs(
            records, app.arguments[:-1], coords, self.policy
        )
        q = self._exact(values)
        if q is None:
            raise ValueError("undefined rational result")
        return (("value", q),), dependencies

    def evaluate(self, *args: Any, **kwargs: Any) -> o.Result | None:
        """Run the exact IR in Lean and check the Python calculation."""
        if check(self.fn) != replace(self, arguments=None):
            raise ValueError("stale rational plan")
        result = self._evaluate(args, kwargs, None)
        assert result is None or isinstance(result, o.Result)
        return result

    def evaluate_stage(
        self, args, kwargs, coordinates: tuple[Any, ...]
    ) -> tuple[o.Result, Result]:
        """Run the bound plan in the stage's transactional measurement store."""
        result = self._evaluate(args, kwargs, coordinates)
        if not isinstance(result, tuple):
            raise ValueError("undefined metric has no stage measurement")
        return result

    def _evaluate(
        self, args, kwargs, stage: tuple[Any, ...] | None
    ) -> tuple[o.Result, Result] | o.Result | None:
        if self.arguments is not None and (args or kwargs):
            raise TypeError("cannot rebind a compiled plan")
        mapping: dict[str, o.Data | o.ArtifactRef] = {}
        if stage is None:
            values = (
                self.arguments
                if self.arguments is not None
                else self._bind(args, kwargs)
            )
            mapping.update(
                (k, o.Data(format=_INPUT, content=str(q).encode()))
                for k, q in zip(self.spec.inputs, values, strict=True)
            )
        else:
            bound = inspect.signature(self.fn, follow_wrapped=False).bind(
                *args, **kwargs
            )
            for name in self.spec.inputs:
                argument = bound.arguments[name]
                if isinstance(argument, o.Result):
                    argument = _result.scalar_ref(argument)
                if isinstance(argument, o.ArtifactRef) and argument.selector:
                    mapping[name] = argument
                elif type(argument) in (int, Fraction):
                    mapping[name] = o.Data(
                        format=_INPUT, content=str(Fraction(argument)).encode()
                    )
                else:
                    raise TypeError(
                        "expected an exact integer, Fraction or selected result"
                    )
            with store._records() as records:
                values, _ = resolve_inputs(
                    records, tuple(mapping.items()), stage, self.policy
                )
        request = issue(self._definition(), mapping, stage)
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
    if type(fn) is not FunctionType:
        raise ValueError("expected a rational function")
    declaration = getattr(fn, "__viper_metric__")
    spec = declaration.specification
    _checked_source(spec)
    syntax, source = source_of(fn)
    tree = _scalar(syntax, spec)
    pin = _metric_numpy._checker_pin()
    if pin is None:
        raise ValueError("missing VIPER Lean compiler")
    verify_projects(spec)
    packet, proof = _prove(spec, tree, pin.sha256)
    parents = {}
    bindings = []
    for key, fn_parent, field in declaration.requires:
        if fn_parent not in parents:
            parents[fn_parent] = metrics._compile_specification(fn_parent)
        parent = parents[fn_parent]
        if field not in parent.fields and not (
            getattr(parent.spec, "name", None) == "kmeans" and field == "iterations"
        ):
            raise ValueError(f"unknown scalar field {field!r}")
        bindings.append((key, parent.identity, field, fn_parent))
    policy = (
        tuple((key, identity, field) for key, identity, field, _ in bindings),
        declaration.same_result,
    )
    source_digest = hashlib.sha256(source.encode()).hexdigest()
    identity = _identity(
        spec.sha256,
        spec.definition,
        packet,
        declaration.metric_id,
        source_digest,
        policy,
    )
    plan = RationalPlan(
        fn,
        spec,
        packet,
        proof,
        identity,
        pin.sha256,
        source_digest,
        tuple(bindings),
        declaration.same_result,
    )
    return replace(plan, arguments=plan._bind(args, kwargs)) if args or kwargs else plan
