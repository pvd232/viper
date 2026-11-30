from __future__ import annotations

import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from pathlib import Path
from typing import Literal, TypeVar

from pydantic import BaseModel, ConfigDict
from yaml import YAMLError

from .._schema import RelPath, repo_file_paths_overlap
from .._source import RunFetcher
from .._storage_registry import StorageRegistryError
from .._verification.attempt import verify_stage_application
from .._verification.paths import run_root
from .._verification.storage import read_resolved_file
from ..artifact_values import artifact_members
from ..benchmark import BenchmarkResult
from ..cloud import ViperCloud
from ..evidence import StorageFetcher, VerificationError
from ..references import (
    GcsFileRef,
    GcsStageResultSnapshotRef,
    HuggingFaceFileRef,
    LocalFileRef,
    ResolvedBenchmarkResultRef,
    ResolvedFileRef,
    RunResultRef,
    resolve_snapshot_file_ref,
    snapshot_for,
    snapshot_location,
)
from ..repository import PathError, RootError, read_source, resolve_path
from ..restoration import (
    ArtifactRestoreSelector,
    RestoredArtifact,
    RestoredFile,
    RestoreResult,
    RestoreRunReference,
    validate_viper_cloud_run_uri,
)
from ..runs import RunAttempt, RunPlan, RunResult
from ..serialization import (
    load_stage_document,
    load_stage_result_document,
    parse_yaml_bytes,
    serialize_document,
)
from ..storage import (
    ArtifactStore,
    LocalStoreError,
    content_revision,
    load_storage_settings,
    snapshot_file,
)
from ._publication import terminal_reference_path
from .errors import RestoreError


class _PlannedFile(BaseModel):
    """Hold one verified source reference and its final destination."""

    model_config = ConfigDict(arbitrary_types_allowed=True, frozen=True)

    selector: ArtifactRestoreSelector
    reference: ResolvedFileRef
    destination: Path


class _IndexedFile(BaseModel):
    """Join immutable stored bytes to their declared artifact path."""

    model_config = ConfigDict(arbitrary_types_allowed=True, frozen=True)

    reference: ResolvedFileRef
    declared_path: RelPath


_TerminalReference = TypeVar(
    "_TerminalReference", RunResultRef, ResolvedBenchmarkResultRef
)


def _verified_bytes(fetcher: StorageFetcher, reference: ResolvedFileRef) -> bytes:
    """Retrieve one file and require its recorded byte identity."""
    try:
        return read_resolved_file(reference, fetcher=fetcher)
    except VerificationError as error:
        raise RestoreError(
            "restore source differs from its recorded identity"
        ) from error
    except Exception as error:
        raise RestoreError("restore source is unavailable") from error


def _terminal_path(root: Path, path: Path) -> Path:
    """Select the original symlink-free terminal path."""
    candidate = path if path.is_absolute() else root / path
    return resolve_path(root, candidate.relative_to(root).as_posix(), operation="write")


def _terminal_reference(
    root: Path,
    terminal: Path,
    raw: bytes,
    reference_type: type[_TerminalReference],
    fetcher: RunFetcher,
) -> _TerminalReference:
    """Recover an original registered single-file terminal publication."""
    relative = terminal.relative_to(root).as_posix()
    member = snapshot_file(relative, raw)
    sidecar_path = terminal_reference_path(terminal)
    sidecar = resolve_path(
        root, sidecar_path.relative_to(root).as_posix(), operation="write"
    )
    if sidecar.exists():
        reference = reference_type.model_validate(
            parse_yaml_bytes(sidecar.read_bytes())
        )
        if not isinstance(reference.stored_at, (GcsFileRef, HuggingFaceFileRef)):
            raise RestoreError(
                "stored terminal reference differs from terminal identity"
            )
    else:
        reference = reference_type(
            sha256=member.sha256,
            bytes=member.bytes,
            stored_at=LocalFileRef(
                workspace=root,
                store=fetcher.store.store,
                commit=content_revision((member,)),
                path=relative,
            ),
        )
    if (reference.stored_at.path, reference.bytes, reference.sha256) != (
        relative,
        member.bytes,
        member.sha256,
    ):
        raise RestoreError("stored terminal reference differs from terminal identity")
    location = reference.stored_at
    if not isinstance(location, (GcsFileRef, HuggingFaceFileRef, LocalFileRef)):
        raise RestoreError("stored terminal reference differs from terminal identity")
    source = snapshot_for(location)
    record = fetcher.store.registry.snapshot(source)
    if record is None or record.inventory.source_files != (member,):
        raise RestoreError("terminal reference has no exact registered inventory")
    if read_resolved_file(reference, fetcher=fetcher) != raw:
        raise RestoreError("stored terminal reference differs from terminal identity")
    return reference


def _terminal_bytes(
    root: Path,
    terminal: Path,
    model: type[_TerminalReference],
    reader: RunFetcher,
) -> tuple[_TerminalReference, bytes]:
    """Prefer a saved terminal and discover its original reference on absence."""
    if terminal.is_file():
        raw = terminal.read_bytes()
        return _terminal_reference(root, terminal, raw, model, reader), raw
    if terminal.exists():
        raise RestoreError("terminal path must name a file")
    relative = terminal.relative_to(root).as_posix()
    try:
        reference = reader.store.discover_terminal(relative, model)
    except VerificationError as error:
        raise RestoreError(str(error)) from error
    if reference is None:
        raise RestoreError("terminal result is unavailable")
    return reference, _verified_bytes(reader, reference)


def _terminal_plan(run: RunResult, fetcher: RunFetcher) -> RunPlan:
    """Read the pinned plan and check its canonical address."""
    plan = RunPlan.model_validate(parse_yaml_bytes(_verified_bytes(fetcher, run.spec)))
    if run.spec.stored_at.path != f"{run_root(plan)}/spec.yaml":
        raise RestoreError("terminal run plan path is not canonical")
    return plan


def _local_terminal_fetcher(root: Path) -> RunFetcher:
    """Read terminal evidence through the current workspace's registered store."""
    try:
        repository = str(read_source(root).repository)
    except (OSError, RootError):
        repository = ""
    return RunFetcher(root, ArtifactStore(root), repository)


@contextmanager
def _terminal_reader(root: Path, fetcher: RunFetcher | None) -> Iterator[RunFetcher]:
    """Use the current workspace's registered reader for terminal recovery."""
    try:
        with (
            nullcontext(fetcher)
            if fetcher is not None
            else _local_terminal_fetcher(root)
        ) as reader:
            if reader.store.repository_root != root:
                raise RestoreError("terminal fetcher belongs to another workspace")
            yield reader
    except (
        OSError,
        ValueError,
        YAMLError,
        LocalStoreError,
        StorageRegistryError,
        VerificationError,
    ) as error:
        raise RestoreError("local terminal result is unavailable or invalid") from error


def read_local_run_terminal(
    root: Path, path: Path, *, fetcher: RunFetcher | None = None
) -> tuple[RunResultRef, RunResult]:
    """Read a canonical saved run and recover its exact original reference."""
    root = root.resolve(strict=True)
    with _terminal_reader(root, fetcher) as reader:
        terminal = _terminal_path(root, path)
        reference, raw = _terminal_bytes(root, terminal, RunResultRef, reader)
        result = RunResult.model_validate(parse_yaml_bytes(raw))
        if serialize_document(result) != raw:
            raise RestoreError("terminal run bytes are not canonical")
        plan = _terminal_plan(result, reader)
        if reference.stored_at.path != f"{run_root(plan)}/resolved.yaml":
            raise RestoreError("terminal run path is not canonical")
        return reference, result


def read_local_benchmark_terminal(
    root: Path, path: Path, *, fetcher: RunFetcher | None = None
) -> tuple[ResolvedBenchmarkResultRef, BenchmarkResult]:
    """Read a canonical saved benchmark result and its original reference."""
    root = root.resolve(strict=True)
    with _terminal_reader(root, fetcher) as reader:
        selected = _terminal_path(root, path)
        reference, raw = _terminal_bytes(
            root, selected, ResolvedBenchmarkResultRef, reader
        )
        result = BenchmarkResult.model_validate(parse_yaml_bytes(raw))
        if serialize_document(result) != raw:
            raise RestoreError("benchmark result bytes are not canonical")
        run = RunResult.model_validate(
            parse_yaml_bytes(_verified_bytes(reader, result.run))
        )
        plan = _terminal_plan(run, reader)
        relative = run_root(plan)
        if result.run.stored_at.path != f"{relative}/resolved.yaml":
            raise RestoreError("benchmark candidate path is not canonical")
        canonical = root / relative / "benchmark.result.yaml"
        if plan.benchmark_id is None or selected != canonical:
            raise RestoreError("benchmark result path is not canonical")
        return reference, result


def resolve_benchmark_reference(
    root: Path, path: Path, *, fetcher: RunFetcher | None = None
) -> ResolvedBenchmarkResultRef:
    """Recover the original reference of a saved benchmark result."""
    return read_local_benchmark_terminal(root, path, fetcher=fetcher)[0]


def _cloud_run_reference(root: Path, uri: str) -> RunResultRef:
    """Resolve one cloud URI through its sealed manifest entry."""
    validate_viper_cloud_run_uri(uri)
    address = uri.removeprefix("viper://")
    owner, remainder = address.split("/", maxsplit=1)
    workspace_revision, path = remainder.split("/", maxsplit=1)
    workspace, revision = workspace_revision.split("@", maxsplit=1)
    settings = load_storage_settings(root)
    if settings.repository is None or settings.repository.provider != "gcs":
        raise RestoreError("Viper Cloud URI requires a configured GCS repository")
    snapshot = GcsStageResultSnapshotRef(
        bucket=settings.repository.bucket,
        prefix=settings.repository.prefix,
        owner=owner,
        workspace=workspace,
        revision=revision,
    )
    cloud = ViperCloud(root, settings.repository)
    files = tuple(file for file in cloud.list_files(snapshot) if file.path == path)
    if len(files) != 1:
        raise RestoreError("Viper Cloud URI does not identify one terminal run")
    file = files[0]
    return RunResultRef(
        sha256=file.sha256,
        bytes=file.bytes,
        stored_at=snapshot_location(snapshot, file.path),
    )


def resolve_run_reference(
    root: Path,
    selected: RestoreRunReference,
    *,
    fetcher: RunFetcher | None = None,
) -> RunResultRef:
    """Resolve a saved path or cloud URI to an immutable terminal-run reference.

    The returned reference can connect artifacts from an existing run to a new
    run plan through the public restoration boundary.
    """
    root = root.resolve(strict=True)
    if isinstance(selected, RunResultRef):
        return selected
    if isinstance(selected, Path):
        return read_local_run_terminal(root, selected, fetcher=fetcher)[0]
    return _cloud_run_reference(root, selected)


def _successful_attempt(
    run: RunResult,
    fetcher: StorageFetcher,
) -> RunAttempt:
    """Load the successful attempt named by a terminal run."""
    if run.status != "succeeded" or run.successful_attempt_id is None:
        raise RestoreError("restore requires a succeeded run")
    for reference in run.attempts:
        raw = _verified_bytes(fetcher, reference)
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
    """Load each resolved stage and index its immutable artifact files."""
    indexed: dict[ArtifactRestoreSelector, tuple[_IndexedFile, ...]] = {}
    plan = RunPlan.model_validate(parse_yaml_bytes(_verified_bytes(fetcher, run.spec)))
    applications = {
        item.stage_id: item.resolve(run.spec.stored_at) for item in plan.stages
    }
    for stage in attempt.resolved_stages:
        stage_reference = resolve_snapshot_file_ref(stage.snapshot, stage.resolved_spec)
        stage_raw = _verified_bytes(fetcher, stage_reference)
        resolved = load_stage_result_document(parse_yaml_bytes(stage_raw))
        application = applications[stage.stage_id]
        spec = load_stage_document(
            parse_yaml_bytes(_verified_bytes(fetcher, application))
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


def _restore_files(
    fetcher: StorageFetcher,
    planned: tuple[_PlannedFile, ...],
) -> dict[ArtifactRestoreSelector, list[RestoredFile]]:
    """Verify every source and destination before atomically replacing files."""
    prepared: list[tuple[_PlannedFile, bytes]] = []
    for item in planned:
        raw = _verified_bytes(fetcher, item.reference)
        if item.destination.exists():
            if not item.destination.is_file() or item.destination.read_bytes() != raw:
                raise RestoreError("restore destination contains different bytes")
        prepared.append((item, raw))

    restored: dict[ArtifactRestoreSelector, list[RestoredFile]] = {}
    temporary: list[Path] = []
    try:
        for item, raw in prepared:
            status: Literal["restored", "already_present"] = "already_present"
            if not item.destination.exists():
                item.destination.parent.mkdir(parents=True, exist_ok=True)
                descriptor, name = tempfile.mkstemp(
                    dir=item.destination.parent,
                    prefix=f".{item.destination.name}.",
                )
                temporary_path = Path(name)
                temporary.append(temporary_path)
                with os.fdopen(descriptor, "wb") as stream:
                    stream.write(raw)
                    stream.flush()
                    os.fsync(stream.fileno())
                if temporary_path.read_bytes() != raw:
                    raise RestoreError("temporary restore file changed before commit")
                os.replace(temporary_path, item.destination)
                temporary.remove(temporary_path)
                status = "restored"
            restored.setdefault(item.selector, []).append(
                RestoredFile(path=item.destination, status=status)
            )
    finally:
        for path in temporary:
            path.unlink(missing_ok=True)
    return restored


def restore(
    repository_root: Path,
    run_reference: RestoreRunReference,
    *,
    artifacts: tuple[ArtifactRestoreSelector, ...] = (),
    output: Path | None = None,
) -> RestoreResult:
    """Restore selected verified artifacts from one successful immutable run."""
    root = repository_root.resolve(strict=True)
    with _local_terminal_fetcher(root) as fetcher:
        if isinstance(run_reference, Path):
            reference, run = read_local_run_terminal(
                root, run_reference, fetcher=fetcher
            )
        else:
            reference = resolve_run_reference(root, run_reference)
            run = RunResult.model_validate(
                parse_yaml_bytes(_verified_bytes(fetcher, reference))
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
