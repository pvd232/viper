"""Publish synchronized run heads and immutable attempt evidence."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from .._offload import current_session
from .._terminal import terminal_reference_path
from ..journal import DurableJournal
from ..references import (
    GcsFileRef,
    HuggingFaceFileRef,
    ResolvedBenchmarkResultRef,
    ResolvedFileRef,
    ResolvedStageInvocationRef,
    RunResultRef,
)
from ..runs import AttemptJournalRef, ResolvedAttemptRef, RunAttempt
from ..serialization import (
    replace_synchronized,
    serialize_document,
    write_synchronized,
)
from ..stages import StageInvocationReceipt
from ..storage import StorageDestination, publish_resolved_files
from .errors import RunError


def persist_terminal_reference(
    path: Path,
    reference: RunResultRef | ResolvedBenchmarkResultRef,
    *,
    replace_existing: bool = False,
) -> Path | None:
    """Save one cloud terminal pointer beside its local terminal document."""
    if not isinstance(reference.stored_at, (GcsFileRef, HuggingFaceFileRef)):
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
    AttemptJournalRef,
    tuple[ResolvedFileRef, ...],
    tuple[ResolvedFileRef, ...],
    tuple[ResolvedFileRef, ...],
]:
    """Publish one terminal journal and every available attempt-owned file."""
    files = dict(log_files)
    for path in (*measurement_paths, *metric_verification_paths):
        files[path.relative_to(root).as_posix()] = path.read_bytes()
    journal_path = f"{run_root}/attempts/{attempt_id}/journal.jsonl"
    files[journal_path] = journal.path.read_bytes()
    references = publish_resolved_files(
        files, root=root, destination=destination if current_session() is None else None
    )
    journal_file = references[journal_path]
    return (
        AttemptJournalRef(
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
) -> ResolvedAttemptRef:
    """Publish one attempt document and return its immutable reference."""
    path = root / run_root / "attempts" / str(attempt.attempt_id) / "resolved.yaml"
    raw = serialize_document(attempt)
    writer = replace_synchronized if replace_existing else write_synchronized
    writer(path, raw)
    relative_path = path.relative_to(root).as_posix()
    reference = publish_resolved_files(
        {relative_path: raw},
        root=root,
        destination=destination if current_session() is None else None,
    )[relative_path]
    return ResolvedAttemptRef(
        sha256=reference.sha256,
        bytes=reference.bytes,
        stored_at=reference.stored_at,
    )


def publish_invocation_receipt(
    root: Path,
    destination: StorageDestination,
    path: str,
    receipt: StageInvocationReceipt,
) -> ResolvedStageInvocationRef:
    """Publish one stage invocation receipt at its canonical attempt path."""
    raw = serialize_document(receipt)
    reference = publish_resolved_files(
        {path: raw},
        root=root,
        destination=destination if current_session() is None else None,
    )[path]
    return ResolvedStageInvocationRef(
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
) -> RunResultRef:
    """Publish an ordinary run head, replacing provisional bytes only on failure."""
    replace_synchronized(terminal_path, raw)
    writer = write_synchronized if succeeded else replace_synchronized
    writer(attempt_terminal, raw)
    relative_path = terminal_path.relative_to(root).as_posix()
    published = publish_resolved_files(
        {relative_path: raw},
        root=root,
        destination=destination if current_session() is None else None,
    )[relative_path]
    reference = RunResultRef(
        sha256=published.sha256, bytes=published.bytes, stored_at=published.stored_at
    )
    persist_terminal_reference(
        terminal_path, reference, replace_existing=replace_existing
    )
    session = current_session()
    if session is not None:
        session.record_terminal(reference)
    return reference
