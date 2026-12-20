"""Select and read artifacts from saved runs."""

from __future__ import annotations

import stat
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ._artifact_selection import artifact_producer, saved_artifact_selection
from ._cloud import LocalSource
from ._offload import current_session
from ._schema import ArtifactName, RelPath
from ._storage_registry import (
    RetentionPreference,
    StorageRegistry,
    StorageRegistryError,
)
from .artifact_values import Artifact, ArtifactPointer, StageArtifactRef
from .catalog import CatalogArtifact, CatalogFile
from .execution._materialization import (
    bind_artifact,
    bind_members,
    materialize_verified_artifact,
)
from .ids import StageId
from .references import (
    BenchmarkFile,
    ResolvedFileRef,
    RunFile,
    RunKey,
    resolve_snapshot_file_ref,
)
from .repository import PathError, resolve_path
from .serialization import document_digest
from .storage import load_storage_settings, storage_root
from .verification import verify_producer_artifact


class ArtifactLocalCopy(BaseModel):
    """Compare a registered local path with its saved stat observation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    location: LocalSource
    state: Literal["unchanged", "changed", "missing", "unreadable"]


class ArtifactMemberStorage(BaseModel):
    """Observe one member's policy, local copies, and recorded remote backing.

    Remote references describe previously verified local proofs. Observation
    performs no current remote existence check or payload verification.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    file: CatalogFile
    offload_allowed_by_policy: bool | None
    local: tuple[ArtifactLocalCopy, ...]
    remote: tuple[ResolvedFileRef, ...]


class ArtifactStorageStatus(BaseModel):
    """Describe local storage observations independently of deletion readiness.

    A missing preference or member policy means registration metadata is absent.
    Policy permission leaves publication, active-reader, and custody checks to
    cleanup. Local observations compare metadata without reading payload bytes.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    workspace: Path = Field(
        description="Workspace whose registry supplies local copy paths."
    )
    artifact: CatalogArtifact = Field(
        description="Catalog identity whose storage was observed."
    )
    preference: RetentionPreference | None = Field(
        description="Saved artifact preference, or absent registration."
    )
    default_offload: bool = Field(
        description="Current workspace default used by inherited policy."
    )
    members: tuple[ArtifactMemberStorage, ...] = Field(
        description="Policy and observed locations for each artifact member."
    )

    @property
    def retention_policy(self) -> Literal["keep", "offload", "unknown"]:
        """Resolve this artifact's preference against the workspace default."""
        if self.preference is None:
            return "unknown"
        if self.preference == "inherit":
            return "offload" if self.default_offload else "keep"
        return self.preference

    @property
    def effective_policy(self) -> Literal["keep", "offload", "mixed", "unknown"]:
        """Summarize shared-byte eligibility across every artifact member."""
        permissions = {member.offload_allowed_by_policy for member in self.members}
        if None in permissions or not permissions:
            return "unknown"
        if len(permissions) > 1:
            return "mixed"
        return "offload" if True in permissions else "keep"


def _observe_local_copy(
    root: Path, location: LocalSource, size: int
) -> ArtifactLocalCopy:
    """Stat one confined registered path while allowing a missing file."""
    state: Literal["unchanged", "changed", "missing", "unreadable"]
    try:
        # The write-path resolver allows absence; this function only calls lstat.
        status = resolve_path(root, location.path, operation="write").lstat()
        state = (
            "unchanged"
            if stat.S_ISREG(status.st_mode)
            and status.st_size == size
            and LocalSource.observation(status) == location.observed_stat
            else "changed"
        )
    except FileNotFoundError:
        state = "missing"
    except PathError:
        state = "changed"
    except OSError:
        state = "unreadable"
    return ArtifactLocalCopy(location=location, state=state)


def _recorded_remote_copies(
    registry: StorageRegistry, member: CatalogFile
) -> tuple[ResolvedFileRef, ...]:
    """Read local backing proofs, preserving each matching copy's own path."""
    references = set(registry.file_backings(member.file))
    for copy in registry.backings(member.snapshot, identity=member.file):
        assert copy.published is not None
        references.update(
            resolve_snapshot_file_ref(copy.published, file)
            for file in copy.source_files
            if (file.sha256, file.bytes) == (member.file.sha256, member.file.bytes)
        )
    return tuple(sorted(references, key=lambda reference: reference.model_dump_json()))


def artifact_storage(
    artifact: CatalogArtifact,
    *,
    root: Path | None = None,
) -> ArtifactStorageStatus:
    """Observe one artifact through the same metadata readers used for a batch."""
    return artifact_storage_many((artifact,), root=root)[0]


def artifact_storage_many(
    artifacts: Sequence[CatalogArtifact],
    *,
    root: Path | None = None,
) -> tuple[ArtifactStorageStatus, ...]:
    """Observe artifacts with request-scoped policy, copy, and backing reads.

    Each artifact retains its own preference and registration evidence. Payloads,
    publication work, and registry contents remain unchanged; remote backing
    reflects earlier verification rather than current remote availability.
    """
    root = storage_root(root)
    registry = StorageRegistry(root, observation_only=True)
    default_offload = load_storage_settings(root).offload
    policy_cache: dict[tuple[str, int], bool] = {}
    observed: dict[tuple[str, int], ArtifactMemberStorage] = {}
    results = []
    for artifact in artifacts:
        source = artifact.files[0].snapshot
        if any(member.snapshot != source for member in artifact.files):
            raise StorageRegistryError("artifact members belong to different snapshots")
        selection = StageArtifactRef(
            stage_id=artifact.stage_id, artifact_name=artifact.artifact_name
        )
        preference, permissions = registry.artifact_policy(
            source,
            selection,
            default_offload=default_offload,
            policy_cache=policy_cache,
        )
        if preference is not None and set(permissions) != {
            member.file for member in artifact.files
        }:
            raise StorageRegistryError(
                "catalog artifact differs from registered membership"
            )
        members = []
        for member in artifact.files:
            identity = (member.file.sha256, member.file.bytes)
            if identity not in observed:
                observed[identity] = ArtifactMemberStorage(
                    file=member,
                    offload_allowed_by_policy=None,
                    local=tuple(
                        _observe_local_copy(root, location, member.file.bytes)
                        for location in registry.locations(member.file)
                    ),
                    remote=_recorded_remote_copies(registry, member),
                )
            members.append(
                observed[identity].model_copy(
                    update={
                        "file": member,
                        "offload_allowed_by_policy": permissions.get(member.file),
                    }
                )
            )
        results.append(
            ArtifactStorageStatus(
                workspace=root,
                artifact=artifact,
                preference=preference,
                default_offload=default_offload,
                members=tuple(members),
            )
        )
    return tuple(results)


def artifact(
    run: RunKey | CatalogArtifact | ArtifactPointer,
    name: ArtifactName | None = None,
    *,
    stage: StageId | None = None,
    root: Path | None = None,
    benchmark_result: BenchmarkFile | None = None,
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> Artifact:
    """Select a saved output for reading or reuse in a new stage.

    Supply a manifest, run ID, cloud URI, immutable run reference, catalog row,
    or an ArtifactPointer exported by a previous selection.
    Omit the name for the declared estimator. A name selects a unique output.
    Qualify repeated names with stage=. A catalog row or pointer carries its
    own selection. Verification precedes binding. Reading retrieves the payload.
    """
    if isinstance(run, ArtifactPointer):
        if name is not None or stage is not None or benchmark_result is not None:
            raise ValueError("artifact pointer already specifies the selection")
        name = run.artifact.artifact_name
        stage = run.artifact.stage_id
        benchmark_result = run.benchmark_result
        run = run.run
    with saved_artifact_selection(run, stage, name, root) as (
        root,
        reference,
        selection,
    ):
        return bind_artifact(
            root,
            reference,
            selection,
            benchmark_result=benchmark_result,
            trusted_source_repositories=trusted_source_repositories,
        )


def artifact_reference(
    reference: RunFile,
    selection: StageArtifactRef,
    *,
    root: Path | None = None,
    member: RelPath | None = None,
    benchmark_result: BenchmarkFile | None = None,
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> ResolvedFileRef:
    """Select the expected immutable file reference before accessing its payload."""
    _, _, members, _, _ = bind_members(
        root,
        reference,
        selection,
        benchmark_result,
        trusted_source_repositories,
    )
    if None in members:
        return members[None]
    if member is None:
        raise ValueError("select an exact artifact bundle member")
    if member not in members:
        raise ValueError("artifact bundle does not contain the selected member")
    return members[member]


def artifact_path(
    reference: RunFile,
    selection: StageArtifactRef,
    *,
    root: Path | None = None,
    member: RelPath | None = None,
    benchmark_result: BenchmarkFile | None = None,
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> Path:
    """Return the verified local path of a selected artifact or bundle member.

    A single-file artifact always selects its declared file. For a bundle,
    member selects an exact relative path; omit it to obtain the whole bundle.
    """
    owner = current_session()
    if owner is None:
        raise ValueError("artifact_path requires an active storage.workflow")
    root = owner.root if root is None else root.resolve(strict=True)
    if owner.root != root:
        raise ValueError("artifact path belongs to another workflow root")
    fetcher, policy, pointer, producer = artifact_producer(
        root, reference, selection, benchmark_result, trusted_source_repositories
    )
    store = fetcher.store
    _, verified = verify_producer_artifact(
        pointer,
        verified_run=producer,
        policy=policy,
        expected_data_role=None,
        fetcher=fetcher,
    )
    if verified.artifact.kind == "bundle" and member is not None:
        for selected, file in zip(
            verified.artifact.members, verified.references, strict=True
        ):
            if selected.relative_path == member:
                return store.adopt_verified_reference(file, fetcher.path(file))
        raise ValueError("artifact bundle does not contain the selected member")
    target = f"{store.store}/bundles/{document_digest(pointer)}"
    return materialize_verified_artifact(root, target, verified)


__all__ = [
    "ArtifactLocalCopy",
    "ArtifactMemberStorage",
    "ArtifactStorageStatus",
    "artifact",
    "artifact_path",
    "artifact_reference",
    "artifact_storage",
]
