"""Run checked array expressions over authenticated groups on the exact CPU path."""

from __future__ import annotations

import hashlib
import json
import math
import os
import struct
import sys
import uuid
from collections.abc import Callable, Generator, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from fractions import Fraction
from typing import Any, Literal, cast, get_args

import numpy as np
from pydantic import StrictBool, StrictInt, TypeAdapter

from . import _portable_checker as checker
from . import _portable_numpy as numpy
from . import _portable_rational_graph as graph
from . import _portable_tensors, diagnostics
from . import _portable_tree as tree
from . import _subprocess as subprocess
from ._cloud import canonical_json_bytes
from ._file_identity import identify_path
from ._methods import lookup
from ._metric_call import (
    Arithmetic,
    Group,
    PortableObservation,
    Reason,
    Result,
    WorkerTrace,
)
from ._portable_projection import Member, Projection, Selection
from ._portable_run import installed_checker
from ._portable_sharing import units
from ._portable_types import Binary64, ExactFields
from ._schema import SHA256, ProtocolModel
from .evidence import VerificationError
from .references import _FileIdentity

_Answer = tuple[str, tuple[Binary64, StrictBool], StrictInt, StrictInt]
_answers = TypeAdapter(tuple[_Answer, ...])


class _Request(ProtocolModel):
    """Keep the original expression trees, selected positions and exact source words."""

    names: tuple[str, ...]
    scalars: tuple[str, ...] = ()
    inputs: Projection
    fields: tuple[tuple[str, tree.Node], ...]
    checker: _FileIdentity


@dataclass(frozen=True)
class Admission:
    """Hold one immutable, process-local checked translation."""

    trace: numpy.Capture
    request: _Request
    fingerprint: str


class CheckerUnavailable(VerificationError):
    """A recognized expression requires an installed CPU verifier."""


def admit(
    fn: Callable[..., Any],
    groups: dict[str, Group],
    snapshots: dict[str, tuple[str, np.ndarray]],
    sources: tuple[str, ...],
    frontend: Literal["NumPy", "PyTorch", "JAX"],
) -> Admission | Reason:
    """Reconstruct the request from authenticated bytes."""
    arrays = {name: item[1] for name, item in snapshots.items()}
    axis = next(iter(groups.values())).columns
    positions = {k: g.rows for k, g in groups.items() if arrays[k].ndim == 2}
    if frontend == "JAX" and any(
        getattr(g.value, "weak_type", True) for g in groups.values()
    ):
        return "unsupported_dtype"
    # Only static admission may decline the complete invocation. Anything
    # raised while building the verified request propagates as a hard failure.
    try:
        trace = numpy.capture(
            fn, arrays, axis=axis, positions=positions, framework=frontend
        )
    except numpy.Unsupported as exc:
        reason = str(exc)
        if reason not in get_args(Reason):
            raise VerificationError("VR-STOP unknown admission outcome") from exc
        return cast(Reason, reason)
    # A raw matrix has one table. Row numbers identify members within that table.
    projection = Projection(
        identity=hashlib.sha256(repr(sources).encode()).hexdigest(),
        axis=axis,
        selection=tuple(Selection(restart=0, keys=g.rows) for g in groups.values()),
        groups=tuple(
            tuple(
                Member(restart=0, column=pos, label=pos, words=tuple(map(int, words)))
                for pos, words in zip(
                    g.rows, arrays[k].view("<u4").reshape(-1, len(axis)), strict=True
                )
            )
            for k, g in groups.items()
        ),
    )
    active = _service.get()
    pin = active[0] if active else _checker_pin()
    if pin is None:
        raise CheckerUnavailable("VR-STOP exact CPU checker missing")
    request = _Request(
        names=tuple(groups),
        scalars=tuple(k for k, a in arrays.items() if not a.ndim),
        inputs=projection,
        fields=trace.fields,
        checker=pin,
    )
    digest = hashlib.sha256(canonical_json_bytes(request))
    digest.update(
        repr(
            (
                trace.source_sha256,
                trace.numpy_version,
                trace.framework,
                trace.frontend_version,
                trace.specialization,
                trace.inputs,
                trace.operations,
                trace.observed,
                trace.outputs,
                trace.named,
            )
        ).encode()
    )
    return Admission(trace, request, digest.hexdigest())


class _Job(ProtocolModel):
    """Give each isolated evaluation its own invocation and immutable request."""

    owner: str
    plan: SHA256
    execution: str
    mode: graph.Mode
    request: _Request


class _Reply(ProtocolModel):
    """Bind the ordered exact values to one particular worker request."""

    trace: WorkerTrace
    exact: ExactFields


def run_worker(raw: bytes) -> bytes:
    """Evaluate the same ordered roots with separate sharing policies."""
    job = _Job.model_validate_json(raw)
    request = job.request
    groups = dict(zip(request.names, request.inputs.groups, strict=True))
    constants = {}
    for key in request.scalars:
        (member,) = groups.pop(key)
        (bits,) = member.words
        constants[key] = Fraction(units(bits), 1 << 149)
    names, roots = zip(*request.fields, strict=True)
    answers, schedule, choice = graph.evaluate_fields(
        roots, request.inputs.axis, groups, constants, job.mode
    )
    exact = tuple(zip(names, answers, strict=True))
    visits = [0] * len(schedule.nodes)
    for _, slot in schedule.visits:
        visits[slot] += 1
    trace = WorkerTrace(
        job=hashlib.sha256(raw).hexdigest(),
        mode=schedule.mode,
        nodes=schedule.nodes,
        occurrences=schedule.occurrences,
        visits=tuple(visits),
        plans=choice.options,
        costs=choice.costs,
        winner=choice.winner,
    )
    return canonical_json_bytes(_Reply(trace=trace, exact=exact))


def _validate_trace(job: _Job, trace: WorkerTrace) -> None:
    """Reconstruct the legal alternatives and all visit counts from the request."""
    roots, expressions, occurrences, nodes = graph.layout(
        tuple(n for _, n in job.request.fields), job.mode
    )
    choice, visits = graph.plan_fields(
        roots, expressions, nodes, job.request.inputs.axis, job.mode
    )
    if (
        trace.job != hashlib.sha256(canonical_json_bytes(job)).hexdigest()
        or trace.mode != job.mode
        or trace.nodes != tuple(nodes)
        or trace.occurrences != tuple(occurrences)
        or trace.visits != visits
        or trace.plans != choice.options
        or trace.costs != choice.costs
        or trace.winner != choice.winner
    ):
        raise VerificationError("VR-STOP worker response differs from its invocation")


def _dispatch(job: _Job) -> _Reply:
    raw = diagnostics._worker_bytes(job, "--numpy-metric")
    reply = _Reply.model_validate_json(raw)
    if canonical_json_bytes(reply) != raw:
        raise VerificationError("VR-STOP worker response differs from its invocation")
    _validate_trace(job, reply.trace)
    return reply


def _uses(node: tree.Node, local: frozenset[str] = frozenset()) -> Iterator[str]:
    """Walk the same lexical scope as the V2 decoder, in first-use order."""
    if isinstance(node, (tree.Select, tree.VectorInput, tree.ScalarInput)):
        if node.binding not in local:
            yield node.binding
        return
    if isinstance(node, tree.Map):
        yield from _uses(node.source, local)
        yield from _uses(node.body, local | {"x"})
        return
    if isinstance(node, tree.ZipWith):
        yield from _uses(node.left, local)
        yield from _uses(node.right, local)
        yield from _uses(node.body, local | {"x", "y"})
        return
    for child in graph.expression_children(node):
        yield from _uses(child, local)


def _verify(name: str, value: Fraction, answer: _Answer) -> int:
    """Reconcile the label and exact ratio before releasing its signed encoding."""
    key, (bits, negative), n, d = answer
    rounded = int.from_bytes(struct.pack(">d", float(value)), "big")
    if (
        key != name
        or (n, d) != value.as_integer_ratio()
        or bits != rounded
        or negative != (value < 0)
    ):
        raise VerificationError("VR-STOP expression differs from Lean")
    return bits


def _operand(x: numpy.Ref | bool | int | float) -> dict[str, dict[str, int | bool]]:
    """Keep references and literal types distinct, including integer exponents."""
    if isinstance(x, numpy.Ref):
        return {"ref": {"slot": x.slot}}
    if type(x) is bool:
        return {"flag": {"value": x}}
    if type(x) is int:
        return {"integer": {"value": x}}
    if type(x) is float:
        n, d = x.as_integer_ratio()
        return {
            "fraction": {
                "num": n,
                "den": d,
                "negativeZero": n == 0 and math.copysign(1, x) < 0,
            }
        }
    raise VerificationError("VR-SOURCE invalid source operand")


def _program(trace: numpy.Capture) -> str:
    """Send original calls and edges, without consulting the lowered trees."""

    def call(c: numpy.Call) -> dict[str, Any]:
        return dict(
            op=c.op,
            args=[_operand(x) for x in c.args],
            options=[(k, _operand(v)) for k, v in c.options],
        )

    source = dict(
        framework=trace.framework,
        axis=trace.axis,
        inputs=trace.inputs,
        named=trace.named,
        specialization=trace.specialization,
        calls=[call(c) for c in trace.operations],
        outputs=[(k, ref.slot) for k, ref in trace.outputs],
    )
    t = trace.observed
    observed = dict(
        framework=trace.framework,
        inputs=t.inputs,
        named=t.named,
        specialization=t.specialization,
        eager=t.eager,
        events=[dict(kind=e.kind, call=call(e.call), shape=e.shape) for e in t.events],
        outputs=[(k, ref.slot) for k, ref in t.outputs],
    )
    return json.dumps([source, observed], separators=(",", ":"), ensure_ascii=False)


def _validate_source(
    program: str, framework: str, request: _Request
) -> tuple[_Answer, ...]:
    """Bind the independently captured calls to the actual request before dispatch."""
    groups = request.inputs.groups
    rows = tuple(tuple(m.column for m in g) for g in groups)
    if rows != tuple(s.keys for s in request.inputs.selection):
        raise VerificationError("VR-SOURCE inconsistent row selection")
    bindings = dict(
        framework=framework,
        names=request.names,
        scalars=request.scalars,
        axis=request.inputs.axis,
        rows=rows,
    )
    roots = [(k, v.model_dump(mode="json")) for k, v in request.fields]
    # Send the selected words once for all roots. Lean resolves source operands
    # by slot and checks each V2 root's first-use order independently.
    members = request.inputs.model_dump(mode="json")["groups"]
    uses = [tuple(dict.fromkeys(_uses(v))) for _, v in request.fields]
    raw = checker.evaluate_exact(
        installed_checker(),
        request.checker,
        [program, bindings, roots, members, uses],
        source=True,
    )
    try:
        answers = _answers.validate_json(raw, strict=True)
    except ValueError as exc:
        raise VerificationError("VR-SOURCE malformed checker output") from exc
    if tuple(a[0] for a in answers) != tuple(k for k, _ in request.fields):
        raise VerificationError("VR-SOURCE wrong output order")
    return answers


class _Call(ProtocolModel):
    """Bind expressions and request identities from one declared stage."""

    starts: tuple[str, str] | None = None

    request: _Request
    program: str
    owner: str
    plan: SHA256
    sources: tuple[str, ...]
    source_sha256: SHA256
    numpy_version: str
    framework: Literal["NumPy", "PyTorch", "JAX"]
    frontend_version: str


def validate_traces(call: _Call, evidence: PortableObservation) -> None:
    """Check the recorded decision on a stage reply or a fresh evidence read."""
    if evidence.traces is None or (
        call.starts is not None and call.starts != evidence.executions
    ):
        raise VerificationError("VR-STOP missing or detached worker traces")
    modes: tuple[graph.Mode, ...] = ("shared", "reference")
    for mode, execution, trace in zip(
        modes, evidence.executions, evidence.traces, strict=True
    ):
        job = _Job(
            owner=call.owner,
            plan=call.plan,
            execution=execution,
            mode=mode,
            request=call.request,
        )
        _validate_trace(job, trace)


def _checker_pin() -> _FileIdentity | None:
    binary = installed_checker()
    if not binary.is_file():
        return None
    pin = identify_path(binary)[0]
    if os.environ.get("VIPER_CHECKER_SHA256", pin.sha256) != pin.sha256:
        raise VerificationError("VR-STOP unapproved checker")
    return pin


_service: ContextVar[tuple[_FileIdentity | None, subprocess.Popen[bytes]] | None] = (
    ContextVar("numpy_service", default=None)
)


@contextmanager
def stage_service() -> Generator[None]:
    """Start the fixed evaluator before the stage enters its declared file scope."""
    _portable_tensors.preload()
    pin = _checker_pin()
    with subprocess.Popen(
        [sys.executable, "-m", "viper._workers.diagnostic", "--serve-numpy"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    ) as child:
        token = _service.set((pin, child))
        try:
            yield
        finally:
            _service.reset(token)
            if child.stdin:
                child.stdin.close()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


class _RationalCall(ProtocolModel):
    """A closed scalar job sent to the evaluator opened before the stage."""

    checker: _FileIdentity
    invocation: str
    inputs: tuple[str, ...]
    scalar: dict[str, Any]
    values: tuple[tuple[str, str], ...]


class _RationalReply(ProtocolModel):
    """Tie one exact result or undefined decision to a unique checker request."""

    job: SHA256
    checker: SHA256
    value: tuple[str, str, str] | None


def rational_values(packet: dict[str, Any], expected: str) -> object:
    """Use the pinned stage evaluator when the caller has declared file access."""
    active = _service.get()
    if active is None:
        value, pin = checker.specification(packet, rational=True)
        if pin != expected:
            raise VerificationError("compiler changed during evaluation")
        return value

    pin, child = active
    if pin is None or pin.sha256 != expected:
        raise VerificationError("VR-STOP stage checker changed")
    call = _RationalCall(checker=pin, invocation=uuid.uuid4().hex, **packet)
    request = canonical_json_bytes(call)
    assert child.stdin and child.stdout
    child.stdin.write(request)
    child.stdin.flush()
    raw = child.stdout.readline()
    if not raw:
        raise VerificationError("VR-STOP rational evaluator failed")
    answer = _RationalReply.model_validate_json(raw, strict=True)
    if (
        answer.job != hashlib.sha256(request).hexdigest()
        or answer.checker != pin.sha256
        or canonical_json_bytes(answer) != raw
    ):
        raise VerificationError("VR-STOP stale rational reply")
    return list(answer.value) if answer.value is not None else None


class _RegisteredCall(ProtocolModel):
    """Select an installed evaluator and bind one canonical packet."""

    checker: _FileIdentity
    invocation: str
    name: str
    packet: str


class _RegisteredReply(ProtocolModel):
    """Keep the exact Lean output bound to the caller's invocation."""

    job: SHA256
    checker: SHA256
    output: str


def check_registered_evaluator(expected: str) -> None:
    """Require the stage checker to match the plan compiled on this host."""
    active = _service.get()
    pin = active[0] if active is not None else _checker_pin()
    if pin is None or pin.sha256 != expected:
        raise VerificationError("VR-STOP registered plan checker changed")


def registered_values(name: str, packet: bytes) -> bytes | None:
    """Run a registered evaluator outside the stage's declared file boundary."""
    active = _service.get()
    if active is None:
        return None
    pin, child = active
    if pin is None:
        raise VerificationError("VR-STOP registered evaluator unavailable")
    request = canonical_json_bytes(
        _RegisteredCall(
            checker=pin, invocation=uuid.uuid4().hex, name=name, packet=packet.decode()
        )
    )
    assert child.stdin and child.stdout
    child.stdin.write(request)
    child.stdin.flush()
    raw = child.stdout.readline()
    if not raw:
        raise VerificationError("VR-STOP registered evaluator failed")
    answer = _RegisteredReply.model_validate_json(raw, strict=True)
    if (
        answer.job != hashlib.sha256(request).hexdigest()
        or answer.checker != pin.sha256
        or canonical_json_bytes(answer) != raw
    ):
        raise VerificationError("VR-STOP stale registered reply")
    return answer.output.encode()


def serve() -> None:
    """Process typed data with fixed worker commands and checker paths."""
    requests = TypeAdapter(_Call | _RationalCall | _RegisteredCall)
    for line in sys.stdin.buffer:
        call = requests.validate_json(line)
        if isinstance(call, _RegisteredCall):
            if call.checker != _checker_pin() or canonical_json_bytes(call) != line:
                raise VerificationError("VR-STOP registered evaluator changed")
            output = lookup(call.name).execute_packet(call.packet.encode())
            if call.checker != _checker_pin():
                raise VerificationError("VR-STOP registered evaluator changed")
            answer = canonical_json_bytes(
                _RegisteredReply(
                    job=hashlib.sha256(line).hexdigest(),
                    checker=call.checker.sha256,
                    output=output.decode(),
                )
            )
        elif isinstance(call, _RationalCall):
            if call.checker != _checker_pin():
                raise VerificationError("VR-STOP stage checker changed")
            packet = call.model_dump(mode="json", exclude={"checker", "invocation"})
            value, digest = checker.specification(packet, rational=True)
            if digest != call.checker.sha256:
                raise VerificationError("VR-STOP rational compiler changed")
            reply = _RationalReply.model_validate(
                {
                    "job": hashlib.sha256(line).hexdigest(),
                    "checker": digest,
                    "value": value,
                }
            )
            answer = canonical_json_bytes(reply)
        else:
            if call.request.checker != _checker_pin():
                raise VerificationError("VR-STOP stage checker changed")
            answer = canonical_json_bytes(_calculate(call))
        sys.stdout.buffer.write(answer)
        sys.stdout.buffer.flush()


def execute(
    admission: Admission, plan: str, sources: tuple[str, ...], owner: str
) -> Result:
    """Verify a whole call before exposing any scalar or named field."""
    call = replay_call(admission, plan, sources, owner)
    return execute_call(call)


def replay_call(
    admission: Admission, plan: str, sources: tuple[str, ...], owner: str
) -> _Call:
    """Retain the original operation and selected source words for audit."""
    return _Call(
        request=admission.request,
        program=_program(admission.trace),
        owner=owner,
        plan=plan,
        sources=sources,
        source_sha256=admission.trace.source_sha256,
        numpy_version=admission.trace.numpy_version,
        framework=admission.trace.framework,
        frontend_version=admission.trace.frontend_version,
    )


def execute_call(call: _Call) -> Result:
    """Execute one prepared call in this worker or the declared stage service."""
    owner, plan, sources = call.owner, call.plan, call.sources
    active = _service.get()
    if active is None:
        evidence = _calculate(call)
    else:
        _, child = active
        assert child.stdin and child.stdout
        child.stdin.write(canonical_json_bytes(call))
        child.stdin.flush()
        raw = child.stdout.readline()
        if not raw:
            raise VerificationError("VR-STOP stage evaluator failed")
        evidence = PortableObservation.model_validate_json(raw)
        if (
            evidence.owner != owner
            or evidence.plan != plan
            or evidence.sources != sources
            or evidence.source_sha256 != call.source_sha256
            or evidence.numpy_version != call.numpy_version
            or evidence.framework != call.framework
            or evidence.frontend_version != call.frontend_version
            or evidence.checker_sha256 != call.request.checker.sha256
            or evidence.fields != tuple(k for k, _ in call.request.fields)
        ):
            raise VerificationError("VR-STOP stale stage reply")
        validate_traces(call, evidence)
    return Result(tuple((name, float(q)) for name, q in evidence.exact), evidence)


def _calculate(call: _Call) -> PortableObservation:
    """Check both CPU runs against Lean before exposing any field."""
    request = call.request
    checked = _validate_source(call.program, call.framework, request)
    plan, owner, sources = call.plan, call.owner, call.sources
    ids = call.starts or (uuid.uuid4().hex, uuid.uuid4().hex)

    def run(mode: Literal["shared", "reference"], execution: str) -> _Reply:
        return _dispatch(
            _Job(
                owner=owner, plan=plan, execution=execution, mode=mode, request=request
            )
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        measured = pool.submit(run, "shared", ids[0])
        verified = pool.submit(run, "reference", ids[1])
        shared, separate = measured.result(), verified.result()
    if not isinstance(shared, _Reply) or not isinstance(separate, _Reply):
        raise VerificationError("VR-STOP invalid worker reply")
    exact, reference = shared.exact, separate.exact
    fields = tuple(k for k, _ in request.fields)
    if exact != reference or tuple(k for k, _ in exact) != fields:
        raise VerificationError("VR-STOP worker outputs disagree")
    words = tuple(
        (name, _verify(name, q, answer))
        for (name, q), answer in zip(exact, checked, strict=True)
    )
    evidence = Arithmetic(
        route="portable",
        status="certified",
        framework=call.framework,
        frontend_version=call.frontend_version,
        backend="exact-cpu",
        guarantee="exact-expression-v2",
        owner=owner,
        plan=plan,
        sources=sources,
        fields=fields,
        source_sha256=call.source_sha256,
        numpy_version=call.numpy_version,
        checker_sha256=request.checker.sha256,
        executions=ids,
        traces=(shared.trace, separate.trace),
        exact=exact,
        words=words,
    )
    return PortableObservation(**evidence.model_dump(), receipt=evidence.checksum())
