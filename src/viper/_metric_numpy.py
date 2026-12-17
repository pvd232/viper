"""Run checked array expressions over authenticated groups on the exact CPU path."""

from __future__ import annotations

import hashlib
import json
import math
import os
import struct
import sys
import uuid
from collections.abc import Callable, Iterator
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
from . import _portable_tree as tree
from . import _subprocess as subprocess
from . import diagnostics
from ._cloud import canonical_json_bytes
from ._file_identity import identify_path
from ._metric_call import Arithmetic, Group, PortableObservation, Reason, Result
from ._portable_projection import Member, Projection, Selection
from ._portable_run import installed_checker
from ._portable_sharing import units
from ._portable_types import Binary64, ExactFields
from ._schema import SHA256, ProtocolModel
from .evidence import VerificationError
from .references import FileIdentity

_Answer = tuple[str, tuple[Binary64, StrictBool], StrictInt, StrictInt]
_answers = TypeAdapter(tuple[_Answer, ...])


class _Request(ProtocolModel):
    """Keep the original expression trees, selected positions and exact source words."""

    names: tuple[str, ...]
    scalars: tuple[str, ...] = ()
    inputs: Projection
    fields: tuple[tuple[str, tree.Node], ...]
    checker: FileIdentity


@dataclass(frozen=True)
class Admission:
    """Hold one immutable, process-local checked translation."""

    trace: numpy.Capture
    request: _Request
    fingerprint: str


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
        raise VerificationError("VR-STOP exact CPU checker missing")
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

    job: SHA256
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
    exact = tuple(
        (
            k,
            graph.compute_bound(node, request.inputs.axis, groups, constants, job.mode)[
                0
            ],
        )
        for k, node in request.fields
    )
    return canonical_json_bytes(
        _Reply(job=hashlib.sha256(raw).hexdigest(), exact=exact)
    )


def _dispatch(job: _Job) -> ExactFields:
    raw = diagnostics._worker_bytes(job, "--numpy-metric")
    reply = _Reply.model_validate_json(raw)
    if (
        reply.job != hashlib.sha256(canonical_json_bytes(job)).hexdigest()
        or canonical_json_bytes(reply) != raw
    ):
        raise VerificationError("VR-STOP worker response differs from its invocation")
    return reply.exact


def _uses(node: tree.Node) -> Iterator[str]:
    if isinstance(node, (tree.Select, tree.VectorInput, tree.ScalarInput)):
        yield node.binding
    for child in graph.expression_children(node):
        yield from _uses(child)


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

    request: _Request
    program: str
    owner: str
    plan: SHA256
    sources: tuple[str, ...]
    source_sha256: SHA256
    numpy_version: str
    framework: Literal["NumPy", "PyTorch", "JAX"]
    frontend_version: str


def _checker_pin() -> FileIdentity | None:
    binary = installed_checker()
    if not binary.is_file():
        return None
    pin = identify_path(binary)[0]
    if os.environ.get("VIPER_CHECKER_SHA256", pin.sha256) != pin.sha256:
        raise VerificationError("VR-STOP unapproved checker")
    return pin


_service: ContextVar[tuple[FileIdentity | None, subprocess.Popen[bytes]] | None] = (
    ContextVar("numpy_service", default=None)
)


@contextmanager
def stage_service() -> Iterator[None]:
    """Start the fixed evaluator before the stage enters its declared file scope."""
    from . import _portable_tensors  # noqa: PLC0415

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


def serve() -> None:
    """Process typed data with fixed worker commands and checker paths."""
    for line in sys.stdin.buffer:
        call = _Call.model_validate_json(line)
        if call.request.checker != _checker_pin():
            raise VerificationError("VR-STOP stage checker changed")
        sys.stdout.buffer.write(canonical_json_bytes(_calculate(call)))
        sys.stdout.buffer.flush()


def execute(
    admission: Admission, plan: str, sources: tuple[str, ...], owner: str
) -> Result:
    """Verify a whole call before exposing any scalar or named field."""
    call = _Call(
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
            or evidence.checker != call.request.checker
            or evidence.fields != tuple(k for k, _ in call.request.fields)
        ):
            raise VerificationError("VR-STOP stale stage reply")
    return Result(tuple((name, float(q)) for name, q in evidence.exact), evidence)


def _calculate(call: _Call) -> PortableObservation:
    """Check both CPU runs against Lean before exposing any field."""
    request = call.request
    checked = _validate_source(call.program, call.framework, request)
    plan, owner, sources = call.plan, call.owner, call.sources
    ids = (uuid.uuid4().hex, uuid.uuid4().hex)

    def run(mode: Literal["shared", "reference"], execution: str) -> ExactFields:
        return _dispatch(
            _Job(
                owner=owner, plan=plan, execution=execution, mode=mode, request=request
            )
        )

    exact = run("shared", ids[0])
    fields = tuple(k for k, _ in request.fields)
    if exact != run("reference", ids[1]) or tuple(k for k, _ in exact) != fields:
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
        checker=request.checker,
        executions=ids,
        exact=exact,
        words=words,
    )
    return PortableObservation(**evidence.model_dump(), receipt=evidence.checksum())
