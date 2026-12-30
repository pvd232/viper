"""Expose provider-neutral ViperCloud publication and retrieval."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Mapping
from functools import partial
from pathlib import Path
from typing import overload

from pydantic import Field, model_validator

import viper._subprocess as subprocess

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
from ._deferred import (
    _graph,
    _hf_publication,
    _promotion,
    _terminal,
    execution_errors,
    gcs,
    huggingface,
    storage,
)
from ._gcs_progress import GcsProgressSink
from ._schema import SHA256, ProtocolModel, RelPath
from .references import (
    BenchmarkFile,
    CloudFileRef,
    CloudStageResultSnapshotRef,
    GcsStageResultSnapshotRef,
    HuggingFaceStageResultSnapshotRef,
    ResolvedFileRef,
    RunFile,
    RunKey,
    SnapshotFileRef,
    StageResultRef,
    StoredFile,
    is_cloud_file,
    is_gcs_file,
    resolve_snapshot_file_ref,
    snapshot_location,
)

CloudReference = CloudFileRef | CloudStageResultSnapshotRef


def _gcs_type() -> type[gcs.GcsProvider]:
    """Load the GCS implementation at provider selection."""
    try:
        return gcs.GcsProvider
    except ModuleNotFoundError as error:
        if (error.name or "").split(".")[0] not in {"google", "requests"}:
            raise
        raise ViperCloudError(
            "GCS provider requires the viper-provenance[gcs] extra"
        ) from error


def _hub_type() -> type[huggingface.HuggingFaceProvider]:
    """Load the Hub implementation at provider selection."""
    try:
        return huggingface.HuggingFaceProvider
    except ModuleNotFoundError as error:
        if (error.name or "").split(".")[0] not in {"huggingface_hub", "requests"}:
            raise
        raise ViperCloudError(
            "Hugging Face provider requires the viper-provenance[hf] extra"
        ) from error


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
            approved = os.environ.get("VIPER_HF_REPOSITORY")
            if approved and repository.repository == approved:
                _hf_publication.check_target(
                    repository.repository, repository.repo_type, approved
                )
                return _hub_type()(
                    self.root,
                    repository.repository,
                    repository.repo_type,
                    token=_hf_publication.repository_token(
                        os.environ.get("VIPER_HF_TOKEN_SECRET", "")
                    ),
                    approved_repository=approved,
                )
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

        files = copy.expected.files
        # Validate the seal first. Each worker owns one slot, including aliases.
        # Only the caller assembles the version map after all checks succeed.
        results: list[str | None] = [None] * len(files)

        def verify(index: int) -> None:
            reference = resolve_snapshot_file_ref(snapshot, files[index])
            results[index] = self.verify_file(reference)

        if (
            len(files) > 1
            and isinstance(snapshot, GcsStageResultSnapshotRef)
            and isinstance(self.provider, _gcs_type())
        ):
            self.provider._run_parallel(
                [partial(verify, i) for i in range(len(files))], limit=4
            )
        else:
            for i in range(len(files)):
                verify(i)

        versions = {
            member.path: version
            for member, version in zip(files, results, strict=True)
            if version is not None
        }
        if len(versions) != len(files):
            return copy, None

        return copy, versions

    def _service_for(self, reference: CloudReference) -> ViperCloud:
        """Reuse this service or construct the service named by a reference."""
        repository = self._repository_for(reference)
        if self.repository == repository:
            return self
        return type(self)(self.root, repository, progress=self.progress)


@overload
def publish(
    source: RunKey,
    destination: ViperCloudDestination,
    *,
    root: Path | None = None,
) -> RunFile: ...


@overload
def publish(
    source: RunKey | tuple[RunFile, ...],
    destination: ViperCloudDestination,
    *,
    root: Path | None = None,
    hosts: tuple[ViperCloudRepository, ...],
    limits: storage.TransferLimits,
    required_files: Mapping[str, ResolvedFileRef] | None = None,
    supporting_roots: tuple[
        RunFile | BenchmarkFile | StageResultRef | ResolvedFileRef,
        ...,
    ] = (),
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> tuple[RunFile, ...]: ...


def publish(
    source: RunKey | tuple[RunFile, ...],
    destination: ViperCloudDestination,
    *,
    root: Path | None = None,
    hosts: tuple[ViperCloudRepository, ...] | None = None,
    limits: storage.TransferLimits | None = None,
    required_files: Mapping[str, ResolvedFileRef] | None = None,
    supporting_roots: tuple[
        RunFile | BenchmarkFile | StageResultRef | ResolvedFileRef,
        ...,
    ] = (),
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> RunFile | tuple[RunFile, ...]:
    """Publish exact saved run bytes and return their additional cloud references.

    Pass a run ID, manifest path, cloud URI or saved reference for one run.
    With hosts, supply transfer limits and one run or a tuple of run references.
    VIPER checks required_files and returns references in host order, then
    source order. Use supporting_roots for separately recorded builds,
    benchmarks and files.

    Publication preserves the original references and workspace settings.
    Progress and verification records live under .viper/promotion.
    """
    if isinstance(source, tuple):
        root = storage.storage_root(root)
    else:
        root, source = _terminal.run_key(source, root)
    if hosts is None:
        if (
            isinstance(source, tuple)
            or limits is not None
            or required_files is not None
            or supporting_roots
        ):
            raise ValueError("multiple roots and copy limits require destination hosts")
        return _promotion.promote_run_to_cloud(root, source, destination)
    if limits is None:
        raise ValueError("additional graph publications require transfer limits")
    roots = (
        source
        if isinstance(source, tuple)
        else (_terminal.resolve_run_reference(source, root=root),)
    )
    request = _promotion.CopyRequest(
        repository_root=root,
        inventory=_graph.PromotionInventory(
            roots=roots,
            supporting_roots=supporting_roots,
            required_files=dict(required_files or {}),
        ),
        hosts=hosts,
        destination=destination,
        limits=limits,
        trusted_source_repositories=trusted_source_repositories,
    )
    package_root = str(Path(__file__).resolve().parents[1])
    environment = dict(os.environ, HF_HUB_DISABLE_XET="1", HF_HUB_DISABLE_TELEMETRY="1")
    environment["PYTHONPATH"] = os.pathsep.join(
        filter(None, (package_root, environment.get("PYTHONPATH")))
    )
    completed = subprocess.run(
        (sys.executable, "-B", "-m", "viper.execution._promotion_worker"),
        cwd=root,
        env=environment,
        input=request.model_dump_json(),
        text=True,
        capture_output=True,
        check=False,
    )
    try:
        completed.check_returncode()
    except subprocess.CalledProcessError as error:
        raise execution_errors.RunPromotionError(
            f"additional publication worker failed: {completed.stderr.strip() or error}"
        ) from error
    try:
        response = json.loads(completed.stdout.splitlines()[-1])
        published = []
        for host, result in zip(hosts, response["publications"], strict=True):
            if result["host"] != host.model_dump(mode="json"):
                raise ValueError("publication host changed")
            if (
                result["source_roots"]
                != request.inventory.model_dump(mode="json")["roots"]
            ):
                raise ValueError("publication roots changed")
            if not result["passed"]:
                raise ValueError("publication is incomplete")
            for source_root, item in zip(
                roots, result["destination_roots"], strict=True
            ):
                copied = RunFile.model_validate(item)
                location = copied.stored_at
                if (
                    copied.snapshot_member() != source_root.snapshot_member()
                    or not is_cloud_file(location)
                    or ViperCloud._repository_for(location) != host
                    or (
                        is_gcs_file(location)
                        and (
                            location.snapshot.owner != destination.owner
                            or location.snapshot.workspace != destination.workspace
                        )
                    )
                ):
                    raise ValueError("publication changed the selected root")
                published.append(copied)
        return tuple(published)
    except (ValueError, KeyError, IndexError, TypeError) as error:
        raise execution_errors.RunPromotionError(
            "publication result is invalid"
        ) from error


__all__ = [
    "publish",
    "GcsRepository",
    "HuggingFaceRepository",
    "ViperCloudDestination",
    "PublicationTarget",
    "ViperCloud",
]
