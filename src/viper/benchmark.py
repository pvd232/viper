"""Define benchmark specifications, criteria, comparisons, and results."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from ._schema import SHA256, BenchmarkId, ProtocolModel, RelPath
from .artifact_values import Artifact, StageArtifactRef
from .ids import EvalId, InputName, MetricId
from .inputs import validate_stored_input_path
from .metrics import MetricCriterionDraft, MetricDraft, metric_definition
from .references import (
    ArtifactRef,
    BenchmarkFile,
    BenchmarkSpecFile,
    PointerFile,
    ResolvedFileRef,
    RunFile,
    StageResultRef,
)
from .roles import DataRole
from .runs import AttemptFile


class MetricCriterion(ProtocolModel):
    """Define one threshold that a benchmark metric must satisfy."""

    metric_id: MetricId
    comparison: Literal["ge", "le"]
    threshold: float = Field(allow_inf_nan=False)


class _SavedInput(BaseModel):
    """Bind a verified saved output to a path in the consuming workspace."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    run: RunFile
    artifact: StageArtifactRef
    benchmark_result: BenchmarkFile | None = None
    path: RelPath
    data_role: DataRole

    _validate_input_root = field_validator("path")(validate_stored_input_path)


def _check_metric_bindings(
    requested: tuple[MetricDraft[Any], ...],
    available: tuple[MetricDraft[Any], ...],
    message: str,
) -> None:
    """Check declarations before reducing callable selections to persisted IDs."""
    by_id = {metric_definition(m.implementation).metric_id: m for m in available}
    for metric in requested:
        reference = by_id.get(metric_definition(metric.implementation).metric_id)
        if (
            reference is None
            or metric.implementation is not reference.implementation
            or type(metric.config) is not type(reference.config)
            or json.dumps(metric.config.model_dump(mode="json"), sort_keys=True)
            != json.dumps(reference.config.model_dump(mode="json"), sort_keys=True)
            or metric.dependencies != reference.dependencies
            or metric.comparator != reference.comparator
        ):
            raise ValueError(message)


class BenchmarkDraft(BaseModel):
    """Fix the inputs and metrics used by one benchmark."""

    model_config = ConfigDict(
        arbitrary_types_allowed=True,
        extra="forbid",
        frozen=True,
    )

    benchmark_id: BenchmarkId
    eval_id: EvalId
    test: _SavedInput
    splits: dict[InputName, _SavedInput] = Field(min_length=1)
    metrics: tuple[MetricDraft[Any], ...] = Field(min_length=1)
    criteria: tuple[MetricCriterionDraft, ...] = ()
    execution_count: Literal[2] = 2

    @model_validator(mode="after")
    def validate_metrics(self) -> BenchmarkDraft:
        """Validate the initial draft as well as any later freeze."""
        self.check_selections()
        return self

    def check_selections(self) -> None:
        """Require unique metrics and criteria selected from those metrics."""
        metric_ids = tuple(
            metric_definition(metric.implementation).metric_id
            for metric in self.metrics
        )
        criterion_ids = tuple(
            metric_definition(criterion.metric.implementation).metric_id
            for criterion in self.criteria
        )
        if len(set(metric_ids)) != len(metric_ids):
            raise ValueError("benchmark metric IDs must be unique")
        if len(set(criterion_ids)) != len(criterion_ids):
            raise ValueError("benchmark criterion metric IDs must be unique")
        _check_metric_bindings(
            tuple(criterion.metric for criterion in self.criteria),
            self.metrics,
            "benchmark criteria must select benchmark metrics with the same definition",
        )


class BenchmarkSpec(ProtocolModel):
    """Define the fixed inputs and metrics for one benchmark."""

    schema_version: Literal[1] = 1
    benchmark_id: BenchmarkId
    eval_id: EvalId
    test: PointerFile
    splits: dict[InputName, PointerFile] = Field(min_length=1)
    metric_ids: tuple[MetricId, ...] = Field(min_length=1)
    criteria: tuple[MetricCriterion, ...] = ()
    execution_count: Literal[2] = 2

    @model_validator(mode="after")
    def validate_unique_metrics(self) -> BenchmarkSpec:
        """Require unique metrics and optional criteria for selected metrics."""
        metric_ids = self.metric_ids
        if len(set(metric_ids)) != len(metric_ids):
            raise ValueError("benchmark metric IDs must be unique")
        criterion_ids = tuple(criterion.metric_id for criterion in self.criteria)
        if len(set(criterion_ids)) != len(criterion_ids):
            raise ValueError("benchmark criterion metric IDs must be unique")
        if not set(criterion_ids) <= set(metric_ids):
            raise ValueError("benchmark criteria must select benchmark metrics")
        return self


class ArtifactComparisonReceipt(ProtocolModel):
    """Record one candidate-to-confirmation artifact comparison."""

    artifact: StageArtifactRef
    candidate_stage: StageResultRef
    confirmation_stage: StageResultRef
    candidate_digest: SHA256
    confirmation_digest: SHA256

    @property
    def passed(self) -> bool:
        """Compare the two authenticated payload digests."""
        return self.candidate_digest == self.confirmation_digest


class BenchmarkMetricResult(ProtocolModel):
    """Record one metric across candidate and confirmation executions."""

    metric_id: MetricId
    candidate_citation: ArtifactRef
    confirmation_citation: ArtifactRef
    candidate_verification: ResolvedFileRef
    confirmation_verification: ResolvedFileRef
    candidate_value: float = Field(allow_inf_nan=False)
    confirmation_value: float = Field(allow_inf_nan=False)
    matched: bool
    criterion: MetricCriterion | None = None

    @model_validator(mode="after")
    def validate_subject(self) -> BenchmarkMetricResult:
        """Reject a criterion attached to another metric."""
        if self.criterion is not None and self.criterion.metric_id != self.metric_id:
            raise ValueError("criterion selects a different metric")
        return self

    @property
    def meets_criterion(self) -> bool:
        """Both independent executions must satisfy the declared threshold."""
        criterion = self.criterion
        if criterion is None:
            return True
        if criterion.comparison == "ge":
            return (
                min(self.candidate_value, self.confirmation_value)
                >= criterion.threshold
            )
        return max(self.candidate_value, self.confirmation_value) <= criterion.threshold


class BenchmarkResult(ProtocolModel):
    """Record the independent confirmation and outcome of a benchmark."""

    schema_version: Literal[1] = 1
    benchmark: BenchmarkSpecFile
    run: RunFile
    confirmation: AttemptFile
    artifacts: tuple[ArtifactComparisonReceipt, ...] = Field(min_length=2)
    metrics: tuple[BenchmarkMetricResult, ...] = Field(min_length=1)
    status: Literal["verified", "passed", "failed"]
    completed_at: AwareDatetime

    @model_validator(mode="after")
    def validate_receipt_sets(self) -> BenchmarkResult:
        """Require unique artifact selectors and metric results."""
        artifacts = tuple(
            (receipt.artifact.stage_id, receipt.artifact.artifact_name)
            for receipt in self.artifacts
        )
        if len(set(artifacts)) != len(artifacts):
            raise ValueError("benchmark artifact comparisons must be unique")
        metrics = tuple(receipt.metric_id for receipt in self.metrics)
        if len(set(metrics)) != len(metrics):
            raise ValueError("benchmark metric results must be unique")
        return self


def at_least(metric: MetricDraft[Any], threshold: float) -> MetricCriterionDraft:
    """Require a benchmark metric value at or above one threshold."""
    return MetricCriterionDraft(metric=metric, comparison="ge", threshold=threshold)


def at_most(metric: MetricDraft[Any], threshold: float) -> MetricCriterionDraft:
    """Require a benchmark metric value at or below one threshold."""
    return MetricCriterionDraft(metric=metric, comparison="le", threshold=threshold)


def benchmark(
    *,
    benchmark_id: BenchmarkId,
    eval_id: EvalId,
    test: Artifact,
    splits: Mapping[InputName, Artifact],
    metrics: tuple[MetricDraft[Any], ...],
    criteria: tuple[MetricCriterionDraft, ...] = (),
) -> BenchmarkDraft:
    """Declare one benchmark over fixed prior-run inputs."""
    return BenchmarkDraft(
        benchmark_id=benchmark_id,
        eval_id=eval_id,
        test=test._input,
        splits={key: value._input for key, value in splits.items()},
        metrics=metrics,
        criteria=criteria,
    )
