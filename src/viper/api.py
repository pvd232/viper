"""Expose VIPER operations through one typed Python API."""

from __future__ import annotations

import hashlib
import inspect
import json
import sqlite3
from argparse import ArgumentParser
from base64 import b64encode
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from typing import Annotated, Any, Literal, Self, TypeVar, get_type_hints

import yaml
from pydantic import (
    AnyUrl,
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_validator,
)

from ._offload import PublicationError, PublicationRetryError
from ._source import RunFetcher, run_git
from .artifacts import (
    ArtifactPointer,
    ResolvedArtifact,
)
from .authoring import freeze_run_plan, load_run_plan_draft
from .benchmark import BenchmarkResult
from .catalog import (
    ArtifactPage,
    ArtifactQuery,
    BenchmarkPage,
    BenchmarkQuery,
    CatalogBenchmarkSource,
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
from .execution._batch import run_many as execute_many
from .execution._benchmark import benchmark as execute_benchmark_run
from .execution._export import export_run as execute_run_export
from .execution._restore import read_local_benchmark_terminal, read_local_run_terminal
from .execution._restore import restore as restore_run_artifacts
from .execution._run import run as execute_run
from .execution._stage import StageExecutionError, execute_stage_process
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
from .ids import RunId, StageId
from .inspection import (
    InspectionError,
    LineageEdge,
    LineageNode,
    PlanChange,
    RunChange,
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
    AssignmentQuery,
    DeclaredPrimitiveAssignment,
    DiagnosticQuery,
    DiagnosticSignature,
    EffectEstimate,
    EffectQuery,
    ImpactAssessment,
    ImpactPolicy,
    ImpactQuery,
    InferredPrimitiveAssignment,
    JournalAssertion,
    KnowledgePage,
    KnowledgePublicationResult,
    KnowledgeRecordEnvelope,
    KnowledgeVector,
    Modulation,
    ModulationQuery,
    OntologySpec,
    PrimitivePage,
    PrimitiveQuery,
    RetrievalJudgment,
    RetrievalJudgmentQuery,
    ReviewedPrimitiveAssignment,
    SimilarityPage,
    SimilarityQuery,
)
from .knowledge import knowledge as open_knowledge
from .preflight import PreflightCheck, preflight_plan
from .references import (
    FileIdentity,
    ResolvedFileRef,
    RunResultRef,
    storage_file,
)
from .repository import (
    InitError,
    PathError,
    RootError,
    read_source,
    resolve_path,
    resolve_root,
)
from .repository import (
    init_workspace as create_workspace,
)
from .restoration import (
    ArtifactRestoreSelector,
    RestoreResult,
    ViperCloudRunUri,
)
from .runs import (
    RunPlan,
    RunResult,
)
from .runtime import PythonEnvironmentDiagnosis, diagnose_python_env
from .serialization import (
    load_resolved_stage,
    load_stage_document,
    load_stage_spec,
    parse_yaml_bytes,
)
from .stages import (
    ComputationApplication,
    StageApplicationUnion,
    stage_definition,
    verify_stage_implementation_bytes,
)
from .storage import (
    LocalArtifactStore,
    LocalStoreError,
    PublicationStatus,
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
    checked_plan_reference,
    checked_plan_stages,
)

OperationName = Literal[
    "validate_stage",
    "validate_resolved_stage",
    "validate_run_spec",
    "freeze_run",
    "preflight",
    "execute_stage",
    "run",
    "run_many",
    "retry",
    "execute_benchmark",
    "export_run",
    "env_doctor",
    "restore",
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
    "search_runs",
    "search_artifacts",
    "search_measurements",
    "search_benchmarks",
    "knowledge_refresh",
    "publish_run_journal",
    "search_primitives",
    "search_assignments",
    "search_modulations",
    "search_effects",
    "search_impacts",
    "search_diagnostics",
    "search_assertions",
    "search_retrieval_judgments",
    "search_similar",
    "publish_ontology",
    "publish_assignment",
    "publish_modulation",
    "publish_effect",
    "publish_impact_policy",
    "publish_impact",
    "publish_diagnostic",
    "publish_assertion",
    "publish_vector",
    "publish_retrieval_judgment",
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


class FreezeRunRequest(_OptionalSourceTrust):
    """Select one run-plan draft and its workspace root."""

    draft: Path
    root: Path


class FreezeRunSuccess(SuccessModel):
    """Report the canonical documents written for one frozen plan."""

    operation: Literal["freeze_run"] = "freeze_run"  # pyright: ignore[reportIncompatibleVariableOverride]
    run_id: RunId
    files: tuple[Path, ...]

    publication_path: Path | None = Field(
        default=None, description="Durable background publication operation."
    )


class PreflightRequest(_OptionalSourceTrust):
    """Select one local frozen plan for complete pre-execution inspection."""

    run_spec: Path
    root: Path


class PreflightSuccess(SuccessModel):
    """Return every applicable check and the resulting readiness decision."""

    operation: Literal["preflight"] = "preflight"  # pyright: ignore[reportIncompatibleVariableOverride]
    run_id: RunId | None
    ready: bool
    checks: tuple[PreflightCheck, ...]


class ExecuteStageRequest(APIModel):
    """Select one stage from a frozen local run plan."""

    run_spec: Path
    stage_id: StageId
    root: Path
    timeout_seconds: float | None = Field(default=None, gt=0)


class ExecuteStageSuccess(SuccessModel):
    """Return the observed result of one completed stage process."""

    operation: Literal["execute_stage"] = "execute_stage"  # pyright: ignore[reportIncompatibleVariableOverride]
    stage_id: StageId
    command: tuple[str, ...]
    artifacts: dict[str, ResolvedArtifact]
    stdout: bytes
    stderr: bytes

    output_paths: dict[str, Path] = Field(
        default_factory=dict,
        description="Actual local output paths for this invocation.",
    )


class RunRequest(_OptionalSourceTrust):
    """Select one frozen plan for complete execution on the active host."""

    run_spec: Path
    root: Path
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


class RetryRequest(RunRequest):
    """Select a failed frozen run for one new attempt."""


class RetrySuccess(_RunCompletion):
    """Report the terminal document written by one successful retry."""

    operation: Literal["retry"] = "retry"
    attempt_id: int = Field(ge=2)


class ExecuteBenchmarkRequest(_OptionalSourceTrust):
    """Select one candidate run and its frozen benchmark specification."""

    resolved_run: Path
    benchmark_spec: Path
    root: Path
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
    root: Path
    trusted_source_repositories: frozenset[str] = Field(min_length=1)


class ExportRunSuccess(SuccessModel):
    """Report one complete portable run-evidence bundle."""

    operation: Literal["export_run"] = "export_run"  # pyright: ignore[reportIncompatibleVariableOverride]
    result: RunExportResult


class PlanDiffRequest(APIModel):
    """Select two complete frozen plans for deterministic comparison."""

    left_run_spec: Path
    right_run_spec: Path
    left_root: Path
    right_root: Path


class PlanDiffSuccess(SuccessModel):
    """Return every leaf value that differs between two frozen plans."""

    operation: Literal["plan_diff"] = "plan_diff"  # pyright: ignore[reportIncompatibleVariableOverride]
    left_run_id: RunId
    right_run_id: RunId
    identical: bool
    changes: tuple[PlanChange, ...]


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
        if self.run_id is not None and self.root is None:
            raise ValueError("run_id selection requires a workspace root")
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

    root: Path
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

    root: Path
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


class LineageSuccess(SuccessModel):
    """Return the verified upstream graph of one successful run."""

    operation: Literal["lineage"] = "lineage"  # pyright: ignore[reportIncompatibleVariableOverride]
    run_id: RunId
    nodes: tuple[LineageNode, ...]
    edges: tuple[LineageEdge, ...]


class CompareRunsRequest(APIModel):
    """Select two terminal runs and the repositories trusted to supply code."""

    left_path: Path
    right_path: Path
    left_root: Path
    right_root: Path
    trusted_source_repositories: frozenset[str] = Field(min_length=1)


class CompareRunsSuccess(SuccessModel):
    """Return every connected-evidence difference between two verified runs."""

    operation: Literal["compare_runs"] = "compare_runs"  # pyright: ignore[reportIncompatibleVariableOverride]
    left_run_id: RunId
    right_run_id: RunId
    identical: bool
    changes: tuple[RunChange, ...]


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
    """Select an absent or empty workspace root and its import package name."""

    path: Path
    package: str = Field(pattern=r"^[a-z][a-z0-9_]*$")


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
    repository_root: Path
    artifacts: tuple[ArtifactRestoreSelector, ...] = ()
    output: Path | None = None


class RestoreSuccess(SuccessModel):
    """Return the files restored from one immutable run."""

    operation: Literal["restore"] = "restore"  # pyright: ignore[reportIncompatibleVariableOverride]
    result: RestoreResult


class RunManyRequest(_OptionalSourceTrust):
    """Select frozen plans for bounded execution on the active host."""

    run_specs: tuple[Path, ...] = Field(min_length=1)
    root: Path
    max_concurrency: int = Field(default=1, ge=1)
    timeout_seconds: float | None = Field(default=None, gt=0)
    stop_on_failure: bool = False


class RunManySuccess(SuccessModel):
    """Return every batch outcome in the requested plan order."""

    operation: Literal["run_many"] = "run_many"  # pyright: ignore[reportIncompatibleVariableOverride]
    result: ExperimentExecutionResult


class CatalogRefreshRequest(APIModel):
    """Select terminal run files for one complete catalog rebuild."""

    root: Path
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


class SearchRunsRequest(APIModel):
    """Select one workspace catalog and exact run query."""

    root: Path
    query: RunQuery = RunQuery()


class SearchRunsSuccess(SuccessModel):
    """Return one page of source-linked run results."""

    operation: Literal["search_runs"] = "search_runs"  # pyright: ignore[reportIncompatibleVariableOverride]
    page: RunPage


class SearchArtifactsRequest(APIModel):
    """Select one workspace catalog and exact artifact query."""

    root: Path
    query: ArtifactQuery = ArtifactQuery()


class SearchArtifactsSuccess(SuccessModel):
    """Return one page of source-linked artifact results."""

    operation: Literal["search_artifacts"] = "search_artifacts"  # pyright: ignore[reportIncompatibleVariableOverride]
    page: ArtifactPage


class SearchMeasurementsRequest(APIModel):
    """Select one workspace catalog and exact measurement query."""

    root: Path
    query: MeasurementQuery = MeasurementQuery()


class SearchMeasurementsSuccess(SuccessModel):
    """Return one page of source-linked measurement results."""

    operation: Literal["search_measurements"] = "search_measurements"  # pyright: ignore[reportIncompatibleVariableOverride]
    page: MeasurementPage


class SearchBenchmarksRequest(APIModel):
    """Select one workspace catalog and exact benchmark query."""

    root: Path
    query: BenchmarkQuery = BenchmarkQuery()


class SearchBenchmarksSuccess(SuccessModel):
    """Return one page of source-linked benchmark results."""

    operation: Literal["search_benchmarks"] = "search_benchmarks"  # pyright: ignore[reportIncompatibleVariableOverride]
    page: BenchmarkPage


class KnowledgeRefreshRequest(APIModel):
    """Select manifest heads for one complete knowledge projection."""

    root: Path
    heads: tuple[ResolvedFileRef, ...] = ()


class PublishRunJournalRequest(APIModel):
    """Select a saved run whose current journal should be parsed and encoded."""

    root: Path = Field(description="Workspace containing the saved run and journal.")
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

    root: Path
    query: dict[str, Any] = Field(default_factory=dict)


class KnowledgeSearchSuccess(SuccessModel):
    """Return one typed exact or similarity-search result."""

    page: PrimitivePage | KnowledgePage | SimilarityPage


class PublishKnowledgeRequest(APIModel):
    """Select one workspace and one typed knowledge record."""

    root: Path
    record: KnowledgeRecordEnvelope
    published_at: datetime | None = None


class PublishKnowledgeSuccess(SuccessModel):
    """Return immutable record and manifest references."""

    publication: KnowledgePublicationResult


_KNOWLEDGE_PUBLICATION_ROUTES: dict[
    OperationName, tuple[tuple[type[BaseModel], ...], str]
] = {
    "publish_ontology": ((OntologySpec,), "publish_ontology"),
    "publish_assignment": (
        (
            DeclaredPrimitiveAssignment,
            InferredPrimitiveAssignment,
            ReviewedPrimitiveAssignment,
        ),
        "publish_assignment",
    ),
    "publish_modulation": ((Modulation,), "publish_modulation"),
    "publish_effect": ((EffectEstimate,), "publish_effect"),
    "publish_impact_policy": ((ImpactPolicy,), "publish_impact_policy"),
    "publish_impact": ((ImpactAssessment,), "publish_impact"),
    "publish_diagnostic": ((DiagnosticSignature,), "publish_signature"),
    "publish_assertion": ((JournalAssertion,), "publish_assertion"),
    "publish_vector": ((KnowledgeVector,), "publish_vector"),
    "publish_retrieval_judgment": ((RetrievalJudgment,), "publish_retrieval_judgment"),
}
KNOWLEDGE_PUBLICATION_MODELS = {
    operation: models
    for operation, (models, _) in _KNOWLEDGE_PUBLICATION_ROUTES.items()
}

_KNOWLEDGE_QUERY_ROUTES: dict[OperationName, tuple[type[BaseModel], str]] = {
    "search_primitives": (PrimitiveQuery, "primitives"),
    "search_assignments": (AssignmentQuery, "assignments"),
    "search_modulations": (ModulationQuery, "modulations"),
    "search_effects": (EffectQuery, "effects"),
    "search_impacts": (ImpactQuery, "impacts"),
    "search_diagnostics": (DiagnosticQuery, "diagnostics"),
    "search_assertions": (AssertionQuery, "assertions"),
    "search_retrieval_judgments": (RetrievalJudgmentQuery, "retrieval_judgments"),
    "search_similar": (SimilarityQuery, "similar"),
}
KNOWLEDGE_QUERY_REGISTRY = {
    operation: model for operation, (model, _) in _KNOWLEDGE_QUERY_ROUTES.items()
}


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


def _document_error(
    operation: OperationName,
    path: Path,
    exc: Exception,
) -> ViperError:
    """Translate a local document failure into the stable API model."""
    if isinstance(exc, FileNotFoundError):
        code: ErrorCode = "not_found"
        message = "document path does not exist"
    elif isinstance(exc, OSError):
        code = "io_failed"
        message = "document could not be read"
    else:
        code = "invalid_document"
        message = "document failed schema validation"
    return _application_error(
        operation=operation,
        code=code,
        message=message,
        details={"path": path.as_posix()},
    )


def _root(root: Path, operation: OperationName) -> Path:
    """Resolve one operation root or raise its stable API failure."""
    try:
        return resolve_root(root)
    except RootError as error:
        raise _application_error(
            operation=operation,
            code="invalid_document",
            message="workspace root is invalid",
            details={
                "root": root.as_posix(),
            },
        ) from error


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
    return RunFetcher(repository_root, LocalArtifactStore(repository_root), repository)


def validate_stage(request: ValidateStageRequest) -> ValidateStageSuccess:
    """Validate one authored stage document."""
    try:
        stage = load_stage_spec(request.path)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise _document_error("validate_stage", request.path, exc) from exc
    return ValidateStageSuccess(path=request.path, stage_kind=stage.kind)


def validate_resolved_stage(
    request: ValidateResolvedStageRequest,
) -> ValidateResolvedStageSuccess:
    """Validate a stage result record at the schema boundary."""
    try:
        stage = load_resolved_stage(request.path)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise _document_error("validate_resolved_stage", request.path, exc) from exc
    return ValidateResolvedStageSuccess(path=request.path, stage_kind=stage.kind)


def validate_run_spec(request: ValidateRunSpecRequest) -> ValidateRunSpecSuccess:
    """Validate one RunPlan document and return its ordered stage identities."""
    try:
        run = _load_model(request.path, RunPlan)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise _document_error("validate_run_spec", request.path, exc) from exc
    assert isinstance(run, RunPlan)
    return ValidateRunSpecSuccess(
        path=request.path,
        run_id=run.run_id,
        stage_ids=tuple(stage.stage_id for stage in run.stages),
    )


def freeze_run(request: FreezeRunRequest) -> FreezeRunSuccess:
    """Freeze one draft into canonical stage and run documents."""
    repository_root = _root(request.root, "freeze_run")
    try:
        draft = load_run_plan_draft(request.draft)
        frozen = freeze_run_plan(
            repository_root,
            draft,
            trusted_source_repositories=request.trusted_source_repositories,
        )
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise _document_error("freeze_run", request.draft, exc) from exc
    return FreezeRunSuccess(
        run_id=frozen.run.run_id,
        files=frozen.files,
        publication_path=frozen.publication_path,
    )


def preflight(request: PreflightRequest) -> PreflightSuccess:
    """Check a committed plan and its host requirements before execution.

    Read ready and every check. Preflight may load approved workspace code.
    """
    repository_root = _root(request.root, "preflight")
    report = preflight_plan(
        repository_root,
        request.run_spec,
        trusted_source_repositories=request.trusted_source_repositories,
    )
    return PreflightSuccess(
        run_id=report.run_id,
        ready=report.ready,
        checks=report.checks,
    )


def execute_stage(request: ExecuteStageRequest) -> ExecuteStageSuccess:
    """Execute one selected stage and identify its declared outputs."""
    repository_root = _root(request.root, "execute_stage")
    try:
        selected = (
            request.run_spec
            if request.run_spec.is_absolute()
            else repository_root / request.run_spec
        )
        path = resolve_path(
            repository_root,
            selected.relative_to(repository_root).as_posix(),
            operation="read",
        )
        raw = path.read_bytes()
        run = RunPlan.model_validate(parse_yaml_bytes(raw))
        source = read_source(repository_root)
        with RunFetcher(
            repository_root, LocalArtifactStore(repository_root), str(source.repository)
        ) as fetcher:
            plan = checked_plan_reference(
                repository_root, path, run, raw, source, plan=None, fetcher=fetcher
            )
            stages = checked_plan_stages(repository_root, run, plan, fetcher=fetcher)
            reference = next(
                (item for item in run.stages if item.stage_id == request.stage_id), None
            )
            if reference is None:
                raise ValueError("selected stage is absent from the run plan")
            stage = stages[reference.stage_id]
            if not isinstance(stage, ComputationApplication):
                raise ValueError("runner-owned download stages require execute_attempt")
            experiment_raw = fetcher(
                storage_file(
                    plan.stored_at, f"experiments/{run.experiment_id}/spec.yaml"
                )
            )
            result = execute_stage_process(
                repository_root,
                run,
                reference,
                stage,
                plan_identity=FileIdentity(sha256=plan.sha256, bytes=plan.bytes),
                experiment_identity=FileIdentity.from_bytes(experiment_raw),
                timeout_seconds=request.timeout_seconds,
            )
    except StageExecutionError as exc:
        raise _application_error(
            operation="execute_stage",
            code="execution_failed",
            message="stage process failed",
            details={"stage_id": request.stage_id},
        ) from exc
    except (OSError, ValueError, WorkspaceError, yaml.YAMLError) as exc:
        raise _document_error("execute_stage", request.run_spec, exc) from exc
    return ExecuteStageSuccess(
        stage_id=request.stage_id,
        command=result.command,
        artifacts=result.artifacts,
        output_paths=result.output_paths or {},
        stdout=result.stdout,
        stderr=result.stderr,
    )


def _admission_failure(
    operation: OperationName, error: RunAdmissionError, path: Path
) -> ViperError:
    """Report an admission refusal using its established identity and reason."""
    details = {
        "run_id": error.run_id,
        "run_spec": path.as_posix(),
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
    """Project the executor's durable failure and recovery identity."""
    result = error.result
    details: dict[str, Any] = {}
    code: ErrorCode = "execution_failed"
    if result is not None:
        attempt = result.latest_attempt
        details = {
            "attempt_id": attempt.attempt_id,
            "attempt_status": attempt.status,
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
        if attempt.failure is not None:
            details["failure_code"] = attempt.failure.code
            details["stage_id"] = attempt.failure.stage_id
        if attempt.status == "cancelled":
            code = "cancelled"
    elif error.confirmation is not None:
        confirmation = error.confirmation
        attempt = confirmation.attempt
        details = {
            "attempt_id": attempt.attempt_id,
            "attempt_status": attempt.status,
            "resolved_attempt": confirmation.attempt_path.as_posix(),
            "journal": confirmation.journal_path.as_posix(),
            "reference": confirmation.attempt_reference.model_dump(mode="json"),
        }
        if attempt.failure is not None:
            details["failure_code"] = attempt.failure.code
            details["stage_id"] = attempt.failure.stage_id
        if attempt.status == "cancelled":
            code = "cancelled"
    return _application_error(operation, code, message, details=details)


def _execute_run_request(
    repository_root: Path,
    request: RunRequest,
    operation: Literal["run", "retry"],
) -> RunExecutionResult:
    """Execute a selected plan and map failures using the verified result."""
    try:
        return execute_run(
            repository_root,
            request.run_spec,
            timeout_seconds=request.timeout_seconds,
            retry=operation == "retry",
            trusted_source_repositories=request.trusted_source_repositories,
        )
    except RunAdmissionError as exc:
        raise _admission_failure(operation, exc, request.run_spec) from exc
    except RunError as exc:
        raise _run_failure(
            operation, exc, f"{operation} failed", request.run_spec
        ) from exc
    except WorkspaceError as exc:
        raise _application_error(
            operation,
            "write_conflict",
            "run workspace is active; inspect status before another execution",
        ) from exc
    except StageExecutionError as exc:
        raise _application_error(
            operation, "execution_failed", f"{operation} failed"
        ) from exc
    except VerificationError as exc:
        raise _application_error(
            operation, "verification_failed", f"{operation} verification failed"
        ) from exc
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise _document_error(operation, request.run_spec, exc) from exc


def run_request(request: RunRequest) -> RunSuccess:
    """Execute, publish, and verify one complete run on the active host.

    Execute a committed run_spec on the server host and wait for its terminal
    result. timeout_seconds bounds each worker. On a client timeout, inspect status
    by run_id before another execution call. Failed results include available
    journal and immutable references.
    """
    repository_root = _root(request.root, "run")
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
    repository_root = _root(request.root, "retry")
    result = _execute_run_request(repository_root, request, "retry")
    return RetrySuccess._from_execution(result)


def execute_benchmark(
    request: ExecuteBenchmarkRequest,
) -> ExecuteBenchmarkSuccess:
    """Execute and verify one independent benchmark confirmation.

    Independently confirm the frozen candidate plan using resolved_run and
    benchmark_spec. Inspect result.status, including failed criteria, and preserve
    result_path.
    """
    repository_root = _root(request.root, "execute_benchmark")
    try:
        execution = execute_benchmark_run(
            repository_root,
            request.resolved_run,
            request.benchmark_spec,
            timeout_seconds=request.timeout_seconds,
            trusted_source_repositories=request.trusted_source_repositories,
        )
    except BenchmarkExecutionError as exc:
        raise _application_error(
            operation="execute_benchmark",
            code="verification_failed",
            message="benchmark execution failed",
        ) from exc
    except RunAdmissionError as exc:
        raise _admission_failure(
            "execute_benchmark", exc, request.resolved_run
        ) from exc
    except WorkspaceError as exc:
        raise _application_error(
            "execute_benchmark",
            "write_conflict",
            "run workspace is active; inspect status",
        ) from exc
    except RunError as exc:
        raise _run_failure(
            "execute_benchmark", exc, "benchmark confirmation failed"
        ) from exc
    except StageExecutionError as exc:
        raise _application_error(
            operation="execute_benchmark",
            code="execution_failed",
            message="benchmark confirmation failed",
        ) from exc
    except VerificationError as exc:
        raise _application_error(
            operation="execute_benchmark",
            code="verification_failed",
            message="benchmark verification failed",
        ) from exc
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise _document_error("execute_benchmark", request.resolved_run, exc) from exc
    return ExecuteBenchmarkSuccess(
        result=execution.record,
        result_path=execution.path,
        publication_path=execution.publication_path,
    )


def plan_diff(request: PlanDiffRequest) -> PlanDiffSuccess:
    """Compare two frozen plans, including their referenced stage specs."""
    left_root = _root(request.left_root, "plan_diff")
    right_root = _root(request.right_root, "plan_diff")
    try:
        result = compare_frozen_plans(
            left_root,
            request.left_run_spec,
            right_root,
            request.right_run_spec,
        )
    except (InspectionError, OSError, ValueError, yaml.YAMLError) as exc:
        raise _application_error(
            operation="plan_diff",
            code="invalid_document",
            message="frozen plans could not be compared",
            details={
                "left_run_spec": request.left_run_spec.as_posix(),
                "right_run_spec": request.right_run_spec.as_posix(),
            },
        ) from exc
    return PlanDiffSuccess(
        left_run_id=result.left_run_id,
        right_run_id=result.right_run_id,
        identical=result.identical,
        changes=result.changes,
    )


def status(request: StatusRequest) -> StatusSuccess:
    """Inspect the latest durable attempt state using either a journal path or run_id.

    Returns the journal path, latest state, event and terminal flag. Confirm process
    liveness separately before retry.
    """
    path = request.path
    if request.run_id is not None:
        assert request.root is not None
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
    try:
        result = inspect_attempt_status(path)
    except (OSError, ValueError) as exc:
        raise _document_error("status", path, exc) from exc
    return StatusSuccess(
        path=result.journal,
        entry_count=result.entry_count,
        state=result.state,
        event=result.event,
        recorded_at=result.recorded_at,
        details=_redact_public_value(result.details),
        next_states=result.next_states,
        terminal=result.terminal,
    )


def _publication_path(request: PublicationRequest, operation: OperationName) -> Path:
    """Confine the selected publication operand to its workspace."""
    root = _root(request.root, operation)
    path = (
        request.operation_path
        if request.operation_path.is_absolute()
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
    try:
        result = observe_publication(path, wait=False)
    except (OSError, ValueError, PublicationError) as exc:
        raise _application_error(
            "publication_status",
            "publication_failed",
            "publication status could not be read",
        ) from exc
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
    try:
        result = recover_publication(path)
    except PublicationRetryError as exc:
        raise _application_error(
            "retry_publication",
            "invalid_request",
            "retry requires failed publication work",
        ) from exc
    except (OSError, ValueError, PublicationError) as exc:
        raise _application_error(
            "retry_publication", "publication_failed", "publication retry failed"
        ) from exc
    result = _public_publication_status(result)
    return RetryPublicationSuccess(result=result)


def export_run(request: ExportRunRequest) -> ExportRunSuccess:
    """Export one verified terminal run to a portable evidence bundle."""
    repository_root = _root(request.root, "export_run")
    selected = (
        request.resolved_run
        if request.resolved_run.is_absolute()
        else repository_root / request.resolved_run
    )
    try:
        result = execute_run_export(
            repository_root,
            selected,
            request.output,
            trusted_source_repositories=request.trusted_source_repositories,
        )
    except (OSError, RunError, RunExportError, VerificationError, ValueError) as exc:
        raise _application_error(
            operation="export_run",
            code="verification_failed",
            message="run export failed",
        ) from exc
    return ExportRunSuccess(result=result)


def _policy(repositories: frozenset[str]) -> VerificationPolicy:
    """Construct the verifier policy carried by one API request."""
    return VerificationPolicy(trusted_source_repositories=repositories)


_VerifiedT = TypeVar("_VerifiedT")


def _verify_document(
    request: VerificationRequest,
    repository_root: Path,
    operation: OperationName,
    model: type[_ModelT],
    verify: Callable[..., _VerifiedT],
    failure_message: str,
    fetcher: StorageFetcher | None,
) -> tuple[_ModelT, _VerifiedT]:
    """Load and independently verify one saved protocol document."""
    fetcher = _local_fetcher(repository_root, fetcher)
    try:
        document = _load_model(request.path, model)
        verified = verify(
            document,
            policy=_policy(request.trusted_source_repositories),
            fetcher=fetcher,
        )
    except VerificationError as exc:
        raise _application_error(
            operation, "verification_failed", failure_message
        ) from exc
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise _document_error(operation, request.path, exc) from exc
    return document, verified


def verify_run(
    request: VerifyRunRequest,
    *,
    fetcher: StorageFetcher | None = None,
) -> VerifyRunSuccess:
    """Verify a saved terminal run at path using user-approved source repository URLs.

    May retrieve files or execute artifact loaders.
    """
    repository_root = _root(request.root, "verify_run")
    resolved, verified = _verify_document(
        request,
        repository_root,
        "verify_run",
        RunResult,
        verify_run_result,
        "run verification failed",
        fetcher,
    )
    return VerifyRunSuccess(
        run_id=verified.plan.run.run_id,
        run_status=resolved.status,
        successful_attempt_id=resolved.successful_attempt_id,
        stage_ids=tuple(verified.resolved_stages),
        measurement_count=len(verified.measurements),
    )


def lineage(
    request: LineageRequest,
    *,
    fetcher: StorageFetcher | None = None,
) -> LineageSuccess:
    """Verify one terminal run and return its upstream lineage graph."""
    repository_root = _root(request.root, "lineage")
    _, verified = _verify_document(
        request,
        repository_root,
        "lineage",
        RunResult,
        verify_run_result,
        "run verification failed before lineage construction",
        fetcher,
    )
    result = build_lineage(verified)
    return LineageSuccess(
        run_id=result.run_id,
        nodes=result.nodes,
        edges=result.edges,
    )


def compare_runs(
    request: CompareRunsRequest,
    *,
    left_fetcher: StorageFetcher | None = None,
    right_fetcher: StorageFetcher | None = None,
) -> CompareRunsSuccess:
    """Verify two terminal runs and compare all of their connected evidence."""
    left_root = _root(request.left_root, "compare_runs")
    right_root = _root(request.right_root, "compare_runs")
    left_fetcher = _local_fetcher(
        left_root,
        left_fetcher,
    )
    right_fetcher = _local_fetcher(
        right_root,
        right_fetcher,
    )
    paths = {
        "left_path": request.left_path.as_posix(),
        "right_path": request.right_path.as_posix(),
    }
    try:
        left_resolved = _load_model(request.left_path, RunResult)
        right_resolved = _load_model(request.right_path, RunResult)
        policy = _policy(request.trusted_source_repositories)
        left = verify_run_result(
            left_resolved,
            policy=policy,
            fetcher=left_fetcher,
        )
        right = verify_run_result(
            right_resolved,
            policy=policy,
            fetcher=right_fetcher,
        )
    except VerificationError as exc:
        raise _application_error(
            operation="compare_runs",
            code="verification_failed",
            message="run verification failed before comparison",
            details=paths,
        ) from exc
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise _application_error(
            operation="compare_runs",
            code="invalid_document",
            message="terminal runs could not be loaded",
            details=paths,
        ) from exc
    result = compare_verified_runs(left, right)
    return CompareRunsSuccess(
        left_run_id=result.left_run_id,
        right_run_id=result.right_run_id,
        identical=result.identical,
        changes=result.changes,
    )


def verify_benchmark(
    request: VerifyBenchmarkRequest,
    *,
    fetcher: StorageFetcher | None = None,
) -> VerifyBenchmarkSuccess:
    """Verify a saved benchmark result and its independent confirmation.

    Supply approved source repository URLs.
    """
    repository_root = _root(request.root, "verify_benchmark")
    result, verified = _verify_document(
        request,
        repository_root,
        "verify_benchmark",
        BenchmarkResult,
        verify_benchmark_result,
        "benchmark verification failed",
        fetcher,
    )
    benchmark = verified.run.plan.benchmark
    assert benchmark is not None
    return VerifyBenchmarkSuccess(
        benchmark_id=benchmark.benchmark_id,
        run_id=verified.run.plan.run.run_id,
        benchmark_status=result.status,
        confirmation_attempt_id=verified.confirmation.attempt_id,
    )


def verify_pointer(
    request: VerifyPointerRequest,
    *,
    fetcher: StorageFetcher | None = None,
) -> VerifyPointerSuccess:
    """Verify one promoted artifact and report its physical file count."""
    repository_root = _root(request.root, "verify_pointer")
    _, artifact = _verify_document(
        request,
        repository_root,
        "verify_pointer",
        ArtifactPointer,
        verify_promoted_artifact,
        "artifact verification failed",
        fetcher,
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
    try:
        files = create_workspace(request.path, request.package)
    except InitError as exc:
        occupied = request.path.exists() and (
            not request.path.is_dir() or any(request.path.iterdir())
        )
        code: ErrorCode = "write_conflict" if occupied else "io_failed"
        raise _application_error(
            operation="init_workspace",
            code=code,
            message=str(exc),
            details={"path": request.path.as_posix()},
        ) from exc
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
    repository_root = _root(request.repository_root, "restore")
    selected = request.run_reference
    if isinstance(selected, LocalRunPath):
        run_reference = selected.path
    elif isinstance(selected, ViperCloudRunReference):
        run_reference = selected.uri
    else:
        run_reference = selected
    try:
        result = restore_run_artifacts(
            repository_root,
            run_reference,
            artifacts=request.artifacts,
            output=request.output,
        )
    except RestoreError as exc:
        raise _application_error(
            operation="restore",
            code="verification_failed",
            message="artifact restore failed",
        ) from exc
    except (OSError, ValueError, yaml.YAMLError) as exc:
        path = selected.path if isinstance(selected, LocalRunPath) else repository_root
        raise _document_error("restore", path, exc) from exc
    return RestoreSuccess(result=result)


def run_many(request: RunManyRequest) -> RunManySuccess:
    """Execute committed run_specs with bounded max_concurrency.

    Inspect every result.runs entry, including failed and skipped runs.
    stop_on_failure affects unscheduled work.
    """
    repository_root = _root(request.root, "run_many")
    try:
        result = execute_many(
            repository_root,
            request.run_specs,
            max_concurrency=request.max_concurrency,
            timeout_seconds=request.timeout_seconds,
            stop_on_failure=request.stop_on_failure,
            trusted_source_repositories=request.trusted_source_repositories,
        )
    except (OSError, ValueError, yaml.YAMLError) as exc:
        path = request.run_specs[0]
        raise _document_error("run_many", path, exc) from exc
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
    repository_root = _root(request.root, "catalog_refresh")
    knowledge_fetcher = fetcher
    fetcher = _local_fetcher(repository_root, fetcher)
    try:
        sources = tuple(
            _catalog_run_source(
                repository_root,
                path,
                request.trusted_source_repositories,
                fetcher,
            )
            for path in request.run_paths
        )
        benchmarks = []
        for path in request.benchmark_paths:
            reference, result = read_local_benchmark_terminal(
                repository_root,
                path,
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
    except VerificationError as error:
        raise _application_error(
            operation="catalog_refresh",
            code="verification_failed",
            message="catalog source verification failed",
        ) from error
    except (
        OSError,
        ValueError,
        yaml.YAMLError,
        sqlite3.Error,
        RestoreError,
        LocalStoreError,
    ) as error:
        raise _application_error(
            operation="catalog_refresh",
            code="invalid_document",
            message="catalog refresh failed",
        ) from error
    return CatalogRefreshSuccess(result=result)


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
    root = _root(request.root, "publish_run_journal")
    result = publish_saved_journal(
        root,
        request.resolved_run,
        trusted_source_repositories=request.trusted_source_repositories,
    )
    return PublishRunJournalSuccess(result=result)


def _search_knowledge(
    operation: OperationName, request: KnowledgeSearchRequest
) -> KnowledgeSearchSuccess:
    """Validate and invoke the catalog method for one fixed knowledge query."""
    query = KNOWLEDGE_QUERY_REGISTRY[operation].model_validate(request.query)
    return _query_knowledge(operation, request, query)


def _query_knowledge(
    operation: OperationName, request: KnowledgeSearchRequest, query: BaseModel
) -> KnowledgeSearchSuccess:
    """Execute the already validated operation-specific query."""
    repository_root = _root(request.root, operation)
    _, method = _KNOWLEDGE_QUERY_ROUTES[operation]
    page = getattr(catalog(root=repository_root).knowledge, method)(query)
    return KnowledgeSearchSuccess(operation=operation, page=page)


def search_primitives(request: KnowledgeSearchRequest) -> KnowledgeSearchSuccess:
    """Return ontology primitives matching one exact query."""
    return _search_knowledge("search_primitives", request)


def search_assignments(request: KnowledgeSearchRequest) -> KnowledgeSearchSuccess:
    """Return primitive assignments matching one exact query."""
    return _search_knowledge("search_assignments", request)


def search_modulations(request: KnowledgeSearchRequest) -> KnowledgeSearchSuccess:
    """Return controlled modulations matching one exact query."""
    return _search_knowledge("search_modulations", request)


def search_effects(request: KnowledgeSearchRequest) -> KnowledgeSearchSuccess:
    """Return effect estimates matching one exact query."""
    return _search_knowledge("search_effects", request)


def search_impacts(request: KnowledgeSearchRequest) -> KnowledgeSearchSuccess:
    """Return impact assessments matching one exact query."""
    return _search_knowledge("search_impacts", request)


def search_diagnostics(request: KnowledgeSearchRequest) -> KnowledgeSearchSuccess:
    """Return diagnostic signatures matching one exact query."""
    return _search_knowledge("search_diagnostics", request)


def search_assertions(request: KnowledgeSearchRequest) -> KnowledgeSearchSuccess:
    """Return journal assertions matching one exact query."""
    return _search_knowledge("search_assertions", request)


def search_retrieval_judgments(
    request: KnowledgeSearchRequest,
) -> KnowledgeSearchSuccess:
    """Return retrieval judgments matching one exact query."""
    return _search_knowledge("search_retrieval_judgments", request)


def search_similar(request: KnowledgeSearchRequest) -> KnowledgeSearchSuccess:
    """Rank vectors inside one exact view."""
    return _search_knowledge("search_similar", request)


def _knowledge_publication_error(
    operation: OperationName, request: PublishKnowledgeRequest
) -> str | None:
    """Check the record kind and required timestamp before invoking its store."""
    if not isinstance(request.record.value, KNOWLEDGE_PUBLICATION_MODELS[operation]):
        return "knowledge record kind differs from the operation"
    if operation == "publish_impact_policy":
        if request.published_at is None:
            return "impact policy publication requires published_at"
    elif request.published_at is not None:
        return "published_at is only accepted for impact policy publication"
    return None


def _publish_knowledge(
    operation: OperationName,
    request: PublishKnowledgeRequest,
) -> PublishKnowledgeSuccess:
    """Route one typed envelope through its matching store method."""
    error = _knowledge_publication_error(operation, request)
    if error is not None:
        raise ValueError(error)
    return _publish_validated_knowledge(operation, request)


def _publish_validated_knowledge(
    operation: OperationName, request: PublishKnowledgeRequest
) -> PublishKnowledgeSuccess:
    """Publish the already validated operation-specific record."""
    repository_root = _root(request.root, operation)
    _, method = _KNOWLEDGE_PUBLICATION_ROUTES[operation]
    publish = getattr(open_knowledge(root=repository_root), method)
    value = request.record.value
    if operation == "publish_impact_policy":
        result = publish(value, published_at=request.published_at)
    else:
        result = publish(value)
    return PublishKnowledgeSuccess(operation=operation, publication=result)


def publish_ontology(request: PublishKnowledgeRequest) -> PublishKnowledgeSuccess:
    """Publish one ontology record."""
    return _publish_knowledge("publish_ontology", request)


def publish_assignment(request: PublishKnowledgeRequest) -> PublishKnowledgeSuccess:
    """Publish one primitive assignment record."""
    return _publish_knowledge("publish_assignment", request)


def publish_modulation(request: PublishKnowledgeRequest) -> PublishKnowledgeSuccess:
    """Publish one controlled modulation record."""
    return _publish_knowledge("publish_modulation", request)


def publish_effect(request: PublishKnowledgeRequest) -> PublishKnowledgeSuccess:
    """Publish one effect estimate record."""
    return _publish_knowledge("publish_effect", request)


def publish_impact_policy(
    request: PublishKnowledgeRequest,
) -> PublishKnowledgeSuccess:
    """Publish one impact policy record."""
    return _publish_knowledge("publish_impact_policy", request)


def publish_impact(request: PublishKnowledgeRequest) -> PublishKnowledgeSuccess:
    """Publish one impact assessment record."""
    return _publish_knowledge("publish_impact", request)


def publish_diagnostic(request: PublishKnowledgeRequest) -> PublishKnowledgeSuccess:
    """Publish one diagnostic signature record."""
    return _publish_knowledge("publish_diagnostic", request)


def publish_assertion(request: PublishKnowledgeRequest) -> PublishKnowledgeSuccess:
    """Publish one journal assertion record."""
    return _publish_knowledge("publish_assertion", request)


def publish_vector(request: PublishKnowledgeRequest) -> PublishKnowledgeSuccess:
    """Publish one knowledge vector record."""
    return _publish_knowledge("publish_vector", request)


def publish_retrieval_judgment(
    request: PublishKnowledgeRequest,
) -> PublishKnowledgeSuccess:
    """Publish one reviewed retrieval judgment record."""
    return _publish_knowledge("publish_retrieval_judgment", request)


OperationEffect = Literal["excluded", "observe", "read_effect", "execute"]

_OPERATION_REGISTRY: dict[
    OperationName, tuple[RequestType, Handler, OperationEffect]
] = {
    "validate_stage": (ValidateStageRequest, validate_stage, "excluded"),
    "validate_resolved_stage": (
        ValidateResolvedStageRequest,
        validate_resolved_stage,
        "excluded",
    ),
    "validate_run_spec": (ValidateRunSpecRequest, validate_run_spec, "excluded"),
    "freeze_run": (FreezeRunRequest, freeze_run, "excluded"),
    "preflight": (PreflightRequest, preflight, "execute"),
    "execute_stage": (ExecuteStageRequest, execute_stage, "excluded"),
    "run": (RunRequest, run_request, "execute"),
    "run_many": (RunManyRequest, run_many, "execute"),
    "retry": (RetryRequest, retry_request, "execute"),
    "execute_benchmark": (ExecuteBenchmarkRequest, execute_benchmark, "execute"),
    "export_run": (ExportRunRequest, export_run, "excluded"),
    "env_doctor": (EnvDoctorRequest, env_doctor, "excluded"),
    "restore": (RestoreRequest, restore_artifacts, "execute"),
    "plan_diff": (PlanDiffRequest, plan_diff, "observe"),
    "lineage": (LineageRequest, lineage, "read_effect"),
    "status": (StatusRequest, status, "observe"),
    "publication_status": (PublicationRequest, publication_status, "observe"),
    "retry_publication": (PublicationRequest, retry_publication, "execute"),
    "compare_runs": (CompareRunsRequest, compare_runs, "read_effect"),
    "verify_run": (VerifyRunRequest, verify_run, "read_effect"),
    "verify_benchmark": (VerifyBenchmarkRequest, verify_benchmark, "read_effect"),
    "verify_pointer": (VerifyPointerRequest, verify_pointer, "read_effect"),
    "get_schema": (SchemaRequest, get_schema, "observe"),
    "get_capabilities": (CapabilitiesRequest, get_capabilities, "observe"),
    "init_workspace": (InitWorkspaceRequest, init_workspace, "excluded"),
    "catalog_refresh": (CatalogRefreshRequest, catalog_refresh, "execute"),
    "search_runs": (SearchRunsRequest, search_runs, "observe"),
    "search_artifacts": (SearchArtifactsRequest, search_artifacts, "observe"),
    "search_measurements": (SearchMeasurementsRequest, search_measurements, "observe"),
    "search_benchmarks": (SearchBenchmarksRequest, search_benchmarks, "observe"),
    "knowledge_refresh": (KnowledgeRefreshRequest, knowledge_refresh, "execute"),
    "publish_run_journal": (PublishRunJournalRequest, publish_run_journal, "execute"),
    "search_primitives": (KnowledgeSearchRequest, search_primitives, "observe"),
    "search_assignments": (KnowledgeSearchRequest, search_assignments, "observe"),
    "search_modulations": (KnowledgeSearchRequest, search_modulations, "observe"),
    "search_effects": (KnowledgeSearchRequest, search_effects, "observe"),
    "search_impacts": (KnowledgeSearchRequest, search_impacts, "observe"),
    "search_diagnostics": (KnowledgeSearchRequest, search_diagnostics, "observe"),
    "search_assertions": (KnowledgeSearchRequest, search_assertions, "observe"),
    "search_retrieval_judgments": (
        KnowledgeSearchRequest,
        search_retrieval_judgments,
        "observe",
    ),
    "search_similar": (KnowledgeSearchRequest, search_similar, "observe"),
    "publish_ontology": (PublishKnowledgeRequest, publish_ontology, "execute"),
    "publish_assignment": (PublishKnowledgeRequest, publish_assignment, "execute"),
    "publish_modulation": (PublishKnowledgeRequest, publish_modulation, "execute"),
    "publish_effect": (PublishKnowledgeRequest, publish_effect, "execute"),
    "publish_impact_policy": (
        PublishKnowledgeRequest,
        publish_impact_policy,
        "execute",
    ),
    "publish_impact": (PublishKnowledgeRequest, publish_impact, "execute"),
    "publish_diagnostic": (PublishKnowledgeRequest, publish_diagnostic, "execute"),
    "publish_assertion": (PublishKnowledgeRequest, publish_assertion, "execute"),
    "publish_vector": (PublishKnowledgeRequest, publish_vector, "execute"),
    "publish_retrieval_judgment": (
        PublishKnowledgeRequest,
        publish_retrieval_judgment,
        "execute",
    ),
}
OPERATIONS = tuple(_OPERATION_REGISTRY)
REQUEST_REGISTRY = {
    operation: request for operation, (request, _, _) in _OPERATION_REGISTRY.items()
}
HANDLER_REGISTRY = {
    operation: handler for operation, (_, handler, _) in _OPERATION_REGISTRY.items()
}


OPERATION_EFFECTS = {
    operation: effect for operation, (_, _, effect) in _OPERATION_REGISTRY.items()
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
        **{model.__name__: model for model in KNOWLEDGE_QUERY_REGISTRY.values()},
    }
)


def request_failure(operation: OperationName, error: ValueError) -> ViperFailure:
    """Project safe request rejection details and redact supplied values."""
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
        query = (
            KNOWLEDGE_QUERY_REGISTRY[operation].model_validate(request.query)
            if isinstance(request, KnowledgeSearchRequest)
            else None
        )
        if isinstance(request, PublishKnowledgeRequest):
            error = _knowledge_publication_error(operation, request)
            if error is not None:
                raise ValueError(error)
        if bind is not None:
            request = bind(request)
    except ValueError as exc:
        return request_failure(operation, exc)
    except OSError:
        return request_failure(operation, ValueError("request path is unavailable"))
    try:
        if isinstance(request, KnowledgeSearchRequest):
            assert query is not None
            return _query_knowledge(operation, request, query)
        if isinstance(request, PublishKnowledgeRequest):
            return _publish_validated_knowledge(operation, request)
        return HANDLER_REGISTRY[operation](request)
    except ViperError as exc:
        return exc.failure
    except Exception as exc:
        if operation.startswith("search_"):
            code: ErrorCode
            message: str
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
                    "catalog is unreadable or invalid; rebuild it with catalog_refresh",
                )
            elif isinstance(exc, ValueError) and str(exc) in {
                "catalog cursor is invalid",
                "catalog cursor belongs to another query",
                "catalog cursor offset is invalid",
                "similarity query vector cannot be zero",
                "similarity query width differs from its view",
            }:
                code, message = "invalid_request", str(exc)
            else:
                return ViperFailure(
                    operation=operation,
                    origin="internal",
                    code="internal_error",
                    message="unexpected application failure",
                )
            return ViperFailure(
                operation=operation, origin="application", code=code, message=message
            )
        return ViperFailure(
            operation=operation,
            origin="internal",
            code="internal_error",
            message="unexpected application failure",
        )


def result_json_bytes(result: APIModel) -> bytes:
    """Encode one API result as deterministic UTF-8 JSON."""

    def normalize(value: Any) -> Any:
        """Convert public values into one canonical JSON-compatible form."""
        if isinstance(value, BaseModel):
            return normalize(value.model_dump(mode="python"))
        if isinstance(value, Path):
            return value.as_posix()
        if isinstance(value, AnyUrl):
            return str(value)
        if isinstance(value, datetime):
            if value.tzinfo is None:
                raise ValueError("public datetimes must include a timezone")
            return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
        if isinstance(value, bytes):
            return b64encode(value).decode("ascii")
        if isinstance(value, Enum):
            return normalize(value.value)
        if isinstance(value, Mapping):
            return {
                str(key): normalize(value[key])
                for key in sorted(value, key=lambda item: str(item))
            }
        if isinstance(value, (set, frozenset)):
            normalized = [normalize(item) for item in value]
            return sorted(
                normalized,
                key=lambda item: json.dumps(
                    item,
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                ),
            )
        if isinstance(value, (list, tuple)):
            return [normalize(item) for item in value]
        return value

    value = normalize(result)
    rendered = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return f"{rendered}\n".encode()


class PythonRunError(RuntimeError):
    """Report a mismatch between a launched callable and its frozen stage."""


def _stage_parser() -> ArgumentParser:
    """Build the argument parser used by a workspace stage entrypoint."""
    parser = ArgumentParser(add_help=True)
    parser.add_argument("--run", required=True, dest="run_spec", type=Path)
    parser.add_argument("--stage", required=True)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--timeout-seconds", type=float)
    parser.add_argument("--trust-source", action="append", default=[])
    return parser


def run(
    stage_callable: Callable[[Any], None],
    *,
    argv: Sequence[str] | None = None,
) -> RunSuccess:
    """Bind one launched callable to a frozen stage and execute its complete run."""
    arguments = _stage_parser().parse_args(None if argv is None else list(argv))
    repository_root = resolve_root(arguments.root)
    run_spec_path = arguments.run_spec

    if not run_spec_path.is_absolute():
        run_spec_path = repository_root / run_spec_path

    run_spec_path = run_spec_path.resolve()
    if not run_spec_path.is_relative_to(repository_root):
        raise PythonRunError("run specification is outside the workspace root")

    run_spec = RunPlan.model_validate(parse_yaml_bytes(run_spec_path.read_bytes()))
    selected = next(
        (stage for stage in run_spec.stages if stage.stage_id == arguments.stage),
        None,
    )

    if selected is None:
        raise PythonRunError("selected stage ID is absent from the run plan")

    stage_path = (repository_root / selected.spec).resolve()
    stage_raw = stage_path.read_bytes()
    if len(stage_raw) != selected.bytes or hashlib.sha256(stage_raw).hexdigest() != (
        selected.sha256
    ):
        raise PythonRunError("selected stage specification differs from RunStageRef")

    stage = load_stage_document(parse_yaml_bytes(stage_raw))
    if not isinstance(stage, ComputationApplication):
        raise PythonRunError("selected stage is not parameterized")

    source_file = getattr(stage_callable, "__viper_source_path__", None)
    if source_file is None:
        source_file = inspect.getsourcefile(stage_callable)

    if source_file is None:
        raise PythonRunError("launched stage callable has no source file")

    source_path = Path(source_file).resolve()
    if not source_path.is_relative_to(repository_root):
        raise PythonRunError("launched stage callable is outside the workspace root")

    relative_source = source_path.relative_to(repository_root).as_posix()
    if relative_source != stage.implementation.path:
        raise PythonRunError("launched stage callable path differs from the plan")

    if stage_callable.__name__ != stage.implementation.symbol:
        raise PythonRunError("launched stage callable symbol differs from the plan")

    verify_stage_implementation_bytes(stage.implementation, source_path.read_bytes())
    definition = stage_definition(stage_callable)
    if definition.kind != stage.kind:
        raise PythonRunError("launched stage decorator kind differs from the plan")

    if definition.config_type.__name__ != stage.config_type.symbol:
        raise PythonRunError("launched config class differs from the plan")

    return run_request(
        RunRequest(
            run_spec=run_spec_path,
            root=repository_root,
            timeout_seconds=arguments.timeout_seconds,
            trusted_source_repositories=frozenset(arguments.trust_source),
        )
    )


def retry(
    run_spec: Path,
    *,
    root: Path,
    timeout_seconds: float | None = None,
    trusted_source_repositories: frozenset[str] = frozenset(),
) -> RetrySuccess:
    """Append one attempt to a failed frozen run."""
    repository_root = resolve_root(root)
    selected = run_spec if run_spec.is_absolute() else repository_root / run_spec
    selected = selected.resolve()
    if not selected.is_relative_to(repository_root):
        raise PythonRunError("run specification is outside the workspace root")
    return retry_request(
        RetryRequest(
            run_spec=selected,
            root=repository_root,
            timeout_seconds=timeout_seconds,
            trusted_source_repositories=trusted_source_repositories,
        )
    )


__all__ = [
    "APIModel",
    "CapabilitiesRequest",
    "CapabilitiesSuccess",
    "CatalogRefreshRequest",
    "CatalogRefreshSuccess",
    "CompareRunsRequest",
    "CompareRunsSuccess",
    "ExecuteStageRequest",
    "ExecuteStageSuccess",
    "ExecuteBenchmarkRequest",
    "ExecuteBenchmarkSuccess",
    "EnvDoctorRequest",
    "EnvDoctorSuccess",
    "ExportRunRequest",
    "ExportRunSuccess",
    "ErrorCode",
    "FailureOrigin",
    "FreezeRunRequest",
    "FreezeRunSuccess",
    "InitWorkspaceRequest",
    "InitWorkspaceSuccess",
    "LineageRequest",
    "LineageSuccess",
    "KnowledgeRefreshRequest",
    "KnowledgeRefreshSuccess",
    "KnowledgeSearchRequest",
    "KnowledgeSearchSuccess",
    "OperationName",
    "PythonRunError",
    "PlanDiffRequest",
    "PlanDiffSuccess",
    "PreflightRequest",
    "PreflightSuccess",
    "PublishKnowledgeRequest",
    "PublishKnowledgeSuccess",
    "RunRequest",
    "RunSuccess",
    "RunManyRequest",
    "RunManySuccess",
    "RetryRequest",
    "RetrySuccess",
    "RestoreRequest",
    "RestoreRequestReference",
    "RestoreSuccess",
    "LocalRunPath",
    "ViperCloudRunReference",
    "SchemaRequest",
    "SchemaSuccess",
    "SearchArtifactsRequest",
    "SearchArtifactsSuccess",
    "SearchBenchmarksRequest",
    "SearchBenchmarksSuccess",
    "SearchMeasurementsRequest",
    "SearchMeasurementsSuccess",
    "SearchRunsRequest",
    "SearchRunsSuccess",
    "StatusRequest",
    "StatusSuccess",
    "PublicationRequest",
    "PublicationStatusSuccess",
    "RetryPublicationSuccess",
    "SuccessModel",
    "ValidateResolvedStageRequest",
    "ValidateResolvedStageSuccess",
    "ValidateRunSpecRequest",
    "ValidateRunSpecSuccess",
    "ValidateStageRequest",
    "ValidateStageSuccess",
    "VerifyBenchmarkRequest",
    "VerifyBenchmarkSuccess",
    "VerifyPointerRequest",
    "VerifyPointerSuccess",
    "VerifyRunRequest",
    "VerifyRunSuccess",
    "ViperError",
    "ViperFailure",
    "catalog_refresh",
    "compare_runs",
    "dispatch",
    "env_doctor",
    "execute_stage",
    "execute_benchmark",
    "restore_artifacts",
    "freeze_run",
    "get_capabilities",
    "init_workspace",
    "get_schema",
    "knowledge_refresh",
    "PublishRunJournalRequest",
    "PublishRunJournalSuccess",
    "publish_run_journal",
    "lineage",
    "plan_diff",
    "preflight",
    "publish_assertion",
    "publish_assignment",
    "publish_diagnostic",
    "publish_effect",
    "publish_impact",
    "publish_modulation",
    "publish_ontology",
    "publish_retrieval_judgment",
    "publish_vector",
    "result_json_bytes",
    "retry",
    "run",
    "run_many",
    "search_artifacts",
    "search_assertions",
    "search_assignments",
    "search_benchmarks",
    "search_diagnostics",
    "search_effects",
    "search_impacts",
    "search_measurements",
    "search_modulations",
    "search_primitives",
    "search_retrieval_judgments",
    "search_runs",
    "search_similar",
    "status",
    "publication_status",
    "retry_publication",
    "validate_resolved_stage",
    "validate_run_spec",
    "validate_stage",
    "verify_benchmark",
    "verify_pointer",
    "verify_run",
]
