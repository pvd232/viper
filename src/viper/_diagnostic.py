"""Immutable plans, occurrences and execution records for typed diagnostics."""

from __future__ import annotations

import json
import os
import platform
import sys
from email import message_from_string
from functools import lru_cache
from importlib.metadata import distribution, version
from pathlib import Path
from typing import Annotated, Literal, Self

import numpy as np
from numpy import __config__ as config
from pydantic import Field, TypeAdapter, model_validator

from ._entity_resolution import EntitySource
from ._file_identity import FileObservation
from ._metric_signature import MetricSignature
from ._occurrence import Natural, ObservationModel
from ._ontology import ArtifactRef
from ._schema import SHA256, ProtocolModel, RelPath, Symbol
from .ids import HumanId, RunId, StageId
from .metrics import MeasurementAddress, MetricSpec
from .references import FileIdentity

Policy = Literal["bitwise", "absolute", "attribution", "portable_cosine"]
Purpose = Literal["measurement", "verification"]
Positive = Annotated[int, Field(strict=True, gt=0)]
Token = Annotated[str, Field(pattern="^[a-f0-9]{32}$")]


def digest(value: DiagnosticPlan) -> str:
    """Commit every field in this library version's diagnostic schema order."""
    return FileIdentity.from_bytes(value.model_dump_json().encode()).sha256


@lru_cache(maxsize=1)
def _metadata_version(metadata: str) -> str:
    """Parse identical distribution metadata only once."""
    value = message_from_string(metadata)["Version"]
    if not value:
        raise ValueError("missing VIPER package version")
    return str(value)


def installed_version() -> str:
    """Read the active distribution each time, including after a replacement."""
    raw = distribution("viper-provenance").read_text("METADATA")
    return _metadata_version(raw) if raw else version("viper-provenance")


class Runtime(ProtocolModel):
    """Record the arithmetic environment of the admitted CPU profile."""

    viper: str
    python: str
    numpy: str
    platform: str
    numpy_config: str
    controls: tuple[tuple[str, str], ...]

    @classmethod
    def current(cls) -> Self:
        """Capture the runtime before preparing any inputs."""
        names = (
            "OPENBLAS_NUM_THREADS",
            "MKL_NUM_THREADS",
            "OMP_NUM_THREADS",
            "VECLIB_MAXIMUM_THREADS",
            "NPY_DISABLE_CPU_FEATURES",
            "MKL_CBWR",
            "OPENBLAS_CORETYPE",
            "PYTHONHASHSEED",
        )
        return cls(
            viper=installed_version(),
            python=sys.version,
            numpy=np.__version__,
            platform=platform.platform(),
            numpy_config=json.dumps(
                getattr(config, "CONFIG", {}), sort_keys=True, default=str
            ),
            controls=tuple((k, os.environ.get(k, "")) for k in names),
        )


class Invocation(ProtocolModel):
    """Assign an ordered key to each parameter of one named diagnostic field."""

    field: HumanId
    request: tuple[tuple[Symbol, Natural], ...] = Field(min_length=1)


class DiagnosticPlan(ProtocolModel):
    """Freeze one authenticated input, one typed metric and all requested calls."""

    source: EntitySource
    inventory: FileIdentity
    metric: MetricSpec
    checker: FileIdentity
    runtime: Runtime
    policy: Policy
    domain: Literal["finite", "zero_norm"]
    calls: tuple[Invocation, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_profile(self) -> Self:
        """Restrict the first profile to one source and one concrete value type."""
        signature = self.metric.signature
        output = self.source.declaration
        loader = output.loader
        entity = output.entity
        if (
            not isinstance(signature, MetricSignature)
            or loader is None
            or entity is None
        ):
            raise ValueError("diagnostic requires a typed signature and source")
        if self.policy == "portable_cosine" and (
            self.domain != "zero_norm" or len(signature.names) != 2
        ):
            raise ValueError("portable cosine requires two inputs and zero_norm")
        ref = signature.value_type
        if (ref.path, ref.sha256, ref.bytes, ref.symbol) != (
            loader.path,
            loader.sha256,
            loader.bytes,
            entity.value_type,
        ):
            raise ValueError("diagnostic signature and source type differ")
        if (
            self.metric.dependencies
            or self.metric.comparator
            or self.metric.config.model_dump(exclude_defaults=True)
        ):
            raise ValueError(
                "positional profile accepts only its declared input and policy"
            )
        if len({c.field for c in self.calls}) != len(self.calls):
            raise ValueError("duplicate invocation field")
        if any(
            tuple(name for name, _ in call.request) != signature.names
            for call in self.calls
        ):
            raise ValueError("diagnostic binding differs from ordered signature")
        return self


class Origin(ProtocolModel):
    """Locate the original diagnostic execution independently of producer reuse."""

    run: RunId
    attempt: Positive
    stage: StageId
    file: RelPath

    @model_validator(mode="after")
    def owned_path(self) -> Self:
        """Bind the occurrence file to its diagnostic run, attempt and stage."""
        expected = f"{self.run}/attempts/{self.attempt}/{self.stage}/observations.json"
        if self.file != expected:
            raise ValueError("diagnostic binding file has a different owner")
        return self


class Authorization(ProtocolModel):
    """The parent allocates both execution identities before starting either child."""

    origin: Origin
    plan: SHA256
    measurement: Token
    verification: Token

    @model_validator(mode="after")
    def separate(self) -> Self:
        """Each purpose must have its own authorization."""
        if self.measurement == self.verification:
            raise ValueError("duplicate invocation authorization")
        return self


def check_authorizations(
    plan: DiagnosticPlan, group: tuple[Authorization, ...]
) -> None:
    """Enforce Diagnostic.Batch.permit on each worker and before comparison."""
    expected = digest(plan)
    ids = {token for a in group for token in (a.measurement, a.verification)}
    if (
        not group
        or not plan.calls
        or any(a.plan != expected for a in group)
        or len({a.origin.file for a in group}) != len(group)
        or len(ids) != 2 * len(group)
    ):
        from .evidence import VerificationError  # noqa: PLC0415

        raise VerificationError("diagnostic binding or invocation differs")


class Outcome(ProtocolModel):
    """Exactly one finite binary64 payload or a declared undefined reason."""

    value: float | None = Field(default=None, strict=True, allow_inf_nan=False)
    reason: Literal["zero_norm"] | None = None

    @model_validator(mode="after")
    def exclusive(self) -> Self:
        """Keep failed executions outside the outcome space."""
        if (self.value is None) == (self.reason is None):
            raise ValueError("invalid diagnostic outcome")
        return self


class Observation(ObservationModel[Outcome]):
    """Decode the Lean observation's optional binary64 word as a typed outcome."""


class Execution(ProtocolModel):
    """A single worker's ordered observations and immutable execution scope."""

    execution: Token
    purpose: Purpose
    origin: Origin
    plan: SHA256
    runtime: Runtime
    source: EntitySource
    observations: tuple[Observation, ...] = Field(min_length=1)


class FieldValue(ProtocolModel):
    """A diagnostic component refers to a particular production occurrence."""

    field: HumanId
    execution: Token
    ordinal: Natural
    outcome: Outcome


class BoundMeasurement(ProtocolModel):
    """One diagnostic field with its complete original execution address."""

    origin: Origin
    field: FieldValue
    measurement: Observation
    verification: Observation
    verifier: Token
    source: EntitySource
    metric: MetricSpec
    policy: Policy

    citation: ArtifactRef | None = None

    @property
    def address(self) -> MeasurementAddress:
        """Locate this occurrence in its authenticated measurement file."""
        return MeasurementAddress(
            self.origin.run,
            self.origin.attempt,
            self.origin.stage,
            self.origin.file,
            self.measurement.ordinal,
        )


class DiagnosticRecord(ProtocolModel):
    """Store each original measurement and its independent verification."""

    plan: DiagnosticPlan
    measurement: Execution
    verification: Execution

    citation: ArtifactRef | None = Field(default=None, exclude=True)

    def _field(self, obs: Observation) -> FieldValue:
        return FieldValue(
            execution=self.measurement.execution,
            field=obs.field,
            ordinal=obs.ordinal,
            outcome=obs.outcome,
        )

    @property
    def fields(self) -> tuple[FieldValue, ...]:
        """Project original measurements in order without storing a third score."""
        return tuple(self._field(obs) for obs in self.measurement.observations)

    def select(self, name: str) -> BoundMeasurement:
        """Follow a verified field to its exact original occurrence by ordinal."""
        for index, obs in enumerate(self.measurement.observations):
            if obs.field == name:
                return BoundMeasurement(
                    origin=self.measurement.origin,
                    citation=self.citation.select(index).select(name)
                    if self.citation
                    else None,
                    field=self._field(obs),
                    measurement=obs,
                    verification=self.verification.observations[index],
                    verifier=self.verification.execution,
                    source=self.plan.source,
                    metric=self.plan.metric,
                    policy=self.plan.policy,
                )
        raise KeyError(name)


class DiagnosticReceipt(ProtocolModel):
    """Retain separately with the owning run, including across reuse."""

    authorization: Authorization
    identity: FileIdentity
    bitwise_anchor: tuple[Token, SHA256] | None


class Job(ProtocolModel):
    """Private process input from a trusted plan, never reconstructed from a result."""

    root: Path
    path: Path
    binary: Path
    checked_file: tuple[FileObservation, FileIdentity] | None = None
    plan: DiagnosticPlan
    authorization: Authorization
    purpose: Purpose
    following: tuple[Authorization, ...] = ()

    def check(self) -> None:
        """Admit one plan with distinct owners and fresh execution identities."""
        check_authorizations(self.plan, (self.authorization, *self.following))
        if Runtime.current() != self.plan.runtime:
            from .evidence import VerificationError  # noqa: PLC0415

            raise VerificationError("diagnostic binding or runtime changed")


authorizations_json = TypeAdapter(tuple[Authorization, ...])
executions_json = TypeAdapter(tuple[Execution, ...])


class ZeroNorm(ValueError):
    """A metric may signal this only after entry on a verified zero vector."""
