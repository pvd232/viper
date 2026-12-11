"""Keep artifact preferences and remove eligible managed local copies."""

from __future__ import annotations

import hashlib
import os
import sqlite3
import stat
from pathlib import Path

from ._artifact_selection import saved_artifact_selection
from ._cloud import (
    LocalSource,
)
from ._offload import (
    Operation,
    PublicationError,
    completed_copies,
    load_operation,
    start_publication_worker,
)
from ._schema import ArtifactName, RelPath
from ._source import RunFetcher
from ._storage_locks import PayloadLocks
from ._storage_registry import RetentionPreference
from ._verification.storage import RecordResolver
from .artifact_values import StageArtifactRef
from .catalog import CatalogArtifact
from .evidence import VerificationPolicy
from .references import (
    GitSource,
    ResolvedFileRef,
    RunResultRef,
    StageResultSnapshotRef,
    snapshot_for,
)
from .repository import PathError, RootError, read_source, resolve_path
from .storage import ArtifactStore, load_storage_settings
from .verification import VerificationSession, bind_producer


class RunFileEvictionError(RuntimeError):
    """Report a failed check while removing managed local files."""


def _completed(root: Path, operation: Operation) -> bool:
    """Require successful execution and every admitted verified publication."""
    if operation.status != "succeeded" or not operation.published:
        return False
    if not operation.targets:
        return True
    try:
        path = resolve_path(
            root,
            f".viper/publications/{operation.id}/operation.json",
            operation="read",
        )
        current = load_operation(path)
        if current != operation:
            raise PublicationError("operation differs from its saved state")
        completed_copies(path, current)
    except (OSError, PathError):
        return False
    except PublicationError as error:
        raise RunFileEvictionError("publication proof is invalid") from error
    return True


def _backed(
    storage: ArtifactStore,
    reference: ResolvedFileRef,
) -> bool:
    """Find verified cloud bytes with the requested size and hash."""
    source = snapshot_for(reference.stored_at)
    if not isinstance(source, GitSource):
        record = storage.registry.snapshot(source)
        member = reference.snapshot_member()
        if (record is None and source.kind == "local") or (
            record is not None and member not in record.inventory.source_files
        ):
            raise RunFileEvictionError("cleanup reference differs from its snapshot")
    return bool(
        storage.registry.backings(source, identity=reference)
        or storage.registry.file_backings(reference)
    )


def _permitted(
    storage: ArtifactStore,
    cnx: sqlite3.Connection,
    reference: ResolvedFileRef,
) -> bool:
    """Check current preferences and pending source obligations."""
    return storage.registry.offload_permitted(
        cnx,
        reference,
        default_offload=load_storage_settings(storage.repository_root).offload,
    ) and not storage.registry.source_is_pending(reference, cnx)


def _remove_copy(
    storage: ArtifactStore,
    locks: PayloadLocks,
    reference: ResolvedFileRef,
    expected: LocalSource,
) -> bool | None:
    """Check bytes before taking brief exclusive access to remove this exact copy."""
    if expected.retired or expected.custody == "external":
        return False
    with locks.exclusive(reference) as acquired:
        if not acquired:
            return None
    try:
        path = resolve_path(storage.repository_root, expected.path, operation="read")
        with path.open("rb") as stream:
            status = os.fstat(stream.fileno())
            observed = LocalSource.observation(status)
            if (
                not stat.S_ISREG(status.st_mode)
                or status.st_size != reference.bytes
                or observed[:3] != expected.observed_stat[:3]
            ):
                return False
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
            if LocalSource.observation(os.fstat(stream.fileno())) != observed:
                return None
        if digest != reference.sha256:
            raise RunFileEvictionError("selected local file differs from its reference")
    except (FileNotFoundError, PathError):
        return False
    with locks.exclusive(reference) as acquired:
        if not acquired:
            return None
        with storage.registry._transaction(write=True) as cnx:
            row = cnx.execute(
                "SELECT * FROM local_bindings "
                "WHERE path = ? AND sha256 = ? AND bytes = ? AND retired = 0",
                (expected.path, reference.sha256, reference.bytes),
            ).fetchone()
            if row is None:
                return False
            current = storage.registry._location(row)
            if (
                current.path != expected.path
                or current.custody != expected.custody
                or current.observed_stat[:3] != expected.observed_stat[:3]
            ):
                return False
            if not _permitted(storage, cnx, reference):
                return None
            try:
                status = path.lstat()
            except FileNotFoundError:
                return False
            if (
                not stat.S_ISREG(status.st_mode)
                or status.st_size != reference.bytes
                or LocalSource.observation(status) != observed
            ):
                return None
            path.unlink()
            cnx.execute(
                "UPDATE local_bindings SET retired = 1 "
                "WHERE path = ? AND sha256 = ? AND bytes = ? AND retired = 0",
                (expected.path, reference.sha256, reference.bytes),
            )
    for directory in path.parents:
        if directory == storage.repository_root:
            break
        try:
            directory.rmdir()
        except OSError:
            break
    return True


def cleanup_operation(root: Path, operation: Operation) -> bool | None:
    """Remove eligible copies after publication, retrying transient holds."""
    storage = ArtifactStore(root, operation.store)
    selected = tuple((item.reference, item.location) for item in operation.locations)
    if selected:
        current_default = load_storage_settings(root).offload
        with storage.registry._transaction() as cnx:
            if not any(
                location.custody != "external"
                and not location.retired
                and storage.registry.offload_permitted(
                    cnx, reference, default_offload=current_default
                )
                and not storage.registry.source_is_pending(reference, cnx)
                for reference, location in selected
            ):
                return False
    if not _completed(root, operation):
        return False
    if any(reference not in operation.refs for reference, _ in selected):
        raise RunFileEvictionError("cleanup location belongs to an unused reference")
    locks = PayloadLocks(root, operation.store)
    seen = set()
    complete: bool | None = True
    for reference, location in selected:
        key = (reference.sha256, reference.bytes, location.path, location.observed_stat)
        if key in seen or location.retired or location.custody == "external":
            continue
        seen.add(key)
        with storage.registry._transaction() as cnx:
            permitted = _permitted(storage, cnx, reference)
        if not permitted or not _backed(storage, reference):
            if complete is not None:
                complete = False
            continue
        if _remove_copy(storage, locks, reference, location) is None:
            complete = None
    return complete


def set_artifact_retention(
    source: StageResultSnapshotRef,
    selection: StageArtifactRef | RelPath,
    preference: RetentionPreference,
    *,
    root: Path | None = None,
    store: RelPath = ".viper/store",
) -> None:
    """Save an artifact preference and resolve all its files when keeping locally.

    Save keep before resolving files. A failed resolution leaves keep saved
    and raises the error. Inherit and offload wake the existing cleanup worker.
    """
    storage = ArtifactStore(root, store)
    storage.registry.set_retention(source, selection, preference)
    if preference == "keep":
        for reference in storage.registry.artifact_files(source, selection):
            storage.resolve(reference)
    else:
        start_publication_worker(storage.repository_root)


def retain(
    run: RunResultRef | CatalogArtifact | Path | str,
    preference: RetentionPreference,
    *,
    artifact: StageArtifactRef | ArtifactName | None = None,
    root: Path | None = None,
) -> StageArtifactRef:
    """Set the local policy for one artifact in a successful saved run."""
    if isinstance(run, CatalogArtifact) and artifact is not None:
        raise ValueError("catalog artifact already specifies the selection")
    selection = artifact if isinstance(artifact, StageArtifactRef) else None
    with saved_artifact_selection(
        run,
        None if selection is None else selection.stage_id,
        None if selection is None else selection.artifact_name,
        root,
    ) as (root, reference, selection):
        try:
            repository = str(read_source(root).repository)
        except RootError:
            repository = ""
        storage = ArtifactStore(root)
        with RunFetcher(root, storage, repository) as fetcher:
            producer = VerificationSession(
                VerificationPolicy(
                    frozenset({repository}) if repository else frozenset()
                ),
                RecordResolver(fetcher),
            ).verify_producer(reference)
            if producer.result.status != "succeeded":
                raise ValueError("retention requires a succeeded run")
            if isinstance(artifact, str):
                matches = [
                    StageArtifactRef(stage_id=stage_id, artifact_name=artifact)
                    for stage_id, result in producer.resolved_stages.items()
                    if artifact in result.artifacts
                ]
                if len(matches) != 1:
                    raise ValueError(
                        "artifact name is absent or ambiguous; select STAGE.ARTIFACT"
                    )
                selection = matches[0]
            selected = selection or producer.plan.run.estimator
            attempt = next(
                item
                for item in producer.attempts
                if item.attempt_id == producer.result.successful_attempt_id
            )
            stage = next(
                (
                    item
                    for item in attempt.resolved_stages
                    if item.stage_id == selected.stage_id
                ),
                None,
            )
            if stage is None:
                raise ValueError("retention selects an absent stage")
            _, resolved = bind_producer(
                stage,
                producer.plan.stages[selected.stage_id],
                producer.resolved_stages[selected.stage_id],
                selected.artifact_name,
            )
            storage.snapshot_files(stage.snapshot)
            storage.registry.register_artifact(stage.snapshot, selected, resolved)
            set_artifact_retention(stage.snapshot, selected, preference, root=root)
            return selected


__all__ = [
    "RetentionPreference",
    "retain",
    "RunFileEvictionError",
    "set_artifact_retention",
]
