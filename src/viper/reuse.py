"""Define verified stage-reuse identities and evidence."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, BaseModel, Field, model_validator

from ._schema import (
    SHA256,
    ArtifactName,
    DataRole,
    ProtocolModel,
    RelPath,
    RNGSeed,
)
from .artifacts import ResolvedArtifact, artifact_members
from .ids import InputName, MetricId, StageId
from .references import (
    FileIdentity,
    ResolvedFileRef,
    ResolvedGitFileRef,
    ResolvedStageInvocationRef,
    RunResultRef,
    SnapshotFileRef,
    StageResultRef,
)
from .runs import ResolvedAttemptRef
from .runtime import (
    ExecutionContext,
    ProcessStartupReceipt,
    ResolvedEnv,
)

StageReuseMode = Literal["never", "verified"]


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


def reuse_digest(value: BaseModel | dict[str, object]) -> SHA256:
    """Hash one model or mapping through canonical JSON bytes."""
    payload = value.model_dump(mode="json") if isinstance(value, BaseModel) else value
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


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
    return ReuseInputIdentity(
        input_name=input_name,
        data_role=data_role,
        files=tuple(
            ReuseFileIdentity(relative_path=name, sha256=file.sha256, bytes=file.bytes)
            for name, file in artifact_members(artifact).items()
        ),
    )


def bound_computation_sha256(key: StageReuseKey) -> SHA256:
    """Identify a v4 bound computation independently of its stage lookup scope."""
    return reuse_digest(key.model_dump(mode="json", exclude={"stage_id"}))


def stage_reuse_key_sha256(key: StageReuseKey) -> SHA256:
    """Index a versioned computation within the admitted stage-name scope."""
    return reuse_digest(
        {
            "stage_id": key.stage_id,
            "computation_sha256": bound_computation_sha256(key),
        }
    )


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
    "bound_computation_sha256",
    "input_identity",
    "stage_reuse_key_sha256",
]
