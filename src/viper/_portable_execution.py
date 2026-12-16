"""Run one portable request under VIPER's two independent diagnostic workers."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

from pydantic import Field, TypeAdapter

from . import diagnostics
from ._cloud import canonical_json_bytes
from ._diagnostic import Authorization, DiagnosticRef, Origin, Purpose, Token
from ._portable_plan import InputUse, Plan, _request, _run_checker, verify
from ._schema import SHA256, NonEmptyStr, ProtocolModel
from .evidence import VerificationError
from .metrics import MeasurementAddress
from .references import FileIdentity

# Keep integer bits throughout transport, including the sign bit of negative zero.
Binary64 = Annotated[int, Field(strict=True, ge=0, lt=2**64)]
Report = tuple[tuple[NonEmptyStr, Binary64], ...]
_reports = TypeAdapter(Report)


class _Job(ProtocolModel):
    """Only send the plan and file locations. Each worker must find its own rows."""

    plan: Plan
    artifact: Path
    checker: Path
    authorization: Authorization
    purpose: Purpose


class _Execution(ProtocolModel):
    """Record every input use and every result in the order the user requested."""

    execution: Token
    purpose: Purpose
    origin: Origin
    plan: SHA256
    uses: tuple[InputUse, ...] = Field(min_length=1)
    report: Report = Field(min_length=1)


class Record(ProtocolModel):
    """Keep the original formulas and both independent accounts of the calculation."""

    plan: Plan
    measurement: _Execution
    verification: _Execution

    def address(self, field: str) -> MeasurementAddress:
        """Locate the original result by its position in the unsorted report."""
        owner = self.measurement.origin
        for ordinal, (name, _) in enumerate(self.measurement.report):
            if name == field:
                return MeasurementAddress(
                    owner.run, owner.attempt, owner.stage, owner.file, ordinal
                )
        raise KeyError(field)


def _fingerprint(plan: Plan) -> str:
    """Use the same identity the caller retains for Plan.restore."""
    return FileIdentity.from_bytes(plan.to_bytes()).sha256


def run_worker(data: bytes) -> bytes:
    """Resolve keys and compute all fields from scratch inside one child process."""
    job = _Job.model_validate_json(data)
    auth = job.authorization
    if auth.plan != _fingerprint(job.plan):
        raise VerificationError("worker received a different portable plan")
    request, uses = _request(job.plan, job.artifact)
    result = _run_checker(job.plan, job.checker, request)
    execution = _Execution(
        execution=getattr(auth, job.purpose),
        purpose=job.purpose,
        origin=auth.origin,
        plan=auth.plan,
        uses=uses,
        report=_reports.validate_json(result),
    )
    return canonical_json_bytes(execution)


def _dispatch(job: _Job) -> _Execution:
    """Read the complete response from a fresh diagnostic process."""
    data = diagnostics._worker_bytes(job, "--portable")
    try:
        return _Execution.model_validate_json(data)
    except ValueError as exc:
        raise VerificationError("invalid portable worker response") from exc


def _check(
    plan: Plan, auth: Authorization, record: Record, artifact: Path, checker: Path
) -> None:
    """Bind both executions to the trusted owner, formula, rows and exact result."""
    if record.plan != plan or auth.plan != _fingerprint(plan):
        raise VerificationError("different portable plan")
    for purpose, child in (
        ("measurement", record.measurement),
        ("verification", record.verification),
    ):
        if (
            child.purpose != purpose
            or child.execution != getattr(auth, purpose)
            or child.origin != auth.origin
            or child.plan != auth.plan
        ):
            raise VerificationError("wrong portable execution or owner")

    left, right = record.measurement, record.verification
    if left.report != right.report or left.uses != right.uses:
        raise VerificationError("portable workers disagree")

    # The reports are now identical. Rebuild the request in the parent and check
    # their common answer once. Two matching mistakes must still fail.
    report = _reports.dump_json(left.report)
    expected = verify(plan, report, artifact=artifact, checker=checker)
    if left.uses != expected:
        raise VerificationError("portable input uses differ from the original rows")


def execute(
    plan: Plan, *, artifact: Path, checker: Path, origin: Origin, store: Path
) -> DiagnosticRef:
    """Record a verified calculation. Keep this reference with its owning run."""
    auth = diagnostics._authorize(origin, _fingerprint(plan))
    job = _Job(
        plan=plan,
        artifact=artifact.absolute(),
        checker=checker.absolute(),
        authorization=auth,
        purpose="measurement",
    )
    diagnostics._reserve(store, auth)
    left, right = diagnostics._run_pair(job, _dispatch)
    record = Record(plan=plan, measurement=left, verification=right)
    _check(plan, auth, record, artifact, checker)
    return diagnostics._publish(store, auth, canonical_json_bytes(record))


def reload(
    plan: Plan,
    reference: DiagnosticRef,
    *,
    artifact: Path,
    checker: Path,
    store: Path,
) -> Record:
    """Recheck the saved executions against the caller's plan and original file."""
    if reference.bitwise_anchor is not None:
        raise VerificationError("unexpected session anchor for portable record")
    data = diagnostics._read_bytes(store, reference)
    try:
        record = Record.model_validate_json(data)
    except ValueError as exc:
        raise VerificationError("invalid portable record") from exc
    _check(plan, reference.authorization, record, artifact, checker)
    return record
