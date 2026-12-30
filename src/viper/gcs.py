"""Store sealed VIPER revisions in Google Cloud Storage."""

from __future__ import annotations

import hashlib
import os
import re
import sys
import tempfile
from bisect import bisect_left
from collections.abc import Callable, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from functools import partial
from operator import attrgetter
from pathlib import Path, PurePosixPath

from google.api_core.exceptions import GoogleAPIError, NotFound, PreconditionFailed
from google.auth.compute_engine import Credentials
from google.auth.transport.requests import AuthorizedSession
from google.cloud import storage
from google.cloud.storage import transfer_manager
from google.resumable_media.common import DataCorruption
from pydantic import ValidationError
from requests import RequestException
from requests.adapters import HTTPAdapter

from ._cloud import (
    GcsRepository,
    MissingGcsPayload,
    PublicationSource,
    RevisionManifest,
    ViperCloudDestination,
    ViperCloudError,
    ViperCloudProvider,
    canonical_json_bytes,
    discovery_root,
    gcs_file_key,
    resolve_publication_source,
    restore_path,
)
from ._file_identity import identify_path
from ._gcs_progress import (  # noqa: F401
    GcsProgressEvent,
    GcsProgressPhase,
    GcsProgressSink,
    format_gcs_progress_event,
    stderr_gcs_progress,
)
from ._generation_cache import GenerationProof, private_cache
from ._schema import SHA256, RelPath, validate_repo_rel_path
from .ids import HumanId
from .references import (
    CloudFileRef,
    CloudStageResultSnapshotRef,
    GcsStageResultSnapshotRef,
    SnapshotFileRef,
    StoredFile,
    is_gcs_file,
)

GCS_OPERATION_TIMEOUT_SECONDS: int = 300
GCS_MAX_WORKERS: int = 16
GCS_SLICED_FETCH_MIN_BYTES: int = 64 * 1024 * 1024
GCS_SLICED_FETCH_CHUNK_BYTES: int = 16 * 1024 * 1024
GCS_SLICED_FETCH_MAX_WORKERS: int = GCS_MAX_WORKERS
GCS_RANGE_FETCH_READ_TIMEOUT_SECONDS: int = 60


def attached_session() -> AuthorizedSession:
    """Use the attached worker identity without consulting local credentials."""
    return AuthorizedSession(Credentials())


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
        # (object name, generation) -> (verified SHA-256, byte count)
        self._generation_hash_cache: dict[tuple[str, int], tuple[str, int]] = {}

    @classmethod
    def for_identity(
        cls,
        root: Path,
        repository: GcsRepository,
        *,
        project_id: str | None,
        service_account: str,
    ) -> GcsProvider:
        """Bind a client to the explicitly selected attached service account."""
        credentials = Credentials(service_account_email=service_account)
        client = storage.Client(project=project_id, credentials=credentials)
        return cls(root, repository.bucket, prefix=repository.prefix, client=client)

    def configure_transfer(self, cache_dir: Path, connections: int) -> None:
        """Limit simultaneous transfers and use the provider's bounded HTTP pool."""
        self.max_workers = 1
        self.sliced_fetch_min_bytes = sys.maxsize
        self.client._http.mount(
            "https://",
            HTTPAdapter(pool_connections=2, pool_maxsize=connections, pool_block=True),
        )

    def _emit_progress(
        self,
        phase: GcsProgressPhase,
        *,
        key: str,
        owner: HumanId | None = None,
        workspace: HumanId | None = None,
        revision: SHA256 | None = None,
        path: RelPath | None = None,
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
                bytes=bytes,
                file_count=file_count,
            )
        )

    def _run_parallel(
        self, operations: list[Callable[[], None]], *, limit: int | None = None
    ) -> None:
        """Respect both provider capacity and the operation's concurrency cap."""
        workers = min(self.max_workers, len(operations))
        if limit is not None:
            workers = min(workers, limit)
        if workers <= 1:
            for operation in operations:
                operation()
            return
        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = [executor.submit(copy_context().run, op) for op in operations]
            for future in futures:
                future.result()

    def _revision_prefix(
        self,
        owner: HumanId,
        workspace: HumanId,
        revision: SHA256,
    ) -> str:
        """Return the directory containing the revision seal."""
        return f"{self.prefix}/{owner}/{workspace}/{revision}"

    def _file_key(self, owner: HumanId, workspace: HumanId, sha256: SHA256) -> str:
        """Resolve a payload only after selecting its logical manifest member."""
        return gcs_file_key(self.prefix, owner, workspace, sha256)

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

    def _check_source(
        self, source: PublicationSource, sha256: SHA256, size: int
    ) -> PublicationSource:
        """Check aliases independently before sharing a physical object."""
        resolved = resolve_publication_source(self.root, source)
        if isinstance(resolved, bytes):
            observed_size = len(resolved)
            observed_sha256 = hashlib.sha256(resolved).hexdigest()
        else:
            identity, _ = identify_path(resolved)
            observed_size, observed_sha256 = identity.bytes, identity.sha256
        if observed_size != size or observed_sha256 != sha256:
            raise ViperCloudError("GCS upload source identity changed")
        return resolved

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
        resolved = self._check_source(source, sha256, size)
        blob = self.bucket.blob(key)
        metadata = {"sha256": sha256, "bytes": str(size)}
        if (
            path is not None
            and os.environ.get("VIPER_STAGING_BUCKET") == self.bucket_name
        ):
            # Only a successful create may claim staging custody. Never patch
            # existing bytes on reuse, including a concurrent creator's object.
            metadata["viper-staging"] = self.bucket_name
        blob.metadata = metadata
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
            return
        if path is not None:
            created = blob.generation
            if created is None:
                raise ViperCloudError("GCS upload returned no generation")
            if self._verified_generation(blob, sha256=sha256, size=size) is None:
                # Only a confirmed mismatch on our own create permits deletion.
                try:
                    self.bucket.blob(key).delete(
                        if_generation_match=created, timeout=self.operation_timeout
                    )
                except (NotFound, PreconditionFailed):
                    pass
                except GoogleAPIError as error:
                    raise ViperCloudError(
                        "GCS uploaded bytes differ and cleanup failed"
                    ) from error
                raise ViperCloudError("GCS uploaded bytes differ from their identity")
        emit("upload_done")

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
        # Object copies can lose custom metadata. Conflicts still fail closed,
        # and a match always requires SHA-256 over the actual generation.
        if metadata.get("sha256", sha256) != sha256 or metadata.get(
            "bytes", str(size)
        ) != str(size):
            return False
        return self._verified_generation(blob, sha256=sha256, size=size) is not None

    def _verified_generation(
        self, blob: storage.Blob, *, sha256: SHA256, size: int
    ) -> int | None:
        """Return the generation whose bytes match the expected identity."""
        name = blob.name
        generation = blob.generation
        if name is None or generation is None:
            raise ViperCloudError("GCS object name or generation is missing")

        key = (name, generation)
        expected = (sha256, size)

        cached = self._generation_hash_cache.get(key)
        if cached is not None:
            return generation if cached == expected else None

        proof = self._generation_proof(name, generation, sha256, size)
        if proof is not None and proof.matches():
            self._generation_hash_cache[key] = expected
            return generation

        observed = _DigestWriter()
        blob.download_to_file(
            observed,
            if_generation_match=generation,
            checksum="crc32c",
            timeout=self.operation_timeout,
        )
        if (observed.digest.hexdigest(), observed.bytes) != expected:
            return None

        if proof is not None:
            proof.save()
        self._generation_hash_cache[key] = expected
        return generation

    def _generation_proof(
        self, name: str, generation: int, sha256: SHA256, size: int
    ) -> GenerationProof | None:
        """Locate the private proof for this exact physical object generation."""
        if not name.endswith(f"/blobs/{sha256}"):
            return None
        directory = private_cache(self.root)
        endpoint = getattr(self.client, "api_endpoint", None)
        if directory is None or not isinstance(endpoint, str):
            return None
        return GenerationProof(
            directory, endpoint, self.bucket_name, name, generation, sha256, size
        )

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

    def publish_revision(
        self,
        *,
        destination: ViperCloudDestination,
        revision: SHA256,
        sources: Mapping[RelPath, PublicationSource],
        files: tuple[SnapshotFileRef, ...],
    ) -> GcsStageResultSnapshotRef:
        """Upload each immutable member before publishing its complete manifest."""
        manifest = RevisionManifest(
            owner=destination.owner,
            workspace=destination.workspace,
            revision=revision,
            files=tuple(sorted(files, key=lambda file: file.path)),
        )
        # Keep all logical members, including aliases. Validate every source
        # even when the destination already contains the requested digest.
        unique: dict[SHA256, SnapshotFileRef] = {}
        for member in manifest.files:
            if member.sha256 in unique:
                self._check_source(sources[member.path], member.sha256, member.bytes)
            else:
                unique[member.sha256] = member
        ordered = sorted(unique.values(), key=lambda item: -item.bytes)
        missing: list[SnapshotFileRef] = []

        def key_for(member: SnapshotFileRef) -> str:
            return self._file_key(
                destination.owner, destination.workspace, member.sha256
            )

        def probe(member: SnapshotFileRef) -> None:
            key = key_for(member)
            try:
                matches = self._matches(key, sha256=member.sha256, size=member.bytes)
            except NotFound:
                missing.append(member)
                return
            if not matches:
                raise ViperCloudError("GCS object already contains different bytes")
            self._check_source(sources[member.path], member.sha256, member.bytes)
            self._emit_progress(
                "upload_reuse",
                key=key,
                owner=destination.owner,
                workspace=destination.workspace,
                revision=revision,
                path=member.path,
                bytes=member.bytes,
            )

        self._run_parallel([partial(probe, member) for member in ordered])
        self._run_parallel(
            [
                partial(
                    self._upload_exact,
                    key_for(member),
                    sources[member.path],
                    sha256=member.sha256,
                    size=member.bytes,
                    owner=destination.owner,
                    workspace=destination.workspace,
                    revision=revision,
                    path=member.path,
                )
                for member in sorted(missing, key=lambda item: -item.bytes)
            ]
        )
        key = self._manifest_key(destination.owner, destination.workspace, revision)
        emit = partial(
            self._emit_progress,
            key=key,
            owner=destination.owner,
            workspace=destination.workspace,
            revision=revision,
            file_count=len(manifest.files),
        )
        emit("seal_start")
        raw = canonical_json_bytes(manifest)
        self._upload_exact(
            key,
            raw,
            sha256=hashlib.sha256(raw).hexdigest(),
            size=len(raw),
            owner=destination.owner,
            workspace=destination.workspace,
            revision=revision,
        )
        self._manifest_cache[(destination.owner, destination.workspace, revision)] = (
            manifest
        )
        emit("seal_done", bytes=len(raw))
        return GcsStageResultSnapshotRef(
            bucket=self.bucket_name,
            prefix=self.prefix,
            owner=destination.owner,
            workspace=destination.workspace,
            revision=revision,
        )

    def _member(
        self, location: StoredFile[GcsStageResultSnapshotRef]
    ) -> SnapshotFileRef:
        """Look up a sealed object's expected identity."""
        if (location.snapshot.bucket, location.snapshot.prefix) != (
            self.bucket_name,
            self.prefix,
        ):
            raise ViperCloudError("GCS file belongs to another repository")
        files = self._load_manifest(
            location.snapshot.owner,
            location.snapshot.workspace,
            location.snapshot.revision,
        ).files
        # Validated manifests have unique sorted paths. Version checks visit
        # every path, so avoid rescanning the whole inventory for each lookup.
        index = bisect_left(files, location.path, key=attrgetter("path"))
        if index < len(files) and files[index].path == location.path:
            return files[index]
        raise ViperCloudError("GCS sealed revision has no requested file")

    def _event(
        self,
        phase: GcsProgressPhase,
        location: StoredFile[GcsStageResultSnapshotRef],
        identity: SnapshotFileRef,
    ) -> None:
        """Report progress against the same immutable file identity."""
        self._emit_progress(
            phase,
            key=self._file_key(
                location.snapshot.owner,
                location.snapshot.workspace,
                identity.sha256,
            ),
            owner=location.snapshot.owner,
            workspace=location.snapshot.workspace,
            revision=location.snapshot.revision,
            path=location.path,
            bytes=identity.bytes,
        )

    def fetch(self, location: CloudFileRef) -> bytes:
        """Restore one sealed file through the same bounded download path."""
        if not is_gcs_file(location):
            raise TypeError("GcsProvider requires a GCS member")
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
        if not is_gcs_file(location):
            raise TypeError("GcsProvider requires a GCS member")
        if identity != self._member(location):
            raise ViperCloudError("GCS file differs from its resolved reference")
        with restore_path(self.root, destination) as (target, temporary):
            self._event("stream_fetch_start", location, identity)
            self._download(location, identity, temporary)
        self._event("stream_fetch_done", location, identity)
        return target

    def _download(
        self,
        location: StoredFile[GcsStageResultSnapshotRef],
        identity: SnapshotFileRef,
        destination: Path,
    ) -> None:
        """Download and check the sealed file exactly once."""
        key = self._file_key(
            location.snapshot.owner,
            location.snapshot.workspace,
            identity.sha256,
        )
        if identity.bytes < self.sliced_fetch_min_bytes:
            generation = self._download_python_to_path(key=key, destination=destination)
        else:
            self._event("stream_fetch_sliced_start", location, identity)
            generation = self._download_sliced_to_path(
                key=key, size=identity.bytes, destination=destination
            )
            self._event("stream_fetch_sliced_done", location, identity)
        with destination.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if destination.stat().st_size != identity.bytes or digest != identity.sha256:
            raise ViperCloudError("GCS restored file identity changed")
        # Both transports pin the read to this generation. Publish the same
        # private byte-verification proof used by verify_file(), only after SHA-256.
        proof = self._generation_proof(key, generation, identity.sha256, identity.bytes)
        if proof is not None:
            proof.save()
        self._generation_hash_cache[(key, generation)] = (
            identity.sha256,
            identity.bytes,
        )

    def _download_python_to_path(self, *, key: str, destination: Path) -> int:
        """Download one small object through the GCS Python client."""
        self._emit_progress("stream_fetch_python_start", key=key)
        try:
            blob = self.bucket.blob(key)
            blob.reload(timeout=self.operation_timeout)
            generation = blob.generation
            if generation is None:
                raise ViperCloudError("GCS restore object has no generation")
            blob.download_to_filename(
                str(destination),
                if_generation_match=generation,
                checksum="crc32c",
                timeout=self.operation_timeout,
            )
        except (GoogleAPIError, RequestException, DataCorruption) as error:
            raise ViperCloudError("GCS object could not be restored") from error
        self._emit_progress("stream_fetch_python_done", key=key)
        return generation

    def _download_sliced_to_path(
        self, *, key: str, size: int, destination: Path
    ) -> int:
        """Let the Google SDK download one pinned object in parallel."""
        try:
            blob = self.bucket.blob(key)
            blob.reload(timeout=self.operation_timeout)
            generation = blob.generation
            if blob.size != size or generation is None:
                raise ViperCloudError("GCS restored file identity changed")
            transfer_manager.download_chunks_concurrently(
                blob,
                str(destination),
                chunk_size=self.sliced_fetch_chunk_bytes,
                max_workers=self.sliced_fetch_max_workers,
                worker_type=transfer_manager.THREAD,
                download_kwargs={
                    "if_generation_match": generation,
                    "timeout": (self.operation_timeout, self.range_fetch_read_timeout),
                },
            )
        except (GoogleAPIError, RequestException, DataCorruption) as error:
            raise ViperCloudError("GCS object could not be restored") from error
        return generation

    def read_manifest(self, snapshot: CloudStageResultSnapshotRef) -> RevisionManifest:
        """Read the validated manifest of a sealed GCS snapshot."""
        if not isinstance(snapshot, GcsStageResultSnapshotRef):
            raise TypeError("GcsProvider requires a GcsStageResultSnapshotRef")
        return self._load_manifest(
            snapshot.owner, snapshot.workspace, snapshot.revision
        )

    def delete(self, reference: CloudFileRef, generation: str) -> None:
        """Remove only a sealed payload at its recorded live generation."""
        if not is_gcs_file(reference):
            raise TypeError("GcsProvider requires a GCS member")
        if not isinstance(generation, str) or not re.fullmatch(
            "[1-9][0-9]*", generation
        ):
            raise ValueError("expected a positive GCS generation")
        member = self._member(reference)
        key = self._file_key(
            reference.snapshot.owner, reference.snapshot.workspace, member.sha256
        )
        if os.environ.get("VIPER_STAGING_BUCKET") != self.bucket_name:
            raise ViperCloudError("GCS bucket is not authorized for staging cleanup")
        try:
            live = self.bucket.blob(key)
            live.reload(timeout=self.operation_timeout)
            if str(live.generation) != generation:
                raise ViperCloudError("GCS staging generation changed")
            if (live.metadata or {}).get("viper-staging") != self.bucket_name:
                raise ViperCloudError("GCS payload is not owned staging")
            metageneration = live.metageneration
            if type(metageneration) is not int or metageneration < 1:
                raise ViperCloudError("missing staging metadata version")
            # A reloaded handle names a specific version. Use a fresh handle
            # to condition removal on this generation still being current.
            self.bucket.blob(key).delete(
                if_generation_match=int(generation),
                if_metageneration_match=metageneration,
                timeout=self.operation_timeout,
            )
        except NotFound:
            # An earlier attempt may have lost the response after removal.
            return
        except PreconditionFailed as error:
            raise ViperCloudError(
                "GCS staging generation changed or ownership changed"
            ) from error
        except GoogleAPIError as error:
            raise ViperCloudError("GCS staging deletion failed") from error

    def file_version(self, reference: CloudFileRef) -> str | None:
        """Read the current object generation without downloading its contents."""
        if not is_gcs_file(reference):
            raise TypeError("GcsProvider requires a GCS member")
        blob = self.bucket.blob(
            self._file_key(
                reference.snapshot.owner,
                reference.snapshot.workspace,
                self._member(reference).sha256,
            )
        )
        try:
            blob.reload(timeout=self.operation_timeout)
        except NotFound:
            return None
        except GoogleAPIError as error:
            raise ViperCloudError("GCS metadata lookup failed") from error
        return str(blob.generation) if blob.generation is not None else None

    def verify_reusable_file(
        self, reference: CloudFileRef, identity: SnapshotFileRef
    ) -> bool:
        """Authenticate a backing through its generation proof or fresh byte check."""
        self.verify_file(reference, identity)
        return True

    def verify_file(self, reference: CloudFileRef, identity: SnapshotFileRef) -> str:
        """Verify the file and return its immutable GCS generation."""
        if not is_gcs_file(reference):
            raise TypeError("GcsProvider requires a GCS member")
        if identity != self._member(reference):
            raise ViperCloudError("GCS file differs from its sealed manifest")
        blob = self.bucket.blob(
            self._file_key(
                reference.snapshot.owner,
                reference.snapshot.workspace,
                identity.sha256,
            )
        )
        self._event("verify_start", reference, identity)
        try:
            blob.reload(timeout=self.operation_timeout)
            generation = self._verified_generation(
                blob, sha256=identity.sha256, size=identity.bytes
            )
            if generation is None:
                raise ViperCloudError("GCS file identity changed")
        except NotFound as error:
            raise MissingGcsPayload("GCS payload is missing") from error
        except GoogleAPIError as error:
            raise ViperCloudError("GCS file could not be verified") from error

        self._event("verify_done", reference, identity)
        return str(generation)


__all__ = [
    "GcsProgressEvent",
    "GcsProgressPhase",
    "GcsProgressSink",
    "GCS_OPERATION_TIMEOUT_SECONDS",
    "GcsProvider",
]
