"""Save run status and attempt records and publish them to configured storage."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

from .._measurement import citations, metric_evidence, metric_evidence_path
from .._offload import current_session
from .._terminal import terminal_reference_path
from ..catalog import Catalog, CatalogRunSource
from ..evidence import VerifiedRunResult
from ..journal import DurableJournal
from ..metrics import RecordedMetric, stage_recording
from ..references import (
    BenchmarkFile,
    InvocationFile,
    PlanFile,
    ResolvedFileRef,
    RunFile,
    is_cloud_file,
)
from ..runs import AttemptFile, JournalFile, RunAttempt, RunResult
from ..serialization import (
    replace_synchronized,
    serialize_document,
    write_synchronized,
)
from ..stages import StageInvocationReceipt
from ..storage import ArtifactStore, StorageDestination
from .errors import RunError

_LOGGER = logging.getLogger(__name__)


def index_completed_run(
    root: Path, reference: RunFile, verified: VerifiedRunResult
) -> None:
    """Index reusable stages after closure while preserving the saved run."""
    try:
        Catalog(root).register_run(CatalogRunSource.from_verified(reference, verified))
    except (Exception, KeyboardInterrupt) as exc:
        # The saved run is authoritative; a derived-index failure must never
        # invalidate completed measurements or require another worker execution.
        _LOGGER.warning(
            "Completed run %s could not enter the reuse catalog: %s. "
            "Use catalog_refresh to index the saved result.",
            verified.plan.run.run_id,
            exc,
        )


def terminal_record(
    *,
    plan: PlanFile,
    previous_attempts: tuple[AttemptFile, ...],
    attempt: RunAttempt,
    reference: AttemptFile,
    completed_at: datetime,
) -> RunResult:
    """Construct an ordinary run result from persisted attempt evidence.

    The caller supplies the ordered prior references and the reference to
    the latest attempt. Verification and publication remain separate operations.
    """
    return RunResult(
        spec=plan,
        status="failed" if attempt.status == "preempted" else attempt.status,
        attempts=previous_attempts + (reference,),
        successful_attempt_id=(
            attempt.attempt_id if attempt.status == "succeeded" else None
        ),
        completed_at=completed_at,
    )


def persist_terminal_reference(
    path: Path,
    reference: RunFile | BenchmarkFile,
    *,
    replace_existing: bool = False,
) -> Path | None:
    """Save one cloud terminal pointer beside its local terminal document."""
    if not is_cloud_file(reference.stored_at):
        return None
    sidecar = terminal_reference_path(path)
    raw = serialize_document(reference)
    if sidecar.exists() and sidecar.read_bytes() != raw:
        if not replace_existing:
            raise RunError("terminal cloud reference differs")
        replace_synchronized(sidecar, raw)
        return sidecar
    write_synchronized(sidecar, raw)
    return sidecar


def publish_attempt_files(
    root: Path,
    destination: StorageDestination,
    run_root: str,
    attempt_id: int,
    journal: DurableJournal,
    log_files: Mapping[str, bytes],
    measurement_paths: list[Path],
    metric_verification_paths: list[Path],
) -> tuple[
    JournalFile,
    tuple[ResolvedFileRef, ...],
    tuple[ResolvedFileRef, ...],
    tuple[ResolvedFileRef, ...],
]:
    """Publish one terminal journal and every available attempt-owned file."""
    files = dict(log_files)
    store = ArtifactStore(root)
    for path in measurement_paths:
        relative = path.relative_to(root).as_posix()
        files[relative] = raw = path.read_bytes()
        stream = tuple(
            RecordedMetric.model_validate_json(line)
            for line in raw.splitlines()
            if line.strip()
        )
        # Independent metrics have their own production and replay receipts.
        if stream and stage_recording(stream[0]) is not None:
            with store.transaction() as records:
                refs = citations(stream, None, records)
                files[metric_evidence_path(relative)] = metric_evidence(records, refs)
    for path in metric_verification_paths:
        files[path.relative_to(root).as_posix()] = path.read_bytes()
    journal_path = f"{run_root}/attempts/{attempt_id}/journal.jsonl"
    files[journal_path] = journal.path.read_bytes()
    references = store.write(
        files, destination=destination if current_session() is None else None
    )
    journal_file = references[journal_path]
    return (
        JournalFile.at(
            sha256=journal_file.sha256,
            bytes=journal_file.bytes,
            stored_at=journal_file.stored_at,
        ),
        tuple(
            reference
            for path, reference in references.items()
            if "/measurements/" in path
        ),
        tuple(
            reference
            for path, reference in references.items()
            if "/metric_verification/" in path
        ),
        tuple(reference for path, reference in references.items() if "/logs/" in path),
    )


def write_attempt_document(
    root: Path,
    run_root: str,
    attempt: RunAttempt,
    destination: StorageDestination,
    *,
    replace_existing: bool = False,
) -> AttemptFile:
    """Publish one attempt document and return its immutable reference."""
    path = root / run_root / "attempts" / str(attempt.attempt_id) / "resolved.yaml"
    raw = serialize_document(attempt)
    writer = replace_synchronized if replace_existing else write_synchronized
    writer(path, raw)
    relative_path = path.relative_to(root).as_posix()
    reference = ArtifactStore(root).write(
        {relative_path: raw},
        destination=destination if current_session() is None else None,
    )[relative_path]
    return AttemptFile.at(
        sha256=reference.sha256,
        bytes=reference.bytes,
        stored_at=reference.stored_at,
    )


def publish_invocation_receipt(
    root: Path,
    destination: StorageDestination,
    path: str,
    receipt: StageInvocationReceipt,
) -> InvocationFile:
    """Save the stage invocation record in the corresponding run attempt directory."""
    raw = serialize_document(receipt)
    reference = ArtifactStore(root).write(
        {path: raw}, destination=destination if current_session() is None else None
    )[path]
    return InvocationFile.at(
        sha256=reference.sha256,
        bytes=reference.bytes,
        stored_at=reference.stored_at,
    )


def publish_terminal_result(
    root: Path,
    destination: StorageDestination,
    terminal_path: Path,
    attempt_terminal: Path,
    raw: bytes,
    *,
    succeeded: bool,
    replace_existing: bool,
) -> RunFile:
    """Publish an ordinary run head, replacing provisional bytes only on failure."""
    replace_synchronized(terminal_path, raw)
    writer = write_synchronized if succeeded else replace_synchronized
    writer(attempt_terminal, raw)
    relative_path = terminal_path.relative_to(root).as_posix()
    published = ArtifactStore(root).write(
        {relative_path: raw},
        destination=destination if current_session() is None else None,
    )[relative_path]
    reference = RunFile.at(
        sha256=published.sha256, bytes=published.bytes, stored_at=published.stored_at
    )
    persist_terminal_reference(
        terminal_path, reference, replace_existing=replace_existing
    )
    session = current_session()
    if session is not None:
        session.record_terminal(reference)
    return reference
