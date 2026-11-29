"""Define verified evidence and the policy used to accept source execution."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from ._schema import DataRole, RelPath
from .artifacts import ResolvedArtifact
from .benchmark import BenchmarkResult, BenchmarkSpec
from .experiments import ExperimentSpec, VariantSpec
from .ids import InputName, StageId
from .metrics import Measurement
from .references import (
    ResolvedFileRef,
    ResolvedRunSpecRef,
    SnapshotFileRef,
    StorageModel,
)
from .reuse import StageReuseReceipt
from .runs import ResolvedRun, RunAttempt, RunSpec
from .stages import StageResult, StageSpec


class VerificationError(ValueError):
    """A referenced file could not be retrieved or failed verification."""


@dataclass(frozen=True)
class VerificationPolicy:
    """Define which source repositories may execute workspace-owned code."""

    trusted_source_repositories: frozenset[str]

    def permits_source(self, repository: object) -> bool:
        """Return whether workspace code from one repository may execute."""
        normalized = str(repository).rstrip("/")
        return normalized in {
            trusted.rstrip("/") for trusted in self.trusted_source_repositories
        }


@dataclass(frozen=True)
class VerifiedSnapshotFile:
    """One snapshot file whose bytes or local cache path match its identity."""

    reference: SnapshotFileRef
    content: bytes | None = None
    local_path: Path | None = None

    def __post_init__(self) -> None:
        """Require one in-memory or path-backed representation."""
        if (self.content is None) == (self.local_path is None):
            raise ValueError(
                "verified snapshot file requires exactly one local representation"
            )


@dataclass(frozen=True)
class VerifiedArtifact:
    """One resolved artifact and all of its verified files."""

    artifact: ResolvedArtifact
    files: tuple[VerifiedSnapshotFile, ...]
    data_role: DataRole
    references: tuple[ResolvedFileRef, ...] = ()


@dataclass(frozen=True)
class VerifiedInput:
    """A verified artifact and the local path where a stage consumes it."""

    path: RelPath
    data_role: DataRole
    artifact: ResolvedArtifact
    files: tuple[VerifiedSnapshotFile, ...]
    references: tuple[ResolvedFileRef, ...] = ()


@dataclass(frozen=True)
class VerifiedRunPlan:
    """The connected records constituting one verified run plan."""

    run: RunSpec
    reference: ResolvedRunSpecRef
    experiment: ExperimentSpec
    variant: VariantSpec
    benchmark: BenchmarkSpec | None
    stages: dict[StageId, StageSpec]


@dataclass(frozen=True)
class VerifiedRunResult:
    """A verified terminal run and its connected records."""

    result: ResolvedRun
    plan: VerifiedRunPlan
    attempts: tuple[RunAttempt, ...]
    resolved_stages: dict[StageId, StageResult]
    measurements: tuple[Measurement, ...]
    # Each entry identifies the JSONL file containing the same-position measurement.
    measurement_references: tuple[ResolvedFileRef, ...] = ()
    inputs: dict[StageId, dict[InputName, VerifiedInput]] = field(default_factory=dict)
    reuse: dict[StageId, StageReuseReceipt] = field(default_factory=dict)
    attempt_stages: dict[int, dict[StageId, StageResult]] = field(default_factory=dict)
    attempt_inputs: dict[int, dict[StageId, dict[InputName, VerifiedInput]]] = field(
        default_factory=dict
    )
    attempt_reuse: dict[int, dict[StageId, StageReuseReceipt]] = field(
        default_factory=dict
    )
    attempt_context_versions: dict[int, dict[StageId, Literal[2, 3]]] = field(
        default_factory=dict
    )


@dataclass(frozen=True)
class VerifiedProducerRun:
    """Retain verified producer structure without retaining input payload bytes."""

    result: ResolvedRun
    plan: VerifiedRunPlan
    attempts: tuple[RunAttempt, ...]
    resolved_stages: dict[StageId, StageResult]


@dataclass(frozen=True)
class VerifiedBenchmarkResult:
    """A benchmark result and its verified run and confirmation execution."""

    result: BenchmarkResult
    run: VerifiedRunResult
    confirmation: RunAttempt
    confirmation_stages: dict[StageId, StageResult]
    confirmation_measurements: tuple[Measurement, ...]


StorageFetcher = Callable[[StorageModel], bytes]

__all__ = [
    "StorageFetcher",
    "VerificationError",
    "VerificationPolicy",
    "VerifiedArtifact",
    "VerifiedBenchmarkResult",
    "VerifiedInput",
    "VerifiedRunPlan",
    "VerifiedRunResult",
    "VerifiedSnapshotFile",
]
