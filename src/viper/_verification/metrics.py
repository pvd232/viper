"""Check records of metrics recomputed from completed stages."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Literal, cast

from .._measurement import citations
from .._ontology import ArtifactRef
from .._portable_run import decode_result, result_path
from ..benchmark import (
    ArtifactComparisonReceipt,
    BenchmarkMetricResult,
    BenchmarkSpec,
)
from ..evidence import (
    MetricExecutionReceipt,
    MetricVerificationReceipt,
    StorageFetcher,
    VerificationError,
    VerificationPolicy,
    VerifiedArtifact,
    VerifiedRunPlan,
)
from ..ids import InputName, StageId
from ..metrics import (
    FloatComparator,
    MetricDependency,
    RecordedMetric,
    ResolvedMetricDependency,
    compare_metric_values,
    is_recomputed_metric,
    recorded_id,
    recorded_value,
)
from ..references import ResolvedFileRef, StoredFile
from ..reuse import ReusedStageCompletion, StageReuseReceipt
from ..runs import RunAttempt, RunPlan
from ..runtime import validate_execution_environment
from ..stages import StageApplication, StageResult
from . import storage
from .paths import run_root
from .runtime import verify_process_startup


def resolve_metric_dependencies(
    dependencies: tuple[MetricDependency, ...],
    select: Callable[[MetricDependency], tuple[ResolvedFileRef, ...]],
) -> tuple[ResolvedMetricDependency, ...]:
    """Bind the declared dependencies in order to caller-selected exact files."""
    return tuple(
        ResolvedMetricDependency(dependency=dependency, files=select(dependency))
        for dependency in dependencies
    )


def _portable_evidence(
    reference: ResolvedFileRef,
    attempt: RunAttempt,
    records: storage.RecordResolver,
    run: RunPlan | None = None,
    stages: Mapping[StageId, StageResult] | None = None,
) -> bool:
    """Require multi-field evidence to match its declared stage output exactly."""
    if not reference.stored_at.path.endswith(".portable.json"):
        return False

    result = records.resolve(reference, decode_result, "invalid portable result")
    owner = result.authorization.origin
    if (
        owner.attempt != attempt.attempt_id
        or not any(s.stage_id == owner.stage for s in attempt.resolved_stages)
        or result.path != reference.stored_at.path
        or (run is not None and result.path != result_path(owner, run))
    ):
        raise VerificationError("portable result belongs to a different attempt")

    if stages is not None:
        stage = stages.get(owner.stage)
        if stage is None or not any(
            item.kind == "file" and item.file == reference.snapshot_member()
            for item in stage.artifacts.values()
        ):
            raise VerificationError("portable result differs from the stage output")
    return True


@dataclass(frozen=True)
class _BenchmarkMeasurement:
    """The evidence needed to compare one independently recomputed value."""

    verification: ResolvedFileRef
    citation: ArtifactRef
    value: float
    comparator: FloatComparator
    passed: bool


def eval_metric_receipts(
    attempt: RunAttempt,
    stage_id: str,
    *,
    reused: StageReuseReceipt | None,
    fetcher: StorageFetcher | None,
    records: storage.RecordResolver | None = None,
) -> dict[str, _BenchmarkMeasurement]:
    """Read evaluation receipts from this attempt or its verified reuse source."""
    records = records or storage.RecordResolver(fetcher)
    references = list(attempt.metric_verification_files)
    if reused is not None:
        for evidence in reused.metrics:
            if evidence.verification is None:
                raise VerificationError("reused evaluation metric lacks verification")
            references.append(evidence.verification)
    receipts: dict[str, _BenchmarkMeasurement] = {}
    for reference in references:
        if reference in attempt.metric_verification_files and _portable_evidence(
            reference, attempt, records
        ):
            # Scalar comparators still require their own measurement receipts.
            continue
        receipt = records.resolve(
            reference,
            MetricVerificationReceipt.model_validate,
            "benchmark.metrics: metric verification receipt is invalid",
        )
        if receipt.production.stage_id != stage_id:
            continue
        if receipt.production.metric_id in receipts:
            raise VerificationError("benchmark.metrics: duplicate evaluation receipt")
        receipts[receipt.production.metric_id] = _BenchmarkMeasurement(
            verification=reference,
            citation=receipt.citation,
            value=receipt.recomputation.value,
            comparator=receipt.comparator,
            passed=receipt.passed,
        )
    return receipts


def _verify_metric_worker_runtime(
    run: RunPlan,
    stage: StageApplication,
    receipt: MetricExecutionReceipt,
) -> None:
    """Match one metric worker's startup and runtime facts to the run plan."""
    compute = (stage.env or run.env).compute
    verify_process_startup(
        receipt.stage_id,
        run.seed,
        run.reproducibility,
        compute,
        receipt.startup,
        metric=True,
    )
    effective_environment = stage.env or run.env
    if receipt.python_env != effective_environment.python_env:
        raise VerificationError("metric worker Python env differs")
    try:
        validate_execution_environment(
            effective_environment, receipt.execution_context, run.reproducibility
        )
    except ValueError as exc:
        raise VerificationError(f"metric worker {exc}") from exc


def verify_recomputed_metrics(
    attempt: RunAttempt,
    plan: VerifiedRunPlan,
    resolved_stages: Mapping[StageId, StageResult],
    measurements: tuple[RecordedMetric, ...],
    producer_inputs: Mapping[StageId, Mapping[InputName, VerifiedArtifact]],
    *,
    policy: VerificationPolicy,
    fetcher: StorageFetcher | None = None,
    records: storage.RecordResolver | None = None,
    interrupted_stage: StageId | None = None,
) -> None:
    """Verify persisted production and recomputation evidence for each metric."""
    del policy
    records = records or storage.RecordResolver(fetcher)
    metric_specs = {metric.metric_id: metric for metric in plan.experiment.metrics}
    stage_refs = {stage.stage_id: stage for stage in attempt.resolved_stages}
    expected_keys = {
        (stage_id, metric_id)
        for stage_id, stage in plan.stages.items()
        if stage_id in stage_refs
        if not isinstance(
            getattr(resolved_stages[stage_id], "completion", None),
            ReusedStageCompletion,
        )
        for metric_id in stage.metric_ids
        if is_recomputed_metric(metric_specs[metric_id])
    }
    receipts: dict[tuple[StageId, str], MetricVerificationReceipt] = {}
    root_path = run_root(plan.run)
    for reference in attempt.metric_verification_files:
        if not isinstance(reference.stored_at, StoredFile):
            raise VerificationError(
                "metric verification files must use immutable artifact storage"
            )
        if _portable_evidence(reference, attempt, records, plan.run, resolved_stages):
            continue
        receipt = records.resolve(
            reference,
            MetricVerificationReceipt.model_validate,
            "metric verification receipt is invalid",
        )
        expected_path = (
            f"{root_path}/attempts/{attempt.attempt_id}/metric_verification/"
            f"{receipt.production.stage_id}.{receipt.production.metric_id}.yaml"
        )
        if reference.stored_at.path != expected_path:
            raise VerificationError(
                "metric verification receipt is outside its canonical path"
            )
        key = (receipt.production.stage_id, receipt.production.metric_id)
        if key in receipts:
            raise VerificationError(
                "metric verification receipt identity is duplicated"
            )
        receipts[key] = receipt
    if set(receipts) - expected_keys:
        raise VerificationError("metric verification receipts select different metrics")
    if any(
        stage_id != interrupted_stage for stage_id, _ in expected_keys - receipts.keys()
    ):
        raise VerificationError(
            "recomputed metrics require one immutable verification receipt each"
        )

    for stage_id, stage in plan.stages.items():
        if stage_id not in stage_refs:
            continue
        if isinstance(
            getattr(resolved_stages[stage_id], "completion", None),
            ReusedStageCompletion,
        ):
            continue
        verified_artifacts: dict[str, VerifiedArtifact] | None = None
        phase_stopped = False
        for metric_id in stage.metric_ids:
            metric = metric_specs[metric_id]
            if not is_recomputed_metric(metric):
                continue
            recorded = tuple(
                measurement
                for measurement in measurements
                if measurement.producer.stage_id == stage_id
                and recorded_id(measurement) == metric_id
            )
            receipt = receipts.get((stage_id, metric_id))
            if phase_stopped and (recorded or receipt is not None):
                raise VerificationError("metric evidence follows an interrupted metric")
            if receipt is None and stage_id == interrupted_stage and len(recorded) <= 1:
                phase_stopped = True
                continue
            if len(recorded) != 1:
                raise VerificationError(
                    f"recomputed metric {metric_id!r} of stage {stage_id!r} "
                    "requires exactly one measurement"
                )
            assert receipt is not None
            if receipt.citation != citations(recorded, metric)[0]:
                raise VerificationError("metric receipt selects a different occurrence")
            if (
                receipt.production.run_id != plan.run.run_id
                or receipt.production.attempt_id != attempt.attempt_id
                or receipt.production.value.hex() != recorded_value(recorded[0]).hex()
            ):
                raise VerificationError(
                    f"metric {metric_id!r} receipt identifies a different measurement"
                )
            if receipt.production.implementation != metric.implementation:
                raise VerificationError(
                    f"metric {metric_id!r} production implementation differs"
                )
            if receipt.production.config_type != metric.config_type:
                raise VerificationError(
                    f"metric {metric_id!r} production config type differs"
                )
            if receipt.production.config != metric.config:
                raise VerificationError(
                    f"metric {metric_id!r} production config differs"
                )
            if receipt.comparator != metric.comparator:
                raise VerificationError(
                    f"metric {metric_id!r} comparator differs from MetricSpec"
                )
            resolved_stage = resolved_stages[stage_id]
            stage_ref = stage_refs[stage_id]
            if verified_artifacts is None:
                verified_artifacts = {
                    name: storage.verify_snapshot_artifact(
                        stage_ref.snapshot,
                        resolved_artifact,
                        data_role=stage.outputs[name].data_role,
                        fetcher=fetcher,
                    )
                    for name, resolved_artifact in resolved_stage.artifacts.items()
                }
            inputs = producer_inputs.get(stage_id, {})
            artifacts = verified_artifacts

            def select(dependency: MetricDependency) -> tuple[ResolvedFileRef, ...]:
                """Select independently verified references with matching role."""
                selected = (
                    inputs.get(dependency.name)
                    if dependency.source == "input"
                    else artifacts.get(dependency.name)
                )
                if selected is None:
                    raise VerificationError(
                        f"metric dependency {dependency.name!r} is absent"
                    )
                if selected.data_role != dependency.data_role:
                    raise VerificationError(
                        f"metric dependency {dependency.name!r} data role differs"
                    )
                return selected.references

            expected_dependencies = resolve_metric_dependencies(
                metric.dependencies, select
            )
            if receipt.production.dependencies != expected_dependencies:
                raise VerificationError(
                    f"metric {metric_id!r} dependency references differ"
                )
            for worker in (receipt.production, receipt.recomputation):
                _verify_metric_worker_runtime(plan.run, stage, worker)
            if not (
                resolved_stage.completed_at
                <= receipt.production.started_at
                < receipt.production.completed_at
                <= recorded[0].producer.measured_at
                <= receipt.recomputation.started_at
                < receipt.recomputation.completed_at
                <= receipt.completed_at
                <= attempt.completed_at
            ):
                raise VerificationError(
                    f"metric {metric_id!r} execution timing is inconsistent"
                )
            matched = compare_metric_values(
                recorded_value(recorded[0]),
                receipt.recomputation.value,
                cast(FloatComparator, metric.comparator),
            )
            if receipt.passed != matched:
                raise VerificationError(
                    f"recomputed metric {metric_id!r} does not match its measurement"
                )
            if not receipt.passed and stage_id != interrupted_stage:
                raise VerificationError(
                    f"metric {metric_id!r} verification receipt records failure"
                )
            phase_stopped = not receipt.passed


def benchmark_metric_results(
    benchmark: BenchmarkSpec,
    candidate: Mapping[str, _BenchmarkMeasurement],
    confirmation: Mapping[str, _BenchmarkMeasurement],
) -> tuple[BenchmarkMetricResult, ...]:
    """Record every selected metric, then apply any matching criterion."""
    criteria = {criterion.metric_id: criterion for criterion in benchmark.criteria}
    results: list[BenchmarkMetricResult] = []
    for metric_id in benchmark.metric_ids:
        try:
            candidate_measurement = candidate[metric_id]
            confirmation_measurement = confirmation[metric_id]
        except KeyError as error:
            raise VerificationError(
                f"benchmark.metrics: metric {metric_id!r} lacks verification evidence"
            ) from error
        if candidate_measurement.comparator != confirmation_measurement.comparator:
            raise VerificationError(
                "benchmark.metrics: candidate and confirmation comparators differ"
            )
        if not candidate_measurement.passed or not confirmation_measurement.passed:
            raise VerificationError("benchmark.metrics: metric result differs")
        candidate_value = candidate_measurement.value
        confirmation_value = confirmation_measurement.value
        matched = compare_metric_values(
            candidate_value,
            confirmation_value,
            candidate_measurement.comparator,
        )
        criterion = criteria.get(metric_id)
        results.append(
            BenchmarkMetricResult(
                metric_id=metric_id,
                candidate_citation=candidate_measurement.citation,
                confirmation_citation=confirmation_measurement.citation,
                candidate_verification=candidate_measurement.verification,
                confirmation_verification=confirmation_measurement.verification,
                candidate_value=candidate_value,
                confirmation_value=confirmation_value,
                matched=matched,
                criterion=criterion,
            )
        )
    return tuple(results)


def benchmark_status(
    benchmark: BenchmarkSpec,
    artifacts: tuple[ArtifactComparisonReceipt, ...],
    metrics: tuple[BenchmarkMetricResult, ...],
) -> Literal["verified", "passed", "failed"]:
    """Derive the benchmark status from parity, matching, and criteria."""
    failed = (
        not all(receipt.passed for receipt in artifacts)
        or not all(receipt.matched for receipt in metrics)
        or any(not receipt.meets_criterion for receipt in metrics)
    )
    if failed:
        return "failed"
    return "verified" if not benchmark.criteria else "passed"
