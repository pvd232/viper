"""Execute frozen runs, retries, and benchmark confirmations."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import overload

import viper._subprocess as subprocess

from .._graph import enroll_run
from .._schema import SHA256, ArtifactName, RelPath
from ..artifacts import ArtifactObject, StageArtifactRef
from ..authoring import RunPlanDraft, freeze_run_plan
from ..cloud import ViperCloud
from ..ids import StageId
from ..references import (
    GcsFileRef,
    HuggingFaceFileRef,
    ResolvedBenchmarkResultRef,
    ResolvedFileRef,
    RunResultRef,
    StageResultRef,
)
from ..repository import resolve_root
from ..storage import (
    RunPromotionPolicy,
    TransferLimits,
    ViperCloudDestination,
    workflow,
)
from ._batch import run_many as _run_many
from ._benchmark import benchmark as _benchmark
from ._export import export_run as _export_run
from ._export import verify_run_bundle as _verify_run_bundle
from ._materialization import artifact_path as _artifact_path
from ._materialization import artifact_reference as _artifact_reference
from ._materialization import bind_artifact
from ._promotion import promote_run_to_cloud as _promote_run_to_cloud
from ._restore import resolve_run_reference, restore
from ._run import retry as _retry
from ._run import run as _run
from .errors import RunPromotionError
from .results import (
    BenchmarkExecutionResult,
    EnrolledRun,
    ExperimentExecutionResult,
    RunExecutionResult,
    RunExportResult,
)


@overload
def promote_run_to_cloud(
    repository_root: Path,
    source: Path | RunResultRef,
    destination: ViperCloudDestination,
) -> RunResultRef: ...


@overload
def promote_run_to_cloud(
    repository_root: Path,
    source: Path | RunResultRef | tuple[RunResultRef, ...],
    destination: ViperCloudDestination,
    *,
    policy: RunPromotionPolicy,
    limits: TransferLimits,
    required_files: Mapping[str, ResolvedFileRef] | None = None,
    supporting_roots: tuple[
        RunResultRef | ResolvedBenchmarkResultRef | StageResultRef | ResolvedFileRef,
        ...,
    ] = (),
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> tuple[RunResultRef, ...]: ...


def promote_run_to_cloud(
    repository_root: Path,
    source: Path | RunResultRef | tuple[RunResultRef, ...],
    destination: ViperCloudDestination,
    *,
    policy: RunPromotionPolicy | None = None,
    limits: TransferLimits | None = None,
    required_files: Mapping[str, ResolvedFileRef] | None = None,
    supporting_roots: tuple[
        RunResultRef | ResolvedBenchmarkResultRef | StageResultRef | ResolvedFileRef,
        ...,
    ] = (),
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> RunResultRef | tuple[RunResultRef, ...]:
    """Publish exact saved run bytes and return their additional cloud references.

    The three-argument call publishes one local run through workspace settings.
    policy selects additional hosts; limits bounds the separate copy process.
    That form accepts several roots, checks required_files, and returns references
    in host order and then source-root order. Original publications and workspace
    settings remain unchanged. supporting_roots includes separately recorded source
    builds, benchmarks and files. Portable receipts, progress and verification
    records are saved under .viper/promotion. Import the receipt before retrieving
    unchanged original dependencies on a new machine.
    """
    root = repository_root.resolve(strict=True)
    if policy is None:
        if (
            isinstance(source, tuple)
            or limits is not None
            or required_files is not None
            or supporting_roots
        ):
            raise ValueError(
                "multiple roots and copy limits require a promotion policy"
            )
        return _promote_run_to_cloud(root, source, destination)
    if limits is None:
        raise ValueError("additional graph publications require transfer limits")
    roots = (
        source if isinstance(source, tuple) else (resolve_run_reference(root, source),)
    )
    request = {
        "repository_root": str(root),
        "inventory": {
            "roots": [reference.model_dump(mode="json") for reference in roots],
            "supporting_roots": [
                reference.model_dump(mode="json") for reference in supporting_roots
            ],
            "required_files": {
                role: reference.model_dump(mode="json")
                for role, reference in (required_files or {}).items()
            },
        },
        "policy": policy.model_dump(mode="json"),
        "destination": destination.model_dump(mode="json"),
        "limits": limits.model_dump(mode="json"),
        "trusted_source_repositories": sorted(trusted_source_repositories),
    }
    package_root = str(Path(__file__).resolve().parents[2])
    environment = dict(os.environ, HF_HUB_DISABLE_XET="1", HF_HUB_DISABLE_TELEMETRY="1")
    environment["PYTHONPATH"] = os.pathsep.join(
        filter(None, (package_root, environment.get("PYTHONPATH")))
    )
    completed = subprocess.run(
        (sys.executable, "-B", "-m", "viper.execution._promotion_worker"),
        cwd=root,
        env=environment,
        input=json.dumps(request),
        text=True,
        capture_output=True,
        check=False,
    )
    try:
        completed.check_returncode()
    except subprocess.CalledProcessError as error:
        raise RunPromotionError(
            f"additional publication worker failed: {completed.stderr.strip() or error}"
        ) from error
    try:
        response = json.loads(completed.stdout.splitlines()[-1])
        published = []
        if len(response["publications"]) != len(policy.hosts):
            raise ValueError("publication host count changed")
        for host, result in zip(policy.hosts, response["publications"], strict=True):
            if result["host"] != host.model_dump(mode="json"):
                raise ValueError("publication host changed")
            if result["source_roots"] != request["inventory"]["roots"]:
                raise ValueError("publication roots changed")
            if not result["passed"] or len(result["destination_roots"]) != len(roots):
                raise ValueError("publication is incomplete")
            for source_root, item in zip(
                roots, result["destination_roots"], strict=True
            ):
                copied = RunResultRef.model_validate(item)
                location = copied.stored_at
                if (
                    (copied.sha256, copied.bytes, location.path)
                    != (
                        source_root.sha256,
                        source_root.bytes,
                        source_root.stored_at.path,
                    )
                    or not isinstance(location, (GcsFileRef, HuggingFaceFileRef))
                    or ViperCloud._repository_for(location) != host
                    or (
                        isinstance(location, GcsFileRef)
                        and (
                            location.owner != destination.owner
                            or location.workspace != destination.workspace
                        )
                    )
                ):
                    raise ValueError("publication changed the selected root")
                published.append(copied)
        return tuple(published)
    except (ValueError, KeyError, IndexError, TypeError) as error:
        raise RunPromotionError("publication result is invalid") from error


def export_run(
    repository_root: Path,
    resolved_run_path: Path,
    output: Path,
    *,
    trusted_source_repositories: frozenset[str],
) -> RunExportResult:
    """Write a complete verified-run evidence graph to a portable directory."""
    return _export_run(
        repository_root,
        resolved_run_path,
        output,
        trusted_source_repositories=trusted_source_repositories,
    )


def verify_run_bundle(
    bundle_path: Path,
    *,
    trusted_source_repositories: frozenset[str],
    expected_manifest_sha256: SHA256 | None = None,
) -> RunExportResult:
    """Verify an exported run bundle using its enclosed files."""
    return _verify_run_bundle(
        bundle_path,
        trusted_source_repositories=trusted_source_repositories,
        expected_manifest_sha256=expected_manifest_sha256,
    )


def enroll(
    reference: RunResultRef,
    *,
    repository_root: Path | None = None,
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> EnrolledRun:
    """Enroll a saved run and return its publication operation and source snapshots."""
    root = resolve_root(repository_root)
    with workflow(root) as publication:
        sources = enroll_run(
            root, reference, trusted_source_repositories=trusted_source_repositories
        )
        return EnrolledRun(publication.operation_path, sources)


def artifact(
    reference: RunResultRef,
    stage_id: StageId,
    artifact_name: ArtifactName,
    *,
    repository_root: Path | None = None,
    benchmark_result: ResolvedBenchmarkResultRef | None = None,
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> ArtifactObject:
    """Select a saved file or bundle for managed read-only access."""
    return bind_artifact(
        repository_root,
        reference,
        StageArtifactRef(stage_id=stage_id, artifact_name=artifact_name),
        benchmark_result=benchmark_result,
        trusted_source_repositories=trusted_source_repositories,
    )


def artifact_object(
    repository_root: Path | None,
    reference: RunResultRef,
    selection: StageArtifactRef,
    *,
    benchmark_result: ResolvedBenchmarkResultRef | None = None,
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> ArtifactObject:
    """Preserve the 0.4.0 accessor; use artifact for new callers."""
    return artifact(
        reference,
        selection.stage_id,
        selection.artifact_name,
        repository_root=repository_root,
        benchmark_result=benchmark_result,
        trusted_source_repositories=trusted_source_repositories,
    )


def artifact_reference(
    repository_root: Path | None,
    reference: RunResultRef,
    selection: StageArtifactRef,
    *,
    member: RelPath | None = None,
    benchmark_result: ResolvedBenchmarkResultRef | None = None,
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> ResolvedFileRef:
    """Select the immutable file reference before accessing its payload."""
    return _artifact_reference(
        repository_root,
        reference,
        selection,
        member=member,
        benchmark_result=benchmark_result,
        trusted_source_repositories=trusted_source_repositories,
    )


def artifact_path(
    repository_root: Path | None,
    reference: RunResultRef,
    selection: StageArtifactRef,
    *,
    member: RelPath | None = None,
    benchmark_result: ResolvedBenchmarkResultRef | None = None,
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> Path:
    """Find a verified artifact or exact bundle member through Viper storage."""
    return _artifact_path(
        repository_root,
        reference,
        selection,
        member=member,
        benchmark_result=benchmark_result,
        trusted_source_repositories=trusted_source_repositories,
    )


def run(
    plan: RunPlanDraft | Path,
    *,
    repository_root: Path | None = None,
    timeout_seconds: float | None = None,
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> RunExecutionResult:
    """Execute a Python draft or a saved run specification.

    Discover the workspace from the current directory unless a root is supplied.
    A draft is frozen before execution; a Path selects an existing RunPlan.
    Return a verified RunExecutionResult with direct status and path attributes.
    Execution and verification failures raise and leave attempt evidence for
    inspection. timeout_seconds bounds each stage or metric worker invocation.
    trusted_source_repositories approves additional repositories whose artifact
    loaders must run while verifying prior-run inputs.
    """
    repository_root = resolve_root(repository_root)
    with workflow(repository_root) as publication:
        if isinstance(plan, Path):
            return _run(
                repository_root,
                plan,
                _session=publication,
                timeout_seconds=timeout_seconds,
                trusted_source_repositories=trusted_source_repositories,
            )
        frozen = freeze_run_plan(
            repository_root,
            plan,
            trusted_source_repositories=trusted_source_repositories,
        )
        run_path = repository_root.resolve() / frozen.reference.stored_at.path
        return _run(
            repository_root,
            run_path,
            plan=frozen.reference,
            _session=publication,
            timeout_seconds=timeout_seconds,
            trusted_source_repositories=trusted_source_repositories,
        )


def retry(
    repository_root: Path,
    run_spec_path: Path,
    *,
    timeout_seconds: float | None = None,
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> RunExecutionResult:
    """Append an attempt to the same frozen plan and verify its result.

    Earlier attempts remain available. Source or config changes require a new
    plan. The return value, worker timeout, and explicit source trust follow
    run().
    """
    return _retry(
        repository_root,
        run_spec_path,
        timeout_seconds=timeout_seconds,
        trusted_source_repositories=trusted_source_repositories,
    )


def benchmark(
    repository_root: Path,
    resolved_run_path: Path,
    benchmark_spec_path: Path,
    *,
    timeout_seconds: float | None = None,
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> BenchmarkExecutionResult:
    """Execute an independent confirmation and compare it with a completed run.

    Return the saved comparison through record, reference, path, and status.
    A failed comparison returns status="failed"; an execution or verification
    error raises an exception. The benchmark specification must match the plan.
    """
    return _benchmark(
        repository_root,
        resolved_run_path,
        benchmark_spec_path,
        timeout_seconds=timeout_seconds,
        trusted_source_repositories=trusted_source_repositories,
    )


def run_many(
    repository_root: Path,
    run_spec_paths: tuple[Path | RunPlanDraft, ...],
    *,
    max_concurrency: int = 1,
    timeout_seconds: float | None = None,
    stop_on_failure: bool = False,
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> ExperimentExecutionResult:
    """Execute drafts or Git-committed plans and return outcomes in input order.

    Drafts are frozen before scheduling and retain their immutable store
    references. Paths select plan files committed to the workspace repository.

    Load all plans before scheduling. max_concurrency limits active runs;
    stop_on_failure leaves unscheduled runs marked as skipped after a failure.
    Already-started runs finish. Expected execution failures are captured in
    each entry's failure field. Invalid plan files raise before execution.
    """
    return _run_many(
        repository_root,
        run_spec_paths,
        max_concurrency=max_concurrency,
        timeout_seconds=timeout_seconds,
        stop_on_failure=stop_on_failure,
        trusted_source_repositories=trusted_source_repositories,
    )


__all__ = [
    "artifact",
    "artifact_object",
    "artifact_path",
    "artifact_reference",
    "benchmark",
    "enroll",
    "export_run",
    "promote_run_to_cloud",
    "resolve_run_reference",
    "retry",
    "restore",
    "run",
    "run_many",
    "verify_run_bundle",
]
