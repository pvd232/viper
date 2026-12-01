"""Select and read artifacts from saved runs."""

from __future__ import annotations

from pathlib import Path

from ._artifact_selection import artifact_producer, saved_artifact_selection
from ._offload import current_session
from ._schema import ArtifactName, RelPath
from .artifact_values import ArtifactObject, StageArtifactRef
from .catalog import CatalogArtifact
from .execution._materialization import (
    bind_artifact,
    bind_members,
    materialize_verified_artifact,
)
from .ids import StageId
from .references import ResolvedBenchmarkResultRef, ResolvedFileRef, RunResultRef
from .serialization import document_digest
from .verification import verify_producer_artifact


def artifact(
    source: RunResultRef | CatalogArtifact | Path | str,
    stage_id: StageId | None = None,
    artifact_name: ArtifactName | None = None,
    *,
    root: Path | None = None,
    benchmark_result: ResolvedBenchmarkResultRef | None = None,
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> ArtifactObject:
    """Open the declared estimator or a selected artifact from a saved run.

    Accept a catalog artifact, a run reference, or a local or discoverable result path.
    The catalog row supplies its own selection. For a run, omit both names to
    select its frozen estimator; supply both to select another output. Missing
    payloads are restored when a file is opened. A benchmarked estimator requires
    passed benchmark evidence; the accessor can recover its registered canonical result.
    """
    with saved_artifact_selection(source, stage_id, artifact_name, root) as (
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
    reference: RunResultRef,
    selection: StageArtifactRef,
    *,
    root: Path | None = None,
    member: RelPath | None = None,
    benchmark_result: ResolvedBenchmarkResultRef | None = None,
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> ResolvedFileRef:
    """Select the expected immutable file reference before accessing its payload."""
    _, _, members = bind_members(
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
    reference: RunResultRef,
    selection: StageArtifactRef,
    *,
    root: Path | None = None,
    member: RelPath | None = None,
    benchmark_result: ResolvedBenchmarkResultRef | None = None,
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
        materialization_path=None,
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


__all__ = ["artifact", "artifact_path", "artifact_reference"]
