"""Define workspace metric authoring, invocation, comparison, and measurement."""

from __future__ import annotations

import importlib.util
import inspect
import math
import os
import sys
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Generic, Literal, TypeVar, cast

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from ._entity_probe import Probe
from ._metric_signature import (
    JointRule,
    MetricSignature,
    Signature,
    check_assignment,
    derive,
)
from ._schema import (
    ProtocolModel,
)
from .artifact_values import ArtifactObject
from .config import ConfigTypeRef, MetricConfig
from .ids import HumanId, MetricId, RunId, StageId
from .references import CallableRef, ResolvedFileRef, mismatch
from .roles import DataRole
from .runtime import ExecutionContext, ProcessStartupReceipt, PythonEnvSpec

MetricKind = Literal["training", "evaluation", "diagnostic"]


MetricMode = Literal["stateful", "stateless"]
MetricConfigT = TypeVar("MetricConfigT", bound=MetricConfig)


class FloatComparator(ProtocolModel):
    """Define equality for one recomputed floating-point metric."""

    mode: Literal["exact", "absolute", "relative"] = "exact"
    tolerance: float = Field(default=0.0, ge=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def validate_tolerance(self) -> FloatComparator:
        """Require a positive tolerance for approximate comparison modes."""
        if self.mode != "exact" and self.tolerance == 0:
            raise ValueError("approximate metric comparison requires tolerance")
        if self.mode == "exact" and self.tolerance != 0:
            raise ValueError("exact metric comparison requires zero tolerance")
        return self


class MetricDependency(ProtocolModel):
    """Select one stage value and the data role accepted by a metric."""

    source: Literal["input", "artifact"]
    name: HumanId
    data_role: DataRole = Field(
        description="Data role that the selected input or artifact must have."
    )


def _validate_metric_lifecycle(
    mode: MetricMode,
    dependencies: tuple[MetricDependency, ...],
    comparator: FloatComparator | None,
    error: type[Exception],
) -> None:
    """Enforce identical declaration predicates at both construction boundaries."""
    identities = tuple((item.source, item.name) for item in dependencies)
    if len(set(identities)) != len(identities):
        raise error("metric dependencies must be unique")
    if mode == "stateful" and (dependencies or comparator is not None):
        raise error("stateful metrics do not declare dependencies or a comparator")
    if mode == "stateless" and bool(dependencies) != (comparator is not None):
        raise error(
            "recomputed stateless metrics require dependencies and a comparator"
        )


class MetricSpec(ProtocolModel):
    """Bind one metric identity to its implementation and frozen config."""

    schema_version: Literal[2] = 2
    signature: Signature
    metric_id: MetricId
    implementation: CallableRef
    config_type: ConfigTypeRef
    config: MetricConfig
    mode: MetricMode
    dependencies: tuple[MetricDependency, ...] = ()
    comparator: FloatComparator | None = None

    @model_validator(mode="before")
    @classmethod
    def read_legacy(cls, value: Any) -> Any:
        """Read explicitly versioned context plans under the original convention."""
        if (
            isinstance(value, dict)
            and value.get("schema_version") == 1
            and "signature" not in value
        ):
            kind = "stateful" if value.get("mode") == "stateful" else "context"
            return {**value, "schema_version": 2, "signature": kind}
        return value

    @model_validator(mode="after")
    def validate_lifecycle(self) -> MetricSpec:
        """Match the implementation mode with its runtime configuration."""
        _validate_metric_lifecycle(
            self.mode, self.dependencies, self.comparator, ValueError
        )
        if (self.mode == "stateful") != (self.signature == "stateful"):
            raise ValueError("metric mode conflicts with signature")
        return self


class ResolvedMetricDependency(ProtocolModel):
    """Bind one metric dependency to its exact persisted files."""

    dependency: MetricDependency
    files: tuple[ResolvedFileRef, ...] = Field(min_length=1)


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


class Measurement(ProtocolModel):
    """One observed metric value produced during a run stage."""

    run_id: RunId
    attempt_id: int = Field(ge=1)
    stage_id: StageId
    metric_id: MetricId

    value: float = Field(allow_inf_nan=False)
    measured_at: AwareDatetime

    epoch: int | None = Field(default=None, ge=0)
    step: int | None = Field(default=None, ge=0)


class MetricVerificationReceipt(ProtocolModel):
    """Bind one measurement to independent recomputation evidence."""

    schema_version: Literal[1] = 1
    metric_id: MetricId
    stage_id: StageId
    measurement: Measurement
    production: MetricExecutionReceipt
    recomputation: MetricExecutionReceipt
    comparator: FloatComparator
    passed: bool
    completed_at: AwareDatetime

    @model_validator(mode="after")
    def validate_execution_ownership(self) -> MetricVerificationReceipt:
        """Require both workers to select one frozen metric invocation."""
        expected = (
            self.measurement.run_id,
            self.measurement.attempt_id,
            self.stage_id,
            self.metric_id,
        )
        if self.measurement.stage_id != self.stage_id:
            raise ValueError("verification stage ID differs from its measurement")
        if self.measurement.metric_id != self.metric_id:
            raise ValueError("verification metric ID differs from its measurement")
        for receipt in (self.production, self.recomputation):
            received = (
                receipt.run_id,
                receipt.attempt_id,
                receipt.stage_id,
                receipt.metric_id,
            )
            if received != expected:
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
        if self.production.value != self.measurement.value:
            raise ValueError("production value differs from its measurement")
        latest = self.production.completed_at
        if self.recomputation.completed_at > latest:
            latest = self.recomputation.completed_at
        if self.completed_at < latest:
            raise ValueError("verification completion precedes a worker receipt")
        return self


class MetricError(RuntimeError):
    """Report an invalid metric definition, invocation, or result."""


@dataclass(frozen=True, slots=True)
class MetricContext(Generic[MetricConfigT]):
    """Supply read-only values and frozen config to one metric invocation."""

    config: MetricConfigT
    inputs: Mapping[str, ArtifactObject] = field(default_factory=dict)
    artifacts: Mapping[str, ArtifactObject] = field(default_factory=dict)


@dataclass(frozen=True)
class MetricDefinition:
    """Store authoring metadata attached to one metric implementation."""

    metric_id: MetricId
    mode: MetricMode
    joint: JointRule | None


MetricCallable = Callable[[MetricContext], float]
Decorated = TypeVar("Decorated", bound=Callable[..., Any] | type[Any])


def metric(
    *,
    metric_id: MetricId,
    mode: MetricMode,
    joint: JointRule | None = None,
) -> Callable[[DecoratedMetricT], DecoratedMetricT]:
    """Declare the lifecycle and optional joint rule for a metric.

    Homogeneous positional entity roles come from annotations. The default
    permits the same key in multiple roles. A joint rule can require distinct
    keys or a strictly increasing assignment.
    """
    definition = MetricDefinition(metric_id=metric_id, mode=mode, joint=joint)

    def decorate(value: DecoratedMetricT) -> DecoratedMetricT:
        """Validate the implementation shape and store its definition."""
        if hasattr(value, "__viper_metric__"):
            raise MetricError("duplicate metric signature declaration")
        if mode == "stateful" and joint is not None:
            raise MetricError("stateful signature excludes entity roles")
        is_stateful_class = inspect.isclass(value) and issubclass(value, StatefulMetric)
        if mode == "stateful" and not is_stateful_class:
            raise MetricError("stateful metrics must subclass StatefulMetric")
        if mode == "stateless" and inspect.isclass(value):
            raise MetricError("stateless metrics must be functions")
        setattr(value, "__viper_metric__", definition)
        return value

    return decorate


class StatefulMetric(ABC, Generic[MetricConfigT]):
    """Accumulate metric state under one frozen invocation context."""

    @abstractmethod
    def __init__(self, context: MetricContext[MetricConfigT]) -> None:
        """Bind the frozen invocation context once."""

    @abstractmethod
    def update(self, *args: Any, **kwargs: Any) -> None:
        """Consume one stage observation and update internal state."""

    @abstractmethod
    def compute(self) -> float:
        """Return the metric represented by the accumulated state."""


def load_metric_object(path: Path, symbol: str) -> Callable[..., Any] | type[Any]:
    """Load one top-level metric function or class from a local Python file."""
    module_name = f"_viper_metric_{path.stem}_{abs(hash(path.resolve()))}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise MetricError("metric module could not be loaded")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    value = getattr(module, symbol, None)
    if value is None or not callable(value):
        raise MetricError("metric symbol is absent or is not callable")
    return cast(Callable[..., Any] | type[Any], value)


def load_metric(path: Path, symbol: str) -> MetricCallable:
    """Load one recomputed metric function from a local Python file."""
    value = load_metric_object(path, symbol)
    if inspect.isclass(value):
        raise MetricError("recomputed metric symbol must be a function")
    return cast(MetricCallable, value)


def metric_definition(implementation: DecoratedMetric) -> MetricDefinition:
    """Return the metric definition attached to one implementation."""
    definition = getattr(implementation, "__viper_metric__", None)
    if not isinstance(definition, MetricDefinition):
        raise MetricError("metric implementation lacks a VIPER metric decorator")
    return definition


def freeze_signature(
    root: Path, implementation: CallableRef, fn: DecoratedMetric
) -> Signature:
    """Freeze the actual declaration independently of any supplied bindings."""
    definition = metric_definition(fn)
    if definition.mode == "stateful":
        return "stateful"
    try:
        return derive(root, fn, implementation, definition.joint)
    except (TypeError, ValueError, OSError) as exc:
        raise MetricError(f"metric signature: {exc}") from exc


def validate_assignment(
    root: Path,
    spec: MetricSpec,
    fn: DecoratedMetric,
    roles: tuple[tuple[str, int], ...],
    probe: Probe,
) -> None:
    """Check actual code, pinned argument type and joint policy before entry."""
    frozen = spec.signature
    if not isinstance(frozen, MetricSignature):
        raise MetricError("expected a diagnostic signature")
    raw = (root / spec.implementation.path).read_bytes()
    definition = metric_definition(fn)
    if (
        definition.metric_id != spec.metric_id
        or definition.mode != spec.mode
        or fn.__name__ != spec.implementation.symbol
        or mismatch(raw, spec.implementation.bytes, spec.implementation.sha256)
    ):
        raise MetricError("metric signature implementation differs")
    actual = freeze_signature(root, spec.implementation, fn)
    if not isinstance(actual, MetricSignature):
        raise MetricError("expected a bound metric signature")
    try:
        check_assignment(probe, frozen, actual, roles)
    except ValueError as exc:
        raise MetricError("metric signature rejects assignment") from exc


def validate_metric_definition(
    repository_root: Path, spec: MetricSpec, *, committed_source: bytes | None = None
) -> None:
    """Match a metric to its frozen identity and any supplied committed source."""
    path = repository_root.resolve() / spec.implementation.path
    raw = path.read_bytes()
    if difference := mismatch(
        raw, spec.implementation.bytes, spec.implementation.sha256
    ):
        raise MetricError(f"metric implementation {difference[0]} differs")
    if committed_source is not None and raw != committed_source:
        raise MetricError("metric implementation differs from committed source")
    implementation = load_metric_object(path, spec.implementation.symbol)
    definition = metric_definition(implementation)
    if definition.metric_id != spec.metric_id:
        raise MetricError("metric decorator ID differs from MetricSpec")
    if definition.mode != spec.mode:
        raise MetricError("metric decorator mode differs from MetricSpec")
    if (
        freeze_signature(repository_root, spec.implementation, implementation)
        != spec.signature
    ):
        raise MetricError("metric signature differs from MetricSpec")


class MetricHandle:
    """Bind one stage-recorded metric, context, and measurement sink."""

    def __init__(
        self,
        implementation: Callable[..., Any] | type[Any],
        sink: MeasurementSink,
        context: MetricContext[Any],
    ) -> None:
        """Instantiate a stateful metric or retain one stateless function."""
        self._sink = sink
        self._context = context
        self._function: Callable[..., Any] | None = None
        self._stateful: StatefulMetric[Any] | None = None
        if inspect.isclass(implementation):
            if not issubclass(implementation, StatefulMetric):
                raise MetricError("stateful metric class must subclass StatefulMetric")
            self._stateful = implementation(context)
        else:
            self._function = implementation

    def update(self, *args: Any, **kwargs: Any) -> None:
        """Advance one stateful metric with a stage observation."""
        if self._stateful is None:
            raise MetricError("stateless metric handles do not support update")
        self._stateful.update(*args, **kwargs)

    def record(
        self,
        *args: Any,
        epoch: int | None = None,
        step: int | None = None,
        **kwargs: Any,
    ) -> Measurement:
        """Compute and persist one measurement during the active stage."""
        if self._stateful is not None:
            if args or kwargs:
                raise MetricError("stateful metric record uses accumulated state only")
            value = self._stateful.compute()
        else:
            assert self._function is not None
            value = invoke_metric(self._function, self._context, *args, **kwargs)
        return self._sink.append(value, epoch=epoch, step=step)


def bind_stage_metric(
    repository_root: Path,
    spec: MetricSpec,
    sink: MeasurementSink,
    context: MetricContext[Any],
) -> MetricHandle:
    """Validate and bind one metric recorded by the active stage."""
    if isinstance(spec.signature, MetricSignature):
        raise MetricError("bound signature requires verified metric inputs")
    if is_recomputed_metric(spec):
        raise MetricError("metric handle cannot bind a recomputed metric")
    validate_metric_definition(repository_root, spec)
    implementation = load_metric_object(
        repository_root.resolve() / spec.implementation.path,
        spec.implementation.symbol,
    )
    return MetricHandle(implementation, sink, context)


def compare_metric_values(
    recorded: float,
    recomputed: float,
    comparator: FloatComparator,
) -> bool:
    """Compare one recorded value with its recomputed value."""
    if comparator.mode == "exact":
        return recorded == recomputed
    if comparator.mode == "absolute":
        return math.isclose(
            recorded, recomputed, rel_tol=0, abs_tol=comparator.tolerance
        )
    return math.isclose(recorded, recomputed, rel_tol=comparator.tolerance, abs_tol=0)


class MeasurementSink:
    """Append synchronized Measurement rows owned by one active stage."""

    def __init__(
        self,
        path: Path,
        *,
        run_id: RunId,
        attempt_id: int,
        stage_id: StageId,
        metric_id: MetricId,
    ) -> None:
        """Set the measurement file and its run, attempt, stage and metric IDs."""
        self.path = path
        self.run_id = run_id
        self.attempt_id = attempt_id
        self.stage_id = stage_id
        self.metric_id = metric_id

    def append(
        self,
        value: float,
        *,
        measured_at: datetime | None = None,
        epoch: int | None = None,
        step: int | None = None,
    ) -> Measurement:
        """Construct, append, flush, and synchronize one measurement row."""
        measurement = Measurement(
            run_id=self.run_id,
            attempt_id=self.attempt_id,
            stage_id=self.stage_id,
            metric_id=self.metric_id,
            value=value,
            measured_at=datetime.now(UTC) if measured_at is None else measured_at,
            epoch=epoch,
            step=step,
        )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("ab") as handle:
            handle.write(measurement.model_dump_json().encode("utf-8") + b"\n")
            handle.flush()
            os.fsync(handle.fileno())
        return measurement


DecoratedMetricT = TypeVar(
    "DecoratedMetricT",
    bound=Callable[..., Any] | type[Any],
)

ObjectiveDirection = Literal["min", "max"]

DecoratedMetric = Callable[..., Any] | type[Any]


class MetricDraft(BaseModel, Generic[MetricConfigT]):
    """Hold one configured metric before protocol freezing."""

    model_config = ConfigDict(arbitrary_types_allowed=True, extra="forbid", frozen=True)

    implementation: DecoratedMetric
    config: MetricConfigT
    dependencies: tuple[MetricDependency, ...] = ()
    comparator: FloatComparator | None = None


class MetricObjectiveDraft(BaseModel):
    """Select one metric and its desired direction of improvement."""

    model_config = ConfigDict(arbitrary_types_allowed=True, extra="forbid", frozen=True)

    metric: MetricDraft[Any]
    direction: ObjectiveDirection


class MetricCriterionDraft(BaseModel):
    """Apply one optional threshold to a configured metric."""

    model_config = ConfigDict(arbitrary_types_allowed=True, extra="forbid", frozen=True)

    metric: MetricDraft[Any]
    comparison: Literal["ge", "le"]
    threshold: float = Field(allow_inf_nan=False)


def measure(
    implementation: DecoratedMetric,
    *,
    config: MetricConfigT | None = None,
    dependencies: tuple[MetricDependency, ...] = (),
    comparator: FloatComparator | None = None,
) -> MetricDraft[MetricConfigT | MetricConfig]:
    """Configure one decorated metric for later freezing."""
    definition = metric_definition(implementation)
    selected_config = MetricConfig() if config is None else config
    _validate_metric_lifecycle(definition.mode, dependencies, comparator, MetricError)
    return MetricDraft(
        implementation=implementation,
        config=selected_config,
        dependencies=dependencies,
        comparator=comparator,
    )


def is_recomputed_metric(metric: MetricSpec | MetricDraft[Any]) -> bool:
    """Return whether VIPER recomputes this metric from declared files."""
    return bool(metric.dependencies)


def min(metric: MetricDraft[Any]) -> MetricObjectiveDraft:
    """Make one configured metric a minimization objective."""
    return MetricObjectiveDraft(metric=metric, direction="min")


def max(metric: MetricDraft[Any]) -> MetricObjectiveDraft:
    """Make one configured metric a maximization objective."""
    return MetricObjectiveDraft(metric=metric, direction="max")


def invoke_metric(
    implementation: Callable[..., Any],
    context: MetricContext[Any],
    *args: Any,
    **kwargs: Any,
) -> float:
    """Invoke one stateless metric with its frozen context first."""
    return float(implementation(context, *args, **kwargs))


class MetricObjectiveSpec(ProtocolModel):
    """Persist one objective metric and its direction of improvement."""

    metric_id: MetricId
    direction: ObjectiveDirection
