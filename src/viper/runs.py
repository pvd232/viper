"""Describe saved experiment plans, execution attempts, and final run results."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

from pydantic import AwareDatetime, Field, FiniteFloat, JsonValue, model_validator

from . import keys
from ._deferred import _graph, _terminal, results, storage
from ._schema import (
    SHA256,
    BenchmarkId,
    NonEmptyStr,
    ProtocolModel,
    RelPath,
    RNGSeed,
)
from .artifact_values import Readable, StageArtifactRef
from .ids import ExperimentId, ReplicateId, RunId, StageId, VariantId
from .references import (
    Document,
    GitSource,
    InvocationFile,
    PlanFile,
    ResolvedFileRef,
    RunFile,
    RunKey,
    SnapshotFileRef,
    StageResultRef,
    StorageRef,
    storage_file,
)
from .runtime import (
    EnvSpec,
    ExecutionMode,
    RuntimeSpec,
    validate_execution_policy,
)


def resolve(run: RunKey, *, root: Path | None = None) -> RunFile:
    """Resolve a manifest path, unique indexed run ID, cloud URI or saved reference.

    A resolved.yaml path selects one publication and supplies its workspace
    when root is omitted. A full run ID must match one verified catalog entry
    in the selected workspace.
    """
    return _terminal.resolve_run_reference(run, root=root)


def register_for_publication(
    run: RunKey,
    *,
    root: Path | None = None,
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> results.RunRegistration:
    """Verify a run and register its files with the workspace publication workflow.

    Inherit the current workflow's targets or open one with the workspace settings.
    The registration identifies the operation and the verified snapshots it covers.
    """
    root, selected = _terminal.run_key(run, root)
    reference = resolve(selected, root=root)
    with storage.workflow(root) as publication:
        sources = _graph.enroll_run(
            root, reference, trusted_source_repositories=trusted_source_repositories
        )
        return results.RunRegistration(publication.operation_path, sources)


AttemptStatus = Literal[
    "succeeded",
    "failed",
    "preempted",
    "cancelled",
]


AttemptPurpose = Literal["run", "benchmark_confirmation"]


AttemptFailureCode = Literal[
    "preflight_failed",
    "execution_failed",
    "verification_failed",
    "publication_failed",
    "cancelled",
    "preempted",
    "coordinator_lost",
    "internal_error",
]


class AttemptFailure(ProtocolModel):
    """Identify the operation that terminated one unsuccessful attempt."""

    code: AttemptFailureCode
    stage_id: StageId | None
    message: NonEmptyStr
    occurred_at: AwareDatetime


JournalFile = Document[Literal["attempt_journal"]]


class RunAttempt(ProtocolModel):
    """Record the status and published files of one run attempt."""

    schema_version: Literal[2] = 2
    attempt_id: int = Field(ge=1)
    purpose: AttemptPurpose
    status: AttemptStatus

    started_at: AwareDatetime
    completed_at: AwareDatetime

    resolved_stages: tuple[StageResultRef, ...]
    invocations: tuple[InvocationFile, ...]
    journal: JournalFile
    measurement_files: tuple[ResolvedFileRef, ...]
    metric_verification_files: tuple[ResolvedFileRef, ...] = ()
    log_files: tuple[ResolvedFileRef, ...]

    failure: AttemptFailure | None

    @model_validator(mode="after")
    def validate_common_invariants(self) -> RunAttempt:
        """Enforce attempt outcome, timing, stage, and file invariants."""
        if self.status == "succeeded" and self.failure is not None:
            raise ValueError("successful attempts must not have failure evidence")

        if self.status == "succeeded" and not self.resolved_stages:
            raise ValueError("successful attempts must contain a completed stage")

        if self.status != "succeeded" and self.failure is None:
            raise ValueError(
                "failed, preempted, and cancelled attempts require failure evidence"
            )

        if self.failure is not None:
            if self.failure.occurred_at > self.completed_at:
                raise ValueError("attempt failure cannot follow attempt completion")
            if self.failure.occurred_at < self.started_at:
                raise ValueError("attempt failure cannot precede attempt start")
            expected_code = {
                "failed": {
                    "preflight_failed",
                    "execution_failed",
                    "verification_failed",
                    "publication_failed",
                    "coordinator_lost",
                    "internal_error",
                },
                "cancelled": {"cancelled"},
                "preempted": {"preempted"},
            }
            if self.failure.code not in expected_code[self.status]:
                raise ValueError("attempt failure code differs from terminal status")

        if self.completed_at <= self.started_at:
            raise ValueError("attempt completion must be after attempt start")

        if len({stage.stage_id for stage in self.resolved_stages}) != len(
            self.resolved_stages
        ):
            raise ValueError("resolved stage IDs must be unique")
        locations = tuple(
            reference.stored_at
            for reference in (
                self.journal,
                *self.measurement_files,
                *self.log_files,
                *self.metric_verification_files,
                *self.invocations,
            )
        )
        if len(set(locations)) != len(locations):
            raise ValueError("attempt evidence storage locations must be unique")
        paths = {ref.stored_at.path for ref in self.measurement_files}
        if len(paths) != len(self.measurement_files):
            raise ValueError("measurement file paths must be unique within an attempt")

        return self


AttemptFile = Document[Literal["resolved_attempt"]]


class RunStageRef(ProtocolModel):
    """Identifies and verifies one stage spec in a run-plan snapshot."""

    stage_id: StageId
    spec: RelPath
    sha256: SHA256
    bytes: int = Field(ge=0)

    def resolve(self, plan: StorageRef) -> ResolvedFileRef:
        """Locate this application in the exact frozen plan snapshot."""
        return ResolvedFileRef(
            sha256=self.sha256,
            bytes=self.bytes,
            stored_at=storage_file(plan, self.spec),
        )


class RunPlan(ProtocolModel):
    """Freeze one run plan, its stages, and its selected result artifact."""

    schema_version: Literal[2] = 2
    run_id: RunId
    experiment_id: ExperimentId
    variant_id: VariantId
    replicate_id: ReplicateId
    benchmark_id: BenchmarkId | None = None

    seed: RNGSeed
    source: GitSource
    env: EnvSpec
    reproducibility: RuntimeSpec
    execution_policy: ExecutionMode = Field(
        description="Selected execution policy for the run",
    )
    stages: tuple[RunStageRef, ...] = Field(min_length=1)
    estimator: StageArtifactRef = Field(
        description=(
            "Selected model for a benchmarked run or terminal artifact for an "
            "unbenchmarked run."
        ),
    )

    @model_validator(mode="after")
    def validate_common_invariants(self) -> RunPlan:
        """Check stage names, paths, execution settings and the chosen estimator."""
        validate_execution_policy(self.execution_policy, self.reproducibility)
        stage_ids = tuple(stage.stage_id for stage in self.stages)
        if len(set(stage_ids)) != len(stage_ids):
            raise ValueError("stage IDs must be unique")

        stage_spec_paths = tuple(stage.spec for stage in self.stages)
        if len(set(stage_spec_paths)) != len(stage_spec_paths):
            raise ValueError("stage spec paths must be unique")

        run_root = (
            f"experiments/{self.experiment_id}/runs/{self.variant_id}/{self.run_id}"
        )
        for stage in self.stages:
            expected_path = f"{run_root}/stages/{stage.stage_id}/spec.yaml"
            if stage.spec != expected_path:
                raise ValueError(
                    f"stage {stage.stage_id!r} spec must use its canonical run path"
                )

        if self.estimator.stage_id not in set(stage_ids):
            raise ValueError("estimator must select a declared run stage")

        if self.benchmark_id is not None and self.estimator.artifact_name != keys.MODEL:
            raise ValueError("a benchmarked run must select the model artifact")

        return self


class RunResult(ProtocolModel):
    """Reference every attempt and record the terminal outcome of one run."""

    schema_version: Literal[2] = 2

    spec: PlanFile

    status: Literal["succeeded", "failed", "cancelled"]

    attempts: tuple[AttemptFile, ...] = Field(min_length=1)
    successful_attempt_id: int | None

    completed_at: AwareDatetime

    @model_validator(mode="after")
    def validate_common_invariants(self) -> RunResult:
        """Require the success selector only for a successful terminal run."""
        if self.status == "succeeded":
            if self.successful_attempt_id is None:
                raise ValueError("a succeeded run requires successful_attempt_id")
        elif self.successful_attempt_id is not None:
            raise ValueError(
                "successful_attempt_id must be null without a successful run"
            )

        return self


class ExternalRun(ProtocolModel):
    """Record an execution that lacks a VIPER attempt receipt.

    The original identity and reported outcome are claims from the retained
    evidence. Checking the evidence files does not certify their execution or
    the reported metric values. Import this record and its files as ordinary
    stage inputs and recompute any measurements that require verification.
    """

    schema_version: Literal[1] = 1
    original_id: NonEmptyStr
    source: GitSource | None = None
    seed: RNGSeed | None = None
    config: dict[str, JsonValue] = Field(default_factory=dict)
    status: Literal["succeeded", "failed", "cancelled", "unknown"] = "unknown"
    completed_at: AwareDatetime | None = None
    reported_metrics: dict[str, FiniteFloat] = Field(default_factory=dict)
    evidence: tuple[SnapshotFileRef, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_evidence(self) -> ExternalRun:
        """Require one immutable identity for each evidence member."""
        paths = tuple(item.path for item in self.evidence)
        if len(paths) != len(set(paths)):
            raise ValueError("external run evidence paths must be unique")
        return self

    def verify_files(self, files: Mapping[RelPath, Readable]) -> None:
        """Check that exactly the declared evidence bytes were retained."""
        if set(files) != {item.path for item in self.evidence}:
            raise ValueError("external run evidence members differ")
        for item in self.evidence:
            size = 0
            digest = hashlib.sha256()
            with files[item.path].open() as stream:
                while chunk := stream.read(1024 * 1024):
                    size += len(chunk)
                    digest.update(chunk)
            if size != item.bytes or digest.hexdigest() != item.sha256:
                raise ValueError(f"external run evidence differs: {item.path}")
