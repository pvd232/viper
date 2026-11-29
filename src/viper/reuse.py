"""Define verified stage-reuse identities and evidence."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Annotated, Any, Literal, Protocol, Self, cast

from pydantic import AwareDatetime, BaseModel, Field, model_validator

from ._schema import (
    SHA256,
    ArtifactName,
    DataRole,
    ProtocolModel,
    RelPath,
    RNGSeed,
)
from .artifacts import ResolvedArtifact, ResolvedBundleArtifact
from .experiments import ExperimentSpec
from .ids import InputName, MetricId, StageId
from .metrics import MetricSpec
from .references import (
    FileIdentity,
    ResolvedFileRef,
    ResolvedGitFileRef,
    ResolvedStageInvocationRef,
    RunResultRef,
    SnapshotFileRef,
    StageResultRef,
)
from .runs import ResolvedAttemptRef, RunAttempt, RunPlan, RunResult
from .runtime import (
    EnvSpec,
    ExecutionContext,
    ProcessStartupReceipt,
    ReproducibilitySpec,
    ResolvedEnv,
)

StageReuseMode = Literal["never", "verified"]


class _ParameterizedStage(Protocol):
    """Expose the stage fields needed to compute a reuse identity."""

    @property
    def metric_ids(self) -> tuple[MetricId, ...]: ...

    @property
    def env(self) -> EnvSpec | None: ...

    @property
    def inputs(self) -> Mapping[InputName, object]: ...

    def model_dump(self, *, mode: Literal["json"]) -> dict[str, Any]: ...


class _VerifiedInput(Protocol):
    """Expose verified input evidence used by reuse-key construction."""

    @property
    def data_role(self) -> DataRole: ...

    @property
    def artifact(self) -> ResolvedArtifact: ...


class _VerifiedPlan(Protocol):
    """Expose the frozen run and experiment selected for reuse."""

    @property
    def run(self) -> RunPlan: ...

    @property
    def experiment(self) -> ExperimentSpec: ...

    @property
    def stages(self) -> Mapping[StageId, object]: ...


class _ResolvedStage(Protocol):
    """Expose one resolved stage result used by reuse discovery."""

    @property
    def application(self) -> ResolvedFileRef: ...

    @property
    def completed_at(self) -> AwareDatetime: ...


class _VerifiedRun(Protocol):
    """Expose terminal evidence needed to discover reusable stages."""

    @property
    def result(self) -> RunResult: ...

    @property
    def plan(self) -> _VerifiedPlan: ...

    @property
    def attempts(self) -> tuple[RunAttempt, ...]: ...

    @property
    def resolved_stages(self) -> Mapping[StageId, _ResolvedStage]: ...

    @property
    def inputs(self) -> Mapping[StageId, Mapping[InputName, _VerifiedInput]]: ...

    @property
    def attempt_stages(self) -> Mapping[int, Mapping[StageId, _ResolvedStage]]: ...

    @property
    def attempt_inputs(
        self,
    ) -> Mapping[int, Mapping[StageId, Mapping[InputName, _VerifiedInput]]]: ...

    @property
    def attempt_reuse(self) -> Mapping[int, Mapping[StageId, StageReuseReceipt]]: ...


class ReuseFileIdentity(FileIdentity):
    """Identify one input file independently of its run-specific path."""

    relative_path: RelPath | None = None


class ReuseInputIdentity(ProtocolModel):
    """Identify every file selected for one named stage input."""

    input_name: InputName
    data_role: DataRole
    files: tuple[ReuseFileIdentity, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_members(self) -> Self:
        """Distinguish a single unnamed blob from an exact named file tree."""
        names = tuple(file.relative_path for file in self.files)
        if names == (None,):
            return self
        if any(name is None for name in names):
            raise ValueError("bundle identity requires named members")
        paths = tuple(name for name in names if name is not None)
        if paths != tuple(sorted(set(paths))):
            raise ValueError("bundle identity members must be unique and sorted")
        if any(
            right.startswith(f"{left}/")
            for i, left in enumerate(paths)
            for right in paths[i + 1 :]
        ):
            raise ValueError("bundle identity members must not overlap")
        return self


class StageReuseKey(ProtocolModel):
    """Bind one versioned computation to its stage-scoped reuse selection."""

    schema_version: Literal[4] = 4
    stage_id: StageId
    stage_sha256: SHA256
    inputs: tuple[ReuseInputIdentity, ...]
    seed: RNGSeed
    env_sha256: SHA256
    reproducibility_sha256: SHA256
    metric_sha256s: tuple[SHA256, ...]


class ReusedStageFile(ProtocolModel):
    """Map one verified source file to its target snapshot path."""

    artifact_name: ArtifactName
    source: SnapshotFileRef
    target: SnapshotFileRef

    @model_validator(mode="after")
    def validate_identity(self) -> Self:
        """Keep source and target byte identities equal."""
        if self.source.sha256 != self.target.sha256:
            raise ValueError("reused file digests must match")
        if self.source.bytes != self.target.bytes:
            raise ValueError("reused file byte counts must match")
        return self


class ReusedMetricEvidence(ProtocolModel):
    """Link one reused metric to its original measurement evidence."""

    metric_id: MetricId
    measurement: ResolvedFileRef
    verification: ResolvedFileRef | None = None


class StageReuseReceipt(ProtocolModel):
    """Record the verified source and remapping for one reused stage."""

    schema_version: Literal[1] = 1
    stage_id: StageId
    key: StageReuseKey
    source_run: RunResultRef
    source_attempt: ResolvedAttemptRef
    source_stage: StageResultRef
    files: tuple[ReusedStageFile, ...] = Field(min_length=1)
    metrics: tuple[ReusedMetricEvidence, ...]
    completed_at: AwareDatetime


class ResolvedStageReuseRef(ResolvedFileRef):
    """Identify one immutable stage-reuse receipt."""

    kind: Literal["stage_reuse"] = "stage_reuse"


class ExecutedStageCompletion(ProtocolModel):
    """Record evidence created by an actual workspace stage process."""

    kind: Literal["executed"] = "executed"
    source: ResolvedGitFileRef
    env: ResolvedEnv
    execution_context: ExecutionContext
    startup: ProcessStartupReceipt
    invocation: ResolvedStageInvocationRef
    command: tuple[str, ...] = Field(min_length=1)


class ReusedStageCompletion(ProtocolModel):
    """Record that a workspace stage selected verified prior output."""

    kind: Literal["reused"] = "reused"
    receipt: ResolvedStageReuseRef
    lockfile: ResolvedGitFileRef


StageCompletion = Annotated[
    ExecutedStageCompletion | ReusedStageCompletion,
    Field(discriminator="kind"),
]


class StageReuseCandidate(ProtocolModel):
    """Retain one catalog candidate and every source reference needed to verify it."""

    key: StageReuseKey
    source_run: RunResultRef
    source_attempt: ResolvedAttemptRef
    attempt_id: int = Field(ge=1)
    source_stage: StageResultRef
    completed_at: AwareDatetime


def _canonical_sha256(value: BaseModel | dict[str, object]) -> SHA256:
    """Hash one model or mapping through canonical JSON bytes."""
    payload = value.model_dump(mode="json") if isinstance(value, BaseModel) else value
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


def _normalized_stage(stage: _ParameterizedStage) -> dict[str, object]:
    """Normalize a stage application for the bound computation identity."""
    payload = stage.model_dump(mode="json")
    if not isinstance(payload.get("inputs"), dict):
        raise ValueError("stage inputs are invalid")
    # Bound input names, roles and file structure are recorded in key.inputs.
    # Producer references and root admissibility are verified independently.
    for field in ("reuse", "inputs", "input_roots", "env"):
        payload.pop(field, None)
    config_type = payload.get("config_type")
    if isinstance(config_type, dict) and config_type.get("definition_sha256"):
        config_type.pop("sha256", None)
        config_type.pop("bytes", None)
    outputs = payload["outputs"]
    if not isinstance(outputs, dict):
        raise ValueError("stage outputs are invalid")
    for output in outputs.values():
        if not isinstance(output, dict) or not isinstance(output.get("path"), str):
            raise ValueError("stage output path is invalid")
        # Retain the named output and its author-selected relative path.
        output.pop("path")
    return payload


def _normalized_environment(
    env: EnvSpec,
    lockfile: FileIdentity | None,
) -> dict[str, object]:
    """Separate immutable lockfile content from its Git storage address."""
    if lockfile is None:
        raise ValueError("bound computation requires verified lockfile identity")
    payload = env.model_dump(mode="json")
    payload["lockfile"] = {"sha256": lockfile.sha256, "bytes": lockfile.bytes}
    return payload


def input_identity(
    input_name: InputName,
    data_role: DataRole,
    root: Path,
) -> ReuseInputIdentity:
    """Identify local file content and exact relative bundle membership."""
    if root.is_symlink():
        raise ValueError("stage input is a symbolic link")
    if not root.exists():
        raise ValueError("stage input path is absent")
    selected = root.resolve(strict=True)
    single = selected.is_file()
    paths = (
        (selected,)
        if single
        else tuple(sorted(selected.rglob("*"), key=lambda path: path.as_posix()))
    )
    files = []
    for path in paths:
        if path.is_symlink():
            raise ValueError("stage input contains a symbolic link")
        if not path.is_file():
            continue
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        files.append(
            ReuseFileIdentity(
                relative_path=None if single else path.relative_to(selected).as_posix(),
                sha256=digest,
                bytes=path.stat().st_size,
            )
        )
    if not files:
        raise ValueError(f"stage input {input_name!r} has no regular files")
    return ReuseInputIdentity(
        input_name=input_name, data_role=data_role, files=tuple(files)
    )


def artifact_input_identity(
    input_name: InputName,
    data_role: DataRole,
    artifact: ResolvedArtifact,
) -> ReuseInputIdentity:
    """Build a reuse identity directly from an artifact receipt."""
    if isinstance(artifact, ResolvedBundleArtifact):
        files = tuple(
            ReuseFileIdentity(
                relative_path=member.relative_path,
                sha256=member.file.sha256,
                bytes=member.file.bytes,
            )
            for member in artifact.members
        )
    else:
        files = (
            ReuseFileIdentity(
                sha256=artifact.file.sha256,
                bytes=artifact.file.bytes,
            ),
        )
    return ReuseInputIdentity(
        input_name=input_name,
        data_role=data_role,
        files=files,
    )


def verified_input_identity(
    input_name: InputName,
    value: _VerifiedInput,
) -> ReuseInputIdentity:
    """Identify verified bytes under the same consumer paths used at execution."""
    return artifact_input_identity(
        input_name,
        value.data_role,
        value.artifact,
    )


def build_stage_reuse_key(
    *,
    stage_id: StageId,
    stage: _ParameterizedStage,
    inputs: Sequence[ReuseInputIdentity],
    seed: RNGSeed,
    env: EnvSpec,
    reproducibility: ReproducibilitySpec,
    metrics: Mapping[MetricId, MetricSpec],
    lockfile: FileIdentity | None,
) -> StageReuseKey:
    """Build the version-four identity of one bound stage."""
    names = tuple(item.input_name for item in inputs)
    if len(set(names)) != len(names) or set(names) != set(stage.inputs):
        raise ValueError("bound computation requires every declared input once")
    selected_metrics = tuple(metrics[metric_id] for metric_id in stage.metric_ids)
    return StageReuseKey(
        stage_id=stage_id,
        stage_sha256=_canonical_sha256(_normalized_stage(stage)),
        inputs=tuple(sorted(inputs, key=lambda item: item.input_name)),
        seed=seed,
        env_sha256=_canonical_sha256(_normalized_environment(env, lockfile)),
        reproducibility_sha256=_canonical_sha256(reproducibility),
        metric_sha256s=tuple(_canonical_sha256(metric) for metric in selected_metrics),
    )


def bound_computation_sha256(key: StageReuseKey) -> SHA256:
    """Identify a v4 bound computation independently of its stage lookup scope."""
    return _canonical_sha256(key.model_dump(mode="json", exclude={"stage_id"}))


def stage_reuse_key_sha256(key: StageReuseKey) -> SHA256:
    """Index a versioned computation within the admitted stage-name scope."""
    return _canonical_sha256(
        {
            "stage_id": key.stage_id,
            "computation_sha256": bound_computation_sha256(key),
        }
    )


def attempt_reuse_candidates(
    source_run: RunResultRef,
    verified: _VerifiedRun,
    attempt_id: int,
) -> tuple[StageReuseCandidate, ...]:
    """Build reuse candidates from one verified attempt, successful or failed."""
    attempt_pairs = tuple(zip(verified.attempts, verified.result.attempts, strict=True))
    selected = next(
        (
            (attempt, reference)
            for attempt, reference in attempt_pairs
            if attempt.attempt_id == attempt_id
        ),
        None,
    )
    if selected is None:
        raise ValueError("verified run has no selected attempt reference")
    attempt, attempt_reference = selected
    stage_references = {item.stage_id: item for item in attempt.resolved_stages}
    resolved_stages = verified.attempt_stages.get(attempt_id, {})
    attempt_inputs = verified.attempt_inputs.get(attempt_id, {})
    metrics = {item.metric_id: item for item in verified.plan.experiment.metrics}
    candidates = []
    for stage_id, resolved in resolved_stages.items():
        completion = getattr(resolved, "completion", None)
        if not isinstance(
            completion,
            (ExecutedStageCompletion, ReusedStageCompletion),
        ):
            continue
        stage = cast("_ParameterizedStage", verified.plan.stages[stage_id])
        source_stage = stage_references.get(stage_id)
        if source_stage is None:
            raise ValueError("verified stage has no selected attempt reference")
        inputs = tuple(
            verified_input_identity(name, value)
            for name, value in sorted(attempt_inputs.get(stage_id, {}).items())
        )
        declared_inputs = getattr(stage, "inputs", {})
        if len(inputs) != len(declared_inputs):
            continue
        if isinstance(completion, ReusedStageCompletion):
            receipt = verified.attempt_reuse.get(attempt_id, {}).get(stage_id)
            if receipt is None:
                continue
            key = receipt.key
        else:
            key = build_stage_reuse_key(
                stage_id=stage_id,
                stage=stage,
                inputs=inputs,
                seed=verified.plan.run.seed,
                env=stage.env or verified.plan.run.env,
                reproducibility=verified.plan.run.reproducibility,
                metrics=metrics,
                lockfile=completion.env.lockfile,
            )
        candidates.append(
            StageReuseCandidate(
                key=key,
                source_run=source_run,
                source_attempt=attempt_reference,
                attempt_id=attempt.attempt_id,
                source_stage=source_stage,
                completed_at=resolved.completed_at,
            )
        )
    return tuple(candidates)


def catalog_reuse_candidates(
    source_run: RunResultRef,
    verified: _VerifiedRun,
) -> tuple[StageReuseCandidate, ...]:
    """Build catalog candidates from one fully verified successful run."""
    successful_id = verified.result.successful_attempt_id
    if successful_id is None:
        return ()
    return attempt_reuse_candidates(source_run, verified, successful_id)


__all__ = [
    "ExecutedStageCompletion",
    "ResolvedStageReuseRef",
    "ReuseFileIdentity",
    "ReuseInputIdentity",
    "ReusedMetricEvidence",
    "ReusedStageCompletion",
    "ReusedStageFile",
    "StageCompletion",
    "StageReuseCandidate",
    "StageReuseKey",
    "StageReuseMode",
    "StageReuseReceipt",
    "artifact_input_identity",
    "attempt_reuse_candidates",
    "bound_computation_sha256",
    "build_stage_reuse_key",
    "catalog_reuse_candidates",
    "input_identity",
    "stage_reuse_key_sha256",
    "verified_input_identity",
]
