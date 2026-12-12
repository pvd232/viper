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
from typing import Annotated, Any, Literal

import yaml
from pydantic import (
    AnyUrl,
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationError,
    field_validator,
)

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
    CatalogRefreshResult,
    CatalogRunSource,
    MeasurementPage,
    MeasurementQuery,
    RunPage,
    RunQuery,
    catalog,
)
from .evidence import StorageFetcher, VerificationError, VerificationPolicy
from .execution._batch import run_many as execute_many
from .execution._benchmark import benchmark as execute_benchmark_run
from .execution._export import export_run as execute_run_export
from .execution._restore import restore as restore_run_artifacts
from .execution._run import run as execute_run
from .execution._stage import StageExecutionError, execute_stage_process
from .execution.errors import (
    BenchmarkExecutionError,
    RestoreError,
    RunError,
    RunExportError,
)
from .execution.results import ExperimentExecutionResult, RunExportResult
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
from .references import LocalFileRef, ResolvedFileRef, RunResultRef
from .repository import (
    InitError,
    RootError,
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
from .reuse import catalog_reuse_candidates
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
from .storage import LocalArtifactStore, content_revision
from .verification import (
    verify_benchmark_result,
    verify_promoted_artifact,
    verify_run_result,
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
    """Remove credential-bearing values from public failure details."""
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
    """Select one authored stage specification."""


class ValidateStageSuccess(SuccessModel):
    """Report the kind of one valid authored stage specification."""

    operation: Literal["validate_stage"] = "validate_stage"  # pyright: ignore[reportIncompatibleVariableOverride]
    path: Path
    stage_kind: str


class ValidateResolvedStageRequest(PathRequest):
    """Select one resolved stage specification."""


class ValidateResolvedStageSuccess(SuccessModel):
    """Report the kind of one valid resolved stage specification."""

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


class FreezeRunRequest(APIModel):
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


class PreflightRequest(APIModel):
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


class RunRequest(APIModel):
    """Select one frozen plan for complete execution on the active host."""

    run_spec: Path
    root: Path
    timeout_seconds: float | None = Field(default=None, gt=0)


class RunSuccess(SuccessModel):
    """Report the terminal document written by one verified run."""

    operation: Literal["run"] = "run"  # pyright: ignore[reportIncompatibleVariableOverride]
    run_id: RunId
    attempt_id: int = Field(ge=1)
    resolved_attempt: Path
    resolved_run: Path
    journal: Path
    reference: RunResultRef

    publication_path: Path | None = Field(
        default=None, description="Background publication operation, when present."
    )


class RetryRequest(RunRequest):
    """Select a failed frozen run for one new attempt."""


class RetrySuccess(SuccessModel):
    """Report the terminal document written by one successful retry."""

    operation: Literal["retry"] = "retry"  # pyright: ignore[reportIncompatibleVariableOverride]
    run_id: RunId
    attempt_id: int = Field(ge=2)
    resolved_run: Path
    journal: Path
    reference: RunResultRef

    publication_path: Path | None = Field(
        default=None, description="Background publication operation, when present."
    )


class ExecuteBenchmarkRequest(APIModel):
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


class StatusRequest(PathRequest):
    """Select one durable local attempt journal."""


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


class RunManyRequest(APIModel):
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


KNOWLEDGE_PUBLICATION_MODELS: dict[OperationName, tuple[type[BaseModel], ...]] = {
    "publish_ontology": (OntologySpec,),
    "publish_assignment": (
        DeclaredPrimitiveAssignment,
        InferredPrimitiveAssignment,
        ReviewedPrimitiveAssignment,
    ),
    "publish_modulation": (Modulation,),
    "publish_effect": (EffectEstimate,),
    "publish_impact_policy": (ImpactPolicy,),
    "publish_impact": (ImpactAssessment,),
    "publish_diagnostic": (DiagnosticSignature,),
    "publish_assertion": (JournalAssertion,),
    "publish_vector": (KnowledgeVector,),
    "publish_retrieval_judgment": (RetrievalJudgment,),
}


KNOWLEDGE_QUERY_REGISTRY: dict[OperationName, type[BaseModel]] = {
    "search_primitives": PrimitiveQuery,
    "search_assignments": AssignmentQuery,
    "search_modulations": ModulationQuery,
    "search_effects": EffectQuery,
    "search_impacts": ImpactQuery,
    "search_diagnostics": DiagnosticQuery,
    "search_assertions": AssertionQuery,
    "search_retrieval_judgments": RetrievalJudgmentQuery,
    "search_similar": SimilarityQuery,
}


SCHEMA_REGISTRY: dict[str, Any] = {
    "PublishRunJournalRequest": PublishRunJournalRequest,
    "PublishRunJournalSuccess": PublishRunJournalSuccess,
    "ArtifactPointer": ArtifactPointer,
    "BenchmarkResult": BenchmarkResult,
    "CapabilitiesRequest": CapabilitiesRequest,
    "CapabilitiesSuccess": CapabilitiesSuccess,
    "CatalogRefreshRequest": CatalogRefreshRequest,
    "CatalogRefreshSuccess": CatalogRefreshSuccess,
    "KnowledgeRefreshRequest": KnowledgeRefreshRequest,
    "KnowledgeRefreshSuccess": KnowledgeRefreshSuccess,
    "KnowledgeSearchRequest": KnowledgeSearchRequest,
    "KnowledgeSearchSuccess": KnowledgeSearchSuccess,
    "PublishKnowledgeRequest": PublishKnowledgeRequest,
    "PublishKnowledgeSuccess": PublishKnowledgeSuccess,
    "ExecuteStageRequest": ExecuteStageRequest,
    "ExecuteStageSuccess": ExecuteStageSuccess,
    "ExecuteBenchmarkRequest": ExecuteBenchmarkRequest,
    "ExecuteBenchmarkSuccess": ExecuteBenchmarkSuccess,
    "ExportRunRequest": ExportRunRequest,
    "ExportRunSuccess": ExportRunSuccess,
    "EnvDoctorRequest": EnvDoctorRequest,
    "EnvDoctorSuccess": EnvDoctorSuccess,
    "RestoreRequest": RestoreRequest,
    "RestoreSuccess": RestoreSuccess,
    "FreezeRunRequest": FreezeRunRequest,
    "FreezeRunSuccess": FreezeRunSuccess,
    "InitWorkspaceRequest": InitWorkspaceRequest,
    "InitWorkspaceSuccess": InitWorkspaceSuccess,
    "LineageRequest": LineageRequest,
    "LineageSuccess": LineageSuccess,
    "CompareRunsRequest": CompareRunsRequest,
    "CompareRunsSuccess": CompareRunsSuccess,
    "PlanDiffRequest": PlanDiffRequest,
    "PlanDiffSuccess": PlanDiffSuccess,
    "StatusRequest": StatusRequest,
    "StatusSuccess": StatusSuccess,
    "PreflightRequest": PreflightRequest,
    "PreflightSuccess": PreflightSuccess,
    "RunResult": RunResult,
    "RunRequest": RunRequest,
    "RunSuccess": RunSuccess,
    "RunManyRequest": RunManyRequest,
    "RunManySuccess": RunManySuccess,
    "RetryRequest": RetryRequest,
    "RetrySuccess": RetrySuccess,
    "RunPlan": RunPlan,
    "SchemaRequest": SchemaRequest,
    "SchemaSuccess": SchemaSuccess,
    "SearchArtifactsRequest": SearchArtifactsRequest,
    "SearchArtifactsSuccess": SearchArtifactsSuccess,
    "SearchBenchmarksRequest": SearchBenchmarksRequest,
    "SearchBenchmarksSuccess": SearchBenchmarksSuccess,
    "SearchMeasurementsRequest": SearchMeasurementsRequest,
    "SearchMeasurementsSuccess": SearchMeasurementsSuccess,
    "SearchRunsRequest": SearchRunsRequest,
    "SearchRunsSuccess": SearchRunsSuccess,
    "StageApplicationUnion": StageApplicationUnion,
    "ValidateResolvedStageRequest": ValidateResolvedStageRequest,
    "ValidateResolvedStageSuccess": ValidateResolvedStageSuccess,
    "ValidateRunSpecRequest": ValidateRunSpecRequest,
    "ValidateRunSpecSuccess": ValidateRunSpecSuccess,
    "ValidateStageRequest": ValidateStageRequest,
    "ValidateStageSuccess": ValidateStageSuccess,
    "VerifyBenchmarkRequest": VerifyBenchmarkRequest,
    "VerifyBenchmarkSuccess": VerifyBenchmarkSuccess,
    "VerifyPointerRequest": VerifyPointerRequest,
    "VerifyPointerSuccess": VerifyPointerSuccess,
    "VerifyRunRequest": VerifyRunRequest,
    "VerifyRunSuccess": VerifyRunSuccess,
    "ViperFailure": ViperFailure,
}

SCHEMA_REGISTRY.update(
    {model.__name__: model for model in KNOWLEDGE_QUERY_REGISTRY.values()}
)

OPERATIONS: tuple[OperationName, ...] = (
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
)


def _load_model(path: Path, model_type: type[BaseModel]) -> BaseModel:
    """Load one local YAML document through its concrete Pydantic model."""
    return model_type.model_validate(parse_yaml_bytes(path.read_bytes()))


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
    return ViperError(
        ViperFailure(
            operation=operation,
            origin="application",
            code=code,
            message=message,
            details={"path": path.as_posix()},
        )
    )


def _root(root: Path, operation: OperationName) -> Path:
    """Resolve one operation root or raise its stable API failure."""
    try:
        return resolve_root(root)
    except RootError as error:
        raise ViperError(
            ViperFailure(
                operation=operation,
                origin="application",
                code="invalid_document",
                message="workspace root is invalid",
                details={
                    "root": root.as_posix(),
                },
            )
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
    """Validate a stage result record without verifying its referenced plan."""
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
        frozen = freeze_run_plan(repository_root, draft)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise _document_error("freeze_run", request.draft, exc) from exc
    return FreezeRunSuccess(
        run_id=frozen.run.run_id,
        files=frozen.files,
        publication_path=frozen.publication_path,
    )


def preflight(request: PreflightRequest) -> PreflightSuccess:
    """Inspect one complete local plan before allocating a run attempt."""
    repository_root = _root(request.root, "preflight")
    report = preflight_plan(repository_root, request.run_spec)
    return PreflightSuccess(
        run_id=report.run_id,
        ready=report.ready,
        checks=report.checks,
    )


def execute_stage(request: ExecuteStageRequest) -> ExecuteStageSuccess:
    """Execute one selected stage and identify its declared outputs."""
    repository_root = _root(request.root, "execute_stage")
    try:
        run = _load_model(request.run_spec, RunPlan)
        assert isinstance(run, RunPlan)
        reference = next(
            (stage for stage in run.stages if stage.stage_id == request.stage_id),
            None,
        )
        if reference is None:
            raise ValueError("selected stage is absent from the run plan")
        stage = load_stage_spec(repository_root / reference.spec)
        if not isinstance(stage, ComputationApplication):
            raise ValueError("runner-owned download stages require execute_attempt")
        result = execute_stage_process(
            repository_root,
            run,
            reference,
            stage,
            timeout_seconds=request.timeout_seconds,
        )
    except StageExecutionError as exc:
        raise ViperError(
            ViperFailure(
                operation="execute_stage",
                origin="application",
                code="execution_failed",
                message="stage process failed",
                details={"stage_id": request.stage_id},
            )
        ) from exc
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise _document_error("execute_stage", request.run_spec, exc) from exc
    return ExecuteStageSuccess(
        stage_id=request.stage_id,
        command=result.command,
        artifacts=result.artifacts,
        output_paths=result.output_paths or {},
        stdout=result.stdout,
        stderr=result.stderr,
    )


def run_request(request: RunRequest) -> RunSuccess:
    """Execute, publish, and verify one complete run on the active host."""
    repository_root = _root(request.root, "run")
    try:
        result = execute_run(
            repository_root,
            request.run_spec,
            timeout_seconds=request.timeout_seconds,
        )
    except (RunError, StageExecutionError) as exc:
        raise ViperError(
            ViperFailure(
                operation="run",
                origin="application",
                code="execution_failed",
                message="run failed",
            )
        ) from exc
    except VerificationError as exc:
        raise ViperError(
            ViperFailure(
                operation="run",
                origin="application",
                code="verification_failed",
                message="run verification failed",
            )
        ) from exc
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise _document_error("run", request.run_spec, exc) from exc
    run = RunPlan.model_validate(parse_yaml_bytes(request.run_spec.read_bytes()))
    attempt_id = result.record.successful_attempt_id
    assert attempt_id is not None
    return RunSuccess(
        run_id=run.run_id,
        attempt_id=attempt_id,
        resolved_attempt=(
            result.path.parent / "attempts" / str(attempt_id) / "resolved.yaml"
        ),
        resolved_run=result.path,
        journal=result.journal_path,
        reference=result.reference,
        publication_path=result.publication_path,
    )


def retry_request(request: RetryRequest) -> RetrySuccess:
    """Append one attempt to a failed frozen run and verify its terminal result."""
    repository_root = _root(request.root, "retry")
    try:
        result = execute_run(
            repository_root,
            request.run_spec,
            timeout_seconds=request.timeout_seconds,
            retry=True,
        )
    except (RunError, StageExecutionError) as exc:
        raise ViperError(
            ViperFailure(
                operation="retry",
                origin="application",
                code="execution_failed",
                message="retry failed",
            )
        ) from exc
    except VerificationError as exc:
        raise ViperError(
            ViperFailure(
                operation="retry",
                origin="application",
                code="verification_failed",
                message="retry verification failed",
            )
        ) from exc
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise _document_error("retry", request.run_spec, exc) from exc
    run_spec = RunPlan.model_validate(parse_yaml_bytes(request.run_spec.read_bytes()))
    attempt_id = result.record.successful_attempt_id
    assert attempt_id is not None
    return RetrySuccess(
        run_id=run_spec.run_id,
        attempt_id=attempt_id,
        resolved_run=result.path,
        journal=result.journal_path,
        reference=result.reference,
        publication_path=result.publication_path,
    )


def execute_benchmark(
    request: ExecuteBenchmarkRequest,
) -> ExecuteBenchmarkSuccess:
    """Execute and verify one independent benchmark confirmation."""
    repository_root = _root(request.root, "execute_benchmark")
    try:
        execution = execute_benchmark_run(
            repository_root,
            request.resolved_run,
            request.benchmark_spec,
            timeout_seconds=request.timeout_seconds,
        )
    except BenchmarkExecutionError as exc:
        raise ViperError(
            ViperFailure(
                operation="execute_benchmark",
                origin="application",
                code="verification_failed",
                message="benchmark execution failed",
            )
        ) from exc
    except (RunError, StageExecutionError) as exc:
        raise ViperError(
            ViperFailure(
                operation="execute_benchmark",
                origin="application",
                code="execution_failed",
                message="benchmark confirmation failed",
            )
        ) from exc
    except VerificationError as exc:
        raise ViperError(
            ViperFailure(
                operation="execute_benchmark",
                origin="application",
                code="verification_failed",
                message="benchmark verification failed",
            )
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
        raise ViperError(
            ViperFailure(
                operation="plan_diff",
                origin="application",
                code="invalid_document",
                message="frozen plans could not be compared",
                details={
                    "left_run_spec": request.left_run_spec.as_posix(),
                    "right_run_spec": request.right_run_spec.as_posix(),
                },
            )
        ) from exc
    return PlanDiffSuccess(
        left_run_id=result.left_run_id,
        right_run_id=result.right_run_id,
        identical=result.identical,
        changes=result.changes,
    )


def status(request: StatusRequest) -> StatusSuccess:
    """Return the latest durable state recorded by one attempt journal."""
    try:
        result = inspect_attempt_status(request.path)
    except (OSError, ValueError) as exc:
        raise _document_error("status", request.path, exc) from exc
    return StatusSuccess(
        path=result.journal,
        entry_count=result.entry_count,
        state=result.state,
        event=result.event,
        recorded_at=result.recorded_at,
        details=result.details,
        next_states=result.next_states,
        terminal=result.terminal,
    )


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
        raise ViperError(
            ViperFailure(
                operation="export_run",
                origin="application",
                code="verification_failed",
                message="run export failed",
            )
        ) from exc
    return ExportRunSuccess(result=result)


def _policy(repositories: frozenset[str]) -> VerificationPolicy:
    """Construct the verifier policy carried by one API request."""
    return VerificationPolicy(trusted_source_repositories=repositories)


def verify_run(
    request: VerifyRunRequest,
    *,
    fetcher: StorageFetcher | None = None,
) -> VerifyRunSuccess:
    """Verify one terminal run and summarize the connected evidence."""
    repository_root = _root(request.root, "verify_run")
    fetcher = _local_fetcher(repository_root, fetcher)
    try:
        resolved = _load_model(request.path, RunResult)
        assert isinstance(resolved, RunResult)
        verified = verify_run_result(
            resolved,
            policy=_policy(request.trusted_source_repositories),
            fetcher=fetcher,
        )
    except VerificationError as exc:
        raise ViperError(
            ViperFailure(
                operation="verify_run",
                origin="application",
                code="verification_failed",
                message="run verification failed",
            )
        ) from exc
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise _document_error("verify_run", request.path, exc) from exc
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
    fetcher = _local_fetcher(repository_root, fetcher)
    try:
        resolved = _load_model(request.path, RunResult)
        assert isinstance(resolved, RunResult)
        verified = verify_run_result(
            resolved,
            policy=_policy(request.trusted_source_repositories),
            fetcher=fetcher,
        )
    except VerificationError as exc:
        raise ViperError(
            ViperFailure(
                operation="lineage",
                origin="application",
                code="verification_failed",
                message="run verification failed before lineage construction",
            )
        ) from exc
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise _document_error("lineage", request.path, exc) from exc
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
    try:
        left_resolved = _load_model(request.left_path, RunResult)
        right_resolved = _load_model(request.right_path, RunResult)
        assert isinstance(left_resolved, RunResult)
        assert isinstance(right_resolved, RunResult)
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
        raise ViperError(
            ViperFailure(
                operation="compare_runs",
                origin="application",
                code="verification_failed",
                message="run verification failed before comparison",
                details={
                    "left_path": request.left_path.as_posix(),
                    "right_path": request.right_path.as_posix(),
                },
            )
        ) from exc
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise ViperError(
            ViperFailure(
                operation="compare_runs",
                origin="application",
                code="invalid_document",
                message="terminal runs could not be loaded",
                details={
                    "left_path": request.left_path.as_posix(),
                    "right_path": request.right_path.as_posix(),
                },
            )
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
    """Verify one benchmark result and summarize its confirmation."""
    repository_root = _root(request.root, "verify_benchmark")
    fetcher = _local_fetcher(repository_root, fetcher)
    try:
        result = _load_model(request.path, BenchmarkResult)
        assert isinstance(result, BenchmarkResult)
        verified = verify_benchmark_result(
            result,
            policy=_policy(request.trusted_source_repositories),
            fetcher=fetcher,
        )
    except VerificationError as exc:
        raise ViperError(
            ViperFailure(
                operation="verify_benchmark",
                origin="application",
                code="verification_failed",
                message="benchmark verification failed",
            )
        ) from exc
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise _document_error("verify_benchmark", request.path, exc) from exc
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
    fetcher = _local_fetcher(repository_root, fetcher)
    try:
        pointer = _load_model(request.path, ArtifactPointer)
        assert isinstance(pointer, ArtifactPointer)
        artifact = verify_promoted_artifact(
            pointer,
            policy=_policy(request.trusted_source_repositories),
            fetcher=fetcher,
        )
    except VerificationError as exc:
        raise ViperError(
            ViperFailure(
                operation="verify_pointer",
                origin="application",
                code="verification_failed",
                message="artifact verification failed",
            )
        ) from exc
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise _document_error("verify_pointer", request.path, exc) from exc
    return VerifyPointerSuccess(file_count=len(artifact.files))


def get_schema(request: SchemaRequest) -> SchemaSuccess:
    """Return JSON Schema for one explicitly registered public type."""
    model = SCHEMA_REGISTRY.get(request.name)
    if model is None:
        raise ViperError(
            ViperFailure(
                operation="get_schema",
                origin="application",
                code="invalid_request",
                message="schema name is not registered",
                details={"name": request.name},
            )
        )
    return SchemaSuccess(
        name=request.name,
        json_schema=TypeAdapter(model).json_schema(),
    )


def env_doctor(request: EnvDoctorRequest) -> EnvDoctorSuccess:
    """Diagnose the active Python environment without starting a run."""
    del request
    diagnosis = diagnose_python_env()
    if not diagnosis.healthy:
        raise ViperError(
            ViperFailure(
                operation="env_doctor",
                origin="application",
                code="execution_failed",
                message="active Python environment violates strict requirements",
                details={"diagnosis": diagnosis.model_dump(mode="json")},
            )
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
        raise ViperError(
            ViperFailure(
                operation="init_workspace",
                origin="application",
                code=code,
                message=str(exc),
                details={"path": request.path.as_posix()},
            )
        ) from exc
    return InitWorkspaceSuccess(
        repository_root=request.path.resolve(),
        files=files,
    )


RequestType = type[APIModel]
Handler = Callable[[Any], SuccessModel]


def restore_artifacts(request: RestoreRequest) -> RestoreSuccess:
    """Restore selected artifacts through the shared execution engine."""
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
        raise ViperError(
            ViperFailure(
                operation="restore",
                origin="application",
                code="verification_failed",
                message=f"artifact restore failed {exc}",
            )
        ) from exc
    except (OSError, ValueError, yaml.YAMLError) as exc:
        path = selected.path if isinstance(selected, LocalRunPath) else repository_root
        raise _document_error("restore", path, exc) from exc
    return RestoreSuccess(result=result)


def run_many(request: RunManyRequest) -> RunManySuccess:
    """Execute several frozen plans through the shared batch scheduler."""
    repository_root = _root(request.root, "run_many")
    try:
        result = execute_many(
            repository_root,
            request.run_specs,
            max_concurrency=request.max_concurrency,
            timeout_seconds=request.timeout_seconds,
            stop_on_failure=request.stop_on_failure,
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
    selected = path if path.is_absolute() else repository_root / path
    selected = selected.resolve(strict=True)
    try:
        relative = selected.relative_to(repository_root).as_posix()
    except ValueError as error:
        raise ValueError("catalog run path is outside the workspace root") from error
    raw = selected.read_bytes()
    resolved = RunResult.model_validate(parse_yaml_bytes(raw))
    verified = verify_run_result(
        resolved,
        policy=_policy(repositories),
        fetcher=fetcher,
    )
    store = LocalArtifactStore(repository_root)
    reference = RunResultRef(
        sha256=hashlib.sha256(raw).hexdigest(),
        bytes=len(raw),
        stored_at=LocalFileRef(
            workspace=store.repository_root,
            commit=content_revision({relative: raw}),
            path=relative,
        ),
    )
    return CatalogRunSource(
        reference=reference,
        verified=verified,
        reuse_candidates=catalog_reuse_candidates(reference, verified),
    )


def catalog_refresh(
    request: CatalogRefreshRequest,
    *,
    fetcher: StorageFetcher | None = None,
) -> CatalogRefreshSuccess:
    """Verify selected terminal runs and atomically rebuild the local catalog."""
    repository_root = _root(request.root, "catalog_refresh")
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
        result = catalog(root=repository_root).refresh(runs=sources)
    except VerificationError as error:
        raise ViperError(
            ViperFailure(
                operation="catalog_refresh",
                origin="application",
                code="verification_failed",
                message="catalog source verification failed",
            )
        ) from error
    except (OSError, ValueError, yaml.YAMLError, sqlite3.Error) as error:
        raise ViperError(
            ViperFailure(
                operation="catalog_refresh",
                origin="application",
                code="invalid_document",
                message="catalog refresh failed",
            )
        ) from error
    return CatalogRefreshSuccess(result=result)


def search_runs(request: SearchRunsRequest) -> SearchRunsSuccess:
    """Return one exact page from the selected workspace's run catalog."""
    repository_root = _root(request.root, "search_runs")
    return SearchRunsSuccess(page=catalog(root=repository_root).runs(request.query))


def search_artifacts(request: SearchArtifactsRequest) -> SearchArtifactsSuccess:
    """Return one exact page from the selected workspace's artifact catalog."""
    repository_root = _root(request.root, "search_artifacts")
    return SearchArtifactsSuccess(
        page=catalog(root=repository_root).artifacts(request.query)
    )


def search_measurements(
    request: SearchMeasurementsRequest,
) -> SearchMeasurementsSuccess:
    """Return one exact page from the selected workspace's measurement catalog."""
    repository_root = _root(request.root, "search_measurements")
    return SearchMeasurementsSuccess(
        page=catalog(root=repository_root).measurements(request.query)
    )


def search_benchmarks(
    request: SearchBenchmarksRequest,
) -> SearchBenchmarksSuccess:
    """Return one exact page from the selected workspace's benchmark catalog."""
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
    """Parse and encode a saved run's current journal without stage execution."""
    root = _root(request.root, "publish_run_journal")
    result = publish_saved_journal(
        root,
        request.resolved_run,
        trusted_source_repositories=request.trusted_source_repositories,
    )
    return PublishRunJournalSuccess(result=result)


def search_primitives(request: KnowledgeSearchRequest) -> KnowledgeSearchSuccess:
    """Return ontology primitives matching one exact query."""
    repository_root = _root(request.root, "search_primitives")
    query = PrimitiveQuery.model_validate(request.query)
    page = catalog(root=repository_root).knowledge.primitives(query)
    return KnowledgeSearchSuccess(operation="search_primitives", page=page)


def search_assignments(request: KnowledgeSearchRequest) -> KnowledgeSearchSuccess:
    """Return primitive assignments matching one exact query."""
    repository_root = _root(request.root, "search_assignments")
    query = AssignmentQuery.model_validate(request.query)
    page = catalog(root=repository_root).knowledge.assignments(query)
    return KnowledgeSearchSuccess(operation="search_assignments", page=page)


def search_modulations(request: KnowledgeSearchRequest) -> KnowledgeSearchSuccess:
    """Return controlled modulations matching one exact query."""
    repository_root = _root(request.root, "search_modulations")
    query = ModulationQuery.model_validate(request.query)
    page = catalog(root=repository_root).knowledge.modulations(query)
    return KnowledgeSearchSuccess(operation="search_modulations", page=page)


def search_effects(request: KnowledgeSearchRequest) -> KnowledgeSearchSuccess:
    """Return effect estimates matching one exact query."""
    repository_root = _root(request.root, "search_effects")
    query = EffectQuery.model_validate(request.query)
    page = catalog(root=repository_root).knowledge.effects(query)
    return KnowledgeSearchSuccess(operation="search_effects", page=page)


def search_impacts(request: KnowledgeSearchRequest) -> KnowledgeSearchSuccess:
    """Return impact assessments matching one exact query."""
    repository_root = _root(request.root, "search_impacts")
    query = ImpactQuery.model_validate(request.query)
    page = catalog(root=repository_root).knowledge.impacts(query)
    return KnowledgeSearchSuccess(operation="search_impacts", page=page)


def search_diagnostics(request: KnowledgeSearchRequest) -> KnowledgeSearchSuccess:
    """Return diagnostic signatures matching one exact query."""
    repository_root = _root(request.root, "search_diagnostics")
    query = DiagnosticQuery.model_validate(request.query)
    page = catalog(root=repository_root).knowledge.diagnostics(query)
    return KnowledgeSearchSuccess(operation="search_diagnostics", page=page)


def search_assertions(request: KnowledgeSearchRequest) -> KnowledgeSearchSuccess:
    """Return journal assertions matching one exact query."""
    repository_root = _root(request.root, "search_assertions")
    query = AssertionQuery.model_validate(request.query)
    page = catalog(root=repository_root).knowledge.assertions(query)
    return KnowledgeSearchSuccess(operation="search_assertions", page=page)


def search_retrieval_judgments(
    request: KnowledgeSearchRequest,
) -> KnowledgeSearchSuccess:
    """Return retrieval judgments matching one exact query."""
    repository_root = _root(request.root, "search_retrieval_judgments")
    query = RetrievalJudgmentQuery.model_validate(request.query)
    page = catalog(root=repository_root).knowledge.retrieval_judgments(query)
    return KnowledgeSearchSuccess(
        operation="search_retrieval_judgments",
        page=page,
    )


def search_similar(request: KnowledgeSearchRequest) -> KnowledgeSearchSuccess:
    """Rank vectors inside one exact view."""
    repository_root = _root(request.root, "search_similar")
    query = SimilarityQuery.model_validate(request.query)
    page = catalog(root=repository_root).knowledge.similar(query)
    return KnowledgeSearchSuccess(operation="search_similar", page=page)


def _publish_knowledge(
    operation: OperationName,
    request: PublishKnowledgeRequest,
) -> PublishKnowledgeSuccess:
    """Route one typed envelope through its matching store method."""
    repository_root = _root(request.root, operation)
    store = open_knowledge(root=repository_root)
    value = request.record.value
    if operation == "publish_ontology" and isinstance(value, OntologySpec):
        result = store.publish_ontology(value)
    elif operation == "publish_assignment" and isinstance(
        value,
        (
            DeclaredPrimitiveAssignment,
            InferredPrimitiveAssignment,
            ReviewedPrimitiveAssignment,
        ),
    ):
        result = store.publish_assignment(value)
    elif operation == "publish_modulation" and isinstance(value, Modulation):
        result = store.publish_modulation(value)
    elif operation == "publish_effect" and isinstance(value, EffectEstimate):
        result = store.publish_effect(value)
    elif operation == "publish_impact_policy" and isinstance(value, ImpactPolicy):
        if request.published_at is None:
            raise ValueError("impact policy publication requires published_at")
        result = store.publish_impact_policy(value, published_at=request.published_at)
    elif operation == "publish_impact" and isinstance(value, ImpactAssessment):
        result = store.publish_impact(value)
    elif operation == "publish_diagnostic" and isinstance(value, DiagnosticSignature):
        result = store.publish_signature(value)
    elif operation == "publish_assertion" and isinstance(value, JournalAssertion):
        result = store.publish_assertion(value)
    elif operation == "publish_vector" and isinstance(value, KnowledgeVector):
        result = store.publish_vector(value)
    elif operation == "publish_retrieval_judgment" and isinstance(
        value, RetrievalJudgment
    ):
        result = store.publish_retrieval_judgment(value)
    else:
        raise ValueError("knowledge record kind differs from the operation")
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


REQUEST_REGISTRY: dict[OperationName, RequestType] = {
    "validate_stage": ValidateStageRequest,
    "validate_resolved_stage": ValidateResolvedStageRequest,
    "validate_run_spec": ValidateRunSpecRequest,
    "freeze_run": FreezeRunRequest,
    "preflight": PreflightRequest,
    "execute_stage": ExecuteStageRequest,
    "run": RunRequest,
    "run_many": RunManyRequest,
    "retry": RetryRequest,
    "execute_benchmark": ExecuteBenchmarkRequest,
    "export_run": ExportRunRequest,
    "env_doctor": EnvDoctorRequest,
    "restore": RestoreRequest,
    "plan_diff": PlanDiffRequest,
    "lineage": LineageRequest,
    "status": StatusRequest,
    "compare_runs": CompareRunsRequest,
    "verify_run": VerifyRunRequest,
    "verify_benchmark": VerifyBenchmarkRequest,
    "verify_pointer": VerifyPointerRequest,
    "get_schema": SchemaRequest,
    "get_capabilities": CapabilitiesRequest,
    "init_workspace": InitWorkspaceRequest,
    "catalog_refresh": CatalogRefreshRequest,
    "search_runs": SearchRunsRequest,
    "search_artifacts": SearchArtifactsRequest,
    "search_measurements": SearchMeasurementsRequest,
    "search_benchmarks": SearchBenchmarksRequest,
    "knowledge_refresh": KnowledgeRefreshRequest,
    "publish_run_journal": PublishRunJournalRequest,
    "search_primitives": KnowledgeSearchRequest,
    "search_assignments": KnowledgeSearchRequest,
    "search_modulations": KnowledgeSearchRequest,
    "search_effects": KnowledgeSearchRequest,
    "search_impacts": KnowledgeSearchRequest,
    "search_diagnostics": KnowledgeSearchRequest,
    "search_assertions": KnowledgeSearchRequest,
    "search_retrieval_judgments": KnowledgeSearchRequest,
    "search_similar": KnowledgeSearchRequest,
    "publish_ontology": PublishKnowledgeRequest,
    "publish_assignment": PublishKnowledgeRequest,
    "publish_modulation": PublishKnowledgeRequest,
    "publish_effect": PublishKnowledgeRequest,
    "publish_impact_policy": PublishKnowledgeRequest,
    "publish_impact": PublishKnowledgeRequest,
    "publish_diagnostic": PublishKnowledgeRequest,
    "publish_assertion": PublishKnowledgeRequest,
    "publish_vector": PublishKnowledgeRequest,
    "publish_retrieval_judgment": PublishKnowledgeRequest,
}

HANDLER_REGISTRY: dict[OperationName, Handler] = {
    "validate_stage": validate_stage,
    "validate_resolved_stage": validate_resolved_stage,
    "validate_run_spec": validate_run_spec,
    "freeze_run": freeze_run,
    "preflight": preflight,
    "execute_stage": execute_stage,
    "run": run_request,
    "run_many": run_many,
    "retry": retry_request,
    "execute_benchmark": execute_benchmark,
    "export_run": export_run,
    "env_doctor": env_doctor,
    "restore": restore_artifacts,
    "plan_diff": plan_diff,
    "lineage": lineage,
    "status": status,
    "compare_runs": compare_runs,
    "verify_run": verify_run,
    "verify_benchmark": verify_benchmark,
    "verify_pointer": verify_pointer,
    "get_schema": get_schema,
    "get_capabilities": get_capabilities,
    "init_workspace": init_workspace,
    "catalog_refresh": catalog_refresh,
    "search_runs": search_runs,
    "search_artifacts": search_artifacts,
    "search_measurements": search_measurements,
    "search_benchmarks": search_benchmarks,
    "knowledge_refresh": knowledge_refresh,
    "publish_run_journal": publish_run_journal,
    "search_primitives": search_primitives,
    "search_assignments": search_assignments,
    "search_modulations": search_modulations,
    "search_effects": search_effects,
    "search_impacts": search_impacts,
    "search_diagnostics": search_diagnostics,
    "search_assertions": search_assertions,
    "search_retrieval_judgments": search_retrieval_judgments,
    "search_similar": search_similar,
    "publish_ontology": publish_ontology,
    "publish_assignment": publish_assignment,
    "publish_modulation": publish_modulation,
    "publish_effect": publish_effect,
    "publish_impact_policy": publish_impact_policy,
    "publish_impact": publish_impact,
    "publish_diagnostic": publish_diagnostic,
    "publish_assertion": publish_assertion,
    "publish_vector": publish_vector,
    "publish_retrieval_judgment": publish_retrieval_judgment,
}


def dispatch(
    operation: OperationName,
    payload: Mapping[str, Any],
) -> SuccessModel | ViperFailure:
    """Validate one raw request and return a typed success or failure."""
    request_type = REQUEST_REGISTRY[operation]
    try:
        request = request_type.model_validate(payload)
        if isinstance(request, KnowledgeSearchRequest):
            # These operations share an envelope but accept distinct query fields.
            KNOWLEDGE_QUERY_REGISTRY[operation].model_validate(request.query)
    except ValidationError as exc:
        return ViperFailure(
            operation=operation,
            origin="request",
            code="invalid_request",
            message="request failed schema validation",
            details={
                "errors": exc.errors(
                    include_url=False,
                    include_context=False,
                    include_input=False,
                )
            },
        )
    if isinstance(request, PublishKnowledgeRequest):
        expected = KNOWLEDGE_PUBLICATION_MODELS[operation]
        if not isinstance(request.record.value, expected):
            return ViperFailure(
                operation=operation,
                origin="request",
                code="invalid_request",
                message="knowledge record kind differs from the operation",
            )
        if operation == "publish_impact_policy" and request.published_at is None:
            return ViperFailure(
                operation=operation,
                origin="request",
                code="invalid_request",
                message="impact policy publication requires published_at",
            )
    try:
        return HANDLER_REGISTRY[operation](request)
    except ViperError as exc:
        return exc.failure
    except Exception:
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
        )
    )


def retry(
    run_spec: Path,
    *,
    root: Path,
    timeout_seconds: float | None = None,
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
    "validate_resolved_stage",
    "validate_run_spec",
    "validate_stage",
    "verify_benchmark",
    "verify_pointer",
    "verify_run",
]
