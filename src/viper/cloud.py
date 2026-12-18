"""Expose provider-neutral ViperCloud publication and retrieval."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import Field, model_validator

from ._cloud import (
    GcsRepository,
    HuggingFaceRepository,
    PublicationSource,
    RevisionManifest,
    SnapshotCopy,
    ViperCloudDestination,
    ViperCloudError,
    ViperCloudProvider,
    ViperCloudRepository,
    copy_version_digest,
    validate_snapshot_copy,
)
from ._gcs_progress import GcsProgressSink
from ._schema import SHA256, ProtocolModel, RelPath
from .references import (
    CloudFileRef,
    CloudStageResultSnapshotRef,
    GcsStageResultSnapshotRef,
    HuggingFaceStageResultSnapshotRef,
    ResolvedFileRef,
    SnapshotFileRef,
    StoredFile,
    is_cloud_file,
    resolve_snapshot_file_ref,
    snapshot_location,
)

if TYPE_CHECKING:
    from .gcs import GcsProvider
    from .huggingface import HuggingFaceProvider

CloudReference = CloudFileRef | CloudStageResultSnapshotRef


def _gcs_type() -> type[GcsProvider]:
    """Load the GCS implementation at provider selection."""
    try:
        from .gcs import GcsProvider  # noqa: PLC0415
    except ModuleNotFoundError as error:
        if (error.name or "").split(".")[0] not in {"google", "requests"}:
            raise
        raise ViperCloudError(
            "GCS provider requires the viper-provenance[gcs] extra"
        ) from error
    return GcsProvider


def _hub_type() -> type[HuggingFaceProvider]:
    """Load the Hub implementation at provider selection."""
    try:
        from .huggingface import HuggingFaceProvider  # noqa: PLC0415
    except ModuleNotFoundError as error:
        if (error.name or "").split(".")[0] not in {"huggingface_hub", "requests"}:
            raise
        raise ViperCloudError(
            "Hugging Face provider requires the viper-provenance[hf] extra"
        ) from error
    return HuggingFaceProvider


class PublicationTarget(ProtocolModel):
    """Select a cloud destination and any required attached GCP identity."""

    repository: ViperCloudRepository = Field(
        description="Cloud repository to publish to."
    )
    destination: ViperCloudDestination = Field(
        description="Logical publication workspace."
    )
    google_project_id: str | None = Field(
        default=None, description="Google Cloud quota identifier."
    )
    gcp_service_account: str | None = Field(
        default=None, description="Required attached GCP service-account email."
    )

    @model_validator(mode="after")
    def require_attached_identity_configuration(self) -> PublicationTarget:
        """Require the GCP configuration needed by attached credentials."""
        if self.gcp_service_account is None and self.google_project_id is None:
            return self
        if (
            not (self.gcp_service_account or "").strip()
            or not (self.google_project_id or "").strip()
            or not isinstance(self.repository, GcsRepository)
        ):
            raise ValueError(
                "attached GCP identity requires a GCS repository and project_id"
                " plus a service account"
            )
        return self


class ViperCloud:
    """Publish and retrieve artifacts through the selected storage provider."""

    def __init__(
        self,
        root: Path,
        repository: ViperCloudRepository,
        *,
        provider: ViperCloudProvider | None = None,
        progress: GcsProgressSink | None = None,
    ) -> None:
        """Bind one workspace to its configured cloud repository."""
        self.root = root.resolve(strict=True)
        self.repository = repository
        self.progress = progress
        self.provider = provider or self._create_provider(repository)

    def _create_provider(
        self,
        repository: ViperCloudRepository,
    ) -> ViperCloudProvider:
        """Construct the provider selected by validated workspace settings."""
        if isinstance(repository, GcsRepository):
            return _gcs_type()(
                self.root,
                repository.bucket,
                prefix=repository.prefix,
                progress=self.progress,
            )
        if isinstance(repository, HuggingFaceRepository):
            return _hub_type()(
                self.root,
                repository.repository,
                repository.repo_type,
            )
        raise ViperCloudError("unsupported ViperCloud repository")

    @staticmethod
    def _repository_for(reference: CloudReference) -> ViperCloudRepository:
        """Return the repository named in the cloud reference."""
        if isinstance(reference, StoredFile):
            reference = reference.snapshot
        if isinstance(reference, GcsStageResultSnapshotRef):
            return GcsRepository(bucket=reference.bucket, prefix=reference.prefix)
        if isinstance(reference, HuggingFaceStageResultSnapshotRef):
            return HuggingFaceRepository(
                repository=reference.repository, repo_type=reference.repo_type
            )
        raise TypeError("reference is not cloud-backed")

    @classmethod
    def for_target(cls, root: Path, target: PublicationTarget) -> ViperCloud:
        """Use an explicitly attached GCP identity when the target requires it."""
        repository = target.repository
        if target.gcp_service_account is not None:
            if not isinstance(repository, GcsRepository):
                raise ViperCloudError("attached credentials require GCS")
            provider = _gcs_type().for_identity(
                root,
                repository,
                project_id=target.google_project_id,
                service_account=target.gcp_service_account,
            )
            return cls(root, repository, provider=provider)
        return cls(root, repository)

    @classmethod
    def for_reference(cls, root: Path, reference: CloudReference) -> ViperCloud:
        """Construct the service that owns one self-describing cloud reference."""
        return cls(root, cls._repository_for(reference))

    def publish(
        self,
        destination: ViperCloudDestination,
        sources: Mapping[RelPath, PublicationSource],
        *,
        attempts: int = 3,
    ) -> tuple[CloudStageResultSnapshotRef, tuple[SnapshotFileRef, ...]]:
        """Publish a snapshot with the requested number of attempts."""
        return self.provider.publish(destination, sources, attempts=attempts)

    def fetch(self, location: CloudFileRef) -> bytes:
        """Return verified bytes from the provider named by the reference."""
        service = self._service_for(location)
        return service.provider.fetch(location)

    def fetch_to_path(self, reference: ResolvedFileRef, destination: Path) -> Path:
        """Materialize a verified reference at one local workspace path."""
        location = reference.stored_at
        if not is_cloud_file(location):
            raise TypeError("resolved file is not cloud-backed")
        service = self._service_for(location)
        return service.provider.fetch_to_path(
            location,
            reference.snapshot_member(),
            destination,
        )

    def list_files(
        self,
        snapshot: CloudStageResultSnapshotRef,
    ) -> tuple[SnapshotFileRef, ...]:
        """Return the exact members of one sealed provider snapshot."""
        service = self._service_for(snapshot)
        return service.provider.list_files(snapshot)

    def verify_file(self, reference: ResolvedFileRef) -> str | None:
        """Verify a cloud file against its original artifact identity."""
        location = reference.stored_at
        if not is_cloud_file(location):
            raise TypeError("resolved file is not cloud-backed")
        service = self._service_for(location)
        return service.provider.verify_file(location, reference.snapshot_member())

    def manifest_matches(
        self, snapshot: CloudStageResultSnapshotRef, expected: RevisionManifest
    ) -> bool:
        """Match the destination repository, address, and complete sealed manifest."""
        if ViperCloud._repository_for(snapshot) != self.repository:
            return False
        if isinstance(snapshot, GcsStageResultSnapshotRef) and (
            snapshot.owner,
            snapshot.workspace,
            snapshot.revision,
        ) != (expected.owner, expected.workspace, expected.revision):
            return False
        return self.provider.read_manifest(snapshot) == expected

    def matches_copy_version(self, copy: SnapshotCopy, trusted_digest: SHA256) -> bool:
        """Compare current file versions to a digest from a trusted verification."""
        snapshot = copy.published
        if snapshot is None or not self.manifest_matches(snapshot, copy.expected):
            return False

        versions: dict[RelPath, str] = {}
        for member in copy.expected.files:
            location = snapshot_location(snapshot, member.path)
            version = self.provider.file_version(location)
            if version is None:
                return False
            versions[member.path] = version
        return copy_version_digest(copy, versions) == trusted_digest

    def verify_copy(self, value: object) -> SnapshotCopy:
        """Verify the complete cloud copy against its original inventory."""
        copy, _ = self.verify_copy_with_versions(value)
        return copy

    def verify_copy_with_versions(
        self, value: object
    ) -> tuple[SnapshotCopy, dict[RelPath, str] | None]:
        """Verify every member and return its version if all are available."""
        copy = validate_snapshot_copy(SnapshotCopy.model_validate(value))
        if copy.published is None:
            raise ViperCloudError("snapshot copy is not published")

        snapshot = copy.published
        if not self.manifest_matches(snapshot, copy.expected):
            detail = (
                "manifest"
                if isinstance(snapshot, HuggingFaceStageResultSnapshotRef)
                else "file inventory"
            )
            raise ViperCloudError(f"snapshot copy {detail} differs")

        versions: dict[RelPath, str] = {}
        for member in copy.expected.files:
            reference = resolve_snapshot_file_ref(snapshot, member)
            version = self.verify_file(reference)
            if version is not None:
                versions[member.path] = version

        if len(versions) != len(copy.expected.files):
            return copy, None

        return copy, versions

    def _service_for(self, reference: CloudReference) -> ViperCloud:
        """Reuse this service or construct the service named by a reference."""
        repository = self._repository_for(reference)
        if self.repository == repository:
            return self
        return type(self)(self.root, repository, progress=self.progress)


__all__ = [
    "GcsRepository",
    "HuggingFaceRepository",
    "ViperCloudDestination",
    "PublicationTarget",
    "ViperCloud",
]
