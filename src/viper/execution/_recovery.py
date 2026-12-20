"""Recover persisted run-attempt evidence independently of stage execution."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from .._graph import enroll_run
from .._offload import current_session
from .._source import RunFetcher
from .._terminal import RestoreError, read_local_run_terminal, terminal_reference_path
from .._verification.paths import run_root
from .._verification.storage import read_attempt_reference
from ..evidence import VerificationError
from ..journal import DurableJournal, JournalEntry, parse_journal_bytes
from ..references import PlanFile, RunFile, same_git_repository
from ..repository import read_source, resolve_path, resolve_root
from ..runs import (
    AttemptFailure,
    AttemptFile,
    AttemptPurpose,
    RunAttempt,
    RunPlan,
    RunResult,
)
from ..serialization import parse_yaml_bytes, serialize_document, write_synchronized
from ..storage import (
    ArtifactStore,
    StorageDestination,
    bind_run_destination,
    load_storage_settings,
    workflow,
)
from ..verification import verify_run_result
from ..workspace import (
    RunWorkspaceLock,
    WorkspaceError,
    attempt_directories,
    workspace_policy,
)
from ._publication import (
    index_completed_run,
    publish_attempt_files,
    publish_terminal_result,
    terminal_record,
    write_attempt_document,
)
from .results import RunExecutionResult, _RunOutputs


def _allocation(
    entries: tuple[JournalEntry, ...], path: Path
) -> tuple[AttemptPurpose, PlanFile]:
    """Recover the original purpose and plan from the allocated transition."""
    try:
        details = entries[0].details
        purpose = details["purpose"]
        if purpose not in ("run", "benchmark_confirmation"):
            raise ValueError("invalid attempt purpose")
        plan = PlanFile.model_validate(details["plan"])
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
    plan: PlanFile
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
    plan: PlanFile,
    abandoned: tuple[AbandonedAttempt, ...],
) -> tuple[tuple[RunAttempt, AttemptFile], ...]:
    """Close unlisted allocations and retain only ordinary failed history."""
    for item in abandoned:
        if item.plan != plan:
            raise WorkspaceError(f"attempt plan differs from {item.path}")
    recovered: list[tuple[RunAttempt, AttemptFile]] = []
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
            stored = ArtifactStore(root).write(
                {relative: item.raw},
                destination=destination if current_session() is None else None,
            )[relative]
            reference = AttemptFile.at(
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


def _attempt_plan(attempt: RunAttempt, fetcher: RunFetcher) -> PlanFile:
    """Read the immutable allocation and require an ordinary terminal attempt."""
    entries = parse_journal_bytes(fetcher.read(attempt.journal))
    purpose, plan = _allocation(entries, Path(attempt.journal.stored_at.path))
    if (
        purpose != "run"
        or attempt.purpose != purpose
        or entries[-1].state != "terminal"
    ):
        raise VerificationError("recovery requires an ordinary terminal attempt")
    return plan


def _existing_terminal(
    root: Path, path: Path, fetcher: RunFetcher
) -> tuple[RunFile, RunResult] | None:
    """Select the existing authenticated head or reject conflicting heads."""
    remote = fetcher.store.discover_terminal(path.relative_to(root).as_posix(), RunFile)
    if path.exists() or terminal_reference_path(path).exists():
        try:
            local = read_local_run_terminal(root, path, fetcher=fetcher)
        except RestoreError:
            # A coordinator may have written canonical terminal bytes before
            # registering them. Only an entirely unregistered path is provisional.
            if (
                remote is not None
                or terminal_reference_path(path).exists()
                or not path.is_file()
                or fetcher.store.registry.references_at(
                    path.relative_to(root).as_posix()
                )
            ):
                raise
            return None
        if remote is not None and remote != local[0]:
            raise VerificationError("local and published terminal references differ")
        return local
    if remote is None:
        return None
    return remote, RunResult.model_validate(parse_yaml_bytes(fetcher.read(remote)))


def _provisional_terminal(record: RunResult, paths: tuple[Path, ...]) -> RunResult:
    """Retain original terminal bytes only when they project the same evidence."""
    selected: RunResult | None = None
    for path in paths:
        if not path.exists():
            continue
        raw = path.read_bytes()
        candidate = RunResult.model_validate(parse_yaml_bytes(raw))
        if (
            candidate
            != record.model_copy(update={"completed_at": candidate.completed_at})
            or serialize_document(candidate) != raw
            or (selected is not None and selected != candidate)
        ):
            raise VerificationError(
                "provisional terminal conflicts with recovered history"
            )
        selected = candidate
    return record if selected is None else selected


def finalize(
    attempts: tuple[AttemptFile, ...],
    *,
    root: Path | None = None,
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> RunExecutionResult:
    """Recover a successful run from its complete persisted attempt history.

    Supply exact immutable attempt references in allocation order. The frozen
    plan is recovered from their journals. This operation acquires the ordinary
    run lock, verifies all evidence and publishes the terminal manifest without
    invoking stage computations. A matching existing terminal retains its identity.
    """
    if not attempts:
        raise ValueError("terminal recovery requires at least one attempt reference")

    root = resolve_root(root)
    source = read_source(root)
    store = ArtifactStore(root)
    policy = workspace_policy(source, trusted_source_repositories)

    with (
        workflow(root) as publication,
        RunFetcher(root, store, str(source.repository)) as fetcher,
    ):
        # The immutable final attempt identifies the run before lock acquisition.
        latest = RunAttempt.model_validate(parse_yaml_bytes(fetcher.read(attempts[-1])))
        plan = _attempt_plan(latest, fetcher)
        run = RunPlan.model_validate(parse_yaml_bytes(fetcher.read(plan)))
        relative = run_root(run)
        if plan.stored_at.path != f"{relative}/spec.yaml" or not same_git_repository(
            source.repository, run.source.repository
        ):
            raise VerificationError("recovery plan differs from the workspace identity")

        lock = RunWorkspaceLock.for_run(root / ".viper/workspaces", run.run_id)
        with lock:
            # Ordinary attempts before the first success form a contiguous history.
            for attempt_id, reference in enumerate(attempts, start=1):
                attempt = read_attempt_reference(reference, run, fetcher=fetcher)
                if (
                    attempt.attempt_id != attempt_id
                    or _attempt_plan(attempt, fetcher) != plan
                ):
                    raise VerificationError(
                        "recovery attempt history is incomplete or differs"
                    )
                local = resolve_path(root, reference.stored_at.path, operation="write")
                if local.exists() and local.read_bytes() != fetcher.read(reference):
                    raise VerificationError(
                        "local attempt evidence differs from selected history"
                    )
            if latest.status != "succeeded":
                raise VerificationError(
                    "terminal recovery requires a persisted successful attempt"
                )

            terminal_path = resolve_path(
                root, f"{relative}/resolved.yaml", operation="write"
            )
            existing = _existing_terminal(root, terminal_path, fetcher)
            if existing is not None and existing[1].spec != plan:
                raise VerificationError("existing terminal refers to another plan")

            # An already finalized run is idempotent, including after confirmation.
            if existing is not None and existing[1].attempts == attempts:
                reference, record = existing
                verified = verify_run_result(record, policy=policy, fetcher=fetcher)
            else:
                if existing is not None:
                    previous = existing[1]
                    if (
                        previous.status == "succeeded"
                        or previous.attempts != attempts[: len(previous.attempts)]
                        or len(previous.attempts) >= len(attempts)
                    ):
                        raise VerificationError(
                            "existing terminal conflicts with recovered history"
                        )
                    verify_run_result(previous, policy=policy, fetcher=fetcher)

                workspace_root = root / ".viper/workspaces" / run.run_id
                evidence = attempt_directories(root / relative / "attempts", prefix="")
                workspaces = attempt_directories(workspace_root)
                if any(
                    number > latest.attempt_id for number in (*evidence, *workspaces)
                ):
                    raise VerificationError("a later local attempt exists")

                # Anchor recovery to the persisted timestamp, making a retry of
                # finalization deterministic even before a terminal is published.
                record = terminal_record(
                    plan=plan,
                    previous_attempts=attempts[:-1],
                    attempt=latest,
                    reference=attempts[-1],
                    completed_at=latest.completed_at,
                )
                attempt_terminal = resolve_path(
                    root,
                    f".viper/workspaces/{run.run_id}/attempt-{latest.attempt_id}/resolved.yaml",
                    operation="write",
                )
                provisional_paths = (
                    (terminal_path, attempt_terminal)
                    if existing is None
                    else (attempt_terminal,)
                )
                record = _provisional_terminal(record, provisional_paths)

                verified = verify_run_result(record, policy=policy, fetcher=fetcher)
                destination = bind_run_destination(
                    root, run.run_id, load_storage_settings(root).destination
                )
                reference = publish_terminal_result(
                    root,
                    destination,
                    terminal_path,
                    attempt_terminal,
                    serialize_document(record),
                    succeeded=True,
                    replace_existing=existing is not None,
                )

            # The ordinary graph enrollment retains dependencies and queues only
            # missing verified cloud copies. No stage or journal encoder runs here.
            enroll_run(
                root,
                reference,
                trusted_source_repositories=trusted_source_repositories,
            )
            if not terminal_path.exists():
                write_synchronized(terminal_path, serialize_document(record))
            index_completed_run(root, reference, verified)
            result = RunExecutionResult(
                record=record,
                reference=reference,
                path=terminal_path,
                journal_path=fetcher.path(latest.journal),
                latest_attempt=latest,
                publication_path=publication.operation_path,
            )
            result._run_id = verified.plan.run.run_id
            result._outputs = _RunOutputs(
                reference,
                root,
                trusted_source_repositories,
                tuple(
                    dict.fromkeys(
                        name
                        for completed in verified.resolved_stages.values()
                        for name in completed.artifacts
                    )
                ),
            )
            return result
