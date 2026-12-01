"""Save and read files through the local Viper store or cloud storage."""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
import tomllib
from collections.abc import Callable, Generator, Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Literal, Protocol, TypeVar

from pydantic import (
    Field,
    TypeAdapter,
    ValidationError,
    model_validator,
)

from ._cloud import (
    LocalSource,
    PublicationSource,
    SnapshotCopy,
    SnapshotInventory,
    SnapshotSources,
    ViperCloudDestination,
    ViperCloudError,
    ViperCloudRepository,
    canonical_json_bytes,
    manifest_revision,
    resolve_publication_source,
    source_file,
    validate_snapshot_copy,
)
from ._discovery import (
    file_records,
    git_proof_backing,
    read_records,
    register_discovery,
    terminal_type,
)
from ._git_proof import GIT_PROOF_PREFIX, GitFileProof, proof_member_path
from ._local_scope import local_scope_root
from ._offload import (
    PublicationError,
    PublicationSession,
    PublicationStatus,
    current_session,
    read_publication_copies,
    read_publication_status,
    session_scope,
)
from ._offload import (
    retry_publication as _retry_publication,
)
from ._schema import ProtocolModel, RelPath, validate_repo_rel_path
from ._storage_locks import PayloadLocks, WorkflowReaders
from ._storage_registry import StorageRegistry
from ._verified_cache import VerifiedObjectCache
from .artifact_values import ResolvedSingleFileArtifact
from .cloud import CloudReference, PublicationTarget, ViperCloud
from .evidence import VerificationError
from .gcs import GcsProgressSink, stderr_gcs_progress
from .huggingface import HuggingFaceProvider
from .ids import RunId
from .references import (
    CloudStageResultSnapshotRef,
    GcsFileRef,
    GcsStageResultSnapshotRef,
    GitFileRef,
    GitSource,
    HuggingFaceFileRef,
    HuggingFaceStageResultSnapshotRef,
    LocalFileRef,
    LocalStageResultSnapshotRef,
    ResolvedBenchmarkResultRef,
    ResolvedFileRef,
    RunResultRef,
    SnapshotFileRef,
    StageResultSnapshotRef,
    StorageModel,
    resolve_snapshot_file_ref,
    snapshot_for,
)
from .repository import PathError, find_root, resolve_path
from .serialization import document_digest

_CloudSource = ViperCloud | Callable[[], ViperCloud]
_Terminal = TypeVar("_Terminal", RunResultRef, ResolvedBenchmarkResultRef)


class LocalStoreError(RuntimeError):
    """Report an unsafe path or missing or inconsistent stored files."""


class StorageConfigurationError(ViperCloudError):
    """Report invalid storage settings or a changed run destination."""


class LocalStorageDestination(ProtocolModel):
    """Save published files in the local Viper store."""

    kind: Literal["local"] = Field(
        default="local",
        description="Discriminator selecting ROOT/.viper/store publication.",
    )


StorageDestination = Annotated[
    LocalStorageDestination | ViperCloudDestination,
    Field(discriminator="kind"),
]


class StorageSettings(ProtocolModel):
    """Choose where to publish files and whether to keep local copies."""

    destination: StorageDestination = Field(
        default_factory=LocalStorageDestination,
        description="Destination used for every immutable publication in one run.",
    )
    repository: ViperCloudRepository | None = Field(
        default=None,
        description="Cloud repository used when destination selects ViperCloud.",
    )
    offload: bool = Field(
        default=False,
        strict=True,
        description=(
            "Automatically remove managed local copies after successful workflow "
            "completion, verified cloud backing, and completion of their readers."
        ),
    )

    @model_validator(mode="after")
    def require_matching_repository(self) -> StorageSettings:
        """Require the cloud settings needed for the selected operation."""
        uses_cloud = isinstance(self.destination, ViperCloudDestination)

        if uses_cloud and self.repository is None:
            raise ValueError("viper_cloud repository is required for cloud destination")

        return self


class RunPromotionPolicy(ProtocolModel):
    """Choose cloud destinations for a complete run."""

    hosts: tuple[ViperCloudRepository, ...] = Field(
        min_length=1,
        description="Destination cloud repositories for graph publication.",
    )


class TransferLimits(ProtocolModel):
    """Limit disk use and simultaneous cloud connections."""

    staging_bytes: int = Field(
        gt=0, strict=True, description="Maximum bytes in the copy's working directory."
    )
    cache_bytes: int = Field(
        gt=0,
        strict=True,
        description="Maximum bytes kept in the copy's download cache.",
    )
    connections: int = Field(
        gt=0,
        strict=True,
        description="Maximum active connections used by a transfer client.",
    )


class SnapshotPublisher(Protocol):
    """Save a completed stage record and its files."""

    def publish(
        self,
        *,
        resolved_stage_path: RelPath,
        resolved_stage: bytes,
        files: Mapping[RelPath, Path],
    ) -> tuple[StageResultSnapshotRef, tuple[SnapshotFileRef, ...]]:
        """Save stage files and return their snapshot reference and hashes."""
        ...

    def publish_reuse(
        self,
        *,
        resolved_stage_path: RelPath,
        resolved_stage: bytes,
        source_snapshot: StageResultSnapshotRef,
        files: Mapping[RelPath, SnapshotFileRef],
        source_bytes: Mapping[RelPath, PublicationSource],
    ) -> StageResultSnapshotRef:
        """Save a new stage record with files reused from an earlier snapshot."""
        ...


def content_revision(
    files: Mapping[RelPath, bytes] | tuple[SnapshotFileRef, ...],
) -> str:
    """Compute a snapshot ID from file paths, byte counts and SHA-256 hashes."""
    if isinstance(files, Mapping):
        files = tuple(snapshot_file(path, raw) for path, raw in files.items())
    return manifest_revision(files)


def _storage_root(
    root: Path | None, *, session: PublicationSession | None = None
) -> Path:
    """Select the explicit root, active workspace, or nearest workspace marker."""
    owner = session or current_session()
    scope = local_scope_root()
    selected = (
        root.resolve(strict=True)
        if root is not None
        else owner.root
        if owner is not None
        else scope
        if scope is not None
        else find_root(Path.cwd())
    )
    if scope is not None and selected != scope:
        raise LocalStoreError("local store belongs to another scoped workspace")
    return selected


class ArtifactStore:
    """Store inventories and resolve files from local or cloud storage."""

    def __init__(
        self,
        root: Path | None = None,
        store: RelPath = ".viper/store",
        *,
        cache_root: Path | None = None,
        targets: tuple[PublicationTarget, ...] = (),
        allow_foreign_local: bool = True,
    ) -> None:
        """Choose the store, transfer cache, and original local access policy."""
        self.repository_root = _storage_root(root)
        self.store = store
        self.targets = targets
        scope = local_scope_root()
        self.allow_foreign_local = allow_foreign_local and scope is None
        try:
            self.store_root = resolve_path(
                self.repository_root, store, operation="write"
            )
        except PathError as error:
            raise LocalStoreError("local store escapes the workspace root") from error

        self.registry = StorageRegistry(self.repository_root, self.store)
        self._objects = VerifiedObjectCache(self.store_root / "objects")
        self.task_owned_cache = cache_root is not None
        download_root = (
            self._objects.root if cache_root is None else cache_root.resolve()
        )

        if not download_root.is_relative_to(self.repository_root):
            raise LocalStoreError("file cache must be inside the workspace")
        self.downloads = VerifiedObjectCache(download_root)
        self._discovery_clients: (
            tuple[tuple[PublicationTarget, ViperCloud], ...] | None
        ) = None
        self._discovered: dict[StageResultSnapshotRef, tuple[SnapshotCopy, ...]] = {}

    def discovery_clients(self) -> tuple[tuple[PublicationTarget, ViperCloud], ...]:
        """Open the configured discovery targets."""
        if self._discovery_clients is None:
            session = current_session()
            targets = self.targets or (() if session is None else session.targets)
            if not targets and (self.repository_root / "viper.toml").exists():
                settings = load_storage_settings(self.repository_root)
                if isinstance(settings.destination, ViperCloudDestination):
                    assert settings.repository is not None
                    targets = (
                        PublicationTarget(
                            repository=settings.repository,
                            destination=settings.destination,
                        ),
                    )
            self._discovery_clients = tuple(
                (target, ViperCloud.for_target(self.repository_root, target))
                for target in targets
            )
        return self._discovery_clients

    def discover_terminal(
        self, path: RelPath, model: type[_Terminal]
    ) -> _Terminal | None:
        """Find the original reference for a run or benchmark result."""
        if terminal_type(path) is not model:
            raise VerificationError("discovery terminal path is invalid")
        refs = tuple(read_records(self.discovery_clients(), f"paths/{path}", model))
        if any(ref.stored_at.path != path for ref in refs):
            raise VerificationError("discovered terminal has another logical path")
        if len(refs) > 1:
            raise VerificationError(
                "ambiguous terminal path; select an exact reference"
            )
        return refs[0] if refs else None

    def discover_snapshot(
        self, source: StageResultSnapshotRef
    ) -> SnapshotSources | None:
        """Find and register the original inventory metadata."""
        if source in self._discovered:
            return self.registry.snapshot(source)
        clients = self.discovery_clients()
        if not clients:
            return None
        directory = f"snapshots/{document_digest(source)}"
        copies = tuple(read_records(clients, f"{directory}/copies", SnapshotCopy))
        inventories = set(
            read_records(clients, f"{directory}/inventories", SnapshotInventory)
        )
        for copy in copies:
            validate_snapshot_copy(copy)
            if copy.source != source or copy.published is None:
                raise VerificationError("discovered copy has another original snapshot")
            inventories.add(
                SnapshotInventory(source=copy.source, source_files=copy.source_files)
            )
        if (
            any(inventory.source != source for inventory in inventories)
            or len(inventories) > 1
        ):
            raise VerificationError(
                "discovery inventories disagree with the original snapshot"
            )
        if not inventories:
            return None
        inventory = next(iter(inventories))
        if isinstance(source, GcsStageResultSnapshotRef) and (
            manifest_revision(inventory.source_files) != source.revision
        ):
            raise VerificationError("discovered inventory differs from source revision")
        registered = self._register_snapshot(SnapshotSources(inventory=inventory))
        self._discovered[source] = copies
        return registered

    def _discovered_remotes(
        self, reference: ResolvedFileRef
    ) -> Iterator[tuple[ResolvedFileRef, SnapshotCopy | None]]:
        """Find cloud locations for one original file."""
        source = snapshot_for(reference.stored_at)
        if isinstance(source, GitSource):
            return
        record = self.discover_snapshot(source)
        if record is None:
            return
        member = reference.snapshot_member()
        if member not in record.inventory.source_files:
            raise VerificationError("discovered file differs from original inventory")
        seen = set()
        for copy in self._discovered[source]:
            assert copy.published is not None
            remote = resolve_snapshot_file_ref(copy.published, member)
            if remote not in seen:
                seen.add(remote)
                yield remote, copy
        directory = f"snapshots/{document_digest(source)}/files/{member.sha256}"
        for remote in read_records(
            self.discovery_clients(), directory, ResolvedFileRef
        ):
            if not isinstance(remote.stored_at, (GcsFileRef, HuggingFaceFileRef)) or (
                remote.sha256,
                remote.bytes,
            ) != (reference.sha256, reference.bytes):
                raise VerificationError("discovered file has another byte identity")
            if remote not in seen:
                seen.add(remote)
                yield remote, None

    def _check_remote_member(
        self, remote: ResolvedFileRef, copy: SnapshotCopy | None, service: ViperCloud
    ) -> None:
        """Check a file's membership in the sealed cloud revision."""
        location = remote.stored_at
        if not isinstance(location, (GcsFileRef, HuggingFaceFileRef)):
            raise VerificationError("discovered file requires a cloud address")
        snapshot = snapshot_for(location)
        if copy is not None:
            if (
                copy.published != snapshot
                or remote.snapshot_member() not in copy.expected.files
                or not ViperCloud.manifest_matches(service, snapshot, copy.expected)
            ):
                raise VerificationError(
                    "discovered copy differs from sealed destination"
                )
        elif remote.snapshot_member() not in service.list_files(snapshot):
            raise VerificationError("discovered file is outside sealed destination")

    def discover_git(self, location: GitFileRef) -> GitFileProof | None:
        """Find a Git proof and verify the source file against it."""
        directory = f"git/{document_digest(location)}"
        failure: Exception | None = None
        for locator in read_records(
            self.discovery_clients(), directory, ResolvedFileRef
        ):
            address = locator.stored_at
            if not isinstance(
                address, (GcsFileRef, HuggingFaceFileRef)
            ) or address.path != proof_member_path(location):
                raise VerificationError("discovered Git proof has another address")
            snapshot = snapshot_for(address)
            try:
                cloud = self._cloud(address)
                members = cloud.list_files(snapshot)
                if locator.snapshot_member() not in members:
                    raise VerificationError("Git proof is outside sealed destination")
                proof = GitFileProof.model_validate_json(
                    self.read(locator, cloud=cloud)
                )
                if proof.reference.stored_at != location:
                    raise VerificationError(
                        "discovered Git proof identifies another source"
                    )
                member = proof.reference.snapshot_member()
                if member not in members:
                    raise VerificationError("Git source is outside its proof snapshot")
                remote = resolve_snapshot_file_ref(snapshot, member)
                raw = self.read(remote, cloud=cloud)
            except (OSError, ViperCloudError) as error:
                failure = error
                continue
            self.registry.register_git_file(proof, raw)
            self.cache_verified_bytes(proof.reference, raw)
            return proof
        if failure is not None:
            raise failure
        return None

    def write(
        self,
        files: Mapping[RelPath, PublicationSource],
        *,
        destination: StorageDestination | None = None,
    ) -> dict[RelPath, ResolvedFileRef]:
        """Publish files under their exact logical keys and return their references."""
        root = self.repository_root
        session = current_session()
        if session is not None:
            if session.root != root or session.store != self.store:
                raise PublicationError("publication belongs to another workspace")
            if destination is not None:
                _check_destination(session, destination)
        elif destination is None:
            destination = load_storage_settings(root).destination
        cloud = None
        if session is not None or isinstance(destination, LocalStorageDestination):
            snapshot, members = self.capture(files, path_custody="output")
        else:
            assert isinstance(destination, ViperCloudDestination)
            cloud = viper_cloud(root)
            snapshot, members = cloud.publish(destination, files)
            self._register_snapshot(
                SnapshotSources(
                    inventory=SnapshotInventory(source=snapshot, source_files=members)
                )
            )
        refs = {
            member.path: resolve_snapshot_file_ref(snapshot, member)
            for member in members
        }
        for member in members:
            self.registry.register_artifact(
                snapshot,
                member.path,
                ResolvedSingleFileArtifact(relative_path=member.path, file=member),
            )
        if cloud is not None:
            assert isinstance(destination, ViperCloudDestination)
            register_discovery(cloud, destination, self.registry, refs.values(), (), ())
        return refs

    def _publish(
        self,
        files: Mapping[RelPath, PublicationSource],
        *,
        path_custody: Literal["output", "cache", "external"] | None = None,
    ) -> tuple[LocalStageResultSnapshotRef, tuple[SnapshotFileRef, ...]]:
        """Store supplied bytes and register completed files at their existing paths.

        Path callers must finish writing and give up further writes before capture.
        """
        if not files:
            raise LocalStoreError("an immutable revision requires at least one file")
        sources = {
            name: resolve_publication_source(self.repository_root, source)
            for name, source in sorted(files.items())
        }
        if path_custody is None and any(
            isinstance(source, Path) for source in sources.values()
        ):
            raise LocalStoreError(
                "registering existing files requires explicit ownership"
            )
        identities = tuple(
            source_file(self.repository_root, name, source)
            for name, source in sources.items()
        )
        commit = content_revision(identities)
        snapshot = LocalStageResultSnapshotRef(
            workspace=self.repository_root, store=self.store, commit=commit
        )
        locations: dict[RelPath, tuple[LocalSource, ...]] = {}
        for member in identities:
            reference = resolve_snapshot_file_ref(snapshot, member)
            self.hold(reference)
            source = sources[member.path]
            if isinstance(source, bytes):
                path = self._objects.verified_path(reference)
                if path is None:
                    self._objects.write(reference, source)
                    path = self._objects.path(reference)
                custody: Literal["output", "cache", "external"] = "cache"
            else:
                path = source
                assert path_custody is not None
                previous = self.registry.binding(
                    reference, path.relative_to(self.repository_root).as_posix()
                )
                custody = path_custody if previous is None else previous.custody
            self._synchronize_parent(path)
            locations[member.path] = (self._observe(path, custody=custody),)
        inventory = SnapshotInventory(source=snapshot, source_files=identities)
        self.registry.register_snapshot(
            SnapshotSources(inventory=inventory, locations=locations)
        )
        session = current_session()
        if session is not None and session.root == self.repository_root:
            session.admit(inventory, locations=locations)
        return snapshot, identities

    def capture(
        self,
        files: Mapping[RelPath, PublicationSource],
        *,
        path_custody: Literal["output", "cache"],
    ) -> tuple[LocalStageResultSnapshotRef, tuple[SnapshotFileRef, ...]]:
        """Capture managed files in place, otherwise own independent bytes."""
        session = current_session()
        if session is not None and session.root == self.repository_root:
            return self._publish(files, path_custody=path_custody)
        return self._publish(
            {
                path: read_publication_source(self.repository_root, source)
                for path, source in files.items()
            }
        )

    def hold(self, reference: ResolvedFileRef) -> None:
        """Protect this store's file until the active workflow finishes."""
        session = current_session()
        if session is not None:
            session.hold(
                reference, repository_root=self.repository_root, store=self.store
            )

    def record_path(self, reference: ResolvedFileRef, path: Path) -> None:
        """Record a checked local copy for the workflow's later cleanup."""
        session = current_session()
        if session is not None and not self.task_owned_cache:
            session.record_path(
                reference, path, repository_root=self.repository_root, store=self.store
            )

    @staticmethod
    def _synchronize_parent(path: Path) -> None:
        """Save the directory entry before admitting durable publication work."""
        descriptor = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)

    def adopt_verified_reference(
        self, reference: ResolvedFileRef, source_path: Path
    ) -> Path:
        """Adopt a verified foreign file while retaining its original reference."""
        self.hold(reference)
        location = reference.stored_at
        if isinstance(location, GitFileRef):
            raise TypeError("Git source retrieval remains with its Git reader")
        source = snapshot_for(location)
        record = self.registry.snapshot(source)
        if record is None:
            if isinstance(source, LocalStageResultSnapshotRef):
                if not self.allow_foreign_local:
                    raise LocalStoreError(
                        "local snapshot inventory is not registered in this workspace"
                    )
                original = local_artifact_store(source)
                original.hold(reference)
                record = original._local_snapshot(source)
            else:
                record = self._snapshot_record(source)
            self.registry.register_snapshot(SnapshotSources(inventory=record.inventory))
        member = reference.snapshot_member()
        if member not in record.inventory.source_files:
            raise VerificationError("adopted file differs from its snapshot inventory")
        candidate = (
            source_path
            if source_path.is_absolute()
            else self.repository_root / source_path
        )
        if not self.allow_foreign_local:
            try:
                original_path = resolve_path(
                    self.repository_root,
                    candidate.relative_to(self.repository_root).as_posix(),
                    operation="read",
                )
            except (OSError, ValueError) as error:
                raise LocalStoreError(
                    "adopted file is outside the workspace"
                ) from error
        else:
            if candidate.is_symlink():
                raise LocalStoreError("adopted file is a symlink")
            original_path = candidate.resolve(strict=True)
        VerifiedObjectCache.verify_path(reference, original_path)
        if original_path.is_relative_to(self.repository_root):
            relative = original_path.relative_to(self.repository_root).as_posix()
            if any(
                alias.path == relative and not alias.retired
                for alias in record.locations.get(member.path, ())
            ):
                self.record_path(reference, original_path)
                return original_path
        installed = self._objects.verified_path(reference)
        if installed is None:
            temporary = self._objects.temporary_path(reference)
            try:
                try:
                    os.link(original_path, temporary)
                except OSError:
                    shutil.copyfile(original_path, temporary)
                    VerifiedObjectCache.verify_path(reference, temporary)
                installed = self._objects.adopt_verified_path(reference, temporary)
            finally:
                temporary.unlink(missing_ok=True)
            if (
                self.allow_foreign_local
                and isinstance(source, LocalStageResultSnapshotRef)
                and (
                    original_path.is_relative_to(source.workspace)
                    and source.workspace != self.repository_root
                )
            ):
                origin = local_artifact_store(source)
                origin_record = origin.registry.snapshot(source)
                relative = original_path.relative_to(source.workspace).as_posix()
                if origin_record is not None:
                    for alias in origin_record.locations.get(member.path, ()):
                        if alias.path == relative and not alias.retired:
                            origin.registry.record_materialization(
                                source, member, original_path, custody=alias.custody
                            )
                            break
        self._synchronize_parent(installed)
        self.registry.record_materialization(source, member, installed, custody="cache")
        self.record_path(reference, installed)
        return installed

    def _observe(
        self,
        path: Path,
        *,
        custody: Literal["output", "cache", "external"],
    ) -> LocalSource:
        """Record the path and file-system details of a file already checked."""
        status = path.stat()
        return LocalSource(
            path=path.relative_to(self.repository_root).as_posix(),
            observed_stat=LocalSource.observation(status),
            custody=custody,
        )

    def snapshot(
        self,
        files: Mapping[RelPath, bytes],
    ) -> LocalStageResultSnapshotRef:
        """Save the files and return their snapshot reference."""
        return self._publish(files)[0]

    def resolved_files(
        self,
        files: Mapping[RelPath, bytes],
    ) -> tuple[ResolvedFileRef, ...]:
        """Save the files and return a reference for each one."""
        snapshot, identities = self._publish(files)
        return tuple(
            resolve_snapshot_file_ref(snapshot, member) for member in identities
        )

    def _local_snapshot(
        self,
        source: LocalStageResultSnapshotRef,
        *,
        discover: bool = True,
    ) -> SnapshotSources:
        """Read the original local snapshot inventory."""
        registered = self.registry.snapshot(source)
        if registered is None and discover:
            registered = self.discover_snapshot(source)
        if registered is not None:
            return registered
        if source.workspace != self.repository_root or source.store != self.store:
            raise LocalStoreError("local snapshot belongs to a different store")
        raise LocalStoreError("local snapshot inventory is not registered")

    def _register_snapshot(self, record: SnapshotSources) -> SnapshotSources:
        """Save the snapshot's file list and look up its known local copies."""
        self.registry.register_snapshot(record)
        registered = self.registry.snapshot(record.inventory.source)
        if registered is None:
            raise LocalStoreError("registered snapshot is unavailable")
        return registered

    def _snapshot_record(
        self, source: StageResultSnapshotRef, *, cloud: _CloudSource | None = None
    ) -> SnapshotSources:
        """Get the complete snapshot file list from the registry or cloud storage."""
        if isinstance(source, LocalStageResultSnapshotRef):
            return self._local_snapshot(source)
        registered = None if self.task_owned_cache else self.registry.snapshot(source)
        if registered is not None:
            return registered
        try:
            service = self._cloud(source, cloud)
            files = service.list_files(source)
        except (OSError, ViperCloudError):
            discovered = self.discover_snapshot(source)
            if discovered is None:
                raise
            return discovered
        record = SnapshotSources(
            inventory=SnapshotInventory(source=source, source_files=files)
        )
        if not self.task_owned_cache:
            return self._register_snapshot(record)
        return record

    def snapshot_files(
        self,
        snapshot: StageResultSnapshotRef,
        *,
        cloud: _CloudSource | None = None,
    ) -> tuple[SnapshotFileRef, ...]:
        """List every recorded file with its byte count and SHA-256."""
        return self._snapshot_record(snapshot, cloud=cloud).inventory.source_files

    def list_snapshot_files(
        self,
        snapshot: StageResultSnapshotRef,
        *,
        cloud: _CloudSource | None = None,
    ) -> tuple[RelPath, ...]:
        """Return the complete recorded file list, including files absent locally."""
        return tuple(
            member.path for member in self.snapshot_files(snapshot, cloud=cloud)
        )

    def reference(
        self,
        location: ResolvedFileRef | StorageModel | str | Path,
        *,
        cloud: _CloudSource | None = None,
    ) -> ResolvedFileRef:
        """Select an exact reference, saved reference document, or publication key."""
        if isinstance(location, ResolvedFileRef):
            return location
        if isinstance(location, (str, Path)):
            path = Path(location)
            if path.is_absolute():
                path = path.relative_to(self.repository_root)
            key = validate_repo_rel_path(
                location
                if isinstance(location, str) and not Path(location).is_absolute()
                else path.as_posix()
            )
            if key.endswith((".ref.json", ".json.resolved")):
                document = resolve_path(self.repository_root, key, operation="read")
                return ResolvedFileRef.model_validate_json(document.read_bytes())
            refs = self.registry.references_at(key)
            refs.update(file_records(self.discovery_clients(), key))
            if not refs:
                raise LocalStoreError(f"publication not found: {key}")
            if len(refs) != 1:
                matches = "\n".join(sorted(ref.model_dump_json() for ref in refs))
                raise LocalStoreError(
                    f"ambiguous publication path: {key}; "
                    f"select an exact reference:\n{matches}"
                )
            return refs.pop()
        if isinstance(location, GitFileRef):
            raise TypeError("Git source retrieval remains with its Git reader")
        source = snapshot_for(location)
        for member in self._snapshot_record(source, cloud=cloud).inventory.source_files:
            if member.path == location.path:
                reference = resolve_snapshot_file_ref(source, member)
                self.hold(reference)
                return reference
        raise LocalStoreError("immutable file is outside the snapshot inventory")

    def resolve(
        self,
        reference: ResolvedFileRef | StorageModel | str | Path,
        *,
        cloud: _CloudSource | None = None,
    ) -> Path:
        """Find and verify the selected file's local path."""
        resolved = self._resolve(
            self.reference(reference, cloud=cloud), as_bytes=False, cloud=cloud
        )
        assert isinstance(resolved, Path)
        return resolved

    def read(
        self,
        reference: ResolvedFileRef | StorageModel | str | Path,
        *,
        cloud: _CloudSource | None = None,
    ) -> bytes:
        """Read the selected file and verify its byte count and SHA-256."""
        return self.read_resolved(reference, cloud=cloud)[0]

    def read_resolved(
        self,
        reference: ResolvedFileRef | StorageModel | str | Path,
        *,
        cloud: _CloudSource | None = None,
    ) -> tuple[bytes, Path]:
        """Read verified bytes and their local path."""
        resolved = self._resolve(
            self.reference(reference, cloud=cloud), as_bytes=True, cloud=cloud
        )
        assert isinstance(resolved, tuple)
        return resolved

    def _check_git_reference(self, reference: ResolvedFileRef) -> None:
        """Require a proven commit/path binding before reusing bytes by content hash."""
        if not isinstance(reference.stored_at, GitFileRef):
            return
        proof = self.registry.git_file_proof(reference.stored_at)
        if proof is None:
            raise VerificationError(
                "Git source has no verified commit and path binding"
            )
        if (proof.reference.sha256, proof.reference.bytes) != (
            reference.sha256,
            reference.bytes,
        ):
            raise VerificationError(
                "Git source identity differs from its commit and path"
            )

    def cached_read(self, reference: ResolvedFileRef) -> tuple[bytes, Path] | None:
        """Read cached bytes if their byte count and SHA-256 match the reference."""
        self.hold(reference)
        self._check_git_reference(reference)
        source = snapshot_for(reference.stored_at)
        if not isinstance(source, GitSource) and (
            reference.snapshot_member()
            not in self._snapshot_record(source).inventory.source_files
        ):
            raise VerificationError("resolved file differs from its snapshot inventory")
        raw = self.downloads.read(reference)
        if raw is None:
            return None
        path = self.downloads.path(reference)
        self.record_path(reference, path)
        return raw, path

    def cache_verified_bytes(self, reference: ResolvedFileRef, raw: bytes) -> Path:
        """Store bytes that the caller has already checked against the reference."""
        self.hold(reference)
        self.downloads.write(reference, raw)
        path = self.downloads.path(reference)
        self.record_path(reference, path)
        return path

    def _download(
        self,
        reference: ResolvedFileRef,
        remote: ResolvedFileRef,
        cloud: ViperCloud,
        cache: VerifiedObjectCache,
    ) -> Path:
        """Download one verified file and record its cloud address."""
        if (reference.sha256, reference.bytes) != (remote.sha256, remote.bytes):
            raise VerificationError("cloud file differs from the requested identity")
        self.hold(reference)
        temporary = cache.temporary_path(reference)
        try:
            if isinstance(cloud.provider, HuggingFaceProvider):
                cloud.provider.stream_files = True
            restored = cloud.fetch_to_path(remote, temporary)
            installed = cache.adopt_verified_path(reference, restored)
        finally:
            temporary.unlink(missing_ok=True)
        self._synchronize_parent(installed)
        if not self.task_owned_cache and isinstance(
            remote.stored_at, (GcsFileRef, HuggingFaceFileRef)
        ):
            self.registry.register_verified_file(remote)
        return installed

    def _resolve(
        self,
        reference: ResolvedFileRef,
        *,
        as_bytes: bool,
        cloud: _CloudSource | None,
        local_only: bool = False,
    ) -> tuple[bytes, Path] | Path:
        """Read a local file or download and verify a cloud copy."""
        self.hold(reference)
        self._check_git_reference(reference)
        location = reference.stored_at
        source = snapshot_for(location)
        git_source = isinstance(source, GitSource)
        if isinstance(source, GitSource):
            record = None
        else:
            record = (
                self._local_snapshot(source, discover=not local_only)
                if isinstance(source, LocalStageResultSnapshotRef)
                else self.registry.snapshot(source)
            )
            if record is None and not local_only:
                record = self._snapshot_record(source, cloud=cloud)
        member = reference.snapshot_member()
        failure: VerificationError | None = None
        if record is not None and member not in record.inventory.source_files:
            raise VerificationError("resolved file differs from its snapshot inventory")
        aliases = sorted(
            ()
            if self.task_owned_cache
            and not isinstance(source, (LocalStageResultSnapshotRef, GitSource))
            else self.registry.locations(reference)
            if record is None
            else record.locations.get(member.path, ()),
            key=lambda alias: alias.custody == "cache",
        )
        for alias in aliases:
            if alias.retired:
                continue
            try:
                path = resolve_path(self.repository_root, alias.path, operation="read")
                status = path.stat()
                if (status.st_dev, status.st_ino) != alias.observed_stat[:2]:
                    continue
                observed = LocalSource.observation(status)
                result = (
                    (VerifiedObjectCache.read_path(reference, path), path)
                    if as_bytes
                    else VerifiedObjectCache.verify_path(reference, path)
                )
                if observed != alias.observed_stat and record is not None:
                    self.registry.record_materialization(
                        source, member, path, custody=alias.custody
                    )
                self.record_path(reference, path)
                return result
            except (FileNotFoundError, PathError):
                continue
            except VerificationError as error:
                if alias.custody != "cache":
                    raise
                failure = error
        cache = (
            self._objects
            if isinstance(source, LocalStageResultSnapshotRef)
            and not self.task_owned_cache
            else self.downloads
        )
        cached = cache.read(reference) if as_bytes else cache.verified_path(reference)
        if cached is not None:
            if not self.task_owned_cache and record is not None:
                self.registry.record_materialization(
                    source, member, cache.path(reference), custody="cache"
                )
            self.record_path(reference, cache.path(reference))
            if isinstance(cached, bytes):
                return cached, cache.path(reference)
            return cached
        if (
            self.allow_foreign_local
            and isinstance(source, LocalStageResultSnapshotRef)
            and (source.workspace != self.repository_root or source.store != self.store)
        ):
            try:
                original = local_artifact_store(source, targets=self.targets)
                original.hold(reference)
                return original._resolve(
                    reference, as_bytes=as_bytes, cloud=None, local_only=True
                )
            except (OSError, LocalStoreError):
                pass
        if local_only:
            if failure is not None:
                raise failure
            raise LocalStoreError("registered local payload is unavailable")
        candidates: list[
            tuple[
                ResolvedFileRef,
                StageResultSnapshotRef | GitSource | None,
                SnapshotFileRef,
            ]
        ] = []
        original_cloud = not isinstance(
            source, (LocalStageResultSnapshotRef, GitSource)
        )
        bind_original = record is not None and not git_source
        backings = (
            self.registry.backings(source, identity=reference)
            if not self.task_owned_cache
            or isinstance(source, (LocalStageResultSnapshotRef, GitSource))
            else ()
        )
        for copy in backings:
            if copy.published is None:
                continue
            for remote_member in copy.expected.files:
                if (remote_member.sha256, remote_member.bytes) == (
                    reference.sha256,
                    reference.bytes,
                ):
                    candidates.append(
                        (
                            resolve_snapshot_file_ref(copy.published, remote_member),
                            source if bind_original else copy.source,
                            member if bind_original else remote_member,
                        )
                    )
                    break
        for remote in self.registry.file_backings(reference):
            remote_member = remote.snapshot_member()
            candidates.append(
                (
                    remote,
                    source if bind_original else None,
                    member if bind_original else remote_member,
                )
            )

        def downloads() -> Iterator[
            tuple[
                ResolvedFileRef,
                StageResultSnapshotRef | GitSource | None,
                SnapshotFileRef,
                bool,
                SnapshotCopy | None,
            ]
        ]:
            """Try registered proofs before querying discovery."""
            seen: set[ResolvedFileRef] = set()
            for remote, binding_source, binding_member in candidates:
                if remote not in seen:
                    seen.add(remote)
                    yield remote, binding_source, binding_member, False, None
            if original_cloud and reference not in seen:
                seen.add(reference)
                yield reference, source, member, False, None
            for remote, copy in self._discovered_remotes(reference):
                if remote not in seen:
                    seen.add(remote)
                    yield remote, source, member, True, copy

        restore_error: Exception | None = None
        for download, binding_source, binding_member, discovered, copy in downloads():
            try:
                service = self._cloud(
                    download.stored_at, cloud if download == reference else None
                )
                if discovered:
                    self._check_remote_member(download, copy, service)
                installed = self._download(reference, download, service, cache)
            except (OSError, ViperCloudError, VerificationError) as error:
                restore_error = error
                continue
            if not self.task_owned_cache:
                if binding_source is None:
                    if isinstance(download.stored_at, GitFileRef):
                        raise VerificationError("download source is not a cloud file")
                    binding_source = snapshot_for(download.stored_at)
                    self._snapshot_record(binding_source, cloud=service)
                self.registry.record_materialization(
                    binding_source, binding_member, installed, custody="cache"
                )
            self.record_path(reference, installed)
            return (installed.read_bytes(), installed) if as_bytes else installed
        if restore_error is not None:
            raise restore_error
        if failure is not None:
            raise failure
        raise LocalStoreError("registered local payload is unavailable")

    def cloud_target(
        self,
        location: CloudReference,
        *,
        error_type: type[Exception] = StorageConfigurationError,
    ) -> PublicationTarget | None:
        """Choose credentials for the cloud reference."""
        session = current_session()
        targets = self.targets or (() if session is None else session.targets)
        repository = ViperCloud._repository_for(location)
        for target in targets:
            if target.repository == repository:
                return target
        if isinstance(location, (GcsFileRef, GcsStageResultSnapshotRef)) and any(
            target.gcp_service_account is not None for target in targets
        ):
            raise error_type("cloud source has no matching attached target")
        return None

    def _cloud(
        self,
        location: StorageModel | CloudStageResultSnapshotRef,
        cloud: _CloudSource | None = None,
    ) -> ViperCloud:
        """Get the cloud client for a reference."""
        if cloud is not None:
            return cloud() if callable(cloud) else cloud
        if not isinstance(
            location,
            (
                GcsFileRef,
                HuggingFaceFileRef,
                GcsStageResultSnapshotRef,
                HuggingFaceStageResultSnapshotRef,
            ),
        ):
            raise TypeError("reference is not cloud-backed")
        target = self.cloud_target(location)
        for selected, service in self._discovery_clients or ():
            if selected.repository == ViperCloud._repository_for(location) and (
                target is None or selected == target
            ):
                return service
        if target is not None:
            return ViperCloud.for_target(self.repository_root, target)
        if isinstance(
            location, (GcsStageResultSnapshotRef, HuggingFaceStageResultSnapshotRef)
        ):
            return ViperCloud.for_snapshot(self.repository_root, location)
        if isinstance(location, (GcsFileRef, HuggingFaceFileRef)):
            return ViperCloud.for_reference(self.repository_root, location)
        raise TypeError("reference is not cloud-backed")


def local_artifact_store(
    location: LocalFileRef | LocalStageResultSnapshotRef,
    *,
    targets: tuple[PublicationTarget, ...] = (),
) -> ArtifactStore:
    """Open the store named in the original local reference."""
    if (scope := local_scope_root()) is not None:
        store = location.store if location.workspace == scope else ".viper/store"
        return ArtifactStore(scope, store, targets=targets)
    return ArtifactStore(location.workspace, location.store, targets=targets)


class LocalSnapshotPublisher:
    """Save stage records and their files in the local store."""

    def __init__(self, root: Path):
        """Choose the workspace and its local store."""
        self.root = root.resolve(strict=True)
        self.store = ArtifactStore(self.root)

    def publish(
        self,
        *,
        resolved_stage_path: RelPath,
        resolved_stage: bytes,
        files: Mapping[RelPath, Path],
    ) -> tuple[LocalStageResultSnapshotRef, tuple[SnapshotFileRef, ...]]:
        """Save a stage snapshot, retaining original files inside a workflow."""
        return self.store.capture(
            {resolved_stage_path: resolved_stage, **files}, path_custody="output"
        )

    def publish_reuse(
        self,
        *,
        resolved_stage_path: RelPath,
        resolved_stage: bytes,
        source_snapshot: StageResultSnapshotRef,
        files: Mapping[RelPath, SnapshotFileRef],
        source_bytes: Mapping[RelPath, PublicationSource],
    ) -> LocalStageResultSnapshotRef:
        """Reuse checked local files while preserving their existing ownership."""
        payload: dict[RelPath, PublicationSource] = {
            resolved_stage_path: resolved_stage
        }
        for target_path, member in files.items():
            if target_path == resolved_stage_path:
                raise StorageConfigurationError("reused file replaces resolved stage")
            source = source_bytes[target_path]
            actual = source_file(self.root, member.path, source)
            if (actual.sha256, actual.bytes) != (member.sha256, member.bytes):
                raise StorageConfigurationError("reused snapshot file identity changed")
            payload[target_path] = source
        return self.store.capture(payload, path_custody="cache")[0]


def _parse_storage_destination(value: object) -> StorageDestination:
    """Read the configured storage destination."""
    if value == "local":
        return LocalStorageDestination()
    if not isinstance(value, str) or not value.startswith("viper://"):
        raise StorageConfigurationError("storage destination is invalid")
    address = value.removeprefix("viper://")
    if any(token in address for token in ("?", "#")):
        raise StorageConfigurationError("storage destination is invalid")
    parts = address.split("/")
    if len(parts) != 2 or not all(parts):
        raise StorageConfigurationError("storage destination is invalid")
    owner, workspace = (part.replace("-", "_") for part in parts)
    try:
        return ViperCloudDestination(owner=owner, workspace=workspace)
    except ValidationError as error:
        raise StorageConfigurationError("storage destination is invalid") from error


def load_storage_settings(root: Path | None = None) -> StorageSettings:
    """Read storage settings from the selected workspace's viper.toml."""
    root = _storage_root(root)
    try:
        marker = resolve_path(root, "viper.toml", operation="read")
        document = tomllib.loads(marker.read_text(encoding="utf-8"))
        storage = document.get("storage", {})
        if not isinstance(storage, dict):
            raise StorageConfigurationError("storage table is invalid")
        payload = dict(storage)
        payload["destination"] = _parse_storage_destination(
            payload.get("destination", "local")
        )
        repository = document.get("viper_cloud")
        if repository is not None and not isinstance(repository, dict):
            raise StorageConfigurationError("viper_cloud table is invalid")
        payload["repository"] = repository
        return StorageSettings.model_validate(payload)
    except (OSError, PathError, tomllib.TOMLDecodeError, ValidationError) as error:
        raise StorageConfigurationError("storage settings are invalid") from error


def _check_destination(
    owner: PublicationSession, destination: StorageDestination
) -> None:
    """Reject a destination that changes an active workflow's targets."""
    if isinstance(destination, LocalStorageDestination):
        matches = not owner.targets
    else:
        matches = bool(owner.targets) and all(
            target.destination == destination for target in owner.targets
        )
    if not matches:
        raise PublicationError("active workflow changes publication destinations")


@contextmanager
def workflow(
    root: Path | None = None,
    *,
    destination: StorageDestination | None = None,
    session: PublicationSession | None = None,
    targets: tuple[PublicationTarget, ...] | None = None,
) -> Generator[PublicationSession, None, None]:
    """Own publication in the selected workspace using its configured destination.

    Override the destination when opening a workflow. Nested calls inherit the
    owning workspace and its complete target set.
    """
    owner = session or current_session()
    root = _storage_root(root, session=owner)
    if destination is not None and targets is not None:
        raise PublicationError("select a destination or explicit targets, not both")
    if owner is not None:
        if owner.root != root:
            raise PublicationError("nested workflow belongs to another workspace")
        if destination is not None:
            _check_destination(owner, destination)
        if targets is not None and targets != owner.targets:
            raise PublicationError("nested workflow changes publication destinations")
        targets = owner.targets
    elif targets is None:
        targets = ()
        if not isinstance(destination, LocalStorageDestination):
            settings = load_storage_settings(root)
            selected_destination = destination or settings.destination
            if isinstance(selected_destination, ViperCloudDestination):
                if settings.repository is None:
                    raise StorageConfigurationError(
                        "viper_cloud repository is required"
                    )
                targets = (
                    PublicationTarget(
                        repository=settings.repository,
                        destination=selected_destination,
                    ),
                )
    with session_scope(root, targets=targets, session=session) as selected:
        if selected.before_close is None:
            selected.before_close = lambda: _publish_git_sources(root, selected)
        yield selected


def _publish_git_sources(root: Path, session: PublicationSession) -> None:
    """Queue Git source files and their membership proofs."""
    if not session.targets:
        return
    store = ArtifactStore(root, session.store, targets=session.targets)
    groups: dict[GitSource, dict[RelPath, PublicationSource]] = {}
    for reference in session.refs():
        location = reference.stored_at
        if not isinstance(location, GitFileRef):
            continue
        proof = store.registry.git_file_proof(location)
        if proof is None or (proof.reference.sha256, proof.reference.bytes) != (
            reference.sha256,
            reference.bytes,
        ):
            continue
        if git_proof_backing(store.registry, proof) is not None:
            continue
        path = store._objects.verified_path(reference)
        if path is None:
            raise VerificationError(
                "verified Git source disappeared before publication"
            )
        source = snapshot_for(location)
        files = groups.setdefault(source, {})
        files[location.path] = path
        files[proof_member_path(proof.reference)] = canonical_json_bytes(proof)
    for files in groups.values():
        store._publish(files, path_custody="cache")


def publication_status(
    operation_path: Path,
    *,
    wait: bool = False,
    timeout_seconds: float | None = None,
) -> PublicationStatus:
    """Read background publication status, optionally waiting for it to finish."""
    return read_publication_status(
        operation_path, wait=wait, timeout_seconds=timeout_seconds
    )


def retry_publication(operation_path: Path) -> PublicationStatus:
    """Retry failed uploads and return the locked transition observation."""
    return _retry_publication(operation_path)


def publication_copies(
    operation_path: Path,
    source: StageResultSnapshotRef,
    *,
    wait: bool = False,
    timeout_seconds: float | None = None,
) -> tuple[SnapshotCopy, ...]:
    """Observe verified copies of one snapshot while the workflow is still open."""
    return read_publication_copies(
        operation_path, source, wait=wait, timeout_seconds=timeout_seconds
    )


@contextmanager
def _restore_holds(
    root: Path, references: tuple[ResolvedFileRef, ...]
) -> Generator[None, None, None]:
    """Protect every imported file until its local records have been saved."""
    session = current_session()
    if session is not None:
        for reference in references:
            session.hold(reference, repository_root=root)
        yield
    else:
        with WorkflowReaders(PayloadLocks(root)) as readers:
            for reference in references:
                readers.hold(reference)
            yield


def import_publication_copies(
    root: Path,
    copies: Sequence[SnapshotCopy | Mapping[str, object]],
    *,
    targets: tuple[PublicationTarget, ...] = (),
    check_space: Callable[[int], None] | None = None,
    prepare_cloud: Callable[[ViperCloud], None] | None = None,
) -> None:
    """Restore complete portable cloud copies and retain their original references.

    Verify the full inventory and bytes before registering a new backing proof;
    keep downloaded files in the shared cache and reuse identical verified proofs.
    Optional transfer hooks enforce a dedicated budget. Workflow completion
    remains a separate operation.
    """
    root = root.resolve(strict=True)
    normalized = tuple(
        validate_snapshot_copy(SnapshotCopy.model_validate(value)) for value in copies
    )
    references = tuple(
        resolve_snapshot_file_ref(copy.source, member)
        for copy in normalized
        for member in copy.source_files
    )
    with _restore_holds(root, references):
        store = ArtifactStore(root, targets=targets)
        registry = store.registry
        for copy in normalized:
            published = copy.published
            if published is None:
                raise VerificationError(
                    "portable cloud copy has not completed publication"
                )
            repository = ViperCloud._repository_for(published)
            matched = next(
                (
                    target
                    for target in targets
                    if target.repository == repository
                    and target.destination.owner == copy.expected.owner
                    and target.destination.workspace == copy.expected.workspace
                ),
                None,
            )
            if targets and matched is None:
                raise StorageConfigurationError(
                    "publication target does not match cloud copy"
                )
            if copy in registry.backings(copy.source):
                _import_git_file_proofs(store, copy)
                continue
            cloud = (
                ViperCloud.for_target(root, matched)
                if matched is not None
                else ViperCloud.for_snapshot(root, published)
            )
            if prepare_cloud is not None:
                prepare_cloud(cloud)
            if not ViperCloud.manifest_matches(cloud, published, copy.expected):
                raise VerificationError("cloud inventory differs from its saved proof")
            locations: dict[RelPath, tuple[LocalSource, ...]] = {}
            for member in copy.source_files:
                if check_space is not None:
                    check_space(member.bytes)
                original = resolve_snapshot_file_ref(copy.source, member)
                installed = store._download(
                    original,
                    resolve_snapshot_file_ref(published, member),
                    cloud,
                    store._objects,
                )
                locations[member.path] = (store._observe(installed, custody="cache"),)
                if check_space is not None:
                    check_space(0)
            registry.register_snapshot(
                SnapshotSources(
                    inventory=SnapshotInventory(
                        source=copy.source, source_files=copy.source_files
                    ),
                    locations=locations,
                )
            )
            proof = f".viper/store/proofs/{document_digest(copy)}.json"
            registry.persist_backing(copy, proof)
            _import_git_file_proofs(store, copy)
            if check_space is not None:
                check_space(0)
            for member in copy.source_files:
                original = resolve_snapshot_file_ref(copy.source, member)
                store.record_path(original, store._objects.path(original))


def _import_git_file_proofs(store: ArtifactStore, copy: SnapshotCopy) -> None:
    """Check Git metadata against imported code before recording its source address."""
    assert copy.published is not None
    for member in copy.source_files:
        if not member.path.startswith(GIT_PROOF_PREFIX):
            continue
        key = "git:" + member.path.removeprefix(GIT_PROOF_PREFIX).removesuffix(".json")
        proof = store.registry.git_file_proof_by_key(key)
        known = (
            proof is not None
            and snapshot_file(member.path, canonical_json_bytes(proof)) == member
        )
        if not known:
            metadata = store.resolve(resolve_snapshot_file_ref(copy.published, member))
            proof = GitFileProof.model_validate_json(metadata.read_bytes())
        assert proof is not None
        if proof_member_path(proof.reference) != member.path:
            raise VerificationError("Git proof metadata has the wrong source address")
        code = next(
            (
                file
                for file in copy.source_files
                if (file.sha256, file.bytes)
                == (proof.reference.sha256, proof.reference.bytes)
            ),
            None,
        )
        if code is None:
            raise VerificationError(
                "Git proof has no matching source file in its snapshot"
            )
        if not known:
            path = store.resolve(resolve_snapshot_file_ref(copy.published, code))
            store.registry.register_git_file(proof, path.read_bytes())


def read_publication_source(root: Path, source: PublicationSource) -> bytes:
    """Read source bytes from memory or a file inside the workspace."""
    resolved = resolve_publication_source(root, source)
    return resolved if isinstance(resolved, bytes) else resolved.read_bytes()


def viper_cloud(root: Path | None = None) -> ViperCloud:
    """Create the cloud service configured for this workspace."""
    root = _storage_root(root)
    settings = load_storage_settings(root)
    if settings.repository is None:
        raise StorageConfigurationError("viper_cloud repository is required")
    return ViperCloud(root, settings.repository, progress=_gcs_progress_sink())


def _gcs_progress_sink() -> GcsProgressSink | None:
    """Choose whether to report GCS transfer progress."""
    if os.environ.get("VIPER_GCS_PROGRESS") == "0":
        return None
    return stderr_gcs_progress


class ViperCloudSnapshotPublisher:
    """Publish stage records and files to the configured cloud destination."""

    def __init__(
        self,
        root: Path,
        destination: ViperCloudDestination,
    ) -> None:
        """Choose the workspace and cloud destination."""
        self.root = root.resolve(strict=True)
        self.destination = destination
        self.cloud = viper_cloud(self.root)

    def publish(
        self,
        *,
        resolved_stage_path: RelPath,
        resolved_stage: bytes,
        files: Mapping[RelPath, Path],
    ) -> tuple[CloudStageResultSnapshotRef, tuple[SnapshotFileRef, ...]]:
        """Upload stage files and return the snapshot reference and file hashes."""
        return self.cloud.publish(
            self.destination,
            {resolved_stage_path: resolved_stage, **files},
        )

    def publish_reuse(
        self,
        *,
        resolved_stage_path: RelPath,
        resolved_stage: bytes,
        source_snapshot: StageResultSnapshotRef,
        files: Mapping[RelPath, SnapshotFileRef],
        source_bytes: Mapping[RelPath, PublicationSource],
    ) -> CloudStageResultSnapshotRef:
        """Publish checked files reused from an earlier cloud snapshot."""
        if not isinstance(
            source_snapshot,
            (GcsStageResultSnapshotRef, HuggingFaceStageResultSnapshotRef),
        ):
            raise StorageConfigurationError("cloud reuse requires a cloud snapshot")
        if resolved_stage_path in files:
            raise StorageConfigurationError("reused file replaces resolved stage")
        return self.cloud.publish_reuse(
            destination=self.destination,
            resolved_stage_path=resolved_stage_path,
            resolved_stage=resolved_stage,
            source_snapshot=source_snapshot,
            files=files,
            source_bytes={
                name: read_publication_source(self.root, source)
                for name, source in source_bytes.items()
            },
        )


def create_snapshot_publisher(
    root: Path,
    destination: StorageDestination,
) -> SnapshotPublisher:
    """Choose local capture in a workflow or the configured synchronous publisher."""
    session = current_session()
    if isinstance(destination, LocalStorageDestination) or (
        session is not None and session.root == root.resolve(strict=True)
    ):
        return LocalSnapshotPublisher(root)
    return ViperCloudSnapshotPublisher(root, destination)


def bind_run_destination(
    root: Path,
    run_id: RunId,
    destination: StorageDestination,
) -> StorageDestination:
    """Save the run's destination and reject a later change."""
    relative = f".viper/workspaces/{run_id}/storage-destination.json"
    try:
        target = resolve_path(root, relative, operation="write")
    except PathError as error:
        raise StorageConfigurationError(
            "storage destination path is invalid"
        ) from error
    target.parent.mkdir(parents=True, exist_ok=True)
    raw = canonical_json_bytes(destination)

    descriptor, temporary_name = tempfile.mkstemp(
        dir=target.parent,
        prefix=f".{target.name}.",
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as temporary_file:
            temporary_file.write(raw)
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
        try:
            os.link(temporary, target)
        except FileExistsError:
            pass
    finally:
        temporary.unlink(missing_ok=True)

    try:
        stored = TypeAdapter(StorageDestination).validate_json(target.read_bytes())
    except (OSError, ValidationError) as error:
        raise StorageConfigurationError("stored run destination is invalid") from error
    if stored != destination:
        raise StorageConfigurationError("storage_destination_changed")
    return stored


def snapshot_file(path: RelPath, raw: bytes) -> SnapshotFileRef:
    """Record a file's path, byte count and SHA-256."""
    return SnapshotFileRef(
        path=path,
        sha256=hashlib.sha256(raw).hexdigest(),
        bytes=len(raw),
    )
