"""Expose provider-neutral ViperCloud publication and retrieval."""

from __future__ import annotations

import sys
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
    validate_snapshot_copy,
)
from ._gcs_progress import GcsProgressSink
from ._schema import ProtocolModel, RelPath
from .references import (
    CloudFileRef,
    CloudStageResultSnapshotRef,
    GcsFileRef,
    GcsStageResultSnapshotRef,
    HuggingFaceFileRef,
    HuggingFaceStageResultSnapshotRef,
    ResolvedFileRef,
    SnapshotFileRef,
    resolve_snapshot_file_ref,
)

if TYPE_CHECKING:
    from .gcs import GcsProvider
    from .huggingface import HuggingFaceProvider

CloudReference = CloudFileRef | CloudStageResultSnapshotRef


def huggingface_provider(provider: ViperCloudProvider) -> HuggingFaceProvider | None:
    """Recognize a concrete Hub provider without importing an unused SDK."""
    if "viper.huggingface" in sys.modules:
        from .huggingface import HuggingFaceProvider  # noqa: PLC0415

        if isinstance(provider, HuggingFaceProvider):
            return provider
    return None


def gcs_provider(provider: ViperCloudProvider) -> GcsProvider | None:
    """Recognize a concrete GCS provider without importing an unused SDK."""
    if "viper.gcs" in sys.modules:
        from .gcs import GcsProvider  # noqa: PLC0415

        if isinstance(provider, GcsProvider):
            return provider
    return None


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
        if self.gcp_service_account is not None and (
            not self.google_project_id or not isinstance(self.repository, GcsRepository)
        ):
            raise ValueError(
                "attached GCP identity requires a GCS repository and project_id"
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
            try:
                from .gcs import GcsProvider  # noqa: PLC0415
            except ModuleNotFoundError as error:
                raise ViperCloudError(
                    "GCS provider requires the viper-provenance[gcs] extra"
                ) from error
            return GcsProvider(
                self.root,
                repository.bucket,
                prefix=repository.prefix,
                progress=self.progress,
            )
        if isinstance(repository, HuggingFaceRepository):
            try:
                from .huggingface import HuggingFaceProvider  # noqa: PLC0415
            except ModuleNotFoundError as error:
                raise ViperCloudError(
                    "Hugging Face provider requires the viper-provenance[hf] extra"
                ) from error
            return HuggingFaceProvider(
                self.root,
                repository.repository,
                repository.repo_type,
            )
        raise ViperCloudError("unsupported ViperCloud repository")

    @staticmethod
    def _repository_for(reference: CloudReference) -> ViperCloudRepository:
        """Return the repository named in the cloud reference."""
        if isinstance(reference, (GcsFileRef, GcsStageResultSnapshotRef)):
            return GcsRepository(bucket=reference.bucket, prefix=reference.prefix)
        if isinstance(
            reference, (HuggingFaceFileRef, HuggingFaceStageResultSnapshotRef)
        ):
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
            try:
                from google.auth.compute_engine import Credentials  # noqa: PLC0415
                from google.cloud import storage as gcs_storage  # noqa: PLC0415

                from .gcs import GcsProvider  # noqa: PLC0415
            except ModuleNotFoundError as error:
                raise ViperCloudError(
                    "GCS provider requires the viper-provenance[gcs] extra"
                ) from error
            credentials = Credentials(service_account_email=target.gcp_service_account)
            client = gcs_storage.Client(
                project=target.google_project_id, credentials=credentials
            )
            provider = GcsProvider(
                root, repository.bucket, prefix=repository.prefix, client=client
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
        if not isinstance(
            location,
            (GcsFileRef, HuggingFaceFileRef),
        ):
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

    def verify_file(self, reference: ResolvedFileRef) -> None:
        """Verify a cloud file against its original artifact identity."""
        location = reference.stored_at
        if not isinstance(
            location,
            (GcsFileRef, HuggingFaceFileRef),
        ):
            raise TypeError("resolved file is not cloud-backed")
        service = self._service_for(location)
        service.provider.verify_file(
            location,
            reference.snapshot_member(),
        )

    def manifest_matches(
        self, snapshot: CloudStageResultSnapshotRef, expected: RevisionManifest
    ) -> bool:
        """Match the destination repository, address, and complete sealed manifest."""
        if ViperCloud._repository_for(snapshot) != self.repository:
            return False
        if isinstance(snapshot, GcsStageResultSnapshotRef) and (
            snapshot.owner != expected.owner
            or snapshot.workspace != expected.workspace
            or snapshot.revision != expected.revision
        ):
            return False
        if (provider := huggingface_provider(self.provider)) is not None:
            return provider.read_manifest(snapshot) == expected
        return self.list_files(snapshot) == expected.files

    def verify_copy(self, value: object) -> SnapshotCopy:
        """Validate an exact snapshot copy and independently verify its cloud bytes."""
        copy = validate_snapshot_copy(SnapshotCopy.model_validate(value))
        if copy.published is None:
            raise ViperCloudError("snapshot copy is not published")
        snapshot = copy.published
        if not self.manifest_matches(snapshot, copy.expected):
            detail = (
                "manifest"
                if huggingface_provider(self.provider) is not None
                else "file inventory"
            )
            raise ViperCloudError(f"snapshot copy {detail} differs")
        for member in copy.expected.files:
            self.verify_file(resolve_snapshot_file_ref(snapshot, member))
        return copy

    def _service_for(self, reference: CloudReference) -> ViperCloud:
        """Reuse this service or construct the service named by a reference."""
        repository = self._repository_for(reference)
        if self.repository == repository:
            return self
        return type(self)(self.root, repository, progress=self.progress)


__all__ = ["PublicationTarget", "ViperCloud"]
