"""Find a selected output and verify the run that produced it."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path

from ._offload import current_session
from ._schema import ArtifactName
from ._source import RunFetcher
from ._terminal import resolve_benchmark_reference, resolve_run_reference
from ._verification.paths import run_root
from ._verification.storage import RecordResolver
from .artifact_values import ArtifactPointer, StageArtifactRef
from .catalog import CatalogArtifact
from .evidence import VerificationPolicy, VerifiedProducerRun
from .ids import StageId
from .references import ResolvedBenchmarkResultRef, RunResultRef
from .repository import RootError, read_source, resolve_execution_path, resolve_root
from .storage import ArtifactStore, workflow
from .verification import VerificationSession


def select_artifact(
    candidates: Iterable[StageArtifactRef],
    selection: StageArtifactRef | ArtifactName | None = None,
    *,
    default: StageArtifactRef | None = None,
) -> StageArtifactRef:
    """Select an exact pair, unique name, or caller-supplied default without I/O."""
    selected = default if selection is None else selection
    matches = [
        candidate
        for candidate in candidates
        if selected is None
        or candidate == selected
        or (isinstance(selected, str) and candidate.artifact_name == selected)
    ]
    if len(matches) != 1:
        raise ValueError("artifact name is absent or ambiguous; select STAGE.ARTIFACT")
    return matches[0]


@contextmanager
def saved_artifact_selection(
    source: RunResultRef | CatalogArtifact | Path | str,
    stage_id: StageId | None,
    artifact_name: ArtifactName | None,
    repository_root: Path | None,
) -> Iterator[tuple[Path, RunResultRef, StageArtifactRef | None]]:
    """Resolve one saved producer and selection in its storage workflow."""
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
        owner = current_session()
        root = resolve_root(
            owner.root
            if repository_root is None and owner is not None
            else repository_root,
            require_git=False,
        )
    else:
        root, source = resolve_execution_path(
            Path(source), repository_root, require_git=False, operation="write"
        )
    with workflow(root):
        yield root, resolve_run_reference(source, root=root), selection


def artifact_producer(
    root: Path,
    reference: RunResultRef,
    selection: StageArtifactRef | None,
    benchmark_result: ResolvedBenchmarkResultRef | None,
    trusted_source_repositories: frozenset[str],
) -> tuple[RunFetcher, VerificationPolicy, ArtifactPointer, VerifiedProducerRun]:
    """Verify the shared producer records and preserve the caller's source trust."""
    try:
        repository = str(read_source(root).repository)
    except RootError:
        repository = ""
    fetcher = RunFetcher(root, ArtifactStore(root), repository)
    policy = VerificationPolicy(
        trusted_source_repositories=(
            frozenset({repository}) if repository else frozenset()
        )
        | trusted_source_repositories
    )
    producer = VerificationSession(policy, RecordResolver(fetcher)).verify_producer(
        reference
    )
    run = producer.plan.run
    selected = run.estimator if selection is None else selection
    if (
        benchmark_result is None
        and run.benchmark_id is not None
        and selected == run.estimator
    ):
        path = root / run_root(run) / "benchmark.result.yaml"
        if path.exists() or path.is_symlink():
            benchmark_result = resolve_benchmark_reference(root, path, fetcher=fetcher)
        else:
            benchmark_result = fetcher.store.discover_terminal(
                path.relative_to(root).as_posix(), ResolvedBenchmarkResultRef
            )
    pointer = ArtifactPointer(
        run=reference, artifact=selected, benchmark_result=benchmark_result
    )
    return fetcher, policy, pointer, producer
