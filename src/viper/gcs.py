"""Store sealed VIPER revisions in Google Cloud Storage."""

from __future__ import annotations

import hashlib
import sys
import tempfile
from collections.abc import Callable, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path, PurePosixPath
from typing import Literal

from google.api_core.exceptions import GoogleAPIError, NotFound, PreconditionFailed
from google.cloud import storage
from google.cloud.storage import transfer_manager
from google.resumable_media.common import DataCorruption
from pydantic import Field, ValidationError
from requests import RequestException

from ._cloud import (
    PublicationSource,
    RevisionManifest,
    ViperCloudDestination,
    ViperCloudError,
    ViperCloudProvider,
    canonical_json_bytes,
    discovery_root,
    resolve_publication_source,
    restore_path,
)
from ._schema import SHA256, ProtocolModel, RelPath, validate_repo_rel_path
from .ids import HumanId
from .references import (
    CloudFileRef,
    CloudStageResultSnapshotRef,
    GcsFileRef,
    GcsStageResultSnapshotRef,
    SnapshotFileRef,
)

GCS_OPERATION_TIMEOUT_SECONDS: int = 300
GCS_MAX_WORKERS: int = 16
GCS_SLICED_FETCH_MIN_BYTES: int = 64 * 1024 * 1024
GCS_SLICED_FETCH_CHUNK_BYTES: int = 16 * 1024 * 1024
GCS_SLICED_FETCH_MAX_WORKERS: int = GCS_MAX_WORKERS
GCS_RANGE_FETCH_READ_TIMEOUT_SECONDS: int = 60

GcsProgressPhase = Literal[
    "manifest_cache_hit",
    "manifest_load_start",
    "manifest_load_done",
    "upload_start",
    "upload_done",
    "upload_reuse",
    "copy_start",
    "copy_done",
    "copy_reuse",
    "seal_start",
    "seal_done",
    "fetch_start",
    "fetch_done",
    "stream_fetch_start",
    "stream_fetch_sliced_start",
    "stream_fetch_sliced_done",
    "stream_fetch_python_start",
    "stream_fetch_python_done",
    "stream_fetch_done",
    "verify_start",
    "verify_done",
]


class GcsProgressEvent(ProtocolModel):
    """Describe one GCS operation boundary for publication and restore diagnostics."""

    phase: GcsProgressPhase = Field(description="GCS operation phase.")
    bucket: str = Field(description="GCS bucket used by the operation.")
    key: str = Field(description="GCS object key used by the operation.")
    owner: HumanId | None = Field(default=None, description="Logical Viper owner.")
    workspace: HumanId | None = Field(
        default=None,
        description="Logical Viper workspace.",
    )
    revision: SHA256 | None = Field(
        default=None,
        description="Content-derived Viper revision when known.",
    )
    path: RelPath | None = Field(
        default=None,
        description="Repository-relative artifact path when known.",
    )
    source_key: str | None = Field(
        default=None,
        description="Source GCS object key for server-side copies.",
    )
    bytes: int | None = Field(default=None, description="Expected object byte count.")
    file_count: int | None = Field(
        default=None,
        description="Number of manifest members when the operation handles a seal.",
    )


GcsProgressSink = Callable[[GcsProgressEvent], None]


def format_gcs_progress_event(event: GcsProgressEvent) -> str:
    """Render one GCS progress event as a compact stderr line."""
    details = [
        f"phase={event.phase}",
        f"bucket={event.bucket}",
        f"key={event.key}",
    ]
    if event.path is not None:
        details.append(f"path={event.path}")
    if event.bytes is not None:
        details.append(f"bytes={event.bytes}")
    if event.file_count is not None:
        details.append(f"files={event.file_count}")
    if event.source_key is not None:
        details.append(f"source={event.source_key}")
    return "viper gcs " + " ".join(details)


def stderr_gcs_progress(event: GcsProgressEvent) -> None:
    """Write GCS progress events exclusively to stderr."""
    print(format_gcs_progress_event(event), file=sys.stderr, flush=True)


class _DigestWriter:
    """Count and hash chunks written by the GCS downloader."""

    def __init__(self) -> None:
        self.digest = hashlib.sha256()
        self.bytes = 0

    def write(self, chunk: bytes) -> int:
        """Consume one downloaded chunk."""
        self.digest.update(chunk)
        self.bytes += len(chunk)
        return len(chunk)


class GcsProvider(ViperCloudProvider):
    """Store sealed VIPER revisions in one Google Cloud Storage bucket."""

    def __init__(
        self,
        root: Path,
        bucket: str,
        *,
        prefix: str = "viper",
        client: storage.Client | None = None,
        operation_timeout: int = GCS_OPERATION_TIMEOUT_SECONDS,
        max_workers: int = GCS_MAX_WORKERS,
        sliced_fetch_min_bytes: int = GCS_SLICED_FETCH_MIN_BYTES,
        sliced_fetch_chunk_bytes: int = GCS_SLICED_FETCH_CHUNK_BYTES,
        sliced_fetch_max_workers: int = GCS_SLICED_FETCH_MAX_WORKERS,
        range_fetch_read_timeout: int = GCS_RANGE_FETCH_READ_TIMEOUT_SECONDS,
        progress: GcsProgressSink | None = None,
    ) -> None:
        """Bind publication sources and object keys to one workspace and bucket."""
        super().__init__(root)
        if max_workers < 1:
            raise ValueError("GCS max_workers must be positive")
        if sliced_fetch_min_bytes < 0:
            raise ValueError("GCS sliced fetch threshold must be non-negative")
        if sliced_fetch_chunk_bytes < 1:
            raise ValueError("GCS sliced fetch chunk size must be positive")
        if sliced_fetch_max_workers < 1:
            raise ValueError("GCS sliced fetch max_workers must be positive")
        if range_fetch_read_timeout < 1:
            raise ValueError("GCS range fetch read timeout must be positive")
        prefix_path = PurePosixPath(prefix)
        if (
            prefix_path.is_absolute()
            or not prefix_path.parts
            or any(part in {"", ".", ".."} for part in prefix_path.parts)
        ):
            raise ValueError("GCS prefix must be a non-empty relative path")
        self.prefix = prefix_path.as_posix()
        self.client = client or storage.Client()
        self.bucket_name = bucket
        self.bucket = self.client.bucket(bucket)
        self.operation_timeout = operation_timeout
        self.max_workers = max_workers
        self.sliced_fetch_min_bytes = sliced_fetch_min_bytes
        self.sliced_fetch_chunk_bytes = sliced_fetch_chunk_bytes
        self.sliced_fetch_max_workers = sliced_fetch_max_workers
        self.range_fetch_read_timeout = range_fetch_read_timeout
        self.progress = progress
        self._manifest_cache: dict[
            tuple[HumanId, HumanId, SHA256], RevisionManifest
        ] = {}

    def _emit_progress(
        self,
        phase: GcsProgressPhase,
        *,
        key: str,
        owner: HumanId | None = None,
        workspace: HumanId | None = None,
        revision: SHA256 | None = None,
        path: RelPath | None = None,
        source_key: str | None = None,
        bytes: int | None = None,
        file_count: int | None = None,
    ) -> None:
        """Send one structured GCS progress event to the configured sink."""
        if self.progress is None:
            return
        self.progress(
            GcsProgressEvent(
                phase=phase,
                bucket=self.bucket_name,
                key=key,
                owner=owner,
                workspace=workspace,
                revision=revision,
                path=path,
                source_key=source_key,
                bytes=bytes,
                file_count=file_count,
            )
        )

    def _run_parallel(self, operations: list[Callable[[], None]]) -> None:
        """Run independent GCS operations with bounded parallelism."""
        if len(operations) <= 1 or self.max_workers == 1:
            for operation in operations:
                operation()
            return
        workers = min(self.max_workers, len(operations))
        with ThreadPoolExecutor(max_workers=workers) as executor:
            list(executor.map(lambda operation: operation(), operations))

    def _revision_prefix(
        self,
        owner: HumanId,
        workspace: HumanId,
        revision: SHA256,
    ) -> str:
        """Return the prefix before an unchanged repository-relative file path."""
        return f"{self.prefix}/{owner}/{workspace}/{revision}"

    def _file_key(
        self,
        owner: HumanId,
        workspace: HumanId,
        revision: SHA256,
        path: RelPath,
    ) -> str:
        """Return the object key for one exact workspace-relative path."""
        return f"{self._revision_prefix(owner, workspace, revision)}/files/{path}"

    def _manifest_key(
        self,
        owner: HumanId,
        workspace: HumanId,
        revision: SHA256,
    ) -> str:
        """Return the revision's manifest key."""
        return f"{self._revision_prefix(owner, workspace, revision)}/manifest.json"

    def write_discovery(
        self, destination: ViperCloudDestination, path: RelPath, raw: bytes
    ) -> None:
        """Create a discovery object; require identical bytes if it exists."""
        path = validate_repo_rel_path(path)
        key = f"{self.prefix}/{discovery_root(destination)}/{path}"
        self._upload_exact(
            key, raw, sha256=hashlib.sha256(raw).hexdigest(), size=len(raw)
        )

    def read_discovery(
        self, destination: ViperCloudDestination, path: RelPath
    ) -> bytes | None:
        """Read a discovery object; propagate errors other than absence."""
        path = validate_repo_rel_path(path)
        key = f"{self.prefix}/{discovery_root(destination)}/{path}"
        try:
            return self.bucket.blob(key).download_as_bytes(
                checksum="crc32c", timeout=self.operation_timeout
            )
        except NotFound:
            return None

    def iter_discovery(
        self, destination: ViperCloudDestination, prefix: RelPath
    ) -> Iterator[RelPath]:
        """List discovery keys using GCS pagination."""
        root = f"{self.prefix}/{discovery_root(destination)}/"
        directory = f"{root}{validate_repo_rel_path(prefix)}/"
        for blob in self.client.list_blobs(
            self.bucket_name,
            prefix=directory,
            page_size=256,
            timeout=self.operation_timeout,
        ):
            if not blob.name.startswith(directory):
                raise ViperCloudError("GCS discovery listing escaped its prefix")
            yield validate_repo_rel_path(blob.name.removeprefix(root))

    def _upload_exact(
        self,
        key: str,
        source: PublicationSource,
        *,
        sha256: SHA256,
        size: int,
        owner: HumanId | None = None,
        workspace: HumanId | None = None,
        revision: SHA256 | None = None,
        path: RelPath | None = None,
    ) -> None:
        """Create one object once and stream validated file-backed sources."""
        resolved = resolve_publication_source(self.root, source)
        if isinstance(resolved, bytes):
            observed_size = len(resolved)
            observed_sha256 = hashlib.sha256(resolved).hexdigest()
        else:
            observed_size = resolved.stat().st_size
            with resolved.open("rb") as stream:
                observed_sha256 = hashlib.file_digest(stream, "sha256").hexdigest()
        if observed_size != size or observed_sha256 != sha256:
            raise ViperCloudError("GCS upload source identity changed")
        blob = self.bucket.blob(key)
        blob.metadata = {"sha256": sha256, "bytes": str(size)}
        emit = partial(
            self._emit_progress,
            key=key,
            owner=owner,
            workspace=workspace,
            revision=revision,
            path=path,
            bytes=size,
        )
        emit("upload_start")
        try:
            if isinstance(resolved, bytes):
                blob.upload_from_string(
                    resolved,
                    content_type="application/octet-stream",
                    if_generation_match=0,
                    checksum="crc32c",
                    timeout=self.operation_timeout,
                )
            else:
                blob.upload_from_filename(
                    str(resolved),
                    content_type="application/octet-stream",
                    if_generation_match=0,
                    checksum="crc32c",
                    timeout=self.operation_timeout,
                )
            emit("upload_done")
        except PreconditionFailed:
            if not self._matches(
                key,
                sha256=sha256,
                size=size,
            ):
                raise ViperCloudError(
                    "GCS object already contains different bytes"
                ) from None
            emit("upload_reuse")

    def _matches(
        self,
        key: str,
        *,
        sha256: SHA256,
        size: int,
    ) -> bool:
        """Check one already-written object by metadata and generation-locked bytes."""
        blob = self.bucket.blob(key)
        blob.reload(timeout=self.operation_timeout)
        metadata = blob.metadata or {}
        if metadata.get("sha256") != sha256 or metadata.get("bytes") != str(size):
            return False
        observed = self._hash(blob)
        return observed.bytes == size and observed.digest.hexdigest() == sha256

    def _hash(self, blob: storage.Blob) -> _DigestWriter:
        """Hash the loaded cloud object generation without retaining its bytes."""
        if blob.generation is None:
            raise ViperCloudError("GCS object has no immutable generation")
        observed = _DigestWriter()
        blob.download_to_file(
            observed,
            if_generation_match=blob.generation,
            checksum="crc32c",
            timeout=self.operation_timeout,
        )
        return observed

    def _load_manifest(
        self,
        owner: HumanId,
        workspace: HumanId,
        revision: SHA256,
    ) -> RevisionManifest:
        """Load and validate the seal before exposing any revision member."""
        cache_key = (owner, workspace, revision)
        key = self._manifest_key(*cache_key)
        emit = partial(
            self._emit_progress,
            key=key,
            owner=owner,
            workspace=workspace,
            revision=revision,
        )
        cached = self._manifest_cache.get(cache_key)
        if cached is not None:
            emit("manifest_cache_hit")
            return cached
        try:
            emit("manifest_load_start")
            raw = self.bucket.blob(key).download_as_bytes(
                checksum="crc32c", timeout=self.operation_timeout
            )
            manifest = RevisionManifest.model_validate_json(raw)
        except (GoogleAPIError, KeyError, ValidationError) as error:
            raise ViperCloudError("GCS revision is not sealed") from error
        if (
            manifest.owner != owner
            or manifest.workspace != workspace
            or manifest.revision != revision
        ):
            raise ViperCloudError("GCS manifest names another revision")
        self._manifest_cache[cache_key] = manifest
        emit("manifest_load_done", bytes=len(raw))
        return manifest

    def upload(
        self,
        *,
        owner: HumanId,
        workspace: HumanId,
        revision: SHA256,
        path: RelPath,
        source: PublicationSource,
        sha256: SHA256,
        bytes: int,
    ) -> None:
        """Upload one immutable file while leaving its revision unsealed."""
        key = self._file_key(owner, workspace, revision, path)
        self._upload_exact(
            key,
            source,
            sha256=sha256,
            size=bytes,
            owner=owner,
            workspace=workspace,
            revision=revision,
            path=path,
        )

    def copy(
        self,
        *,
        source: GcsFileRef,
        target: GcsFileRef,
        sha256: SHA256,
        bytes: int,
    ) -> None:
        """Copy a sealed source object through the provider's server-side operation."""
        source_files = {
            file.path: file
            for file in self._load_manifest(
                source.owner,
                source.workspace,
                source.revision,
            ).files
        }
        if source_files.get(source.path) != SnapshotFileRef(
            path=source.path,
            sha256=sha256,
            bytes=bytes,
        ):
            raise ViperCloudError("GCS copy source identity changed")
        source_blob = self.bucket.blob(
            self._file_key(
                source.owner,
                source.workspace,
                source.revision,
                source.path,
            )
        )
        source_blob.reload(timeout=self.operation_timeout)
        if source_blob.generation is None:
            raise ViperCloudError("GCS copy source has no generation")
        target_key = self._file_key(
            target.owner,
            target.workspace,
            target.revision,
            target.path,
        )
        emit = partial(
            self._emit_progress,
            key=target_key,
            owner=target.owner,
            workspace=target.workspace,
            revision=target.revision,
            path=target.path,
            source_key=source_blob.name,
            bytes=bytes,
        )
        emit("copy_start")
        try:
            self.bucket.copy_blob(
                source_blob,
                self.bucket,
                new_name=target_key,
                if_generation_match=0,
                if_source_generation_match=source_blob.generation,
                timeout=self.operation_timeout,
            )
            emit("copy_done")
        except PreconditionFailed:
            if not self._matches(
                target_key,
                sha256=sha256,
                size=bytes,
            ):
                raise ViperCloudError(
                    "GCS copy target already contains different bytes"
                ) from None
            emit("copy_reuse")

    def seal(
        self,
        *,
        owner: HumanId,
        workspace: HumanId,
        revision: SHA256,
        files: tuple[SnapshotFileRef, ...],
    ) -> None:
        """Publish an immutable manifest after every declared object is present."""
        manifest = RevisionManifest(
            owner=owner,
            workspace=workspace,
            revision=revision,
            files=tuple(sorted(files, key=lambda file: file.path)),
        )
        manifest_key = self._manifest_key(owner, workspace, revision)
        emit = partial(
            self._emit_progress,
            key=manifest_key,
            owner=owner,
            workspace=workspace,
            revision=revision,
            file_count=len(manifest.files),
        )
        emit("seal_start")
        for file in manifest.files:
            blob = self.bucket.blob(
                self._file_key(owner, workspace, revision, file.path)
            )
            blob.reload(timeout=self.operation_timeout)
            metadata = blob.metadata or {}
            if metadata.get("sha256") != file.sha256 or metadata.get("bytes") != str(
                file.bytes
            ):
                raise ViperCloudError(
                    f"GCS file identity is missing or changed: {file.path}"
                )
        raw = canonical_json_bytes(manifest)
        self._upload_exact(
            manifest_key,
            raw,
            sha256=hashlib.sha256(raw).hexdigest(),
            size=len(raw),
            owner=owner,
            workspace=workspace,
            revision=revision,
        )
        self._manifest_cache[(owner, workspace, revision)] = manifest
        emit("seal_done", bytes=len(raw))

    def publish_revision(
        self,
        *,
        destination: ViperCloudDestination,
        revision: SHA256,
        sources: Mapping[RelPath, PublicationSource],
        files: tuple[SnapshotFileRef, ...],
    ) -> GcsStageResultSnapshotRef:
        """Upload all revision members and expose them through one manifest."""
        identities = {file.path: file for file in files}
        upload_operations: list[Callable[[], None]] = []
        for path, source in sorted(sources.items()):
            identity = identities[path]
            upload_operations.append(
                lambda path=path, source=source, identity=identity: self.upload(
                    owner=destination.owner,
                    workspace=destination.workspace,
                    revision=revision,
                    path=path,
                    source=source,
                    sha256=identity.sha256,
                    bytes=identity.bytes,
                )
            )
        self._run_parallel(upload_operations)
        self.seal(
            owner=destination.owner,
            workspace=destination.workspace,
            revision=revision,
            files=files,
        )
        return GcsStageResultSnapshotRef(
            bucket=self.bucket_name,
            prefix=self.prefix,
            owner=destination.owner,
            workspace=destination.workspace,
            revision=revision,
        )

    def _member(self, location: GcsFileRef) -> SnapshotFileRef:
        """Look up a sealed object's expected identity."""
        for member in self._load_manifest(
            location.owner, location.workspace, location.revision
        ).files:
            if member.path == location.path:
                return member
        raise ViperCloudError("GCS sealed revision has no requested file")

    def _event(
        self, phase: GcsProgressPhase, location: GcsFileRef, identity: SnapshotFileRef
    ) -> None:
        """Report progress against the same immutable file identity."""
        self._emit_progress(
            phase,
            key=self._file_key(
                location.owner, location.workspace, location.revision, location.path
            ),
            owner=location.owner,
            workspace=location.workspace,
            revision=location.revision,
            path=location.path,
            bytes=identity.bytes,
        )

    def fetch(self, location: CloudFileRef) -> bytes:
        """Restore one sealed file through the same bounded download path."""
        if not isinstance(location, GcsFileRef):
            raise TypeError("GcsProvider requires a GcsFileRef")
        identity = self._member(location)
        self._event("fetch_start", location, identity)
        with tempfile.TemporaryDirectory(
            dir=self.root, prefix=".viper-fetch."
        ) as directory:
            destination = Path(directory) / "payload"
            self._download(location, identity, destination)
            raw = destination.read_bytes()
        self._event("fetch_done", location, identity)
        return raw

    def fetch_to_path(
        self, location: CloudFileRef, identity: SnapshotFileRef, destination: Path
    ) -> Path:
        """Stream one sealed GCS file to a verified local path."""
        if not isinstance(location, GcsFileRef):
            raise TypeError("GcsProvider requires a GcsFileRef")
        if identity != self._member(location):
            raise ViperCloudError("GCS file differs from its resolved reference")
        with restore_path(self.root, destination) as (target, temporary):
            self._event("stream_fetch_start", location, identity)
            self._download(location, identity, temporary)
        self._event("stream_fetch_done", location, identity)
        return target

    def _download(
        self, location: GcsFileRef, identity: SnapshotFileRef, destination: Path
    ) -> None:
        """Download and check the sealed file exactly once."""
        key = self._file_key(
            location.owner, location.workspace, location.revision, location.path
        )
        if identity.bytes < self.sliced_fetch_min_bytes:
            self._download_python_to_path(key=key, destination=destination)
        else:
            self._event("stream_fetch_sliced_start", location, identity)
            self._download_sliced_to_path(
                key=key, size=identity.bytes, destination=destination
            )
            self._event("stream_fetch_sliced_done", location, identity)
        with destination.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if destination.stat().st_size != identity.bytes or digest != identity.sha256:
            raise ViperCloudError("GCS restored file identity changed")

    def _download_python_to_path(self, *, key: str, destination: Path) -> None:
        """Download one small object through the GCS Python client."""
        self._emit_progress("stream_fetch_python_start", key=key)
        try:
            self.bucket.blob(key).download_to_filename(
                str(destination),
                checksum="crc32c",
                timeout=self.operation_timeout,
            )
        except (GoogleAPIError, RequestException, DataCorruption) as error:
            raise ViperCloudError("GCS object could not be restored") from error
        self._emit_progress("stream_fetch_python_done", key=key)

    def _download_sliced_to_path(
        self, *, key: str, size: int, destination: Path
    ) -> None:
        """Let the Google SDK download one pinned object in parallel."""
        try:
            blob = self.bucket.blob(key)
            blob.reload(timeout=self.operation_timeout)
            if blob.size != size or blob.generation is None:
                raise ViperCloudError("GCS restored file identity changed")
            transfer_manager.download_chunks_concurrently(
                blob,
                str(destination),
                chunk_size=self.sliced_fetch_chunk_bytes,
                max_workers=self.sliced_fetch_max_workers,
                worker_type=transfer_manager.THREAD,
                download_kwargs={
                    "if_generation_match": blob.generation,
                    "timeout": (self.operation_timeout, self.range_fetch_read_timeout),
                },
            )
        except (GoogleAPIError, RequestException, DataCorruption) as error:
            raise ViperCloudError("GCS object could not be restored") from error

    def list_files(
        self,
        snapshot: CloudStageResultSnapshotRef,
    ) -> tuple[SnapshotFileRef, ...]:
        """List the exact files exposed by one GCS snapshot."""
        if not isinstance(snapshot, GcsStageResultSnapshotRef):
            raise TypeError("GcsProvider requires a GcsStageResultSnapshotRef")
        return self._load_manifest(
            snapshot.owner, snapshot.workspace, snapshot.revision
        ).files

    def verify_file(self, reference: CloudFileRef, identity: SnapshotFileRef) -> None:
        """Stream and hash a sealed GCS file with bounded memory."""
        if not isinstance(reference, GcsFileRef):
            raise TypeError("GcsProvider requires a GcsFileRef")
        if identity != self._member(reference):
            raise ViperCloudError("GCS file differs from its sealed manifest")
        blob = self.bucket.blob(
            self._file_key(
                reference.owner, reference.workspace, reference.revision, reference.path
            )
        )
        self._event("verify_start", reference, identity)
        try:
            blob.reload(timeout=self.operation_timeout)
            observed = self._hash(blob)
        except GoogleAPIError as error:
            raise ViperCloudError("GCS file could not be verified") from error
        if (
            observed.bytes != identity.bytes
            or observed.digest.hexdigest() != identity.sha256
        ):
            raise ViperCloudError("GCS file identity changed")
        self._event("verify_done", reference, identity)


__all__ = [
    "GcsProgressEvent",
    "GcsProgressPhase",
    "GcsProgressSink",
    "GCS_OPERATION_TIMEOUT_SECONDS",
    "GcsProvider",
]
