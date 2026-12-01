from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import yaml

from .._cloud import PublicationSource, source_file
from .._offload import current_session
from .._schema import ArtifactName, RelPath
from .._source import RunFetcher
from .._verification.attempt import verify_stage_application
from .._verification.paths import run_root
from .._verification.storage import RecordResolver, read_snapshot_file
from ..artifact_values import (
    ResolvedArtifact,
    ResolvedBundleArtifact,
    ResolvedBundleMember,
    ResolvedSingleFileArtifact,
)
from ..catalog import Catalog
from ..evidence import (
    StorageFetcher,
    VerificationPolicy,
    VerifiedRunResult,
    attempt_reuse_candidates,
)
from ..ids import InputName, MetricId
from ..inputs import DownloadSourceClosureReceipt, ResolvedInputRef
from ..metrics import MetricSpec
from ..references import (
    ResolvedFileRef,
    ResolvedGitFileRef,
    SnapshotFileRef,
    StageResultSnapshotRef,
    resolve_snapshot_file_ref,
)
from ..reuse import (
    ResolvedStageReuseRef,
    ReusedStageCompletion,
    ReusedStageFile,
    StageReuseCandidate,
    StageReuseKey,
    StageReuseReceipt,
)
from ..runs import RunResult
from ..serialization import serialize_document
from ..stages import (
    ComputationApplication,
    ComputationApplicationUnion,
    ComputationResult,
)
from ..storage import (
    ArtifactStore,
    StorageDestination,
)
from ..verification import (
    executed_reuse_metric_evidence,
    expected_reused_files,
    verify_run_result,
)


@dataclass(frozen=True)
class ReuseStageResult:
    """Return the resolved target stage and its source-file mapping."""

    resolved: ComputationResult
    snapshot: StageResultSnapshotRef
    files: dict[RelPath, SnapshotFileRef]


def _remap_artifacts(
    source: ComputationResult,
    target: ComputationApplication,
) -> tuple[
    dict[ArtifactName, ResolvedArtifact],
    tuple[ReusedStageFile, ...],
    dict[RelPath, SnapshotFileRef],
]:
    """Map source artifact bytes onto the target run's declared paths."""
    if set(source.artifacts) != set(target.outputs.keys()):
        raise ValueError("reuse source artifact names differ from the target")
    artifacts: dict[ArtifactName, ResolvedArtifact] = {}
    for name in sorted(source.artifacts):
        source_artifact = source.artifacts[name]
        target_spec = target.outputs[name]
        if source_artifact.kind != target_spec.kind:
            raise ValueError("reuse source artifact kind differs from the target")
        if isinstance(source_artifact, ResolvedSingleFileArtifact):
            target_file = source_artifact.file.model_copy(
                update={"path": target_spec.path}
            )
            artifacts[name] = ResolvedSingleFileArtifact(
                relative_path=target_spec.relative_path,
                file=target_file,
            )
            continue
        if not isinstance(source_artifact, ResolvedBundleArtifact):
            raise ValueError("reuse source artifact is unsupported")
        members = []
        for member in source_artifact.members:
            target_file = member.file.model_copy(
                update={"path": f"{target_spec.path}/{member.relative_path}"}
            )
            members.append(
                ResolvedBundleMember(
                    relative_path=member.relative_path,
                    file=target_file,
                )
            )
        artifacts[name] = ResolvedBundleArtifact(
            relative_path=target_spec.relative_path,
            members=tuple(members),
        )
    receipt_files = tuple(
        ReusedStageFile(artifact_name=name, source=original, target=remapped)
        for name, original, remapped in expected_reused_files(
            source.artifacts, artifacts
        )
    )
    return (
        artifacts,
        receipt_files,
        {file.target.path: file.source for file in receipt_files},
    )


def reuse_stage(
    *,
    root: Path,
    catalog: Catalog,
    key: StageReuseKey,
    stage: ComputationApplicationUnion,
    application: ResolvedFileRef,
    inputs: dict[InputName, ResolvedInputRef],
    captured_inputs: dict[InputName, SnapshotFileRef],
    input_paths: dict[str, Path],
    resolved_stage_path: str,
    fetcher: StorageFetcher,
    policy: VerificationPolicy,
    store: ArtifactStore,
    destination: StorageDestination,
    metrics: dict[MetricId, MetricSpec],
    lockfile: ResolvedGitFileRef,
    download_source_closure: DownloadSourceClosureReceipt | None = None,
    candidate: StageReuseCandidate | None = None,
    verified_source: VerifiedRunResult | None = None,
) -> ReuseStageResult | None:
    """Verify a catalog hit and materialize its reused result."""
    del metrics
    candidate = catalog.reuse_candidate(key) if candidate is None else candidate
    if candidate is None:
        return None
    if candidate.key != key:
        return None
    try:
        source_run = RecordResolver(fetcher).resolve(
            candidate.source_run,
            RunResult.model_validate,
            "reuse source run is invalid",
        )
        verified = verified_source
        if verified is None:
            verified = verify_run_result(source_run, policy=policy, fetcher=fetcher)
        if source_run != verified.result or candidate.source_run.stored_at.path != (
            f"{run_root(verified.plan.run)}/resolved.yaml"
        ):
            return None
        rebuilt = next(
            (
                item
                for item in attempt_reuse_candidates(
                    candidate.source_run,
                    verified,
                    candidate.attempt_id,
                )
                if item.source_stage == candidate.source_stage
            ),
            None,
        )
        if rebuilt != candidate:
            return None
        source = verified.attempt_stages.get(candidate.attempt_id, {}).get(key.stage_id)
        if not isinstance(source, ComputationResult):
            return None
        artifacts, receipt_files, publication_files = _remap_artifacts(source, stage)
        attempt = next(
            item
            for item in verified.attempts
            if item.attempt_id == candidate.attempt_id
        )
        if isinstance(source.completion, ReusedStageCompletion):
            source_receipt = verified.attempt_reuse.get(candidate.attempt_id, {}).get(
                key.stage_id
            )
            if source_receipt is None:
                return None
            metric_evidence = source_receipt.metrics
        else:
            metric_evidence = executed_reuse_metric_evidence(
                verified, attempt, key.stage_id, stage.metric_ids
            )
        source_bytes: dict[RelPath, PublicationSource] = {}
        managed = current_session() is not None and isinstance(fetcher, RunFetcher)
        for target_path, member in publication_files.items():
            if managed and isinstance(fetcher, RunFetcher):
                reference = resolve_snapshot_file_ref(
                    candidate.source_stage.snapshot, member
                )
                source_bytes[target_path] = fetcher.store.adopt_verified_reference(
                    reference, fetcher.path(reference)
                )
            else:
                source_bytes[target_path] = read_snapshot_file(
                    candidate.source_stage.snapshot, member, fetcher=fetcher
                )
        for input_name, captured in captured_inputs.items():
            if captured.path in publication_files:
                raise ValueError("captured input conflicts with a reused artifact")
            path = input_paths[input_name]
            if source_file(root, captured.path, path) != captured:
                raise ValueError("captured input changed before reuse publication")
            publication_files[captured.path] = captured
            source_bytes[captured.path] = path if managed else path.read_bytes()
    except (
        KeyError,
        OSError,
        StopIteration,
        UnicodeDecodeError,
        ValueError,
        yaml.YAMLError,
    ):
        return None
    completed_at = datetime.now(UTC)
    receipt = StageReuseReceipt(
        stage_id=key.stage_id,
        key=key,
        source_run=candidate.source_run,
        source_attempt=candidate.source_attempt,
        source_stage=candidate.source_stage,
        files=receipt_files,
        metrics=metric_evidence,
        completed_at=completed_at,
    )
    receipt_path = resolved_stage_path.replace("resolved.yaml", "reuse.yaml")
    published = ArtifactStore(root).write(
        {receipt_path: serialize_document(receipt)},
        destination=destination if current_session() is None else None,
    )[receipt_path]
    receipt_reference = ResolvedStageReuseRef.model_validate(
        published.model_dump(mode="json")
    )
    resolved = ComputationResult(
        kind=stage.kind,
        application=application,
        completion=ReusedStageCompletion(
            receipt=receipt_reference,
            lockfile=lockfile,
        ),
        artifacts=artifacts,
        inputs=inputs,
        completed_at=completed_at,
        download_source_closure=download_source_closure,
    )
    verify_stage_application(resolved, stage, application)
    if resolved_stage_path in publication_files:
        raise ValueError("reused file replaces resolved stage")
    for target, member in publication_files.items():
        if source_file(root, member.path, source_bytes[target]) != member:
            raise ValueError("reused snapshot file identity changed")
    snapshot, _ = store.capture(
        {resolved_stage_path: serialize_document(resolved), **source_bytes},
        path_custody="cache",
    )
    return ReuseStageResult(
        resolved=resolved,
        snapshot=snapshot,
        files=publication_files,
    )
