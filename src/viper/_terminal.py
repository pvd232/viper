"""Recover original run and benchmark terminal references."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from pathlib import Path
from typing import TypeVar

from pydantic import TypeAdapter, ValidationError
from yaml import YAMLError

from ._cloud import ViperCloudError
from ._deferred import catalog
from ._source import RunFetcher
from ._storage_registry import StorageRegistryError
from ._verification.paths import run_root
from ._verification.storage import read_resolved_file
from .benchmark import BenchmarkResult
from .cloud import ViperCloud
from .evidence import StorageFetcher, VerificationError
from .ids import RunId
from .references import (
    BenchmarkFile,
    GcsStageResultSnapshotRef,
    LocalStageResultSnapshotRef,
    ResolvedFileRef,
    RunFile,
    RunKey,
    StoredFile,
    is_cloud_file,
    is_local_file,
    snapshot_for,
    snapshot_location,
)
from .repository import (
    RootError,
    read_source,
    resolve_execution_path,
    resolve_path,
    resolve_root,
)
from .restoration import validate_viper_cloud_run_uri
from .runs import RunPlan, RunResult
from .serialization import parse_yaml_bytes, serialize_document
from .storage import (
    ArtifactStore,
    LocalStoreError,
    content_revision,
    load_storage_settings,
    snapshot_file,
    storage_root,
)


class RestoreError(RuntimeError):
    """Report an invalid restore reference, selection, or destination."""


def terminal_reference_path(path: Path) -> Path:
    """Select the sidecar of a canonical run or benchmark result."""
    return path.with_suffix(".ref.yaml")


_TerminalReference = TypeVar("_TerminalReference", RunFile, BenchmarkFile)


def read_verified_bytes(fetcher: StorageFetcher, reference: ResolvedFileRef) -> bytes:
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
        if not is_cloud_file(reference.stored_at):
            raise RestoreError(
                "stored terminal reference differs from terminal identity"
            )
    else:
        reference = reference_type(
            sha256=member.sha256,
            bytes=member.bytes,
            stored_at=StoredFile(
                snapshot=LocalStageResultSnapshotRef(
                    workspace=root,
                    store=fetcher.store.store,
                    commit=content_revision((member,)),
                ),
                path=relative,
            ),
        )
        # A cloned terminal can retain the original bytes without its registry.
        if fetcher.store.registry.snapshot(snapshot_for(reference.stored_at)) is None:
            discovered = fetcher.store.discover_terminal(relative, reference_type)
            if discovered is None:
                raise RestoreError(
                    "terminal reference has no exact registered inventory"
                )
            reference = discovered
    if (reference.stored_at.path, reference.bytes, reference.sha256) != (
        relative,
        member.bytes,
        member.sha256,
    ):
        raise RestoreError("stored terminal reference differs from terminal identity")
    location = reference.stored_at
    if not isinstance(location, StoredFile):
        raise RestoreError("stored terminal reference differs from terminal identity")
    source = snapshot_for(location)
    try:
        inventory = fetcher.snapshot_files(source)
    except (LocalStoreError, ViperCloudError) as error:
        raise RestoreError(
            "terminal reference has no exact registered inventory"
        ) from error
    if inventory != (member,):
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
    """Read the local result first, or find it in cloud discovery."""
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
    return reference, read_verified_bytes(reader, reference)


def _terminal_plan(run: RunResult, fetcher: RunFetcher) -> RunPlan:
    """Read the pinned plan and check its canonical address."""
    plan = RunPlan.model_validate(
        parse_yaml_bytes(read_verified_bytes(fetcher, run.spec))
    )
    if run.spec.stored_at.path != f"{run_root(plan)}/spec.yaml":
        raise RestoreError("terminal run plan path is not canonical")
    return plan


def local_terminal_fetcher(root: Path) -> RunFetcher:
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
            else local_terminal_fetcher(root)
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
) -> tuple[RunFile, RunResult]:
    """Read a canonical saved run and recover its exact original reference."""
    root = root.resolve(strict=True)
    with _terminal_reader(root, fetcher) as reader:
        terminal = _terminal_path(root, path)
        reference, raw = _terminal_bytes(root, terminal, RunFile, reader)
        result = RunResult.model_validate(parse_yaml_bytes(raw))
        if serialize_document(result) != raw:
            raise RestoreError("terminal run bytes are not canonical")
        plan = _terminal_plan(result, reader)
        if reference.stored_at.path != f"{run_root(plan)}/resolved.yaml":
            raise RestoreError("terminal run path is not canonical")
        return reference, result


def read_local_benchmark_terminal(
    root: Path, path: Path, *, fetcher: RunFetcher | None = None
) -> tuple[BenchmarkFile, BenchmarkResult]:
    """Read a canonical saved benchmark result and its original reference."""
    root = root.resolve(strict=True)
    with _terminal_reader(root, fetcher) as reader:
        selected = _terminal_path(root, path)
        reference, raw = _terminal_bytes(root, selected, BenchmarkFile, reader)
        result = BenchmarkResult.model_validate(parse_yaml_bytes(raw))
        if serialize_document(result) != raw:
            raise RestoreError("benchmark result bytes are not canonical")
        run = RunResult.model_validate(
            parse_yaml_bytes(read_verified_bytes(reader, result.run))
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
) -> BenchmarkFile:
    """Recover the original reference of a saved benchmark result."""
    return read_local_benchmark_terminal(root, path, fetcher=fetcher)[0]


def _cloud_run_reference(root: Path, uri: str) -> RunFile:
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
    return RunFile.at(
        sha256=file.sha256,
        bytes=file.bytes,
        stored_at=snapshot_location(snapshot, file.path),
    )


_RUN_ID = TypeAdapter(RunId)


def run_key(selected: RunKey, root: Path | None) -> tuple[Path, RunKey]:
    """Resolve the workspace once for a run ID, manifest, URI or reference.

    A Path always names a file. A full ID string always selects a catalog entry.
    A local reference supplies its original workspace when no workspace is active.
    """
    if isinstance(selected, str) and "://" not in selected:
        try:
            selected = _RUN_ID.validate_python(selected, strict=True)
        except ValidationError:
            selected = Path(selected)
    if root is None and isinstance(selected, Path):
        return resolve_execution_path(selected, require_git=False, operation="write")
    try:
        workspace = storage_root(root)
    except RootError:
        if (
            root is not None
            or not isinstance(selected, RunFile)
            or not is_local_file(selected.stored_at)
        ):
            raise
        workspace = selected.stored_at.snapshot.workspace
        if resolve_root(workspace, require_git=False) != workspace:
            raise RestoreError("local run reference must name an exact workspace")
    return workspace, selected


def resolve_run_reference(
    selected: RunKey,
    *,
    root: Path | None = None,
) -> RunFile:
    """Resolve a saved manifest, indexed run ID, cloud URI or immutable reference.

    Pass a full run ID to require a unique verified catalog entry. Use the
    resolved.yaml path to select a specific publication directly.
    """
    root, selected = run_key(selected, root)
    if isinstance(selected, RunFile):
        return selected
    if isinstance(selected, Path):
        return read_local_run_terminal(root, selected)[0]
    if "://" in selected:
        return _cloud_run_reference(root, selected)

    try:
        matches = catalog.Catalog(root).runs(
            catalog.RunQuery(run_ids=(selected,), limit=2)
        )
    except FileNotFoundError as exc:
        raise RestoreError(
            "catalog unavailable. Supply the resolved.yaml path"
        ) from exc
    if not matches.items:
        raise RestoreError(f"run ID {selected} is absent from the catalog")
    if len(matches.items) > 1 or matches.next_cursor is not None:
        raise RestoreError(
            f"run ID {selected} is ambiguous. Supply the resolved.yaml path"
        )
    item = matches.items[0]
    expected = run_root(item)
    if (
        item.run_id != selected
        or item.run.stored_at.path != f"{expected}/resolved.yaml"
    ):
        raise RestoreError("indexed run differs from its canonical manifest")
    return item.run


def read_run_document(
    selected: RunKey, *, root: Path, fetcher: StorageFetcher | None = None
) -> tuple[bytes, RunResult]:
    """Read a normalized run key, authenticating references before parsing."""
    if isinstance(selected, Path):
        _, path = resolve_execution_path(selected, root, require_git=False)
        raw = path.read_bytes()
        return raw, RunResult.model_validate(parse_yaml_bytes(raw))

    reference = resolve_run_reference(selected, root=root)
    if fetcher is None:
        with local_terminal_fetcher(root) as reader:
            raw = read_verified_bytes(reader, reference)
    else:
        raw = read_verified_bytes(fetcher, reference)
    document = RunResult.model_validate(parse_yaml_bytes(raw))
    terminal = Path(document.spec.stored_at.path).with_name("resolved.yaml")
    if reference.stored_at.path != terminal.as_posix():
        raise RestoreError("run reference differs from its plan location")
    return raw, document
