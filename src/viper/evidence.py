"""Describe checked experiment records and which repositories may supply code."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from pydantic import AwareDatetime, Field, model_validator

from ._binaries import result_pair
from ._metric_signature import ArraySignature
from ._ontology import ArtifactRef
from ._schema import ProtocolModel, RNGSeed
from .artifact_values import ResolvedArtifact, StageArtifactRef
from .benchmark import BenchmarkResult, BenchmarkSpec
from .config import ConfigTypeRef, MetricConfig
from .experiments import ExperimentSpec, VariantSpec
from .ids import InputName, MetricId, RunId, StageId
from .metrics import (
    FloatComparator,
    MetricSpec,
    RecordedMetric,
    ResolvedMetricDependency,
    is_recomputed_metric,
)
from .references import (
    CallableRef,
    PlanFile,
    ResolvedFileRef,
    RunFile,
    SnapshotFileRef,
    StorageRef,
    _FileIdentity,
    same_git_repository,
)
from .reuse import (
    ReusedStageCompletion,
    ReuseInputIdentity,
    StageReuseCandidate,
    StageReuseKey,
    StageReuseReceipt,
    artifact_input_identity,
    reuse_digest,
)
from .roles import DataRole
from .runs import RunAttempt, RunPlan, RunResult
from .runtime import (
    EnvSpec,
    ExecutionContext,
    ProcessStartupReceipt,
    PythonEnvSpec,
    RuntimeSpec,
)
from .stages import (
    ComputationApplication,
    ComputationResult,
    DownloadApplication,
    StageApplication,
    StageResult,
)


class VerificationError(ValueError):
    """Report a retrieval or verification failure for a referenced file."""


@dataclass(frozen=True)
class VerificationPolicy:
    """Define which source repositories may execute workspace-owned code."""

    trusted_source_repositories: frozenset[str]

    def permits_source(self, repository: object) -> bool:
        """Check whether the source repository is approved for execution."""
        return any(
            same_git_repository(repository, trusted)
            for trusted in self.trusted_source_repositories
        )


class MetricExecutionReceipt(ProtocolModel):
    """Record one controlled metric worker execution and its scalar result."""

    schema_version: Literal[1] = 1
    run_id: RunId
    attempt_id: int = Field(ge=1)
    metric_id: MetricId
    stage_id: StageId
    purpose: Literal["measurement", "verification"]
    implementation: CallableRef
    config_type: ConfigTypeRef
    config: MetricConfig
    dependencies: tuple[ResolvedMetricDependency, ...] = Field(min_length=1)
    startup: ProcessStartupReceipt
    execution_context: ExecutionContext
    python_env: PythonEnvSpec
    value: float = Field(allow_inf_nan=False)
    started_at: AwareDatetime
    completed_at: AwareDatetime
    outcome: Literal["succeeded"] = "succeeded"


class MetricVerificationReceipt(ProtocolModel):
    """Bind one measurement to independent recomputation evidence."""

    schema_version: Literal[1] = 1
    citation: ArtifactRef
    production: MetricExecutionReceipt
    recomputation: MetricExecutionReceipt
    comparator: FloatComparator
    passed: bool
    completed_at: AwareDatetime

    @model_validator(mode="after")
    def validate_execution_ownership(self) -> MetricVerificationReceipt:
        """Require both workers to select one frozen metric invocation."""
        if any(
            getattr(self.production, key) != getattr(self.recomputation, key)
            for key in ("run_id", "attempt_id", "stage_id", "metric_id")
        ):
            raise ValueError("metric worker identity differs from its measurement")
        if self.production.purpose != "measurement":
            raise ValueError("production receipt must use measurement purpose")
        if self.recomputation.purpose != "verification":
            raise ValueError("recomputation receipt must use verification purpose")
        bindings = (
            "implementation",
            "config_type",
            "config",
            "dependencies",
        )
        if any(
            getattr(self.production, field) != getattr(self.recomputation, field)
            for field in bindings
        ):
            raise ValueError("metric worker invocation bindings differ")
        latest = self.production.completed_at
        if self.recomputation.completed_at > latest:
            latest = self.recomputation.completed_at
        if self.completed_at < latest:
            raise ValueError("verification completion precedes a worker receipt")
        return self


@dataclass(frozen=True)
class VerifiedSnapshotFile:
    """A snapshot member verified at its local filesystem path ."""

    reference: SnapshotFileRef
    local_path: Path


@dataclass(frozen=True)
class VerifiedArtifact:
    """A saved output and the files that have been checked against its record."""

    artifact: ResolvedArtifact
    files: tuple[VerifiedSnapshotFile, ...]
    data_role: DataRole
    references: tuple[ResolvedFileRef, ...] = ()


@dataclass(frozen=True)
class VerifiedRunPlan:
    """The connected records constituting one verified run plan."""

    run: RunPlan
    reference: PlanFile
    experiment: ExperimentSpec
    variant: VariantSpec
    benchmark: BenchmarkSpec | None
    stages: dict[StageId, StageApplication]


@dataclass(frozen=True)
class VerifiedProducerRun:
    """Retain verified producer structure separately from input payload bytes."""

    result: RunResult
    plan: VerifiedRunPlan
    attempts: tuple[RunAttempt, ...]
    resolved_stages: dict[StageId, StageResult]


@dataclass(frozen=True)
class VerifiedRunResult(VerifiedProducerRun):
    """Extend verified run structure with payload and measurement evidence."""

    measurements: tuple[RecordedMetric, ...]
    # Each entry identifies the JSONL file containing the same-position measurement.
    measurement_references: tuple[ResolvedFileRef, ...] = ()
    inputs: dict[StageId, dict[InputName, VerifiedArtifact]] = field(
        default_factory=dict
    )
    reuse: dict[StageId, StageReuseReceipt] = field(default_factory=dict)
    attempt_stages: dict[int, dict[StageId, StageResult]] = field(default_factory=dict)
    attempt_inputs: dict[int, dict[StageId, dict[InputName, VerifiedArtifact]]] = field(
        default_factory=dict
    )
    attempt_reuse: dict[int, dict[StageId, StageReuseReceipt]] = field(
        default_factory=dict
    )


@dataclass(frozen=True)
class VerifiedBenchmarkResult:
    """A benchmark result and its verified run and confirmation execution."""

    result: BenchmarkResult
    run: VerifiedRunResult
    confirmation: RunAttempt
    confirmation_stages: dict[StageId, StageResult]
    confirmation_measurements: tuple[RecordedMetric, ...]


StorageFetcher = Callable[[StorageRef], bytes]


def _normalized_stage(stage: ComputationApplication) -> dict[str, object]:
    """Keep the stage settings that contribute to its computation fingerprint."""
    payload = stage.model_dump(mode="json")
    if not isinstance(payload.get("inputs"), dict):
        raise ValueError("stage inputs are invalid")
    # Bound input names, roles and file structure are recorded in key.inputs.
    # Producer references and root admissibility are verified independently.
    for name in ("reuse", "inputs", "input_roots", "env"):
        payload.pop(name, None)
    if stage.config_type.owner == "viper" and stage.config_type.definition_sha256:
        payload["config_type"].pop("sha256", None)
        payload["config_type"].pop("bytes", None)
    outputs = payload["outputs"]
    if not isinstance(outputs, dict):
        raise ValueError("stage outputs are invalid")
    for output in outputs.values():
        if not isinstance(output, dict) or not isinstance(output.get("path"), str):
            raise ValueError("stage output path is invalid")
        # Retain the named output and its author-selected relative path.
        output.pop("path")
    return payload


def result_bindings(
    stages: Mapping[StageId, StageApplication],
    metrics: Mapping[MetricId, MetricSpec],
) -> tuple[frozenset[StageId], frozenset[tuple[StageId, MetricId]]]:
    """Return stages that must execute and the precise streams to retain."""
    # Number this frozen plan locally. Zero represents an input without a
    # same-attempt source. No ordinal becomes part of a receipt or reuse key.
    if len(stages) >= 1 << 32:
        raise VerificationError("stage IDs exceed the native UInt32 range")
    names = tuple(stages)
    ids = {name: index for index, name in enumerate(names, start=1)}
    # The owner comes from a metric declaration. The source comes independently
    # from an input. Indexing by source avoids a quadratic scan of unrelated rows.
    declarations = {
        ids[name]: tuple((ids[name], stage, mid) for mid in stage.metric_ids)
        for name, stage in stages.items()
    }
    required: set[StageId] = set()
    streams: set[tuple[StageId, MetricId]] = set()
    for name, consumer in stages.items():
        if not isinstance(consumer, (ComputationApplication, DownloadApplication)):
            raise VerificationError("unrecognized frozen stage declaration")
        for ref in consumer.inputs.values():
            source = ids[ref.stage_id] if isinstance(ref, StageArtifactRef) else 0
            for owner, producer, metric_id in declarations.get(source, ()):
                metric = metrics[metric_id]
                signature = metric.signature
                pair = result_pair(
                    owner,
                    source,
                    ids[name],
                    producer_stage=isinstance(producer, ComputationApplication),
                    consumer_stage=isinstance(consumer, ComputationApplication),
                    dependencies=bool(metric.dependencies),
                    array=isinstance(signature, ArraySignature),
                    specification=getattr(signature, "specification", None) is not None,
                )
                if pair is not None:
                    left, right = pair
                    producer_name = names[left - 1]
                    required.update((producer_name, names[right - 1]))
                    streams.add((producer_name, metric_id))
    return frozenset(required), frozenset(streams)


def attempt_local_stages(plan: VerifiedRunPlan) -> frozenset[StageId]:
    """Use the full declaration graph, even for an interrupted attempt."""
    metrics = {spec.metric_id: spec for spec in plan.experiment.metrics}
    required, _ = result_bindings(plan.stages, metrics)
    return required


def _normalized_environment(
    env: EnvSpec,
    lockfile: _FileIdentity | None,
) -> dict[str, object]:
    """Separate immutable lockfile content from its Git storage address."""
    if lockfile is None:
        raise ValueError("bound computation requires verified lockfile identity")
    payload = env.model_dump(mode="json")
    payload["lockfile"] = {"sha256": lockfile.sha256, "bytes": lockfile.bytes}
    return payload


def verified_input_identity(
    input_name: InputName,
    value: VerifiedArtifact,
) -> ReuseInputIdentity:
    """Identify the same immutable input values used at execution."""
    return artifact_input_identity(
        input_name,
        value.data_role,
        value.artifact,
    )


def build_stage_reuse_key(
    *,
    stage_id: StageId,
    stage: ComputationApplication,
    inputs: Sequence[ReuseInputIdentity],
    seed: RNGSeed,
    env: EnvSpec,
    reproducibility: RuntimeSpec,
    metrics: Mapping[MetricId, MetricSpec],
    lockfile: _FileIdentity | None,
) -> StageReuseKey:
    """Build a reuse key from stage settings, inputs, seed, environment and metrics."""
    names = tuple(item.input_name for item in inputs)
    if len(set(names)) != len(names) or set(names) != set(stage.inputs):
        raise ValueError("bound computation requires every declared input once")
    selected_metrics = tuple(metrics[metric_id] for metric_id in stage.metric_ids)
    return StageReuseKey(
        stage_id=stage_id,
        stage_sha256=reuse_digest(_normalized_stage(stage)),
        inputs=tuple(sorted(inputs, key=lambda item: item.input_name)),
        seed=seed,
        env_sha256=reuse_digest(_normalized_environment(env, lockfile)),
        reproducibility_sha256=reuse_digest(reproducibility),
        metric_sha256s=tuple(reuse_digest(metric) for metric in selected_metrics),
    )


def interrupted_recomputed_stage(
    attempt: RunAttempt,
    stage_id: StageId,
    metric_ids: Sequence[MetricId],
    metrics: Mapping[MetricId, MetricSpec],
) -> bool:
    """Identify a failed active computation whose recomputation may be incomplete."""
    return (
        attempt.failure is not None
        and attempt.failure.stage_id == stage_id
        and any(is_recomputed_metric(metrics[item]) for item in metric_ids)
    )


def attempt_reuse_candidates(
    source_run: RunFile,
    verified: VerifiedRunResult,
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
    # A failed attempt may end before a planned consumer has run.
    # Derive eligibility from the frozen graph, never from that partial history.
    required = attempt_local_stages(verified.plan)
    candidates = []
    for stage_id, resolved in resolved_stages.items():
        if stage_id in required:
            continue
        if not isinstance(resolved, ComputationResult):
            continue
        completion = resolved.completion
        stage = verified.plan.stages[stage_id]
        if not isinstance(stage, ComputationApplication):
            raise ValueError("verified computation has a different application kind")
        source_stage = stage_references.get(stage_id)
        if source_stage is None:
            raise ValueError("verified stage has no selected attempt reference")
        inputs = tuple(
            verified_input_identity(name, value)
            for name, value in sorted(attempt_inputs.get(stage_id, {}).items())
        )
        if len(inputs) != len(stage.inputs):
            continue
        if isinstance(completion, ReusedStageCompletion):
            receipt = verified.attempt_reuse.get(attempt_id, {}).get(stage_id)
            if receipt is None:
                continue
            key = receipt.key
        else:
            if interrupted_recomputed_stage(
                attempt, stage_id, stage.metric_ids, metrics
            ):
                continue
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
    source_run: RunFile,
    verified: VerifiedRunResult,
) -> tuple[StageReuseCandidate, ...]:
    """Build catalog candidates from one fully verified successful run."""
    successful_id = verified.result.successful_attempt_id
    if successful_id is None:
        return ()
    return attempt_reuse_candidates(source_run, verified, successful_id)


__all__ = [
    "MetricExecutionReceipt",
    "MetricVerificationReceipt",
    "StorageFetcher",
    "VerificationError",
    "VerificationPolicy",
    "VerifiedArtifact",
    "VerifiedBenchmarkResult",
    "VerifiedRunPlan",
    "VerifiedRunResult",
    "VerifiedSnapshotFile",
]
