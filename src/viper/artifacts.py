"""Select and read artifacts from saved runs."""

from __future__ import annotations

from pathlib import Path

from ._artifact_selection import saved_artifact_selection
from ._schema import ArtifactName, RelPath
from .artifact_values import ArtifactObject, StageArtifactRef
from .catalog import CatalogArtifact
from .execution._materialization import artifact_path as resolve_path
from .execution._materialization import artifact_reference as resolve_reference
from .execution._materialization import bind_artifact
from .ids import StageId
from .references import ResolvedBenchmarkResultRef, ResolvedFileRef, RunResultRef


def artifact(
    source: RunResultRef | CatalogArtifact | Path | str,
    stage_id: StageId | None = None,
    artifact_name: ArtifactName | None = None,
    *,
    repository_root: Path | None = None,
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
    with saved_artifact_selection(source, stage_id, artifact_name, repository_root) as (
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
    repository_root: Path | None,
    reference: RunResultRef,
    selection: StageArtifactRef,
    *,
    member: RelPath | None = None,
    benchmark_result: ResolvedBenchmarkResultRef | None = None,
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> ResolvedFileRef:
    """Select an immutable file reference before accessing its payload."""
    return resolve_reference(
        repository_root,
        reference,
        selection,
        member=member,
        benchmark_result=benchmark_result,
        trusted_source_repositories=trusted_source_repositories,
    )


def artifact_path(
    repository_root: Path | None,
    reference: RunResultRef,
    selection: StageArtifactRef,
    *,
    member: RelPath | None = None,
    benchmark_result: ResolvedBenchmarkResultRef | None = None,
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> Path:
    """Resolve a verified path for a consumer inside a storage workflow."""
    return resolve_path(
        repository_root,
        reference,
        selection,
        member=member,
        benchmark_result=benchmark_result,
        trusted_source_repositories=trusted_source_repositories,
    )


__all__ = ["artifact", "artifact_path", "artifact_reference"]
