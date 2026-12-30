"""Define the cloud storage interface and shared upload and download logic."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from abc import ABC, abstractmethod
from collections.abc import Generator, Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, model_validator

from ._file_identity import file_observation, identify_path, verification_scope
from ._schema import SHA256, NonEmptyStr, ProtocolModel, RelPath
from .ids import HumanId
from .references import (
    CloudFileRef,
    CloudStageResultSnapshotRef,
    GcsStageResultSnapshotRef,
    GitSource,
    LocalStageResultSnapshotRef,
    SnapshotFileRef,
    StageResultSnapshotRef,
    mismatch,
)
from .repository import resolve_path

PublicationSource = bytes | Path


def gcs_file_key(
    prefix: RelPath,
    owner: HumanId,
    workspace: HumanId,
    sha256: SHA256,
) -> str:
    """Share immutable bytes across logical paths within one workspace."""
    return f"{prefix}/{owner}/{workspace}/blobs/{sha256}"


class ViperCloudError(RuntimeError):
    """Report invalid configuration or a failed cloud-storage operation."""


class MissingGcsPayload(ViperCloudError):
    """A sealed GCS member is absent and can be republished from verified sources."""


class CloudRateLimitError(ViperCloudError):
    """Report a rejected provider operation and its retry delay."""

    def __init__(self, message: str, retry_after: float) -> None:
        """Retain the provider's retry interval in seconds."""
        super().__init__(message)
        self.retry_after = retry_after


@contextmanager
def restore_path(root: Path, destination: Path) -> Generator[tuple[Path, Path]]:
    """Stage an immutable file beside its confined destination until verified."""
    target = (root / destination).resolve()
    if not target.is_relative_to(root):
        raise ViperCloudError("restore destination escapes root")
    if target.exists():
        raise ViperCloudError("restore destination already exists")
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.")
    os.close(descriptor)
    temporary = Path(name)
    try:
        yield target, temporary
        # A competing writer can create the destination during the download.
        # Link within the same directory so publication fails atomically on collision.
        try:
            os.link(temporary, target)
        except FileExistsError as exc:
            raise ViperCloudError("restore destination already exists") from exc
    finally:
        temporary.unlink(missing_ok=True)


class ViperCloudDestination(ProtocolModel):
    """Select one logical ViperCloud workspace for immutable publication."""

    kind: Literal["viper_cloud"] = Field(
        default="viper_cloud",
        description="Discriminator selecting ViperCloud publication.",
    )
    owner: HumanId = Field(description="Account owning the logical workspace.")
    workspace: HumanId = Field(description="Logical workspace receiving the files.")


def discovery_root(destination: ViperCloudDestination) -> RelPath:
    """Return the discovery prefix for a destination."""
    return f"{destination.owner}/{destination.workspace}/discovery"


class GcsRepository(ProtocolModel):
    """Select one Google Cloud Storage repository."""

    provider: Literal["gcs"] = "gcs"
    bucket: NonEmptyStr
    prefix: RelPath = "viper"


class HuggingFaceRepository(ProtocolModel):
    """Select one Hugging Face repository."""

    provider: Literal["huggingface"] = "huggingface"
    repository: NonEmptyStr
    repo_type: Literal["model", "dataset", "space"]


ViperCloudRepository = Annotated[
    GcsRepository | HuggingFaceRepository,
    Field(discriminator="provider"),
]


class RevisionManifest(ProtocolModel):
    """Bind one sealed revision to its exact sorted file identities."""

    schema_version: Literal[1] = 1
    owner: HumanId
    workspace: HumanId
    revision: SHA256
    files: tuple[SnapshotFileRef, ...]

    @model_validator(mode="after")
    def require_revision_identity(self) -> RevisionManifest:
        """Validate manifest membership through the shared inventory check."""
        validate_snapshot_inventory(self.files, revision=self.revision)
        return self


def manifest_revision(files: tuple[SnapshotFileRef, ...]) -> SHA256:
    """Derive one revision identity from sorted paths and file identities."""
    digest = hashlib.sha256()
    for file in sorted(files, key=lambda item: item.path):
        encoded_path = file.path.encode("utf-8")
        digest.update(len(encoded_path).to_bytes(8, "big"))
        digest.update(encoded_path)
        digest.update(file.bytes.to_bytes(8, "big"))
        digest.update(bytes.fromhex(file.sha256))
    return digest.hexdigest()


def validate_snapshot_inventory(
    files: tuple[SnapshotFileRef, ...],
    *,
    revision: SHA256 | None = None,
) -> None:
    """Require unique sorted file paths and check any supplied snapshot ID."""
    paths = tuple(file.path for file in files)
    if paths != tuple(sorted(paths)) or len(paths) != len(set(paths)):
        raise ValueError("snapshot files must have unique sorted paths")

    if revision is not None and manifest_revision(files) != revision:
        raise ValueError("snapshot inventory does not match its revision")


class SnapshotInventory(ProtocolModel):
    """Record a snapshot and the complete list of its files, sizes and hashes."""

    source: StageResultSnapshotRef | GitSource = Field(
        description="Original snapshot reference preserved without rewriting."
    )
    source_files: tuple[SnapshotFileRef, ...] = Field(
        min_length=1,
        description="Complete original members in unique, sorted path order.",
    )

    @model_validator(mode="after")
    def require_original_inventory(self) -> SnapshotInventory:
        """Check the file list and, for a local snapshot, its snapshot ID."""
        revision: SHA256 | None = None
        if isinstance(self.source, LocalStageResultSnapshotRef):
            revision = self.source.commit

        validate_snapshot_inventory(self.source_files, revision=revision)
        return self


class LocalSource(ProtocolModel):
    """Record a known local path and the file last observed there."""

    path: RelPath = Field(
        description="Actual file path relative to the registered workspace root."
    )
    observed_stat: tuple[int, int, int, int] = Field(
        description="Observed device, inode, modification time, and change time."
    )
    custody: Literal["output", "cache", "external"] = Field(
        description="Whether this is an owned output, managed cache, or external file."
    )
    retired: bool = Field(
        default=False,
        description=(
            "Whether Viper must stop using this saved location; "
            "marking it retired does not authorize deleting the file."
        ),
    )

    @staticmethod
    def observation(status: os.stat_result) -> tuple[int, int, int, int]:
        """Return the stat fields that identify a previously observed local copy."""
        return file_observation(status)


class SnapshotSources(ProtocolModel):
    """Pair the complete snapshot file list with known local copies."""

    inventory: SnapshotInventory = Field(
        description="Validated original snapshot and complete file identities."
    )
    locations: dict[RelPath, tuple[LocalSource, ...]] = Field(
        default_factory=dict,
        description="Local locations grouped by original snapshot member path.",
    )

    @model_validator(mode="after")
    def require_known_members(self) -> SnapshotSources:
        """Require every recorded local copy to belong to the snapshot."""
        members = {file.path for file in self.inventory.source_files}
        if set(self.locations) - members:
            raise ValueError("local locations contain an unknown snapshot member")
        return self


class SnapshotCopy(ProtocolModel):
    """Record the original snapshot and the cloud copy required for publication."""

    source: StageResultSnapshotRef | GitSource = Field(
        description="Original snapshot address."
    )
    source_files: tuple[SnapshotFileRef, ...] = Field(
        description="Original file paths, sizes, and hashes."
    )
    expected: RevisionManifest = Field(
        description="Required destination files and their identities."
    )
    dependencies_sha256: SHA256 = Field(
        description="Hash of the completed child mappings."
    )
    previous_head: str | None = Field(
        description="Destination commit observed before copying."
    )
    published: CloudStageResultSnapshotRef | None = Field(
        default=None, description="Verified destination snapshot, once available."
    )


def validate_snapshot_copy(copy: SnapshotCopy) -> SnapshotCopy:
    """Check that a cloud copy preserves the complete original snapshot."""
    original = SnapshotInventory(source=copy.source, source_files=copy.source_files)
    if copy.expected.files != original.source_files:
        raise ValueError("cloud copy contains different files")
    if isinstance(copy.published, GcsStageResultSnapshotRef) and (
        copy.published.owner != copy.expected.owner
        or copy.published.workspace != copy.expected.workspace
        or copy.published.revision != copy.expected.revision
    ):
        raise ValueError("cloud copy address differs from its manifest")
    return copy


def canonical_json_bytes(record: ProtocolModel) -> bytes:
    """Serialize one cloud protocol record into stable UTF-8 JSON bytes."""
    return (
        json.dumps(
            record.model_dump(mode="json"),
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        + b"\n"
    )


def copy_version_digest(copy: SnapshotCopy, versions: dict[RelPath, str]) -> SHA256:
    """Bind a published snapshot copy to its complete set of file versions."""
    validate_snapshot_copy(copy)
    if copy.published is None:
        raise ValueError("snapshot copy is not published")

    paths = {member.path for member in copy.expected.files}
    if versions.keys() != paths or not all(versions.values()):
        raise ValueError("file versions differ from snapshot inventory")

    digest = hashlib.sha256(canonical_json_bytes(copy))
    digest.update(json.dumps(versions, sort_keys=True, separators=(",", ":")).encode())
    return digest.hexdigest()


def resolve_publication_source(root: Path, source: PublicationSource) -> bytes | Path:
    """Return in-memory bytes or one validated root-confined source path."""
    if isinstance(source, bytes):
        return source
    repository_root = root.resolve(strict=True)
    candidate = source if source.is_absolute() else repository_root / source
    try:
        relative = candidate.relative_to(repository_root).as_posix()
        return resolve_path(repository_root, relative, operation="read")
    except (OSError, ValueError) as error:
        raise ViperCloudError("cloud publication source is invalid") from error


def source_file(
    root: Path,
    path: RelPath,
    source: PublicationSource,
) -> SnapshotFileRef:
    """Hash a path-backed payload in bounded chunks."""
    resolved = resolve_publication_source(root, source)
    if isinstance(resolved, bytes):
        digest = hashlib.sha256(resolved).hexdigest()
        size = len(resolved)
    else:
        identity, _ = identify_path(resolved)
        digest, size = identity.sha256, identity.bytes
    return SnapshotFileRef(path=path, sha256=digest, bytes=size)


class ViperCloudProvider(ABC):
    """Implement shared immutable publication for one cloud repository kind."""

    portable_discovery: bool = False

    def __init__(self, root: Path) -> None:
        """Bind publication and materialization to one workspace root."""
        self.root = root.resolve(strict=True)

    def publish(
        self,
        destination: ViperCloudDestination,
        sources: Mapping[RelPath, PublicationSource],
        *,
        attempts: int = 3,
    ) -> tuple[CloudStageResultSnapshotRef, tuple[SnapshotFileRef, ...]]:
        """Publish and seal one deterministic revision with bounded retries."""
        if attempts < 1:
            raise ValueError("attempts must be positive")
        if not sources:
            raise ViperCloudError("cloud revision requires at least one file")
        with verification_scope({}):
            files = tuple(
                source_file(self.root, path, source)
                for path, source in sorted(sources.items())
            )
            revision = manifest_revision(files)
            for attempt in range(attempts):
                try:
                    snapshot = self.publish_revision(
                        destination=destination,
                        revision=revision,
                        sources=sources,
                        files=files,
                    )
                    return snapshot, files
                except Exception as error:
                    if attempt + 1 == attempts:
                        raise ViperCloudError("cloud publication failed") from error
            raise AssertionError("unreachable cloud publication retry state")

    def configure_fetch(
        self, *, cache_dir: Path | None = None, stream: bool = False
    ) -> None:
        """Select scoped caching and streaming when the provider supports them."""

    def configure_offload(self) -> None:
        """Prepare asynchronous publication without blocking on a quota delay."""

    @abstractmethod
    def configure_transfer(self, cache_dir: Path, connections: int) -> None:
        """Configure bounded transfer resources in a dedicated copy process."""

    def publication_head(self) -> str | None:
        """Capture the pre-publication head of a mutable commit history."""
        return None

    def recover_publication(
        self, expected: RevisionManifest, previous_head: str | None
    ) -> CloudStageResultSnapshotRef | None:
        """Permit idempotent republishing for an immutable content-addressed store."""
        if previous_head is not None:
            raise ViperCloudError("publication journal differs")
        return None

    @abstractmethod
    def write_discovery(
        self, destination: ViperCloudDestination, path: RelPath, raw: bytes
    ) -> None:
        """Create a record; require identical bytes if it exists."""

    @abstractmethod
    def read_discovery(
        self, destination: ViperCloudDestination, path: RelPath
    ) -> bytes | None:
        """Read a discovery record; return None for an absent record."""

    @abstractmethod
    def iter_discovery(
        self, destination: ViperCloudDestination, prefix: RelPath
    ) -> Iterator[RelPath]:
        """List records under the given discovery prefix."""

    @abstractmethod
    def publish_revision(
        self,
        *,
        destination: ViperCloudDestination,
        revision: SHA256,
        sources: Mapping[RelPath, PublicationSource],
        files: tuple[SnapshotFileRef, ...],
    ) -> CloudStageResultSnapshotRef:
        """Atomically expose one fully identified revision."""

    @abstractmethod
    def fetch(self, location: CloudFileRef) -> bytes:
        """Return verified bytes from one immutable reference."""

    @abstractmethod
    def fetch_to_path(
        self,
        location: CloudFileRef,
        identity: SnapshotFileRef,
        destination: Path,
    ) -> Path:
        """Materialize verified bytes atomically at a workspace path."""

    @abstractmethod
    def read_manifest(self, snapshot: CloudStageResultSnapshotRef) -> RevisionManifest:
        """Read the manifest of one sealed snapshot."""

    def list_files(
        self, snapshot: CloudStageResultSnapshotRef
    ) -> tuple[SnapshotFileRef, ...]:
        """Return the exact members named by a sealed snapshot."""
        return self.read_manifest(snapshot).files

    def file_version(self, reference: CloudFileRef) -> str | None:
        """Read the immutable file version from metadata when supported."""
        return None

    def verify_reusable_file(
        self, reference: CloudFileRef, identity: SnapshotFileRef
    ) -> bool:
        """Verify a remote backing for already-authenticated cached bytes if supported.

        Providers without a reusable physical-object identity retain the ordinary
        materializing download. A true result requires verification of the exact
        remote member, not just a matching logical digest or metadata.
        """
        return False

    def verify_file(
        self, reference: CloudFileRef, identity: SnapshotFileRef
    ) -> str | None:
        """Verify file contents and return the provider version if available."""
        raw = self.fetch(reference)
        if mismatch(raw, identity.bytes, identity.sha256):
            raise ViperCloudError("cloud file identity changed")
        return None


__all__ = [
    "GcsRepository",
    "HuggingFaceRepository",
    "PublicationSource",
    "RevisionManifest",
    "ViperCloudDestination",
    "ViperCloudError",
    "ViperCloudProvider",
    "ViperCloudRepository",
    "canonical_json_bytes",
    "copy_version_digest",
    "manifest_revision",
    "resolve_publication_source",
    "source_file",
]
