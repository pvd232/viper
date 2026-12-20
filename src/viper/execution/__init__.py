"""Execute frozen runs, retries, and benchmark confirmations."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from ..authoring import RunPlanDraft, freeze_run_plan, freeze_stage_plan
from ..repository import resolve_execution_path, resolve_root
from ..storage import workflow
from ._attempt import execute_attempt as _run
from ._batch import run_many as _run_many
from ._benchmark import benchmark as _benchmark
from ._export import export as export
from ._recovery import finalize as finalize
from ._restore import restore
from .results import (
    BenchmarkExecutionResult,
    ExperimentExecutionResult,
    RunExecutionResult,
)


def run(
    plan: RunPlanDraft | Path,
    *,
    root: Path | None = None,
    timeout_seconds: float | None = None,
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> RunExecutionResult:
    """Execute a Python draft or a saved run specification.

    Infer the workspace from a saved plan path, or the current directory for
    a draft. A supplied root interprets relative paths within that workspace.
    The result's path points to the terminal run record. Read the declared
    estimator through output or select another artifact by name in outputs.
    Execution and verification errors raise exceptions. timeout_seconds bounds
    each stage or metric worker invocation.
    trusted_source_repositories approves additional repositories whose artifact
    loaders must run while verifying prior-run inputs.
    """
    if isinstance(plan, Path):
        root, plan = resolve_execution_path(plan, root)
    else:
        root = resolve_root(root)
    with workflow(root) as publication:
        reference = None
        if not isinstance(plan, Path):
            frozen = freeze_run_plan(
                plan, root=root, trusted_source_repositories=trusted_source_repositories
            )
            reference = frozen.reference
            plan = root / reference.stored_at.path
        return _run(
            root,
            plan,
            plan=reference,
            _session=publication,
            timeout_seconds=timeout_seconds,
            trusted_source_repositories=trusted_source_repositories,
        )


def stage(
    stage_spec_path: Path,
    *,
    root: Path | None = None,
    timeout_seconds: float | None = None,
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> RunExecutionResult:
    """Execute a saved stage as a complete single-stage run.

    If the stage belongs to a larger plan, derive a new complete run.
    Use authoring.freeze_stage_plan() to bind missing inputs or select an
    output before execution.
    """
    root, path = resolve_execution_path(stage_spec_path, root)
    with workflow(root) as publication:
        frozen = freeze_stage_plan(
            path,
            root=root,
            trusted_source_repositories=trusted_source_repositories,
        )
        return _run(
            root,
            root / frozen.reference.stored_at.path,
            plan=frozen.reference,
            _session=publication,
            timeout_seconds=timeout_seconds,
            trusted_source_repositories=trusted_source_repositories,
        )


def retry(
    run_spec_path: Path,
    *,
    root: Path | None = None,
    timeout_seconds: float | None = None,
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> RunExecutionResult:
    """Append an attempt to the same frozen plan and verify its result.

    Earlier attempts remain available. Source or config changes require a new
    plan. The return value, worker timeout, and explicit source trust follow
    run().
    """
    root, path = resolve_execution_path(run_spec_path, root)
    return _run(
        root,
        path,
        retry=True,
        timeout_seconds=timeout_seconds,
        trusted_source_repositories=trusted_source_repositories,
    )


def benchmark(
    resolved_run_path: Path,
    *,
    root: Path | None = None,
    timeout_seconds: float | None = None,
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> BenchmarkExecutionResult:
    """Execute an independent confirmation and compare it with a completed run.

    Return the saved comparison through record, reference, path, and status.
    A failed comparison returns status="failed". Execution or verification
    errors raise exceptions. VIPER uses the benchmark in the frozen plan and
    discovers the workspace from the saved run path unless you supply root.
    """
    root, path = resolve_execution_path(resolved_run_path, root, operation="write")
    return _benchmark(
        root,
        path,
        timeout_seconds=timeout_seconds,
        trusted_source_repositories=trusted_source_repositories,
    )


def run_many(
    run_spec_paths: Sequence[Path | RunPlanDraft],
    *,
    root: Path | None = None,
    max_concurrency: int = 1,
    timeout_seconds: float | None = None,
    stop_on_failure: bool = False,
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> ExperimentExecutionResult:
    """Execute drafts or frozen plans and return outcomes in input order.

    Drafts are frozen before scheduling and retain their immutable store
    references. Paths select registered frozen plans or committed plan files.

    The returned batch lists one entry per plan in runs. max_concurrency limits
    active runs. With stop_on_failure, unscheduled runs are marked as skipped.
    Already-started runs finish. Expected execution failures are captured in
    each entry's failure field. Invalid plan files raise before execution.
    """
    paths = [item for item in run_spec_paths if isinstance(item, Path)]
    workspace = (
        resolve_execution_path(paths[0])[0]
        if root is None and paths
        else resolve_root(root)
    )
    selected: list[Path | RunPlanDraft] = []
    for item in run_spec_paths:
        if isinstance(item, Path):
            item_root, item_path = resolve_execution_path(item, root)
            if item_root != workspace:
                raise ValueError("batch plans must belong to one workspace")
            selected.append(item_path)
        else:
            selected.append(item)
    return _run_many(
        workspace,
        tuple(selected),
        max_concurrency=max_concurrency,
        timeout_seconds=timeout_seconds,
        stop_on_failure=stop_on_failure,
        trusted_source_repositories=trusted_source_repositories,
    )


__all__ = [
    "benchmark",
    "export",
    "finalize",
    "retry",
    "restore",
    "run",
    "run_many",
    "stage",
]
