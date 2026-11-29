"""Define the workspace-facing stage callable and its live invocation context."""

from __future__ import annotations

import importlib.util
import inspect
import re
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from threading import RLock
from types import MappingProxyType, ModuleType
from typing import Annotated, Any, Generic, Literal, TypeVar, cast

import numpy as np
from pydantic import AwareDatetime, Field, model_validator

from . import keys
from ._schema import (
    SHA256,
    ArtifactName,
    ProtocolModel,
    PythonPath,
    RelPath,
    repo_file_paths_overlap,
)
from .artifact_values import (
    ArtifactObject,
    ResolvedArtifact,
    ResolvedSingleFileArtifact,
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
)
from .ids import EvalId, HumanId, InputName, MetricId, OutputName, RunId, StageId
from .inputs import (
    DownloadSourceClosureReceipt,
    InputRef,
    ResolvedInputRef,
)
from .metrics import MetricHandle, MetricObjectiveSpec
from .outputs import OutputDraft, OutputSpec, StageOutputs
from .randomness import JaxKey
from .references import CallableRef, ResolvedFileRef, byte_identity_mismatch
from .reuse import StageCompletion, StageReuseMode
from .roles import DataRole
from .runtime import (
    EnvSpec,
    ExecutionContext,
    GCEHostContext,
    ResolvedEnv,
    ResolvedGCEEnv,
)

ConfigT = TypeVar("ConfigT", bound=Config)
StageFileAccessMode = Literal["unrestricted", "declared"]

# Loading workspace code temporarily edits process-wide import state. Batch
# preflight calls must finish restoring that state before another load begins.
_STAGE_IMPORT_LOCK = RLock()


@dataclass(frozen=True, slots=True)
class StageContext(Generic[ConfigT]):
    """Give a running stage access to its declared inputs and outputs.

    config contains validated stage settings. metrics records measurements;
    numpy_generators and jax_keys supply the named randomness selected by the plan.
    """

    config: ConfigT
    inputs: Mapping[InputName, ArtifactObject]
    outputs: Mapping[OutputName, Path]
    metrics: Mapping[MetricId, MetricHandle]
    numpy_generators: Mapping[HumanId, np.random.Generator]
    jax_keys: Mapping[HumanId, JaxKey] = field(default_factory=dict)


class StageDependencyRef(ProtocolModel):
    """Identify a stage callable and its workspace dependencies."""

    path: PythonPath
    sha256: SHA256
    bytes: int = Field(gt=0)


class StageImplementationRef(CallableRef):
    """Identify one workspace-owned top-level stage callable by exact file bytes."""

    dependencies: tuple[StageDependencyRef, ...] = ()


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


class StageApplication(ProtocolModel):
    """Execution request recorded before a stage runs."""

    kind: str
    schema_version: Literal[2] = 2

    env: EnvSpec | None = None
    metric_ids: tuple[MetricId, ...] = ()

    outputs: StageOutputs[OutputSpec]

    @model_validator(mode="after")
    def validate_output_paths(self) -> StageApplication:
        """Require each output path to belong to its named stage and output."""
        if len(set(self.metric_ids)) != len(self.metric_ids):
            raise ValueError("stage metric IDs must be unique")

        output_roots: dict[RelPath, OutputName] = {}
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

            for previous_path, previous_name in output_roots.items():
                if repo_file_paths_overlap(output.path, previous_path):
                    raise ValueError(
                        f"output roots for {previous_name!r} and {name!r} "
                        f"overlap: {previous_path} and {output.path}"
                    )
            output_roots[output.path] = name

        return self


def validate_download_outputs(
    inputs: Mapping[InputName, HttpRequestSpec],
    outputs: StageOutputs[OutputDraft] | StageOutputs[OutputSpec],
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
    def validate_implementation_path(self) -> ComputationApplication:
        """Keep the workspace callable outside every declared artifact root."""
        for name, artifact in self.outputs.items():
            if repo_file_paths_overlap(artifact.path, self.implementation.path):
                raise ValueError(
                    f"artifact {name!r} path collides with the stage implementation"
                )
        return self

    @model_validator(mode="after")
    def validate_local_path_collisions(self) -> ComputationApplication:
        """Keep stored inputs, scripts, and artifact paths disjoint."""
        if self.input_roots == "download" and not self.inputs:
            raise ValueError("download input roots require at least one input")
        stored_inputs = {
            name: ref for name, ref in self.inputs.items() if ref.kind == "stored"
        }

        materialization_paths: dict[RelPath, InputName] = {}

        for name, ref in stored_inputs.items():
            for previous_path, previous_name in materialization_paths.items():
                if repo_file_paths_overlap(ref.path, previous_path):
                    raise ValueError(
                        f"input materialization paths for {previous_name!r} and "
                        f"{name!r} collide: {previous_path} and {ref.path}"
                    )

            materialization_paths[ref.path] = name

            if repo_file_paths_overlap(ref.path, self.implementation.path):
                raise ValueError(
                    f"input {name!r} path collides with the stage implementation"
                )

            for output_name, output in self.outputs.items():
                if repo_file_paths_overlap(output.path, ref.path):
                    raise ValueError(
                        f"output {output_name!r} path collides with input {name!r}"
                    )

        return self


class BuildApplication(ComputationApplication):
    """Request a workspace function that prepares data or other input artifacts."""

    kind: Literal["build"] = "build"  # pyright: ignore[reportIncompatibleVariableOverride]
    config: BuildConfig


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


class DiagnosticApplication(ComputationApplication):
    """Request a diagnostic stage with terminal outputs."""

    kind: Literal["diagnostic"] = "diagnostic"  # pyright: ignore[reportIncompatibleVariableOverride]
    config: DiagnosticConfig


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
        required_outputs = {keys.Train.MODEL, keys.Train.RESUME_STATE}
        missing = required_outputs - set(self.outputs.keys())
        if missing:
            raise ValueError(
                "training stages must declare terminal checkpoint artifacts: "
                + ", ".join(sorted(missing))
            )
        model_input = self.inputs.get(keys.Train.MODEL)
        state_input = self.inputs.get(keys.Train.RESUME_STATE)
        if (model_input is None) != (state_input is None):
            raise ValueError("checkpoint inputs must be declared together")
        if model_input is None or state_input is None:
            return self
        if model_input.kind != state_input.kind:
            raise ValueError("checkpoint inputs must use the same input kind")
        if model_input.kind == "stored" and state_input.kind == "stored":
            if any(
                value.data_role not in {DataRole.TRAIN, DataRole.VALIDATION}
                for value in (model_input, state_input)
            ):
                raise ValueError(
                    "stored checkpoint inputs require training or validation data"
                )
        if model_input.kind == "future" and state_input.kind == "future":
            if model_input.producer_stage_id != state_input.producer_stage_id:
                raise ValueError("checkpoint inputs must select one producer stage")
            if model_input.name != keys.Train.MODEL:
                raise ValueError("model input must select model")
            if state_input.name != keys.Train.RESUME_STATE:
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
        model_input = self.inputs.get(keys.Train.MODEL)
        if model_input is None:
            raise ValueError("eval requires a model input")
        dataset = self.inputs.get(keys.Eval.TEST)
        if dataset is None:
            raise ValueError("eval requires a test input")
        if dataset.kind != "stored":
            raise ValueError("test must be a stored input")
        if dataset.data_role not in {DataRole.TEST, DataRole.BENCHMARK}:
            raise ValueError("test has an invalid data role")
        reserved = {keys.Train.MODEL, keys.Eval.TEST}
        if reserved & set(self.split_inputs):
            raise ValueError("eval splits must differ from reserved inputs")
        if any(name not in self.inputs for name in self.split_inputs):
            raise ValueError("eval split input is absent")
        for split_name in self.split_inputs:
            split_input = self.inputs[split_name]
            if split_input.kind != "stored":
                raise ValueError(f"eval split input {split_name!r} must be stored")
            if split_input.data_role != dataset.data_role:
                raise ValueError(
                    f"eval split input {split_name!r} data_role must match test"
                )
        if model_input.kind == "future":
            if model_input.name != keys.Train.MODEL:
                raise ValueError("same-run eval must consume model")
        elif model_input.kind == "stored":
            if model_input.data_role not in {DataRole.TRAIN, DataRole.VALIDATION}:
                raise ValueError(
                    "stored eval model data_role must be training or validation"
                )
        elif model_input.data_role not in {DataRole.TRAIN, DataRole.VALIDATION}:
            raise ValueError(
                "external evaluation model data_role must be training or validation"
            )
        predictions = (
            self.outputs[keys.Eval.PREDICTIONS]
            if keys.Eval.PREDICTIONS in self.outputs.keys()
            else None
        )
        if predictions is None:
            raise ValueError("eval requires a predictions artifact")
        return self


ComputationApplicationUnion = (
    BuildApplication
    | EmbedApplication
    | DiagnosticApplication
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
        host = self.execution_context.host
        if self.env.kind != host.provider:
            raise ValueError("resolved env kind must match the observed host")
        if isinstance(self.env, ResolvedGCEEnv) and isinstance(
            host,
            GCEHostContext,
        ):
            if self.env.provisioning != host.provisioning:
                raise ValueError(
                    "resolved GCE provisioning source must match the observed host"
                )
            if self.env.machine_type != host.machine_type:
                raise ValueError(
                    "resolved machine type must match the observed host machine type"
                )

        compute = self.env.compute
        backend = self.execution_context.backend

        if compute.kind != backend.kind:
            raise ValueError("resolved compute kind must match the observed backend")

        if compute.kind == "cuda" and backend.kind == "cuda":
            if len(backend.gpu_devices) != compute.count:
                raise ValueError(
                    "observed CUDA device count must match the resolved compute"
                )
            if any(device.model != compute.model for device in backend.gpu_devices):
                raise ValueError(
                    "observed CUDA device models must match the resolved compute"
                )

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


DecoratedStage = TypeVar("DecoratedStage", bound=Callable[..., None])


@dataclass(frozen=True)
class StageDefinition(Generic[ConfigT]):
    """Store the stage kind and config class attached by one decorator."""

    kind: str
    config_type: type[ConfigT]


class StageDefinitionError(RuntimeError):
    """Report an invalid decorated stage or frozen implementation identity."""


def _stage_decorator(
    kind: str,
    config_type: type[ConfigT],
) -> Callable[[DecoratedStage], DecoratedStage]:
    """Create one stage decorator with fixed authoring metadata."""
    if not issubclass(config_type, Config):
        raise TypeError("stage config type must subclass Config")

    definition = StageDefinition(kind=kind, config_type=config_type)

    def decorate(function: DecoratedStage) -> DecoratedStage:
        """Validate the callable interface and attach its immutable definition."""
        parameters = tuple(inspect.signature(function).parameters.values())
        if len(parameters) != 1:
            raise TypeError("a stage callable must accept one StageContext argument")
        setattr(function, "__viper_stage__", definition)
        return function

    return decorate


def build(*, config: type[BuildConfig]) -> Callable[[DecoratedStage], DecoratedStage]:
    """Declare one build-stage callable."""
    return _stage_decorator("build", config)


def embed(*, config: type[EmbedConfig]) -> Callable[[DecoratedStage], DecoratedStage]:
    """Declare one embedding-stage callable."""
    return _stage_decorator("embed", config)


def diagnostic(
    *, config: type[DiagnosticConfig]
) -> Callable[[DecoratedStage], DecoratedStage]:
    """Declare one terminal diagnostic-stage callable."""
    return _stage_decorator("diagnostic", config)


def train(*, config: type[TrainConfig]) -> Callable[[DecoratedStage], DecoratedStage]:
    """Declare one training-stage callable."""
    return _stage_decorator("train", config)


def eval(*, config: type[EvalConfig]) -> Callable[[DecoratedStage], DecoratedStage]:
    """Declare one eval-stage callable."""
    return _stage_decorator("eval", config)


def verify_stage_implementation_bytes(
    reference: StageImplementationRef,
    raw: bytes,
) -> None:
    """Compare one implementation file with its frozen byte identity."""
    if mismatch := byte_identity_mismatch(raw, reference.bytes, reference.sha256):
        raise StageDefinitionError(
            f"stage implementation {mismatch[0]} differs from its reference"
        )


def verify_stage_dependency_bytes(root: Path, reference: StageDependencyRef) -> None:
    """Compare one workspace dependency with its frozen byte identity."""
    raw = (root / reference.path).read_bytes()
    if byte_identity_mismatch(raw, reference.bytes, reference.sha256):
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
    with _STAGE_IMPORT_LOCK:
        verify_stage_implementation_bytes(reference, path.read_bytes())
        module_name = f"_viper_stage_{path.stem}_{abs(hash(path.resolve()))}"
        module_spec = importlib.util.spec_from_file_location(module_name, path)
        if module_spec is None or module_spec.loader is None:
            raise StageDefinitionError(
                "stage implementation module could not be loaded"
            )
        module = importlib.util.module_from_spec(module_spec)
        sys.modules[module_name] = module
        resolved_import_root = None if import_root is None else import_root.resolve()
        import_roots: tuple[Path, ...] = ()
        if resolved_import_root is not None:
            source_root = resolved_import_root / "src"
            import_roots = (
                (source_root, resolved_import_root)
                if source_root.is_dir()
                else (resolved_import_root,)
            )
        inserted_paths = tuple(str(root) for root in import_roots)
        saved_modules: dict[str, ModuleType] = {}
        workspace_prefixes: set[str] = set()
        if import_roots:
            workspace_prefixes = {
                child.stem
                for root in import_roots
                for child in root.iterdir()
                if child.is_dir() or child.suffix == ".py"
            }
            # An example can run from VIPER's own repository. Keep the framework
            # module loaded so decorators use the same StageDefinition class.
            workspace_prefixes.discard(__name__.partition(".")[0])
            for name in tuple(sys.modules):
                if any(
                    name == prefix or name.startswith(f"{prefix}.")
                    for prefix in workspace_prefixes
                ):
                    saved_modules[name] = sys.modules.pop(name)
            for inserted_path in reversed(inserted_paths):
                sys.path.insert(0, inserted_path)
        try:
            module_spec.loader.exec_module(module)
            value = getattr(module, reference.symbol, None)
            if value is None or not callable(value):
                raise StageDefinitionError(
                    "stage implementation symbol is not callable"
                )
            if getattr(value, "__module__", None) != module_name:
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
            loaded_workspace_modules = {
                name: loaded_module
                for name, loaded_module in sys.modules.items()
                if any(
                    name == prefix or name.startswith(f"{prefix}.")
                    for prefix in workspace_prefixes
                )
            }
            setattr(
                value,
                "__viper_workspace_modules__",
                MappingProxyType(loaded_workspace_modules),
            )
        except Exception as exc:
            if isinstance(exc, StageDefinitionError):
                raise
            raise StageDefinitionError(
                "stage implementation module raised during import"
            ) from exc
        finally:
            sys.modules.pop(module_name, None)
            if import_roots:
                for inserted_path in inserted_paths:
                    sys.path.remove(inserted_path)
                for name in tuple(sys.modules):
                    if any(
                        name == prefix or name.startswith(f"{prefix}.")
                        for prefix in workspace_prefixes
                    ):
                        sys.modules.pop(name, None)
                sys.modules.update(saved_modules)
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
