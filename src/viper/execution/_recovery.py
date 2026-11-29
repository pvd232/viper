"""Close abandoned attempt workspaces with durable failure evidence."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path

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


def _saved_attempt(
    directory: Path, attempt_id: int, fetcher: RunFetcher
) -> tuple[RunAttempt, bytes, RunPlanRef]:
    """Read a saved attempt and recover its bound allocation metadata."""
    path = directory / "resolved.yaml"
    raw = path.read_bytes()
    attempt = RunAttempt.model_validate(parse_yaml_bytes(raw))
    entries = parse_journal_bytes(fetcher.read(attempt.journal))
    purpose, plan = _allocation(entries, path)
    if (
        attempt.attempt_id != attempt_id
        or attempt.purpose != purpose
        or entries[-1].state != "terminal"
    ):
        raise WorkspaceError(f"attempt allocation differs from {path}")
    return attempt, raw, plan


def abandoned_plan_reference(
    workspaces: Mapping[int, Path], evidence: Mapping[int, Path], fetcher: RunFetcher
) -> RunPlanRef | None:
    """Select the original plan for an abandoned run with a missing terminal head."""
    plans = {
        _allocation(DurableJournal(path / "control/journal.jsonl").read(), path)[1]
        for attempt_id, path in workspaces.items()
        if attempt_id not in evidence
        or not (evidence[attempt_id] / "resolved.yaml").is_file()
    }
    plans.update(
        _saved_attempt(path, attempt_id, fetcher)[2]
        for attempt_id, path in evidence.items()
        if (path / "resolved.yaml").is_file()
    )
    if len(plans) > 1:
        raise WorkspaceError("abandoned attempts reference different plans")
    return next(iter(plans), None)


def reconcile_abandoned_attempts(
    root: Path,
    run_root: str,
    destination: StorageDestination,
    plan: RunPlanRef,
    fetcher: RunFetcher,
    workspaces: Mapping[int, Path],
    evidence: Mapping[int, Path],
    known_attempts: tuple[RunAttempt, ...],
) -> tuple[tuple[RunAttempt, ResolvedAttemptRef], ...]:
    """Close unlisted allocations and retain only ordinary failed history."""
    known = {attempt.attempt_id for attempt in known_attempts}
    recovered: list[tuple[RunAttempt, ResolvedAttemptRef]] = []
    for attempt_id in sorted(set(workspaces) | set(evidence)):
        if attempt_id in known:
            continue
        if (
            attempt_id in evidence
            and (evidence[attempt_id] / "resolved.yaml").is_file()
        ):
            path = evidence[attempt_id] / "resolved.yaml"
            attempt, raw, original_plan = _saved_attempt(
                evidence[attempt_id], attempt_id, fetcher
            )
            if original_plan != plan:
                raise WorkspaceError(f"attempt plan differs from {path}")
            if attempt.purpose == "benchmark_confirmation":
                continue
            if attempt.status == "succeeded":
                raise WorkspaceError(
                    f"orphan successful attempt requires recovery: {path}"
                )
            relative = path.relative_to(root).as_posix()
            stored = publish_resolved_files(root, destination, {relative: raw})[
                relative
            ]
            reference = ResolvedAttemptRef(
                sha256=stored.sha256, bytes=stored.bytes, stored_at=stored.stored_at
            )
        else:
            if attempt_id not in workspaces:
                raise WorkspaceError(
                    f"attempt {attempt_id} has no recoverable allocation"
                )
            path = workspaces[attempt_id]
            journal = DurableJournal(path / "control/journal.jsonl")
            entries = journal.read()
            purpose, original_plan = _allocation(entries, path)
            if original_plan != plan:
                raise WorkspaceError(f"attempt plan differs from {path}")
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
                purpose=purpose,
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
