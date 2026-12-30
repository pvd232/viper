"""Keep artifact preferences and remove eligible managed copies."""

from __future__ import annotations

import hashlib
import os
import re
import sqlite3
import stat
from pathlib import Path

from ._artifact_selection import saved_artifact_selection, select_artifact
from ._cloud import (
    GcsRepository,
    HuggingFaceRepository,
    LocalSource,
    ViperCloudDestination,
    copy_version_digest,
)
from ._deferred import _hf_publication, gcs
from ._discovery import copy_version_path
from ._offload import (
    Operation,
    PublicationError,
    cleaned_handoff_jobs,
    completed_copies,
    copy_matches_target,
    load_job,
    load_operation,
    operations,
    publication_member_path,
    source_pin,
    start_publication_worker,
)
from ._schema import ArtifactName, RelPath
from ._source import RunFetcher
from ._storage_locks import PayloadLocks, file_lock
from ._storage_registry import RetentionPreference
from ._verification.storage import RecordResolver
from .artifact_values import StageArtifactRef
from .catalog import CatalogArtifact
from .cloud import PublicationTarget, ViperCloud
from .evidence import VerificationPolicy
from .execution._promotion_journal import PublicationJournal
from .references import (
    CloudFileRef,
    GcsStageResultSnapshotRef,
    GitSource,
    ResolvedFileRef,
    RunKey,
    SnapshotFileRef,
    StageResultSnapshotRef,
    snapshot_for,
    snapshot_location,
)
from .repository import PathError, RootError, read_source, resolve_path
from .serialization import document_digest, mapping_digest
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


def _staged_members(
    operation: Operation,
    cloud: ViperCloud,
    target: PublicationTarget,
    required: dict[str, str],
    *,
    live: bool,
    retired: set[str],
) -> dict[str, tuple[SnapshotFileRef, CloudFileRef, str]]:
    """Resolve all supplying copies and reject ambiguous proofs before deleting."""
    members: dict[str, tuple[SnapshotFileRef, CloudFileRef, str]] = {}
    found: set[str] = set()
    target_key = document_digest(target)
    for path, source in operations(operation.root).items():
        if (
            target not in source.targets
            or source.store != operation.store
            or source.status != "succeeded"
            or not source.published
            or required.keys().isdisjoint(source.jobs)
        ):
            continue
        progress = publication_member_path(
            path, f"journals/{target_key}.json", write=True
        )
        if not progress.exists():
            continue
        request = hashlib.sha256(f"{source.id}/{target_key}".encode()).hexdigest()
        with PublicationJournal(
            progress, request, cloud, target.destination
        ) as journal:
            for copy in completed_copies(path, source):
                key = document_digest(copy.source)
                digest = document_digest(copy)
                snapshot = copy.published
                if (
                    required.get(key) != digest
                    or journal.progress.copies.get(key) != copy
                ):
                    continue
                if not isinstance(
                    snapshot, GcsStageResultSnapshotRef
                ) or not copy_matches_target(copy, target):
                    raise RunFileEvictionError("staging copy belongs to another target")
                versions = journal.progress.versions.get(digest, {})
                version_digest = copy_version_digest(copy, versions)
                if (operation.root / ".git").exists():
                    pointer = resolve_path(
                        operation.root, copy_version_path(copy), operation="read"
                    )
                    if pointer.read_bytes() != f"{version_digest}\n".encode():
                        raise RunFileEvictionError("changed staging generation proof")
                if key in retired:
                    # A new snapshot can reuse a digest under a fresh generation.
                    # The earlier receipt gives no authority over that new blob.
                    found.add(key)
                    continue
                if live and not cloud.matches_copy_version(copy, version_digest):
                    raise RunFileEvictionError("missing or replaced staging generation")
                for member in copy.expected.files:
                    generation = versions[member.path]
                    location = snapshot_location(snapshot, member.path)
                    # GCS aliases share one content-addressed blob across revisions.
                    prior = members.setdefault(
                        member.sha256, (member, location, generation)
                    )
                    if prior[2] != generation or not re.fullmatch(
                        "[1-9][0-9]*", generation
                    ):
                        raise RunFileEvictionError(
                            "invalid or conflicting GCS generations"
                        )
                found.add(key)
    if found != required.keys():
        raise RunFileEvictionError("missing supplying GCS publication journal")
    return members


def _staging_proof(
    storage: ArtifactStore,
    operation: Operation,
) -> tuple[gcs.GcsProvider, dict[str, tuple[SnapshotFileRef, CloudFileRef, str]]]:
    """Bind the queue to the saved epoch while the caller holds save.lock."""
    root = operation.root
    path = resolve_path(
        root, f".viper/publications/{operation.id}/operation.json", operation="read"
    )
    if (
        operation.status != "succeeded"
        or not operation.jobs
        or operation.store != ".viper/store"
        or load_operation(path) != operation
    ):
        raise RunFileEvictionError("invalid regional operation")
    settings = load_storage_settings(root)
    if (
        len(operation.targets) != 1
        or not isinstance(operation.targets[0].repository, HuggingFaceRepository)
        or operation.targets[0].repository.repo_type != "dataset"
        or not isinstance(settings.repository, GcsRepository)
        or os.environ.get("VIPER_STAGING_BUCKET") != settings.repository.bucket
        or not isinstance(settings.destination, ViperCloudDestination)
        or operation.targets[0].destination != settings.destination
        or operation.targets[0].repository.repository
        != os.environ.get("VIPER_HF_REPOSITORY")
    ):
        raise RunFileEvictionError("changed regional target")
    target = PublicationTarget(
        repository=settings.repository, destination=settings.destination
    )
    targets = mapping_digest(
        {"gcs": document_digest(target), "hf": document_digest(operation.targets[0])}
    )
    registry = storage.registry
    with registry._transaction() as cnx:
        if not cnx.execute(
            "SELECT 1 FROM save_epoch WHERE operation = ? AND targets = ?",
            (operation.id, targets),
        ).fetchone():
            raise RunFileEvictionError("missing or changed handoff epoch")
    # The closed row exists under save.lock. Reuse the registry's exact
    # inventory and artifact-version comparison without opening a new epoch.
    if registry.close_save_epoch(targets) != operation.id:
        raise RunFileEvictionError("changed handoff epoch")
    inventories = {document_digest(i.source): i for i in registry.inventories()}
    directory = publication_member_path(path, "jobs", write=True)
    if (
        set(operation.jobs) != inventories.keys()
        or {p.stem for p in directory.glob("*.json")} != inventories.keys()
    ):
        raise RunFileEvictionError("changed handoff job set")
    cleaned = cleaned_handoff_jobs(operations(root), operation.targets[0])
    retired = set()
    required = {}
    for key in operation.jobs:
        job = load_job(publication_member_path(path, f"jobs/{key}.json"))
        if job.inventory != inventories[key] or job.source_copy_digest is None:
            raise RunFileEvictionError("missing or changed handoff source")
        if key in cleaned:
            if job != cleaned[key]:
                raise RunFileEvictionError("changed historical handoff job")
            retired.add(key)
        if not operation.published:
            _hf_publication.check_inventory(job.inventory.source_files)
        if job.status != "complete":
            with registry._transaction() as cnx:
                if not cnx.execute(
                    "SELECT 1 FROM publication_sources "
                    "WHERE key = ? AND snapshot_key = ?",
                    (source_pin(operation, key), key),
                ).fetchone():
                    raise RunFileEvictionError("missing handoff source pin")
        required[key] = job.source_copy_digest
    if operation.published:
        completed_copies(path, operation)
    cloud = ViperCloud.for_target(root, target)
    if not isinstance(cloud.provider, gcs.GcsProvider):
        raise RunFileEvictionError("expected a GCS staging provider")
    members = _staged_members(
        operation,
        cloud,
        target,
        required,
        live=not operation.published,
        retired=retired,
    )
    return cloud.provider, members


def validate_staging(operation: Operation) -> None:
    """Require complete staging proof before a regional pass can publish."""
    root = operation.root
    lock = resolve_path(root, ".viper/publications/save.lock", operation="write")
    with file_lock(lock, blocking=False) as acquired:
        if not acquired:
            raise BlockingIOError("handoff epoch is busy")
        _staging_proof(ArtifactStore(root, operation.store), operation)


def _cleanup_staging(storage: ArtifactStore, operation: Operation) -> bool | None:
    """Retire staging independently of the preference to keep local files."""
    root = operation.root
    # Ordinary admissions hold payload readers. Handoff admissions and epoch
    # changes hold save.lock instead. Keep network I/O outside SQLite.
    lock = resolve_path(root, ".viper/publications/save.lock", operation="write")
    with file_lock(lock, blocking=False) as acquired:
        if not acquired:
            return None
        provider, members = _staging_proof(storage, operation)
        locks = PayloadLocks(root, operation.store)
        for member, location, generation in members.values():
            with locks.exclusive(member) as held:
                if not held:
                    return None
                with storage.registry._transaction() as cnx:
                    if storage.registry.source_is_pending(member, cnx):
                        return False
                provider.delete(location, generation)
    return True


def cleanup_operation(root: Path, operation: Operation) -> bool | None:
    """Remove eligible copies after publication, retrying transient holds."""
    storage = ArtifactStore(root, operation.store)
    if any(isinstance(t.repository, HuggingFaceRepository) for t in operation.targets):
        if not _completed(root, operation):
            return False
        directory = root / ".viper/publications" / operation.id / "jobs"
        if any(
            load_job(directory / f"{key}.json").source_copy_digest is not None
            for key in operation.jobs
        ):
            return _cleanup_staging(storage, operation)
        # A lost source digest must not turn a handoff into an ordinary HF save.
        if operation.jobs:
            with storage.registry._transaction() as cnx:
                if (
                    cnx.execute(
                        "SELECT 1 FROM sqlite_master WHERE name = 'save_epoch'"
                    ).fetchone()
                    and cnx.execute(
                        "SELECT 1 FROM save_epoch WHERE operation = ?", (operation.id,)
                    ).fetchone()
                ):
                    return False
    selected = operation.locations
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


def set_artifact_policy(
    run: RunKey | CatalogArtifact,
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
            selected = select_artifact(
                (
                    StageArtifactRef(stage_id=stage_id, artifact_name=name)
                    for stage_id, result in producer.resolved_stages.items()
                    for name in result.artifacts
                ),
                artifact if isinstance(artifact, str) else selection,
                default=producer.plan.run.estimator,
            )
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
    "set_artifact_policy",
    "RunFileEvictionError",
    "set_artifact_retention",
]
