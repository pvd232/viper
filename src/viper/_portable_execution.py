"""Verify a metric, load its saved bytes or audit the original computation."""

from __future__ import annotations

from pathlib import Path

from pydantic import Field

from . import _portable_checker as verifier
from . import _portable_independent as independent
from . import _portable_sharing as sharing
from . import _portable_trace as tracing
from . import diagnostics
from ._cloud import canonical_json_bytes
from ._diagnostic import Authorization, DiagnosticReceipt, Origin, Purpose
from ._portable_plan import InputUse, Plan, _run_checker, resolve
from ._portable_types import ExactFields, FieldBits
from ._schema import SHA256, ProtocolModel
from .evidence import VerificationError
from .references import _FileIdentity


class _Job(ProtocolModel):
    """Only send the plan and file locations. Each worker must find its own rows."""

    plan: Plan = Field(description="Original metric definition and input identities.")
    artifact: Path = Field(
        description="Location of the original source for this worker."
    )
    checker: Path = Field(description="Location of the pinned Lean executable.")
    authorization: Authorization = Field(
        description="Owner and distinct execution IDs assigned before dispatch."
    )
    purpose: Purpose = Field(description="Calculation assigned to this worker.")


class _Execution(ProtocolModel):
    """Bind an exact and rounded result to the worker trace that produced it."""

    result: FieldBits = Field(
        min_length=1, description="Binary64 bits for each requested field in order."
    )

    exact: ExactFields = Field(
        min_length=1, description="Ordered values before rounding."
    )
    trace: tracing.Trace = Field(
        description="This worker's executed graph and ordered visits."
    )
    trace_sha256: SHA256 = Field(
        description="Identity of the trace and its ordered result."
    )

    def input_uses(self) -> tuple[InputUse, ...]:
        """Expand every original leaf visit, including uses of a shared node."""
        trace = self.trace
        try:
            return tuple(
                InputUse(field=trace.roots[field][0], role=role, key=key, row=row)
                for field, _, role, node in trace.uses
                if role is not None
                for key, row in trace.nodes[node].rows
            )
        except IndexError as exc:
            raise VerificationError("VR-REPLAY invalid source address") from exc


class Record(ProtocolModel):
    """Keep the original formulas and both independent accounts of the calculation."""

    plan: Plan = Field(description="Original metric definition and input identities.")
    measurement: _Execution = Field(
        description="Ordered uses and result from the measurement calculation."
    )
    numerical: independent.Audit | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    verification: _Execution = Field(
        description="Ordered uses and result from the independent calculation."
    )


def fingerprint(plan: Plan) -> str:
    """Use the same identity the caller retains for Plan.restore."""
    return _FileIdentity._from_bytes(plan.to_bytes()).sha256


def run_worker(data: bytes) -> bytes:
    """Resolve keys and compute all fields from scratch inside one child process."""
    job = _Job.model_validate_json(data)
    auth = job.authorization
    if auth.plan != fingerprint(job.plan):
        raise VerificationError("worker received a different portable plan")
    request, _, rows = resolve(job.plan, job.artifact)
    result, exact, trace = tracing.calculate(job.plan, rows, auth, job.purpose)
    # Lean checks the graph's actual bits against the original unshared expression.
    _run_checker(job.plan, job.checker, request, tracing.encode_result(result))
    execution = _Execution(
        result=result,
        exact=exact,
        trace=trace,
        trace_sha256=tracing.digest(trace, result),
    )
    return canonical_json_bytes(execution)


def _dispatch(job: _Job) -> _Execution:
    """Read the complete response from a fresh diagnostic process."""
    data = diagnostics._worker_bytes(job, "--portable")
    try:
        return _Execution.model_validate_json(data)
    except ValueError as exc:
        raise VerificationError("invalid portable worker response") from exc


def check_bindings(plan: Plan, auth: Authorization, record: Record) -> None:
    """Match the plan, owner and two worker replies without evaluating a metric."""
    if record.plan != plan or auth.plan != fingerprint(plan):
        raise VerificationError("different portable plan")
    for purpose, child in (
        ("measurement", record.measurement),
        ("verification", record.verification),
    ):
        trace = child.trace
        if (
            trace.purpose != purpose
            or trace.execution != getattr(auth, purpose)
            or trace.authorization != tracing.scope(auth, trace.purpose).authorization
        ):
            raise VerificationError("VR-REPLAY wrong portable execution or owner")

    left, right = record.measurement, record.verification
    if (
        left.result != right.result
        or left.input_uses() != right.input_uses()
        or left.exact != right.exact
    ):
        raise VerificationError("VR-REPLAY portable workers disagree")


def check_original(
    plan: Plan,
    auth: Authorization,
    record: Record,
    artifact: Path,
    checker: Path,
    *,
    publishing: bool = False,
) -> independent.Audit:
    """Rebuild every source use and let Lean verify the agreed result against it."""
    left = record.measurement
    request, expected, rows = resolve(plan, artifact)

    source = sharing.keyed_graph(tracing.scope(auth, "measurement"), plan, rows)
    try:
        audit = independent.audit(source, left.exact, left.result)
    except VerificationError as exc:
        raise VerificationError(
            "portable result verification failed for exact fields or bounds"
        ) from exc
    if not publishing and record.numerical != audit:
        raise VerificationError("VR-INDEPENDENT changed numerical evidence")
    signs = tuple((q > 0) - (q < 0) for _, q in left.exact)
    decision = tracing.reconstruct(source, checker, request, plan)
    for worker in (record.measurement, record.verification):
        if worker.input_uses() != expected:
            raise VerificationError(
                "VR-REPLAY portable input uses differ from the original rows"
            )
        if worker.trace_sha256 != tracing.digest(worker.trace, worker.result):
            raise VerificationError("VR-REPLAY detached trace or result")
        tracing.check(source, decision, signs, auth, worker.trace.purpose, worker.trace)
    # Lean decodes both reports, re-evaluates the original request and checks
    # the parent-derived evidence in the same invocation.
    items = independent.packet(audit, left.exact, left.result)
    named = [(k, item) for (k, _), item in zip(left.exact, items, strict=True)]
    costs = decision.costs, (decision.winner, named)
    reports = (
        tracing.encode_result(left.result).decode(),
        (tracing.encode_result(record.verification.result).decode(), costs),
    )
    try:
        verifier.confirm(
            "VR-ORIGINAL", checker, plan.checker, (request.decode(), reports)
        )
    except VerificationError as exc:
        raise VerificationError(
            "portable result verification failed for exact fields"
        ) from exc
    return audit


def execute(
    plan: Plan, *, artifact: Path, checker: Path, origin: Origin, store: Path
) -> DiagnosticReceipt:
    """Publish only after both computations agree and Lean verifies their result.

    Retain receipt_identity(returned_reference) with the trusted run at publication.
    """
    auth = diagnostics._authorize(origin, fingerprint(plan))
    diagnostics._reserve(store, auth)
    record = compute_verified(plan, auth, artifact, checker)
    return diagnostics._publish(store, auth, canonical_json_bytes(record))


def compute_verified(
    plan: Plan, auth: Authorization, artifact: Path, checker: Path
) -> Record:
    """Verify both worker accounts in memory before any publication."""
    job = _Job(
        plan=plan,
        artifact=artifact.absolute(),
        checker=checker.absolute(),
        authorization=auth,
        purpose="measurement",
    )
    left, right = diagnostics._run_pair(job, _dispatch)
    record = Record(plan=plan, measurement=left, verification=right)
    check_bindings(plan, auth, record)
    audit = check_original(plan, auth, record, artifact, checker, publishing=True)
    return record.model_copy(update={"numerical": audit})


def receipt_identity(reference: DiagnosticReceipt) -> _FileIdentity:
    """Pin the reference returned by execute before it leaves the owning run.

    The authorization identifies the owner, both executions and the exact plan.
    The plan in turn fixes the input bytes, formula, row selections and checker.
    The other half of the reference identifies every byte of the published record.
    """
    return _FileIdentity._from_bytes(
        b"viper.portable.verified.v1\x00" + canonical_json_bytes(reference)
    )


def _read_record(plan: Plan, reference: DiagnosticReceipt, store: Path) -> Record:
    """Decode exactly the bytes that passed the authorization and identity checks."""
    if reference.bitwise_anchor is not None:
        raise VerificationError("unexpected session anchor for portable record")
    try:
        data = diagnostics._read_bytes(store, reference)
    except OSError as exc:
        raise VerificationError("cannot read portable evidence") from exc
    try:
        record = Record.model_validate_json(data)
    except ValueError as exc:
        raise VerificationError("invalid portable record") from exc
    check_bindings(plan, reference.authorization, record)
    return record


def load(
    plan: Plan,
    reference: DiagnosticReceipt,
    *,
    expected: _FileIdentity,
    store: Path,
) -> Record:
    """Read a verified result without the input artifact or the Lean executable.

    Use the identity saved independently by the owning run at publication.
    Recomputing expected from a reference in the editable store defeats this check.
    """
    # Check the owner's pin before using the supplied reference to locate any file.
    if receipt_identity(reference) != expected:
        raise VerificationError("portable receipt differs from the owning run")
    return _read_record(plan, reference, store)


def audit(
    plan: Plan,
    reference: DiagnosticReceipt,
    *,
    artifact: Path,
    checker: Path,
    store: Path,
) -> Record:
    """Reopen the pinned source and independently verify every use and result bit."""
    record = _read_record(plan, reference, store)
    check_original(plan, reference.authorization, record, artifact, checker)
    return record
