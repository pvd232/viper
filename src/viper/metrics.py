"""Define workspace metric authoring, invocation, comparison, and measurement."""

from __future__ import annotations

import importlib.util
import inspect
import math
import os
import re
import struct
import sys
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Generic, Literal, TypeVar, cast, overload

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    model_validator,
)

from ._entity_probe import Probe
from ._metric_call import (
    Observation,
    PortableObservation,
    _Preview,
    execute_bound,
    inspect_metric,
    prepare,
    selected_rows,
    stateful_observation,
)
from ._metric_signature import (
    ArraySignature,
    JointRule,
    MetricSignature,
    Signature,
    check_assignments,
    derive,
)
from ._ontology import ArtifactRef, Recording, Result
from ._portable_types import Binary64
from ._schema import (
    ProtocolModel,
)
from .artifact_values import InputValue, ReadInputs
from .config import ConfigTypeRef, MetricConfig
from .ids import HumanId, MetricId, RunId, StageId
from .references import CallableRef, ResolvedFileRef, mismatch
from .roles import DataRole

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

    @model_validator(mode="after")
    def validate_lifecycle(self) -> MetricSpec:
        """Match the implementation mode with its runtime configuration."""
        _validate_metric_lifecycle(
            self.mode, self.dependencies, self.comparator, ValueError
        )
        if self.dependencies:
            if not isinstance(self.signature, ArraySignature):
                raise ValueError("VR-ENTRY: recomputation requires named dependencies")
            validate_dependencies(self.signature, self.dependencies)
        if (self.mode == "stateful") != (self.signature == "stateful"):
            raise ValueError("metric mode conflicts with signature")
        return self


def validate_dependencies(
    signature: ArraySignature, dependencies: tuple[MetricDependency, ...]
) -> None:
    """Bind every authenticated source exactly once by parameter name."""
    names = tuple(dep.name for dep in dependencies)
    required = set(signature.names)
    if "config" in signature.keyword_only:
        required.remove("config")
    if (
        len(set(names)) != len(names)
        or set(names) != required
        or signature.positional_only
    ):
        raise ValueError(
            "VR-ENTRY: dependency names must match unique keyword-bindable parameters"
        )


class ResolvedMetricDependency(ProtocolModel):
    """Bind one metric dependency to its exact persisted files."""

    dependency: MetricDependency
    files: tuple[ResolvedFileRef, ...] = Field(min_length=1)


def _finite(bits: int) -> int:
    if (bits >> 52) & 0x7FF == 0x7FF:
        raise ValueError("native measurements must be finite")
    return bits


FiniteBinary64 = Annotated[Binary64, AfterValidator(_finite)]
RecordedMetric = Result[
    Recording, Annotated[tuple[tuple[str, FiniteBinary64], ...], Field(min_length=1)]
]
_named = TypeAdapter(tuple[MetricId, ArtifactRef, Observation])


def named_record(
    row: RecordedMetric,
) -> tuple[MetricId, ArtifactRef, Observation] | None:
    """A named observation carries its metric ID separately from the field names."""
    raw = row.producer.evidence
    return _named.validate_json(raw) if raw and raw.startswith("[") else None


def recorded_id(row: RecordedMetric) -> MetricId:
    """Read the declaration ID for a scalar or a group of named fields."""
    named = named_record(row)
    return named[0] if named else row.fields[0][0]


def recorded_value(row: RecordedMetric) -> float:
    """Decode exactly one native scalar, including the sign of zero."""
    if len(row.fields) != 1:
        raise ValueError("select one named metric field")
    return struct.unpack(">d", row.fields[0][1].to_bytes(8, "big"))[0]


_observation = TypeAdapter(Observation)


def recorded_observation(row: RecordedMetric) -> Observation | None:
    """Read the typed route receipt carried by this producing call."""
    data = row.producer.evidence
    named = named_record(row)
    if named:
        return named[2]
    return None if data is None else _observation.validate_json(data)


def check_recording(result: Result[Any, Any]) -> None:
    """Check the scalar against the typed observation before exposing a result."""
    row = cast(RecordedMetric, result)
    named = named_record(row)
    if named:
        _, ref, obs = named
        if ref.selector or obs.fields != tuple(k for k, _ in row.fields):
            raise ValueError("invalid named recording")
        if isinstance(obs, PortableObservation) and row.fields != obs.words:
            raise ValueError("recorded values differ from the verified result")
        return
    if len(row.fields) != 1:
        raise ValueError("named recordings require result evidence")
    TypeAdapter(MetricId).validate_python(row.fields[0][0])
    observation = recorded_observation(row)
    if observation is None:
        return
    if observation.fields != ("value",) or len(row.fields) != 1:
        raise ValueError("VR-NATIVE: measurement requires a scalar observation")
    if isinstance(observation, PortableObservation):
        observation.check_scalar(recorded_value(row))


class MetricError(RuntimeError):
    """Report an invalid metric definition, invocation, or result."""


@dataclass(frozen=True, slots=True)
class _MetricInputs(Generic[MetricConfigT]):
    """Supply read-only values and frozen config to one metric invocation."""

    config: MetricConfigT
    inputs: Mapping[str, InputValue] = field(default_factory=dict)
    artifacts: Mapping[str, InputValue] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "inputs", ReadInputs(self.inputs))
        object.__setattr__(self, "artifacts", ReadInputs(self.artifacts))


@dataclass(frozen=True)
class MetricDefinition:
    """Store authoring metadata attached to one metric implementation."""

    metric_id: MetricId
    mode: MetricMode
    joint: JointRule | None


MetricCallable = Callable[..., float]
Decorated = TypeVar("Decorated", bound=Callable[..., Any] | type[Any])


@overload
def metric(implementation: Decorated, /) -> Decorated: ...


@overload
def metric(
    *,
    metric_id: MetricId | None = None,
    joint: JointRule | None = None,
) -> Callable[[Decorated], Decorated]: ...


def metric(
    implementation: Decorated | None = None,
    /,
    *,
    metric_id: MetricId | None = None,
    joint: JointRule | None = None,
) -> Decorated | Callable[[Decorated], Decorated]:
    """Declare a metric by decorating a function or StatefulMetric subclass.

    Use @metric for ordinary declarations. An explicit metric_id preserves an
    established persisted identifier across renames.
    """

    def decorate(value: Decorated) -> Decorated:
        if hasattr(value, "__viper_metric__"):
            raise MetricError("duplicate metric signature declaration")
        stateful = inspect.isclass(value) and issubclass(value, StatefulMetric)
        if not (stateful or inspect.isfunction(value)):
            raise MetricError("expected a metric function or StatefulMetric subclass")
        if stateful and joint is not None:
            raise MetricError("stateful signature excludes entity roles")
        lifecycle: MetricMode = "stateful" if stateful else "stateless"
        name = value.__name__
        if stateful:
            name = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", name)
            name = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name).lower()
        selected = TypeAdapter(MetricId).validate_python(
            name if metric_id is None else metric_id
        )
        definition = MetricDefinition(selected, lifecycle, joint)
        setattr(value, "__viper_metric__", definition)
        return value

    return decorate if implementation is None else decorate(implementation)


class StatefulMetric(ABC, Generic[MetricConfigT]):
    """Accumulate metric state under one frozen invocation context."""

    def __init__(self) -> None:
        """Subclasses may request a frozen keyword-only config."""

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


def _constructor_kind(
    implementation: DecoratedMetric,
) -> Literal["empty", "configured"]:
    """Resolve one accumulator constructor before running any user code."""
    parameters = tuple(
        inspect.signature(implementation, follow_wrapped=False).parameters.values()
    )
    if not parameters:
        return "empty"
    if len(parameters) == 1:
        param = parameters[0]
        if param.name == "config" and param.kind == inspect.Parameter.KEYWORD_ONLY:
            return "configured"
    raise MetricError("stateful metric signature permits only keyword-only config")


def freeze_signature(
    root: Path, implementation: CallableRef, fn: DecoratedMetric
) -> Signature:
    """Freeze the actual declaration independently of any supplied bindings."""
    definition = metric_definition(fn)
    if definition.mode == "stateful":
        _constructor_kind(fn)
        return "stateful"
    try:
        return derive(root, fn, implementation, definition.joint)
    except (TypeError, ValueError, OSError) as exc:
        raise MetricError(f"metric signature: {exc}") from exc


def validate_assignments(
    root: Path,
    spec: MetricSpec,
    fn: DecoratedMetric,
    requests: tuple[tuple[tuple[str, int], ...], ...],
    probe: Probe,
) -> None:
    """Check the callable once and submit every ordered assignment together."""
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
        check_assignments(probe, frozen, actual, requests)
    except ValueError as exc:
        raise MetricError("metric signature rejects assignment") from exc


def validate_metric_definition(
    repository_root: Path, spec: MetricSpec, *, committed_source: bytes | None = None
) -> None:
    """Match a metric to its frozen identity and any supplied committed source."""
    _validated_metric(repository_root, spec, committed_source=committed_source)


def _stage_declaration(
    stage: Callable[..., Any] | None, path: Path, symbol: str
) -> DecoratedMetric | None:
    """Resolve the actual declaration from the stage's verified module closure."""
    if stage is None:
        return None
    modules = getattr(stage, "__viper_workspace_modules__", {})
    scopes = (stage.__globals__, *(vars(module) for module in modules.values()))
    declarations: dict[int, DecoratedMetric] = {}
    for scope in scopes:
        source = scope.get("__file__")
        if not source or Path(source).resolve() != path:
            continue
        value = scope.get(symbol)
        if (
            not (inspect.isfunction(value) or inspect.isclass(value))
            or value.__module__ != scope["__name__"]
            or value.__qualname__ != symbol
        ):
            raise MetricError("stage metric differs from the pinned declaration")
        declarations[id(value)] = value
    if len(declarations) > 1:
        raise MetricError("ambiguous stage metric imports")
    return next(iter(declarations.values()), None)


def _validated_metric(
    repository_root: Path,
    spec: MetricSpec,
    *,
    committed_source: bytes | None = None,
    stage_function: Callable[..., Any] | None = None,
) -> DecoratedMetric:
    """Return the same loaded object that passed the declaration checks."""
    path = repository_root.resolve() / spec.implementation.path
    raw = path.read_bytes()
    if difference := mismatch(
        raw, spec.implementation.bytes, spec.implementation.sha256
    ):
        raise MetricError(f"metric implementation {difference[0]} differs")
    if committed_source is not None and raw != committed_source:
        raise MetricError("metric implementation differs from committed source")
    implementation = _stage_declaration(
        stage_function, path, spec.implementation.symbol
    )
    if implementation is None:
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
        raise MetricError("VR-ENTRY: metric signature differs from MetricSpec")
    return implementation


def _with_config(
    signature: inspect.Signature, config: MetricConfig, kwargs: dict[str, Any]
) -> dict[str, Any]:
    """Reserve only explicit keyword-only config parameters for the frozen value."""
    param = signature.parameters.get("config")
    if param is None or param.kind != inspect.Parameter.KEYWORD_ONLY:
        return kwargs
    if "config" in kwargs:
        raise MetricError("VR-ENTRY: metric config is frozen by measure")
    return {**kwargs, "config": config}


class MetricHandle:
    """Bind one stage-recorded metric, context, and measurement sink."""

    def __init__(
        self,
        implementation: Callable[..., Any] | type[Any],
        sink: MeasurementSink,
        context: _MetricInputs[Any],
        signature: Signature | None = None,
    ) -> None:
        """Instantiate a stateful metric or retain one stateless function."""
        self._implementation = implementation
        self._check_entry: Callable[[], None] | None = None
        self._sink = sink
        self._bound: StatefulMetric[Any] | tuple[Callable[..., Any], _MetricInputs[Any]]
        if inspect.isclass(implementation):
            if not issubclass(implementation, StatefulMetric):
                raise MetricError("stateful metric class must subclass StatefulMetric")
            constructor = _constructor_kind(implementation)
            if constructor == "configured":
                self._bound = implementation(config=context.config)
            else:
                self._bound = implementation()
        else:
            self._bound = (implementation, context)

    def update(self, *args: Any, **kwargs: Any) -> None:
        """Advance one stateful metric with a stage observation."""
        if isinstance(self._bound, tuple):
            raise MetricError("stateless metric handles do not support update")
        self._bound.update(*args, **kwargs)

    def record(
        self,
        *args: Any,
        epoch: int | None = None,
        step: int | None = None,
        **kwargs: Any,
    ) -> RecordedMetric | ArtifactRef:
        """Record one scalar observation or a published set of named fields."""
        if self._check_entry is not None:
            self._check_entry()
        if isinstance(self._bound, StatefulMetric):
            if args or kwargs:
                raise MetricError("stateful metric record uses accumulated state only")
            observation = stateful_observation(self._bound.compute, ())
            value = self._bound.compute()
        else:
            fn, context = self._bound
            signature = inspect.signature(fn, follow_wrapped=False)

            kwargs = _with_config(signature, context.config, kwargs)
            try:
                signature.bind(*args, **kwargs)
            except TypeError as exc:
                raise MetricError("VR-ENTRY: invalid signature binding") from exc
            plan = prepare(fn, args, kwargs)
            if plan.expression is not None and plan.expression.trace.named:
                from ._metric_records import publish  # noqa: PLC0415

                ref, result = execute_bound(
                    plan,
                    publish=lambda p, owner: publish(
                        p,
                        owner,
                        include_result=True,
                        stage=self._sink.coordinates(epoch, step),
                    ),
                )
                self._sink.append_fields(ref, result, epoch=epoch, step=step)
                return ref
            result = execute_bound(plan)
            if result.evidence.fields != ("value",) or result.named:
                from ._metric_records import native  # noqa: PLC0415

                ref = native(result, stage=self._sink.coordinates(epoch, step))
                self._sink.append_fields(ref, result, epoch=epoch, step=step)
                return ref
            value, observation = result.value, result.evidence
        return self._sink.append(value, epoch=epoch, step=step, observation=observation)


def bind_stage_metric(
    repository_root: Path,
    spec: MetricSpec,
    sink: MeasurementSink,
    context: _MetricInputs[Any],
    *,
    stage_function: Callable[..., Any] | None = None,
) -> MetricHandle:
    """Validate and bind one metric recorded by the active stage."""
    if isinstance(spec.signature, MetricSignature):
        raise MetricError("bound signature requires verified metric inputs")
    if is_recomputed_metric(spec):
        raise MetricError("metric handle cannot bind a recomputed metric")
    implementation = _validated_metric(
        repository_root, spec, stage_function=stage_function
    )
    handle = MetricHandle(implementation, sink, context, spec.signature)
    if isinstance(spec.signature, ArraySignature):
        code = implementation.__code__
        path = repository_root.resolve() / spec.implementation.path

        def check_entry() -> None:
            if (
                implementation.__code__ is not code
                or mismatch(
                    path.read_bytes(),
                    spec.implementation.bytes,
                    spec.implementation.sha256,
                )
                or freeze_signature(
                    repository_root, spec.implementation, implementation
                )
                != spec.signature
            ):
                raise MetricError("VR-ENTRY: stage metric changed after binding")

        handle._check_entry = check_entry
    return handle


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
    """Append synchronized RecordedMetric rows owned by one active stage."""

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
        observation: Observation | None = None,
        epoch: int | None = None,
        step: int | None = None,
    ) -> RecordedMetric:
        """Construct, append, flush, and synchronize one measurement row."""
        measurement = RecordedMetric(
            producer=Recording(
                run_id=self.run_id,
                attempt_id=self.attempt_id,
                stage_id=self.stage_id,
                measured_at=datetime.now(UTC) if measured_at is None else measured_at,
                epoch=epoch,
                step=step,
                evidence=observation.model_dump_json() if observation else None,
            ),
            fields=((self.metric_id, int.from_bytes(struct.pack(">d", value), "big")),),
        )
        return self._write(measurement)

    def coordinates(self, epoch, step):
        """Keep stage ownership separate from the calculated field names."""
        return self.run_id, self.attempt_id, self.stage_id, self.metric_id, epoch, step

    def append_fields(self, ref, result, *, epoch, step):
        """Retain the complete authorized occurrence, including singleton names."""
        observation = result.evidence
        return self._write(
            RecordedMetric(
                producer=Recording(
                    run_id=self.run_id,
                    attempt_id=self.attempt_id,
                    stage_id=self.stage_id,
                    epoch=epoch,
                    step=step,
                    measured_at=datetime.now(UTC),
                    evidence=_named.dump_json(
                        (self.metric_id, ref, observation)
                    ).decode(),
                ),
                fields=tuple(
                    (k, int.from_bytes(struct.pack(">d", x), "big"))
                    for k, x in result.fields
                ),
            )
        )

    def _write(self, measurement: RecordedMetric) -> RecordedMetric:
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
    context: _MetricInputs[Any],
    *args: Any,
    **kwargs: Any,
) -> float:
    """Bind the approved file values to arguments without exposing their storage."""
    signature = inspect.signature(implementation, follow_wrapped=False)
    bindings = {}
    for values in (context.inputs, context.artifacts):
        for name in values:
            if name in bindings or name in kwargs:
                raise MetricError("VR-ENTRY: ambiguous metric dependency")
            bindings[name] = values[name]
    arguments = _with_config(signature, context.config, {**bindings, **kwargs})
    signature.bind(*args, **arguments)
    return float(implementation(*args, **arguments))


class MetricObjectiveSpec(ProtocolModel):
    """Persist one objective metric and its direction of improvement."""

    metric_id: MetricId
    direction: ObjectiveDirection


def compile(fn, /, *args, **kwargs):
    """Inspect a reusable stateless calculation without recording an occurrence."""
    inspect_metric(fn)
    return _Preview(prepare(fn, args, kwargs, reusable=True))


def evaluate(fn, /, *args, **kwargs):
    """Evaluate once and return the published result reference."""
    from . import _metric_records as records  # noqa: PLC0415

    reuse = isinstance(fn, _Preview)
    if reuse:
        if args or kwargs:
            raise MetricError("cannot rebind a compiled plan")
        plan = fn._plan
    else:
        inspect_metric(fn)
        plan = prepare(fn, args, kwargs)
    if plan.expression is None:
        records.require_workspace()
    answer = execute_bound(plan, reusable=reuse, publish=records.publish)
    return answer if isinstance(answer, ArtifactRef) else records.native(answer)


def load(ref):
    """Read a stored metric without executing the original function."""
    from ._metric_records import load as resolve  # noqa: PLC0415

    return resolve(ref)


def audit(ref):
    """Perform a new independent verification of a recorded calculation."""
    from ._metric_records import audit as verify  # noqa: PLC0415

    return verify(ref)


def select_rows(rows, *, columns, selections, source):
    """Bind original positions to immutable little-endian float32 rows from an adapter.

    A selection carries its source occurrence. Each metric call rechecks both
    the row selection and its payload. Ordinary arrays keep native semantics.
    """
    return selected_rows(rows, columns, selections, source)
