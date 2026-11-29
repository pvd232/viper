"""Define experiments, variants, factors, and replicate selections."""

from __future__ import annotations

import hashlib
import json
from typing import Literal

from pydantic import Field, model_validator

from ._schema import SHA256, ProtocolModel, RNGSeed
from .config import (
    BuildConfig,
    Config,
    DiagnosticConfig,
    EmbedConfig,
    EvalConfig,
    TrainConfig,
)
from .ids import ExperimentId, FactorId, LevelId, ReplicateId, StageId, VariantId
from .metrics import MetricSpec


class FactorSpec(ProtocolModel):
    """Declare one experimental factor and its permitted levels."""

    factor_id: FactorId
    levels: tuple[LevelId, ...] = Field(min_length=2)

    @model_validator(mode="after")
    def validate_unique_levels(self) -> FactorSpec:
        """Require unique levels within the factor."""
        if len(set(self.levels)) != len(self.levels):
            raise ValueError("level IDs must be unique within a factor")
        return self


class ReplicateSpec(ProtocolModel):
    """Identify one experimental replicate and its global seed."""

    replicate_id: ReplicateId
    seed: RNGSeed


class ExperimentSpec(ProtocolModel):
    """Declare the factors, variants, replicates, and metrics in an experiment."""

    schema_version: Literal[2] = 2
    experiment_id: ExperimentId

    factors: tuple[FactorSpec, ...]
    variant_ids: tuple[VariantId, ...] = Field(min_length=1)
    replicates: tuple[ReplicateSpec, ...] = Field(min_length=1)
    metrics: tuple[MetricSpec, ...]

    @model_validator(mode="after")
    def validate_common_invariants(self) -> ExperimentSpec:
        """Require unique factor, variant, replicate, seed, and metric identities."""
        factor_ids = tuple(factor.factor_id for factor in self.factors)
        if len(set(factor_ids)) != len(factor_ids):
            raise ValueError("factor IDs must be unique")

        if len(set(self.variant_ids)) != len(self.variant_ids):
            raise ValueError("variant IDs must be unique")

        replicate_ids = tuple(replicate.replicate_id for replicate in self.replicates)
        if len(set(replicate_ids)) != len(replicate_ids):
            raise ValueError("replicate IDs must be unique")

        replicate_seeds = tuple(replicate.seed for replicate in self.replicates)
        if len(set(replicate_seeds)) != len(replicate_seeds):
            raise ValueError("replicate seeds must be unique")

        metric_ids = tuple(metric.metric_id for metric in self.metrics)
        if len(set(metric_ids)) != len(metric_ids):
            raise ValueError("metric IDs must be unique")

        return self


_STAGE_CONFIG_TYPES: dict[str, type[Config]] = {
    "build": BuildConfig,
    "embed": EmbedConfig,
    "diagnostic": DiagnosticConfig,
    "train": TrainConfig,
    "eval": EvalConfig,
}


def stage_config_sha256(kind: str, config: Config) -> SHA256:
    """Identify a concrete stage kind and its configuration, independent of the run."""
    # Authored workspace subclasses may serialize differently from the frozen
    # base config. Commit to the same validated JSON mapping as the stage spec.
    config_type = _STAGE_CONFIG_TYPES[kind]
    frozen = (
        config
        if type(config) is config_type
        else config_type.model_validate(config.model_dump(mode="json"))
    )
    raw = json.dumps(
        {"kind": kind, "config": frozen.model_dump(mode="json")},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


class VariantSpec(ProtocolModel):
    """Select factor levels and bind a variant to its stage configurations.

    The frozen stage specifications own the configuration values. The hashes
    keep the same variant bound to those values across replicate-specific plans.
    """

    schema_version: Literal[3] = 3
    experiment_id: ExperimentId
    variant_id: VariantId
    levels: dict[FactorId, LevelId]
    config_digests: dict[StageId, SHA256] = Field(
        description="Expected computation kind and config digest per named stage."
    )
