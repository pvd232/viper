"""Bind registered computations to the existing stage application and receipt."""

from __future__ import annotations

import hashlib
import json
import struct
from dataclasses import dataclass
from fractions import Fraction
from types import MappingProxyType
from typing import Any

from . import _methods, _mse, _result
from . import _ontology as o
from ._deferred import _metric_numpy
from ._deferred import _metric_records as store

FORMAT = "viper/registered-computation/1"
_INPUT = "viper/computation-input/1"
_FIELD_INPUTS = MappingProxyType(
    {
        (_methods.kmeans, "points"): "centers",
        (_methods.kmeans, "initial_centers"): "centers",
        (_methods.kmeans, "max_iterations"): "iterations",
        (_methods.silhouette_score, "points"): "centers",
        (_methods.silhouette_score, "labels"): "assignments",
        (_methods.mean_squared_error, "predictions"): "assignments",
        (_methods.mean_squared_error, "targets"): "assignments",
    }
)


def _json(value: Any) -> bytes:
    return json.dumps(value, separators=(",", ":"), allow_nan=False).encode()


def _identity(spec: _methods.Computation, name: str, source: str) -> str:
    return hashlib.sha256(
        _json(
            [
                FORMAT,
                spec.name,
                spec.version,
                spec.sha256,
                spec.specification,
                spec.inputs,
                name,
                source,
            ]
        )
    ).hexdigest()


def summary(value: _result.Scientific) -> tuple[tuple[str, Fraction], ...]:
    """Project the indexed scalar. The full result stays in the verification scope."""
    if isinstance(value, _result.Clustering):
        return (("inertia", value.inertia),)
    if isinstance(value, _result.Bounded):
        rounded = struct.unpack(">d", value.bits.to_bytes(8, "big"))[0]
        return (("value", Fraction.from_float(rounded)),)
    return (("value", value),)


def _scope(spec, identity, source, value):
    return o.Data(
        format=FORMAT,
        content=_json(
            [
                spec.name,
                spec.version,
                spec.sha256,
                identity,
                source,
                _result.encode(value).decode(),
            ]
        ),
    )


def _unpack(scope: o.Data):
    try:
        name, version, digest, identity, source, encoded = json.loads(scope.content)
        spec = _methods.lookup(name)
        value = _result.decode(encoded.encode())
        if (
            version != spec.version
            or digest != spec.sha256
            or scope != _scope(spec, identity, source, value)
            or (spec is _methods.kmeans) != isinstance(value, _result.Clustering)
            or (spec is _methods.mean_squared_error and not isinstance(value, Fraction))
        ):
            raise ValueError("different registered source or output type")
        return spec, identity, source, value
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("invalid registered result") from exc


def restore(records, ref: o.ArtifactRef):
    """Resolve a complete issued result from its original bound verification."""
    result = records.read(ref, o.Result)
    owner = o.ArtifactRef(digest=result.producer.digest)
    checks = records.checks(owner)
    if len(checks) != 1:
        return None
    verdict = records.read(checks[0], o.VerificationResult)
    if verdict.fields.reason != FORMAT:
        return None
    app = records.read(result.producer, o.Application)
    store._specification_record(records, ref, result, app)
    proof = records.read(verdict.producer, o.Application)
    scope = records.read(proof.arguments[1][1], o.Data)
    return _unpack(scope)[3]


def _selected_field(spec: _methods.Computation, name: str, ref: o.ArtifactRef) -> str:
    """Check the selected scientific type against the receiving argument."""
    expected = _FIELD_INPUTS.get((spec, name))
    if expected is None or ref.selector != (expected,):
        raise ValueError(f"invalid selected computation field for {spec.name}.{name}")
    return expected


def _inputs(records, spec, app, coords):
    """Rebuild the complete input packet from immutable argument references."""
    packet = {}
    dependencies = []
    parents = {}
    for name, ref in app.arguments[:-1]:
        if not ref.selector:
            data = records.read(ref, o.Data)
            if data.format != _INPUT:
                raise ValueError("expected a registered computation input")
            packet[name] = json.loads(data.content)
            if _json(packet[name]) != data.content:
                raise ValueError("noncanonical computation input")
            continue
        field = _selected_field(spec, name, ref)
        if ref.digest not in parents:
            _, call, value = store.selected_parent(records, ref, coords)
            if not isinstance(value, _result.Clustering):
                raise ValueError("expected an authenticated clustering")
            parents[ref.digest] = call, value
        call, value = parents[ref.digest]
        if field == "assignments":
            if spec is _methods.silhouette_score and name == "labels":
                if dict(call.arguments)["points"] != dict(app.arguments)["points"]:
                    raise ValueError("assignments require the same ordered points")
            packet[name] = (
                [[str(label), "1"] for label in value.assignments]
                if spec is _methods.mean_squared_error
                else list(value.assignments)
            )
        elif field == "iterations":
            packet[name] = value.iterations
        else:
            packet[name] = [
                [[str(v.numerator), str(v.denominator)] for v in r]
                for r in value.centers
            ]
        dependencies.append((name, ref.digest, field))
    if tuple(packet) != spec.inputs:
        raise ValueError("registered argument order differs")
    return _json(packet), tuple(dependencies)


def validate(definition, coords, scope, values):
    """Bind a stage observation to its immutable result, inputs and registry version."""
    spec, identity, source, value = _unpack(scope)
    if (
        definition.purpose != "metric"
        or definition.inputs != (*spec.inputs, "recording")
        or definition.outputs != tuple(k for k, _ in values)
        or identity != definition.implementation
        or identity != _identity(spec, coords[3], source)
        or (not source and coords[3] != spec.name)
        or (source and spec is not _methods.mean_squared_error)
        or coords[-1] != (spec is _methods.kmeans)
        or summary(value) != values
    ):
        raise ValueError("different registered computation")
    return spec, identity, value


@dataclass(frozen=True)
class RegisteredPlan:
    """A pinned Lean evaluator shared by stage dispatch and publication replay."""

    spec: _methods.Computation
    identity: str
    checker: str
    source: str

    @classmethod
    def compile(cls, fn):

        if _methods.registered(fn):
            spec, name, source = fn, fn.name, ""
        else:
            declaration = fn.__viper_metric__
            spec, name = declaration.specification, declaration.metric_id
            if spec is not _methods.mean_squared_error:
                raise ValueError("unsupported registered implementation")
            source = _mse.check(fn)
        pin = _metric_numpy._checker_pin()
        if pin is None:
            raise ValueError("registered Lean evaluator unavailable")
        return cls(spec, _identity(spec, name, source), pin.sha256, source)

    @property
    def fields(self):
        return ("inertia",) if self.spec is _methods.kmeans else ("value",)

    def _definition(self):
        return o.Definition(
            purpose="metric",
            implementation=self.identity,
            inputs=self.spec.inputs,
            outputs=self.fields,
        )

    def evaluate_stage(self, args, kwargs, coordinates):
        bound = self.spec.bind(*args, **kwargs)
        selected = {}
        explicit = {}
        for name, argument in bound.items():
            if isinstance(argument, _result.Selected):
                selected[name] = argument.ref
            elif isinstance(argument, o.ArtifactRef):
                selected[name] = explicit[name] = argument
            else:
                continue
            _selected_field(self.spec, name, selected[name])
        # A named selector supplies only an identity. Implicit selections still
        # supply their original values so the comparison below detects changes.
        if explicit:
            with store._records() as records:
                for name, ref in explicit.items():
                    bound[name] = records.resolve(ref)
        packet = self.spec.encode(**bound)
        mapping: dict[str, o.Data | o.ArtifactRef] = {}
        for name, raw in json.loads(packet).items():
            mapping[name] = (
                selected[name]
                if name in selected
                else o.Data(format=_INPUT, content=_json(raw))
            )
        owner = store.issue_stage_batch(self._definition(), mapping, coordinates)
        with store._records() as records:
            app = records.read(owner.select(0), o.Application)
            saved, _ = _inputs(records, self.spec, app, coordinates)
        if saved != packet:
            raise ValueError("selected field differs from its recorded values")

        _metric_numpy.check_registered_evaluator(self.checker)
        value = _result.payload(self.spec.replay(saved))
        _metric_numpy.check_registered_evaluator(self.checker)
        rows = summary(value)

        def verify(observed):
            if observed != (rows,):
                raise ValueError("summary differs from registered result")
            return _scope(self.spec, self.identity, self.source, value)

        measured, evaluation = store.publish_stage_batch(
            owner, (rows,), self.checker, verify, FORMAT, coordinates
        )
        return _result.attach(measured, value), evaluation

    def replay(self, records, app, coords, scope):
        spec, identity, source, value = _unpack(scope)
        if spec is not self.spec or identity != self.identity or source != self.source:
            raise ValueError("wrong computation implementation or specification")
        packet, deps = _inputs(records, spec, app, coords)

        _metric_numpy.check_registered_evaluator(self.checker)
        actual = _result.payload(spec.replay(packet))
        _metric_numpy.check_registered_evaluator(self.checker)
        if _result.encode(actual) != _result.encode(value):
            raise ValueError("registered output differs from exact Lean replay")
        return value, deps
