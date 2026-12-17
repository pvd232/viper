"""Prepare a fixed plan once in this process and retain every physical call."""

from __future__ import annotations

import inspect
import struct
import sys
from collections.abc import Callable
from dataclasses import dataclass, fields, is_dataclass
from io import BytesIO
from typing import Any, get_type_hints

import numpy as np

from .._diagnostic import (
    Execution,
    Job,
    Observation,
    Outcome,
    Runtime,
    ZeroNorm,
    authorizations_json,
    executions_json,
)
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

    def invoke(self, prior: Outcome | None = None) -> Outcome:
        """Call the original positional tuple exactly once per occurrence."""
        try:
            result = self.function(*self.args)
        except ZeroNorm:
            if not self.zero:
                raise ResolutionError("invalid zero_norm outcome") from None
            return Outcome(reason="zero_norm")
        if self.zero or type(result) is not float:
            raise ResolutionError("unexpected metric outcome")
        # The metric has run. Equality of binary64 encodings, including
        # signed zero, allows the same immutable outcome to represent this word.
        if (
            prior is not None
            and prior.value is not None
            and struct.pack(">d", result) == struct.pack(">d", prior.value)
        ):
            return prior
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
        if plan.domain == "zero_norm" and not np.any(
            slot.value.weights.view("<u4") & 0x7FFFFFFF
        ):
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


def execute(job: Job) -> tuple[Execution, ...]:
    """Certify once, then score each occurrence under its own authorization."""
    return _score(job, _initialize(job))


def _score(
    job: Job, ready: dict[Request, _Call], prior: tuple[Observation, ...] = ()
) -> tuple[Execution, ...]:
    """Execute every occurrence using this process's certified objects."""
    executions = []
    # A lockstep verifier can repeat the same hidden counter. Check the
    # first owner last, without touching the order of calls within any owner.
    rotate = job.purpose == "verification" and bool(job.following)
    order = (
        (*job.following, job.authorization)
        if rotate
        else (job.authorization, *job.following)
    )
    for auth in order:
        results = []
        for ordinal, call in enumerate(job.plan.calls):
            prepared = ready[call.request]
            old = prior[ordinal] if prior else None
            outcome = prepared.invoke(old.outcome if old else None)
            if (
                old
                and old.outcome is outcome
                and old.binding == prepared.binding
                and old.field == call.field
                and old.ordinal == ordinal
            ):
                results.append(old)
                continue
            results.append(
                Observation(
                    ordinal=ordinal,
                    field=call.field,
                    binding=prepared.binding,
                    outcome=outcome,
                )
            )
        runtime = Runtime.current()
        if runtime != job.plan.runtime:
            raise ResolutionError("diagnostic runtime changed")
        executions.append(
            Execution(
                execution=getattr(auth, job.purpose),
                purpose=job.purpose,
                origin=auth.origin,
                plan=auth.plan,
                runtime=runtime,
                source=job.plan.source,
                observations=tuple(results),
            )
        )
    if rotate:
        # Diagnostic.Batch.restore_order restores whole executions, IDs included.
        executions.insert(0, executions.pop())
    return tuple(executions)


def _serve() -> None:
    """Consume consecutive groups of one plan under Batch.run_append."""
    first = Job.model_validate_json(sys.stdin.buffer.readline())
    ready = _initialize(first)
    initial = _score(first, ready)
    prior = initial[0].observations
    sys.stdout.buffer.write(executions_json.dump_json(initial) + b"\n")
    del initial
    sys.stdout.buffer.flush()
    # Subsequent messages can supply authorizations only. The plan, purpose,
    # executable, source and prepared arguments stay private to this worker.
    for line in sys.stdin.buffer:
        group = authorizations_json.validate_json(line)
        if not group:
            raise ResolutionError("empty diagnostic request")
        job = first.model_copy(
            update={"authorization": group[0], "following": group[1:]}
        )
        job.check()
        sys.stdout.buffer.write(
            executions_json.dump_json(_score(job, ready, prior)) + b"\n"
        )
        sys.stdout.buffer.flush()


if __name__ == "__main__" and sys.argv[1:] == ["--serve"]:
    _serve()
elif __name__ == "__main__" and sys.argv[1:] == ["--serve-numpy"]:
    from .._metric_numpy import serve as serve_numpy

    serve_numpy()
elif __name__ == "__main__" and sys.argv[1:] == ["--numpy-metric"]:
    from .._metric_numpy import run_worker as run_numpy_worker

    sys.stdout.buffer.write(run_numpy_worker(sys.stdin.buffer.read()))
elif __name__ == "__main__" and sys.argv[1:] == ["--portable-v2"]:
    from .._portable_rational_replay import run_worker as run_rational_worker

    sys.stdout.buffer.write(run_rational_worker(sys.stdin.buffer.read()))
elif __name__ == "__main__" and sys.argv[1:] == ["--portable"]:
    from .._portable_execution import run_worker

    sys.stdout.buffer.write(run_worker(sys.stdin.buffer.read()))
elif __name__ == "__main__":
    sys.stdout.buffer.write(
        executions_json.dump_json(
            execute(Job.model_validate_json(sys.stdin.buffer.read()))
        )
    )
