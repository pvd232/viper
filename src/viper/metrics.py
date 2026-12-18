"""Declare metrics, record stage measurements and replay certified calculations."""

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

from . import _methods
from ._deferred import _metric_records
from ._deferred import _metric_records as records
from ._entity_probe import Probe
from ._metric_call import (
    Observation,
    PortableObservation,
    SpecificationObservation,
    _Preview,
    _Rows,
    execute_bound,
    inspect_metric,
    observed_scalar,
    prepare,
    project_result,
    selected_rows,
    snapshot_inputs,
    stateful_observation,
)
from ._metric_call import Result as _Evaluation
from ._metric_signature import (
    ArraySignature,
    JointRule,
    MetricSignature,
    Signature,
    SpecificationBinding,
    check_assignments,
    check_source,
    derive,
    registered_implementation,
    registered_signature,
)
from ._modules import execute_source
from ._ontology import ArtifactRef, Recording, Result, VerificationResult, _Result
from ._portable_types import Binary64
from ._project_lean import ProjectPlan
from ._rate_compiler import RatePlan
from ._rate_compiler import check as check_rates
from ._rational_spec import RationalPlan
from ._rational_spec import check as check_rational
from ._registered import RegisteredPlan
from ._schema import (
    ProtocolModel,
)
from .artifact_values import InputValue, ReadInputs
from .config import ConfigTypeRef, MetricConfig
from .ids import HumanId, MetricId, RunId, StageId
from .references import CallableRef, ResolvedFileRef, mismatch
from .roles import DataRole
from .specifications import BooleanRates, LeanDefinition, RationalSpec, verify_projects

mean_squared_error = _methods.mean_squared_error
silhouette_score = _methods.silhouette_score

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
        if (
            isinstance(self.signature, ArraySignature)
            and self.signature.specification is not None
            and (self.dependencies or self.config != MetricConfig())
        ):
            raise ValueError("proof-bound metrics take only their declared operands")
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
RecordedMetric = _Result[
    Recording, Annotated[tuple[tuple[str, FiniteBinary64], ...], Field(min_length=1)]
]


class _StageRecording(ProtocolModel):
    """Bind the ordered observation to the exact result returned to its caller."""

    metric_id: MetricId
    ref: ArtifactRef
    observation: Observation
    position: int = Field(strict=True, ge=0)
    named: bool = Field(strict=True)


def stage_recording(row: RecordedMetric) -> _StageRecording | None:
    """Read the stage receipt independently of a recomputed file measurement."""
    raw = row.producer.evidence
    return _StageRecording.model_validate_json(raw) if raw is not None else None


def recorded_id(row: RecordedMetric) -> MetricId:
    """Read the declaration ID independently of its output fields."""
    entry = stage_recording(row)
    return entry.metric_id if entry else row.fields[0][0]


def recorded_value(row: RecordedMetric) -> float:
    """Decode exactly one native scalar, including the sign of zero."""
    if len(row.fields) != 1:
        raise ValueError("select one named metric field")
    return struct.unpack(">d", row.fields[0][1].to_bytes(8, "big"))[0]


def recorded_observation(row: RecordedMetric) -> Observation | None:
    """Read the observation associated with the saved stage occurrence."""
    entry = stage_recording(row)
    return entry.observation if entry else None


def check_recording(result: _Result[Any, Any]) -> None:
    """Validate every stage output and enforce the independent scalar shape."""
    row = cast(RecordedMetric, result)
    entry = stage_recording(row)
    if entry is None:
        if len(row.fields) != 1:
            raise ValueError("stage recordings require result evidence")
        TypeAdapter(MetricId).validate_python(row.fields[0][0])
        return
    obs = entry.observation
    if (
        entry.ref.selector
        or obs.fields != tuple(k for k, _ in row.fields)
        or (not entry.named and obs.fields != ("value",))
    ):
        raise ValueError("invalid stage recording")
    if (
        isinstance(obs, (PortableObservation, SpecificationObservation))
        and row.fields != obs.words
    ):
        raise ValueError("recorded values differ from the verified result")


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


_Specification = BooleanRates | RationalSpec | LeanDefinition | _methods.Computation


@dataclass(frozen=True)
class MetricDefinition:
    """Store authoring metadata attached to one metric implementation."""

    metric_id: MetricId
    mode: MetricMode
    joint: JointRule | None
    specification: _Specification | None = None

    requires: tuple[tuple[str, Callable[..., Any], str], ...] = ()
    same_result: tuple[str, ...] = ()


MetricCallable = Callable[..., float]
Decorated = TypeVar("Decorated", bound=Callable[..., Any] | type[Any])


@overload
def metric(implementation: Decorated, /) -> Decorated: ...


@overload
def metric(
    *,
    specification: _Specification | None = None,
    metric_id: MetricId | None = None,
    joint: JointRule | None = None,
    requires: Mapping[str, tuple[Callable[..., Any], str]] | None = None,
    same_result: tuple[str, ...] = (),
) -> Callable[[Decorated], Decorated]: ...


def metric(
    implementation: Decorated | None = None,
    /,
    *,
    specification: _Specification | None = None,
    metric_id: MetricId | None = None,
    joint: JointRule | None = None,
    requires: Mapping[str, tuple[Callable[..., Any], str]] | None = None,
    same_result: tuple[str, ...] = (),
) -> Decorated | Callable[[Decorated], Decorated]:
    """Declare a Python metric, optionally binding a mathematical specification.

    A project LeanDefinition on a Python function checks unsupported integer
    scalar and vector calls against Lean. An ellipsis body delegates directly to Lean.
    Rational specifications can require selected fields from prior results.
    """
    if specification is not None and joint is not None:
        raise TypeError("a Lean specification excludes joint entity rules")
    if (requires is not None or same_result) and type(
        specification
    ) is not RationalSpec:
        raise TypeError("source requirements need a rational receiving specification")
    if type(same_result) is not tuple:
        raise TypeError("same_result must be a tuple of input names")
    if specification is None:
        decorate = _declare(metric_id=metric_id, joint=joint, specification=None)
        return decorate if implementation is None else decorate(implementation)
    if implementation is not None:
        raise TypeError("configure the specification before applying the decorator")
    if isinstance(specification, RationalSpec):
        declared = {} if requires is None else dict(requires)
        if not declared.keys() <= set(specification.inputs):
            raise ValueError("required source refers to an unknown argument")
        bindings = []
        for name in specification.inputs:
            if name not in declared:
                continue
            fn, field_name = declared[name]
            if not callable(fn) or type(field_name) is not str or not field_name:
                raise TypeError("expected a computation and a field name")
            producer = metric_definition(fn).specification
            if producer is None or isinstance(producer, LeanDefinition):
                raise TypeError(
                    "required producer must have a Lean specification "
                    "eligible for certification"
                )
            bindings.append((name, fn, field_name))
        if same_result and (
            len(same_result) < 2
            or len(set(same_result)) != len(same_result)
            or not set(same_result) <= declared.keys()
        ):
            raise ValueError("same_result needs distinct required arguments")
        if same_result and len({declared[k][0] for k in same_result}) != 1:
            raise ValueError("same_result requires a single producer")
        _methods.check_name(specification.definition)
        return _declare(
            metric_id=metric_id,
            joint=None,
            specification=specification,
            requires=tuple(bindings),
            same_result=tuple(n for n in specification.inputs if n in same_result),
        )
    if isinstance(specification, (BooleanRates, LeanDefinition)):
        _methods.check_name(specification.definition)
    elif specification is not mean_squared_error:
        if _methods.registered(specification):
            raise TypeError("custom implementations require a supported Lean compiler")
        raise TypeError("unsupported metric specification")
    return _declare(metric_id=metric_id, joint=None, specification=specification)


# Retain the original spelling for existing experiments and import paths.
observation = metric


def _declare(
    *,
    metric_id: MetricId | None,
    joint: JointRule | None,
    specification: _Specification | None,
    requires: tuple[tuple[str, Callable[..., Any], str], ...] = (),
    same_result: tuple[str, ...] = (),
) -> Callable[[Decorated], Decorated]:
    """Attach a single validated declaration to a measurement implementation."""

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
        if specification is not None and (
            not isinstance(
                specification,
                (BooleanRates, RationalSpec, LeanDefinition, _methods.Computation),
            )
            or stateful
            or joint is not None
        ):
            raise MetricError("a Lean specification requires a stateless metric")
        _methods.check_name(name, selected)
        definition = MetricDefinition(
            selected, lifecycle, joint, specification, requires, same_result
        )
        setattr(value, "__viper_metric__", definition)
        return value

    return decorate


class StatefulMetric(ABC, Generic[MetricConfigT]):
    """Accumulate observations with update() and return a scalar from compute()."""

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
    return _load_metric_source(path, symbol, path.read_bytes())


def _load_metric_source(path: Path, symbol: str, raw: bytes) -> DecoratedMetric:
    """Load the same source bytes that passed the frozen identity checks."""
    module_name = f"_viper_metric_{path.stem}_{abs(hash(path.resolve()))}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise MetricError("metric module could not be loaded")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    execute_source(module, raw)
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
    if _methods.registered(implementation):
        return MetricDefinition(implementation.name, "stateless", None, implementation)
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


def _proof_binding(
    plan: RatePlan | RationalPlan | RegisteredPlan | ProjectPlan,
) -> SpecificationBinding:
    if isinstance(plan, ProjectPlan):
        return SpecificationBinding(
            kind="project-lean",
            definition=plan.spec.definition,
            specification_sha256=plan.spec.sha256,
            plan=plan.identity,
        )
    if isinstance(plan, RegisteredPlan):
        return SpecificationBinding(
            kind="registered",
            definition=plan.spec.specification,
            specification_sha256=plan.spec.sha256,
            plan=plan.identity,
        )
    return SpecificationBinding(
        kind="rational" if isinstance(plan, RationalPlan) else "boolean-rates",
        definition=plan.spec.definition,
        specification_sha256=plan.spec.sha256,
        plan=plan.identity,
    )


def _compile_specification(
    implementation: DecoratedMetric,
) -> RatePlan | RationalPlan | RegisteredPlan | ProjectPlan:
    # Only verified local functions may supply a plan. The callable itself is
    # the key so a matching display name cannot bypass compilation.
    session = _metric_records._sessions.get()
    key = ("plan", implementation)
    if session is not None and key in session:
        return session[key]
    plan = compile(implementation)
    if not isinstance(plan, (RatePlan, RationalPlan, RegisteredPlan, ProjectPlan)):
        raise MetricError("expected a checked Lean specification")
    if session is not None:
        session[key] = plan
    return plan


def verify_metric_projects(root: Path, *fns: DecoratedMetric) -> None:
    """Replay all workspace-owned Lean modules before compiling individual metrics."""
    specs = []
    for fn in fns:
        spec = metric_definition(fn).specification
        if isinstance(spec, (BooleanRates, RationalSpec, LeanDefinition)):
            if not spec.root.resolve().is_relative_to(root.resolve()):
                raise MetricError("Lean metric specification must be in the workspace")
            if not isinstance(spec, LeanDefinition):
                specs.append(spec)
    if specs:
        verify_projects(*specs)


def freeze_signature(
    root: Path, implementation: CallableRef, fn: DecoratedMetric
) -> Signature:
    """Freeze the actual declaration independently of any supplied bindings."""
    definition = metric_definition(fn)
    if definition.mode == "stateful":
        _constructor_kind(fn)
        return "stateful"
    try:
        binding = None
        if definition.specification is not None:
            if isinstance(
                definition.specification, (BooleanRates, RationalSpec, LeanDefinition)
            ) and not definition.specification.root.resolve().is_relative_to(
                root.resolve()
            ):
                raise MetricError("Lean metric specification must be in the workspace")
            binding = _proof_binding(_compile_specification(fn))
        if _methods.registered(fn):
            if binding is None or registered_implementation(implementation) is not fn:
                raise MetricError("registered computation identity differs")
            return registered_signature(fn, binding)
        return derive(root, fn, implementation, definition.joint, binding)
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
    return validate_metric_definitions(
        repository_root,
        spec,
        committed_source=committed_source,
        stage_function=stage_function,
    )[0]


def validate_metric_definitions(
    repository_root: Path,
    *specs: MetricSpec,
    committed_source: bytes | None = None,
    stage_function: Callable[..., Any] | None = None,
) -> tuple[DecoratedMetric, ...]:
    """Load declarations serially and replay their independent Lean modules together."""
    declarations = tuple(
        _load_declaration(repository_root, spec, committed_source, stage_function)
        for spec in specs
    )
    if len(declarations) > 1:
        verify_metric_projects(repository_root, *declarations)
    for spec, fn in zip(specs, declarations, strict=True):
        if freeze_signature(repository_root, spec.implementation, fn) != spec.signature:
            raise MetricError("VR-ENTRY: metric signature differs from MetricSpec")
    return declarations


def _load_declaration(
    repository_root: Path,
    spec: MetricSpec,
    committed_source: bytes | None,
    stage_function: Callable[..., Any] | None,
) -> DecoratedMetric:
    """Match each declaration to its source before invoking the Lean project."""
    registered = registered_implementation(spec.implementation)
    if registered is not None:
        if spec.metric_id != registered.name or spec.mode != "stateless":
            raise MetricError("registered computation differs from its declaration")
        return registered
    path = repository_root.resolve() / spec.implementation.path
    raw = path.read_bytes()
    if difference := mismatch(
        raw, spec.implementation.bytes, spec.implementation.sha256
    ):
        raise MetricError(f"metric implementation {difference[0]} differs")
    if committed_source is not None and raw != committed_source:
        raise MetricError("metric implementation differs from committed source")
    if spec.signature == "stateful":
        try:
            check_source(raw, spec.implementation, spec.signature)
        except (ValueError, SyntaxError) as exc:
            raise MetricError(f"metric signature: {exc}") from exc
    implementation = _stage_declaration(
        stage_function, path, spec.implementation.symbol
    )
    if implementation is None:
        implementation = _load_metric_source(path, spec.implementation.symbol, raw)
    definition = metric_definition(implementation)
    if definition.metric_id != spec.metric_id:
        raise MetricError("metric decorator ID differs from MetricSpec")
    if definition.mode != spec.mode:
        raise MetricError("metric decorator mode differs from MetricSpec")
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
    """Access a declared metric through context.metrics[function].

    Use log(value) for a scalar you already computed. Use evaluate(*inputs)
    to ask VIPER to compute and save the measurement. Both return a Result.
    """

    def __init__(
        self,
        implementation: Callable[..., Any] | type[Any],
        sink: MeasurementSink,
        context: _MetricInputs[Any],
        signature: Signature | None = None,
    ) -> None:
        """Instantiate a stateful metric or retain one stateless function."""
        self._implementation = implementation
        self._check_update: Callable[[], None] | None = None
        self._check_entry: Callable[[], None] | None = None
        self._sink = sink
        self._proof: RatePlan | RationalPlan | RegisteredPlan | ProjectPlan | None = (
            None
        )
        declaration = getattr(implementation, "__viper_metric__", None)
        if (
            _methods.registered(implementation)
            or getattr(declaration, "specification", None) is not None
        ):
            self._proof = _compile_specification(implementation)
        if signature is not None:
            expected = (
                signature.specification
                if isinstance(signature, ArraySignature)
                else None
            )
            actual = _proof_binding(self._proof) if self._proof else None
            if actual != expected:
                raise MetricError("metric differs from the frozen Lean specification")
        self._bound: StatefulMetric[Any] | tuple[Callable[..., Any], _MetricInputs[Any]]
        if inspect.isclass(implementation):
            if not issubclass(implementation, StatefulMetric):
                raise MetricError("stateful metric class must subclass StatefulMetric")
            constructor = _constructor_kind(implementation)
            if constructor == "configured":
                self._bound = cast(Callable[..., StatefulMetric[Any]], implementation)(
                    config=context.config
                )
            else:
                self._bound = implementation()
        else:
            self._bound = (implementation, context)

    def update(self, *args: Any, **kwargs: Any) -> None:
        """Advance one stateful metric with a stage observation."""
        if isinstance(self._bound, tuple):
            raise MetricError("stateless metric handles do not support update")
        if self._check_update is not None:
            self._check_update()
        self._bound.update(*args, **kwargs)

    def log(
        self,
        value: Any,
        *,
        epoch: int | None = None,
        step: int | None = None,
    ) -> Result:
        """Save a scalar you already computed, such as a training loss.

        VIPER reads the value without calling the metric or retaining the
        gradient graph. The result has native status and reason "observed".
        Read result.value immediately or use metrics.load(result.ref) later.
        """
        if self._proof is not None:
            raise MetricError("proof-bound metrics require evaluate instead of log")
        if isinstance(self._bound, StatefulMetric):
            raise MetricError("use update and evaluate for an accumulated metric")
        if self._check_entry is not None:
            self._check_entry()
        stamp = self._sink.stamp(epoch, step)
        return self._publish_native(observed_scalar(value), stamp)

    def evaluate(
        self,
        *args: Any,
        epoch: int | None = None,
        step: int | None = None,
        require_certified: bool = False,
        **kwargs: Any,
    ) -> Result:
        """Compute and save a stage measurement, then return it for immediate use.

        Read result.value for a scalar or result["score"] for a named field.
        Use metrics.load(result.ref) to reopen the same occurrence later.
        Set require_certified=True to reject unsupported calls before native
        execution. For an accumulator, call update() for each batch and then
        evaluate() without inputs to read the accumulated value.
        """
        if type(require_certified) is not bool:
            raise TypeError("require_certified must be a bool")
        if self._check_entry is not None:
            self._check_entry()
        stamp = self._sink.stamp(epoch, step)
        if isinstance(self._bound, StatefulMetric):
            if require_certified:
                raise MetricError("stateful metrics require native evaluation")
            if args or kwargs:
                raise MetricError("stateful metrics evaluate accumulated state only")
            observation = stateful_observation(self._bound.compute, ())
            value = float(self._bound.compute())
            if not math.isfinite(value):
                raise MetricError("stateful measurements must be finite")
            return self._publish_native(
                _Evaluation((("value", value),), observation), stamp
            )

        fn, context = self._bound
        if not _methods.registered(fn):
            signature = inspect.signature(fn, follow_wrapped=False)
            kwargs = _with_config(signature, context.config, kwargs)
            try:
                signature.bind(*args, **kwargs)
            except TypeError as exc:
                raise MetricError("VR-ENTRY: invalid signature binding") from exc
        project = None
        if isinstance(self._proof, ProjectPlan):
            project = self._proof
            if require_certified:
                raise MetricError("certification required: unverified_lean")
            if project.python_sha256 is None:
                return self._publish_native(
                    project_result(project, args, kwargs), stamp
                )
            project.argument(*args, **kwargs)
        elif self._proof is not None:
            named = self._proof.fields != ("value",)
            measurement, result = self._proof.evaluate_stage(
                args, kwargs, self._sink.coordinates(stamp, named)
            )
            self._sink.append_result(measurement.ref, result, stamp, named)
            return measurement
        if require_certified:
            args, kwargs = snapshot_inputs(args, kwargs)
        plan = prepare(fn, args, kwargs)
        if plan.expression is None:
            if require_certified:
                raise MetricError(f"certification required: {plan.reason}")
            return self._publish_native(execute_bound(plan, fallback=project), stamp)

        named = plan.expression.trace.named
        coordinates = self._sink.coordinates(stamp, named)
        measurement, result = execute_bound(
            plan,
            publish=lambda p, owner: records.publish(
                p, owner, include_result=True, stage=coordinates
            ),
        )
        self._sink.append_result(measurement.ref, result, stamp, named)
        return measurement

    def _publish_native(self, result: _Evaluation, stamp: Recording) -> Result:

        measurement = records.native(
            result,
            stage=self._sink.coordinates(stamp, result.named),
            include_result=True,
        )
        self._sink.append_result(measurement.ref, result, stamp, result.named)
        return measurement


def bind_stage_metric(
    repository_root: Path,
    spec: MetricSpec,
    sink: MeasurementSink,
    context: _MetricInputs[Any],
    *,
    stage_function: Callable[..., Any] | None = None,
) -> MetricHandle:
    """Validate and bind one metric recorded by the active stage."""
    return bind_stage_metrics(
        repository_root, (spec, sink, context), stage_function=stage_function
    )[0]


def bind_stage_metrics(
    repository_root: Path,
    *jobs: tuple[MetricSpec, MeasurementSink, _MetricInputs[Any]],
    stage_function: Callable[..., Any] | None = None,
) -> tuple[MetricHandle, ...]:
    """Bind checked functions in stage order before entering the file boundary."""
    specs = tuple(job[0] for job in jobs)
    for spec in specs:
        if isinstance(spec.signature, MetricSignature):
            raise MetricError("bound signature requires verified metric inputs")
        if is_recomputed_metric(spec):
            raise MetricError("metric handle cannot bind a recomputed metric")
    declarations = validate_metric_definitions(
        repository_root, *specs, stage_function=stage_function
    )
    return tuple(
        _bind_validated_metric(repository_root, fn, *job)
        for fn, job in zip(declarations, jobs, strict=True)
    )


def _bind_validated_metric(
    repository_root: Path,
    implementation: DecoratedMetric,
    spec: MetricSpec,
    sink: MeasurementSink,
    context: _MetricInputs[Any],
) -> MetricHandle:
    if _methods.registered(implementation):
        handle = MetricHandle(implementation, sink, context, spec.signature)
        pinned = handle._proof

        def check_registered() -> None:
            if (
                handle._proof is not pinned
                or pinned is None
                or not _methods.registered(implementation)
                or handle._implementation is not implementation
                or implementation.name != spec.metric_id
                or registered_signature(implementation, _proof_binding(pinned))
                != spec.signature
            ):
                raise MetricError("registered computation changed after binding")

        handle._check_entry = check_registered
        return handle
    path = repository_root.resolve() / spec.implementation.path
    if spec.signature == "stateful":
        if not inspect.isclass(implementation) or not issubclass(
            implementation, StatefulMetric
        ):
            raise MetricError("stateful metric requires an accumulator class")
        update, compute = implementation.update, implementation.compute
        update_code, compute_code = update.__code__, compute.__code__
    else:
        code = implementation.__code__
    declaration = metric_definition(implementation)
    handle = MetricHandle(implementation, sink, context, spec.signature)
    proof = handle._proof
    if spec.signature == "stateful":
        state = cast(StatefulMetric[Any], handle._bound)

        def check_methods() -> None:
            # Identity checks only. Training updates never read files or serialize.
            if (
                getattr(state.update, "__func__", None) is not update
                or getattr(state.compute, "__func__", None) is not compute
                or update.__code__ is not update_code
                or compute.__code__ is not compute_code
            ):
                raise MetricError("VR-ENTRY: stage metric changed after binding")

        handle._check_update = check_methods

    def check_entry() -> None:
        if spec.signature == "stateful":
            check_methods()
        elif (
            implementation.__code__ is not code
            or implementation.__name__ != spec.implementation.symbol
        ):
            raise MetricError("VR-ENTRY: stage metric changed after binding")
        if (
            metric_definition(implementation) is not declaration
            or handle._proof is not proof
            or declaration.metric_id != spec.metric_id
            or mismatch(
                path.read_bytes(), spec.implementation.bytes, spec.implementation.sha256
            )
        ):
            raise MetricError("VR-ENTRY: stage metric changed after binding")
        # Precompiled proof plans run within the stage file boundary. Check the
        # live Python signature there without launching Lean or opening its files.
        if proof is not None:
            if declaration.specification is not proof.spec:
                raise MetricError("VR-ENTRY: stage specification changed after binding")
            actual = derive(
                repository_root,
                implementation,
                spec.implementation,
                declaration.joint,
                _proof_binding(proof),
            )
        else:
            actual = freeze_signature(
                repository_root, spec.implementation, implementation
            )
        if actual != spec.signature:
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


def recording_coordinates(
    stamp: Recording, metric_id: MetricId, position: int, named: bool
) -> tuple[Any, ...]:
    """Identify the exact stage observation independent of its storage location."""
    return (
        stamp.run_id,
        stamp.attempt_id,
        stamp.stage_id,
        metric_id,
        position,
        stamp.epoch,
        stamp.step,
        stamp.measured_at.isoformat(),
        named,
    )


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
        self._position = 0

    def append(
        self,
        value: float,
        *,
        measured_at: datetime | None = None,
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
            ),
            fields=((self.metric_id, int.from_bytes(struct.pack(">d", value), "big")),),
        )
        return self._write(measurement)

    def stamp(self, epoch: int | None, step: int | None) -> Recording:
        """Validate coordinates before dispatch and bind a single timestamp."""
        return Recording(
            run_id=self.run_id,
            attempt_id=self.attempt_id,
            stage_id=self.stage_id,
            epoch=epoch,
            step=step,
            measured_at=datetime.now(UTC),
        )

    def coordinates(self, stamp: Recording, named: bool) -> tuple[Any, ...]:
        """Include original position even when time, value and step repeat."""
        return recording_coordinates(stamp, self.metric_id, self._position, named)

    def append_result(
        self, ref: ArtifactRef, result: _Evaluation, stamp: Recording, named: bool
    ) -> ArtifactRef:
        """Use one receipt format for scalars, accumulators and named outputs."""
        entry = _StageRecording(
            metric_id=self.metric_id,
            ref=ref,
            observation=result.evidence,
            position=self._position,
            named=named,
        )
        self._write(
            RecordedMetric(
                producer=stamp.model_copy(update={"evidence": entry.model_dump_json()}),
                fields=tuple(
                    (key, int.from_bytes(struct.pack(">d", x), "big"))
                    for key, x in result.fields
                ),
            )
        )
        self._position += 1
        return ref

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
    """Configure a decorated metric for a stage or a file-based evaluation."""
    definition = metric_definition(implementation)
    if definition.specification is not None and (
        dependencies
        or comparator is not None
        or (config is not None and config != MetricConfig())
    ):
        raise MetricError("proof-bound metrics take only their declared operands")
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


def compile(
    fn: Callable[..., Any], /, *args: Any, **kwargs: Any
) -> _Preview | RatePlan | RationalPlan | RegisteredPlan | ProjectPlan:
    """Inspect a function and bind its inputs for repeated evaluation.

    Check plan.eligible and plan.reason before calling metrics.evaluate(plan).
    Compilation alone records no measurement. A Boolean rate specification
    also supports compile(fn) without data. Its plan.evaluate(left, right)
    returns a verified Result or None for the empty population.
    """
    spec = getattr(getattr(fn, "__viper_metric__", None), "specification", None)
    if _methods.registered(fn) or _methods.registered(spec):
        if args or kwargs:
            raise MetricError("bind registered inputs when evaluating the computation")
        return RegisteredPlan.compile(fn)
    inspect_metric(fn)
    if isinstance(spec, LeanDefinition):
        if args or kwargs:
            raise MetricError("bind project inputs through context.evaluate")
        return ProjectPlan.bind(fn, spec)
    if isinstance(spec, RationalSpec):
        return check_rational(fn, *args, **kwargs)
    if spec is not None:
        return check_rates(fn, *args, **kwargs)
    return _Preview(prepare(fn, args, kwargs, reusable=True))


def compile_many(
    *fns: Callable[..., Any],
) -> tuple[RatePlan | RationalPlan | RegisteredPlan | ProjectPlan, ...]:
    """Compile proof-bound metrics in argument order, sharing Lean project replay."""
    specs = []
    for fn in fns:
        if _methods.registered(fn):
            continue
        inspect_metric(fn)
        spec = metric_definition(fn).specification
        if spec is None:
            raise MetricError(
                "compile_many requires a Lean specification for each metric"
            )
        if isinstance(spec, (BooleanRates, RationalSpec)):
            specs.append(spec)
    if specs:
        verify_projects(*specs)
    return tuple(_compile_specification(fn) for fn in fns)


def evaluate(
    fn: Callable[..., Any]
    | _Preview
    | RatePlan
    | RationalPlan
    | RegisteredPlan
    | ProjectPlan,
    /,
    *args: Any,
    **kwargs: Any,
) -> ArtifactRef:
    """Evaluate a function with inputs or a previously compiled plan.

    Pass the returned reference to metrics.load() to read the measurement.
    A compiled plan already binds its inputs.
    """
    if (
        callable(fn)
        and getattr(getattr(fn, "__viper_metric__", None), "specification", None)
        is not None
    ):
        fn = compile(fn)
    if isinstance(fn, ProjectPlan):
        raise MetricError("use context.evaluate for a project Lean metric")
    if isinstance(fn, (RatePlan, RationalPlan)):
        result = fn.evaluate(*args, **kwargs)
        if result is None:
            raise MetricError("undefined metric has no measurement to reference")
        return result.ref
    if _methods.registered(fn) or isinstance(fn, RegisteredPlan):
        raise MetricError("call directly or use context.evaluate for a stage result")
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


def load(ref: ArtifactRef) -> Result:
    """Read a saved measurement without calling the original function.

    Use result.value for a scalar or result["score"] for a named output.
    For a certified result, result.exact("score") returns the exact field
    value before rounding.
    """
    return _metric_records.load(ref)


def audit(ref: ArtifactRef) -> VerificationResult:
    """Replay a saved expression and record a new verdict for the same reference.

    A logged scalar has no expression to replay.
    """
    return _metric_records.audit(ref)


def select_rows(
    rows: tuple[bytes, ...],
    *,
    columns: tuple[str, ...],
    selections: Mapping[str, tuple[int, ...]],
    source: str,
    backend: Literal["numpy", "torch", "jax"] = "numpy",
    shape: Literal["matrix", "vector", "scalar"] = "matrix",
) -> dict[str, _Rows]:
    """Bind original positions to immutable little-endian float32 rows from an adapter.

    A selection carries its source occurrence. Each metric call rechecks both
    the row selection and its payload. Ordinary arrays keep native semantics.
    """
    return selected_rows(
        rows, columns, selections, source, backend=backend, shape=shape
    )
