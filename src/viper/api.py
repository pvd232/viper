"""Expose VIPER operations through one typed Python API."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal, Self, TypeVar, get_type_hints

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_validator,
)

from ._artifact_selection import select_artifact
from ._offload import PublicationError, PublicationRetryError
from ._schema import ArtifactName
from ._source import RunFetcher, run_git
from ._storage_registry import StorageRegistryError
from ._terminal import read_local_benchmark_terminal, read_local_run_terminal
from .artifact_values import ArtifactPointer, StageArtifactRef
from .artifacts import ArtifactStorageStatus, artifact_storage, artifact_storage_many
from .authoring import StageSelectionError, run_artifact
from .authoring import freeze_stage_plan as freeze_saved_stage
from .authoring import input as author_input
from .benchmark import BenchmarkResult
from .catalog import (
    ArtifactPage,
    ArtifactQuery,
    BenchmarkPage,
    BenchmarkQuery,
    CatalogArtifact,
    CatalogBenchmarkSource,
    CatalogPage,
    CatalogRefreshResult,
    CatalogRunSource,
    MeasurementPage,
    MeasurementQuery,
    RunPage,
    RunQuery,
    catalog,
)
from .evidence import (
    StorageFetcher,
    VerificationError,
    VerificationPolicy,
)
from .execution import stage as execute_stage_run
from .execution._attempt import execute_attempt as execute_run
from .execution._batch import run_many as execute_many
from .execution._benchmark import benchmark as execute_benchmark_run
from .execution._export import export_run as execute_run_export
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
    InspectionError,
    PlanDiff,
    RunComparison,
    RunLineage,
)
from .inspection import attempt_status as inspect_attempt_status
from .inspection import compare_runs as compare_verified_runs
from .inspection import lineage as build_lineage
from .inspection import plan_diff as compare_frozen_plans
from .journal import AttemptState
from .journals import JournalPublicationResult
from .journals import publish_run_journal as publish_saved_journal
from .knowledge import (
    AssertionQuery,
    DiagnosticQuery,
    KnowledgePage,
    KnowledgePublicationResult,
    KnowledgeQuery,
    KnowledgeRecordEnvelope,
    SimilarityPage,
    SimilarityQuery,
)
from .knowledge import knowledge as open_knowledge
from .preflight import PreflightCheck, preflight_plan
from .references import (
    ResolvedFileRef,
    RunPlanRef,
    RunResultRef,
)
from .repository import (
    InitConflict,
    InitError,
    PathError,
    resolve_path,
    resolve_root,
    workspace_package_name,
)
from .repository import (
    init_workspace as create_workspace,
)
from .restoration import (
    ArtifactRestoreSelector,
    RestoreResult,
    ViperCloudRunUri,
)
from .retention import RetentionPreference, set_artifact_policy
from .runs import (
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
    "execute_benchmark",
    "export_run",
    "env_doctor",
    "restore",
    "artifact_policy",
    "artifact_status",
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
    "catalog_refresh",
    "catalog_sync",
    "search_runs",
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


class PathRequest(APIModel):
    """Select one local protocol document."""

    path: Path


class ValidateStageRequest(PathRequest):
    """Select one frozen stage application."""


class ValidateStageSuccess(SuccessModel):
    """Report the kind of a valid stage application."""

    operation: Literal["validate_stage"] = "validate_stage"  # pyright: ignore[reportIncompatibleVariableOverride]
    path: Path
    stage_kind: str


class ValidateResolvedStageRequest(PathRequest):
    """Select one stage result record."""


class ValidateResolvedStageSuccess(SuccessModel):
    """Report the kind of a valid stage result."""

    operation: Literal["validate_resolved_stage"] = "validate_resolved_stage"  # pyright: ignore[reportIncompatibleVariableOverride]
    path: Path
    stage_kind: str


class ValidateRunSpecRequest(PathRequest):
    """Select one frozen RunPlan document."""


class ValidateRunSpecSuccess(SuccessModel):
    """Report the identity and stage order of one valid RunPlan."""

    operation: Literal["validate_run_spec"] = "validate_run_spec"  # pyright: ignore[reportIncompatibleVariableOverride]
    path: Path
    run_id: RunId
    stage_ids: tuple[StageId, ...]


class _OptionalSourceTrust(APIModel):
    """Carry additional user-approved executable source repositories."""

    trusted_source_repositories: frozenset[str] = Field(
        default=frozenset(),
        description="Additional repository URLs approved to supply code.",
    )


class PreflightRequest(_OptionalSourceTrust):
    """Select one local frozen plan for complete pre-execution inspection."""

    run_spec: Path
    root: Path | None = None


class PreflightSuccess(SuccessModel):
    """Return every applicable check and the resulting readiness decision."""

    operation: Literal["preflight"] = "preflight"  # pyright: ignore[reportIncompatibleVariableOverride]
    run_id: RunId | None
    ready: bool
    checks: tuple[PreflightCheck, ...]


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


class FreezeStagePlanRequest(_OptionalSourceTrust):
    """Author a saved stage's standalone plan before execution."""

    stage_spec: Path
    root: Path | None = None
    inputs: tuple[StageInputSelection, ...] = ()
    output: OutputName | None = None

    @model_validator(mode="after")
    def validate_input_names(self) -> Self:
        """Reject duplicate named selections before resolving producers."""
        if len({item.name for item in self.inputs}) != len(self.inputs):
            raise ValueError("input names must be unique")
        return self


class FreezeStagePlanSuccess(SuccessModel):
    """Return the frozen paths and immutable plan identity without executing it."""

    operation: Literal["freeze_stage_plan"] = "freeze_stage_plan"
    run_id: RunId
    stage_spec: Path
    run_spec: Path
    reference: RunPlanRef
    publication_path: Path | None = None


class ExecuteStageRequest(_OptionalSourceTrust):
    """Select one frozen stage for complete single-stage run execution."""

    stage_spec: Path
    root: Path | None = None
    timeout_seconds: float | None = Field(default=None, gt=0)


class RunRequest(_OptionalSourceTrust):
    """Select one frozen plan for complete execution on the active host."""

    run_spec: Path
    root: Path | None = None
    timeout_seconds: float | None = Field(default=None, gt=0)


class _RunCompletion(SuccessModel):
    """Carry the common fields of an independently verified terminal run."""

    run_id: RunId
    attempt_id: int = Field(ge=1)
    resolved_run: Path
    journal: Path
    reference: RunResultRef
    publication_path: Path | None = Field(
        default=None, description="Background publication operation, when present."
    )

    @classmethod
    def _from_execution(cls, result: RunExecutionResult, **fields: Any) -> Self:
        """Use the verified execution handoff for the public completion identity."""
        attempt_id = result.record.successful_attempt_id
        assert attempt_id is not None
        return cls(
            run_id=result.run_id,
            attempt_id=attempt_id,
            resolved_run=result.path,
            journal=result.journal_path,
            reference=result.reference,
            publication_path=result.publication_path,
            **fields,
        )


class RunSuccess(_RunCompletion):
    """Report the terminal document written by one verified run."""

    operation: Literal["run"] = "run"
    resolved_attempt: Path


class ExecuteStageSuccess(_RunCompletion):
    """Report the verified terminal record of a complete single-stage run."""

    operation: Literal["execute_stage"] = "execute_stage"
    resolved_attempt: Path


class RetryRequest(RunRequest):
    """Select a failed frozen run for one new attempt."""


class RetrySuccess(_RunCompletion):
    """Report the terminal document written by one successful retry."""

    operation: Literal["retry"] = "retry"
    attempt_id: int = Field(ge=2)


class ExecuteBenchmarkRequest(_OptionalSourceTrust):
    """Select a candidate run for its frozen benchmark."""

    resolved_run: Path
    root: Path | None = None
    timeout_seconds: float | None = Field(default=None, gt=0)


class ExecuteBenchmarkSuccess(SuccessModel):
    """Return one independently executed and verified benchmark result."""

    operation: Literal["execute_benchmark"] = "execute_benchmark"  # pyright: ignore[reportIncompatibleVariableOverride]
    result: BenchmarkResult
    result_path: Path

    publication_path: Path | None = Field(
        default=None, description="Background publication operation, when present."
    )


class ExportRunRequest(APIModel):
    """Select one terminal run and a new portable bundle destination."""

    resolved_run: Path
    output: Path
    root: Path | None = None
    trusted_source_repositories: frozenset[str] = Field(min_length=1)


class ExportRunSuccess(SuccessModel):
    """Report one complete portable run-evidence bundle."""

    operation: Literal["export_run"] = "export_run"  # pyright: ignore[reportIncompatibleVariableOverride]
    result: RunExportResult


class PlanDiffRequest(APIModel):
    """Select two complete frozen plans for deterministic comparison."""

    left_run_spec: Path
    right_run_spec: Path
    left_root: Path | None = None
    right_root: Path | None = None


class PlanDiffSuccess(PlanDiff, SuccessModel):
    """Return every leaf value that differs between two frozen plans."""

    operation: Literal["plan_diff"] = "plan_diff"  # pyright: ignore[reportIncompatibleVariableOverride]


class StatusRequest(APIModel):
    """Select a durable attempt journal or the latest attempt of a run."""

    path: Path | None = Field(default=None, description="Path to the attempt journal.")
    run_id: RunId | None = Field(
        default=None, description="Run whose latest attempt journal is requested."
    )
    root: Path | None = None

    @model_validator(mode="after")
    def validate_selection(self) -> StatusRequest:
        """Require exactly one journal or run selector."""
        if (self.path is None) == (self.run_id is None):
            raise ValueError("select exactly one path or run_id")
        return self


class StatusSuccess(SuccessModel):
    """Return the latest durable attempt state and its valid successors."""

    operation: Literal["status"] = "status"  # pyright: ignore[reportIncompatibleVariableOverride]
    path: Path
    entry_count: int
    state: AttemptState | None
    event: str | None
    recorded_at: datetime | None
    details: dict[str, Any]
    next_states: tuple[AttemptState, ...]
    terminal: bool


class PublicationRequest(APIModel):
    """Select an existing durable background publication operation."""

    root: Path | None = None
    operation_path: Path = Field(
        description="Publication operation path returned by execution."
    )


class PublicationStatusSuccess(SuccessModel):
    """Return the stored publication state independently of run completion."""

    operation: Literal["publication_status"] = "publication_status"
    result: PublicationStatus


class RetryPublicationSuccess(SuccessModel):
    """Return the state after requesting recovery of a failed publication."""

    operation: Literal["retry_publication"] = "retry_publication"
    result: PublicationStatus


class VerificationRequest(PathRequest):
    """Select a document and source repositories trusted to supply code."""

    root: Path | None = None
    trusted_source_repositories: frozenset[str] = Field(min_length=1)


class VerifyRunRequest(VerificationRequest):
    """Select one terminal run for complete verification."""


class VerifyRunSuccess(SuccessModel):
    """Summarize one verified terminal run."""

    operation: Literal["verify_run"] = "verify_run"  # pyright: ignore[reportIncompatibleVariableOverride]
    run_id: RunId
    run_status: str
    successful_attempt_id: int | None
    stage_ids: tuple[StageId, ...]
    measurement_count: int


class LineageRequest(VerificationRequest):
    """Select one terminal run whose verified upstream lineage is requested."""


class LineageSuccess(RunLineage, SuccessModel):
    """Return the verified upstream graph of one successful run."""

    operation: Literal["lineage"] = "lineage"  # pyright: ignore[reportIncompatibleVariableOverride]


class CompareRunsRequest(APIModel):
    """Select two terminal runs and the repositories trusted to supply code."""

    left_path: Path
    right_path: Path
    left_root: Path | None = None
    right_root: Path | None = None
    trusted_source_repositories: frozenset[str] = Field(min_length=1)


class CompareRunsSuccess(RunComparison, SuccessModel):
    """Return every connected-evidence difference between two verified runs."""

    operation: Literal["compare_runs"] = "compare_runs"  # pyright: ignore[reportIncompatibleVariableOverride]


class VerifyBenchmarkRequest(VerificationRequest):
    """Select one benchmark result for verification."""


class VerifyBenchmarkSuccess(SuccessModel):
    """Summarize one verified benchmark result."""

    operation: Literal["verify_benchmark"] = "verify_benchmark"  # pyright: ignore[reportIncompatibleVariableOverride]
    benchmark_id: str
    run_id: RunId
    benchmark_status: str
    confirmation_attempt_id: int


class VerifyPointerRequest(VerificationRequest):
    """Select one promoted artifact pointer for verification."""


class VerifyPointerSuccess(SuccessModel):
    """Summarize one verified promoted artifact."""

    operation: Literal["verify_pointer"] = "verify_pointer"  # pyright: ignore[reportIncompatibleVariableOverride]
    file_count: int


class SchemaRequest(APIModel):
    """Select one public schema by its registered name."""

    name: str = Field(min_length=1)


class SchemaSuccess(SuccessModel):
    """Return one registered JSON Schema."""

    operation: Literal["get_schema"] = "get_schema"  # pyright: ignore[reportIncompatibleVariableOverride]
    name: str
    json_schema: dict[str, Any]


class EnvDoctorRequest(APIModel):
    """Request a diagnosis of the active Python interpreter."""


class EnvDoctorSuccess(SuccessModel):
    """Return one healthy active Python-environment diagnosis."""

    operation: Literal["env_doctor"] = "env_doctor"  # pyright: ignore[reportIncompatibleVariableOverride]
    diagnosis: PythonEnvironmentDiagnosis


class CapabilitiesRequest(APIModel):
    """Request the installed operation and backend inventory."""


class CapabilitiesSuccess(SuccessModel):
    """Return installed API operations and execution backends."""

    operation: Literal["get_capabilities"] = "get_capabilities"  # pyright: ignore[reportIncompatibleVariableOverride]
    protocol_version: int
    operations: tuple[OperationName, ...]
    schemas: tuple[str, ...]
    execution_backends: tuple[str, ...]
    stage_kinds: tuple[str, ...]
    authoring_vocabulary: tuple[str, ...]


class InitWorkspaceRequest(APIModel):
    """Select a workspace root and an optional import package override."""

    path: Path = Path(".")
    package: str | None = Field(
        default=None,
        pattern=r"^[a-z][a-z0-9_]*$",
        description="Import package; defaults to the normalized directory name.",
    )

    @model_validator(mode="after")
    def validate_package(self) -> Self:
        """Validate the inferred or explicitly selected import name."""
        try:
            workspace_package_name(self.path, self.package)
        except InitError as exc:
            raise ValueError(str(exc)) from exc
        return self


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


RestoreRequestReference = Annotated[
    LocalRunPath | ViperCloudRunReference | RunResultRef,
    Field(discriminator="kind"),
]


class RestoreRequest(APIModel):
    """Select a successful run and the artifacts to restore from it."""

    run_reference: RestoreRequestReference
    repository_root: Path | None = None
    artifacts: tuple[ArtifactRestoreSelector, ...] = ()
    output: Path | None = None


class RestoreSuccess(SuccessModel):
    """Return the files restored from one immutable run."""

    operation: Literal["restore"] = "restore"  # pyright: ignore[reportIncompatibleVariableOverride]
    result: RestoreResult


class ArtifactPolicyRequest(APIModel):
    """Select an artifact and its desired local retention policy."""

    path: Path | None = None
    run_id: RunId | None = None
    preference: RetentionPreference
    artifact: StageArtifactRef | ArtifactName | None = None
    root: Path | None = None

    @model_validator(mode="after")
    def validate_selection(self) -> Self:
        """Require exactly one saved path or indexed run selector."""
        if (self.path is None) == (self.run_id is None):
            raise ValueError("select exactly one path or run_id")
        return self


class ArtifactPolicySuccess(SuccessModel):
    """Report the exact artifact whose local policy was updated."""

    operation: Literal["artifact_policy"] = "artifact_policy"
    artifact: StageArtifactRef
    preference: RetentionPreference


class ArtifactStatusRequest(APIModel):
    """Observe one exact selection or a page selected by catalog filters."""

    run_id: RunId | None = Field(
        default=None, description="Exact producer run for a unique artifact selection."
    )
    artifact: StageArtifactRef | ArtifactName | None = Field(
        default=None,
        description="Output within run_id; a bare name must identify one stage.",
    )
    query: ArtifactQuery | None = Field(
        default=None,
        description="Catalog filters and paging for matching artifacts.",
    )
    root: Path | None = Field(
        default=None,
        description="Inspection workspace, inferred from the current directory.",
    )

    @model_validator(mode="after")
    def validate_selection(self) -> Self:
        """Keep exact selection and paged query operands mutually exclusive."""
        if self.query is not None and (
            self.run_id is not None or self.artifact is not None
        ):
            raise ValueError("use query or run_id/artifact, rather than both")
        if self.artifact is not None and self.run_id is None:
            raise ValueError("artifact requires run_id; use query for name filters")
        return self


class ArtifactStatusSuccess(SuccessModel):
    """Return one storage observation or a deterministic page of observations."""

    operation: Literal["artifact_status"] = Field(
        default="artifact_status",
        description="Operation that produced these observations.",
    )
    result: ArtifactStorageStatus | CatalogPage[ArtifactStorageStatus] = Field(
        description="One artifact or a page of observations with a continuation cursor."
    )


class RunManyRequest(_OptionalSourceTrust):
    """Select frozen plans for bounded execution on the active host."""

    run_specs: tuple[Path, ...] = Field(min_length=1)
    root: Path | None = None
    max_concurrency: int = Field(default=1, ge=1)
    timeout_seconds: float | None = Field(default=None, gt=0)
    stop_on_failure: bool = False


class RunManySuccess(SuccessModel):
    """Return every batch outcome in the requested plan order."""

    operation: Literal["run_many"] = "run_many"  # pyright: ignore[reportIncompatibleVariableOverride]
    result: ExperimentExecutionResult


class CatalogRefreshRequest(APIModel):
    """Select terminal run files for one complete catalog rebuild."""

    root: Path | None = None
    run_paths: tuple[Path, ...]
    benchmark_paths: tuple[Path, ...] = Field(
        default=(),
        description="Benchmark result files to index with their candidate runs.",
    )
    trusted_source_repositories: frozenset[str] = Field(min_length=1)


class CatalogRefreshSuccess(SuccessModel):
    """Return the accepted and rejected source counts for one rebuild."""

    operation: Literal["catalog_refresh"] = "catalog_refresh"  # pyright: ignore[reportIncompatibleVariableOverride]
    result: CatalogRefreshResult


class CatalogSyncRequest(APIModel):
    """Discover results in the configured cloud workspace."""

    root: Path | None = None
    trusted_source_repositories: frozenset[str] = frozenset()


class CatalogSyncSuccess(SuccessModel):
    """Return the number of newly indexed results."""

    operation: Literal["catalog_sync"] = "catalog_sync"
    result: CatalogRefreshResult


class SearchRunsRequest(APIModel):
    """Select one workspace catalog and exact run query."""

    root: Path | None = None
    query: RunQuery = RunQuery()


class SearchRunsSuccess(SuccessModel):
    """Return one page of source-linked run results."""

    operation: Literal["search_runs"] = "search_runs"  # pyright: ignore[reportIncompatibleVariableOverride]
    page: RunPage


class SearchArtifactsRequest(APIModel):
    """Select one workspace catalog and exact artifact query."""

    root: Path | None = None
    query: ArtifactQuery = ArtifactQuery()


class SearchArtifactsSuccess(SuccessModel):
    """Return one page of source-linked artifact results."""

    operation: Literal["search_artifacts"] = "search_artifacts"  # pyright: ignore[reportIncompatibleVariableOverride]
    page: ArtifactPage


class SearchMeasurementsRequest(APIModel):
    """Select one workspace catalog and exact measurement query."""

    root: Path | None = None
    query: MeasurementQuery = MeasurementQuery()


class SearchMeasurementsSuccess(SuccessModel):
    """Return one page of source-linked measurement results."""

    operation: Literal["search_measurements"] = "search_measurements"  # pyright: ignore[reportIncompatibleVariableOverride]
    page: MeasurementPage


class SearchBenchmarksRequest(APIModel):
    """Select one workspace catalog and exact benchmark query."""

    root: Path | None = None
    query: BenchmarkQuery = BenchmarkQuery()


class SearchBenchmarksSuccess(SuccessModel):
    """Return one page of source-linked benchmark results."""

    operation: Literal["search_benchmarks"] = "search_benchmarks"  # pyright: ignore[reportIncompatibleVariableOverride]
    page: BenchmarkPage


class KnowledgeRefreshRequest(APIModel):
    """Specify which saved manifests to use when rebuilding the knowledge catalog."""

    root: Path | None = None
    heads: tuple[ResolvedFileRef, ...] = ()


class PublishRunJournalRequest(APIModel):
    """Select a saved run whose current journal should be parsed and encoded."""

    root: Path | None = None
    resolved_run: Path = Field(
        description="Saved terminal result, absolute or relative to the workspace."
    )
    trusted_source_repositories: frozenset[str] = Field(
        min_length=1,
        description="Trusted repositories whose saved artifact loaders may run.",
    )


class PublishRunJournalSuccess(SuccessModel):
    """Return the retained journal and immutable parsed/vector records."""

    operation: Literal["publish_run_journal"] = "publish_run_journal"  # pyright: ignore[reportIncompatibleVariableOverride]
    result: JournalPublicationResult = Field(
        description="Retained source and exact-source assertion/vector references."
    )


class KnowledgeRefreshSuccess(SuccessModel):
    """Return the rebuilt catalog identity and source counts."""

    operation: Literal["knowledge_refresh"] = "knowledge_refresh"  # pyright: ignore[reportIncompatibleVariableOverride]
    result: CatalogRefreshResult


class KnowledgeSearchRequest(APIModel):
    """Select one workspace and one exact knowledge query payload."""

    root: Path | None = None
    query: KnowledgeQuery


class KnowledgeSearchSuccess(SuccessModel):
    """Return one typed exact or similarity-search result."""

    operation: Literal["search_knowledge"] = "search_knowledge"
    page: KnowledgePage | SimilarityPage


class PublishKnowledgeRequest(APIModel):
    """Select one workspace and one typed knowledge record."""

    root: Path | None = None
    record: KnowledgeRecordEnvelope


class PublishKnowledgeSuccess(SuccessModel):
    """Return immutable record and manifest references."""

    operation: Literal["publish_knowledge"] = "publish_knowledge"
    publication: KnowledgePublicationResult


_ModelT = TypeVar("_ModelT", bound=BaseModel)


def _load_model(path: Path, model_type: type[_ModelT]) -> _ModelT:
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
def _errors(operation: OperationName, **details: Any) -> Iterator[None]:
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
    """Allow catalog queries and sync in configuration-only workspaces."""
    return operation not in {
        "artifact_policy",
        "artifact_status",
        "catalog_sync",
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


def validate_stage(request: ValidateStageRequest) -> ValidateStageSuccess:
    """Validate one authored stage document."""
    with _errors("validate_stage", path=request.path):
        stage = load_stage_spec(request.path)
    return ValidateStageSuccess(path=request.path, stage_kind=stage.kind)


def validate_resolved_stage(
    request: ValidateResolvedStageRequest,
) -> ValidateResolvedStageSuccess:
    """Validate a stage result record at the schema boundary."""
    with _errors("validate_resolved_stage", path=request.path):
        stage = load_resolved_stage(request.path)
    return ValidateResolvedStageSuccess(path=request.path, stage_kind=stage.kind)


def validate_run_spec(request: ValidateRunSpecRequest) -> ValidateRunSpecSuccess:
    """Validate one RunPlan document and return its ordered stage identities."""
    with _errors("validate_run_spec", path=request.path):
        run = _load_model(request.path, RunPlan)
    assert isinstance(run, RunPlan)
    return ValidateRunSpecSuccess(
        path=request.path,
        run_id=run.run_id,
        stage_ids=tuple(stage.stage_id for stage in run.stages),
    )


def preflight(request: PreflightRequest) -> PreflightSuccess:
    """Check a committed plan and its host requirements before execution.

    Read ready and every check. Preflight may load approved workspace code.
    """
    repository_root = _root(request.root or request.run_spec.absolute(), "preflight")
    report = preflight_plan(
        repository_root / request.run_spec
        if request.root is not None
        else request.run_spec.absolute(),
        root=repository_root,
        trusted_source_repositories=request.trusted_source_repositories,
    )
    return PreflightSuccess(
        run_id=report.run_id,
        ready=report.ready,
        checks=report.checks,
    )


def freeze_stage_plan(request: FreezeStagePlanRequest) -> FreezeStagePlanSuccess:
    """Freeze a saved stage with prior-run inputs, without executing it.

    Each input selects a saved run's terminal artifact or an exact named output.
    Execute the returned stage_spec separately. Existing frozen inputs are retained.
    """
    operation = "freeze_stage_plan"
    path = (
        request.stage_spec
        if request.root is not None
        else request.stage_spec.absolute()
    )
    root = _root(request.root or path, operation)
    with _errors(operation, path=path):
        with workflow(root):
            inputs = tuple(
                author_input(
                    item.name,
                    source=run_artifact(
                        item.run_path,
                        item.stage_id,
                        item.artifact_name,
                        root=root,
                        trusted_source_repositories=request.trusted_source_repositories,
                    ),
                )
                for item in request.inputs
            )
            frozen = freeze_saved_stage(
                path,
                root=root,
                inputs=inputs,
                output=request.output,
                trusted_source_repositories=request.trusted_source_repositories,
            )
    return FreezeStagePlanSuccess(
        run_id=frozen.run.run_id,
        stage_spec=frozen.stage_path,
        run_spec=root / frozen.reference.stored_at.path,
        reference=frozen.reference,
        publication_path=frozen.publication_path,
    )


def execute_stage(request: ExecuteStageRequest) -> ExecuteStageSuccess:
    """Execute a saved stage through the complete run lifecycle."""
    path = (
        request.stage_spec
        if request.root is not None
        else request.stage_spec.absolute()
    )
    root = _root(request.root or path, "execute_stage")
    with _execution_errors("execute_stage", path):
        result = execute_stage_run(
            path,
            root=root,
            timeout_seconds=request.timeout_seconds,
            trusted_source_repositories=request.trusted_source_repositories,
        )
    return ExecuteStageSuccess._from_execution(
        result,
        resolved_attempt=result.path.parent
        / "attempts"
        / str(result.record.successful_attempt_id)
        / "resolved.yaml",
    )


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
) -> Iterator[None]:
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
    repository_root: Path, request: RunRequest, operation: Literal["run", "retry"]
) -> RunExecutionResult:
    """Execute a selected plan and map failures using the verified result."""
    with _execution_errors(operation, request.run_spec):
        return execute_run(
            repository_root,
            request.run_spec
            if request.root is not None
            else request.run_spec.absolute(),
            timeout_seconds=request.timeout_seconds,
            retry=operation == "retry",
            trusted_source_repositories=request.trusted_source_repositories,
        )


def run_request(request: RunRequest) -> RunSuccess:
    """Execute, publish, and verify one complete run on the active host.

    Execute a committed run_spec on the server host and wait for its terminal
    result. timeout_seconds bounds each worker. On a client timeout, inspect status
    by run_id before another execution call. Failed results include available
    journal and immutable references.
    """
    repository_root = _root(request.root or request.run_spec.absolute(), "run")
    result = _execute_run_request(repository_root, request, "run")
    return RunSuccess._from_execution(
        result,
        resolved_attempt=(
            result.path.parent
            / "attempts"
            / str(result.record.successful_attempt_id)
            / "resolved.yaml"
        ),
    )


def retry_request(request: RetryRequest) -> RetrySuccess:
    """Append an attempt to a previously failed or interrupted frozen plan.

    Inspect its journal and resolve the cause first. Reuse the same run_spec; source
    or configuration changes require a new plan.
    """
    repository_root = _root(request.root or request.run_spec.absolute(), "retry")
    result = _execute_run_request(repository_root, request, "retry")
    return RetrySuccess._from_execution(result)


def execute_benchmark(
    request: ExecuteBenchmarkRequest,
) -> ExecuteBenchmarkSuccess:
    """Execute and verify one independent benchmark confirmation.

    Independently confirm the saved candidate using the benchmark in its frozen
    plan. Inspect result.status, including failed criteria, and preserve result_path.
    """
    repository_root = _root(
        request.root or request.resolved_run.absolute(), "execute_benchmark"
    )
    with _execution_errors("execute_benchmark", request.resolved_run):
        execution = execute_benchmark_run(
            repository_root,
            request.resolved_run
            if request.root is not None
            else request.resolved_run.absolute(),
            timeout_seconds=request.timeout_seconds,
            trusted_source_repositories=request.trusted_source_repositories,
        )
    return ExecuteBenchmarkSuccess(
        result=execution.record,
        result_path=execution.path,
        publication_path=execution.publication_path,
    )


def plan_diff(request: PlanDiffRequest) -> PlanDiffSuccess:
    """Compare two frozen plans, including their referenced stage specs."""
    left_root = _root(
        request.left_root or request.left_run_spec.absolute(), "plan_diff"
    )
    right_root = _root(
        request.right_root or request.right_run_spec.absolute(), "plan_diff"
    )
    with _errors(
        "plan_diff",
        left_run_spec=request.left_run_spec,
        right_run_spec=request.right_run_spec,
    ):
        result = compare_frozen_plans(
            request.left_run_spec.absolute()
            if request.left_root is None
            else request.left_run_spec,
            request.right_run_spec.absolute()
            if request.right_root is None
            else request.right_run_spec,
            left_root=left_root,
            right_root=right_root,
        )
    return PlanDiffSuccess.model_validate(result, from_attributes=True)


def status(request: StatusRequest) -> StatusSuccess:
    """Inspect the latest durable attempt state using either a journal path or run_id.

    Returns the journal path, latest state, event and terminal flag. Confirm process
    liveness separately before retry.
    """
    path = request.path
    if request.run_id is not None:
        root = _root(request.root, "status")
        directory = root / ".viper/workspaces" / request.run_id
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
                        "run_id": request.run_id,
                        "attempt_id": attempt_id,
                        "path": path.as_posix(),
                    },
                )
        except FileNotFoundError as exc:
            raise _application_error(
                "status",
                "not_found",
                "run has no durable attempts",
                details={"run_id": request.run_id},
            ) from exc
        except (OSError, ValueError, WorkspaceError) as exc:
            raise _application_error(
                "status",
                "invalid_document",
                "latest attempt journal is unavailable",
                details={"run_id": request.run_id},
            ) from exc
    assert path is not None
    with _errors("status", path=path):
        result = inspect_attempt_status(path)
    return StatusSuccess(
        path=result.journal,
        details=_redact_public_value(result.details),
        **result.model_dump(include=set(StatusSuccess.model_fields) - {"details"}),
    )


def _publication_path(request: PublicationRequest, operation: OperationName) -> Path:
    """Confine the selected publication operand to its workspace."""
    root = _root(request.root or request.operation_path.absolute(), operation)
    path = (
        request.operation_path
        if request.operation_path.is_absolute()
        else request.operation_path.absolute()
        if request.root is None
        else root / request.operation_path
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


def publication_status(request: PublicationRequest) -> PublicationStatusSuccess:
    """Inspect a publication_path returned by execution.

    Returns immediately with pending, failed or complete, job counts and safe error
    status. Scientific execution and upload completion are separate.
    """
    path = _publication_path(request, "publication_status")
    with _errors("publication_status", operation_path=path):
        result = observe_publication(path, wait=False)
    # Provider errors may contain endpoint or credential material. The original
    # record remains available to the workspace owner for investigation.
    result = _public_publication_status(result)
    return PublicationStatusSuccess(result=result)


def retry_publication(request: PublicationRequest) -> RetryPublicationSuccess:
    """Resume failed uploads for the existing publication operation.

    Inspect publication_status first. Use execute authorization; the original
    experiment remains saved.
    """
    path = _publication_path(request, "retry_publication")
    with _errors("retry_publication", operation_path=path):
        result = recover_publication(path)
    result = _public_publication_status(result)
    return RetryPublicationSuccess(result=result)


def export_run(request: ExportRunRequest) -> ExportRunSuccess:
    """Export one verified terminal run to a portable evidence bundle."""
    repository_root = _root(
        request.root or request.resolved_run.absolute(), "export_run"
    )
    selected = (
        request.resolved_run
        if request.resolved_run.is_absolute()
        else request.resolved_run.absolute()
        if request.root is None
        else repository_root / request.resolved_run
    )
    with _errors("export_run", path=request.resolved_run):
        result = execute_run_export(
            selected,
            request.output,
            root=repository_root,
            trusted_source_repositories=request.trusted_source_repositories,
        )
    return ExportRunSuccess(result=result)


def _policy(repositories: frozenset[str]) -> VerificationPolicy:
    """Construct the verifier policy carried by one API request."""
    return VerificationPolicy(trusted_source_repositories=repositories)


_VerifiedT = TypeVar("_VerifiedT")


def _verify_document(
    request: VerificationRequest,
    operation: OperationName,
    model: type[_ModelT],
    verify: Callable[..., _VerifiedT],
    fetcher: StorageFetcher | None,
    **error_details: Any,
) -> _VerifiedT:
    """Load and independently verify one saved protocol document."""
    repository_root = _root(request.root or request.path.absolute(), operation)
    fetcher = _local_fetcher(repository_root, fetcher)
    with _errors(operation, **(error_details or {"path": request.path})):
        return verify(
            _load_model(
                request.path.absolute()
                if request.root is None
                else repository_root / request.path,
                model,
            ),
            policy=_policy(request.trusted_source_repositories),
            fetcher=fetcher,
        )


def verify_run(
    request: VerifyRunRequest,
    *,
    fetcher: StorageFetcher | None = None,
) -> VerifyRunSuccess:
    """Verify a saved terminal run at path using user-approved source repository URLs.

    May retrieve files or execute artifact loaders.
    """
    verified = _verify_document(
        request, "verify_run", RunResult, verify_run_result, fetcher
    )
    return VerifyRunSuccess(
        run_id=verified.plan.run.run_id,
        run_status=verified.result.status,
        successful_attempt_id=verified.result.successful_attempt_id,
        stage_ids=tuple(verified.resolved_stages),
        measurement_count=len(verified.measurements),
    )


def lineage(
    request: LineageRequest,
    *,
    fetcher: StorageFetcher | None = None,
) -> LineageSuccess:
    """Verify one terminal run and return its upstream lineage graph."""
    verified = _verify_document(
        request, "lineage", RunResult, verify_run_result, fetcher
    )
    result = build_lineage(verified)
    return LineageSuccess.model_validate(result, from_attributes=True)


def compare_runs(
    request: CompareRunsRequest,
    *,
    left_fetcher: StorageFetcher | None = None,
    right_fetcher: StorageFetcher | None = None,
) -> CompareRunsSuccess:
    """Verify two terminal runs and compare all of their connected evidence."""
    with _errors(
        "compare_runs", left_path=request.left_path, right_path=request.right_path
    ):
        left, right = (
            _verify_document(
                VerificationRequest(
                    path=path,
                    root=root,
                    trusted_source_repositories=request.trusted_source_repositories,
                ),
                "compare_runs",
                RunResult,
                verify_run_result,
                fetcher,
                left_path=request.left_path,
                right_path=request.right_path,
            )
            for root, path, fetcher in (
                (request.left_root, request.left_path, left_fetcher),
                (request.right_root, request.right_path, right_fetcher),
            )
        )
    result = compare_verified_runs(left, right)
    return CompareRunsSuccess.model_validate(result, from_attributes=True)


def verify_benchmark(
    request: VerifyBenchmarkRequest,
    *,
    fetcher: StorageFetcher | None = None,
) -> VerifyBenchmarkSuccess:
    """Verify a saved benchmark result and its independent confirmation.

    Supply approved source repository URLs.
    """
    verified = _verify_document(
        request, "verify_benchmark", BenchmarkResult, verify_benchmark_result, fetcher
    )
    benchmark = verified.run.plan.benchmark
    assert benchmark is not None
    return VerifyBenchmarkSuccess(
        benchmark_id=benchmark.benchmark_id,
        run_id=verified.run.plan.run.run_id,
        benchmark_status=verified.result.status,
        confirmation_attempt_id=verified.confirmation.attempt_id,
    )


def verify_pointer(
    request: VerifyPointerRequest,
    *,
    fetcher: StorageFetcher | None = None,
) -> VerifyPointerSuccess:
    """Verify one promoted artifact and report its physical file count."""
    artifact = _verify_document(
        request, "verify_pointer", ArtifactPointer, verify_promoted_artifact, fetcher
    )
    return VerifyPointerSuccess(file_count=len(artifact.files))


def get_schema(request: SchemaRequest) -> SchemaSuccess:
    """Return JSON Schema for one explicitly registered public type."""
    model = SCHEMA_REGISTRY.get(request.name)
    if model is None:
        raise _application_error(
            operation="get_schema",
            code="invalid_request",
            message="schema name is not registered",
            details={"name": request.name},
        )
    return SchemaSuccess(
        name=request.name,
        json_schema=TypeAdapter(model).json_schema(),
    )


def env_doctor(request: EnvDoctorRequest) -> EnvDoctorSuccess:
    """Diagnose the active Python environment independently of execution."""
    del request
    diagnosis = diagnose_python_env()
    if not diagnosis.healthy:
        raise _application_error(
            operation="env_doctor",
            code="execution_failed",
            message="active Python environment violates strict requirements",
            details={"diagnosis": diagnosis.model_dump(mode="json")},
        )
    return EnvDoctorSuccess(diagnosis=diagnosis)


def get_capabilities(request: CapabilitiesRequest) -> CapabilitiesSuccess:
    """Return installed operations and available execution backends."""
    del request
    return CapabilitiesSuccess(
        protocol_version=2,
        operations=OPERATIONS,
        schemas=tuple(sorted(SCHEMA_REGISTRY)),
        execution_backends=("trusted_local",),
        stage_kinds=("download", "build", "embed", "train", "eval", "diagnostic"),
        authoring_vocabulary=("config", "outputs", "workspace", "repository"),
    )


def init_workspace(request: InitWorkspaceRequest) -> InitWorkspaceSuccess:
    """Generate one runnable five-stage starter workspace."""
    with _errors("init_workspace", path=request.path):
        files = create_workspace(request.path, request.package)
    return InitWorkspaceSuccess(
        repository_root=request.path.resolve(),
        files=files,
    )


RequestType = type[APIModel]
Handler = Callable[[Any], SuccessModel]


def restore_artifacts(request: RestoreRequest) -> RestoreSuccess:
    """Restore selected verified artifacts from a saved run.

    Specify stage_id and artifact_name, and an optional output destination.
    """
    selected = request.run_reference
    repository_root = _root(
        request.repository_root
        or (selected.path.absolute() if isinstance(selected, LocalRunPath) else None),
        "restore",
    )
    if isinstance(selected, LocalRunPath):
        run_reference = (
            selected.path.absolute()
            if request.repository_root is None
            else selected.path
        )
    elif isinstance(selected, ViperCloudRunReference):
        run_reference = selected.uri
    else:
        run_reference = selected
    with _errors(
        "restore",
        path=selected.path if isinstance(selected, LocalRunPath) else repository_root,
    ):
        result = restore_run_artifacts(
            run_reference,
            root=repository_root,
            artifacts=request.artifacts,
            output=request.output,
        )
    return RestoreSuccess(result=result)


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
            details={"run_id": str(run_id)},
        )
    if len({document_digest(item.run) for item in artifacts}) != 1:
        raise _application_error(
            operation,
            "invalid_request",
            "run ID matches multiple indexed run records",
            details={"run_id": str(run_id)},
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
            else "artifact selection is ambiguous; supply --artifact STAGE.ARTIFACT",
            details={
                "run_id": str(run_id),
                "artifacts": [
                    f"{item.stage_id}.{item.artifact_name}" for item in candidates
                ],
            },
        ) from error
    return artifacts[candidates.index(selected)]


def artifact_policy(request: ArtifactPolicyRequest) -> ArtifactPolicySuccess:
    """Update one saved artifact's local retention preference."""
    if request.run_id is None:
        assert request.path is not None
        with _errors("artifact_policy", path=request.path):
            selected = set_artifact_policy(
                request.path,
                request.preference,
                artifact=request.artifact,
                root=request.root,
            )
    else:
        root = _root(request.root, "artifact_policy")
        artifact = _indexed_artifact(
            root, request.run_id, request.artifact, "artifact_policy"
        )
        with _errors("artifact_policy", run_id=str(request.run_id)):
            selected = set_artifact_policy(artifact, request.preference, root=root)
    return ArtifactPolicySuccess(artifact=selected, preference=request.preference)


def artifact_status(request: ArtifactStatusRequest) -> ArtifactStatusSuccess:
    """Observe exact or filtered catalog selections without reading payloads."""
    root = _root(request.root, "artifact_status")
    result: ArtifactStorageStatus | CatalogPage[ArtifactStorageStatus]
    if request.run_id is not None:
        artifact = _indexed_artifact(
            root, request.run_id, request.artifact, "artifact_status"
        )
        with _errors("artifact_status", run_id=str(request.run_id)):
            result = artifact_storage(artifact, root=root)
    else:
        page = catalog(root=root).artifacts(request.query or ArtifactQuery())
        with _errors("artifact_status", path=root):
            observations = artifact_storage_many(page.items, root=root)
        result = CatalogPage[ArtifactStorageStatus](
            items=observations, next_cursor=page.next_cursor
        )
    return ArtifactStatusSuccess(result=result)


def run_many(request: RunManyRequest) -> RunManySuccess:
    """Execute committed run_specs with bounded max_concurrency.

    Inspect every result.runs entry, including failed and skipped runs.
    stop_on_failure affects unscheduled work.
    """
    repository_root = _root(request.root or request.run_specs[0].absolute(), "run_many")
    with _errors("run_many", path=request.run_specs[0]):
        result = execute_many(
            repository_root,
            request.run_specs
            if request.root is not None
            else tuple(path.absolute() for path in request.run_specs),
            max_concurrency=request.max_concurrency,
            timeout_seconds=request.timeout_seconds,
            stop_on_failure=request.stop_on_failure,
            trusted_source_repositories=request.trusted_source_repositories,
        )
    return RunManySuccess(result=result)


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


def catalog_refresh(
    request: CatalogRefreshRequest,
    *,
    fetcher: StorageFetcher | None = None,
) -> CatalogRefreshSuccess:
    """Verify selected terminal runs and atomically rebuild the local catalog."""
    paths = (*request.run_paths, *request.benchmark_paths)
    repository_root = _root(
        request.root or (paths[0].absolute() if paths else None), "catalog_refresh"
    )
    knowledge_fetcher = fetcher
    fetcher = _local_fetcher(repository_root, fetcher)
    with _errors("catalog_refresh"):
        sources = tuple(
            _catalog_run_source(
                repository_root,
                path.absolute() if request.root is None else path,
                request.trusted_source_repositories,
                fetcher,
            )
            for path in request.run_paths
        )
        benchmarks = []
        for path in request.benchmark_paths:
            reference, result = read_local_benchmark_terminal(
                repository_root,
                path.absolute() if request.root is None else path,
                fetcher=fetcher if isinstance(fetcher, RunFetcher) else None,
            )
            verified = verify_benchmark_result(
                result,
                policy=_policy(request.trusted_source_repositories),
                fetcher=fetcher,
            )
            benchmarks.append(
                CatalogBenchmarkSource(reference=reference, verified=verified)
            )
        result = catalog(root=repository_root).refresh(
            runs=sources,
            benchmarks=tuple(benchmarks),
            knowledge_fetcher=knowledge_fetcher,
        )
    return CatalogRefreshSuccess(result=result)


def catalog_sync(request: CatalogSyncRequest) -> CatalogSyncSuccess:
    """Verify new cloud results and add them to the local catalog."""
    with _errors("catalog_sync"):
        root = _root(request.root, "catalog_sync")
        result = catalog(root=root).sync(
            trusted_source_repositories=request.trusted_source_repositories
        )
    return CatalogSyncSuccess(result=result)


def search_runs(request: SearchRunsRequest) -> SearchRunsSuccess:
    """Find indexed runs by exact experiment, variant and status.

    Results are oldest first by completion time and run identity; follow pages for
    the latest matching run.
    """
    repository_root = _root(request.root, "search_runs")
    return SearchRunsSuccess(page=catalog(root=repository_root).runs(request.query))


def search_artifacts(request: SearchArtifactsRequest) -> SearchArtifactsSuccess:
    """Find artifact references by experiment, variant, stage, name, role or digest.

    Match each row's run identity to the chosen run.
    """
    repository_root = _root(request.root, "search_artifacts")
    return SearchArtifactsSuccess(
        page=catalog(root=repository_root).artifacts(request.query)
    )


def search_measurements(
    request: SearchMeasurementsRequest,
) -> SearchMeasurementsSuccess:
    """Read indexed scalar measurements and original references.

    Filter by run_ids, stage_ids or metric_ids. Reuse preserves the original
    measurement occurrence.
    """
    repository_root = _root(request.root, "search_measurements")
    return SearchMeasurementsSuccess(
        page=catalog(root=repository_root).measurements(request.query)
    )


def search_benchmarks(
    request: SearchBenchmarksRequest,
) -> SearchBenchmarksSuccess:
    """Find indexed verified benchmark results and their candidate run references.

    Inspect status and metric evidence.
    """
    repository_root = _root(request.root, "search_benchmarks")
    return SearchBenchmarksSuccess(
        page=catalog(root=repository_root).benchmarks(request.query)
    )


def knowledge_refresh(request: KnowledgeRefreshRequest) -> KnowledgeRefreshSuccess:
    """Refresh knowledge from manifest heads while retaining execution indexes."""
    repository_root = _root(request.root, "knowledge_refresh")
    result = catalog(root=repository_root).refresh_knowledge(request.heads)
    return KnowledgeRefreshSuccess(result=result)


def publish_run_journal(request: PublishRunJournalRequest) -> PublishRunJournalSuccess:
    """Parse and encode the journal of a saved run."""
    root = _root(request.root or request.resolved_run.absolute(), "publish_run_journal")
    result = publish_saved_journal(
        request.resolved_run.absolute()
        if request.root is None
        else request.resolved_run,
        root=root,
        trusted_source_repositories=request.trusted_source_repositories,
    )
    return PublishRunJournalSuccess(result=result)


def search_knowledge(request: KnowledgeSearchRequest) -> KnowledgeSearchSuccess:
    """Query the catalog with one typed knowledge filter."""
    root = _root(request.root, "search_knowledge")
    page = getattr(catalog(root=root).knowledge, request.query.kind)(request.query)
    return KnowledgeSearchSuccess(page=page)


def publish_knowledge(request: PublishKnowledgeRequest) -> PublishKnowledgeSuccess:
    """Publish one immutable typed knowledge record."""
    root = _root(request.root, "publish_knowledge")
    return PublishKnowledgeSuccess(
        publication=open_knowledge(root=root).publish(request.record.value)
    )


OperationEffect = Literal["excluded", "observe", "read_effect", "execute"]

_OPERATION_REGISTRY: dict[OperationName, tuple[Handler, OperationEffect]] = {
    "validate_stage": (validate_stage, "excluded"),
    "validate_resolved_stage": (validate_resolved_stage, "excluded"),
    "validate_run_spec": (validate_run_spec, "excluded"),
    "preflight": (preflight, "execute"),
    "freeze_stage_plan": (freeze_stage_plan, "execute"),
    "execute_stage": (execute_stage, "execute"),
    "run": (run_request, "execute"),
    "run_many": (run_many, "execute"),
    "retry": (retry_request, "execute"),
    "execute_benchmark": (execute_benchmark, "execute"),
    "export_run": (export_run, "excluded"),
    "env_doctor": (env_doctor, "excluded"),
    "restore": (restore_artifacts, "execute"),
    "artifact_policy": (artifact_policy, "execute"),
    "artifact_status": (artifact_status, "observe"),
    "plan_diff": (plan_diff, "observe"),
    "lineage": (lineage, "read_effect"),
    "status": (status, "observe"),
    "publication_status": (publication_status, "observe"),
    "retry_publication": (retry_publication, "execute"),
    "compare_runs": (compare_runs, "read_effect"),
    "verify_run": (verify_run, "read_effect"),
    "verify_benchmark": (verify_benchmark, "read_effect"),
    "verify_pointer": (verify_pointer, "read_effect"),
    "get_schema": (get_schema, "observe"),
    "get_capabilities": (get_capabilities, "observe"),
    "init_workspace": (init_workspace, "excluded"),
    "catalog_refresh": (catalog_refresh, "execute"),
    "catalog_sync": (catalog_sync, "execute"),
    "search_runs": (search_runs, "observe"),
    "search_artifacts": (search_artifacts, "observe"),
    "search_measurements": (search_measurements, "observe"),
    "search_benchmarks": (search_benchmarks, "observe"),
    "knowledge_refresh": (knowledge_refresh, "execute"),
    "publish_run_journal": (publish_run_journal, "execute"),
    "search_knowledge": (search_knowledge, "observe"),
    "publish_knowledge": (publish_knowledge, "execute"),
}
OPERATIONS = tuple(_OPERATION_REGISTRY)
HANDLER_REGISTRY = {
    operation: handler for operation, (handler, _) in _OPERATION_REGISTRY.items()
}


OPERATION_EFFECTS = {
    operation: effect for operation, (_, effect) in _OPERATION_REGISTRY.items()
}


def _operation_request_model(operation: OperationName) -> RequestType:
    """Resolve the request model from the registered handler's annotation."""
    request = get_type_hints(HANDLER_REGISTRY[operation])["request"]
    if not isinstance(request, type) or not issubclass(request, APIModel):
        raise TypeError(f"{operation} handler has no concrete request model")
    return request


REQUEST_REGISTRY = {
    operation: _operation_request_model(operation) for operation in OPERATIONS
}


def operation_success_model(operation: OperationName) -> type[SuccessModel]:
    """Resolve the concrete success model from the registered handler's annotation."""
    result = get_type_hints(HANDLER_REGISTRY[operation])["return"]
    if not isinstance(result, type) or not issubclass(result, SuccessModel):
        raise TypeError(f"{operation} handler has no concrete success model")
    return result


SCHEMA_REGISTRY: dict[str, Any] = {
    model.__name__: model
    for operation, request in REQUEST_REGISTRY.items()
    for model in (request, operation_success_model(operation))
}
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
    bind: Callable[[APIModel], APIModel] | None = None,
) -> SuccessModel | ViperFailure:
    """Validate one raw request, bind adapter operands, and execute its operation."""
    request_type = REQUEST_REGISTRY[operation]
    try:
        request = request_type.model_validate(payload)
        if bind is not None:
            request = bind(request)
    except ValueError as exc:
        return request_failure(operation, exc)
    except OSError:
        return request_failure(operation, ValueError("request path is unavailable"))
    try:
        return HANDLER_REGISTRY[operation](request)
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
                    "catalog is missing; populate it with catalog_refresh",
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
                    "and rebuild it with catalog_refresh",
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


__all__ = sorted(
    {
        "APIModel",
        "SuccessModel",
        "ViperFailure",
        "ViperError",
        "ErrorCode",
        "FailureOrigin",
        "OperationName",
        "StageInputSelection",
        "LocalRunPath",
        "ViperCloudRunReference",
        "RestoreRequestReference",
        "dispatch",
        "result_json_bytes",
        *(model.__name__ for model in REQUEST_REGISTRY.values()),
        *(operation_success_model(operation).__name__ for operation in OPERATIONS),
        *(
            handler.__name__
            for handler in HANDLER_REGISTRY.values()
            if handler not in (run_request, retry_request, export_run)
        ),
    }
)
