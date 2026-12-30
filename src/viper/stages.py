"""Define the workspace-facing stage callable and its live invocation context."""

from __future__ import annotations

import inspect
import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any, Literal, cast

import numpy as np
from pydantic import (
    AwareDatetime,
    Field,
    ValidationInfo,
    field_validator,
    model_validator,
)

from . import keys
from ._deferred import _metric_records
from ._modules import load_module
from ._ontology import Result
from ._schema import (
    SHA256,
    ArtifactName,
    ProtocolModel,
    RelPath,
    validate_disjoint_paths,
    validate_python_file_path,
)
from .artifact_values import (
    Readable,
    ReadInputs,
    ResolvedArtifact,
    ResolvedSingleFileArtifact,
    StageArtifactRef,
)
from .config import (
    BuildConfig,
    Config,
    ConfigTypeRef,
    DiagnosticConfig,
    EmbedConfig,
    EvalConfig,
    TrainConfig,
    config_definition_sha256,
    config_schema_sha256,
)
from .http import (
    BuiltinHttpImplementationSpec,
    HttpImplementationSpec,
    HttpRequestSpec,
    HttpRetrievalPolicy,
    ResolvedHttpRetrieval,
    validate_transport_policy,
)
from .ids import EvalId, HumanId, InputName, MetricId, OutputName, RunId, StageId
from .inputs import (
    DownloadSourceClosureReceipt,
    InputRef,
    ResolvedInputRef,
    StoredInputRef,
)
from .metrics import (
    DecoratedMetric,
    MetricError,
    MetricHandle,
    MetricObjectiveSpec,
    metric_definition,
)
from .outputs import OutputDraft, OutputSpec
from .randomness import JaxKey
from .references import CallableRef, ResolvedFileRef, SnapshotFileRef, mismatch
from .reuse import StageCompletion, StageReuseMode
from .roles import DataRole
from .runtime import (
    EnvSpec,
    ExecutionContext,
    ResolvedEnv,
    validate_execution_environment,
)

StageFileAccessMode = Literal["unrestricted", "declared"]


class _StageMetrics(Mapping[DecoratedMetric, MetricHandle]):
    """Key live handles by declaration identity while keeping stored IDs stable."""

    def __init__(self, bindings: Mapping[Any, MetricHandle]) -> None:
        self._handles: dict[int, MetricHandle] = {}
        registered: set[str] = set()
        for key, handle in bindings.items():
            fn = handle._implementation
            identifier = metric_definition(fn).metric_id
            if identifier in registered:
                raise MetricError("duplicate stage metric identity")
            if key is not fn:
                raise MetricError("stage metric key differs from its declaration")
            if handle._sink.metric_id != identifier:
                raise MetricError("stage metric sink differs from its declaration")
            registered.add(identifier)
            self._handles[id(fn)] = handle

    def __getitem__(self, key: DecoratedMetric) -> MetricHandle:
        handle = self._handles.get(id(key))
        if handle is None or key is not handle._implementation:
            raise KeyError("expected the registered metric function or class")
        return handle

    def __iter__(self) -> Iterator[DecoratedMetric]:
        return (handle._implementation for handle in self._handles.values())

    def __len__(self) -> int:
        return len(self._handles)


@dataclass(frozen=True, slots=True)
class StageContext[ConfigT: Config]:
    """Give a running stage access to its declared inputs and outputs.

    Read declared files with context.input_file(name) and directories with
    context.input_dir(name). Write results to context.outputs[name].

    Use context.evaluate(loss, predictions, targets) to compute and
    save a metric, or context.metrics[loss].log(value) to save an observation
    you already computed. The key is the decorated function.

    The context also supplies validated config, named numpy_generators and
    the jax_keys requested by the run plan.
    """

    config: ConfigT
    inputs: Mapping[InputName, Readable | Mapping[RelPath, Readable]]
    outputs: Mapping[OutputName, Path]
    metrics: Mapping[DecoratedMetric, MetricHandle]
    numpy_generators: Mapping[HumanId, np.random.Generator]
    jax_keys: Mapping[HumanId, JaxKey] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Expose callable metric keys and read-only stage inputs."""
        object.__setattr__(self, "metrics", _StageMetrics(self.metrics))
        object.__setattr__(self, "inputs", ReadInputs(self.inputs))

    def evaluate(
        self, computation: DecoratedMetric, /, *args: Any, **kwargs: Any
    ) -> Result:
        """Evaluate a declared computation and record its result in this stage."""
        return self.metrics[computation].evaluate(*args, **kwargs)

    def result(
        self,
        name: InputName,
        computation: DecoratedMetric,
        *,
        position: int | None = None,
    ) -> Result:
        """Load a certified result from the stage producing this declared input.

        Supply the zero-based position when the computation ran more than once.
        Pass a field of this result to evaluate() to preserve its source.
        """
        return _metric_records.upstream_result(name, computation, position)

    def input_file(self, name: InputName) -> Readable:
        """Return the declared single-file input, rejecting directory inputs."""
        value = self.inputs[name]
        if isinstance(value, Mapping):
            raise TypeError(f"input {name!r} is a directory, not a file")
        return value

    def input_dir(self, name: InputName) -> Mapping[RelPath, Readable]:
        """Return the declared directory's immutable relative-member mapping."""
        value = self.inputs[name]
        if not isinstance(value, Mapping):
            raise TypeError(f"input {name!r} is a file, not a directory")
        return value


class StageImplementationRef(CallableRef):
    """Identify one workspace-owned top-level stage callable by exact file bytes."""

    dependencies: tuple[SnapshotFileRef, ...] = ()

    @model_validator(mode="after")
    def validate_dependencies(self) -> StageImplementationRef:
        """Require nonempty Python sources for the callable's frozen dependencies."""
        for item in self.dependencies:
            validate_python_file_path(item.path)
            if item.bytes <= 0:
                raise ValueError("stage dependencies require nonempty Python files")
        return self


class StageContextBinding(ProtocolModel):
    """Persist the stable values used to construct one live stage context."""

    schema_version: Literal[3] = 3
    run_id: RunId
    attempt_id: int = Field(ge=1)
    stage_id: StageId
    config_type: ConfigTypeRef
    config_digest: SHA256
    inputs: dict[InputName, RelPath]
    outputs: dict[OutputName, RelPath]
    metric_ids: tuple[MetricId, ...]
    numpy_generator_names: tuple[HumanId, ...]
    jax_key_names: tuple[HumanId, ...] = Field(
        default=(), exclude_if=lambda value: not value
    )


class StageFileAccessReceipt(ProtocolModel):
    """Record checked file opens using the stage's declared paths."""

    schema_version: Literal[1] = Field(
        default=1,
        description="Schema used to decode this stage file-access record.",
    )
    reads: tuple[RelPath, ...] = Field(
        description=(
            "Declared paths of files successfully opened for reading during the stage."
        )
    )
    writes: tuple[RelPath, ...] = Field(
        description=(
            "Declared paths of files successfully opened for writing during the stage."
        )
    )

    @model_validator(mode="after")
    def validate_paths(self) -> StageFileAccessReceipt:
        """Require each access collection to be unique and sorted."""
        for name, paths in (("reads", self.reads), ("writes", self.writes)):
            if tuple(sorted(set(paths))) != paths:
                raise ValueError(f"stage file-access {name} must be unique and sorted")
        return self


class StageInvocationReceipt(ProtocolModel):
    """Record the callable, logical context, timing, and outcome of one invocation."""

    implementation: StageImplementationRef
    context: StageContextBinding
    context_digest: SHA256
    started_at: AwareDatetime
    completed_at: AwareDatetime
    outcome: Literal["succeeded", "failed", "cancelled", "preempted"]
    file_access: StageFileAccessReceipt | None = Field(
        default=None,
        description=(
            "CPython-visible file-open evidence retained for a governed stage."
        ),
    )

    @model_validator(mode="after")
    def validate_timing(self) -> StageInvocationReceipt:
        """Require completion to follow invocation start."""
        if self.completed_at <= self.started_at:
            raise ValueError("invocation completion must be after invocation start")
        return self


def validate_required_outputs(
    kind: str, outputs: Mapping[OutputName, OutputDraft | OutputSpec]
) -> None:
    """Require canonical outputs and preserve checkpoint validation."""
    checkpoint = outputs.get(keys.RESUME_STATE)
    if checkpoint is not None and checkpoint.loader is None:
        raise ValueError("resume_state requires an explicit loader")
    if kind == "train":
        missing = {keys.MODEL, keys.RESUME_STATE} - outputs.keys()
        if missing:
            raise ValueError(
                "training stages must declare terminal checkpoint artifacts: "
                + ", ".join(sorted(missing))
            )
    elif kind == "eval" and keys.PREDICTIONS not in outputs:
        raise ValueError("eval requires a predictions artifact")


class StageApplication(ProtocolModel):
    """Execution request recorded before a stage runs."""

    kind: str
    schema_version: Literal[2] = 2

    env: EnvSpec | None = None
    metric_ids: tuple[MetricId, ...] = ()

    outputs: dict[OutputName, OutputSpec] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_output_paths(self) -> StageApplication:
        """Require each output path to belong to its named stage and output."""
        validate_required_outputs(self.kind, self.outputs)
        if len(set(self.metric_ids)) != len(self.metric_ids):
            raise ValueError("stage metric IDs must be unique")

        for name, output in self.outputs.items():
            parts = output.path.split("/")
            if (
                len(parts) < 9
                or parts[0] != "experiments"
                or parts[2] != "runs"
                or parts[5] != "artifacts"
                or re.fullmatch(r"[a-z][a-z0-9_]*", parts[6]) is None
                or parts[7] != name
            ):
                raise ValueError(
                    f"output {name!r} path must use its stage and output identity"
                )

        validate_disjoint_paths(
            {f"output {name!r}": output.path for name, output in self.outputs.items()}
        )
        return self


def validate_download_outputs(
    inputs: Mapping[InputName, HttpRequestSpec],
    outputs: Mapping[OutputName, OutputDraft | OutputSpec],
) -> None:
    """Require one same-named file output for every HTTP request."""
    if set(inputs) != set(outputs.keys()):
        raise ValueError("download input and output names must match")
    if any(output.kind != "file" for output in outputs.values()):
        raise ValueError("download outputs must be single files")


class DownloadApplication(StageApplication):
    """Request HTTP retrievals into same-named single-file outputs."""

    kind: Literal["download"] = "download"  # pyright: ignore[reportIncompatibleVariableOverride]
    inputs: dict[InputName, HttpRequestSpec] = Field(min_length=1)
    http: HttpImplementationSpec = Field(default_factory=BuiltinHttpImplementationSpec)
    policy: HttpRetrievalPolicy

    @model_validator(mode="after")
    def validate_download_outputs(self) -> DownloadApplication:
        """Require one same-named file output for every HTTP request."""
        validate_download_outputs(self.inputs, self.outputs)
        validate_transport_policy(self.http, self.policy)
        return self


class ComputationApplication(StageApplication):
    """Request a workspace computation with frozen code and declared inputs."""

    implementation: StageImplementationRef = Field(
        description="Pinned callable and workspace source dependencies."
    )
    config_type: ConfigTypeRef = Field(
        description="Config class selected by the workspace callable."
    )
    reuse: StageReuseMode = Field(
        default="verified",
        description=(
            "Reuse a fully verified matching stage result by default; "
            "never forces computation in a new run."
        ),
    )
    file_access: StageFileAccessMode = Field(
        default="unrestricted",
        description=(
            "Whether the worker checks CPython-visible file opens against the "
            "stage's declared paths and records successful Python open calls."
        ),
    )
    inputs: dict[InputName, InputRef] = Field(
        default_factory=dict, description="Named values required by the computation."
    )
    input_roots: Literal["any", "download"] = Field(
        default="any",
        description=(
            "Required terminal provenance root kind for every transitive stage input."
        ),
    )

    @model_validator(mode="after")
    def validate_local_path_collisions(self) -> ComputationApplication:
        """Keep stored inputs, scripts, and artifact paths disjoint."""
        if self.input_roots == "download" and not self.inputs:
            raise ValueError("download input roots require at least one input")
        validate_disjoint_paths(
            {
                "stage implementation": self.implementation.path,
                **{
                    f"output {name!r}": output.path
                    for name, output in self.outputs.items()
                },
                **{
                    f"input {name!r}": ref.path
                    for name, ref in self.inputs.items()
                    if isinstance(ref, StoredInputRef)
                },
            }
        )
        return self


class _BuildOrDiagnosticApplication(ComputationApplication):
    """Bind a non-optimizing computation to its own stage config."""

    kind: Literal["build", "diagnostic"]
    config: BuildConfig | DiagnosticConfig

    @field_validator("config", mode="before")
    @classmethod
    def bind_config(
        cls, value: object, info: ValidationInfo
    ) -> BuildConfig | DiagnosticConfig:
        """Select the decoder before interpreting two structurally equal mappings."""
        model = (
            DiagnosticConfig if info.data.get("kind") == "diagnostic" else BuildConfig
        )
        return model.model_validate(value)


def _validate_objective(
    objective: MetricObjectiveSpec | None, metric_ids: tuple[MetricId, ...], label: str
) -> None:
    """Require a selected objective to occur in the declared metric IDs."""
    if objective is not None and objective.metric_id not in metric_ids:
        raise ValueError(f"{label} objective must occur in stage metric IDs")


class EmbedApplication(ComputationApplication):
    """Request construction of a workspace-defined embedding artifact."""

    kind: Literal["embed"] = "embed"  # pyright: ignore[reportIncompatibleVariableOverride]
    objective: MetricObjectiveSpec | None = None
    config: EmbedConfig

    @model_validator(mode="after")
    def validate_objective(self) -> EmbedApplication:
        """Require a selected embedding objective to occur in metric_ids."""
        _validate_objective(self.objective, self.metric_ids, "embedding")
        return self


class TrainApplication(ComputationApplication):
    """Request training with a measured minimization or maximization objective."""

    kind: Literal["train"] = "train"  # pyright: ignore[reportIncompatibleVariableOverride]
    metric_ids: tuple[MetricId, ...] = Field(min_length=1)  # pyright: ignore[reportGeneralTypeIssues]
    objective: MetricObjectiveSpec
    config: TrainConfig

    @model_validator(mode="after")
    def validate_training_contract(self) -> TrainApplication:
        """Require a declared objective and matching model and resume-state outputs."""
        _validate_objective(self.objective, self.metric_ids, "training")
        model_input = self.inputs.get(keys.MODEL)
        state_input = self.inputs.get(keys.RESUME_STATE)
        if (model_input is None) != (state_input is None):
            raise ValueError("checkpoint inputs must be declared together")
        if model_input is None or state_input is None:
            return self
        if type(model_input) is not type(state_input):
            raise ValueError("checkpoint inputs must use the same input kind")
        if isinstance(model_input, StoredInputRef) and isinstance(
            state_input, StoredInputRef
        ):
            if any(
                value.data_role not in {DataRole.TRAIN, DataRole.TUNE}
                for value in (model_input, state_input)
            ):
                raise ValueError(
                    "stored checkpoint inputs require training or tuning data"
                )
        if isinstance(model_input, StageArtifactRef) and isinstance(
            state_input, StageArtifactRef
        ):
            if model_input.stage_id != state_input.stage_id:
                raise ValueError("checkpoint inputs must select one producer stage")
            if model_input.artifact_name != keys.MODEL:
                raise ValueError("model input must select model")
            if state_input.artifact_name != keys.RESUME_STATE:
                raise ValueError("resume_state input must select resume_state")
        return self


class EvalApplication(ComputationApplication):
    """Request prediction and recomputed metrics for one fixed eval."""

    kind: Literal["eval"] = "eval"  # pyright: ignore[reportIncompatibleVariableOverride]
    eval_id: EvalId
    metric_ids: tuple[MetricId, ...] = Field(min_length=1)  # pyright: ignore[reportGeneralTypeIssues]
    objective: MetricObjectiveSpec
    split_inputs: tuple[InputName, ...] = Field(min_length=1)
    config: EvalConfig

    @model_validator(mode="after")
    def validate_eval_contract(self) -> EvalApplication:
        """Require the objective, fixed inputs, splits, and prediction artifact."""
        _validate_objective(self.objective, self.metric_ids, "eval")
        if len(set(self.split_inputs)) != len(self.split_inputs):
            raise ValueError("eval split input names must be unique")
        model_input = self.inputs.get(keys.MODEL)
        if model_input is None:
            raise ValueError("eval requires a model input")
        dataset = self.inputs.get(keys.TEST)
        if dataset is None:
            raise ValueError("eval requires a test input")
        if not isinstance(dataset, StoredInputRef):
            raise ValueError("test must be a stored input")
        if dataset.data_role not in {DataRole.TEST, DataRole.BENCHMARK}:
            raise ValueError("test has an invalid data role")
        reserved = {keys.MODEL, keys.TEST}
        if reserved & set(self.split_inputs):
            raise ValueError("eval splits must differ from reserved inputs")
        if any(name not in self.inputs for name in self.split_inputs):
            raise ValueError("eval split input is absent")
        for split_name in self.split_inputs:
            split_input = self.inputs[split_name]
            if not isinstance(split_input, StoredInputRef):
                raise ValueError(f"eval split input {split_name!r} must be stored")
            if split_input.data_role != dataset.data_role:
                raise ValueError(
                    f"eval split input {split_name!r} data_role must match test"
                )
        if isinstance(model_input, StageArtifactRef):
            if model_input.artifact_name != keys.MODEL:
                raise ValueError("same-run eval must consume model")
        elif isinstance(model_input, StoredInputRef):
            if model_input.data_role not in {DataRole.TRAIN, DataRole.TUNE}:
                raise ValueError(
                    "stored eval model data_role must be training or tuning"
                )
        elif model_input.data_role not in {DataRole.TRAIN, DataRole.TUNE}:
            raise ValueError(
                "external evaluation model data_role must be training or tuning"
            )
        return self


ComputationApplicationUnion = (
    _BuildOrDiagnosticApplication
    | EmbedApplication
    | TrainApplication
    | EvalApplication
)


StageApplicationUnion = Annotated[
    DownloadApplication | ComputationApplicationUnion,
    Field(discriminator="kind"),
]


class StageResult(ProtocolModel):
    """Record one completed stage and the exact output artifacts it provides."""

    schema_version: Literal[4] = 4
    kind: str

    application: ResolvedFileRef = Field(
        description="Exact frozen stage specification selected by the run plan."
    )
    artifacts: dict[ArtifactName, ResolvedArtifact] = Field(min_length=1)
    completed_at: AwareDatetime


class DownloadResult(StageResult):
    """Record a completed download, its retrievals, and the observed runtime."""

    kind: Literal["download"] = "download"  # pyright: ignore[reportIncompatibleVariableOverride]
    env: ResolvedEnv = Field(description="Resolved environment of the download.")
    execution_context: ExecutionContext = Field(
        description="Host and backend observed while retrieving the inputs."
    )
    retrievals: dict[InputName, ResolvedHttpRetrieval] = Field(
        description="Retrieval evidence keyed by the declared input name."
    )

    @model_validator(mode="after")
    def validate_execution_environment(self) -> DownloadResult:
        """Require the resolved environment and observed host to agree."""
        validate_execution_environment(self.env, self.execution_context)
        return self

    @model_validator(mode="after")
    def validate_download_retrievals(self) -> DownloadResult:
        """Match each retrieval to its request, HTTP implementation, and timing."""
        if set(self.artifacts) != set(self.retrievals):
            raise ValueError("resolved download artifacts must match retrievals")
        for input_name, retrieval in self.retrievals.items():
            if retrieval.input_name != input_name:
                raise ValueError("resolved retrieval input name differs from its key")
            artifact = self.artifacts[input_name]
            if not isinstance(artifact, ResolvedSingleFileArtifact):
                raise ValueError("resolved download artifacts must be single files")
            if retrieval.body != artifact.file:
                raise ValueError("retrieval body must equal its resolved artifact file")
            if retrieval.completed_at > self.completed_at:
                raise ValueError("download retrieval cannot follow stage completion")
        return self


class ComputationResult(StageResult):
    """Record the output artifacts of one completed workspace computation."""

    kind: Literal["build", "embed", "diagnostic", "train", "eval"] = Field(
        description="Kind of the workspace stage that produced this result."
    )
    completion: StageCompletion = Field(
        description="Evidence of actual execution or selection of a verified result."
    )
    inputs: dict[InputName, ResolvedInputRef] = Field(
        description="Resolved producer and captured-file evidence for each input."
    )
    download_source_closure: DownloadSourceClosureReceipt | None = Field(
        default=None,
        description=(
            "Pre-execution proof that every transitive input terminates at an "
            "immutable Download receipt."
        ),
    )

    @model_validator(mode="after")
    def validate_closure_coverage(self) -> ComputationResult:
        """Check the supplied closure's recorded input coverage."""
        if self.download_source_closure is not None and set(
            self.download_source_closure.roots
        ) != set(self.inputs):
            raise ValueError("download source closure must cover every resolved input")
        return self


StageResultUnion = Annotated[
    DownloadResult | ComputationResult,
    Field(discriminator="kind"),
]


@dataclass(frozen=True)
class StageDefinition[ConfigT: Config]:
    """Store the stage kind and config class attached by one decorator."""

    kind: str
    config_type: type[ConfigT]


class StageDefinitionError(RuntimeError):
    """Report an invalid decorated stage or frozen implementation identity."""


def _stage_decorator[DecoratedStage: Callable[..., None]](
    kind: str,
    config_type: type[Config],
) -> Callable[[DecoratedStage], DecoratedStage]:
    """Create one stage decorator with fixed authoring metadata."""
    if not issubclass(config_type, Config):
        raise TypeError("stage config type must subclass Config")

    definition = StageDefinition(kind=kind, config_type=config_type)

    def decorate(function: DecoratedStage) -> DecoratedStage:
        """Validate the callable interface and attach its immutable definition."""
        if (
            not inspect.isfunction(function)
            or inspect.iscoroutinefunction(function)
            or inspect.isgeneratorfunction(function)
            or inspect.isasyncgenfunction(function)
        ):
            raise TypeError("a stage must be a synchronous function without yield")
        parameters = tuple(
            inspect.signature(function, follow_wrapped=False).parameters.values()
        )
        if len(parameters) != 1 or parameters[0].kind not in (
            inspect.Parameter.POSITIONAL_ONLY,
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
        ):
            raise TypeError(
                "a stage callable must accept one StageContext argument positionally"
            )
        setattr(function, "__viper_stage__", definition)
        return function

    return decorate


def build[DecoratedStage: Callable[..., None]](
    *, config: type[BuildConfig]
) -> Callable[[DecoratedStage], DecoratedStage]:
    """Declare one build-stage callable."""
    return _stage_decorator("build", config)


def embed[DecoratedStage: Callable[..., None]](
    *, config: type[EmbedConfig]
) -> Callable[[DecoratedStage], DecoratedStage]:
    """Declare one embedding-stage callable."""
    return _stage_decorator("embed", config)


def diagnostic[DecoratedStage: Callable[..., None]](
    *, config: type[DiagnosticConfig]
) -> Callable[[DecoratedStage], DecoratedStage]:
    """Declare one terminal diagnostic-stage callable."""
    return _stage_decorator("diagnostic", config)


def train[DecoratedStage: Callable[..., None]](
    *, config: type[TrainConfig]
) -> Callable[[DecoratedStage], DecoratedStage]:
    """Declare one training-stage callable."""
    return _stage_decorator("train", config)


def eval[DecoratedStage: Callable[..., None]](
    *, config: type[EvalConfig]
) -> Callable[[DecoratedStage], DecoratedStage]:
    """Declare one eval-stage callable."""
    return _stage_decorator("eval", config)


def verify_stage_implementation_bytes(
    reference: StageImplementationRef,
    raw: bytes,
) -> None:
    """Compare one implementation file with its frozen byte identity."""
    if difference := mismatch(raw, reference.bytes, reference.sha256):
        raise StageDefinitionError(
            f"stage implementation {difference[0]} differs from its reference"
        )


def verify_stage_dependency_bytes(root: Path, reference: SnapshotFileRef) -> None:
    """Compare one workspace dependency with its frozen byte identity."""
    raw = (root / reference.path).read_bytes()
    if mismatch(raw, reference.bytes, reference.sha256):
        raise StageDefinitionError(
            f"stage dependency differs from its reference: {reference.path}"
        )


def load_stage_callable(
    path: Path,
    reference: StageImplementationRef,
    *,
    import_root: Path | None = None,
) -> Callable[[StageContext[Any]], None]:
    """Load and validate the exact decorated top-level callable in one file."""
    verify_stage_implementation_bytes(reference, path.read_bytes())
    try:
        with load_module(path, root=import_root) as (module, dependencies):
            value = getattr(module, reference.symbol, None)
            if value is None or not callable(value):
                raise StageDefinitionError(
                    "stage implementation symbol is not callable"
                )
            if getattr(value, "__module__", None) != module.__name__:
                raise StageDefinitionError(
                    "stage implementation symbol must be top-level"
                )
            definition = getattr(value, "__viper_stage__", None)
            if not isinstance(definition, StageDefinition):
                raise StageDefinitionError(
                    "stage implementation lacks a VIPER decorator"
                )
            config_source = inspect.getsourcefile(definition.config_type)
            setattr(value, "__viper_config_source__", config_source)
            setattr(
                value,
                "__viper_config_definition_sha256__",
                config_definition_sha256(definition.config_type),
            )
            setattr(
                value,
                "__viper_config_schema_sha256__",
                config_schema_sha256(definition.config_type),
            )
            setattr(value, "__viper_source_path__", str(path.resolve()))
            setattr(value, "__viper_workspace_modules__", dependencies)
    except StageDefinitionError:
        raise
    except Exception as exc:
        raise StageDefinitionError(
            "stage implementation module raised during import"
        ) from exc
    return cast(Callable[[StageContext[Any]], None], value)


def stage_definition(function: Callable[..., Any]) -> StageDefinition[Any]:
    """Return the decorator metadata attached to one stage callable."""
    definition = getattr(function, "__viper_stage__", None)
    if not isinstance(definition, StageDefinition):
        raise StageDefinitionError("callable lacks a VIPER stage decorator")
    return definition


def validate_stage_definition(
    repository_root: Path,
    stage: ComputationApplication,
) -> Callable[[StageContext[Any]], None]:
    """Load a decorated callable and verify its frozen stage and config class."""
    root = repository_root.resolve()
    implementation_path = root / stage.implementation.path
    for dependency in stage.implementation.dependencies:
        verify_stage_dependency_bytes(root, dependency)
    function = load_stage_callable(
        implementation_path,
        stage.implementation,
        import_root=root,
    )
    definition = stage_definition(function)
    if definition.kind != stage.kind:
        raise StageDefinitionError("stage decorator kind differs from the stage spec")
    if definition.config_type.__name__ != stage.config_type.symbol:
        raise StageDefinitionError(
            "stage decorator config class differs from ConfigTypeRef"
        )
    if (
        stage.config_type.definition_sha256 is not None
        and getattr(function, "__viper_config_definition_sha256__", None)
        != stage.config_type.definition_sha256
    ):
        raise StageDefinitionError("stage config definition differs from its reference")
    if (
        stage.config_type.schema_sha256 is not None
        and getattr(function, "__viper_config_schema_sha256__", None)
        != stage.config_type.schema_sha256
    ):
        raise StageDefinitionError("stage config schema differs from its reference")
    source_file = getattr(function, "__viper_config_source__", None)
    if (
        source_file is None
        or Path(source_file).resolve()
        != (
            root / stage.config_type.path
            if stage.config_type.owner == "workspace"
            else Path(inspect.getfile(Config)).resolve().parent / stage.config_type.path
        ).resolve()
    ):
        raise StageDefinitionError(
            "stage decorator config class comes from a different source file"
        )
    return function
