"""Construct canonical paths used by verification operations."""

from .._schema import RelPath
from ..ids import StageId
from ..runs import RunPlan


def run_root(run: RunPlan) -> RelPath:
    """Return the canonical repository root for one run's records and outputs."""
    return f"experiments/{run.experiment_id}/runs/{run.variant_id}/{run.run_id}"


def benchmark_mirror_path(
    benchmark_id: str, experiment_id: str, variant_id: str, run_id: str
) -> RelPath:
    """Return the benchmark-indexed presentation path for one run."""
    return (
        f"benchmarks/{benchmark_id}/runs/{experiment_id}/{variant_id}/{run_id}"
        "/benchmark.result.yaml"
    )


def stage_spec_path(run: RunPlan, stage_id: StageId) -> RelPath:
    """Return the canonical stage-spec path for a run stage."""
    return f"{run_root(run)}/stages/{stage_id}/spec.yaml"


def stage_invocation_path(
    run: RunPlan,
    attempt_id: int,
    stage_id: StageId,
) -> RelPath:
    """Return the canonical receipt path for one attempted stage invocation."""
    return f"{run_root(run)}/attempts/{attempt_id}/invocations/{stage_id}.yaml"


def resolved_stage_spec_path(run: RunPlan, stage_id: StageId) -> RelPath:
    """Return the canonical resolved-stage path for a run stage."""
    return f"{run_root(run)}/stages/{stage_id}/resolved.yaml"
