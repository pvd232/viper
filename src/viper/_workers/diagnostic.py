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
from .._file_identity import verification_scope
from .._metric_signature import MetricSignature
from ..artifact_values import FileObject
from ..metrics import load_metric_object, validate_assignments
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


def _immutable_value(arg: Any, expected: type[Any]) -> bool:
    """Admit frozen coordinate values with immutable storage and fresh headers."""
    if type(arg) is not expected:
        return False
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
    raw = job.path.read_bytes()
    file = FileObject(plan.source.identity, lambda: BytesIO(raw))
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
    # MetricSignature.checkAll_iff covers every distinct ordered assignment.
    requests = tuple(dict.fromkeys(call.request for call in plan.calls))
    # The trusted parent hashes the large binary. Each child opens the
    # file independently and rehashes if its file observation has changed.
    checked = {job.binary: job.checked_file} if job.checked_file else {}
    with verification_scope(checked):
        device = Probe(job.binary, plan.checker)
    with device as probe:
        validate_assignments(job.root, spec, fn, requests, probe)
        worker = EntityWorker(job.root, probe, argument_type=first)
        bank = worker.certify(plan.source, file, plan.source)
    # Delivery.Call.entryFromBank_eq permits changing only the role. Keep
    # the actual value and witness together through every physical entry.
    zeros: set[int] = set()
    for key, slot in bank.items():
        if (
            slot.source != plan.source
            or slot.key != key
            or not _immutable_value(slot.value, first)
        ):
            raise ResolutionError("invalid certified argument")
        if plan.domain == "zero_norm" and not np.any(slot.value.weights):
            zeros.add(key)
    ready: dict[Request, _Call] = {}
    for request in requests:
        try:
            slots = tuple(bank[key] for _, key in request)
        except KeyError as exc:
            raise ResolutionError("missing required key") from exc
        binding = tuple(
            (role, s.key, s.row) for (role, _), s in zip(request, slots, strict=True)
        )
        ready[request] = _Call(
            fn,
            tuple(s.value for s in slots),
            binding,
            any(s.key in zeros for s in slots),
        )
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
