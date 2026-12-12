"""Restore selected immutable artifacts into a local workspace."""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from .._cloud import LocalSource
from .._schema import RelPath, repo_file_paths_overlap
from .._source import RunFetcher
from .._storage_registry import StorageRegistryError
from .._terminal import (
    local_terminal_fetcher,
    read_local_run_terminal,
    read_verified_bytes,
    resolve_run_reference,
)
from .._verification.attempt import verify_stage_application
from ..artifact_values import FileObservation, artifact_members
from ..evidence import StorageFetcher, VerificationError
from ..references import (
    ResolvedFileRef,
    resolve_snapshot_file_ref,
)
from ..repository import PathError, resolve_execution_path, resolve_path
from ..restoration import (
    ArtifactRestoreSelector,
    RestoredArtifact,
    RestoredFile,
    RestoreResult,
    RestoreRunReference,
)
from ..runs import RunAttempt, RunPlan, RunResult
from ..serialization import (
    load_stage_document,
    load_stage_result_document,
    parse_yaml_bytes,
    synchronized_writer,
)
from ..storage import storage_root
from .errors import RestoreError


class _PlannedFile(BaseModel):
    """Hold one verified source reference and its final destination."""

    model_config = ConfigDict(arbitrary_types_allowed=True, frozen=True)

    selector: ArtifactRestoreSelector
    reference: ResolvedFileRef
    destination: Path


class _IndexedFile(BaseModel):
    """Pair a stored file reference with the output path where it belongs."""

    model_config = ConfigDict(arbitrary_types_allowed=True, frozen=True)

    reference: ResolvedFileRef
    declared_path: RelPath


def _successful_attempt(
    run: RunResult,
    fetcher: StorageFetcher,
) -> RunAttempt:
    """Load the successful attempt named by a terminal run."""
    if run.status != "succeeded" or run.successful_attempt_id is None:
        raise RestoreError("restore requires a succeeded run")
    for reference in run.attempts:
        raw = read_verified_bytes(fetcher, reference)
        attempt = RunAttempt.model_validate(parse_yaml_bytes(raw))
        if attempt.attempt_id == run.successful_attempt_id:
            if attempt.status != "succeeded":
                raise RestoreError("selected restore attempt did not succeed")
            return attempt
    raise RestoreError("successful attempt is absent from the terminal run")


def _stage_artifacts(
    attempt: RunAttempt,
    run: RunResult,
    fetcher: StorageFetcher,
) -> dict[ArtifactRestoreSelector, tuple[_IndexedFile, ...]]:
    """List the saved output files of each completed stage by artifact name."""
    indexed: dict[ArtifactRestoreSelector, tuple[_IndexedFile, ...]] = {}
    plan = RunPlan.model_validate(
        parse_yaml_bytes(read_verified_bytes(fetcher, run.spec))
    )
    applications = {
        item.stage_id: item.resolve(run.spec.stored_at) for item in plan.stages
    }
    for stage in attempt.resolved_stages:
        stage_reference = resolve_snapshot_file_ref(stage.snapshot, stage.resolved_spec)
        stage_raw = read_verified_bytes(fetcher, stage_reference)
        resolved = load_stage_result_document(parse_yaml_bytes(stage_raw))
        application = applications[stage.stage_id]
        spec = load_stage_document(
            parse_yaml_bytes(read_verified_bytes(fetcher, application))
        )
        verify_stage_application(resolved, spec, application)
        for name, artifact in resolved.artifacts.items():
            selector = ArtifactRestoreSelector(
                stage_id=stage.stage_id,
                artifact_name=name,
            )
            files = (
                (
                    artifact.relative_path
                    if name is None
                    else f"{artifact.relative_path}/{name}",
                    file,
                )
                for name, file in artifact_members(artifact).items()
            )
            indexed[selector] = tuple(
                _IndexedFile(
                    reference=resolve_snapshot_file_ref(stage.snapshot, file),
                    declared_path=declared_path,
                )
                for declared_path, file in files
            )
    return indexed


def _destination(
    *,
    root: Path,
    reference: ResolvedFileRef,
    declared_path: RelPath,
    selector_count: int,
    bundle: bool,
    output: Path | None,
) -> Path:
    """Resolve one selected file to its final root-confined destination."""
    if output is None:
        candidate = root / reference.stored_at.path
    elif selector_count == 1 and not bundle:
        candidate = output if output.is_absolute() else root / output
    else:
        base = output if output.is_absolute() else root / output
        candidate = base / declared_path
    try:
        relative = candidate.resolve().relative_to(root).as_posix()
        return resolve_path(root, relative, operation="write")
    except (OSError, ValueError, PathError) as error:
        raise RestoreError(
            "restore destination is outside the workspace root"
        ) from error


def _plan_files(
    *,
    root: Path,
    indexed: dict[ArtifactRestoreSelector, tuple[_IndexedFile, ...]],
    selectors: tuple[ArtifactRestoreSelector, ...],
    output: Path | None,
) -> tuple[_PlannedFile, ...]:
    """Resolve selections and reject conflicting destinations before retrieval."""
    selected = selectors or tuple(
        sorted(indexed, key=lambda item: (item.stage_id, item.artifact_name))
    )
    if len(set(selected)) != len(selected):
        raise RestoreError("artifact selectors must be unique")
    missing = tuple(selector for selector in selected if selector not in indexed)
    if missing:
        raise RestoreError("selected artifact is absent from the successful attempt")
    planned: list[_PlannedFile] = []
    for selector in selected:
        indexed_files = indexed[selector]
        bundle = len(indexed_files) > 1
        for indexed_file in indexed_files:
            planned.append(
                _PlannedFile(
                    selector=selector,
                    reference=indexed_file.reference,
                    destination=_destination(
                        root=root,
                        reference=indexed_file.reference,
                        declared_path=indexed_file.declared_path,
                        selector_count=len(selected),
                        bundle=bundle,
                        output=output,
                    ),
                )
            )
    relative_paths = tuple(
        item.destination.relative_to(root).as_posix() for item in planned
    )
    for index, path in enumerate(relative_paths):
        if any(
            repo_file_paths_overlap(path, prior) for prior in relative_paths[:index]
        ):
            raise RestoreError("restore destinations overlap")
    return tuple(planned)


def _check_destination(fetcher: RunFetcher, item: _PlannedFile) -> FileObservation:
    """Check an existing destination using this request's verified observations."""
    try:
        return fetcher.observe_path(item.reference, item.destination)
    except (OSError, VerificationError) as error:
        raise RestoreError("restore destination contains different bytes") from error


def _restore_files(
    fetcher: RunFetcher,
    planned: tuple[_PlannedFile, ...],
) -> dict[ArtifactRestoreSelector, list[RestoredFile]]:
    """Preflight all files, then stream independent copies into visible destinations."""
    for item in planned:
        try:
            fetcher.path(item.reference)
        except VerificationError as error:
            raise RestoreError(
                "restore source differs from its recorded identity"
            ) from error
        except Exception as error:
            raise RestoreError("restore source is unavailable") from error
        if item.destination.exists():
            _check_destination(fetcher, item)

    registry = fetcher.store.registry
    restored: dict[ArtifactRestoreSelector, list[RestoredFile]] = {}
    for item in planned:
        status: Literal["restored", "already_present"] = "already_present"
        created: tuple[int, int] | None = None
        if item.destination.exists():
            observed = _check_destination(fetcher, item)
        else:
            try:
                with synchronized_writer(item.destination) as destination:
                    with fetcher.open(item.reference) as source:
                        shutil.copyfileobj(source, destination, length=1024 * 1024)
                    destination.flush()
                    observed = LocalSource.observation(os.fstat(destination.fileno()))
                    created = observed[:2]
            except FileExistsError as error:
                raise RestoreError(
                    "restore destination contains different bytes"
                ) from error
            except (ValueError, VerificationError) as error:
                raise RestoreError(
                    "restore source differs from its recorded identity"
                ) from error
            if LocalSource.observation(item.destination.stat())[:2] != created:
                observed = _check_destination(fetcher, item)
            status = "restored"
        relative = item.destination.relative_to(fetcher.repository_root).as_posix()
        binding = registry.binding(item.reference, relative)
        custody = "external"
        if binding is not None:
            if created != observed[:2] and binding.observed_stat[:2] == observed[:2]:
                custody = binding.custody
            elif not registry.retire_materialization(binding):
                raise RestoreError("restore destination registration changed")
        try:
            registry.record_materialization(
                item.reference, item.destination, custody=custody, observation=observed
            )
        except StorageRegistryError as error:
            raise RestoreError("restore destination registration changed") from error
        restored.setdefault(item.selector, []).append(
            RestoredFile(path=item.destination, status=status)
        )
    return restored


def restore(
    run_reference: RestoreRunReference,
    *,
    root: Path | None = None,
    artifacts: tuple[ArtifactRestoreSelector, ...] = (),
    output: Path | None = None,
) -> RestoreResult:
    """Restore selected verified artifacts from one successful immutable run."""
    if root is None and isinstance(run_reference, Path):
        root, run_reference = resolve_execution_path(
            run_reference, require_git=False, operation="write"
        )
    else:
        root = storage_root(root)
    with local_terminal_fetcher(root) as fetcher:
        if isinstance(run_reference, Path):
            reference, run = read_local_run_terminal(
                root, run_reference, fetcher=fetcher
            )
        else:
            reference = resolve_run_reference(run_reference, root=root)
            run = RunResult.model_validate(
                parse_yaml_bytes(read_verified_bytes(fetcher, reference))
            )
        attempt = _successful_attempt(run, fetcher)
        indexed = _stage_artifacts(attempt, run, fetcher)
        planned = _plan_files(
            root=root,
            indexed=indexed,
            selectors=artifacts,
            output=output,
        )
        files = _restore_files(fetcher, planned)
        return RestoreResult(
            run=reference,
            artifacts=tuple(
                RestoredArtifact(selector=selector, files=tuple(files[selector]))
                for selector in (
                    artifacts
                    or tuple(
                        sorted(
                            files, key=lambda item: (item.stage_id, item.artifact_name)
                        )
                    )
                )
            ),
        )
