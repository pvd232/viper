"""Immutable plans, occurrences and execution records for typed diagnostics."""

from __future__ import annotations

import json
import os
import platform
import sys
from importlib.metadata import version
from pathlib import Path
from typing import Annotated, Literal, Self

import numpy as np
from numpy import __config__ as config
from pydantic import Field, model_validator

from ._cloud import canonical_json_bytes
from ._entity_resolution import EntitySource
from ._file_identity import FileObservation
from ._metric_signature import MetricSignature
from ._schema import SHA256, ProtocolModel, RelPath, Symbol
from .evidence import VerificationError
from .ids import HumanId, RunId, StageId
from .metrics import MetricSpec
from .references import FileIdentity

Policy = Literal["bitwise", "absolute", "attribution"]
Purpose = Literal["measurement", "verification"]
Natural = Annotated[int, Field(strict=True, ge=0)]
Positive = Annotated[int, Field(strict=True, gt=0)]
Token = Annotated[str, Field(pattern="^[a-f0-9]{32}$")]


def digest(value: ProtocolModel) -> str:
    """Commit to every plan field, including policies, source and configuration."""
    return FileIdentity.from_bytes(canonical_json_bytes(value)).sha256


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
            viper=version("viper-provenance"),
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


class Observation(ProtocolModel):
    """The ordinal in this execution identifies one original measurement."""

    ordinal: Natural
    field: HumanId
    binding: tuple[tuple[Symbol, Natural, Natural], ...] = Field(min_length=1)
    outcome: Outcome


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


class DiagnosticRecord(ProtocolModel):
    """Store both execution records and the exact diagnostic projection."""

    plan: DiagnosticPlan
    measurement: Execution
    verification: Execution
    fields: tuple[FieldValue, ...]

    def select(self, name: str) -> BoundMeasurement:
        """Follow a verified field to its exact original occurrence by ordinal."""
        for field in self.fields:
            if field.field == name:
                index = field.ordinal
                return BoundMeasurement(
                    origin=self.measurement.origin,
                    field=field,
                    measurement=self.measurement.observations[index],
                    verification=self.verification.observations[index],
                    verifier=self.verification.execution,
                    source=self.plan.source,
                    metric=self.plan.metric,
                    policy=self.plan.policy,
                )
        raise KeyError(name)


class DiagnosticRef(ProtocolModel):
    """Retain separately with the owning run, including across reuse."""

    authorization: Authorization
    identity: FileIdentity


class Job(ProtocolModel):
    """Private process input from a trusted plan, never reconstructed from a result."""

    root: Path
    path: Path
    binary: Path
    checked_file: tuple[FileObservation, FileIdentity] | None = None
    plan: DiagnosticPlan
    authorization: Authorization
    purpose: Purpose

    def check(self) -> None:
        """Reject a substituted plan or environment before invoking user code."""
        if (
            digest(self.plan) != self.authorization.plan
            or Runtime.current() != self.plan.runtime
        ):
            raise VerificationError("diagnostic binding or runtime changed")


class ZeroNorm(ValueError):
    """A metric may signal this only after entry on a verified zero vector."""
