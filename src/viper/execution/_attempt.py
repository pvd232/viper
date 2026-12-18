"""Check, execute and record one attempt at running an experiment."""

from __future__ import annotations

import logging
import signal
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from threading import current_thread, main_thread
from typing import Literal, overload

from .._graph import enroll_plan_inputs, register_stage_artifacts
from .._measurement import citations
from .._metric_signature import ArraySignature
from .._offload import PublicationSession
from .._progress import reporting
from .._source import RunFetcher, resolve_git_file
from .._terminal import read_local_run_terminal
from .._verification.paths import experiment_spec_path, stage_invocation_path
from .._verification.paths import run_root as canonical_run_root
from ..artifact_values import StageArtifactRef, artifact_members
from ..catalog import Catalog, CatalogRunSource
from ..evidence import (
    VerificationError,
    VerificationPolicy,
    VerifiedRunResult,
    attempt_reuse_candidates,
    build_stage_reuse_key,
)
from ..experiments import ExperimentSpec
from ..http import HttpRetrievalError, ResolvedHttpRetrieval
from ..ids import InputName, StageId
from ..inputs import (
    DownloadSourceClosureReceipt,
    ResolvedInputRef,
)
from ..journal import DurableJournal
from ..journals import capture_completed_journal
from ..metrics import RecordedMetric, is_recomputed_metric
from ..preflight import preflight_plan
from ..references import (
    GcsStageResultSnapshotRef,
    GitFileRef,
    GitSource,
    InvocationFile,
    PlanFile,
    ResolvedFileRef,
    RunFile,
    SnapshotFileRef,
    StageResultRef,
    _FileIdentity,
    is_local_file,
    resolve_snapshot_file_ref,
    same_git_repository,
    snapshot_for,
    storage_file,
)
from ..repository import read_source
from ..reuse import (
    ReuseInputIdentity,
    StageReuseCandidate,
)
from ..runs import (
    AttemptFailure,
    AttemptFile,
    AttemptPurpose,
    AttemptStatus,
    RunAttempt,
    RunPlan,
    RunResult,
)
from ..serialization import (
    parse_yaml_bytes,
    serialize_document,
    write_synchronized,
)
from ..stages import (
    ComputationApplication,
    ComputationResult,
    DownloadApplication,
    DownloadResult,
    StageApplication,
    StageApplicationUnion,
    StageInvocationReceipt,
    StageResult,
)
from ..storage import (
    ArtifactStore,
    StorageDestination,
    bind_run_destination,
    load_storage_settings,
    local_artifact_store,
    snapshot_file,
    workflow,
)
from ..verification import verify_download_source_closure, verify_run_result
from ..workspace import (
    AttemptWorkspace,
    RunWorkspaceLock,
    WorkspaceError,
    attempt_directories,
    checked_plan_reference,
    checked_plan_stages,
    workspace_policy,
)
from ._materialization import (
    resolve_inputs,
    retrieve_download_inputs,
    verify_captured_inputs,
)
from ._metric import MetricExecutionError, run_after_stage_metrics
from ._publication import (
    publish_attempt_files,
    publish_invocation_receipt,
    publish_terminal_result,
    write_attempt_document,
)
from ._recovery import read_abandoned_attempts, reconcile_abandoned_attempts
from ._resolution import (
    resolve_download_stage,
    resolve_env,
    resolve_runner_env,
    resolve_stage,
)
from ._reuse import reuse_stage
from ._stage import (
    StageExecutionError,
    StageProcessInterrupted,
    execute_stage_process,
)
from .errors import RestoreError, RunAdmissionError, RunError
from .results import ConfirmationRunResult, RunExecutionResult, _RunOutputs

_LOGGER = logging.getLogger(__name__)


def _index_completed_run(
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


@dataclass(frozen=True)
class _AttemptAllocation:
    """Retain the immutable selection made under the run lock."""

    plan: PlanFile
    stages: dict[StageId, StageApplicationUnion]
    previous_reference: RunFile | None
    verified_previous: VerifiedRunResult | None
    previous_attempts: tuple[AttemptFile, ...]
    established_downloads: dict[StageId, DownloadResult]
    attempt_id: int
    workspace: AttemptWorkspace
    journal: DurableJournal


def _allocate_attempt(
    *,
    root: Path,
    run_path: Path,
    run: RunPlan,
    run_raw: bytes,
    run_root: str,
    destination: StorageDestination,
    purpose: AttemptPurpose,
    retry: bool,
    fetcher: RunFetcher,
    origin: GitSource,
    policy: VerificationPolicy,
    plan: PlanFile | None,
    trusted_source_repositories: frozenset[str],
) -> _AttemptAllocation:
    """Select exact history, admit its plan, and allocate under existing ownership."""
    workspace_root = root / ".viper/workspaces"
    try:
        workspaces = attempt_directories(workspace_root / run.run_id)
        evidence = attempt_directories(root / run_root / "attempts", prefix="")
    except WorkspaceError as error:
        raise RunAdmissionError(
            str(error), reason="corrupt_history", run_id=run.run_id
        ) from error
    terminal_path = run_path.with_name("resolved.yaml")
    previous_run = None
    previous_reference = None
    verified_previous = None
    abandoned = None
    if terminal_path.is_file():
        try:
            previous_reference, previous_run = read_local_run_terminal(
                root, terminal_path, fetcher=fetcher
            )
        except (RestoreError, OSError, ValueError) as error:
            raise RunAdmissionError(
                f"prior attempt history failed verification: {error}",
                reason="corrupt_history",
                run_id=run.run_id,
            ) from error
        if plan is None and (retry or purpose == "benchmark_confirmation"):
            plan = previous_run.spec
        if purpose == "run" and not retry:
            raise RunAdmissionError(
                "run already has terminal attempt history; use retry",
                reason="history_exists",
                run_id=run.run_id,
            )
        if purpose == "run" and previous_run.status == "succeeded":
            raise RunAdmissionError(
                "a successful run cannot be retried",
                reason="successful_history",
                run_id=run.run_id,
            )
    elif retry and plan is None:
        if not workspaces and not evidence:
            raise RunAdmissionError(
                "retry requires a failed, cancelled or preempted attempt",
                reason="no_history",
                run_id=run.run_id,
            )
        try:
            abandoned = read_abandoned_attempts(workspaces, evidence, fetcher)
            plans = {item.plan for item in abandoned}
            if len(plans) > 1:
                raise WorkspaceError("abandoned attempts reference different plans")
            plan = next(iter(plans), None)
        except (WorkspaceError, VerificationError, OSError, ValueError) as error:
            raise RunAdmissionError(
                "abandoned attempt plan cannot be established",
                reason="corrupt_history",
                run_id=run.run_id,
            ) from error
    if purpose == "benchmark_confirmation" and (
        previous_run is None or previous_run.status != "succeeded"
    ):
        raise RunAdmissionError(
            "benchmark confirmation requires a successful candidate run",
            reason="confirmation_required",
            run_id=run.run_id,
        )

    try:
        plan = checked_plan_reference(
            root, run_path, run, run_raw, origin, plan=plan, fetcher=fetcher
        )
        stages = checked_plan_stages(root, run, plan, fetcher=fetcher)
    except (OSError, ValueError, WorkspaceError) as error:
        raise RunAdmissionError(
            str(error), reason="invalid_plan", run_id=run.run_id
        ) from error
    if previous_run is not None:
        if previous_run.spec != plan:
            raise RunAdmissionError(
                "selected plan differs from prior attempt history",
                reason="invalid_plan",
                run_id=run.run_id,
            )
        try:
            verified_previous = verify_run_result(
                previous_run, policy=policy, fetcher=fetcher
            )
        except (VerificationError, OSError, ValueError) as error:
            raise RunAdmissionError(
                f"prior attempt history failed verification: {error}",
                reason="corrupt_history",
                run_id=run.run_id,
            ) from error

    verified_history = verified_previous
    known = () if verified_previous is None else verified_previous.attempts
    previous_refs = () if previous_run is None else previous_run.attempts
    try:
        if abandoned is None:
            abandoned = read_abandoned_attempts(workspaces, evidence, fetcher, known)
        recovered = reconcile_abandoned_attempts(
            root, run_root, destination, plan, abandoned
        )
        if recovered:
            previous_refs += tuple(reference for _, reference in recovered)
            last = recovered[-1][0]
            history = RunResult(
                spec=plan,
                status="cancelled" if last.status == "cancelled" else "failed",
                attempts=previous_refs,
                successful_attempt_id=None,
                completed_at=datetime.now(UTC),
            )
            verified_history = verify_run_result(
                history, policy=policy, fetcher=fetcher
            )
    except (WorkspaceError, VerificationError, OSError, ValueError) as error:
        raise RunAdmissionError(
            f"attempt recovery failed: {error}",
            reason="corrupt_history",
            run_id=run.run_id,
        ) from error
    if purpose == "run" and previous_refs and not retry:
        raise RunAdmissionError(
            "run already has attempt history; use retry",
            reason="history_exists",
            run_id=run.run_id,
        )
    if purpose == "run" and retry and not previous_refs:
        raise RunAdmissionError(
            "retry requires a failed, cancelled or preempted attempt",
            reason="no_history",
            run_id=run.run_id,
        )

    enroll_plan_inputs(
        root,
        run,
        stages=stages,
        trusted_source_repositories=trusted_source_repositories,
    )
    attempt_id = (
        max((*workspaces, *evidence, *(a.attempt_id for a in known)), default=0) + 1
    )
    workspace = AttemptWorkspace.create(workspace_root, run.run_id, attempt_id)
    journal = DurableJournal(workspace.control / "journal.jsonl")
    journal.append(
        "allocated",
        "attempt allocated",
        recorded_at=datetime.now(UTC),
        details={"purpose": purpose, "plan": plan.model_dump(mode="json")},
    )
    return _AttemptAllocation(
        plan=plan,
        stages=stages,
        previous_reference=previous_reference,
        verified_previous=verified_previous,
        previous_attempts=previous_refs,
        established_downloads={
            stage_id: result
            for stages in (
                ()
                if verified_history is None
                else verified_history.attempt_stages.values()
            )
            for stage_id, result in stages.items()
            if isinstance(result, DownloadResult)
        },
        attempt_id=attempt_id,
        workspace=workspace,
        journal=journal,
    )


@overload
def execute_attempt(
    repository_root: Path,
    run_spec_path: Path,
    *,
    plan: PlanFile | None = None,
    timeout_seconds: float | None = None,
    retry: bool = False,
    purpose: Literal["run"] = "run",
    trusted_source_repositories: frozenset[str] = frozenset(),
    _session: PublicationSession | None = None,
    _held_lock: RunWorkspaceLock | None = None,
) -> RunExecutionResult: ...


@overload
def execute_attempt(
    repository_root: Path,
    run_spec_path: Path,
    *,
    plan: PlanFile | None = None,
    timeout_seconds: float | None = None,
    retry: bool = False,
    purpose: Literal["benchmark_confirmation"],
    trusted_source_repositories: frozenset[str] = frozenset(),
    _session: PublicationSession | None = None,
    _held_lock: RunWorkspaceLock | None = None,
) -> ConfirmationRunResult: ...


def execute_attempt(
    repository_root: Path,
    run_spec_path: Path,
    *,
    plan: PlanFile | None = None,
    timeout_seconds: float | None = None,
    retry: bool = False,
    purpose: AttemptPurpose = "run",
    trusted_source_repositories: frozenset[str] = frozenset(),
    _session: PublicationSession | None = None,
    _held_lock: RunWorkspaceLock | None = None,
) -> RunExecutionResult | ConfirmationRunResult:
    """Execute one ordinary or benchmark-confirmation attempt."""
    root = repository_root.resolve()
    with workflow(root, session=_session) as publication, ExitStack() as ownership:
        run_path = (root / run_spec_path).resolve()
        run_raw = run_path.read_bytes()
        run = RunPlan.model_validate(parse_yaml_bytes(run_raw))
        progress = ownership.enter_context(
            reporting(f"VIPER  ·  {run.experiment_id}  ·  {run.run_id}")
        )
        if progress:
            progress.update("Checking plan and environment")
        run_lock = RunWorkspaceLock.for_run(root / ".viper/workspaces", run.run_id)
        try:
            if _held_lock is None:
                ownership.enter_context(run_lock)
            elif not _held_lock.held or _held_lock.path != run_lock.path:
                raise WorkspaceError("provided run lock does not own this run")
        except WorkspaceError as error:
            raise RunAdmissionError(
                str(error), reason="active_owner", run_id=run.run_id
            ) from error
        try:
            origin = read_source(root)
            if (
                not same_git_repository(origin.repository, run.source.repository)
                or run_path.read_bytes() != run_raw
            ):
                raise WorkspaceError("workspace origin or selected run plan differs")
        except (OSError, ValueError, WorkspaceError) as error:
            raise RunAdmissionError(
                str(error), reason="invalid_plan", run_id=run.run_id
            ) from error
        store = ArtifactStore(root)
        fetcher = RunFetcher(root, store, str(origin.repository))
        policy = workspace_policy(origin, trusted_source_repositories)
        destination = bind_run_destination(
            root, run.run_id, load_storage_settings(root).destination
        )
        run_root = canonical_run_root(run)
        owns_signals = current_thread() is main_thread()
        previous_sigint = signal.getsignal(signal.SIGINT)
        previous_sigterm = signal.getsignal(signal.SIGTERM)
        allocation = _allocate_attempt(
            root=root,
            run_path=run_path,
            run=run,
            run_raw=run_raw,
            run_root=run_root,
            destination=destination,
            purpose=purpose,
            retry=retry,
            fetcher=fetcher,
            origin=origin,
            policy=policy,
            plan=plan,
            trusted_source_repositories=trusted_source_repositories,
        )
        plan = allocation.plan
        plan_location = plan.stored_at
        plan_snapshot = snapshot_for(plan_location)
        terminal_path = run_path.with_name("resolved.yaml")
        previous_attempts = allocation.previous_attempts
        verified_previous = allocation.verified_previous
        attempt_id = allocation.attempt_id
        workspace = allocation.workspace
        journal = allocation.journal
        attempt_started = journal.read()[0].recorded_at
        invocation_refs: list[InvocationFile] = []
        completed: dict[StageId, StageResultRef] = {}
        completed_results: dict[StageId, StageResult] = {}
        loaded_stages: dict[StageId, StageApplication] = {}
        measurement_paths: list[Path] = []
        metric_verification_paths: list[Path] = []
        log_files: dict[str, bytes] = {}
        active_stage_id: StageId | None = None
        metric_phase = False

        def record_completion(reference: StageResultRef, result: StageResult) -> None:
            """Retain the canonical ordered stage occurrence and its loaded result."""
            completed[reference.stage_id] = reference
            completed_results[reference.stage_id] = result

        def capture_logs(stage_id: StageId, stdout: bytes, stderr: bytes) -> None:
            """Retain process logs before any subsequent fallible publication."""
            log_root = f"{run_root}/attempts/{attempt_id}/logs"
            log_files[f"{log_root}/{stage_id}.stdout.log"] = stdout
            log_files[f"{log_root}/{stage_id}.stderr.log"] = stderr

        def record_invocation(
            stage_id: StageId,
            receipt: StageInvocationReceipt,
            stdout: bytes,
            stderr: bytes,
        ) -> InvocationFile:
            """Publish one actual invocation after retaining its process logs."""
            capture_logs(stage_id, stdout, stderr)
            reference = publish_invocation_receipt(
                root,
                destination,
                stage_invocation_path(run, attempt_id, stage_id),
                receipt,
            )
            invocation_refs.append(reference)
            return reference

        def close_attempt(
            status: AttemptStatus, failure: AttemptFailure | None = None
        ) -> tuple[RunAttempt, AttemptFile]:
            """Publish all available evidence before writing the attempt record."""
            journal_ref, measurements, metric_receipts, logs = publish_attempt_files(
                root,
                destination,
                run_root,
                attempt_id,
                journal,
                log_files,
                measurement_paths,
                metric_verification_paths,
            )
            attempt = RunAttempt(
                attempt_id=attempt_id,
                purpose=purpose,
                status=status,
                started_at=attempt_started,
                completed_at=datetime.now(UTC),
                resolved_stages=tuple(completed.values()),
                invocations=tuple(invocation_refs),
                journal=journal_ref,
                measurement_files=measurements,
                metric_verification_files=metric_receipts,
                log_files=logs,
                failure=failure,
            )
            return attempt, write_attempt_document(
                root,
                run_root,
                attempt,
                destination,
                replace_existing=failure is not None,
            )

        def terminal_record(attempt: RunAttempt, reference: AttemptFile) -> RunResult:
            """Build an ordinary terminal record and preserve benchmark candidates."""
            return RunResult(
                spec=plan,
                status=(
                    "succeeded"
                    if attempt.status == "succeeded"
                    else "cancelled"
                    if attempt.status == "cancelled"
                    else "failed"
                ),
                attempts=previous_attempts + (reference,),
                successful_attempt_id=attempt_id
                if attempt.status == "succeeded"
                else None,
                completed_at=datetime.now(UTC),
            )

        def publish_terminal(
            record: RunResult, attempt: RunAttempt, raw: bytes
        ) -> RunExecutionResult:
            """Persist the selected terminal bytes and return their exact reference."""
            reference = publish_terminal_result(
                root,
                destination,
                terminal_path,
                workspace.terminal,
                raw,
                succeeded=attempt.status == "succeeded",
                replace_existing=allocation.previous_reference is not None,
            )
            return RunExecutionResult(
                publication_path=publication.operation_path,
                record=record,
                reference=reference,
                path=terminal_path,
                journal_path=journal.path,
                latest_attempt=attempt,
            )

        def cancel_attempt(signum: int, frame: object) -> None:
            """Convert an interrupt request into a durable cancellation outcome."""
            del signum, frame
            raise StageProcessInterrupted("cancelled")

        def preempt_attempt(signum: int, frame: object) -> None:
            """Convert host termination into a durable preemption outcome."""
            del signum, frame
            raise StageProcessInterrupted("preempted")

        # Batch runs execute in threads. Python permits signal-handler changes
        # only in the main thread; those runs leave the caller's handlers intact.
        try:
            if owns_signals:
                signal.signal(signal.SIGINT, cancel_attempt)
                signal.signal(signal.SIGTERM, preempt_attempt)
            preflight = preflight_plan(
                run_path,
                root=root,
                plan=plan,
                fetcher=fetcher,
                trusted_source_repositories=trusted_source_repositories,
            )
            preflight_path = workspace.control / "preflight.json"
            write_synchronized(
                preflight_path,
                f"{preflight.model_dump_json()}\n".encode(),
            )
            journal.append(
                "preflighting",
                "preflight completed and immutable plan located",
                recorded_at=datetime.now(UTC),
                details={
                    "plan_commit": (
                        plan_snapshot.revision
                        if isinstance(plan_snapshot, GcsStageResultSnapshotRef)
                        else plan_snapshot.commit
                    ),
                    "report": preflight_path.relative_to(workspace.root).as_posix(),
                },
            )
            if not preflight.ready:
                failed_codes = ", ".join(
                    check.code
                    for check in preflight.checks
                    if check.status == "failure"
                )
                raise RunError(f"plan preflight failed: {failed_codes}")
            retry_candidates: dict[StageId, StageReuseCandidate] = {}
            experiment_raw = fetcher(
                storage_file(plan_location, experiment_spec_path(run.experiment_id))
            )
            experiment = ExperimentSpec.model_validate(parse_yaml_bytes(experiment_raw))
            producers = {
                source.stage_id
                for consumer in allocation.stages.values()
                if isinstance(consumer, ComputationApplication)
                for source in consumer.inputs.values()
                if isinstance(source, StageArtifactRef)
            }
            result_streams: dict[str, dict[str, tuple[str, ...]]] = {}
            metric_specs = {metric.metric_id: metric for metric in experiment.metrics}
            plan_identity = _FileIdentity(sha256=plan.sha256, bytes=plan.bytes)
            experiment_identity = _FileIdentity._from_bytes(experiment_raw)
            if (
                retry
                and verified_previous is not None
                and allocation.previous_reference is not None
            ):
                for previous_attempt in reversed(verified_previous.attempts):
                    for candidate in attempt_reuse_candidates(
                        allocation.previous_reference,
                        verified_previous,
                        previous_attempt.attempt_id,
                    ):
                        retry_candidates.setdefault(candidate.key.stage_id, candidate)
            for number, stage_reference in enumerate(run.stages, start=1):
                active_stage_id = stage_reference.stage_id
                stage = allocation.stages[active_stage_id]
                label = f"{number}/{len(run.stages)}  {active_stage_id}"
                if progress:
                    progress.stage(
                        label,
                        "Downloading"
                        if isinstance(stage, DownloadApplication)
                        else "Running",
                    )
                application = stage_reference.resolve(plan_location)
                loaded_stages[stage_reference.stage_id] = stage
                effective_environment = stage.env or run.env
                resolved_inputs: dict[InputName, ResolvedInputRef] | None = None
                resolved_retrievals: dict[InputName, ResolvedHttpRetrieval] | None = (
                    None
                )
                captured_inputs: dict[InputName, SnapshotFileRef] = {}
                producer_input_references: dict[
                    InputName, tuple[ResolvedFileRef, ...]
                ] = {}
                reuse_input_identities: tuple[ReuseInputIdentity, ...] = ()
                input_paths: dict[str, Path] = {}
                download_source_closure: DownloadSourceClosureReceipt | None = None
                process = None
                journal.append(
                    "running_stage",
                    "stage execution started",
                    recorded_at=datetime.now(UTC),
                    details={"stage_id": stage_reference.stage_id},
                )

                if isinstance(stage, DownloadApplication):
                    runner_environment, execution_context = resolve_runner_env(
                        fetcher,
                        effective_environment,
                        run.reproducibility,
                    )
                    (
                        resolved_retrievals,
                        resolved_artifacts,
                        input_paths,
                    ) = retrieve_download_inputs(
                        root,
                        workspace,
                        stage_reference.stage_id,
                        stage,
                        allocation.established_downloads.get(stage_reference.stage_id),
                    )
                    stage_completed = datetime.now(UTC)
                    resolved = resolve_download_stage(
                        stage,
                        application=application,
                        env=runner_environment,
                        execution_context=execution_context,
                        artifacts=resolved_artifacts,
                        retrievals=resolved_retrievals,
                        completed_at=stage_completed,
                    )
                else:
                    if not isinstance(stage, ComputationApplication):
                        raise RunError(
                            "workspace stage lacks its parameterized contract"
                        )
                    source_location = GitFileRef(
                        repository=run.source.repository,
                        commit=run.source.commit,
                        path=stage.implementation.path,
                    )
                    source = resolve_git_file(fetcher, source_location)
                    if (root / stage.implementation.path).read_bytes() != fetcher(
                        source_location
                    ):
                        raise RunError("stage source differs from the frozen source")
                    (
                        resolved_inputs,
                        input_paths,
                        captured_inputs,
                        producer_input_references,
                        reuse_input_identities,
                    ) = resolve_inputs(
                        root,
                        workspace,
                        run.run_id,
                        attempt_id,
                        stage_reference.stage_id,
                        stage,
                        completed,
                        completed_results,
                        loaded_stages,
                        fetcher,
                        policy,
                    )
                    if stage.input_roots == "download":
                        download_source_closure = verify_download_source_closure(
                            stage_reference.stage_id,
                            stage,
                            run=run,
                            attempt_id=attempt_id,
                            resolved_inputs=resolved_inputs,
                            stage_specs=loaded_stages,
                            completed_stages=completed,
                            completed_results=completed_results,
                            policy=policy,
                            fetcher=fetcher,
                        )
                    if purpose == "run" and (
                        stage.reuse == "verified"
                        or stage_reference.stage_id in retry_candidates
                    ):
                        resolved_lockfile = resolve_git_file(
                            fetcher,
                            effective_environment.lockfile,
                        )
                        key = build_stage_reuse_key(
                            stage_id=stage_reference.stage_id,
                            stage=stage,
                            inputs=reuse_input_identities,
                            seed=run.seed,
                            env=effective_environment,
                            reproducibility=run.reproducibility,
                            metrics=metric_specs,
                            lockfile=resolved_lockfile,
                        )
                        resolved_path = (
                            f"experiments/{run.experiment_id}/runs/{run.variant_id}/"
                            f"{run.run_id}/stages/{stage_reference.stage_id}/resolved.yaml"
                        )
                        reused = reuse_stage(
                            root=root,
                            catalog=Catalog(root),
                            key=key,
                            stage=stage,
                            application=application,
                            inputs=resolved_inputs or {},
                            captured_inputs=captured_inputs,
                            input_paths=input_paths,
                            resolved_stage_path=resolved_path,
                            fetcher=fetcher,
                            policy=policy,
                            store=store,
                            destination=destination,
                            lockfile=resolved_lockfile,
                            download_source_closure=download_source_closure,
                            candidate=retry_candidates.get(stage_reference.stage_id),
                            verified_source=(
                                verified_previous
                                if stage_reference.stage_id in retry_candidates
                                else None
                            ),
                        )
                        if reused is not None:
                            if progress:
                                progress.stage(label, "Reused verified output")
                            journal.append(
                                "publishing_stage",
                                "verified stage reuse published",
                                recorded_at=datetime.now(UTC),
                                details={"stage_id": stage_reference.stage_id},
                            )
                            resolved_stage_ref, reused_result = reused
                            register_stage_artifacts(
                                store,
                                stage_reference.stage_id,
                                resolved_stage_ref.snapshot,
                                reused_result.artifacts,
                                captured_inputs,
                            )
                            record_completion(resolved_stage_ref, reused_result)
                            active_stage_id = None
                            continue
                    reader_files = tuple(
                        _FileIdentity(sha256=file.sha256, bytes=file.bytes)
                        for input_identity in reuse_input_identities
                        for file in input_identity.files
                    )
                    for identity in reader_files:
                        publication.hold(identity, store=store.store)
                    try:
                        process = execute_stage_process(
                            root,
                            run,
                            stage_reference,
                            stage,
                            attempt_id=attempt_id,
                            input_paths=input_paths,
                            input_identities=reuse_input_identities,
                            producer_inputs=producer_input_references,
                            result_streams={
                                source.stage_id: result_streams[source.stage_id]
                                for source in stage.inputs.values()
                                if isinstance(source, StageArtifactRef)
                                and source.stage_id in result_streams
                            },
                            fetcher=fetcher,
                            targets=publication.targets,
                            reader_store=store.store,
                            timeout_seconds=timeout_seconds,
                            plan_identity=plan_identity,
                            experiment_identity=experiment_identity,
                        )
                    except (StageExecutionError, StageProcessInterrupted) as exc:
                        if exc.invocation is None:
                            capture_logs(
                                stage_reference.stage_id, exc.stdout, exc.stderr
                            )
                        else:
                            record_invocation(
                                stage_reference.stage_id,
                                exc.invocation,
                                exc.stdout,
                                exc.stderr,
                            )
                        raise
                    invocation_ref = record_invocation(
                        stage_reference.stage_id,
                        process.invocation,
                        process.stdout,
                        process.stderr,
                    )
                    stage_completed = datetime.now(UTC)
                    resolved = resolve_stage(
                        stage,
                        application=application,
                        source=source,
                        env=resolve_env(
                            fetcher,
                            effective_environment,
                            process.python_env,
                            process.execution_context,
                        ),
                        process=process,
                        invocation=invocation_ref,
                        inputs=resolved_inputs,
                        download_source_closure=download_source_closure,
                        completed_at=stage_completed,
                    )
                    resolved_artifacts = process.artifacts
                    for metric_id in stage.metric_ids:
                        if is_recomputed_metric(metric_specs[metric_id]):
                            continue
                        measurement_path = (
                            root
                            / (
                                f"experiments/{run.experiment_id}/runs/"
                                f"{run.variant_id}/{run.run_id}"
                            )
                            / f"attempts/{attempt_id}/measurements"
                            / f"{stage_reference.stage_id}.{metric_id}.jsonl"
                        )
                        if (
                            measurement_path.is_file()
                            and measurement_path not in measurement_paths
                        ):
                            measurement_paths.append(measurement_path)
                            # Capture identities immediately after a successful worker.
                            # A later worker cannot redirect them by editing a file.
                            spec = metric_specs[metric_id]
                            if (
                                active_stage_id in producers
                                and isinstance(spec.signature, ArraySignature)
                                and spec.signature.specification is not None
                                and spec.signature.specification.kind != "project-lean"
                            ):
                                with measurement_path.open("rb") as lines:
                                    stream = tuple(
                                        RecordedMetric.model_validate_json(line)
                                        for line in lines
                                    )
                                refs = citations(stream, spec)
                                result_streams.setdefault(active_stage_id, {})[
                                    metric_id
                                ] = tuple(ref.digest for ref in refs)
                resolved_path = (
                    f"experiments/{run.experiment_id}/runs/{run.variant_id}/{run.run_id}"
                    f"/stages/{stage_reference.stage_id}/resolved.yaml"
                )
                resolved_raw = serialize_document(resolved)
                verify_captured_inputs(captured_inputs, input_paths)
                snapshot_paths: dict[str, Path] = {
                    reference.path: input_paths[input_name]
                    for input_name, reference in captured_inputs.items()
                }
                if resolved_retrievals is not None:
                    for input_name, retrieval in resolved_retrievals.items():
                        retrieval_path = retrieval.body.path
                        snapshot_paths[retrieval_path] = input_paths[input_name]
                artifact_publication_sources = (
                    process.publication_sources if process is not None else {}
                )
                for artifact in resolved_artifacts.values():
                    for reference in artifact_members(artifact).values():
                        snapshot_paths[reference.path] = (
                            artifact_publication_sources.get(
                                reference.path,
                                snapshot_paths.get(
                                    reference.path, root / reference.path
                                ),
                            )
                        )
                journal.append(
                    "publishing_stage",
                    "stage snapshot publication started",
                    recorded_at=datetime.now(UTC),
                    details={"stage_id": stage_reference.stage_id},
                )
                if progress:
                    progress.update("Saving snapshot")
                snapshot, published_files = store.capture(
                    {resolved_path: resolved_raw, **snapshot_paths},
                    path_custody="output",
                )
                register_stage_artifacts(
                    store,
                    stage_reference.stage_id,
                    snapshot,
                    resolved_artifacts,
                    captured_inputs,
                )
                published = {file.path: file for file in published_files}
                for path, source_path in snapshot_paths.items():
                    reference = resolve_snapshot_file_ref(snapshot, published[path])
                    if is_local_file(reference.stored_at):
                        source_path = local_artifact_store(reference.stored_at).resolve(
                            reference.stored_at
                        )
                    fetcher.remember_path(reference, source_path)
                resolved_stage_ref = StageResultRef(
                    stage_id=stage_reference.stage_id,
                    snapshot=snapshot,
                    resolved_spec=snapshot_file(resolved_path, resolved_raw),
                )
                record_completion(resolved_stage_ref, resolved)
                if isinstance(resolved, ComputationResult):
                    assert isinstance(stage, ComputationApplication)
                    metric_phase = True
                    run_after_stage_metrics(
                        root,
                        run,
                        stage_reference.stage_id,
                        stage,
                        resolved,
                        resolved_stage_ref,
                        producer_input_references,
                        experiment,
                        reuse_input_identities,
                        measurement_paths,
                        metric_verification_paths,
                        timeout_seconds,
                        attempt_id,
                        targets=publication.targets,
                        reader_store=store.store,
                    )
                    metric_phase = False
                active_stage_id = None

            journal.append(
                "closing_attempt",
                "all planned stages completed",
                recorded_at=datetime.now(UTC),
            )
            journal.append(
                "publishing_attempt_files",
                "attempt evidence publication started",
                recorded_at=datetime.now(UTC),
                details={},
            )
            journal.append(
                "terminal",
                "attempt succeeded",
                recorded_at=datetime.now(UTC),
            )
            if progress:
                progress.stage("Checking run evidence")
            attempt, attempt_reference = close_attempt("succeeded")
            if purpose == "benchmark_confirmation":
                return ConfirmationRunResult(
                    attempt=attempt,
                    attempt_reference=attempt_reference,
                    attempt_path=(
                        root / run_root / "attempts" / str(attempt_id) / "resolved.yaml"
                    ),
                    journal_path=journal.path,
                )
            resolved_run = terminal_record(attempt, attempt_reference)
            terminal_raw = serialize_document(resolved_run)
            verified_run = verify_run_result(
                resolved_run, policy=policy, fetcher=fetcher
            )
            result = publish_terminal(resolved_run, attempt, terminal_raw)
            result._run_id = verified_run.plan.run.run_id
            result._outputs = _RunOutputs(
                result.reference,
                root,
                trusted_source_repositories,
                tuple(
                    dict.fromkeys(
                        name
                        for completed in verified_run.resolved_stages.values()
                        for name in completed.artifacts
                    )
                ),
            )
            _index_completed_run(root, result.reference, verified_run)
            capture_completed_journal(root, result.reference, verified_run)
            if progress:
                progress.stage(
                    "Run verified",
                    "Cloud publication queued"
                    if publication.targets
                    else "Local artifacts saved",
                )
            return result
        except (Exception, KeyboardInterrupt) as exc:
            publication.note_result(False)
            failed_at = datetime.now(UTC)
            status: Literal["failed", "cancelled", "preempted"]
            if isinstance(exc, StageProcessInterrupted):
                status = exc.outcome
            elif isinstance(exc, KeyboardInterrupt):
                status = "cancelled"
            else:
                status = "failed"
            latest = journal.latest()
            if latest is not None and latest.state != "terminal":
                journal.append(
                    "terminal",
                    f"attempt {status}",
                    recorded_at=failed_at,
                    details={
                        "stage_id": active_stage_id,
                        "exception": type(exc).__name__,
                        "phase": "post_stage_metrics" if metric_phase else "execution",
                    },
                )
            code = (
                "cancelled"
                if status == "cancelled"
                else "preempted"
                if status == "preempted"
                else "preflight_failed"
                if isinstance(exc, RunError)
                and str(exc).startswith("plan preflight failed")
                else "verification_failed"
                if isinstance(exc, VerificationError)
                else "execution_failed"
                if isinstance(
                    exc,
                    (StageExecutionError, MetricExecutionError, HttpRetrievalError),
                )
                else "internal_error"
            )
            failed_attempt, failed_attempt_reference = close_attempt(
                status,
                AttemptFailure(
                    code=code,
                    stage_id=active_stage_id,
                    message=str(exc) or type(exc).__name__,
                    occurred_at=failed_at,
                ),
            )
            if purpose == "benchmark_confirmation":
                failed_attempt_path = (
                    root / run_root / "attempts" / str(attempt_id) / "resolved.yaml"
                )
                raise RunError(
                    f"benchmark confirmation attempt {attempt_id} failed; evidence "
                    f"written to {failed_attempt_path}",
                    confirmation=ConfirmationRunResult(
                        attempt=failed_attempt,
                        attempt_reference=failed_attempt_reference,
                        attempt_path=failed_attempt_path,
                        journal_path=journal.path,
                    ),
                ) from exc
            failed_run = terminal_record(failed_attempt, failed_attempt_reference)
            result = publish_terminal(
                failed_run, failed_attempt, serialize_document(failed_run)
            )
            raise RunError(
                f"attempt {attempt_id} failed; evidence written to {terminal_path}",
                result=result,
            ) from exc
        finally:
            if owns_signals:
                signal.signal(signal.SIGINT, previous_sigint)
                signal.signal(signal.SIGTERM, previous_sigterm)
