"""Plan, execute and reload typed diagnostics against an authenticated source.

A trusted caller supplies the original producer, inventory and checker.
Keep the returned reference in the owning run, separate from its result file.
Workers import ZeroNorm here. Parent-only modules load on first access.
"""

from __future__ import annotations

import hashlib
import secrets
import sys
from collections.abc import Callable, Generator, Iterable
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path
from typing import Any, Literal, TypeVar

from . import _subprocess as subprocess
from ._cloud import canonical_json_bytes
from ._deferred import (
    _batch_publication,
    _diagnostic_history,
    _diagnostic_session,
    _metric_batch,
    _metric_records,
    _portable_projection,
    _portable_results,
    _verification_diagnostic,
    _verification_plan,
    authoring,
    evidence,
)
from ._deferred import ontology as o
from ._diagnostic import (
    Authorization,
    DiagnosticPlan,
    DiagnosticReceipt,
    DiagnosticRecord,
    Execution,
    Invocation,
    Job,
    Origin,
    Policy,
    Runtime,
    ZeroNorm,
    digest,
    executions_json,
    installed_version,
)
from ._entity_probe import Probe
from ._entity_resolution import EntitySource
from ._file_identity import identify_path, verification_scope
from ._metric_signature import MetricSignature
from ._schema import ProtocolModel
from .metrics import MetricDraft
from .outputs import OutputDraft
from .references import ArtifactRef, _FileIdentity
from .repository import resolve_path, resolve_root

__all__ = [
    "diagnose",
    "issue_batch",
    "publish_batch",
    "read_batch",
    "selections",
    "load",
    "project_tensor",
    "DiagnosticPlan",
    "DiagnosticRecord",
    "ArtifactRef",
    "receipt",
    "EntitySource",
    "Invocation",
    "Origin",
    "Policy",
    "ZeroNorm",
    "execute",
    "execute_many",
    "new_origin",
    "plan",
    "reload",
    "reload_many",
    "session",
    "source",
]


@contextmanager
def session(*, reuse_workers: bool = False) -> Generator[None]:
    """Share file checks and optionally two private workers for one frozen plan."""
    state = _diagnostic_session.Session(reuse_workers)
    token = _diagnostic_session.current.set(state)
    try:
        with verification_scope({}):
            yield
    finally:
        _diagnostic_session.current.reset(token)
        state.accepted = None
        state.signature_inputs = None
        if state.workers is not None:
            state.workers.close()


def new_origin(stage: str) -> Origin:
    """Allocate a fresh owner for a standalone diagnostic run."""
    run = authoring._new_run_id()
    return Origin(
        run=run,
        attempt=1,
        stage=stage,
        file=f"{run}/attempts/1/{stage}/observations.json",
    )


def _pin(value: Path | bytes) -> _FileIdentity:
    """Capture original bytes or a stable local file before binding a diagnostic."""
    if isinstance(value, Path):
        return identify_path(value)[0]
    if type(value) is bytes:
        return _FileIdentity._from_bytes(value)
    raise TypeError("expected a path or the original bytes")


def source(
    *,
    root: Path | None = None,
    run_root: str,
    run: str,
    attempt: int,
    stage: str,
    output: str,
    declaration: OutputDraft,
    artifact: Path | bytes,
) -> EntitySource:
    """Attach an approved interpretation to an independently recovered artifact."""
    if run_root.split("/")[-1] != run:
        raise ValueError("run and producer path differ")
    if root is None:
        root = resolve_root(require_git=False)
    pin = _pin(artifact)
    return EntitySource(
        run=run,
        attempt=attempt,
        stage=stage,
        output=output,
        artifact_sha256=pin.sha256,
        artifact_bytes=pin.bytes,
        declaration=authoring._freeze_output(
            root.resolve(), run_root, stage, output, declaration
        ),
    )


def plan(
    *,
    root: Path | None = None,
    producer: EntitySource,
    inventory: Path | bytes,
    metric: MetricDraft[Any],
    calls: tuple[Invocation, ...],
    checker: Path,
    policy: Policy = "bitwise",
    domain: Literal["finite", "zero_norm"] = "finite",
) -> DiagnosticPlan:
    """Use ordinary authoring to pin types, code and the ordered metric signature."""
    if root is None:
        root = resolve_root(require_git=False)
    executable = identify_path(checker)[0]
    return DiagnosticPlan(
        source=producer,
        inventory_sha256=_pin(inventory).sha256,
        metric=authoring._compile_metric(root.resolve(), metric),
        checker_sha256=executable.sha256,
        checker_bytes=executable.bytes,
        runtime=Runtime.current(),
        policy=policy,
        domain=domain,
        calls=calls,
    )


_Job = TypeVar("_Job", bound=ProtocolModel)
_Result = TypeVar("_Result")


def _run_pair(
    job: _Job, dispatch: Callable[[_Job], _Result]
) -> tuple[_Result, _Result]:
    """Launch independent measurement and verification processes concurrently."""
    verification = job.model_copy(update={"purpose": "verification"})
    with ThreadPoolExecutor(max_workers=2) as pool:
        left = pool.submit(dispatch, job)
        right = pool.submit(dispatch, verification)
        return left.result(), right.result()


def _worker_bytes(job: ProtocolModel, *options: str) -> bytes:
    """Give each worker its own copy of the request and collect its response."""
    result = subprocess.run(
        [sys.executable, "-m", "viper._workers.diagnostic", *options],
        input=canonical_json_bytes(job),
        capture_output=True,
        timeout=300,
        check=False,
    )
    if result.returncode:
        detail = result.stderr.decode(errors="replace").strip().splitlines()
        raise evidence.VerificationError(
            "diagnostic worker failed: " + (detail[-1] if detail else "no result")
        )
    return result.stdout


def _dispatch(job: Job) -> tuple[Execution, ...]:
    """Decode one isolated worker's ordered set of executions."""
    try:
        return executions_json.validate_json(_worker_bytes(job))
    except ValueError as exc:
        raise evidence.VerificationError(
            "invalid invocation evidence or outcome"
        ) from exc


def _check_inputs(root: Path, plan: DiagnosticPlan, binary: Path) -> Probe:
    """Verify the pinned implementation, input type and checker before use."""
    if plan.runtime.viper != installed_version():
        raise evidence.VerificationError(
            "diagnostic requires its original VIPER version"
        )
    signature = plan.metric.signature
    if not isinstance(signature, MetricSignature):
        raise evidence.VerificationError("invalid diagnostic signature")
    ref = plan.metric.implementation
    raw = resolve_path(root, ref.path, operation="read").read_bytes()
    if _FileIdentity._from_bytes(raw) != _FileIdentity(
        sha256=ref.sha256, bytes=ref.bytes
    ):
        raise evidence.VerificationError("diagnostic binding changed implementation")
    type_bytes = resolve_path(
        root, signature.value_type.path, operation="read"
    ).read_bytes()
    # Parsing the same declaration and two source files is deterministic.
    # Compare the current bytes before reusing a successful signature check.
    state = _diagnostic_session.current.get()
    inputs = (canonical_json_bytes(plan.metric), raw, type_bytes) if state else None
    if state is None or state.signature_inputs != inputs:
        _verification_plan.verify_metric_signature(plan.metric, raw, type_bytes)
        if state is not None:
            state.signature_inputs = inputs
    entity = plan.source.declaration.entity
    if entity is None:
        raise evidence.VerificationError("missing diagnostic binding")
    for dep in entity.dependencies:
        data = resolve_path(root, dep.path, operation="read").read_bytes()
        if _FileIdentity._from_bytes(data) != _FileIdentity(
            sha256=dep.sha256, bytes=dep.bytes
        ):
            raise evidence.VerificationError("diagnostic binding dependency changed")
    return Probe(binary, plan._checker())


def _authorize(origin: Origin, fingerprint: str) -> Authorization:
    """Allocate distinct execution IDs before either worker sees the plan."""
    return Authorization(
        origin=origin,
        plan=fingerprint,
        measurement=secrets.token_hex(16),
        verification=secrets.token_hex(16),
    )


def _reserve(store: Path, auth: Authorization) -> None:
    """Consume this attempt even if a worker fails or publication stops."""
    path = store / auth.origin.file
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.with_name("authorization.json").open("xb") as stream:
            stream.write(canonical_json_bytes(auth))
    except FileExistsError as exc:
        raise evidence.VerificationError(
            "duplicate invocation or indeterminate attempt"
        ) from exc
    if path.exists():
        raise evidence.VerificationError("duplicate invocation file")


def _publish(
    store: Path,
    auth: Authorization,
    data: bytes,
    anchor: tuple[str, str] | None = None,
) -> DiagnosticReceipt:
    """Keep the identity of the exact bytes written after verification."""
    path = store / auth.origin.file
    if path.with_name("authorization.json").read_bytes() != canonical_json_bytes(auth):
        raise evidence.VerificationError(
            "diagnostic binding lost its invocation authorization"
        )
    with path.open("xb") as stream:
        stream.write(data)
    return DiagnosticReceipt(
        authorization=auth,
        record_sha256=hashlib.sha256(data).hexdigest(),
        bitwise_anchor=anchor,
    )


def _read_bytes(store: Path, reference: DiagnosticReceipt) -> bytes:
    """Check the owner and the recorded bytes against the caller's reference."""
    auth = reference.authorization
    path = store / auth.origin.file
    if path.with_name("authorization.json").read_bytes() != canonical_json_bytes(auth):
        raise evidence.VerificationError(
            "diagnostic binding lost its invocation authorization"
        )
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != reference.record_sha256:
        raise evidence.VerificationError("diagnostic binding file changed")
    return data


def receipt(reference: ArtifactRef, *, store: Path) -> DiagnosticReceipt:
    """Read worker identities and the archived binding of a diagnostic history."""
    return _diagnostic_history.receipt(store, reference)


def execute(
    plan: DiagnosticPlan,
    *,
    root: Path | None = None,
    artifact: Path,
    binary: Path,
    origin: Origin,
    store: Path,
) -> ArtifactRef:
    """Execute one independent measurement and verification."""
    (reference,) = execute_many(
        plan,
        root=root,
        artifact=artifact,
        binary=binary,
        origins=(origin,),
        store=store,
    )
    return reference


def execute_many(
    plan: DiagnosticPlan,
    *,
    root: Path | None = None,
    artifact: Path,
    binary: Path,
    origins: tuple[Origin, ...],
    store: Path,
) -> tuple[ArtifactRef, ...]:
    """Run one frozen plan for distinct owners in two isolated workers.

    Each worker retains its inputs for this group or an explicit session.
    Run every call for every origin and validate the group before publishing.
    """
    if not origins or len({o.file for o in origins}) != len(origins):
        raise evidence.VerificationError("expected distinct diagnostic origins")
    if root is None:
        root = resolve_root(require_git=False)
    device = _check_inputs(root, plan, binary)
    artifact = artifact.resolve()
    try:
        identify_path(artifact, expected=plan.source._identity())
    except (OSError, ValueError) as exc:
        raise evidence.VerificationError(
            "diagnostic binding or runtime changed"
        ) from exc
    fingerprint = digest(plan)
    group = tuple(_authorize(origin, fingerprint) for origin in origins)
    job = Job(
        root=root.resolve(),
        path=artifact,
        binary=binary.resolve(),
        checked_file=device.checked_file,
        authorizations=group,
        plan=plan,
        purpose="measurement",
    )
    job.check()
    state = _diagnostic_session.current.get()
    workers = state.workers if state else None
    if workers is not None:
        workers.reserve(job, store)
    for auth in group:
        _reserve(store, auth)
    _diagnostic_history.issue(store, plan, group)
    try:
        if workers is not None:
            left, right = workers.run(job)
        else:
            left, right = _run_pair(job, _dispatch)
        if len(left) != len(group) or len(right) != len(group):
            raise evidence.VerificationError("missing or extra diagnostic execution")
        records = tuple(
            DiagnosticRecord(plan=plan, measurement=m, verification=v)
            for m, v in zip(left, right, strict=True)
        )
        _verification_diagnostic.verify_records(
            plan, artifact, tuple(zip(group, records, strict=True)), device
        )
        if workers is not None:
            workers.check(records)
    except BaseException:
        if workers is not None:
            workers.close()
        raise
    published = {}
    references = []
    for auth, record in zip(group, records, strict=True):
        # Hash and publish the same bytes without an intermediate Python tree.
        data = record.model_dump_json().encode()
        if workers is not None:
            published[data] = record
        anchor = workers.anchor if workers else None
        references.append(_publish(store, auth, data, anchor))
    if workers is not None:
        workers.checker = job.checked_file
        workers.published = published
    return _diagnostic_history.seal(store, records, tuple(references))


def reload(
    plan: DiagnosticPlan,
    reference: ArtifactRef,
    *,
    root: Path | None = None,
    artifact: Path,
    binary: Path,
    store: Path,
) -> DiagnosticRecord:
    """Reload the original execution without rescoring."""
    (record,) = reload_many(
        plan, (reference,), root=root, artifact=artifact, binary=binary, store=store
    )
    return record


def reload_many(
    plan: DiagnosticPlan,
    references: tuple[ArtifactRef, ...],
    *,
    root: Path | None = None,
    artifact: Path,
    binary: Path,
    store: Path,
) -> tuple[DiagnosticRecord, ...]:
    """Authenticate each original file and check all outcomes in one pass."""
    if root is None:
        root = resolve_root(require_git=False)
    probe = _check_inputs(root, plan, binary)
    if any(not isinstance(ref, ArtifactRef) for ref in references):
        raise evidence.VerificationError("expected a published ArtifactRef")
    proofs = tuple(_diagnostic_history.receipt(store, ref) for ref in references)
    records = tuple((ref.authorization, _read_record(store, ref)) for ref in proofs)
    _verification_diagnostic.verify_records(plan, artifact.resolve(), records, probe)
    anchors: dict[str, str] = {}
    for ref, (_, record) in zip(proofs, records, strict=True):
        if ref.bitwise_anchor is not None:
            first, expected = ref.bitwise_anchor
            if (
                plan.policy != "bitwise"
                or _diagnostic_session.outcome_digest(record) != expected
                or anchors.setdefault(first, expected) != expected
            ):
                raise evidence.VerificationError("bitwise diagnostic drift on reload")
    admitted = []
    for ref, (_, record) in zip(references, records, strict=True):
        _diagnostic_history.check(record, ref)
        admitted.append(record.model_copy(update={"citation": ref}))
    return tuple(admitted)


def _read_record(store: Path, reference: DiagnosticReceipt) -> DiagnosticRecord:
    data = _read_bytes(store, reference)
    # Batch.decode_reuse. This lookup follows both file checks and uses
    # complete bytes. Independent readers always take the normal decoder.
    state = _diagnostic_session.current.get()
    if state is not None and state.workers is not None:
        saved = state.workers.published.get(data)
        if saved is not None:
            return saved
    try:
        return DiagnosticRecord.model_validate_json(data)
    except ValueError as exc:
        raise evidence.VerificationError(
            "invalid invocation evidence or outcome"
        ) from exc


def diagnose(groups, *, field, metadata=None):
    """Summarize one named metric field across ordered groups of observations.

    Keep the returned reference to inspect group membership and exclusions
    with diagnostics.selections() or read the summaries with diagnostics.load().
    """
    return _portable_results.diagnose(groups, field=field, metadata=metadata)


def selections(ref, *, verify=False):
    """Read the selected field, metadata and ordered observation groups.

    Set verify=True to replay the supporting evidence.
    """
    return _portable_results.selections(ref, verify=verify)


def load(ref):
    """Read the named summary references and check their diagnostic definition."""
    return _metric_records.read_references(ref, "diagnostic")


def project_tensor(
    source, artifact, *, inventory, checker, checker_sha256, selections, **options
):
    """Verify the independently admitted tensor coordinates in the requested order."""
    bound = _portable_projection.Pin.from_producer(
        source,
        _FileIdentity._from_bytes(inventory),
        checker=checker,
        expected_checker=_FileIdentity(
            bytes=checker.stat().st_size, sha256=checker_sha256
        ),
        **options,
    )
    selected = tuple(
        _portable_projection.Selection.tensor(r, label) for r, label in selections
    )
    initial = _portable_projection.project(bound, artifact, selected)
    wire = canonical_json_bytes(initial)
    replay = _portable_projection.verify_projection(bound, artifact, selected, wire)
    if (
        initial != replay
        or replay.selection != selected
        or replay.identity
        != hashlib.sha256(canonical_json_bytes(bound.pin)).hexdigest()
    ):
        raise ValueError("projection header or replay mismatch")
    return replay, wire


def issue_batch(
    *,
    metric: o.Definition,
    arguments: _batch_publication._Inputs,
    workers: int,
    root: Path | None = None,
) -> ArtifactRef:
    """Commit the ordered metric arguments and worker identities before dispatch.

    Pass root to create a report workspace outside the default workspace.
    Supply one mapping of named data or existing references per occurrence.
    Pass the returned execution digest to the independently checked workers.
    """
    return _batch_publication.issue(root, metric, arguments, workers)


def publish_batch(
    execution: ArtifactRef,
    *,
    values: Iterable[_metric_batch._Values],
    checker: str,
    verify: _batch_publication._Verifier,
    reason: str,
    root: Path | None = None,
) -> AbstractContextManager[_batch_publication.Publication]:
    """Publish a trusted verifier's exact rows, scope and dependent findings atomically.

    The trusted verify callback receives immutable rows of named fractions.
    Return the checked scope as Data on success and raise on disagreement.
    VIPER enforces ordered fields, occurrence ownership and binary64 encodings.
    Save summaries, diagnostics and report views on the yielded publication.
    """
    return _batch_publication.publish(root, execution, values, checker, verify, reason)


def read_batch(*, root: Path | None = None) -> AbstractContextManager[o.Records]:
    """Open a consistent read-only snapshot for application-specific replay."""
    return _batch_publication.read(root)
