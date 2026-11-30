"""Declare experiments in Python and compile their plans into protocol files."""

from __future__ import annotations

import hashlib
import inspect
import re
import secrets
import string
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from itertools import product
from pathlib import Path
from typing import Annotated, Any, Literal, Never, TypeVar, overload
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    SerializeAsAny,
    TypeAdapter,
    ValidationInfo,
    field_validator,
    model_validator,
)

from . import keys
from ._graph import enroll_run
from ._offload import current_session
from ._schema import RelPath, RNGSeed
from ._source import RunFetcher
from ._source_closure import workspace_dependency_refs
from ._storage_registry import StorageRegistry
from ._verification.paths import (
    benchmark_spec_path,
    experiment_spec_path,
    run_root,
    variant_spec_path,
)
from ._verification.plan import (
    verify_benchmark_inputs,
    verify_benchmark_spec,
    verify_experiment_and_variant,
    verify_run_plan_relationships,
)
from .artifact_values import ArtifactPointer, StageArtifactRef
from .benchmark import (
    BenchmarkDraft,
    BenchmarkSpec,
    MetricCriterion,
    RunArtifactDraft,
)
from .config import (
    Config,
    ConfigTypeRef,
    HttpConfig,
    MetricConfig,
    config_definition_sha256,
    config_schema_sha256,
    stage_config_type,
    type_ref,
)
from .experiments import (
    ExperimentSpec,
    FactorSpec,
    ReplicateSpec,
    VariantSpec,
    stage_config_sha256,
)
from .http import (
    BuiltinHttpImplementationSpec,
    HttpDefinition,
    HttpDraft,
    HttpImplementationSpec,
    HttpRequestSpec,
    HttpRetrievalPolicy,
    WorkspaceHttpImplementationSpec,
)
from .ids import (
    EvalId,
    ExperimentId,
    FactorId,
    InputName,
    LevelId,
    OutputName,
    ReplicateId,
    RunId,
    StageId,
    VariantId,
)
from .inputs import (
    ExternalInputRef,
    FutureInputRef,
    InputRef,
    LocalSource,
    StoredInputRef,
)
from .metrics import (
    MetricDraft,
    MetricObjectiveDraft,
    MetricObjectiveSpec,
    MetricSpec,
    metric_definition,
)
from .outputs import (
    OutputDraft,
    OutputSpec,
    StageOutputs,
    run_output_path,
    specialize_outputs,
)
from .references import (
    CallableRef,
    FileIdentity,
    GitSource,
    LocalFileRef,
    ResolvedArtifactPointerRef,
    RunPlanRef,
    RunResultRef,
    output_pointer_path,
)
from .repository import (
    read_source,
    require_source_history,
    resolve_execution_path,
    resolve_path,
    resolve_root,
)
from .reuse import StageReuseMode
from .roles import DataRole
from .runs import (
    RunPlan,
    RunStageRef,
)
from .runtime import (
    EnvSpec,
    ExecutionPolicyRef,
    ParallelismSpec,
    ReproducibilitySpec,
    resolve_execution_policy,
)
from .serialization import (
    load_stage_document,
    parse_yaml_bytes,
    serialize_document,
    write_synchronized,
)
from .stages import (
    ComputationApplication,
    DownloadApplication,
    EvalApplication,
    StageApplicationUnion,
    StageContext,
    StageDefinitionError,
    StageFileAccessMode,
    StageImplementationRef,
    stage_definition,
    validate_download_outputs,
)
from .storage import (
    ArtifactStore,
    LocalStorageDestination,
    LocalStoreError,
    StorageDestination,
    ViperCloudDestination,
    bind_run_destination,
    load_storage_settings,
    local_artifact_store,
    publish_resolved_files,
    workflow,
)
from .workspace import checked_plan_reference, checked_plan_stages

HTTP_URL_ADAPTER = TypeAdapter(HttpUrl)
UrlValue = str | int | float | bool


def _python_source(value: Any, missing: str) -> Path:
    """Resolve the source file of a workspace Python definition."""
    source = inspect.getsourcefile(value)
    if source is None:
        raise ValueError(missing)
    return Path(source).resolve()


def _callable_reference(
    root: Path, value: Any, path: Path, *, outside: str | None = None
) -> CallableRef:
    """Freeze a callable's exact workspace source identity."""
    if outside is not None and not path.is_relative_to(root):
        raise ValueError(outside)
    relative = path.relative_to(root).as_posix()
    identity = FileIdentity.from_bytes(path.read_bytes())
    return CallableRef(
        path=relative,
        symbol=value.__name__,
        sha256=identity.sha256,
        bytes=identity.bytes,
    )


def _config_reference(
    root: Path,
    config_type: type[Config],
    path: Path,
    domain: Literal["HTTP", "stage", "metric"],
) -> ConfigTypeRef:
    """Freeze a config identity, with fingerprints for workspace stages only."""
    if domain != "HTTP" and config_type.__module__ == Config.__module__:
        return type_ref(config_type)
    if not path.is_relative_to(root):
        raise ValueError(f"{domain} config type is outside the workspace root")
    identity = FileIdentity.from_bytes(path.read_bytes())
    return ConfigTypeRef(
        owner="workspace",
        path=path.relative_to(root).as_posix(),
        symbol=config_type.__name__,
        sha256=identity.sha256,
        bytes=identity.bytes,
        definition_sha256=(
            config_definition_sha256(config_type) if domain == "stage" else None
        ),
        schema_sha256=config_schema_sha256(config_type) if domain == "stage" else None,
    )


def _freeze_http(root: Path, draft: HttpDraft) -> HttpImplementationSpec:
    """Freeze one built-in selection or decorated workspace HTTP callable."""
    if isinstance(draft, BuiltinHttpImplementationSpec):
        return draft
    definition = getattr(draft.implementation, "__viper_http__", None)
    if not isinstance(definition, HttpDefinition):
        raise ValueError("HTTP callable lacks a VIPER decorator")
    missing = "HTTP callable or config type has no Python source"
    implementation_path = _python_source(draft.implementation, missing)
    config_path = _python_source(definition.config_type, missing)
    return WorkspaceHttpImplementationSpec(
        id=definition.id,
        implementation=_callable_reference(
            root,
            draft.implementation,
            implementation_path,
            outside="HTTP callable is outside the workspace root",
        ),
        config_type=_config_reference(
            root, definition.config_type, config_path, "HTTP"
        ),
        config=HttpConfig.model_validate(draft.config.model_dump(mode="json")),
        executables=definition.executables,
    )


@dataclass(frozen=True)
class StageDraftOutputRef:
    """Select one output promised by an in-memory stage draft."""

    producer: StageDraft
    output_name: OutputName


class ExternalInputDraft(BaseModel):
    """Select one repository file as a future stage input."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: InputName = Field(description="Key used to read this file in context.inputs.")
    path: RelPath
    data_role: DataRole


StageInputDraft = ExternalInputDraft | RunArtifactDraft | StageDraftOutputRef


class InputBinding(BaseModel):
    """Give an upstream artifact a name in the receiving stage."""

    model_config = ConfigDict(arbitrary_types_allowed=True, extra="forbid", frozen=True)

    name: InputName = Field(
        description="Key used to read this input in context.inputs."
    )
    source: RunArtifactDraft | StageDraftOutputRef = Field(
        description="Artifact selected from an earlier stage or completed run."
    )


class BaseSpecDraft(BaseModel):
    """Hold fields shared by every Python-authored stage."""

    model_config = ConfigDict(arbitrary_types_allowed=True, extra="forbid", frozen=True)

    kind: str
    outputs: StageOutputs[OutputDraft]
    env: EnvSpec | None = None


class DownloadSpecDraft(BaseSpecDraft):
    """Hold runner-owned HTTP requests and their promised outputs."""

    kind: Literal["download"] = "download"  # pyright: ignore[reportIncompatibleVariableOverride]
    inputs: dict[InputName, HttpRequestSpec] = Field(min_length=1)
    http: HttpDraft = Field(default_factory=BuiltinHttpImplementationSpec)
    policy: HttpRetrievalPolicy

    @model_validator(mode="after")
    def validate_download_outputs(self) -> DownloadSpecDraft:
        """Require one same-named file output for every HTTP request."""
        validate_download_outputs(self.inputs, self.outputs)
        return self


class ComputationDraft(BaseSpecDraft):
    """Hold one decorated workspace stage and its config values."""

    kind: Literal["build", "embed", "diagnostic", "train", "eval"]
    implementation: Callable[[StageContext[Any]], None]
    config: SerializeAsAny[Config]
    metrics: tuple[MetricDraft[Any], ...] = ()
    reuse: StageReuseMode = Field(
        default="verified",
        description=(
            "Reuse a fully verified matching stage result by default; "
            "never forces computation in a new run."
        ),
    )
    file_access: StageFileAccessMode = "unrestricted"

    inputs: dict[InputName, StageInputDraft] = Field(default_factory=dict)
    input_roots: Literal["any", "download"] = "any"
    objective: MetricObjectiveDraft | None = None
    eval_id: EvalId | None = None
    split_inputs: tuple[InputName, ...] = ()

    @field_validator("config", mode="before")
    @classmethod
    def validate_config(cls, value: object, info: ValidationInfo) -> Config:
        """Require the exact config class selected by the decorated implementation."""
        kind = info.data.get("kind")
        implementation = info.data.get("implementation")
        if kind is None or implementation is None:
            raise ValueError("stage kind and implementation are required")
        try:
            definition = stage_definition(implementation)
        except StageDefinitionError as exc:
            raise ValueError(str(exc)) from exc
        if definition.kind != kind:
            raise ValueError("stage decorator kind differs from the draft kind")
        expected = definition.config_type
        if not issubclass(expected, stage_config_type(kind)):
            raise ValueError("stage decorator config class differs from the draft kind")
        if isinstance(value, Config) and type(value) is not expected:
            raise ValueError(f"stage config must be an instance of {expected.__name__}")
        return expected.model_validate(value, strict=True)

    @model_validator(mode="after")
    def validate_kind(self) -> ComputationDraft:
        """Apply the authored computation's kind-specific declaration rules."""
        if self.input_roots == "download" and not self.inputs:
            raise ValueError("download input roots require at least one input")
        if self.kind == "diagnostic" and self.objective is not None:
            raise ValueError("diagnostic stages do not accept an objective")
        if self.kind == "build" and self.objective is not None:
            raise ValueError("build stages do not accept an objective")
        if self.kind == "train" and self.objective is None:
            raise ValueError("training stages require an objective")
        if self.kind == "eval":
            if self.objective is None:
                raise ValueError("evaluation stages require an objective")
            if self.eval_id is None:
                raise ValueError("evaluation stages require eval_id")
            if not self.split_inputs:
                raise ValueError("evaluation stages require split_inputs")
        elif self.eval_id is not None or self.split_inputs:
            raise ValueError("evaluation identifiers require an evaluation stage")
        return self


StageSpecDraft = Annotated[
    DownloadSpecDraft | ComputationDraft,
    Field(discriminator="kind"),
]


class StageDraft(BaseModel):
    """Hold one validated Python stage declaration before freezing."""

    model_config = ConfigDict(arbitrary_types_allowed=True, extra="forbid", frozen=True)

    spec: StageSpecDraft
    stage_id: StageId | None = Field(
        default=None, description="Name of this stage within a variant."
    )

    @property
    def outputs(self) -> StageOutputs[StageDraftOutputRef]:
        """Return typed handles for every output promised by this stage."""
        references = {
            name: StageDraftOutputRef(producer=self, output_name=name)
            for name in self.spec.outputs.keys()
        }
        return specialize_outputs(self.spec.outputs, StageDraftOutputRef, references)


class FactorLevel(BaseModel):
    """Select one named level of an experimental factor."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    factor_id: FactorId = Field(
        description="Factor to which the selected level belongs."
    )
    level_id: LevelId = Field(
        description="Level selected for this factor in a variant."
    )


class FactorDraft(BaseModel):
    """Hold the levels available for one experimental factor."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    levels: tuple[LevelId, ...] = Field(min_length=2)
    factor_id: FactorId | None = Field(
        default=None,
        description="Name used to select this factor's levels in variants.",
    )

    @model_validator(mode="after")
    def validate_levels(self) -> FactorDraft:
        """Reject duplicate levels within one factor."""
        if len(set(self.levels)) != len(self.levels):
            raise ValueError("factor levels must be unique")
        return self

    def level(self, level_id: LevelId) -> FactorLevel:
        """Select a declared level, retaining the factor's identity."""
        if self.factor_id is None:
            raise ValueError("name the factor before selecting a level")
        if level_id not in self.levels:
            raise ValueError(
                f"unknown level {level_id!r} for factor {self.factor_id!r}"
            )
        return FactorLevel(factor_id=self.factor_id, level_id=level_id)


class VariantDraft(BaseModel):
    """Hold one variant's factor levels, stages, and selected result output."""

    model_config = ConfigDict(arbitrary_types_allowed=True, extra="forbid", frozen=True)

    levels: dict[FactorId, LevelId]
    stages: dict[StageId, StageDraft] = Field(min_length=1)
    estimator: StageDraftOutputRef
    variant_id: VariantId | None = Field(
        default=None, description="Name used to select this variant in an experiment."
    )

    @model_validator(mode="after")
    def validate_estimator(self) -> VariantDraft:
        """Require the estimator to come from this variant's stage graph."""
        if not any(stage is self.estimator.producer for stage in self.stages.values()):
            raise ValueError("estimator producer is absent from the variant")
        return self


class ReplicateDraft(BaseModel):
    """Hold the seed assigned to one experiment replicate."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    seed: RNGSeed
    replicate_id: ReplicateId | None = Field(
        default=None, description="Name used to select this replicate in an experiment."
    )


class ExperimentDraft(BaseModel):
    """Hold the reusable variants and replicates in one experiment."""

    model_config = ConfigDict(arbitrary_types_allowed=True, extra="forbid", frozen=True)

    experiment_id: ExperimentId
    factors: dict[FactorId, FactorDraft] = Field(default_factory=dict)
    variants: dict[VariantId, VariantDraft] = Field(min_length=1)
    replicates: dict[ReplicateId, ReplicateDraft] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_variants(self) -> ExperimentDraft:
        """Require every variant level to belong to its declared factor."""
        for variant in self.variants.values():
            if set(variant.levels) != set(self.factors):
                raise ValueError("variant factors differ from the experiment")
            for factor_id, level_id in variant.levels.items():
                if level_id not in self.factors[factor_id].levels:
                    raise ValueError("variant level is absent from its factor")
        return self


class RunPlanDraft(BaseModel):
    """Select one immutable experiment variant and replicate for execution."""

    model_config = ConfigDict(arbitrary_types_allowed=True, extra="forbid", frozen=True)

    schema_version: Literal[2] = 2
    run_id: RunId
    experiment: ExperimentDraft
    variant: VariantId
    replicate: ReplicateId
    benchmark: BenchmarkDraft | None = None
    source: GitSource
    env: EnvSpec
    reproducibility: ReproducibilitySpec
    execution_policy: ExecutionPolicyRef = Field(
        description="Policy selected during authoring",
    )


class _FrozenDict(dict[Any, Any]):
    """Keep mapping behavior while rejecting every mutation."""

    def __copy__(self) -> dict[Any, Any]:
        """Allow Pydantic to copy extra storage before freezing it again."""
        return dict(self)

    def _reject(self, *args: object, **kwargs: object) -> Never:
        raise TypeError("frozen plan values cannot be changed")

    __delitem__ = _reject
    __ior__ = _reject
    __setitem__ = _reject
    clear = _reject
    pop = _reject
    popitem = _reject
    setdefault = _reject  # pyright: ignore[reportAssignmentType]
    update = _reject  # pyright: ignore[reportAssignmentType]


class _FrozenList(list[Any]):
    """Keep sequence behavior while rejecting every mutation."""

    def _reject(self, *args: object, **kwargs: object) -> Never:
        raise TypeError("frozen plan values cannot be changed")

    __delitem__ = _reject
    __iadd__ = _reject
    __imul__ = _reject
    __setitem__ = _reject
    append = _reject
    clear = _reject
    extend = _reject
    insert = _reject
    pop = _reject
    remove = _reject
    reverse = _reject
    sort = _reject  # pyright: ignore[reportAssignmentType]


_ULID_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def _new_run_id() -> RunId:
    """Generate one sortable 128-bit run identity."""
    value = (time.time_ns() // 1_000_000 << 80) | int.from_bytes(
        secrets.token_bytes(10), "big"
    )
    encoded = "".join(
        _ULID_ALPHABET[(value >> shift) & 31] for shift in range(125, -1, -5)
    )
    return TypeAdapter(RunId).validate_python(encoded)


def _deep_freeze(
    value: Any,
    memo: dict[int, Any] | None = None,
    active: set[int] | None = None,
) -> Any:
    """Replace nested mutable values while preserving shared references."""
    frozen = {} if memo is None else memo
    visiting = set() if active is None else active
    identity = id(value)
    if identity in frozen:
        return frozen[identity]
    if identity in visiting:
        raise TypeError("recursive plan values are not supported")
    if isinstance(value, (str, bytes, int, float, bool, type(None))):
        return value

    visiting.add(identity)
    try:
        if isinstance(value, StageDraftOutputRef):
            result = StageDraftOutputRef(
                producer=_deep_freeze(value.producer, frozen, visiting),
                output_name=value.output_name,
            )
        elif isinstance(value, BaseModel):
            updates = {
                name: _deep_freeze(field, frozen, visiting)
                for name, field in value.__dict__.items()
            }
            result = value.model_copy(update=updates)
            # Pydantic stores allowed extras separately from declared fields.
            object.__setattr__(
                result,
                "__pydantic_extra__",
                _deep_freeze(value.model_extra, frozen, visiting),
            )
        elif isinstance(value, dict):
            result = _FrozenDict(
                (
                    _deep_freeze(key, frozen, visiting),
                    _deep_freeze(item, frozen, visiting),
                )
                for key, item in value.items()
            )
        elif isinstance(value, list):
            result = _FrozenList(_deep_freeze(item, frozen, visiting) for item in value)
        elif isinstance(value, tuple):
            result = tuple(_deep_freeze(item, frozen, visiting) for item in value)
        elif isinstance(value, (set, frozenset)):
            result = frozenset(_deep_freeze(item, frozen, visiting) for item in value)
        else:
            result = value
    finally:
        visiting.remove(identity)
    frozen[identity] = result
    return result


def factor(
    factor_id: FactorId | None = None, *, levels: tuple[LevelId, ...]
) -> FactorDraft:
    """Declare one experimental factor."""
    return FactorDraft(factor_id=factor_id, levels=levels)


MatrixCell = tuple[FactorLevel, ...]
MatrixFactory = Callable[[MatrixCell], VariantDraft | None]


def matrix(
    factors: tuple[FactorDraft, ...] | dict[FactorId, FactorDraft],
    factory: MatrixFactory,
) -> tuple[VariantDraft, ...]:
    """Build one variant for every factor-level cell in declaration order.

    The factory receives a tuple containing one selected level per factor.
    Returning ``None`` omits that cell and is rejected. The returned variant
    must retain exactly the supplied levels and have a unique ID.
    """
    named_factors = _named_drafts(factors, "factor_id")
    if not named_factors:
        raise ValueError("matrix requires at least one factor")

    variants: list[VariantDraft] = []
    variant_ids: set[VariantId] = set()
    factor_ids = tuple(named_factors)
    for level_ids in product(*(item.levels for item in named_factors.values())):
        cell = tuple(
            FactorLevel(factor_id=factor_id, level_id=level_id)
            for factor_id, level_id in zip(factor_ids, level_ids, strict=True)
        )
        built = factory(cell)
        expected_levels = dict(zip(factor_ids, level_ids, strict=True))
        if built is None:
            raise ValueError(f"variant factory omitted matrix cell {expected_levels!r}")
        if built.levels != expected_levels:
            raise ValueError(
                "variant factory returned levels that differ from matrix cell "
                f"{expected_levels!r}"
            )
        if built.variant_id is None:
            raise ValueError("variant_id is required for a matrix variant")
        if built.variant_id in variant_ids:
            raise ValueError(f"duplicate variant_id: {built.variant_id!r}")
        variant_ids.add(built.variant_id)
        variants.append(built)
    return tuple(variants)


def variant(
    variant_id: VariantId | None = None,
    *,
    levels: tuple[FactorLevel, ...] | dict[FactorId, LevelId] | None = None,
    stages: tuple[StageDraft, ...] | dict[StageId, StageDraft],
    estimator: StageDraftOutputRef,
) -> VariantDraft:
    """Connect an ordered stage graph and select its estimator output.

    Insert producers before their consumers in stages. levels selects one
    declared level for each experiment factor; omit it for a factor-free experiment.
    A tuple contains stages with stage_id set. A mapping assigns names to
    unnamed stages. Duplicate or conflicting names are rejected.
    """
    selected_levels: dict[FactorId, LevelId] = {}
    if isinstance(levels, dict):
        selected_levels = levels
    elif levels is not None:
        for selection in levels:
            if selection.factor_id in selected_levels:
                raise ValueError(f"duplicate factor selection: {selection.factor_id!r}")
            selected_levels[selection.factor_id] = selection.level_id
    return VariantDraft(
        variant_id=variant_id,
        levels=selected_levels,
        stages=_named_drafts(stages, "stage_id"),
        estimator=estimator,
    )


def replicate(
    replicate_id: ReplicateId | None = None, *, seed: RNGSeed
) -> ReplicateDraft:
    """Declare a replicate, named seed_<seed> unless a name is supplied."""
    validated = TypeAdapter(RNGSeed).validate_python(seed)
    return ReplicateDraft(
        replicate_id=f"seed_{validated}" if replicate_id is None else replicate_id,
        seed=validated,
    )


def experiment_version_id(
    base_experiment_id: ExperimentId,
    version: int,
) -> ExperimentId:
    """Return the canonical ID for a later version of one experiment line."""
    if version < 2:
        raise ValueError("experiment version must be at least 2")
    if re.search(r"_v[0-9]+$", base_experiment_id):
        raise ValueError("base experiment_id must not already include a version")
    return TypeAdapter(ExperimentId).validate_python(f"{base_experiment_id}_v{version}")


_DraftT = TypeVar("_DraftT", StageDraft, VariantDraft, ReplicateDraft, FactorDraft)


def _named_drafts(
    values: tuple[_DraftT, ...] | dict[str, _DraftT], identity: str
) -> dict[str, _DraftT]:
    """Index named declarations and reject duplicate names."""
    result: dict[str, _DraftT] = {}
    entries = (
        values.items()
        if isinstance(values, dict)
        else ((getattr(value, identity), value) for value in values)
    )
    for name, value in entries:
        declared = getattr(value, identity)
        if name is None:
            raise ValueError(f"{identity} is required for a sequence declaration")
        if declared is not None and declared != name:
            raise ValueError(f"{identity} conflicts with its mapping key")
        if name in result:
            raise ValueError(f"duplicate {identity}: {name!r}")
        result[name] = value
    return result


def experiment(
    *,
    experiment_id: ExperimentId,
    variants: tuple[VariantDraft, ...] | dict[VariantId, VariantDraft],
    replicates: tuple[ReplicateDraft, ...] | dict[ReplicateId, ReplicateDraft],
    factors: tuple[FactorDraft, ...] | dict[FactorId, FactorDraft] | None = None,
    version: int | None = None,
) -> ExperimentDraft:
    """Declare one experiment over reusable variants and replicates."""
    return ExperimentDraft(
        experiment_id=(
            experiment_id
            if version is None
            else experiment_version_id(experiment_id, version)
        ),
        factors={} if factors is None else _named_drafts(factors, "factor_id"),
        variants=_named_drafts(variants, "variant_id"),
        replicates=_named_drafts(replicates, "replicate_id"),
    )


RunIdMap = dict[VariantId, dict[ReplicateId, RunId]]


def _plan_with_run_id(
    *,
    experiment: ExperimentDraft,
    variant: VariantId,
    replicate: ReplicateId,
    run_id: RunId,
    benchmark: BenchmarkDraft | None,
    source: GitSource,
    env: EnvSpec,
    reproducibility: ReproducibilitySpec,
    execution_policy: ExecutionPolicyRef,
) -> RunPlanDraft:
    """Create one plan with an already assigned run ID."""
    if variant not in experiment.variants:
        raise ValueError("variant is absent from the experiment")
    if replicate not in experiment.replicates:
        raise ValueError("replicate is absent from the experiment")
    draft = RunPlanDraft(
        run_id=run_id,
        experiment=experiment,
        variant=variant,
        replicate=replicate,
        benchmark=benchmark,
        source=source,
        env=env,
        reproducibility=reproducibility,
        execution_policy=execution_policy,
    )
    return _deep_freeze(draft)


def plan(
    *,
    experiment: ExperimentDraft | None = None,
    stage: StageDraft | None = None,
    seed: RNGSeed | None = None,
    output: OutputName | None = None,
    variant: VariantId | None = None,
    replicate: ReplicateId | None = None,
    benchmark: BenchmarkDraft | None = None,
    source: GitSource,
    env: EnvSpec,
    reproducibility: Literal["reproducible", "relaxed"] | ReproducibilitySpec = (
        "reproducible"
    ),
    parallelism: ParallelismSpec | None = None,
) -> RunPlanDraft:
    """Select a variant and replicate and assign a new run ID.

    Copy and freeze the declarations so later caller edits leave this plan
    unchanged. execution.run() saves and executes the plan. Omit a variant or
    replicate selection when the experiment contains exactly one of that kind.
    Explicit names must exist in the experiment. Alternatively, stage creates
    a single-stage experiment with the selected output and seed (default 0).
    Resolve settings once;
    later execution consumes the frozen settings as its authority.
    """
    run_id = _new_run_id()
    if stage is not None:
        if (
            experiment is not None
            or variant is not None
            or replicate is not None
            or benchmark is not None
        ):
            raise ValueError(
                "a standalone stage cannot select an experiment or benchmark"
            )
        stage_id = stage.stage_id or stage.spec.kind
        output = _stage_output(stage.spec.kind, stage.spec.outputs.keys(), output)
        experiment = ExperimentDraft(
            experiment_id=f"{stage_id}_{run_id.lower()}",
            variants={
                "baseline": VariantDraft(
                    levels={}, stages={stage_id: stage}, estimator=stage.outputs[output]
                )
            },
            replicates={"r1": ReplicateDraft(seed=0 if seed is None else seed)},
        )
    elif experiment is None or seed is not None or output is not None:
        raise ValueError("select an experiment or a standalone stage")
    if variant is None:
        if len(experiment.variants) != 1:
            raise ValueError(
                "variant is required when the experiment has multiple variants"
            )
        variant = next(iter(experiment.variants))
    if replicate is None:
        if len(experiment.replicates) != 1:
            raise ValueError(
                "replicate is required when the experiment has multiple replicates"
            )
        replicate = next(iter(experiment.replicates))
    execution_policy, settings = resolve_execution_policy(
        reproducibility, parallelism=parallelism
    )
    return _plan_with_run_id(
        experiment=experiment,
        variant=variant,
        replicate=replicate,
        run_id=run_id,
        benchmark=benchmark,
        source=source,
        env=env,
        reproducibility=settings,
        execution_policy=execution_policy,
    )


class FrozenPlanFiles(BaseModel):
    """Return the validated run plan and every file written for it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    run: RunPlan = Field(description="Compiled run specification saved by freezing.")
    reference: RunPlanRef = Field(
        description="Immutable reference to the saved run specification."
    )
    files: tuple[Path, ...] = Field(
        description="Local files materialized for the plan."
    )
    publication_path: Path | None = Field(
        default=None, description="Durable publication operation for the saved plan."
    )

    @property
    def stage_path(self) -> Path:
        """Return the application path of a single-stage frozen plan."""
        if len(self.run.stages) != 1:
            raise ValueError("plan contains more than one stage")
        path = self.run.stages[0].spec
        return next(file for file in self.files if file.as_posix().endswith("/" + path))


class _CompiledPlan(BaseModel):
    """Hold one complete protocol graph before it is published."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    run: RunPlan
    run_path: RelPath
    files: dict[RelPath, bytes]


def expand_http_url(
    template: str,
    *,
    path_values: Mapping[str, UrlValue] | None = None,
    query_values: Mapping[str, UrlValue] | None = None,
) -> HttpUrl:
    """Expand path fields and freeze one normalized, ordered HTTP URL."""
    components = urlsplit(template)
    if components.scheme not in {"http", "https"} or components.hostname is None:
        raise ValueError("HTTP URL template requires an HTTP origin")
    if components.username is not None or components.password is not None:
        raise ValueError("HTTP URL template must not contain user information")
    if components.fragment:
        raise ValueError("HTTP URL template must not contain a fragment")
    if any(
        "{" in value or "}" in value for value in (components.netloc, components.query)
    ):
        raise ValueError("HTTP URL fields are permitted only in the path")

    supplied_paths = {} if path_values is None else dict(path_values)
    expected_paths: set[str] = set()
    rendered_path: list[str] = []
    formatter = string.Formatter()
    for literal, field_name, format_spec, conversion in formatter.parse(
        components.path
    ):
        rendered_path.append(literal)
        if field_name is None:
            continue
        if (
            re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", field_name) is None
            or format_spec
            or conversion is not None
        ):
            raise ValueError("HTTP path fields must be simple identifiers")
        if field_name not in supplied_paths:
            raise ValueError(f"HTTP path field {field_name!r} has no value")
        expected_paths.add(field_name)
        rendered_path.append(quote(str(supplied_paths[field_name]), safe=""))
    if set(supplied_paths) != expected_paths:
        raise ValueError("HTTP path values contain an unused field")

    query = list(parse_qsl(components.query, keep_blank_values=True))
    for name, value in sorted(({} if query_values is None else query_values).items()):
        rendered = str(value).lower() if isinstance(value, bool) else str(value)
        query.append((name, rendered))
    query.sort()
    expanded = urlunsplit(
        (
            components.scheme.lower(),
            components.netloc.lower(),
            "".join(rendered_path),
            urlencode(query),
            "",
        )
    )
    return HTTP_URL_ADAPTER.validate_python(expanded)


def _target_path(repository_root: Path, relative_path: str) -> Path:
    """Resolve one protocol path while keeping it beneath the repository root."""
    root = repository_root.resolve()
    target = (root / relative_path).resolve()
    if not target.is_relative_to(root):
        raise ValueError("protocol output path escapes the repository root")
    return target


def _write_exact_file(path: Path, raw: bytes) -> None:
    """Write exact bytes atomically and preserve an identical existing file."""
    try:
        write_synchronized(path, raw)
    except FileExistsError as exc:
        raise FileExistsError(f"refusing to replace a different file: {path}") from exc


def _spec_path(document: ExperimentSpec | VariantSpec | BenchmarkSpec) -> RelPath:
    """Name an authored definition at its canonical protocol path."""
    if isinstance(document, ExperimentSpec):
        return experiment_spec_path(document.experiment_id)
    if isinstance(document, VariantSpec):
        return variant_spec_path(document.experiment_id, document.variant_id)
    return benchmark_spec_path(document.benchmark_id)


def _write_spec(
    repository_root: Path, document: ExperimentSpec | VariantSpec | BenchmarkSpec
) -> Path:
    """Install a complete definition at its canonical path."""
    target = _target_path(repository_root, _spec_path(document))
    _write_exact_file(target, serialize_document(document))
    return target


def write_experiment_spec(repository_root: Path, experiment: ExperimentSpec) -> Path:
    """Write one experiment definition at its canonical identity path."""
    return _write_spec(repository_root, experiment)


def write_variant_spec(repository_root: Path, variant: VariantSpec) -> Path:
    """Write one variant definition at its canonical experiment path."""
    return _write_spec(repository_root, variant)


def write_benchmark_spec(repository_root: Path, benchmark: BenchmarkSpec) -> Path:
    """Write one benchmark definition at its canonical identity path."""
    return _write_spec(repository_root, benchmark)


def _freeze_input(
    root: Path,
    stages: Mapping[StageId, StageDraft],
    draft: StageInputDraft,
    cache: dict[int, InputRef] | None = None,
    *,
    destination: StorageDestination | None = None,
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> InputRef:
    """Compile one input draft into its frozen reference."""
    selected_destination = destination or LocalStorageDestination()
    cached = None if cache is None else cache.get(id(draft))
    if cached is not None:
        return cached
    if isinstance(draft, ExternalInputDraft):
        path = resolve_path(root, draft.path, operation="read")
        return ExternalInputRef(
            source=LocalSource(path=path.relative_to(root).as_posix()),
            data_role=draft.data_role,
        )
    if isinstance(draft, StageDraftOutputRef):
        owners = [name for name, stage in stages.items() if stage is draft.producer]
        if len(owners) != 1:
            raise ValueError("stage artifact must have one producer in this plan")
        return FutureInputRef(
            producer_stage_id=owners[0],
            name=draft.output_name,
        )
    if (
        isinstance(selected_destination, ViperCloudDestination)
        and isinstance(
            draft.run.stored_at,
            LocalFileRef,
        )
        and current_session() is None
    ):
        raise ValueError("storage_graph_unreachable")
    if current_session() is not None:
        enroll_run(
            root, draft.run, trusted_source_repositories=trusted_source_repositories
        )
    elif isinstance(draft.run.stored_at, LocalFileRef):
        try:
            producer_run = local_artifact_store(draft.run.stored_at).fetch(
                draft.run.stored_at
            )
        except (OSError, LocalStoreError) as error:
            raise ValueError("storage_graph_unreachable") from error
        if (
            len(producer_run) != draft.run.bytes
            or hashlib.sha256(producer_run).hexdigest() != draft.run.sha256
        ):
            raise ValueError("storage_graph_unreachable")
    pointer = ArtifactPointer(
        run=draft.run,
        artifact=draft.artifact,
        benchmark_result=draft.benchmark_result,
    )
    pointer_path = output_pointer_path(
        run_digest=pointer.run.sha256,
        producer_stage_id=pointer.artifact.stage_id,
        output_name=pointer.artifact.artifact_name,
    )
    published = publish_resolved_files(
        root, selected_destination, {pointer_path: serialize_document(pointer)}
    )[pointer_path]
    stored = StoredInputRef(
        pointer=ResolvedArtifactPointerRef.model_validate(published.model_dump()),
        path=draft.path,
        data_role=draft.data_role,
    )
    if cache is not None:
        cache[id(draft)] = stored
    return stored


def _freeze_output(
    root: Path,
    run_root: str,
    stage_id: StageId,
    output_name: OutputName,
    draft: OutputDraft,
) -> OutputSpec:
    """Freeze one promised output into its pre-execution declaration."""
    path = _python_source(draft.loader, "output loader has no Python source")
    loader = _callable_reference(
        root, draft.loader, path, outside="output loader is outside the workspace root"
    )
    relative_output_path = run_output_path(
        stage_id=stage_id,
        output_name=output_name,
        relative_path=draft.path,
    )
    return OutputSpec(
        kind=draft.kind,
        path=f"{run_root}/{relative_output_path}",
        relative_path=draft.path,
        loader=loader,
        data_role=draft.data_role,
    )


def _freeze_declared_outputs(
    root: Path,
    run_root: str,
    stage_id: StageId,
    declared: StageOutputs[OutputDraft],
) -> StageOutputs[OutputSpec]:
    """Freeze output values while retaining their declared output class."""
    values = {
        name: _freeze_output(root, run_root, stage_id, name, output)
        for name, output in declared.items()
    }
    return specialize_outputs(declared, OutputSpec, values)


def _freeze_stage(
    root: Path,
    run_root: str,
    stage_id: StageId,
    stages: Mapping[StageId, StageDraft],
    draft: StageSpecDraft,
    input_cache: dict[int, InputRef] | None = None,
    *,
    destination: StorageDestination | None = None,
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> StageApplicationUnion:
    """Freeze one Python stage draft into its protocol declaration."""
    outputs = _freeze_declared_outputs(root, run_root, stage_id, draft.outputs)
    if isinstance(draft, DownloadSpecDraft):
        return DownloadApplication(
            outputs=outputs,
            env=draft.env,
            inputs=draft.inputs,
            http=_freeze_http(root, draft.http),
            policy=draft.policy,
        )
    definition = stage_definition(draft.implementation)
    missing = "stage callable or config type has no Python source"
    source_path = _python_source(draft.implementation, missing)
    config_path = _python_source(definition.config_type, missing)
    implementation = _callable_reference(root, draft.implementation, source_path)
    config_reference = _config_reference(
        root, definition.config_type, config_path, "stage"
    )
    common: dict[str, Any] = {
        "outputs": outputs,
        "env": draft.env,
        "implementation": StageImplementationRef(
            **implementation.model_dump(),
            dependencies=workspace_dependency_refs(
                root,
                draft.implementation,
                exclude=(source_path, config_path),
            ),
        ),
        "config_type": config_reference,
        # Store every workspace-defined field in the protocol's config mapping.
        # Serializing a subclass through the base type would omit its fields.
        "config": draft.config.model_dump(mode="json"),
        "reuse": draft.reuse,
        "file_access": draft.file_access,
        "input_roots": draft.input_roots,
        "inputs": {
            name: _freeze_input(
                root,
                stages,
                value,
                input_cache,
                destination=destination,
                trusted_source_repositories=trusted_source_repositories,
            )
            for name, value in draft.inputs.items()
        },
        "metric_ids": tuple(
            metric_definition(metric.implementation).metric_id
            for metric in draft.metrics
        ),
    }
    common["kind"] = draft.kind
    if draft.kind in {"embed", "train", "eval"}:
        common["objective"] = (
            None
            if draft.objective is None
            else MetricObjectiveSpec(
                metric_id=metric_definition(
                    draft.objective.metric.implementation
                ).metric_id,
                direction=draft.objective.direction,
            )
        )
    if draft.kind == "eval":
        common.update(eval_id=draft.eval_id, split_inputs=draft.split_inputs)
    return load_stage_document(common)


@overload
def input(
    name: InputName, *, path: RelPath, data_role: DataRole
) -> ExternalInputDraft: ...


@overload
def input(
    name: InputName, *, source: RunArtifactDraft | StageDraftOutputRef
) -> InputBinding: ...


def input(
    name: InputName,
    *,
    path: RelPath | None = None,
    data_role: DataRole | None = None,
    source: RunArtifactDraft | StageDraftOutputRef | None = None,
) -> ExternalInputDraft | InputBinding:
    """Name a local file or upstream artifact for access through context.inputs.

    Local files require path and data_role. Upstream artifacts use source and
    retain their producer's data role.
    """
    if source is not None:
        if path is not None or data_role is not None:
            raise ValueError("source inputs retain their existing path and data role")
        return InputBinding(name=name, source=source)
    if path is None or data_role is None:
        raise ValueError("local inputs require path and data_role")
    return ExternalInputDraft(name=name, path=path, data_role=data_role)


def _stage_inputs(
    inputs: tuple[StageInputDraft | InputBinding, ...]
    | Mapping[InputName, StageInputDraft],
) -> dict[InputName, StageInputDraft]:
    """Resolve input names while preserving each selected artifact's producer."""
    selected: dict[InputName, StageInputDraft] = {}
    entries: (
        tuple[tuple[InputName, StageInputDraft], ...]
        | list[tuple[InputName, StageInputDraft]]
    )
    if isinstance(inputs, Mapping):
        entries = tuple(inputs.items())
    else:
        entries = []
        for value in inputs:
            if isinstance(value, InputBinding):
                entries.append((value.name, value.source))
            elif isinstance(value, ExternalInputDraft):
                entries.append((value.name, value))
            elif isinstance(value, StageDraftOutputRef):
                entries.append((value.output_name, value))
            else:
                entries.append((value.artifact.artifact_name, value))
    for name, value in entries:
        if isinstance(value, ExternalInputDraft) and value.name != name:
            raise ValueError("input name conflicts with its mapping key")
        if name in selected:
            raise ValueError(f"duplicate input name: {name!r}")
        selected[name] = value
    return selected


def run_artifact(
    run: Path | str | RunResultRef,
    stage_id: StageId | None = None,
    artifact_name: OutputName | None = None,
    *,
    repository_root: Path | None = None,
    path: RelPath | None = None,
    data_role: DataRole | None = None,
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> RunArtifactDraft:
    """Select a saved artifact without loading its payload.

    Omit the names to select the run's terminal artifact. Use both names for
    another output. The producer supplies the data role and default input path.
    """
    # The artifact accessor imports the execution package, which imports authoring.
    from .artifacts import saved_artifact_selection  # noqa: PLC0415
    from .execution._materialization import artifact_producer  # noqa: PLC0415
    from .verification import select_artifact_in_run  # noqa: PLC0415

    with saved_artifact_selection(run, stage_id, artifact_name, repository_root) as (
        root,
        reference,
        selection,
    ):
        fetcher, policy, pointer, producer = artifact_producer(
            root, reference, selection, None, trusted_source_repositories
        )
        with fetcher:
            _, _, _, declaration, _ = select_artifact_in_run(
                pointer,
                verified_run=producer,
                policy=policy,
                fetcher=fetcher,
                expected_data_role=data_role,
            )
            default_path = f"inputs/{pointer.artifact.artifact_name}"
            return RunArtifactDraft(
                run=reference,
                artifact=pointer.artifact,
                benchmark_result=pointer.benchmark_result,
                path=path or f"{default_path}/{declaration.relative_path}",
                data_role=declaration.data_role,
            )


def download(
    *,
    stage_id: StageId | None = None,
    inputs: dict[InputName, HttpRequestSpec],
    outputs: StageOutputs[OutputDraft],
    policy: HttpRetrievalPolicy,
    http: HttpDraft | None = None,
    env: EnvSpec | None = None,
) -> StageDraft:
    """Declare HTTP requests and their same-named file outputs.

    Omit http to use VIPER's built-in client, or supply a CustomHttpDraft.
    The policy constrains retrieval in either case. Requests run during stage
    execution; declaring the stage leaves the remote server untouched.
    """
    selected_http = BuiltinHttpImplementationSpec() if http is None else http
    return StageDraft(
        stage_id=stage_id,
        spec=DownloadSpecDraft(
            inputs=inputs,
            outputs=outputs,
            policy=policy,
            http=selected_http,
            env=env,
        ),
    )


def stage(
    implementation: Callable[[StageContext[Any]], None],
    *,
    stage_id: StageId | None = None,
    config: Config | None = None,
    inputs: tuple[StageInputDraft | InputBinding, ...]
    | Mapping[InputName, StageInputDraft] = (),
    outputs: StageOutputs[OutputDraft],
    metrics: tuple[MetricDraft[Any], ...] = (),
    objective: MetricObjectiveDraft | None = None,
    env: EnvSpec | None = None,
    eval_id: EvalId | None = None,
    split_inputs: tuple[InputName, ...] = (),
    reuse: StageReuseMode = "verified",
    file_access: StageFileAccessMode = "unrestricted",
    input_roots: Literal["any", "download"] = "any",
) -> StageDraft:
    """Connect a decorated workspace function to its inputs and outputs.

    The decorator selects the stage kind and config class. Omit config to
    instantiate that class with its defaults; required fields still need values.
    Tuple inputs use each file or artifact's name. input(name, source=artifact)
    assigns a different name for this function. Duplicate names are rejected.
    Omit inputs when frozen source and config fully determine the outputs.
    Training and evaluation require an objective; evaluation also requires eval_id and
    named split_inputs. An embedding objective is optional. Diagnostic outputs
    are terminal and must be omitted from downstream input selections.

    Returned output handles connect this stage to later stages. env overrides
    the run environment. Verified reuse is the default. Select the fresh-execution
    mode to force execution in a new run. Benchmark confirmation always executes
    independently.
    file_access="declared" requires a successful Python read-open for every
    input and checks CPython-visible open attempts against the declared paths.
    input_roots="download" requires every transitive input to end at an immutable
    VIPER Download receipt.
    """
    selected_inputs = _stage_inputs(inputs)
    for input_name, value in selected_inputs.items():
        if (
            isinstance(value, StageDraftOutputRef)
            and value.producer.spec.kind == "diagnostic"
        ):
            raise ValueError(
                f"diagnostic output {value.output_name!r} is terminal and cannot "
                f"feed input {input_name!r}"
            )
    definition = stage_definition(implementation)
    return StageDraft(
        spec=ComputationDraft.model_validate(
            {
                "implementation": implementation,
                "config": definition.config_type() if config is None else config,
                "inputs": selected_inputs,
                "outputs": outputs,
                "metrics": metrics,
                "env": env,
                "reuse": reuse,
                "file_access": file_access,
                "input_roots": input_roots,
                "kind": definition.kind,
                "objective": objective,
                "eval_id": eval_id,
                "split_inputs": split_inputs,
            }
        ),
        stage_id=stage_id,
    )


def _compile_metric(root: Path, draft: MetricDraft[Any]) -> MetricSpec:
    """Compile one configured metric from its exact Python definitions."""
    definition = metric_definition(draft.implementation)
    missing = "metric callable or config type has no Python source"
    config_type = type(draft.config)
    implementation_path = _python_source(draft.implementation, missing)
    config_path = _python_source(config_type, missing)
    implementation = _callable_reference(
        root,
        draft.implementation,
        implementation_path,
        outside="metric callable is outside the workspace root",
    )
    config_reference = _config_reference(root, config_type, config_path, "metric")
    return MetricSpec(
        metric_id=definition.metric_id,
        implementation=implementation,
        config_type=config_reference,
        config=MetricConfig.model_validate(draft.config.model_dump(mode="json")),
        mode=definition.mode,
        dependencies=draft.dependencies,
        comparator=draft.comparator,
    )


def _compile_metrics(root: Path, draft: ExperimentDraft) -> tuple[MetricSpec, ...]:
    """Derive one consistent metric registry from every variant stage."""
    metrics: dict[str, MetricSpec] = {}
    for variant_draft in draft.variants.values():
        for stage_draft in variant_draft.stages.values():
            spec = stage_draft.spec
            if not isinstance(spec, ComputationDraft):
                continue
            configured = list(spec.metrics)
            objective = spec.objective
            if objective is not None:
                configured.append(objective.metric)
            for metric_draft in configured:
                metric = _compile_metric(root, metric_draft)
                existing = metrics.get(metric.metric_id)
                if existing is not None and existing != metric:
                    raise ValueError("one metric ID has conflicting configurations")
                metrics[metric.metric_id] = metric
    return tuple(metrics[metric_id] for metric_id in sorted(metrics))


def _compile_variant(
    experiment_id: ExperimentId,
    variant_id: VariantId,
    draft: VariantDraft,
) -> VariantSpec:
    """Bind a variant to the digests of its authored stage configurations."""
    return VariantSpec(
        experiment_id=experiment_id,
        variant_id=variant_id,
        levels=draft.levels,
        config_digests={
            stage_id: stage_config_sha256(spec.kind, spec.config)
            for stage_id, stage in draft.stages.items()
            if isinstance(spec := stage.spec, ComputationDraft)
        },
    )


def _compile_plan(
    root: Path,
    draft: RunPlanDraft,
    *,
    destination: StorageDestination | None = None,
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> _CompiledPlan:
    """Compile one immutable draft into a complete in-memory protocol graph."""
    repository_root = resolve_root(root)
    require_source_history(repository_root, draft.source)
    experiment_draft = draft.experiment
    variant_draft = experiment_draft.variants[draft.variant]
    replicate_draft = experiment_draft.replicates[draft.replicate]
    metrics = _compile_metrics(repository_root, experiment_draft)
    experiment_spec = ExperimentSpec(
        experiment_id=experiment_draft.experiment_id,
        factors=tuple(
            FactorSpec(factor_id=factor_id, levels=factor.levels)
            for factor_id, factor in sorted(experiment_draft.factors.items())
        ),
        variant_ids=tuple(sorted(experiment_draft.variants)),
        replicates=tuple(
            ReplicateSpec(replicate_id=replicate_id, seed=replicate.seed)
            for replicate_id, replicate in sorted(experiment_draft.replicates.items())
        ),
        metrics=metrics,
    )
    variants = tuple(
        _compile_variant(experiment_draft.experiment_id, variant_id, value)
        for variant_id, value in sorted(experiment_draft.variants.items())
    )
    run_root = (
        f"experiments/{experiment_draft.experiment_id}/runs/"
        f"{draft.variant}/{draft.run_id}"
    )
    documents: list[ExperimentSpec | VariantSpec | BenchmarkSpec] = [
        experiment_spec,
        *variants,
    ]
    input_cache: dict[int, InputRef] = {}
    stage_specs = {
        stage_id: _freeze_stage(
            repository_root,
            run_root,
            stage_id,
            variant_draft.stages,
            stage_draft.spec,
            input_cache,
            destination=destination,
            trusted_source_repositories=trusted_source_repositories,
        )
        for stage_id, stage_draft in variant_draft.stages.items()
    }
    estimator_stage = next(
        (
            stage_id
            for stage_id, stage_draft in variant_draft.stages.items()
            if stage_draft is variant_draft.estimator.producer
        ),
        None,
    )
    if estimator_stage is None:
        raise ValueError("estimator producer is absent from the plan")
    benchmark_spec: BenchmarkSpec | None = None
    if draft.benchmark is not None:
        benchmark_draft = draft.benchmark

        def resolve_benchmark_input(
            value: RunArtifactDraft,
        ) -> ResolvedArtifactPointerRef:
            """Freeze one benchmark input as an exact completed-run pointer."""
            selected = _freeze_input(
                repository_root,
                variant_draft.stages,
                value,
                input_cache,
                destination=destination,
                trusted_source_repositories=trusted_source_repositories,
            )
            if not isinstance(selected, StoredInputRef) or not isinstance(
                selected.pointer, ResolvedArtifactPointerRef
            ):
                raise ValueError("benchmark inputs must select completed-run artifacts")
            return selected.pointer

        test = resolve_benchmark_input(benchmark_draft.test)
        resolved_splits = {
            name: resolve_benchmark_input(split)
            for name, split in benchmark_draft.splits.items()
        }
        eval_stages = [
            stage
            for stage in stage_specs.values()
            if isinstance(stage, EvalApplication)
        ]
        if len(eval_stages) != 1:
            raise ValueError("benchmark plans require exactly one eval stage")
        eval_stage = eval_stages[0]
        benchmark_spec = BenchmarkSpec(
            benchmark_id=benchmark_draft.benchmark_id,
            eval_id=benchmark_draft.eval_id,
            test=test,
            splits=resolved_splits,
            metric_ids=tuple(
                metric_definition(metric.implementation).metric_id
                for metric in benchmark_draft.metrics
            ),
            criteria=tuple(
                MetricCriterion(
                    metric_id=metric_definition(
                        criterion.metric.implementation
                    ).metric_id,
                    comparison=criterion.comparison,
                    threshold=criterion.threshold,
                )
                for criterion in benchmark_draft.criteria
            ),
        )
        verify_benchmark_inputs(eval_stage, benchmark_spec)
        documents.append(benchmark_spec)

    return _compile_graph(
        run_root,
        stage_specs,
        documents,
        run_id=draft.run_id,
        experiment_id=experiment_draft.experiment_id,
        variant_id=draft.variant,
        replicate_id=draft.replicate,
        benchmark_id=(None if benchmark_spec is None else benchmark_spec.benchmark_id),
        seed=replicate_draft.seed,
        source=draft.source,
        env=draft.env,
        reproducibility=draft.reproducibility,
        execution_policy=draft.execution_policy,
        estimator=StageArtifactRef(
            stage_id=estimator_stage,
            artifact_name=variant_draft.estimator.output_name,
        ),
    )


def _compile_graph(
    root: RelPath,
    stages: Mapping[StageId, StageApplicationUnion],
    documents: Sequence[ExperimentSpec | VariantSpec | BenchmarkSpec],
    **run_fields: Any,
) -> _CompiledPlan:
    """Compile the complete graph and pin every serialized stage record."""
    files = {
        _spec_path(document): serialize_document(document) for document in documents
    }
    refs = []
    for stage_id, stage in stages.items():
        path = f"{root}/stages/{stage_id}/spec.yaml"
        raw = files[path] = serialize_document(stage)
        refs.append(
            RunStageRef(
                stage_id=stage_id,
                spec=path,
                sha256=hashlib.sha256(raw).hexdigest(),
                bytes=len(raw),
            )
        )
    run = RunPlan.model_validate({**run_fields, "stages": tuple(refs)})
    path = f"{run_root(run)}/spec.yaml"
    files[path] = serialize_document(run)
    return _CompiledPlan(run=run, run_path=path, files=files)


def freeze_run_plan(
    root: Path,
    draft: RunPlanDraft,
    *,
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> FrozenPlanFiles:
    """Save the frozen plan and queue publication when cloud storage is configured.

    Matching workspace files are reused. Conflicting bytes raise FileExistsError.
    The returned reference identifies locally verified bytes; publication_path
    identifies the durable background operation.
    """
    repository_root = resolve_root(root)
    with workflow(repository_root) as publication:
        destination = bind_run_destination(
            repository_root,
            draft.run_id,
            load_storage_settings(repository_root).destination,
        )
        compiled = _compile_plan(
            repository_root,
            draft,
            destination=destination,
            trusted_source_repositories=trusted_source_repositories,
        )
        return _save_compiled_plan(
            repository_root, compiled, destination, publication.operation_path
        )


def _save_compiled_plan(
    root: Path,
    compiled: _CompiledPlan,
    destination: StorageDestination,
    publication_path: Path | None,
) -> FrozenPlanFiles:
    """Write and publish the complete frozen graph."""
    paths = tuple(_target_path(root, path) for path in compiled.files)
    for path, raw in zip(paths, compiled.files.values(), strict=True):
        _write_exact_file(path, raw)
    published = publish_resolved_files(root, destination, compiled.files)
    reference = RunPlanRef.model_validate(published[compiled.run_path].model_dump())
    StorageRegistry(root).register_frozen_plan(reference)
    return FrozenPlanFiles(
        run=compiled.run,
        reference=reference,
        files=paths,
        publication_path=publication_path,
    )


class StageSelectionError(ValueError):
    """Reject an invalid selection of inputs or output for a saved stage."""


def _stage_output(
    kind: str, names: tuple[OutputName, ...], output: OutputName | None
) -> OutputName:
    """Select a declared result output without guessing among several outputs."""
    if output is None:
        if kind == "train":
            output = keys.Train.MODEL
        elif kind == "eval":
            output = keys.Eval.PREDICTIONS
        elif len(names) == 1:
            output = names[0]
        else:
            raise StageSelectionError("select a result output during authoring")
    if output not in names:
        raise StageSelectionError("selected result output is absent from the stage")
    return output


def freeze_stage_plan(
    stage_path: Path,
    *,
    repository_root: Path | None = None,
    inputs: tuple[InputBinding, ...] = (),
    output: OutputName | None = None,
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> FrozenPlanFiles:
    """Freeze a complete single-stage run from a verified saved stage.

    A stage in a single-stage run already has its own plan. For a stage in a
    larger plan, author named prior-run inputs for former same-run dependencies.
    """
    root, selected = resolve_execution_path(stage_path, repository_root)
    if selected.name != "spec.yaml" or selected.parent.parent.name != "stages":
        raise ValueError("stage specification must use its canonical run path")
    parent_path = resolve_path(
        root,
        (selected.parents[2] / "spec.yaml").relative_to(root).as_posix(),
        operation="read",
    )
    parent_raw = parent_path.read_bytes()
    parent = RunPlan.model_validate(parse_yaml_bytes(parent_raw))
    origin = read_source(root)
    require_source_history(root, parent.source)
    with RunFetcher(root, ArtifactStore(root), str(origin.repository)) as fetcher:
        reference = checked_plan_reference(
            root, parent_path, parent, parent_raw, origin, plan=None, fetcher=fetcher
        )
        stages = checked_plan_stages(root, parent, reference, fetcher=fetcher)
        parent_stage = next(
            (item for item in parent.stages if root / item.spec == selected), None
        )
        if parent_stage is None:
            raise ValueError("stage specification is absent from its frozen run")
        stage_id = parent_stage.stage_id
        selected_stage = stages[stage_id]
        experiment, variant = verify_experiment_and_variant(
            parent, plan=reference, fetcher=fetcher
        )
        benchmark = verify_benchmark_spec(parent, plan=reference, fetcher=fetcher)
        verify_run_plan_relationships(parent, experiment, variant, benchmark, stages)
    supplied = _stage_inputs(inputs)
    future = (
        {
            name: value
            for name, value in selected_stage.inputs.items()
            if isinstance(value, FutureInputRef)
        }
        if isinstance(selected_stage, ComputationApplication)
        else {}
    )
    if set(supplied) != set(future):
        raise StageSelectionError(
            "author a standalone plan with prior-run inputs for: "
            + ", ".join(sorted(future))
        )
    if len(parent.stages) == 1:
        if output is not None and output != parent.estimator.artifact_name:
            raise StageSelectionError("selected output differs from the frozen run")
        return FrozenPlanFiles(
            run=parent, reference=reference, files=(selected, parent_path)
        )
    if output is None and parent.estimator.stage_id == stage_id:
        output = parent.estimator.artifact_name
    output = _stage_output(selected_stage.kind, selected_stage.outputs.keys(), output)

    # The original experiment's variant set is immutable. A derived variant
    # belongs to a separate experiment, stable for the same parent definitions.
    selected_metrics = tuple(
        metric
        for metric in experiment.metrics
        if metric.metric_id in selected_stage.metric_ids
    )
    context = hashlib.sha256(
        serialize_document(experiment)
        + serialize_document(variant)
        + stage_id.encode()
        + ",".join(selected_stage.metric_ids).encode()
    ).hexdigest()[:16]
    experiment_id = f"{parent.experiment_id}_{stage_id}_{context}"
    derived_experiment = experiment.model_copy(
        update={
            "experiment_id": experiment_id,
            "variant_ids": (variant.variant_id,),
            "metrics": selected_metrics,
        }
    )
    derived_variant = variant.model_copy(
        update={
            "experiment_id": experiment_id,
            "config_digests": {stage_id: variant.config_digests[stage_id]}
            if isinstance(selected_stage, ComputationApplication)
            else {},
        }
    )
    new_run_id = _new_run_id()
    relative_root = (
        f"experiments/{experiment_id}/runs/{variant.variant_id}/{new_run_id}"
    )
    with workflow(root) as publication:
        destination = bind_run_destination(
            root, new_run_id, load_storage_settings(root).destination
        )
        stage_payload = selected_stage.model_dump(mode="python")
        for name, dependency in future.items():
            draft = supplied[name]
            if not isinstance(draft, RunArtifactDraft):
                raise StageSelectionError(
                    "standalone inputs must select completed runs"
                )
            declaration = stages[dependency.producer_stage_id].outputs[dependency.name]
            if draft.data_role != declaration.data_role:
                raise StageSelectionError(
                    "input data role differs from the parent stage"
                )
            stage_payload["inputs"][name] = _freeze_input(
                root,
                {},
                draft,
                destination=destination,
                trusted_source_repositories=trusted_source_repositories,
            ).model_dump(mode="python")
        for name, declaration in selected_stage.outputs.items():
            stage_payload["outputs"][name]["path"] = (
                f"{relative_root}/"
                + run_output_path(
                    stage_id=stage_id,
                    output_name=name,
                    relative_path=declaration.relative_path,
                )
            )
        derived_stage = load_stage_document(stage_payload)
        compiled = _compile_graph(
            relative_root,
            {stage_id: derived_stage},
            (derived_experiment, derived_variant),
            **{
                **parent.model_dump(mode="python", exclude={"stages"}),
                "run_id": new_run_id,
                "experiment_id": experiment_id,
                "benchmark_id": None,
                "estimator": StageArtifactRef(stage_id=stage_id, artifact_name=output),
            },
        )
        verify_run_plan_relationships(
            compiled.run,
            derived_experiment,
            derived_variant,
            None,
            {stage_id: derived_stage},
        )
        return _save_compiled_plan(
            root, compiled, destination, publication.operation_path
        )


def expand(
    experiment: ExperimentDraft,
    *,
    run_ids: RunIdMap | None = None,
    benchmark: BenchmarkDraft | None = None,
    source: GitSource,
    env: EnvSpec,
    reproducibility: Literal["reproducible", "relaxed"] | ReproducibilitySpec = (
        "reproducible"
    ),
    parallelism: ParallelismSpec | None = None,
    variants: tuple[VariantId, ...] | None = None,
    replicates: tuple[ReplicateId, ...] | None = None,
) -> tuple[RunPlanDraft, ...]:
    """Create plans for selected variant-replicate pairs in declaration order.

    Omit run_ids to generate a new ID for each pair. An explicit mapping
    assigns each selected pair its caller-supplied ID.
    Omitted filters select all declared names. The returned tuple is
    ordered by variant, then replicate, regardless of filter order. Each plan
    is copied and frozen as in plan(); file writes occur during freezing.
    Resolve policy and resource defaults once for the entire selected set.
    """
    if variants is not None and len(variants) != len(set(variants)):
        raise ValueError("variant filter contains duplicates")
    if replicates is not None and len(replicates) != len(set(replicates)):
        raise ValueError("replicate filter contains duplicates")

    variant_filter = None if variants is None else set(variants)
    replicate_filter = None if replicates is None else set(replicates)
    if variant_filter is not None and not variant_filter <= set(experiment.variants):
        raise ValueError("variant filter contains an unknown ID")
    if replicate_filter is not None and not replicate_filter <= set(
        experiment.replicates
    ):
        raise ValueError("replicate filter contains an unknown ID")

    selected_variants = tuple(
        variant_id
        for variant_id in experiment.variants
        if variant_filter is None or variant_id in variant_filter
    )
    selected_replicates = tuple(
        replicate_id
        for replicate_id in experiment.replicates
        if replicate_filter is None or replicate_id in replicate_filter
    )
    if run_ids is None:
        run_ids = {
            variant_id: {
                replicate_id: _new_run_id() for replicate_id in selected_replicates
            }
            for variant_id in selected_variants
        }
    if set(run_ids) != set(selected_variants) or any(
        set(run_ids[variant_id]) != set(selected_replicates)
        for variant_id in selected_variants
    ):
        raise ValueError("run ID map must match the selected pairs")

    assigned = tuple(
        run_ids[variant_id][replicate_id]
        for variant_id in selected_variants
        for replicate_id in selected_replicates
    )
    if len(assigned) != len(set(assigned)):
        raise ValueError("run IDs must be unique")

    execution_policy, settings = resolve_execution_policy(
        reproducibility, parallelism=parallelism
    )
    return tuple(
        _plan_with_run_id(
            experiment=experiment,
            variant=variant_id,
            replicate=replicate_id,
            run_id=run_ids[variant_id][replicate_id],
            benchmark=benchmark,
            source=source,
            env=env,
            reproducibility=settings,
            execution_policy=execution_policy,
        )
        for variant_id in selected_variants
        for replicate_id in selected_replicates
    )
