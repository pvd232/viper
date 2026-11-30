"""Close abandoned attempt workspaces with durable failure evidence."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from .._offload import current_session
from .._source import RunFetcher
from ..journal import DurableJournal, JournalEntry, parse_journal_bytes
from ..references import RunPlanRef
from ..runs import AttemptFailure, AttemptPurpose, ResolvedAttemptRef, RunAttempt
from ..serialization import parse_yaml_bytes
from ..storage import StorageDestination, publish_resolved_files
from ..workspace import WorkspaceError
from ._publication import publish_attempt_files, write_attempt_document


def _allocation(
    entries: tuple[JournalEntry, ...], path: Path
) -> tuple[AttemptPurpose, RunPlanRef]:
    """Recover the original purpose and plan from the allocated transition."""
    try:
        details = entries[0].details
        purpose = details["purpose"]
        if purpose not in ("run", "benchmark_confirmation"):
            raise ValueError("invalid attempt purpose")
        plan = RunPlanRef.model_validate(details["plan"])
    except (IndexError, KeyError, ValueError) as exc:
        raise WorkspaceError(
            f"ambiguous attempt allocation at {path}; inspect its original evidence"
        ) from exc
    return purpose, plan


@dataclass(frozen=True)
class AbandonedAttempt:
    """Retain the exact local evidence selected under the run lock."""

    attempt_id: int
    path: Path
    raw: bytes
    entries: tuple[JournalEntry, ...]
    purpose: AttemptPurpose
    plan: RunPlanRef
    attempt: RunAttempt | None


def read_abandoned_attempts(
    workspaces: Mapping[int, Path],
    evidence: Mapping[int, Path],
    fetcher: RunFetcher,
    known_attempts: tuple[RunAttempt, ...] = (),
) -> tuple[AbandonedAttempt, ...]:
    """Read each unlisted allocation once, retaining its local evidence bytes."""
    known = {attempt.attempt_id for attempt in known_attempts}
    abandoned = []
    for attempt_id in sorted((set(workspaces) | set(evidence)) - known):
        attempt = None
        if (
            attempt_id in evidence
            and (evidence[attempt_id] / "resolved.yaml").is_file()
        ):
            path = evidence[attempt_id] / "resolved.yaml"
            raw = path.read_bytes()
            attempt = RunAttempt.model_validate(parse_yaml_bytes(raw))
            entries = parse_journal_bytes(fetcher.read(attempt.journal))
        elif attempt_id in workspaces:
            path = workspaces[attempt_id] / "control/journal.jsonl"
            raw = path.read_bytes()
            entries = parse_journal_bytes(raw)
        else:
            raise WorkspaceError(f"attempt {attempt_id} has no recoverable allocation")
        purpose, plan = _allocation(entries, path)
        if attempt is not None and (
            attempt.attempt_id != attempt_id
            or attempt.purpose != purpose
            or entries[-1].state != "terminal"
        ):
            raise WorkspaceError(f"attempt allocation differs from {path}")
        abandoned.append(
            AbandonedAttempt(attempt_id, path, raw, entries, purpose, plan, attempt)
        )
    return tuple(abandoned)


def reconcile_abandoned_attempts(
    root: Path,
    run_root: str,
    destination: StorageDestination,
    plan: RunPlanRef,
    abandoned: tuple[AbandonedAttempt, ...],
) -> tuple[tuple[RunAttempt, ResolvedAttemptRef], ...]:
    """Close unlisted allocations and retain only ordinary failed history."""
    for item in abandoned:
        if item.plan != plan:
            raise WorkspaceError(f"attempt plan differs from {item.path}")
    recovered: list[tuple[RunAttempt, ResolvedAttemptRef]] = []
    for item in abandoned:
        attempt_id, path, attempt = item.attempt_id, item.path, item.attempt
        if path.read_bytes() != item.raw:
            raise WorkspaceError(f"attempt evidence changed: {path}")
        if attempt is not None:
            if attempt.purpose == "benchmark_confirmation":
                continue
            if attempt.status == "succeeded":
                raise WorkspaceError(
                    f"orphan successful attempt requires recovery: {path}"
                )
            relative = path.relative_to(root).as_posix()
            stored = publish_resolved_files(
                {relative: item.raw},
                root=root,
                destination=destination if current_session() is None else None,
            )[relative]
            reference = ResolvedAttemptRef(
                sha256=stored.sha256, bytes=stored.bytes, stored_at=stored.stored_at
            )
        else:
            if (
                root / run_root / "attempts" / str(attempt_id) / "resolved.yaml"
            ).exists():
                raise WorkspaceError(
                    f"terminal attempt appeared during recovery: {path}"
                )
            journal = DurableJournal(path)
            entries = item.entries
            # A journal alone cannot establish completed stage references.
            # Require explicit recovery when a lost coordinator may have
            # published a prefix whose exact references are unavailable.
            stages = [entry for entry in entries if entry.state == "running_stage"]
            if len(stages) > 1 or entries[-1].state in (
                "publishing_stage",
                "closing_attempt",
                "publishing_attempt_files",
                "publishing_terminal_run",
                "terminal",
            ):
                raise WorkspaceError(
                    f"attempt publication requires recovery of exact evidence: {path}"
                )
            lost_at = datetime.now(UTC)
            stage_id = stages[-1].details.get("stage_id") if stages else None
            journal.append(
                "terminal",
                "attempt failed after coordinator loss",
                recorded_at=lost_at,
                details={"stage_id": stage_id, "exception": "coordinator_lost"},
            )
            journal_reference, measurements, metric_receipts, logs = (
                publish_attempt_files(
                    root, destination, run_root, attempt_id, journal, {}, [], []
                )
            )
            attempt = RunAttempt(
                attempt_id=attempt_id,
                purpose=item.purpose,
                status="failed",
                started_at=entries[0].recorded_at,
                completed_at=datetime.now(UTC),
                resolved_stages=(),
                invocations=(),
                journal=journal_reference,
                measurement_files=measurements,
                metric_verification_files=metric_receipts,
                log_files=logs,
                failure=AttemptFailure(
                    code="coordinator_lost",
                    stage_id=stage_id,
                    message="coordinator exited before terminal attempt publication",
                    occurred_at=lost_at,
                ),
            )
            reference = write_attempt_document(root, run_root, attempt, destination)
        if attempt.purpose == "run":
            recovered.append((attempt, reference))
    return tuple(recovered)
