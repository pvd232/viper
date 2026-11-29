"""Construct resolved environments and stage documents after execution."""

from __future__ import annotations

from datetime import datetime

from .._source import RunFetcher, resolve_git_file
from .._verification.attempt import verify_stage_application
from ..artifacts import ResolvedArtifact
from ..http import ResolvedHttpRetrieval
from ..ids import InputName
from ..inputs import DownloadSourceClosureReceipt, ResolvedInputRef
from ..references import ResolvedFileRef, ResolvedGitFileRef, ResolvedStageInvocationRef
from ..reuse import ExecutedStageCompletion
from ..runtime import (
    EnvSpec,
    ExecutionContext,
    GCEEnvSpec,
    GCEHostContext,
    ResolvedGCEEnv,
    ResolvedLocalEnv,
    observe_execution,
    observe_python_env,
)
from ..stages import (
    ComputationApplicationUnion,
    ComputationResult,
    DownloadApplication,
    DownloadResult,
)
from ._stage import StageProcessResult
from .errors import RunError


def resolve_env(
    fetcher: RunFetcher,
    env: EnvSpec,
    process: StageProcessResult,
) -> ResolvedLocalEnv | ResolvedGCEEnv:
    """Resolve one requested env from child-observed runtime evidence."""
    if isinstance(env, GCEEnvSpec):
        host = process.execution_context.host
        if not isinstance(host, GCEHostContext):
            raise RunError("GCE execution omitted its observed GCE host")
        return ResolvedGCEEnv(
            provisioning=host.provisioning,
            machine_type=host.machine_type,
            compute=env.compute,
            lockfile=resolve_git_file(fetcher, env.lockfile),
            python_env=process.python_env,
        )
    return ResolvedLocalEnv(
        compute=env.compute,
        lockfile=resolve_git_file(fetcher, env.lockfile),
        python_env=process.python_env,
    )


def resolve_runner_env(
    fetcher: RunFetcher,
    env: EnvSpec,
) -> tuple[ResolvedLocalEnv | ResolvedGCEEnv, ExecutionContext]:
    """Resolve the env observed by a runner-owned stage."""
    python_env = observe_python_env()
    if python_env != env.python_env:
        raise RunError("runner Python env differs from the stage request")
    execution_context = observe_execution(env)
    if isinstance(env, GCEEnvSpec):
        host = execution_context.host
        if not isinstance(host, GCEHostContext):
            raise RunError("GCE download omitted its observed GCE host")
        resolved: ResolvedLocalEnv | ResolvedGCEEnv = ResolvedGCEEnv(
            provisioning=host.provisioning,
            machine_type=host.machine_type,
            compute=env.compute,
            lockfile=resolve_git_file(fetcher, env.lockfile),
            python_env=python_env,
        )
    else:
        resolved = ResolvedLocalEnv(
            compute=env.compute,
            lockfile=resolve_git_file(fetcher, env.lockfile),
            python_env=python_env,
        )
    return resolved, execution_context


def resolve_stage(
    stage: ComputationApplicationUnion,
    *,
    application: ResolvedFileRef,
    source: ResolvedGitFileRef,
    env: ResolvedLocalEnv | ResolvedGCEEnv,
    process: StageProcessResult,
    invocation: ResolvedStageInvocationRef,
    inputs: dict[InputName, ResolvedInputRef],
    completed_at: datetime,
    download_source_closure: DownloadSourceClosureReceipt | None = None,
) -> ComputationResult:
    """Record a completed computation with its observed execution evidence."""
    result = ComputationResult(
        kind=stage.kind,
        application=application,
        completion=ExecutedStageCompletion(
            source=source,
            env=env,
            execution_context=process.execution_context,
            startup=process.startup,
            invocation=invocation,
            command=process.command,
        ),
        artifacts=process.artifacts,
        inputs=inputs,
        completed_at=completed_at,
        download_source_closure=download_source_closure,
    )

    verify_stage_application(result, stage, application)
    return result


def resolve_download_stage(
    stage: DownloadApplication,
    *,
    application: ResolvedFileRef,
    env: ResolvedLocalEnv | ResolvedGCEEnv,
    execution_context: ExecutionContext,
    artifacts: dict[str, ResolvedArtifact],
    retrievals: dict[InputName, ResolvedHttpRetrieval],
    completed_at: datetime,
) -> DownloadResult:
    """Construct one runner-owned resolved download record."""
    result = DownloadResult(
        application=application,
        env=env,
        execution_context=execution_context,
        artifacts=artifacts,
        retrievals=retrievals,
        completed_at=completed_at,
    )
    verify_stage_application(result, stage, application)
    return result
