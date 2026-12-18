"""Build the paths where VIPER stores experiment records."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .._schema import BenchmarkId, RelPath
from ..ids import ExperimentId, StageId, VariantId
from ..runs import RunPlan

if TYPE_CHECKING:
    from ..catalog import CatalogRun


def run_root(run: RunPlan | CatalogRun) -> RelPath:
    """Return the canonical repository root for one run's records and outputs."""
    return f"experiments/{run.experiment_id}/runs/{run.variant_id}/{run.run_id}"


def experiment_spec_path(experiment_id: ExperimentId) -> RelPath:
    """Locate one experiment's specification."""
    return f"experiments/{experiment_id}/spec.yaml"


def variant_spec_path(experiment_id: ExperimentId, variant_id: VariantId) -> RelPath:
    """Locate one experiment variant's specification."""
    return f"experiments/{experiment_id}/variants/{variant_id}/spec.yaml"


def benchmark_spec_path(benchmark_id: BenchmarkId) -> RelPath:
    """Locate one benchmark's specification."""
    return f"benchmarks/{benchmark_id}/spec.yaml"


def stage_spec_path(run: RunPlan, stage_id: StageId) -> RelPath:
    """Return the canonical stage-spec path for a run stage."""
    return f"{run_root(run)}/stages/{stage_id}/spec.yaml"


def stage_invocation_path(
    run: RunPlan,
    attempt_id: int,
    stage_id: StageId,
) -> RelPath:
    """Return the path to the record of a stage invocation."""
    return f"{run_root(run)}/attempts/{attempt_id}/invocations/{stage_id}.yaml"


def resolved_stage_spec_path(run: RunPlan, stage_id: StageId) -> RelPath:
    """Return the canonical resolved-stage path for a run stage."""
    return f"{run_root(run)}/stages/{stage_id}/resolved.yaml"
