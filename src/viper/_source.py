"""Read the source and saved output files needed to execute a run."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Generator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from threading import RLock
from types import TracebackType
from typing import BinaryIO, Self
from weakref import finalize

import viper._subprocess as subprocess

from ._cloud import ViperCloudError
from ._file_identity import VerifiedFiles, verification_scope
from ._git_proof import GitFileProof, capture_git_file_proof, verify_git_file_proof
from ._offload import current_session
from ._schema import RelPath
from ._storage_locks import PayloadLocks, WorkflowReaders
from ._verification.storage import fetch_git_file_bytes
from ._verified_cache import (
    VerifiedObjectCache,
    verify_resolved_file_bytes,
)
from .artifact_values import FileObservation, open_file
from .cloud import CloudReference, ViperCloud
from .evidence import VerificationError, VerificationPolicy, VerifiedProducerRun
from .references import (
    GitFileRef,
    LocalStageResultSnapshotRef,
    ResolvedFileRef,
    RunFile,
    SnapshotFileRef,
    StageResultSnapshotRef,
    StorageRef,
    StoredFile,
    _FileIdentity,
    is_local_file,
    same_git_repository,
)
from .repository import read_local_git_source, read_source, resolve_root
from .storage import (
    ArtifactStore,
    LocalStoreError,
    local_artifact_store,
)


def run_git(repository_root: Path, *arguments: str) -> bytes:
    """Read Git data from the selected repository."""
    try:
        return subprocess.run(
            ("git", "-C", str(repository_root), *arguments),
            check=True,
            capture_output=True,
        ).stdout
    except (FileNotFoundError, subprocess.CalledProcessError) as exc:
        raise VerificationError("local Git evidence could not be read") from exc


def run_source_policy(
    checkout: Path | None, trusted_source_repositories: frozenset[str] | None
) -> tuple[VerificationPolicy, Path | None]:
    """Use only the caller's checkout history unless trust is explicit."""
    if trusted_source_repositories is not None:
        return VerificationPolicy(trusted_source_repositories), None
    try:
        local = resolve_root(checkout)
        repository = str(read_source(local).repository)
    except (OSError, ValueError) as exc:
        raise VerificationError(
            "run verification requires a local Git workspace or explicit source trust"
        ) from exc
    return VerificationPolicy(frozenset({repository})), local


class RunFetcher:
    """Read files and remember checks already completed during this execution."""

    def __init__(
        self,
        repository_root: Path,
        store: ArtifactStore,
        source_repository: str,
        *,
        cache_root: Path | None = None,
        local_source: Path | None = None,
    ) -> None:
        """Set up file access for one execution.

        cache_root keeps temporary transfer files separate from shared storage.
        Files used by this fetcher must stay unchanged until the execution ends.
        A new fetcher checks existing files again.
        """
        self.repository_root = repository_root.resolve()
        if (
            not store.allow_foreign_local
            and store.repository_root != self.repository_root
        ):
            raise ValueError("scoped file store belongs to another workspace")
        self.store = store
        self.source_repository = source_repository
        self._local_source = local_source
        self.cache_root = (
            cache_root or self.repository_root / ".viper/cache"
        ).resolve()
        if not self.cache_root.is_relative_to(self.repository_root):
            raise ValueError("file cache must be inside the workspace")
        self._authenticated_files: set[GitFileRef] = set()
        self._local_git_roots: set[Path] = set()
        self._git_objects: dict[tuple[Path, str, str], bytes] = {}
        self._external_git_checkout_root = self.cache_root / "git-checkouts"
        if self.cache_root != self.repository_root / ".viper/cache":
            self.store = ArtifactStore(
                store.repository_root,
                store.store,
                cache_root=self.cache_root / "verified-objects",
                targets=store.targets,
                allow_foreign_local=store.allow_foreign_local,
            )
        self._verified_paths: dict[ResolvedFileRef, Path] = {}
        self._checked_files: VerifiedFiles = {}
        self._verified_producers: dict[
            tuple[RunFile, VerificationPolicy],
            VerifiedProducerRun,
        ] = {}
        self._prepare_cloud: Callable[[ViperCloud], None] | None = None
        self._reader_stack = ExitStack()
        self._reader_holds: dict[tuple[Path, RelPath], WorkflowReaders] = {}
        self._reader_mutex = RLock()
        self._reader_closed = False
        self._reader_finalizer = finalize(self, self._reader_stack.close)

    def close(self) -> None:
        """Release standalone reader protection when the fetcher closes."""
        with self._reader_mutex:
            self._reader_closed = True
            self._reader_finalizer()
            self._reader_holds.clear()
            self._checked_files.clear()

    def __enter__(self) -> Self:
        """Use this fetcher until the surrounding verification finishes."""
        if self._reader_closed:
            raise RuntimeError("run fetcher is already closed")
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        """Release this fetcher's standalone reader holds."""
        self.close()

    def _reader_hold(
        self, reference: ResolvedFileRef, root: Path, store: RelPath
    ) -> None:
        """Protect the file until its workflow or standalone fetcher closes."""
        with self._reader_mutex:
            if self._reader_closed:
                raise RuntimeError("run fetcher is already closed")
            session = current_session()
            if session is not None:
                session.hold(reference, repository_root=root, store=store)
                return
            key = (root, store)
            readers = self._reader_holds.get(key)
            if readers is None:
                readers = self._reader_stack.enter_context(
                    WorkflowReaders(PayloadLocks(root, store))
                )
                self._reader_holds[key] = readers
            readers.hold(reference)

    def _cloud_service(self, reference: CloudReference) -> ViperCloud:
        """Reuse a cloud client while honoring any explicitly attached identity."""
        cloud = self.store._cloud(
            reference, root=self.repository_root, error_type=ValueError
        )
        if self._prepare_cloud is not None:
            self._prepare_cloud(cloud)
        elif self.cache_root != self.repository_root / ".viper/cache":
            cloud.provider.configure_fetch(cache_dir=self.cache_root / "hub")
        return cloud

    def _hold(self, reference: ResolvedFileRef) -> None:
        """Protect a file before returning a remembered or newly resolved path."""
        self._reader_hold(reference, self.store.repository_root, self.store.store)
        location = reference.stored_at
        if (
            self.store.allow_foreign_local
            and is_local_file(location)
            and (
                location.snapshot.workspace != self.store.repository_root
                or location.snapshot.store != self.store.store
            )
            and location.snapshot.workspace.is_dir()
        ):
            self._reader_hold(
                reference, location.snapshot.workspace, location.snapshot.store
            )

    def _record_path(self, reference: ResolvedFileRef, path: Path) -> None:
        """Record the checked physical file and its original source workspace."""
        if self.store.allow_foreign_local and is_local_file(reference.stored_at):
            self._local_git_roots.add(reference.stored_at.snapshot.workspace)
        if current_session() is None:
            return
        if path.is_relative_to(self.store.repository_root):
            self.store.record_path(reference, path)
        elif self.store.allow_foreign_local and is_local_file(reference.stored_at):
            local_artifact_store(reference.stored_at).record_path(reference, path)

    def _local_git_file(
        self, location: GitFileRef, *, authenticate: bool = False
    ) -> tuple[Path, bytes]:
        """Try this checkout and matching original producer checkouts."""
        roots = (
            [self.repository_root]
            if authenticate
            or same_git_repository(location.repository, self.source_repository)
            else []
        )
        roots.extend(sorted(self._local_git_roots - {self.repository_root}))
        for root in roots:
            try:
                if authenticate:
                    return root, read_local_git_source(root, location)
                if root != self.repository_root and (
                    not same_git_repository(
                        read_source(root).repository, location.repository
                    )
                ):
                    continue
                return root, run_git(root, "show", f"{location.commit}:{location.path}")
            except (OSError, ValueError):
                continue
        raise VerificationError("local Git evidence could not be read")

    def _actual_git_file(
        self, location: GitFileRef, *, authenticate: bool = False
    ) -> tuple[Path, bytes]:
        """Read Git itself before accepting an unproved file coordinate."""
        if self._local_source is not None:
            try:
                return self._local_source, read_local_git_source(
                    self._local_source, location
                )
            except (OSError, ValueError) as exc:
                raise VerificationError(
                    "source requires the pinned local Git history"
                ) from exc
        try:
            return self._local_git_file(location, authenticate=authenticate)
        except VerificationError:
            if not authenticate and same_git_repository(
                location.repository, self.source_repository
            ):
                raise
        checkout_identity = hashlib.sha256(
            f"{location.repository}\0{location.commit}".encode()
        ).hexdigest()
        checkout = self._external_git_checkout_root / checkout_identity
        return checkout, fetch_git_file_bytes(location, checkout=checkout)

    def _git_object(self, root: Path, kind: str, oid: str) -> bytes:
        """Reuse the immutable commit and tree objects read during this execution."""
        key = (root, kind, oid)
        if key not in self._git_objects:
            self._git_objects[key] = run_git(root, "cat-file", kind, oid)
        return self._git_objects[key]

    def _restore_git_payload(self, proof: GitFileProof) -> tuple[bytes, Path]:
        """Recover missing bytes using the original Git membership proof."""
        reference = proof.reference
        location = reference.stored_at
        try:
            _, raw = self._local_git_file(location)
        except VerificationError:
            try:
                if self.store.discover_git(location) is not None:
                    return self.store.read_resolved(reference)
            except (OSError, ViperCloudError):
                pass
            _, raw = self._actual_git_file(location)
        verify_git_file_proof(proof, raw)
        return raw, self.store.cache_verified_bytes(reference, raw)

    def _git_file(
        self, location: GitFileRef, *, authenticate: bool = False
    ) -> tuple[bytes, Path]:
        """Resolve only bytes proved to belong to this pinned Git address."""
        try:
            proof = self.store.registry.git_file_proof(location)
            if self._local_source is not None:
                # A cached proof or a matching URL cannot authorize new source.
                authenticate = (
                    location not in self._authenticated_files or proof is None
                )
            fetched = (
                self._actual_git_file(location, authenticate=True)
                if authenticate
                else None
            )
            if proof is None and fetched is None:
                try:
                    fetched = self._local_git_file(location)
                except VerificationError:
                    try:
                        proof = self.store.discover_git(location)
                    except (OSError, ViperCloudError):
                        proof = None
                    if proof is None:
                        fetched = self._actual_git_file(location)
            if fetched is not None:
                root, raw = fetched
                reference = ResolvedFileRef[GitFileRef](
                    stored_at=location,
                    sha256=hashlib.sha256(raw).hexdigest(),
                    bytes=len(raw),
                )
                proof = capture_git_file_proof(
                    reference, lambda kind, oid: self._git_object(root, kind, oid)
                )
                self.store.registry.register_git_file(proof, raw)
                self._hold(reference)
                path = self.store.cache_verified_bytes(reference, raw)
                if authenticate:
                    self._authenticated_files.add(location)
            else:
                assert proof is not None
                reference = proof.reference
                self._hold(reference)
                try:
                    raw, path = self.store.read_resolved(reference)
                except (LocalStoreError, OSError, ViperCloudError, VerificationError):
                    raw, path = self._restore_git_payload(proof)
                verify_git_file_proof(proof, raw)
        except VerificationError:
            raise
        except (OSError, ValueError) as error:
            raise VerificationError(
                "Git file address or membership proof is invalid"
            ) from error
        self._record_path(reference, path)
        self._verified_paths[reference] = path
        return raw, path

    def read_executable_source(
        self, location: GitFileRef, policy: VerificationPolicy
    ) -> bytes:
        """Read executable code from the approved repository's pinned commit."""
        if not policy.permits_source(location.repository):
            raise VerificationError("executable source requires explicit approval")
        if location not in self._authenticated_files:
            try:
                raw, _ = self._git_file(location, authenticate=True)
            except VerificationError as error:
                raise VerificationError(
                    "executable source requires the pinned commit in Git"
                ) from error
            return raw
        return self(location)

    def _route(
        self, location: StorageRef | StageResultSnapshotRef
    ) -> tuple[ArtifactStore, Callable[[], ViperCloud] | None]:
        """Choose the same local store and deferred cloud service for ordinary reads."""
        if isinstance(location, GitFileRef):
            raise TypeError("Git reads require their membership proof")
        if isinstance(location, StoredFile):
            location = location.snapshot
        if isinstance(location, LocalStageResultSnapshotRef):
            return self.store, None
        return self.store, lambda: self._cloud_service(location)

    def __call__(self, location: StorageRef) -> bytes:
        """Read a file from the location recorded in its reference."""
        if isinstance(location, GitFileRef):
            return self._git_file(location)[0]
        store, cloud = self._route(location)
        return self.read(store.reference(location, cloud=cloud))

    def _access(self, reference: ResolvedFileRef, *, as_bytes: bool) -> bytes | Path:
        """Hold a checked file before reading or returning its materialized path."""
        self._hold(reference)
        with verification_scope(self._checked_files):
            path = self._verified_paths.get(reference)
            if path is not None:
                result = (
                    VerifiedObjectCache.read_path(reference, path)
                    if as_bytes
                    else VerifiedObjectCache.verify_path(reference, path)
                )
            else:
                store, cloud = self._route(reference.stored_at)
                if as_bytes:
                    result, path = store.read_resolved(reference, cloud=cloud)
                else:
                    result = path = store.resolve(reference, cloud=cloud)
        self._record_path(reference, path)
        self._verified_paths[reference] = path
        return result

    def read(self, reference: ResolvedFileRef) -> bytes:
        """Read the file and check its byte count and SHA-256 on first use."""
        if isinstance(reference.stored_at, GitFileRef):
            raw, path = self._git_file(reference.stored_at)
            raw = verify_resolved_file_bytes(reference, raw)
            self._verified_paths[reference] = path
            return raw
        raw = self._access(reference, as_bytes=True)
        assert isinstance(raw, bytes)
        return raw

    def path(self, reference: ResolvedFileRef) -> Path:
        """Return a local path after checking the file on first use."""
        if isinstance(reference.stored_at, GitFileRef):
            self.read(reference)
            return self._verified_paths[reference]
        path = self._access(reference, as_bytes=False)
        assert isinstance(path, Path)
        return path

    def observe_path(self, reference: _FileIdentity, path: Path) -> FileObservation:
        """Reuse verification within this fetcher's active reader lifetime."""
        with verification_scope(self._checked_files):
            return VerifiedObjectCache.observe_path(reference, path)

    @contextmanager
    def open(self, reference: ResolvedFileRef) -> Generator[BinaryIO]:
        """Open checked bytes while this fetcher's reader protection is active."""
        # path() acquires the existing workflow/standalone reader hold before
        # materializing anything. Do not expose a filename through the stream.
        path = self.path(reference)
        with open_file(
            path, expected=reference, observation=self.observe_path(reference, path)
        ) as stream:
            yield stream

    def remember_path(self, reference: ResolvedFileRef, path: Path) -> None:
        """Remember a file whose byte count and SHA-256 were checked during publication.

        The caller must pass the published file or its unchanged upload source.
        Its bytes must still match the reference.
        """
        if isinstance(reference.stored_at, GitFileRef):
            self.read(reference)
            return
        if not self.store.allow_foreign_local:
            # A caller-provided materialization is not an authority for scoped access.
            self.path(reference)
            return
        self._hold(reference)
        self.observe_path(reference, path)
        self._record_path(reference, path)
        self._verified_paths[reference] = path

    def read_verified_producer(
        self,
        reference: RunFile,
        policy: VerificationPolicy,
    ) -> VerifiedProducerRun | None:
        """Return a producer run already verified during this execution."""
        self._hold(reference)
        return self._verified_producers.get((reference, policy))

    def remember_verified_producer(
        self,
        reference: RunFile,
        policy: VerificationPolicy,
        producer: VerifiedProducerRun,
    ) -> None:
        """Remember a verified producer run for later reads in this execution."""
        self._hold(reference)
        self._verified_producers[(reference, policy)] = producer

    def snapshot_files(
        self, snapshot: StageResultSnapshotRef
    ) -> tuple[SnapshotFileRef, ...]:
        """List every snapshot file with its byte count and SHA-256."""
        store, cloud = self._route(snapshot)
        return store.snapshot_files(snapshot, cloud=cloud)

    def list_snapshot_files(
        self,
        snapshot: StageResultSnapshotRef,
    ) -> tuple[RelPath, ...]:
        """Return the snapshot's complete list of file paths."""
        return tuple(file.path for file in self.snapshot_files(snapshot))


def resolve_git_file(
    fetcher: RunFetcher,
    location: GitFileRef,
) -> ResolvedFileRef[GitFileRef]:
    """Read a file at a fixed Git commit and record its byte count and SHA-256."""
    raw = fetcher(location)
    return ResolvedFileRef[GitFileRef](
        sha256=hashlib.sha256(raw).hexdigest(),
        bytes=len(raw),
        stored_at=location,
    )
