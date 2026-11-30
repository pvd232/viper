"""Select and read artifacts from saved runs."""

from __future__ import annotations

from pathlib import Path

from ._schema import ArtifactName, RelPath
from .artifact_values import ArtifactObject, StageArtifactRef
from .catalog import CatalogArtifact
from .execution._materialization import artifact_path as resolve_path
from .execution._materialization import artifact_reference as resolve_reference
from .execution._materialization import bind_artifact
from .execution._restore import resolve_run_reference
from .ids import StageId
from .references import ResolvedBenchmarkResultRef, ResolvedFileRef, RunResultRef
from .repository import resolve_root
from .storage import workflow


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
    selection = None
    if isinstance(source, CatalogArtifact):
        if stage_id is not None or artifact_name is not None:
            raise ValueError("catalog artifact already specifies the selection")
        selection = StageArtifactRef(
            stage_id=source.stage_id, artifact_name=source.artifact_name
        )
        source = source.run
    elif (stage_id is None) != (artifact_name is None):
        raise ValueError("stage_id and artifact_name must be supplied together")
    elif stage_id is not None and artifact_name is not None:
        selection = StageArtifactRef(stage_id=stage_id, artifact_name=artifact_name)

    if isinstance(source, RunResultRef):
        return bind_artifact(
            repository_root,
            source,
            selection,
            benchmark_result=benchmark_result,
            trusted_source_repositories=trusted_source_repositories,
        )
    path = Path(source)
    if repository_root is None:
        path = path.absolute()
        root = resolve_root(path.parent, require_git=False)
    else:
        root = resolve_root(repository_root, require_git=False)
    with workflow(root):
        reference = resolve_run_reference(root, path)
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
