"""Prepare a fixed plan once in this process and retain every physical call."""

from __future__ import annotations

import inspect
import sys
from collections.abc import Callable
from dataclasses import dataclass, fields, is_dataclass
from io import BytesIO
from typing import Any, get_type_hints

import numpy as np

from .._cloud import canonical_json_bytes
from .._diagnostic import Execution, Job, Observation, Outcome, Runtime, ZeroNorm
from .._entity_probe import Probe, ResolutionError
from .._entity_resolution import EntityWorker, Request
from .._metric_signature import MetricSignature
from ..artifact_values import FileObject
from ..metrics import load_metric_object, validate_assignment
from ..references import FileIdentity
from ..repository import resolve_path


@dataclass(frozen=True, slots=True)
class _Call:
    """Exclude a second lookup or argument projection from the execution path."""

    function: Callable[..., float]
    args: tuple[Any, ...]
    binding: tuple[tuple[str, int, int], ...]
    zero: bool

    def invoke(self) -> Outcome:
        """Call the original positional tuple exactly once per occurrence."""
        try:
            result = self.function(*self.args)
        except ZeroNorm:
            if not self.zero:
                raise ResolutionError("invalid zero_norm outcome") from None
            return Outcome(reason="zero_norm")
        if self.zero or type(result) is not float:
            raise ResolutionError("unexpected metric outcome")
        return Outcome(value=result)


def _immutable_value(arg: Any) -> bool:
    """Admit frozen coordinate values with immutable storage and fresh headers."""
    if not is_dataclass(arg) or not getattr(type(arg), "__dataclass_params__").frozen:
        return False
    if hasattr(arg, "__dict__") or arg.weights is arg.weights:
        return False
    for field in fields(arg):
        data = getattr(arg, field.name)
        if type(data) is bytes:
            continue
        if type(data) is not tuple or any(type(x) is not str for x in data):
            return False
    return True


def _initialize(job: Job) -> dict[Request, _Call]:
    """Keep one verified tuple per exact ordered assignment in this activation."""
    job.check()
    plan = job.plan
    spec = plan.metric
    signature = spec.signature
    if not isinstance(signature, MetricSignature):
        raise ResolutionError("missing signature")
    probe = Probe(job.binary, plan.checker)
    raw = job.path.read_bytes()
    identity = FileIdentity.from_bytes(raw)
    if identity != plan.source.identity:
        raise ResolutionError("producer file changed")
    file = FileObject(identity, lambda: BytesIO(raw))
    for ref in (spec.implementation, signature.value_type):
        path = resolve_path(job.root, ref.path, operation="read")
        if FileIdentity.from_bytes(path.read_bytes()) != FileIdentity(
            sha256=ref.sha256, bytes=ref.bytes
        ):
            raise ResolutionError("metric source changed")
    module = resolve_path(job.root, spec.implementation.path, operation="read")
    fn = load_metric_object(module, spec.implementation.symbol)
    first = get_type_hints(fn)[signature.names[0]]
    if not inspect.isclass(first):
        raise ResolutionError("invalid role class")
    worker = EntityWorker(job.root, probe, argument_type=first)
    ready: dict[Request, _Call] = {}
    for call in plan.calls:
        request = call.request
        if request in ready:
            continue
        validate_assignment(job.root, spec, fn, request, probe)
        slots, args = worker.prepare(plan.source, file, plan.source, request)
        if tuple((s.role, s.key) for s in slots) != request or any(
            s.source != plan.source or type(s.value) is not first for s in slots
        ):
            raise ResolutionError("inconsistent argument binding")
        if any(a is not s.value for a, s in zip(args, slots, strict=True)):
            raise ResolutionError("second argument projection")
        # Observations and positions come from the same private immutable slots.
        if not all(_immutable_value(a) for a in args):
            raise ResolutionError(
                "argument requires immutable storage and stable coordinates"
            )
        binding = tuple((s.role, s.key, s.row) for s in slots)
        zero = plan.domain == "zero_norm" and any(not np.any(a.weights) for a in args)
        ready[request] = _Call(fn, args, binding, zero)
    return ready


def execute(job: Job) -> Execution:
    """Finish all checks before any metric enters. Never cache a score."""
    ready = _initialize(job)
    results = []
    for ordinal, call in enumerate(job.plan.calls):
        prepared = ready[call.request]
        results.append(
            Observation(
                ordinal=ordinal,
                field=call.field,
                binding=prepared.binding,
                outcome=prepared.invoke(),
            )
        )
    job.check()
    return Execution(
        execution=getattr(job.authorization, job.purpose),
        purpose=job.purpose,
        origin=job.authorization.origin,
        plan=job.authorization.plan,
        runtime=Runtime.current(),
        source=job.plan.source,
        observations=tuple(results),
    )


if __name__ == "__main__":
    sys.stdout.buffer.write(
        canonical_json_bytes(execute(Job.model_validate_json(sys.stdin.buffer.read())))
    )
