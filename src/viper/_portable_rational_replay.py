"""Execute and independently audit exact scalar v2 reports in separate workers."""

import struct
from pathlib import Path
from typing import Literal

from pydantic import ConfigDict, StrictBool, StrictInt, TypeAdapter

from . import _portable_checker as checker
from . import _portable_rational_graph as graph
from . import _portable_scalar_inputs as inputs
from . import diagnostics
from ._cloud import canonical_json_bytes
from ._diagnostic import Authorization, DiagnosticReceipt, Origin, Purpose, Token
from ._portable_types import Binary64, Rational
from ._schema import SHA256, ProtocolModel
from .evidence import VerificationError
from .references import _FileIdentity

_oracle = TypeAdapter(tuple[tuple[Binary64, StrictBool], StrictInt, StrictInt])


class Request(ProtocolModel):
    """Bind forced sharing and device policy to the whole original expression."""

    plan: inputs.ExpressionPlan
    mode: graph.Mode = "shared"
    backend: Literal["cpu", "gpu", "gpu-or-host"] = "cpu"

    def fingerprint(self) -> str:
        """A different expression, execution policy or binding needs new evidence."""
        return _FileIdentity._from_bytes(canonical_json_bytes(self)).sha256


class Files(ProtocolModel):
    """These locations come from the caller. Only the approved identities matter."""

    binary: Path
    artifact: Path | None = None
    inventory: Path | None = None


class _Job(ProtocolModel):
    request: Request
    files: Files
    authorization: Authorization
    purpose: Purpose


class Result(ProtocolModel):
    """Check exactness before display precision can hide a worker error."""

    model_config = ConfigDict(strict=True)
    route: Literal["exact-cpu", "explicit-host-fallback"]
    projection: SHA256 | None
    trace: graph.Graph
    value: Rational
    bits: Binary64
    negative: StrictBool


class _Reply(ProtocolModel):
    authorization: Authorization
    execution: Token
    purpose: Purpose
    result: Result


class Record(ProtocolModel):
    """Retain the original formula and each independent account of its execution."""

    request: Request
    measurement: _Reply
    verification: _Reply


def _reply_tape(result: Result, mode: graph.Mode) -> tuple[object, object]:
    """Bind both the rational and the sign, including underflow to signed zero."""
    q = result.value
    trace = result.trace
    if trace.mode != mode:
        raise VerificationError("VR-V2 unexpected sharing policy")
    answer = "value", (result.bits, (q.numerator, (q.denominator, result.negative)))
    return answer, (trace.occurrences, (trace.nodes, trace.visits))


def _calculate(request: Request, files: Files, record: Record | None = None) -> Result:
    if request.backend == "gpu":
        raise VerificationError("VR-V2 no certified device route for v2")
    plan = request.plan
    wire = canonical_json_bytes(plan)
    try:
        _, projection, original = inputs.resolve(
            wire,
            expected=_FileIdentity._from_bytes(wire),
            binary=files.binary,
            artifact=files.artifact.read_bytes()
            if files.artifact is not None
            else None,
            inventory=files.inventory.read_bytes()
            if files.inventory is not None
            else None,
        )
        # Check the entire original tree, even syntax in an unexecuted map body.
        if record is None:
            raw = checker.evaluate_exact(files.binary, plan.checker, original)
            (bits, negative), n, d = _oracle.validate_json(raw, strict=True)
        else:
            left, right = record.measurement.result, record.verification.result
            try:
                checker.confirm(
                    "VR-V2-REPLAY",
                    files.binary,
                    plan.checker,
                    (
                        original,
                        (
                            request.mode == "shared",
                            (
                                _reply_tape(left, request.mode),
                                _reply_tape(right, request.mode),
                            ),
                        ),
                    ),
                )
            except VerificationError as exc:
                raise VerificationError("VR-V2 reconstructed answer rejected") from exc
            bits, negative = left.bits, left.negative
            n, d = left.value.numerator, left.value.denominator
        value, trace = graph.compute(plan, projection, request.mode)
        rounded = int.from_bytes(struct.pack(">d", float(value)), "big")
        if value.as_integer_ratio() != (n, d) or (rounded, value < 0) != (
            bits,
            negative,
        ):
            raise VerificationError("VR-V2 input and compiled results disagree")
    except VerificationError:
        # Keep the original projection, binding or arithmetic diagnosis.
        raise
    except (OSError, ValueError, ArithmeticError, LookupError, StopIteration) as exc:
        raise VerificationError("VR-V2 cannot verify original request") from exc
    return Result(
        route="exact-cpu" if request.backend == "cpu" else "explicit-host-fallback",
        projection=_FileIdentity._from_bytes(projection.to_bytes()).sha256
        if projection
        else None,
        trace=trace,
        value=Rational(numerator=n, denominator=d),
        bits=rounded,
        negative=value < 0,
    )


def run_worker(data: bytes) -> bytes:
    """Start with the immutable request, reopening every checked file locally."""
    job = _Job.model_validate_json(data)
    auth = job.authorization
    if job.request.fingerprint() != auth.plan:
        raise VerificationError("VR-V2 request differs from authorization")
    result = _calculate(job.request, job.files)
    return canonical_json_bytes(
        _Reply(
            authorization=auth,
            purpose=job.purpose,
            execution=getattr(auth, job.purpose),
            result=result,
        )
    )


def _dispatch(job: _Job) -> _Reply:
    raw = diagnostics._worker_bytes(job, "--portable-v2")
    try:
        return _Reply.model_validate_json(raw, strict=True)
    except ValueError as exc:
        raise VerificationError("VR-V2 malformed reply") from exc


def _bind(record: Record, request: Request, auth: Authorization) -> None:
    if record.request != request or auth.plan != request.fingerprint():
        raise VerificationError("VR-V2 stale request or binding")
    for purpose, reply in (
        ("measurement", record.measurement),
        ("verification", record.verification),
    ):
        if (
            reply.authorization != auth
            or reply.purpose != purpose
            or reply.execution != getattr(auth, purpose)
        ):
            raise VerificationError("VR-V2 wrong owner or execution")
    if record.measurement.result != record.verification.result:
        raise VerificationError("VR-V2 workers disagree")


def _audit(record: Record, files: Files) -> None:
    # Agreement between child processes alone cannot establish correctness.
    if _calculate(record.request, files, record) != record.measurement.result:
        raise VerificationError("VR-V2 reconstructed graph or exact result differs")


def execute(
    request: Request, *, files: Files, origin: Origin, store: Path
) -> DiagnosticReceipt:
    """Publish atomically after two isolated runs and a new parent reconstruction."""
    auth = diagnostics._authorize(origin, request.fingerprint())
    diagnostics._reserve(store, auth)
    job = _Job(request=request, files=files, authorization=auth, purpose="measurement")
    left, right = diagnostics._run_pair(job, _dispatch)
    record = Record(request=request, measurement=left, verification=right)
    _bind(record, request, auth)
    _audit(record, files)
    return diagnostics._publish(store, auth, canonical_json_bytes(record))


def receipt_identity(ref: DiagnosticReceipt) -> _FileIdentity:
    """Retain this receipt independently in the owning run."""
    return _FileIdentity._from_bytes(
        b"viper.portable.verified.v2\x00" + canonical_json_bytes(ref)
    )


def load(
    request: Request, ref: DiagnosticReceipt, *, expected: _FileIdentity, store: Path
) -> Record:
    """Read trusted bytes without evaluating an expression or fetching a source."""
    if ref.bitwise_anchor is not None or expected != receipt_identity(ref):
        raise VerificationError("VR-V2 wrong receipt")
    try:
        record = Record.model_validate_json(
            diagnostics._read_bytes(store, ref), strict=True
        )
    except (OSError, ValueError) as exc:
        raise VerificationError("VR-V2 invalid saved evidence") from exc
    _bind(record, request, ref.authorization)
    return record


def audit(
    request: Request,
    ref: DiagnosticReceipt,
    *,
    expected: _FileIdentity,
    files: Files,
    store: Path,
) -> Record:
    """Check the receipt and recompute from the pinned formula and original source."""
    record = load(request, ref, expected=expected, store=store)
    _audit(record, files)
    return record
