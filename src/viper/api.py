"""Expose typed Python operations and the request protocol used by adapters.

Direct calls return the operation's value and raise ViperError for expected
failures. Use dispatch() for a protocol response with the operation name.
"""

from __future__ import annotations

import runpy
import sqlite3
import warnings
from collections.abc import Callable, Generator, Mapping
from contextlib import ExitStack, closing, contextmanager
from functools import wraps
from inspect import Parameter, signature
from pathlib import Path
from typing import (
    Annotated,
    Any,
    Literal,
    Protocol,
    Self,
    cast,
    get_args,
    get_type_hints,
    overload,
)

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    GetCoreSchemaHandler,
    GetPydanticSchema,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_core import core_schema

from . import publication
from ._artifact_selection import select_artifact
from ._local_scope import scoped_local_resolution
from ._offload import PublicationError, PublicationRetryError
from ._projections import WIRE_NAMES as _WIRE_NAMES
from ._schema import ArtifactName
from ._source import RunFetcher, run_git, run_source_policy
from ._storage_registry import StorageRegistryError
from ._tags import Tag, TagAction, Tags, edit_tags, read_tags
from ._terminal import (
    read_local_benchmark_terminal,
    read_local_run_terminal,
    read_run_document,
    run_key,
)
from ._workspace_save import SaveResult, WorkspaceStatus, save_workspace
from ._workspace_save import workspace_status as observe_workspace_status
from .artifact_values import ArtifactPointer, StageArtifactRef
from .artifacts import ArtifactStorageStatus, artifact_storage, artifact_storage_many
from .artifacts import artifact as saved_artifact
from .authoring import StageSelectionError
from .authoring import freeze_stage_plan as freeze_saved_stage
from .authoring import input as author_input
from .benchmark import BenchmarkResult
from .catalog import (
    ArtifactQuery,
    BenchmarkQuery,
    CatalogArtifact,
    CatalogBenchmark,
    CatalogMeasurement,
    CatalogPage,
    CatalogRefreshResult,
    CatalogResult,
    CatalogRun,
    CatalogRunSource,
    CatalogScanResult,
    MeasurementQuery,
    RunQuery,
    catalog,
    connect_catalog_reader,
)
from .cloud import PublicationTarget
from .evidence import (
    StorageFetcher,
    VerificationError,
    VerificationPolicy,
    VerifiedRunResult,
)
from .execution import export as execute_run_export
from .execution import finalize as recover_terminal
from .execution import stage as execute_stage_run
from .execution._attempt import execute_attempt as execute_run
from .execution._batch import run_many as execute_many
from .execution._benchmark import benchmark as execute_benchmark_run
from .execution._restore import restore as restore_run_artifacts
from .execution._stage import StageExecutionError
from .execution.errors import (
    BenchmarkExecutionError,
    RestoreError,
    RunAdmissionError,
    RunError,
    RunExportError,
)
from .execution.results import (
    ExperimentExecutionResult,
    RunExecutionResult,
    RunExportResult,
)
from .ids import InputName, OutputName, RunId, StageId
from .inspection import (
    AttemptJournalStatus,
    Comparison,
    InspectionError,
    RunLineage,
)
from .inspection import attempt_status as inspect_attempt_status
from .inspection import compare_runs as compare_verified_runs
from .inspection import lineage as build_lineage
from .inspection import plan_diff as compare_frozen_plans
from .journals import JournalPublicationResult
from .journals import publish_run_journal as publish_saved_journal
from .knowledge import (
    AssertionQuery,
    CatalogKnowledgeRecord,
    DiagnosticQuery,
    KnowledgePublicationResult,
    KnowledgeQuery,
    KnowledgeRecordEnvelope,
    SimilarityMatch,
    SimilarityQuery,
)
from .knowledge import knowledge as open_knowledge
from .preflight import PreflightReport, preflight_plan
from .references import (
    PlanFile,
    ResolvedFileRef,
    RunFile,
    RunKey,
)
from .repository import (
    InitConflict,
    InitError,
    PathError,
    resolve_execution_path,
    resolve_path,
    resolve_root,
    workspace_package_name,
)
from .repository import (
    init_workspace as create_workspace,
)
from .restoration import (
    RestoreResult,
    ViperCloudRunUri,
)
from .retention import RetentionPreference, set_artifact_policy
from .runs import (
    AttemptFile,
    RunPlan,
    RunResult,
)
from .runtime import PythonEnvironmentDiagnosis, diagnose_python_env
from .serialization import (
    document_digest,
    load_resolved_stage,
    load_stage_spec,
    parse_yaml_bytes,
)
from .stages import (
    StageApplicationUnion,
)
from .storage import (
    ArtifactStore,
    LocalStoreError,
    PublicationStatus,
    StorageConfigurationError,
    storage_root,
    workflow,
)
from .storage import publication_status as observe_publication
from .storage import retry_publication as recover_publication
from .verification import (
    verify_benchmark_result,
    verify_promoted_artifact,
    verify_run_result,
)
from .workspace import (
    WorkspaceError,
    attempt_directories,
)

OperationName = Literal[
    "validate_stage",
    "validate_resolved_stage",
    "validate_run_spec",
    "preflight",
    "freeze_stage_plan",
    "execute_stage",
    "run",
    "run_many",
    "retry",
    "finalize_run",
    "execute_benchmark",
    "export_run",
    "build_paper",
    "verify_paper",
    "env_doctor",
    "restore",
    "save",
    "workspace_status",
    "artifact_policy",
    "artifact_status",
    "export_pointer",
    "plan_diff",
    "lineage",
    "status",
    "publication_status",
    "retry_publication",
    "compare_runs",
    "verify_run",
    "verify_benchmark",
    "verify_pointer",
    "get_schema",
    "get_capabilities",
    "init_workspace",
    "catalog_rebuild",
    "catalog_pull",
    "catalog_scan",
    "catalog_tags",
    "catalog_tag",
    "search_runs",
    "search_results",
    "search_artifacts",
    "search_measurements",
    "search_benchmarks",
    "knowledge_refresh",
    "publish_run_journal",
    "search_knowledge",
    "publish_knowledge",
]
FailureOrigin = Literal["request", "application", "cli", "internal"]
ErrorCode = Literal[
    "invalid_request",
    "invalid_document",
    "not_found",
    "retrieval_failed",
    "write_conflict",
    "io_failed",
    "execution_failed",
    "verification_failed",
    "publication_failed",
    "cancelled",
    "internal_error",
]

_REDACTED = "<redacted>"
_SENSITIVE_FIELD_PARTS = (
    "authorization",
    "credential",
    "password",
    "secret",
    "token",
)


def _redact_public_value(value: Any, *, field_name: str = "") -> Any:
    """Redact credential-bearing fields from public details."""
    normalized_name = field_name.casefold()
    if any(part in normalized_name for part in _SENSITIVE_FIELD_PARTS):
        return _REDACTED
    if isinstance(value, Mapping):
        return {
            str(key): _redact_public_value(item, field_name=str(key))
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_redact_public_value(item) for item in value]
    return value


class APIModel(BaseModel):
    """Base model for stable API requests and results."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        ser_json_bytes="base64",
    )


class ViperFailure(APIModel):
    """Describe one expected failure at the API boundary."""

    status: Literal["error"] = "error"
    operation: OperationName | None
    origin: FailureOrigin
    code: ErrorCode
    message: str = Field(min_length=1)
    details: dict[str, Any] = Field(default_factory=dict)
    warnings: tuple[str, ...] = ()

    @field_validator("details", mode="before")
    @classmethod
    def redact_details(cls, value: Any) -> Any:
        """Redact secret-bearing fields before a failure can be serialized."""
        return _redact_public_value(value)


class ViperError(RuntimeError):
    """Carry one typed expected API failure to a Python caller."""

    def __init__(self, failure: ViperFailure) -> None:
        """Initialize the exception from one stable failure model."""
        super().__init__(failure.message)
        self.failure = failure


class SuccessModel(APIModel):
    """Base model for successful API results."""

    status: Literal["ok"] = "ok"
    operation: OperationName
    warnings: tuple[str, ...] = ()


class Response[Op: OperationName, Payload](SuccessModel):
    """Bind one operation to its typed result."""

    operation: Op
    result: Payload


class StageValidation[Op: OperationName](SuccessModel):
    """Return the stage kind at the supplied path."""

    operation: Op
    path: Path
    stage_kind: str


class ValidateRunSpecSuccess(SuccessModel):
    """Report the identity and stage order of one valid RunPlan."""

    operation: Literal["validate_run_spec"] = "validate_run_spec"  # pyright: ignore[reportIncompatibleVariableOverride]
    path: Path
    run_id: RunId
    stage_ids: tuple[StageId, ...]


class StageInputSelection(APIModel):
    """Name an input and select its artifact from a saved run."""

    name: InputName
    run_path: Path
    stage_id: StageId | None = None
    artifact_name: OutputName | None = None

    @model_validator(mode="after")
    def validate_selection(self) -> Self:
        """Require both output names, or neither for the terminal artifact."""
        if (self.stage_id is None) != (self.artifact_name is None):
            raise ValueError("stage_id and artifact_name must be supplied together")
        return self


class FreezeStagePlanSuccess(SuccessModel):
    """Return the frozen paths and immutable plan identity without executing it."""

    operation: Literal["freeze_stage_plan"] = "freeze_stage_plan"
    run_id: RunId
    stage_spec: Path
    run_spec: Path
    reference: PlanFile
    publication_path: Path | None = None


class RunCompletion[Op: OperationName](SuccessModel):
    """Identify the verified attempt and its publication independently of the call."""

    operation: Op
    run_id: RunId
    attempt_id: int = Field(ge=1)
    resolved_run: Path
    journal: Path
    reference: RunFile
    publication_path: Path | None = None

    @model_validator(mode="after")
    def check_attempt(self) -> Self:
        """A retry follows a previous attempt."""
        if self.operation not in {"run", "execute_stage", "retry", "finalize_run"} or (
            self.operation == "retry" and self.attempt_id < 2
        ):
            raise ValueError("expected a terminal execution with a valid attempt")
        return self

    @property
    def resolved_attempt(self) -> Path:
        """Derive the document location from the terminal run and attempt number."""
        return (
            self.resolved_run.parent
            / "attempts"
            / str(self.attempt_id)
            / "resolved.yaml"
        )

    @classmethod
    def from_execution(cls, operation: Op, result: RunExecutionResult) -> Self:
        """Take terminal identity only from the verified execution handoff."""
        attempt = result.record.successful_attempt_id
        assert attempt is not None
        return cls(
            operation=operation,
            run_id=result.run_id,
            attempt_id=attempt,
            resolved_run=result.path,
            journal=result.journal_path,
            reference=result.reference,
            publication_path=result.publication_path,
        )


class ExecuteBenchmarkSuccess(SuccessModel):
    """Return one independently executed and verified benchmark result."""

    operation: Literal["execute_benchmark"] = "execute_benchmark"  # pyright: ignore[reportIncompatibleVariableOverride]
    result: BenchmarkResult
    result_path: Path

    publication_path: Path | None = Field(
        default=None, description="Background publication operation, when present."
    )


class VerifyRunSuccess(SuccessModel):
    """Summarize one verified terminal run."""

    operation: Literal["verify_run"] = "verify_run"  # pyright: ignore[reportIncompatibleVariableOverride]
    run_id: RunId
    run_status: str
    successful_attempt_id: int | None
    stage_ids: tuple[StageId, ...]
    measurement_count: int


class VerifyBenchmarkSuccess(SuccessModel):
    """Summarize one verified benchmark result."""

    operation: Literal["verify_benchmark"] = "verify_benchmark"  # pyright: ignore[reportIncompatibleVariableOverride]
    benchmark_id: str
    run_id: RunId
    benchmark_status: str
    confirmation_attempt_id: int


class SchemaSuccess(SuccessModel):
    """Return one registered JSON Schema."""

    operation: Literal["get_schema"] = "get_schema"  # pyright: ignore[reportIncompatibleVariableOverride]
    name: str
    json_schema: dict[str, Any]


class CapabilitiesSuccess(SuccessModel):
    """Return installed API operations and execution backends."""

    operation: Literal["get_capabilities"] = "get_capabilities"  # pyright: ignore[reportIncompatibleVariableOverride]
    protocol_version: int
    operations: tuple[OperationName, ...]
    schemas: tuple[str, ...]
    execution_backends: tuple[str, ...]
    stage_kinds: tuple[str, ...]
    authoring_vocabulary: tuple[str, ...]


class InitWorkspaceSuccess(SuccessModel):
    """Report the root and files written for one starter workspace."""

    operation: Literal["init_workspace"] = "init_workspace"  # pyright: ignore[reportIncompatibleVariableOverride]
    repository_root: Path
    files: tuple[Path, ...]


class LocalRunPath(APIModel):
    """Select a terminal run document beneath the workspace root."""

    kind: Literal["local_path"] = "local_path"
    path: Path


class ViperCloudRunReference(APIModel):
    """Select a terminal run from one sealed Viper Cloud revision."""

    kind: Literal["viper_cloud_uri"] = "viper_cloud_uri"
    uri: ViperCloudRunUri


class IndexedRunReference(APIModel):
    """Select exactly one verified catalog run by its full ID."""

    kind: Literal["run_id"] = "run_id"
    run_id: RunId


WireRunSelector = RunId | ViperCloudRunUri | Path | RunFile


RestoreRequestReference = Annotated[
    LocalRunPath | ViperCloudRunReference | IndexedRunReference | RunFile,
    Field(discriminator="kind"),
]


class ArtifactPolicySuccess(SuccessModel):
    """Report the exact artifact whose local policy was updated."""

    operation: Literal["artifact_policy"] = "artifact_policy"
    artifact: StageArtifactRef
    preference: RetentionPreference


# Public type specializations emitted from Ontology.Reduction.
VerifyPointerSuccess = Response[Literal["verify_pointer"], int]
ExportPointerSuccess = Response[Literal["export_pointer"], ArtifactPointer]
LineageSuccess = Response[Literal["lineage"], RunLineage]
PreflightSuccess = Response[Literal["preflight"], PreflightReport]
StatusSuccess = Response[Literal["status"], AttemptJournalStatus]
ArtifactStatusSuccess = Response[
    Literal["artifact_status"],
    ArtifactStorageStatus | CatalogPage[ArtifactStorageStatus],
]
CatalogRebuildSuccess = Response[Literal["catalog_rebuild"], CatalogRefreshResult]
CatalogPullSuccess = Response[Literal["catalog_pull"], CatalogRefreshResult]
CatalogScanSuccess = Response[Literal["catalog_scan"], CatalogScanResult]
CompareRunsSuccess = Response[Literal["compare_runs"], Comparison]
EnvDoctorSuccess = Response[Literal["env_doctor"], PythonEnvironmentDiagnosis]
ExecuteStageSuccess = RunCompletion[Literal["execute_stage"]]
ExportRunSuccess = Response[Literal["export_run"], RunExportResult]
BuildPaperSuccess = Response[Literal["build_paper"], Path]
VerifyPaperSuccess = Response[Literal["verify_paper"], Path]
KnowledgeRefreshSuccess = Response[Literal["knowledge_refresh"], CatalogRefreshResult]
KnowledgeSearchSuccess = Response[
    Literal["search_knowledge"],
    CatalogPage[CatalogKnowledgeRecord] | CatalogPage[SimilarityMatch],
]
PlanDiffSuccess = Response[Literal["plan_diff"], Comparison]
PublicationStatusSuccess = Response[Literal["publication_status"], PublicationStatus]
PublishKnowledgeSuccess = Response[
    Literal["publish_knowledge"], KnowledgePublicationResult
]
PublishRunJournalSuccess = Response[
    Literal["publish_run_journal"], JournalPublicationResult
]
RestoreSuccess = Response[Literal["restore"], RestoreResult]
SaveSuccess = Response[Literal["save"], SaveResult]
WorkspaceStatusSuccess = Response[Literal["workspace_status"], WorkspaceStatus]
RetryPublicationSuccess = Response[Literal["retry_publication"], PublicationStatus]
RunManySuccess = Response[Literal["run_many"], ExperimentExecutionResult]
RunSuccess = RunCompletion[Literal["run"]]
RetrySuccess = RunCompletion[Literal["retry"]]
FinalizeRunSuccess = RunCompletion[Literal["finalize_run"]]
SearchArtifactsSuccess = Response[
    Literal["search_artifacts"], CatalogPage[CatalogArtifact]
]
SearchBenchmarksSuccess = Response[
    Literal["search_benchmarks"], CatalogPage[CatalogBenchmark]
]
SearchMeasurementsSuccess = Response[
    Literal["search_measurements"], CatalogPage[CatalogMeasurement]
]
CatalogTagsSuccess = Response[Literal["catalog_tags"], Tags]
CatalogTagSuccess = Response[Literal["catalog_tag"], Tags]
SearchRunsSuccess = Response[Literal["search_runs"], CatalogPage[CatalogRun]]
SearchResultsSuccess = Response[Literal["search_results"], CatalogPage[CatalogResult]]
ValidateResolvedStageSuccess = StageValidation[Literal["validate_resolved_stage"]]
ValidateStageSuccess = StageValidation[Literal["validate_stage"]]


def _load_model[ModelT: BaseModel](path: Path, model_type: type[ModelT]) -> ModelT:
    """Load one local YAML document through its concrete Pydantic model."""
    return model_type.model_validate(parse_yaml_bytes(path.read_bytes()))


def _application_error(
    operation: OperationName,
    code: ErrorCode,
    message: str,
    *,
    details: dict[str, Any] | None = None,
) -> ViperError:
    """Construct the application failure envelope with its original origin."""
    return ViperError(
        ViperFailure(
            operation=operation,
            origin="application",
            code=code,
            message=message,
            details={} if details is None else details,
        )
    )


_ERROR_CATEGORIES: tuple[tuple[tuple[type[Exception], ...], ErrorCode, str], ...] = (
    (
        (StageSelectionError, PublicationRetryError),
        "invalid_request",
        "request cannot be applied",
    ),
    (
        (FileExistsError, InitConflict),
        "write_conflict",
        "destination contains conflicting state",
    ),
    (
        (
            VerificationError,
            RunError,
            RunExportError,
            RestoreError,
            BenchmarkExecutionError,
        ),
        "verification_failed",
        "verification failed",
    ),
    ((PublicationError,), "publication_failed", "publication failed"),
    ((FileNotFoundError,), "not_found", "document path does not exist"),
    ((OSError, InitError), "io_failed", "input/output operation failed"),
    (
        (
            ValueError,
            yaml.YAMLError,
            sqlite3.Error,
            InspectionError,
            WorkspaceError,
            LocalStoreError,
            StorageRegistryError,
            StorageConfigurationError,
        ),
        "invalid_document",
        "document failed validation",
    ),
)


@contextmanager
def _errors(operation: OperationName, **details: Any) -> Generator[None]:
    """Translate expected boundary failures once, without exposing exception text."""
    try:
        yield
    except Exception as error:
        for exceptions, code, message in _ERROR_CATEGORIES:
            if isinstance(error, exceptions):
                raise _application_error(
                    operation,
                    code,
                    message,
                    details={
                        key: value.as_posix() if isinstance(value, Path) else value
                        for key, value in details.items()
                    },
                ) from error
        raise


def requires_git_root(operation: OperationName) -> bool:
    """Allow catalog queries and pull in configuration-only workspaces."""
    return operation not in {
        "artifact_policy",
        "save",
        "workspace_status",
        "artifact_status",
        "export_pointer",
        "catalog_pull",
        "catalog_scan",
        "catalog_tags",
        "catalog_tag",
        "get_schema",
        "get_capabilities",
    } and not (operation.startswith("search_"))


def _root(root: Path | None, operation: OperationName) -> Path:
    """Resolve one operation root or raise its typed API failure."""
    with _errors(operation, root=root):
        return resolve_root(root, require_git=requires_git_root(operation))


def _local_fetcher(
    repository_root: Path,
    fetcher: StorageFetcher | None,
) -> StorageFetcher:
    """Read both committed workspace source and locally stored run artifacts."""
    if fetcher is not None:
        return fetcher
    # Completed runs join Git source references to local artifact references.
    # Use the execution fetcher so verification follows both kinds of reference.
    remotes = run_git(repository_root, "remote", "-v").decode().splitlines()
    repository = next(
        (row.split()[1] for row in remotes if row.startswith("origin\t")), ""
    )
    return RunFetcher(repository_root, ArtifactStore(repository_root), repository)


OperationEffect = Literal["excluded", "observe", "read_effect", "execute"]
Handler = Callable[..., SuccessModel]
HANDLER_REGISTRY: dict[OperationName, Handler] = {}
_IMPLEMENTATIONS: dict[OperationName, Handler] = {}
OPERATION_EFFECTS: dict[OperationName, OperationEffect] = {}
REQUEST_REGISTRY: dict[OperationName, TypeAdapter[dict[str, Any]]] = {}
_LOCAL = frozenset({"fetcher", "left_fetcher", "right_fetcher"})


def _check_selection(operation: OperationName, args: dict[str, Any]) -> dict[str, Any]:
    """Enforce relations between arguments before any workspace access."""
    if operation in {"status", "artifact_policy"}:
        if (args["path"] is None) == (args["run_id"] is None):
            raise ValueError("select exactly one path or run_id")
    elif operation == "artifact_status":
        if args["query"] is not None and (
            args["run_id"] is not None or args["artifact"] is not None
        ):
            raise ValueError("use query or run_id/artifact, rather than both")
        if args["artifact"] is not None and args["run_id"] is None:
            raise ValueError("artifact requires run_id; use query for name filters")
    elif operation == "freeze_stage_plan":
        inputs = args["inputs"]
        if len({item.name for item in inputs}) != len(inputs):
            raise ValueError("input names must be unique")
    elif operation == "init_workspace":
        try:
            workspace_package_name(args["path"], args["package"])
        except InitError as exc:
            raise ValueError(str(exc)) from exc
    return args


def _request_adapter(
    operation: OperationName, handler: Handler, *, wire: bool = False
) -> TypeAdapter[dict[str, Any]]:
    """Validate the public signature or its explicit transport operands."""
    hints = get_type_hints(handler, include_extras=True)
    aliases = _WIRE_NAMES.get(operation, {}) if wire else {}

    def schema(_: Any, build: GetCoreSchemaHandler) -> core_schema.CoreSchema:
        fields: dict[str, core_schema.TypedDictField] = {}
        for name, param in signature(handler).parameters.items():
            if param.kind != Parameter.KEYWORD_ONLY:
                raise TypeError("operation arguments must be keyword-only")
            if name in _LOCAL:
                continue
            annotation = hints[name]
            required = param.default is Parameter.empty
            if name in aliases and name != "root":
                annotation = (
                    RestoreRequestReference
                    if operation == "restore"
                    else WireRunSelector
                )
                required = True
            if aliases and name == "trusted_source_repositories":
                annotation = Annotated[frozenset[str], Field(min_length=1)]
                required = True
            field = build.generate_schema(annotation)
            if not required:
                field = core_schema.with_default_schema(field, default=param.default)
            fields[aliases.get(name, name)] = core_schema.typed_dict_field(
                field, required=required
            )
        return core_schema.no_info_after_validator_function(
            lambda args: _check_selection(operation, args),
            core_schema.typed_dict_schema(fields, extra_behavior="forbid"),
        )

    return TypeAdapter(Annotated[dict[str, Any], GetPydanticSchema(schema)])


class _Operation(Protocol):
    """Preserve keyword completion while exposing the operation's direct value."""

    @overload
    def __call__[**P, Op: OperationName, Payload](
        self, handler: Callable[P, Response[Op, Payload]], /
    ) -> Callable[P, Payload]: ...

    @overload
    def __call__[**P, R: SuccessModel](
        self, handler: Callable[P, R], /
    ) -> Callable[P, R]: ...


def _operation(name: OperationName, effect: OperationEffect) -> _Operation:
    """Expose typed Python values and retain protocol responses for dispatch."""

    def register(handler: Handler) -> Callable[..., Any]:
        if name in HANDLER_REGISTRY:
            raise ValueError(f"duplicate operation {name}")
        adapter = _request_adapter(name, handler)
        params = signature(handler)
        dependencies = _LOCAL.intersection(params.parameters)
        aliases = _WIRE_NAMES.get(name, {})
        if not aliases.keys() <= params.parameters.keys():
            raise TypeError(f"unknown Python selector for {name}")
        wire_adapter = (
            _request_adapter(name, handler, wire=True) if aliases else adapter
        )

        @wraps(handler)
        def execute(**request: Any) -> SuccessModel:
            # Dispatch has already validated transport arguments and applied
            # workspace bindings. Translate only the declared wire selectors.
            for parameter, key in aliases.items():
                value = request.pop(key)
                if isinstance(value, LocalRunPath):
                    value = value.path
                elif isinstance(value, ViperCloudRunReference):
                    value = value.uri
                elif isinstance(value, IndexedRunReference):
                    value = value.run_id
                request[parameter] = value
            return handler(**request)

        @wraps(handler)
        def transport(**payload: Any) -> SuccessModel:
            return execute(**wire_adapter.validate_python(payload))

        @wraps(handler)
        def invoke(*args: Any, **kwargs: Any) -> Any:
            if args:
                raise TypeError("supply named operation arguments")
            local = {k: kwargs.pop(k) for k in dependencies if k in kwargs}
            response = handler(**adapter.validate_python(kwargs), **local)
            if isinstance(response, Response):
                for warning in response.warnings:
                    warnings.warn(warning, stacklevel=2)
                return response.result
            return response

        success = get_type_hints(handler)["return"]
        if issubclass(success, Response):
            payload = success.model_fields["result"].annotation
            invoke.__annotations__ = {
                **get_type_hints(handler, include_extras=True),
                "return": payload,
            }
            setattr(invoke, "__signature__", params.replace(return_annotation=payload))

        _IMPLEMENTATIONS[name] = execute
        HANDLER_REGISTRY[name] = transport
        REQUEST_REGISTRY[name] = wire_adapter
        OPERATION_EFFECTS[name] = effect
        return invoke

    return cast(_Operation, register)


@_operation("validate_stage", "excluded")
def validate_stage(*, path: Path) -> ValidateStageSuccess:
    """Validate one authored stage document."""
    with _errors("validate_stage", path=path):
        stage = load_stage_spec(path)
    return ValidateStageSuccess(
        operation="validate_stage", path=path, stage_kind=stage.kind
    )


@_operation("validate_resolved_stage", "excluded")
def validate_resolved_stage(*, path: Path) -> ValidateResolvedStageSuccess:
    """Validate a stage result record at the schema boundary."""
    with _errors("validate_resolved_stage", path=path):
        stage = load_resolved_stage(path)
    return ValidateResolvedStageSuccess(
        operation="validate_resolved_stage", path=path, stage_kind=stage.kind
    )


@_operation("validate_run_spec", "excluded")
def validate_run_spec(*, path: Path) -> ValidateRunSpecSuccess:
    """Validate one RunPlan document and return its ordered stage identities."""
    with _errors("validate_run_spec", path=path):
        run = _load_model(path, RunPlan)
    assert isinstance(run, RunPlan)
    return ValidateRunSpecSuccess(
        path=path,
        run_id=run.run_id,
        stage_ids=tuple(stage.stage_id for stage in run.stages),
    )


@_operation("preflight", "execute")
def preflight(
    *,
    trusted_source_repositories: Annotated[
        frozenset[str],
        Field(description="Additional repository URLs approved to supply code."),
    ] = frozenset(),
    run_spec: Path,
    root: Path | None = None,
) -> PreflightSuccess:
    """Check a committed plan and its host requirements before execution.

    Inspect the returned report's ready flag and checks. Preflight may load
    approved workspace code.
    """
    repository_root = _root(root or run_spec.absolute(), "preflight")
    report = preflight_plan(
        repository_root / run_spec if root is not None else run_spec.absolute(),
        root=repository_root,
        trusted_source_repositories=trusted_source_repositories,
    )
    return PreflightSuccess(operation="preflight", result=report)


@_operation("freeze_stage_plan", "execute")
def freeze_stage_plan(
    *,
    trusted_source_repositories: Annotated[
        frozenset[str],
        Field(description="Additional repository URLs approved to supply code."),
    ] = frozenset(),
    stage_spec: Path,
    root: Path | None = None,
    inputs: tuple[StageInputSelection, ...] = (),
    output: OutputName | None = None,
) -> FreezeStagePlanSuccess:
    """Freeze a saved stage with prior-run inputs, without executing it.

    Each input selects a saved run's terminal artifact or an exact named output.
    Execute the returned stage_spec separately. Existing frozen inputs are retained.
    """
    operation = "freeze_stage_plan"
    path = stage_spec if root is not None else stage_spec.absolute()
    root = _root(root or path, operation)
    with _errors(operation, path=path):
        with workflow(root):
            bindings = tuple(
                author_input(
                    item.name,
                    source=saved_artifact(
                        item.run_path,
                        item.artifact_name,
                        stage=item.stage_id,
                        root=root,
                        trusted_source_repositories=trusted_source_repositories,
                    ),
                )
                for item in inputs
            )
            frozen = freeze_saved_stage(
                path,
                root=root,
                inputs=bindings,
                output=output,
                trusted_source_repositories=trusted_source_repositories,
            )
    return FreezeStagePlanSuccess(
        run_id=frozen.run.run_id,
        stage_spec=frozen.stage_path,
        run_spec=root / frozen.reference.stored_at.path,
        reference=frozen.reference,
        publication_path=frozen.publication_path,
    )


@_operation("execute_stage", "execute")
def execute_stage(
    *,
    trusted_source_repositories: Annotated[
        frozenset[str],
        Field(description="Additional repository URLs approved to supply code."),
    ] = frozenset(),
    path: Path,
    root: Path | None = None,
    timeout_seconds: Annotated[float | None, Field(gt=0)] = None,
) -> ExecuteStageSuccess:
    """Execute a saved stage through the complete run lifecycle."""
    path = path if root is not None else path.absolute()
    root = _root(root or path, "execute_stage")
    with _execution_errors("execute_stage", path):
        result = execute_stage_run(
            path,
            root=root,
            timeout_seconds=timeout_seconds,
            trusted_source_repositories=trusted_source_repositories,
        )
    return ExecuteStageSuccess.from_execution("execute_stage", result)


def _admission_failure(
    operation: OperationName, error: RunAdmissionError, path: Path
) -> ViperError:
    """Report why a run could not start, with its ID and the suggested next step."""
    details = {
        "run_id": error.run_id,
        ("stage_spec" if operation == "execute_stage" else "run_spec"): path.as_posix(),
        "reason": error.reason,
        "next_action": "run" if error.reason == "no_history" else "status",
    }
    code: ErrorCode = (
        "write_conflict"
        if error.reason == "active_owner"
        else "verification_failed"
        if error.reason == "corrupt_history"
        else "invalid_request"
    )
    return _application_error(
        operation, code, "run admission rejected", details=details
    )


def _run_failure(
    operation: OperationName,
    error: RunError,
    message: str,
    run_spec: Path | None = None,
) -> ViperError:
    """Report a failed run and include the saved records needed to recover it."""
    result = error.result
    details: dict[str, Any] = {}
    attempt = None
    code: ErrorCode = "execution_failed"
    if result is not None:
        attempt = result.latest_attempt
        details = {
            "resolved_run": result.path.as_posix(),
            "journal": result.journal_path.as_posix(),
            "reference": result.reference.model_dump(mode="json"),
            "publication_path": (
                result.publication_path.as_posix() if result.publication_path else None
            ),
        }
        if run_spec is not None:
            details["run_spec"] = run_spec.as_posix()
        try:
            details["run_id"] = result.run_id
        except ValueError:
            # An executor result without verified identity still has recovery paths.
            pass
    elif error.confirmation is not None:
        confirmation = error.confirmation
        attempt = confirmation.attempt
        details = {
            "resolved_attempt": confirmation.attempt_path.as_posix(),
            "journal": confirmation.journal_path.as_posix(),
            "reference": confirmation.attempt_reference.model_dump(mode="json"),
        }
    if attempt is not None:
        details.update(attempt_id=attempt.attempt_id, attempt_status=attempt.status)
        if attempt.failure is not None:
            details["failure_code"] = attempt.failure.code
            details["stage_id"] = attempt.failure.stage_id
        if attempt.status == "cancelled":
            code = "cancelled"
    return _application_error(operation, code, message, details=details)


@contextmanager
def _execution_errors(
    operation: Literal["run", "retry", "execute_benchmark", "execute_stage"], path: Path
) -> Generator[None]:
    """Convert run exceptions to API errors without losing recovery information."""
    benchmark = operation == "execute_benchmark"
    label = (
        "benchmark confirmation"
        if benchmark
        else "single-stage run"
        if operation == "execute_stage"
        else operation
    )
    with _errors(operation, path=path):
        try:
            yield
        except RunAdmissionError as exc:
            raise _admission_failure(operation, exc, path) from exc
        except RunError as exc:
            raise _run_failure(
                operation,
                exc,
                f"{label} failed",
                None
                if benchmark
                else (
                    exc.result.path.with_name("spec.yaml")
                    if operation == "execute_stage" and exc.result is not None
                    else path
                ),
            ) from exc
        except WorkspaceError as exc:
            if operation == "execute_stage":
                raise _application_error(
                    operation,
                    "verification_failed",
                    "frozen stage plan verification failed",
                ) from exc
            message = "run workspace is active; inspect status"
            if not benchmark:
                message += " before another execution"
            raise _application_error(operation, "write_conflict", message) from exc
        except StageExecutionError as exc:
            raise _application_error(
                operation, "execution_failed", f"{label} failed"
            ) from exc


def _execute_run_request(
    repository_root: Path,
    operation: Literal["run", "retry"],
    *,
    path: Path,
    root: Path | None,
    timeout_seconds: float | None,
    trusted_source_repositories: frozenset[str],
) -> RunExecutionResult:
    """Execute a selected plan and map failures using the verified result."""
    with _execution_errors(operation, path):
        return execute_run(
            repository_root,
            path if root is not None else path.absolute(),
            timeout_seconds=timeout_seconds,
            retry=operation == "retry",
            trusted_source_repositories=trusted_source_repositories,
        )


@_operation("run", "execute")
def run_request(
    *,
    trusted_source_repositories: Annotated[
        frozenset[str],
        Field(description="Additional repository URLs approved to supply code."),
    ] = frozenset(),
    path: Path,
    root: Path | None = None,
    timeout_seconds: Annotated[float | None, Field(gt=0)] = None,
) -> RunSuccess:
    """Execute, publish, and verify one complete run on the active host.

    Pass the frozen run specification as path. The call waits for the terminal
    record. timeout_seconds bounds each worker. After a client timeout, check
    status by run_id before retrying. Execution errors carry available journal
    paths and immutable references.
    """
    repository_root = _root(root or path.absolute(), "run")
    result = _execute_run_request(
        repository_root,
        "run",
        path=path,
        root=root,
        timeout_seconds=timeout_seconds,
        trusted_source_repositories=trusted_source_repositories,
    )
    return RunSuccess.from_execution("run", result)


@_operation("retry", "execute")
def retry_request(
    *,
    trusted_source_repositories: Annotated[
        frozenset[str],
        Field(description="Additional repository URLs approved to supply code."),
    ] = frozenset(),
    path: Path,
    root: Path | None = None,
    timeout_seconds: Annotated[float | None, Field(gt=0)] = None,
) -> RetrySuccess:
    """Append an attempt to a previously failed or interrupted frozen plan.

    Inspect the journal and resolve the cause first. Pass the original run
    specification as path. Source or configuration changes require a new plan.
    """
    repository_root = _root(root or path.absolute(), "retry")
    result = _execute_run_request(
        repository_root,
        "retry",
        path=path,
        root=root,
        timeout_seconds=timeout_seconds,
        trusted_source_repositories=trusted_source_repositories,
    )
    return RetrySuccess.from_execution("retry", result)


@_operation("finalize_run", "execute")
def finalize_run(
    *,
    attempts: Annotated[
        tuple[AttemptFile, ...],
        Field(min_length=1, description="Complete ordered immutable attempt history."),
    ],
    root: Path | None = None,
    trusted_source_repositories: Annotated[
        frozenset[str],
        Field(description="Additional repository URLs approved to supply code."),
    ] = frozenset(),
) -> FinalizeRunSuccess:
    """Verify and publish a persisted successful attempt without running stages.

    Supply every ordinary attempt reference in allocation order. The ordinary
    verifier authenticates the frozen plan, evidence, and artifacts before
    finalization. A matching existing terminal retains its identity.
    """
    repository_root = _root(root, "finalize_run")
    with _errors("finalize_run"):
        result = recover_terminal(
            attempts,
            root=repository_root,
            trusted_source_repositories=trusted_source_repositories,
        )
    return FinalizeRunSuccess.from_execution("finalize_run", result)


@_operation("execute_benchmark", "execute")
def execute_benchmark(
    *,
    trusted_source_repositories: Annotated[
        frozenset[str],
        Field(description="Additional repository URLs approved to supply code."),
    ] = frozenset(),
    path: Path,
    root: Path | None = None,
    timeout_seconds: Annotated[float | None, Field(gt=0)] = None,
) -> ExecuteBenchmarkSuccess:
    """Execute and verify one independent benchmark confirmation.

    Independently confirm the saved candidate using the benchmark in its frozen
    plan. Inspect result.status, including failed criteria, and preserve result_path.
    """
    repository_root = _root(root or path.absolute(), "execute_benchmark")
    with _execution_errors("execute_benchmark", path):
        execution = execute_benchmark_run(
            repository_root,
            path if root is not None else path.absolute(),
            timeout_seconds=timeout_seconds,
            trusted_source_repositories=trusted_source_repositories,
        )
    return ExecuteBenchmarkSuccess(
        result=execution.record,
        result_path=execution.path,
        publication_path=execution.publication_path,
    )


@_operation("plan_diff", "observe")
def plan_diff(
    *,
    left_run_spec: Path,
    right_run_spec: Path,
    left_root: Path | None = None,
    right_root: Path | None = None,
) -> PlanDiffSuccess:
    """Compare two frozen plans, including their referenced stage specs."""
    left_root = _root(left_root or left_run_spec.absolute(), "plan_diff")
    right_root = _root(right_root or right_run_spec.absolute(), "plan_diff")
    with _errors(
        "plan_diff",
        left_run_spec=left_run_spec,
        right_run_spec=right_run_spec,
    ):
        result = compare_frozen_plans(
            left_run_spec.absolute() if left_root is None else left_run_spec,
            right_run_spec.absolute() if right_root is None else right_run_spec,
            left_root=left_root,
            right_root=right_root,
        )
    return PlanDiffSuccess(operation="plan_diff", result=result)


@_operation("status", "observe")
def status(
    *,
    path: Annotated[
        Path | None, Field(description="Path to the attempt journal.")
    ] = None,
    run_id: Annotated[
        RunId | None,
        Field(description="Run whose latest attempt journal is requested."),
    ] = None,
    root: Path | None = None,
) -> StatusSuccess:
    """Inspect the latest durable attempt state using either a journal path or run_id.

    Returns the journal path, latest state, event and terminal flag. Confirm process
    liveness separately before retry.
    """
    if run_id is not None:
        root = _root(root, "status")
        directory = root / ".viper/workspaces" / run_id
        try:
            resolve_path(
                root, directory.relative_to(root).as_posix(), operation="write"
            )
            attempts = attempt_directories(directory)
            if not attempts:
                raise FileNotFoundError("run has no durable attempts")
            attempt_id = max(attempts)
            directory = attempts[attempt_id]
            latest = directory / "control/journal.jsonl"
            path = resolve_path(
                root, latest.relative_to(root).as_posix(), operation="write"
            )
            if not path.is_file():
                raise _application_error(
                    "status",
                    "not_found",
                    "latest attempt journal is not yet available",
                    details={
                        "run_id": run_id,
                        "attempt_id": attempt_id,
                        "path": path.as_posix(),
                    },
                )
        except FileNotFoundError as exc:
            raise _application_error(
                "status",
                "not_found",
                "run has no durable attempts",
                details={"run_id": run_id},
            ) from exc
        except (OSError, ValueError, WorkspaceError) as exc:
            raise _application_error(
                "status",
                "invalid_document",
                "latest attempt journal is unavailable",
                details={"run_id": run_id},
            ) from exc
    assert path is not None
    with _errors("status", path=path):
        result = inspect_attempt_status(path)
    return StatusSuccess(
        operation="status",
        result=result.model_copy(
            update={"details": _redact_public_value(result.details)}
        ),
    )


def _publication_path(
    operation_path: Path, workspace: Path | None, operation: OperationName
) -> Path:
    """Confine the selected publication operand to its workspace."""
    root = _root(workspace or operation_path.absolute(), operation)
    path = (
        operation_path
        if operation_path.is_absolute()
        else operation_path.absolute()
        if workspace is None
        else root / operation_path
    )
    try:
        selected = resolve_path(
            root, path.relative_to(root).as_posix(), operation="read"
        )
        return selected
    except (OSError, ValueError, PublicationError) as exc:
        raise _application_error(
            operation,
            "invalid_document",
            "publication operation is unavailable or outside its workspace",
        ) from exc


def _public_publication_status(result: PublicationStatus) -> PublicationStatus:
    """Keep provider diagnostics in the durable operation record."""
    if result.error is None:
        return result
    return result.model_copy(
        update={"error": "publication failed; inspect the saved operation"}
    )


@_operation("publication_status", "observe")
def publication_status(
    *,
    root: Path | None = None,
    operation_path: Annotated[
        Path, Field(description="Publication operation path returned by execution.")
    ],
) -> PublicationStatusSuccess:
    """Inspect a publication_path returned by execution.

    Returns immediately with pending, failed or complete, job counts and safe error
    status. Scientific execution and upload completion are separate.
    """
    path = _publication_path(operation_path, root, "publication_status")
    with _errors("publication_status", operation_path=path):
        result = observe_publication(path)
    # Provider errors may contain endpoint or credential material. The original
    # record remains available to the workspace owner for investigation.
    result = _public_publication_status(result)
    return PublicationStatusSuccess(operation="publication_status", result=result)


@_operation("retry_publication", "execute")
def retry_publication(
    *,
    root: Path | None = None,
    operation_path: Annotated[
        Path, Field(description="Publication operation path returned by execution.")
    ],
) -> RetryPublicationSuccess:
    """Resume failed uploads for the existing publication operation.

    Inspect publication_status first. Use execute authorization; the original
    experiment remains saved.
    """
    path = _publication_path(operation_path, root, "retry_publication")
    with _errors("retry_publication", operation_path=path):
        result = recover_publication(path)
    result = _public_publication_status(result)
    return RetryPublicationSuccess(operation="retry_publication", result=result)


@_operation("workspace_status", "observe")
def workspace_status(*, root: Path | None = None) -> WorkspaceStatusSuccess:
    """Summarize registered snapshots and publication state without cloud I/O."""
    workspace = _root(root, "workspace_status")
    with _errors("workspace_status", root=workspace):
        return WorkspaceStatusSuccess(
            operation="workspace_status", result=observe_workspace_status(workspace)
        )


@_operation("save", "execute")
def save(
    *,
    root: Path | None = None,
    plan: Annotated[bool, Field(description="Preview without uploading.")] = False,
    handoff: Annotated[
        bool,
        Field(description="Close registration and queue verified GCS data for HF."),
    ] = False,
    timeout_seconds: Annotated[
        float | None, Field(gt=0, description="Maximum publication wait in seconds.")
    ] = None,
    expected_target: Annotated[
        PublicationTarget | None,
        Field(description="Require the configured save target to match this target."),
    ] = None,
) -> SaveSuccess:
    """Publish workspace snapshots and finish pending work for this target.

    With handoff, quiesce writers first and set VIPER_HF_REPOSITORY to the
    approved public dataset. A complete save returns its queued HF operation
    path without waiting for HF publication. Registration remains closed.
    """
    workspace = _root(root, "save")
    try:
        with _errors("save", root=workspace):
            return SaveSuccess(
                operation="save",
                result=save_workspace(
                    workspace,
                    plan=plan,
                    handoff=handoff,
                    timeout_seconds=timeout_seconds,
                    expected_target=expected_target,
                ),
            )
    except ViperError as error:
        if isinstance(error.__cause__, PublicationError) and str(
            error.__cause__
        ).startswith(
            (
                "Configure storage.destination",
                "Another viper save",
                "VIPER destination differs",
            )
        ):
            raise _application_error(
                "save", "invalid_request", str(error.__cause__)
            ) from error
        raise


@_operation("export_run", "excluded")
def export_run(
    *,
    run: RunKey,
    output: Path,
    root: Path | None = None,
    trusted_source_repositories: frozenset[str] | None = None,
) -> ExportRunSuccess:
    """Export a saved run by ID, manifest, cloud URI or immutable reference."""
    path = run.stored_at.path if isinstance(run, RunFile) else run
    with _errors("export_run", path=path):
        result = execute_run_export(
            run,
            output,
            root=root,
            trusted_source_repositories=trusted_source_repositories,
        )
    return ExportRunSuccess(operation="export_run", result=result)


def _paper(
    operation: Literal["build_paper", "verify_paper"],
    bindings: Path,
    root: Path | None,
    *,
    logo: bool = False,
) -> Path:
    """Execute a trusted local bindings script in the selected storage scope."""
    with _errors(operation, bindings=bindings):
        workspace, script = resolve_execution_path(
            bindings, root if root is not None else storage_root(), require_git=False
        )
        if script.suffix != ".py":
            raise _application_error(
                operation, "invalid_request", "expected a local Python bindings file"
            )
        with scoped_local_resolution(workspace):
            try:
                paper = runpy.run_path(str(script)).get("paper")
            except (ImportError, SyntaxError, SystemExit) as exc:
                raise _application_error(
                    operation, "invalid_document", "could not load paper bindings"
                ) from exc
            if not isinstance(paper, publication.Paper):
                raise _application_error(
                    operation,
                    "invalid_document",
                    "bindings must define paper as a Paper",
                )
            return (
                paper.build(logo=logo) if operation == "build_paper" else paper.verify()
            )


@_operation("build_paper", "excluded")
def build_paper(
    *,
    bindings: Path = Path("paper/bindings.py"),
    root: Path | None = None,
    logo: bool = False,
) -> BuildPaperSuccess:
    """Run trusted local Python bindings and build the paper PDF."""
    return BuildPaperSuccess(
        operation="build_paper", result=_paper("build_paper", bindings, root, logo=logo)
    )


@_operation("verify_paper", "excluded")
def verify_paper(
    *, bindings: Path = Path("paper/bindings.py"), root: Path | None = None
) -> VerifyPaperSuccess:
    """Run trusted local Python bindings and verify the existing paper PDF."""
    return VerifyPaperSuccess(
        operation="verify_paper", result=_paper("verify_paper", bindings, root)
    )


def _policy(repositories: frozenset[str]) -> VerificationPolicy:
    """Construct the verifier policy carried by one API request."""
    return VerificationPolicy(trusted_source_repositories=repositories)


def _verify_document[ModelT: BaseModel, VerifiedT](
    path: Path,
    root: Path | None,
    trusted_source_repositories: frozenset[str],
    operation: OperationName,
    model: type[ModelT],
    verify: Callable[..., VerifiedT],
    fetcher: StorageFetcher | None,
    **error_details: Any,
) -> VerifiedT:
    """Load and independently verify one saved protocol document."""
    repository_root = _root(root or path.absolute(), operation)
    fetcher = _local_fetcher(repository_root, fetcher)
    with _errors(operation, **(error_details or {"path": path})):
        return verify(
            _load_model(
                path.absolute() if root is None else repository_root / path,
                model,
            ),
            policy=_policy(trusted_source_repositories),
            fetcher=fetcher,
        )


def _verify_run(
    run: RunKey,
    root: Path | None,
    trusted_source_repositories: frozenset[str] | None,
    operation: OperationName,
    fetcher: StorageFetcher | None,
    **details: Any,
) -> VerifiedRunResult:
    """Resolve evidence and authorize source independently of submitted paths."""
    path = run.stored_at.path if isinstance(run, RunFile) else run
    with _errors(operation, **(details or {"path": path})), ExitStack() as readers:
        workspace, selected = run_key(run, root)
        workspace = _root(workspace, operation)
        policy, local_source = run_source_policy(root, trusted_source_repositories)
        if local_source is None:
            reader = _local_fetcher(workspace, fetcher)
        elif fetcher is not None:
            raise VerificationError("a custom fetcher requires explicit source trust")
        else:
            reader = RunFetcher(
                workspace,
                ArtifactStore(workspace),
                next(iter(policy.trusted_source_repositories)),
                local_source=local_source,
            )
        if fetcher is None and isinstance(reader, RunFetcher):
            readers.enter_context(reader)
        _, document = read_run_document(selected, root=workspace, fetcher=reader)
        return verify_run_result(document, policy=policy, fetcher=reader)


@_operation("verify_run", "read_effect")
def verify_run(
    *,
    run: RunKey,
    root: Path | None = None,
    trusted_source_repositories: frozenset[str] | None = None,
    fetcher: StorageFetcher | None = None,
) -> VerifyRunSuccess:
    """Verify a run by ID, manifest, cloud URI or immutable reference.

    Source defaults to the caller's local Git history. Pass approved repositories
    for external retrieval or a custom fetcher. Verification may execute loaders.
    """
    verified = _verify_run(
        run, root, trusted_source_repositories, "verify_run", fetcher
    )
    return VerifyRunSuccess(
        run_id=verified.plan.run.run_id,
        run_status=verified.result.status,
        successful_attempt_id=verified.result.successful_attempt_id,
        stage_ids=tuple(verified.resolved_stages),
        measurement_count=len(verified.measurements),
    )


@_operation("lineage", "read_effect")
def lineage(
    *,
    run: RunKey,
    root: Path | None = None,
    trusted_source_repositories: frozenset[str] | None = None,
    fetcher: StorageFetcher | None = None,
) -> LineageSuccess:
    """Verify a saved run and return its upstream lineage graph."""
    verified = _verify_run(run, root, trusted_source_repositories, "lineage", fetcher)
    result = build_lineage(verified)
    return LineageSuccess(operation="lineage", result=result)


@_operation("compare_runs", "read_effect")
def compare_runs(
    *,
    left: RunKey,
    right: RunKey,
    left_root: Path | None = None,
    right_root: Path | None = None,
    trusted_source_repositories: frozenset[str] | None = None,
    left_fetcher: StorageFetcher | None = None,
    right_fetcher: StorageFetcher | None = None,
) -> CompareRunsSuccess:
    """Verify two saved runs and compare their connected evidence."""
    verified_left, verified_right = (
        _verify_run(
            run,
            root,
            trusted_source_repositories,
            "compare_runs",
            fetcher,
            left_path=left.stored_at.path if isinstance(left, RunFile) else left,
            right_path=right.stored_at.path if isinstance(right, RunFile) else right,
        )
        for root, run, fetcher in (
            (left_root, left, left_fetcher),
            (right_root, right, right_fetcher),
        )
    )
    result = compare_verified_runs(verified_left, verified_right)
    return CompareRunsSuccess(operation="compare_runs", result=result)


@_operation("verify_benchmark", "read_effect")
def verify_benchmark(
    *,
    path: Path,
    root: Path | None = None,
    trusted_source_repositories: Annotated[frozenset[str], Field(min_length=1)],
    fetcher: StorageFetcher | None = None,
) -> VerifyBenchmarkSuccess:
    """Verify a saved benchmark result and its independent confirmation.

    Supply approved source repository URLs.
    """
    verified = _verify_document(
        path,
        root,
        trusted_source_repositories,
        "verify_benchmark",
        BenchmarkResult,
        verify_benchmark_result,
        fetcher,
    )
    benchmark = verified.run.plan.benchmark
    assert benchmark is not None
    return VerifyBenchmarkSuccess(
        benchmark_id=benchmark.benchmark_id,
        run_id=verified.run.plan.run.run_id,
        benchmark_status=verified.result.status,
        confirmation_attempt_id=verified.confirmation.attempt_id,
    )


@_operation("export_pointer", "read_effect")
def export_pointer(
    *,
    run: RunKey,
    name: ArtifactName | None = None,
    stage: StageId | None = None,
    root: Path | None = None,
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> ExportPointerSuccess:
    """Export the native pointer of a verified saved artifact."""
    with _errors("export_pointer"):
        selected = saved_artifact(
            run,
            name,
            stage=stage,
            root=root,
            trusted_source_repositories=trusted_source_repositories,
        )
    return ExportPointerSuccess(operation="export_pointer", result=selected.pointer)


@_operation("verify_pointer", "read_effect")
def verify_pointer(
    *,
    path: Path,
    root: Path | None = None,
    trusted_source_repositories: Annotated[frozenset[str], Field(min_length=1)],
    fetcher: StorageFetcher | None = None,
) -> VerifyPointerSuccess:
    """Verify one promoted artifact and report its physical file count."""
    artifact = _verify_document(
        path,
        root,
        trusted_source_repositories,
        "verify_pointer",
        ArtifactPointer,
        verify_promoted_artifact,
        fetcher,
    )
    return VerifyPointerSuccess(operation="verify_pointer", result=len(artifact.files))


@_operation("get_schema", "observe")
def get_schema(*, name: Annotated[str, Field(min_length=1)]) -> SchemaSuccess:
    """Return JSON Schema for one explicitly registered public type."""
    model = SCHEMA_REGISTRY.get(name)
    if model is None:
        raise _application_error(
            operation="get_schema",
            code="invalid_request",
            message="schema name is not registered",
            details={"name": name},
        )
    return SchemaSuccess(
        name=name,
        json_schema=(
            model if isinstance(model, TypeAdapter) else TypeAdapter(model)
        ).json_schema(),
    )


@_operation("env_doctor", "excluded")
def env_doctor() -> EnvDoctorSuccess:
    """Diagnose the active Python environment independently of execution."""
    diagnosis = diagnose_python_env()
    if not diagnosis.healthy:
        raise _application_error(
            operation="env_doctor",
            code="execution_failed",
            message="active Python environment violates strict requirements",
            details={"diagnosis": diagnosis.model_dump(mode="json")},
        )
    return EnvDoctorSuccess(operation="env_doctor", result=diagnosis)


@_operation("get_capabilities", "observe")
def get_capabilities() -> CapabilitiesSuccess:
    """Return installed operations and available execution backends."""
    return CapabilitiesSuccess(
        protocol_version=4,
        operations=OPERATIONS,
        schemas=tuple(sorted(SCHEMA_REGISTRY)),
        execution_backends=("trusted_local",),
        stage_kinds=("download", "build", "embed", "train", "eval", "diagnostic"),
        authoring_vocabulary=("config", "outputs", "workspace", "repository"),
    )


@_operation("init_workspace", "excluded")
def init_workspace(
    *,
    path: Path = Path("."),
    package: Annotated[
        str | None,
        Field(
            pattern="^[a-z][a-z0-9_]*$",
            description="Import package; defaults to the normalized directory name.",
        ),
    ] = None,
) -> InitWorkspaceSuccess:
    """Generate a starter workspace with data preparation and a benchmarked run."""
    with _errors("init_workspace", path=path):
        files = create_workspace(path, package)
    return InitWorkspaceSuccess(
        repository_root=path.resolve(),
        files=files,
    )


@_operation("restore", "execute")
def restore_artifacts(
    *,
    run: RunKey,
    root: Path | None = None,
    artifacts: tuple[StageArtifactRef, ...] = (),
    output: Path | None = None,
) -> RestoreSuccess:
    """Restore selected artifacts by run ID, manifest, cloud URI or reference."""
    path = run.stored_at.path if isinstance(run, RunFile) else run
    with _errors("restore", path=path):
        workspace, selected = run_key(run, root)
        result = restore_run_artifacts(
            selected,
            root=_root(workspace, "restore"),
            artifacts=artifacts,
            output=output,
        )
    return RestoreSuccess(operation="restore", result=result)


def _indexed_artifact(
    root: Path,
    run_id: RunId,
    selection: StageArtifactRef | ArtifactName | None,
    operation: OperationName,
) -> CatalogArtifact:
    """Resolve one unambiguous immutable artifact across every catalog page."""
    index = catalog(root=root)
    query = ArtifactQuery(run_ids=(run_id,), limit=500)
    artifacts: list[CatalogArtifact] = []
    while True:
        page = index.artifacts(query)
        artifacts.extend(page.items)
        if page.next_cursor is None:
            break
        query = query.model_copy(update={"cursor": page.next_cursor})
    if not artifacts:
        raise _application_error(
            operation,
            "not_found",
            "run has no indexed artifacts",
            details={"run_id": run_id},
        )
    if len({document_digest(item.run) for item in artifacts}) != 1:
        raise _application_error(
            operation,
            "invalid_request",
            "run ID matches multiple indexed run records",
            details={"run_id": run_id},
        )
    candidates = [
        StageArtifactRef(stage_id=item.stage_id, artifact_name=item.artifact_name)
        for item in artifacts
    ]
    try:
        selected = select_artifact(candidates, selection)
    except ValueError as error:
        absent = selection is not None and not any(
            candidate == selection or candidate.artifact_name == selection
            for candidate in candidates
        )
        raise _application_error(
            operation,
            "not_found" if absent else "invalid_request",
            "artifact is absent from the indexed run"
            if absent
            else "artifact selection is ambiguous; supply STAGE.ARTIFACT",
            details={
                "run_id": run_id,
                "artifacts": [
                    f"{item.stage_id}.{item.artifact_name}" for item in candidates
                ],
            },
        ) from error
    return artifacts[candidates.index(selected)]


@_operation("artifact_policy", "execute")
def artifact_policy(
    *,
    path: Path | None = None,
    run_id: RunId | None = None,
    preference: RetentionPreference,
    artifact: StageArtifactRef | ArtifactName | None = None,
    root: Path | None = None,
) -> ArtifactPolicySuccess:
    """Update one saved artifact's local retention preference."""
    if run_id is None:
        assert path is not None
        with _errors("artifact_policy", path=path):
            selected = set_artifact_policy(
                path,
                preference,
                artifact=artifact,
                root=root,
            )
    else:
        root = _root(root, "artifact_policy")
        indexed = _indexed_artifact(root, run_id, artifact, "artifact_policy")
        with _errors("artifact_policy", run_id=run_id):
            selected = set_artifact_policy(indexed, preference, root=root)
    return ArtifactPolicySuccess(artifact=selected, preference=preference)


@_operation("artifact_status", "observe")
def artifact_status(
    *,
    run_id: Annotated[
        RunId | None,
        Field(description="Exact producer run for a unique artifact selection."),
    ] = None,
    artifact: Annotated[
        StageArtifactRef | ArtifactName | None,
        Field(description="Output within run_id; a bare name must identify one stage."),
    ] = None,
    query: Annotated[
        ArtifactQuery | None,
        Field(description="Catalog filters and paging for matching artifacts."),
    ] = None,
    root: Annotated[
        Path | None,
        Field(description="Inspection workspace, inferred from the current directory."),
    ] = None,
) -> ArtifactStatusSuccess:
    """Observe exact or filtered catalog selections without reading payloads."""
    root = _root(root, "artifact_status")
    result: ArtifactStorageStatus | CatalogPage[ArtifactStorageStatus]
    if run_id is not None:
        indexed = _indexed_artifact(root, run_id, artifact, "artifact_status")
        with _errors("artifact_status", run_id=run_id):
            result = artifact_storage(indexed, root=root)
    else:
        page = catalog(root=root).artifacts(query or ArtifactQuery())
        with _errors("artifact_status", path=root):
            observations = artifact_storage_many(page.items, root=root)
        result = CatalogPage[ArtifactStorageStatus](
            items=observations, next_cursor=page.next_cursor
        )
    return ArtifactStatusSuccess(operation="artifact_status", result=result)


@_operation("run_many", "execute")
def run_many(
    *,
    trusted_source_repositories: Annotated[
        frozenset[str],
        Field(description="Additional repository URLs approved to supply code."),
    ] = frozenset(),
    run_specs: Annotated[tuple[Path, ...], Field(min_length=1)],
    root: Path | None = None,
    max_concurrency: Annotated[int, Field(ge=1)] = 1,
    timeout_seconds: Annotated[float | None, Field(gt=0)] = None,
    stop_on_failure: bool = False,
) -> RunManySuccess:
    """Execute committed run_specs with bounded max_concurrency.

    The returned batch lists all outcomes in runs, in input order. Check failed
    and skipped entries even when the call succeeds. stop_on_failure affects
    unscheduled work.
    """
    repository_root = _root(root or run_specs[0].absolute(), "run_many")
    with _errors("run_many", path=run_specs[0]):
        result = execute_many(
            repository_root,
            run_specs
            if root is not None
            else tuple(path.absolute() for path in run_specs),
            max_concurrency=max_concurrency,
            timeout_seconds=timeout_seconds,
            stop_on_failure=stop_on_failure,
            trusted_source_repositories=trusted_source_repositories,
        )
    return RunManySuccess(operation="run_many", result=result)


def _catalog_run_source(
    repository_root: Path,
    path: Path,
    repositories: frozenset[str],
    fetcher: StorageFetcher,
) -> CatalogRunSource:
    """Verify one local terminal file and recover its immutable store reference."""
    reference, resolved = read_local_run_terminal(
        repository_root,
        path,
        fetcher=fetcher if isinstance(fetcher, RunFetcher) else None,
    )
    verified = verify_run_result(
        resolved, policy=_policy(repositories), fetcher=fetcher
    )
    return CatalogRunSource.from_verified(reference, verified)


@_operation("catalog_rebuild", "execute")
def catalog_rebuild(
    *,
    root: Path | None = None,
    run_paths: tuple[Path, ...],
    benchmark_paths: Annotated[
        tuple[Path, ...],
        Field(description="Benchmark result files to index with their candidate runs."),
    ] = (),
    trusted_source_repositories: Annotated[frozenset[str], Field(min_length=1)],
    fetcher: StorageFetcher | None = None,
) -> CatalogRebuildSuccess:
    """Verify selected terminal runs and atomically rebuild the local catalog."""
    paths = (*run_paths, *benchmark_paths)
    repository_root = _root(
        root or (paths[0].absolute() if paths else None), "catalog_rebuild"
    )
    knowledge_fetcher = fetcher
    fetcher = _local_fetcher(repository_root, fetcher)
    with _errors("catalog_rebuild"):
        sources = tuple(
            _catalog_run_source(
                repository_root,
                path.absolute() if root is None else path,
                trusted_source_repositories,
                fetcher,
            )
            for path in run_paths
        )
        benchmarks = []
        for path in benchmark_paths:
            reference, result = read_local_benchmark_terminal(
                repository_root,
                path.absolute() if root is None else path,
                fetcher=fetcher if isinstance(fetcher, RunFetcher) else None,
            )
            verified = verify_benchmark_result(
                result,
                policy=_policy(trusted_source_repositories),
                fetcher=fetcher,
            )
            benchmarks.append((reference, verified))
        result = catalog(root=repository_root).rebuild(
            runs=sources,
            benchmarks=tuple(benchmarks),
            knowledge_fetcher=knowledge_fetcher,
        )
    return CatalogRebuildSuccess(operation="catalog_rebuild", result=result)


@_operation("catalog_scan", "execute")
def catalog_scan(
    *,
    root: Path | None = None,
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> CatalogScanSuccess:
    """Verify and index local publication records."""
    with _errors("catalog_scan"):
        root = _root(root, "catalog_scan")
        result = catalog(root=root).scan(
            trusted_source_repositories=trusted_source_repositories
        )
    return CatalogScanSuccess(operation="catalog_scan", result=result)


@_operation("catalog_pull", "execute")
def catalog_pull(
    *,
    root: Path | None = None,
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> CatalogPullSuccess:
    """Verify new cloud results and add them to the local catalog."""
    with _errors("catalog_pull"):
        root = _root(root, "catalog_pull")
        result = catalog(root=root).pull(
            trusted_source_repositories=trusted_source_repositories
        )
    return CatalogPullSuccess(operation="catalog_pull", result=result)


@_operation("catalog_tags", "observe")
def catalog_tags(*, root: Path | None = None) -> CatalogTagsSuccess:
    """List editable labels and their run IDs, including pending runs."""
    with _errors("catalog_tags"):
        root = _root(root, "catalog_tags")
        return CatalogTagsSuccess(operation="catalog_tags", result=read_tags(root))


@_operation("catalog_tag", "execute")
def catalog_tag(
    *,
    root: Path | None = None,
    action: TagAction,
    name: Tag,
    run_ids: tuple[RunId, ...] = (),
    new_name: Tag | None = None,
    query: RunQuery | None = None,
) -> CatalogTagSuccess:
    """Create, rename or delete a label, or change its run membership."""
    with _errors("catalog_tag"):
        root = _root(root, "catalog_tag")
        if query is not None:
            if action not in {"create", "add", "remove"} or run_ids:
                raise ValueError(
                    "a tag query selects members instead of explicit run IDs"
                )
            if query.cursor is not None or not query.model_dump(
                exclude_defaults=True, exclude={"limit", "cursor", "newest_first"}
            ):
                raise ValueError(
                    "a tag query requires an explicit filter, without a cursor"
                )
            selection = catalog(root=root)
            with closing(connect_catalog_reader(selection.path)) as connection:
                ids = {
                    item.run_id for item in selection._select_runs(connection, query)
                }
            if not ids:
                raise ValueError("no matching runs for tag query")
            run_ids = tuple(sorted(ids))
        return CatalogTagSuccess(
            operation="catalog_tag",
            result=edit_tags(root, action, name, run_ids=run_ids, new_name=new_name),
        )


@_operation("search_runs", "observe")
def search_runs(
    *, root: Path | None = None, query: RunQuery | None = None
) -> SearchRunsSuccess:
    """Find indexed runs by exact experiment, variant and status.

    The page lists runs oldest first by completion time and run identity.
    Follow next_cursor to reach the latest matching run.
    """
    repository_root = _root(root, "search_runs")
    return SearchRunsSuccess(
        operation="search_runs",
        result=catalog(root=repository_root).runs(query or RunQuery()),
    )


@_operation("search_results", "observe")
def search_results(
    *, root: Path | None = None, query: RunQuery | None = None
) -> SearchResultsSuccess:
    """List run-level verified outputs, latest measurements, and benchmarks."""
    repository_root = _root(root, "search_results")
    return SearchResultsSuccess(
        operation="search_results",
        result=catalog(root=repository_root).results(query or RunQuery()),
    )


@_operation("search_artifacts", "observe")
def search_artifacts(
    *, root: Path | None = None, query: ArtifactQuery | None = None
) -> SearchArtifactsSuccess:
    """Find artifact references by experiment, variant, stage, name, role or digest.

    Match each row's run identity to the chosen run.
    """
    repository_root = _root(root, "search_artifacts")
    return SearchArtifactsSuccess(
        operation="search_artifacts",
        result=catalog(root=repository_root).artifacts(query or ArtifactQuery()),
    )


@_operation("search_measurements", "observe")
def search_measurements(
    *, root: Path | None = None, query: MeasurementQuery | None = None
) -> SearchMeasurementsSuccess:
    """Read indexed scalar or named measurements and their original references.

    Filter by run_ids, stage_ids or metric_ids. Reuse preserves the original
    measurement occurrence.
    """
    repository_root = _root(root, "search_measurements")
    return SearchMeasurementsSuccess(
        operation="search_measurements",
        result=catalog(root=repository_root).measurements(query or MeasurementQuery()),
    )


@_operation("search_benchmarks", "observe")
def search_benchmarks(
    *, root: Path | None = None, query: BenchmarkQuery | None = None
) -> SearchBenchmarksSuccess:
    """Find indexed verified benchmark results and their candidate run references.

    Inspect status and metric evidence.
    """
    repository_root = _root(root, "search_benchmarks")
    return SearchBenchmarksSuccess(
        operation="search_benchmarks",
        result=catalog(root=repository_root).benchmarks(query or BenchmarkQuery()),
    )


@_operation("knowledge_refresh", "execute")
def knowledge_refresh(
    *, root: Path | None = None, heads: tuple[ResolvedFileRef, ...] = ()
) -> KnowledgeRefreshSuccess:
    """Rebuild knowledge from manifest heads while retaining execution indexes ."""
    repository_root = _root(root, "knowledge_refresh")
    result = catalog(root=repository_root).refresh_knowledge(heads)
    return KnowledgeRefreshSuccess(operation="knowledge_refresh", result=result)


@_operation("publish_run_journal", "execute")
def publish_run_journal(
    *,
    root: Path | None = None,
    resolved_run: Annotated[
        Path,
        Field(
            description="Saved terminal result, absolute or relative to the workspace."
        ),
    ],
    trusted_source_repositories: Annotated[
        frozenset[str],
        Field(
            min_length=1,
            description="Trusted repositories whose saved artifact loaders may run.",
        ),
    ],
) -> PublishRunJournalSuccess:
    """Parse and encode the journal of a saved run."""
    repository_root = _root(root or resolved_run.absolute(), "publish_run_journal")
    result = publish_saved_journal(
        resolved_run.absolute() if root is None else resolved_run,
        root=repository_root,
        trusted_source_repositories=trusted_source_repositories,
    )
    return PublishRunJournalSuccess(operation="publish_run_journal", result=result)


@_operation("search_knowledge", "observe")
def search_knowledge(
    *, root: Path | None = None, query: KnowledgeQuery
) -> KnowledgeSearchSuccess:
    """Query the catalog with one typed knowledge filter."""
    root = _root(root, "search_knowledge")
    index = catalog(root=root)
    if isinstance(query, DiagnosticQuery):
        page = index.diagnostics(query)
    elif isinstance(query, AssertionQuery):
        page = index.assertions(query)
    else:
        page = index.similar(query)
    return KnowledgeSearchSuccess(operation="search_knowledge", result=page)


@_operation("publish_knowledge", "execute")
def publish_knowledge(
    *, root: Path | None = None, record: KnowledgeRecordEnvelope
) -> PublishKnowledgeSuccess:
    """Publish one immutable typed knowledge record."""
    root = _root(root, "publish_knowledge")
    return PublishKnowledgeSuccess(
        operation="publish_knowledge",
        result=open_knowledge(root=root).publish(record.value),
    )


OPERATIONS: tuple[OperationName, ...] = get_args(OperationName)
if set(OPERATIONS) != set(HANDLER_REGISTRY):
    raise RuntimeError("incomplete operation registry")
HANDLER_REGISTRY = {key: HANDLER_REGISTRY[key] for key in OPERATIONS}
REQUEST_REGISTRY = {key: REQUEST_REGISTRY[key] for key in OPERATIONS}


def operation_success_model(operation: OperationName) -> type[SuccessModel]:
    """Resolve the concrete success model from the registered handler's annotation."""
    result = get_type_hints(HANDLER_REGISTRY[operation])["return"]
    if not isinstance(result, type) or not issubclass(result, SuccessModel):
        raise TypeError(f"{operation} handler has no concrete success model")
    return result


_MODELS = {
    model
    for operation, request in REQUEST_REGISTRY.items()
    for model in (operation_success_model(operation),)
}
# Pydantic also installs parameterized types with implementation-specific names.
# Only declared public identifiers belong in the researcher-facing protocol.
SCHEMA_REGISTRY: dict[str, Any] = {
    name: model
    for name, model in tuple(globals().items())
    if name.isidentifier()
    and not name.startswith("_")
    and isinstance(model, type)
    and model in _MODELS
}
if len(SCHEMA_REGISTRY) != len(_MODELS) or set(SCHEMA_REGISTRY.values()) != _MODELS:
    raise RuntimeError("each operation model requires one public schema name")
SCHEMA_REGISTRY.update(
    {f"{op}.request": adapter for op, adapter in REQUEST_REGISTRY.items()}
)
SCHEMA_REGISTRY.update(
    {
        "ArtifactPointer": ArtifactPointer,
        "BenchmarkResult": BenchmarkResult,
        "RunPlan": RunPlan,
        "RunResult": RunResult,
        "StageApplicationUnion": StageApplicationUnion,
        "ViperFailure": ViperFailure,
        **{
            model.__name__: model
            for model in (
                DiagnosticQuery,
                AssertionQuery,
                SimilarityQuery,
            )
        },
    }
)


def request_failure(operation: OperationName, error: ValueError) -> ViperFailure:
    """Return safe request rejection details and redact supplied values."""
    return ViperFailure(
        operation=operation,
        origin="request",
        code="invalid_request",
        message="request failed schema validation"
        if isinstance(error, ValidationError)
        else str(error),
        details={
            "errors": error.errors(
                include_url=False, include_context=False, include_input=False
            )
        }
        if isinstance(error, ValidationError)
        else {},
    )


def dispatch(
    operation: OperationName,
    payload: Mapping[str, Any],
    *,
    bind: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
) -> SuccessModel | ViperFailure:
    """Validate one raw request, bind adapter operands, and execute its operation."""
    request_type = REQUEST_REGISTRY[operation]
    try:
        request = request_type.validate_python(dict(payload))
        if bind is not None:
            request = bind(request)
    except ValueError as exc:
        return request_failure(operation, exc)
    except OSError:
        return request_failure(operation, ValueError("request path is unavailable"))
    try:
        return _IMPLEMENTATIONS[operation](**request)
    except ViperError as exc:
        return exc.failure
    except Exception as exc:
        code: ErrorCode = "internal_error"
        message = "unexpected application failure"
        if operation.startswith("search_") or operation in {
            "artifact_status",
            "artifact_policy",
        }:
            if isinstance(exc, FileNotFoundError):
                code, message = (
                    "not_found",
                    "catalog is missing; populate it with catalog_rebuild",
                )
            elif isinstance(exc, PathError):
                code, message = (
                    "invalid_request",
                    "catalog path violates workspace confinement",
                )
            elif isinstance(exc, OSError):
                code, message = "io_failed", "catalog could not be read"
            elif isinstance(exc, (sqlite3.DatabaseError, ValidationError)):
                code, message = (
                    "invalid_document",
                    "catalog is unreadable or invalid; remove the derived index "
                    "and rebuild it with catalog_rebuild",
                )
            elif isinstance(exc, ValueError) and str(exc) in {
                "catalog cursor offset is invalid",
                "catalog cursor belongs to another query",
                "similarity query vector cannot be zero",
                "similarity query width differs from its view",
            }:
                code, message = "invalid_request", str(exc)
        return ViperFailure(
            operation=operation,
            origin="internal" if code == "internal_error" else "application",
            code=code,
            message=message,
        )


def result_json_bytes(result: APIModel) -> bytes:
    """Encode one API result with its model's JSON rules and trailing newline."""
    return f"{result.model_dump_json()}\n".encode()


# Keep these names explicit for type checkers. The registry test guards drift.
__all__ = [
    "APIModel",
    "ArtifactPolicySuccess",
    "ArtifactStatusSuccess",
    "BuildPaperSuccess",
    "CapabilitiesSuccess",
    "CatalogPullSuccess",
    "CatalogRebuildSuccess",
    "CatalogScanSuccess",
    "CatalogTagSuccess",
    "CatalogTagsSuccess",
    "CompareRunsSuccess",
    "EnvDoctorSuccess",
    "ErrorCode",
    "ExecuteBenchmarkSuccess",
    "ExecuteStageSuccess",
    "ExportPointerSuccess",
    "ExportRunSuccess",
    "FailureOrigin",
    "FinalizeRunSuccess",
    "FreezeStagePlanSuccess",
    "InitWorkspaceSuccess",
    "KnowledgeRefreshSuccess",
    "KnowledgeSearchSuccess",
    "LineageSuccess",
    "LocalRunPath",
    "OperationName",
    "PlanDiffSuccess",
    "PreflightSuccess",
    "PublicationStatusSuccess",
    "PublishKnowledgeSuccess",
    "PublishRunJournalSuccess",
    "Response",
    "RestoreRequestReference",
    "RestoreSuccess",
    "RetryPublicationSuccess",
    "RetrySuccess",
    "RunManySuccess",
    "RunSuccess",
    "SaveSuccess",
    "SchemaSuccess",
    "SearchArtifactsSuccess",
    "SearchBenchmarksSuccess",
    "SearchMeasurementsSuccess",
    "SearchResultsSuccess",
    "SearchRunsSuccess",
    "StageInputSelection",
    "StatusSuccess",
    "SuccessModel",
    "ValidateResolvedStageSuccess",
    "ValidateRunSpecSuccess",
    "ValidateStageSuccess",
    "VerifyBenchmarkSuccess",
    "VerifyPaperSuccess",
    "VerifyPointerSuccess",
    "VerifyRunSuccess",
    "ViperCloudRunReference",
    "ViperError",
    "ViperFailure",
    "WorkspaceStatusSuccess",
    "artifact_policy",
    "artifact_status",
    "build_paper",
    "catalog_pull",
    "catalog_rebuild",
    "catalog_scan",
    "catalog_tag",
    "catalog_tags",
    "compare_runs",
    "dispatch",
    "env_doctor",
    "execute_benchmark",
    "execute_stage",
    "export_pointer",
    "finalize_run",
    "freeze_stage_plan",
    "get_capabilities",
    "get_schema",
    "init_workspace",
    "knowledge_refresh",
    "lineage",
    "plan_diff",
    "preflight",
    "publication_status",
    "publish_knowledge",
    "publish_run_journal",
    "restore_artifacts",
    "result_json_bytes",
    "retry_publication",
    "run_many",
    "save",
    "search_artifacts",
    "search_benchmarks",
    "search_knowledge",
    "search_measurements",
    "search_results",
    "search_runs",
    "status",
    "validate_resolved_stage",
    "validate_run_spec",
    "validate_stage",
    "verify_benchmark",
    "verify_paper",
    "verify_pointer",
    "verify_run",
    "workspace_status",
]
