"""Tests for VIPER's typed Python API."""

import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast, get_type_hints

import pytest
from mcp import types
from pydantic import TypeAdapter, ValidationError

from viper import _subprocess as subprocess
from viper import api
from viper.api import (
    HANDLER_REGISTRY,
    KNOWLEDGE_PUBLICATION_MODELS,
    KNOWLEDGE_QUERY_REGISTRY,
    REQUEST_REGISTRY,
    CapabilitiesRequest,
    CatalogRefreshRequest,
    CompareRunsSuccess,
    KnowledgeRefreshRequest,
    KnowledgeSearchRequest,
    LocalRunPath,
    OperationName,
    PublishKnowledgeRequest,
    RestoreRequest,
    RunManyRequest,
    SchemaRequest,
    SearchRunsRequest,
    StatusRequest,
    SuccessModel,
    ValidateStageRequest,
    ViperError,
    ViperFailure,
    catalog_refresh,
    dispatch,
    get_capabilities,
    get_schema,
    knowledge_refresh,
    publish_ontology,
    restore_artifacts,
    result_json_bytes,
    run_many,
    search_primitives,
    search_runs,
    status,
    validate_stage,
)
from viper.artifact_values import StageArtifactRef
from viper.benchmark import RunArtifactDraft
from viper.catalog import Catalog, CatalogRefreshResult, _reference_key
from viper.cli import _compare_runs_summary, main
from viper.evidence import VerificationError
from viper.execution._stage import StageExecutionError
from viper.execution.errors import (
    BenchmarkExecutionError,
    RestoreError,
    RunError,
    RunExportError,
)
from viper.execution.results import (
    ExperimentExecutionResult,
    ExperimentRunResult,
    RunExecutionResult,
)
from viper.inspection import RunChange
from viper.journal import DurableJournal
from viper.knowledge import (
    DiagnosticComponent,
    KnowledgePage,
    KnowledgePublicationResult,
    KnowledgeRecordEnvelope,
    OntologySpec,
    PrimitivePage,
    PrimitiveSpec,
    SimilarityPage,
    diagnostic_component_sha256,
)
from viper.mcp import (
    build_server,
    call_tool,
    prompt_registry,
    read_resource,
    resource_registry,
    resource_templates,
    tool_registry,
)
from viper.references import (
    LocalFileRef,
    ResolvedBenchmarkResultRef,
    ResolvedFileRef,
    RunPlanRef,
    RunResultRef,
)
from viper.repository import InitConflict, RootError
from viper.restoration import (
    ArtifactRestoreSelector,
    RestoredArtifact,
    RestoredFile,
    RestoreResult,
)
from viper.roles import DataRole
from viper.runs import RunPlan, RunStageRef


def test_mcp_tool_schemas_match_typed_operations() -> None:
    """Build MCP tools directly from the request and handler registries."""
    first = tool_registry("read")
    second = tool_registry("read")

    assert first == second
    assert tuple(tool.name for tool in first) == tuple(
        sorted(tool.name for tool in first)
    )
    for tool in tool_registry("execute"):
        operation = cast(OperationName, tool.name)
        request = REQUEST_REGISTRY[operation]
        success = get_type_hints(HANDLER_REGISTRY[operation])["return"]
        assert isinstance(success, type) and issubclass(success, SuccessModel)
        schema = request.model_json_schema()
        roots = {"root", "repository_root", "left_root", "right_root"}
        for field in roots:
            schema.get("properties", {}).pop(field, None)
        if "required" in schema:
            schema["required"] = [
                name for name in schema["required"] if name not in roots
            ]
        if operation == "status":
            schema["oneOf"] = [
                {
                    "required": ["path"],
                    "properties": {
                        "path": {"type": "string"},
                        "run_id": {"type": "null"},
                    },
                },
                {
                    "required": ["run_id"],
                    "properties": {
                        "run_id": {"type": "string"},
                        "path": {"type": "null"},
                    },
                },
            ]
        if operation in KNOWLEDGE_QUERY_REGISTRY:
            query = KNOWLEDGE_QUERY_REGISTRY[operation].model_json_schema()
            schema.setdefault("$defs", {}).update(query.pop("$defs", {}))
            schema["properties"]["query"] = query
            if query.get("required"):
                schema.setdefault("required", []).append("query")
        if operation in KNOWLEDGE_PUBLICATION_MODELS:
            record = schema["$defs"]["KnowledgeRecordEnvelope"]["properties"]
            record["record_kind"] = {
                "type": "string",
                "const": operation.removeprefix("publish_"),
            }
            record["value"] = {
                "anyOf": [
                    {"$ref": f"#/$defs/{model.__name__}"}
                    for model in KNOWLEDGE_PUBLICATION_MODELS[operation]
                ]
            }
            if operation == "publish_impact_policy":
                schema.setdefault("required", []).append("published_at")
                schema["properties"]["published_at"] = {
                    "type": "string",
                    "format": "date-time",
                }
            else:
                schema["properties"]["published_at"] = {"type": "null", "default": None}
        assert tool.input_schema == schema
        output = TypeAdapter(cast(Any, success | ViperFailure)).json_schema()
        output["type"] = "object"
        assert tool.output_schema == output

    result = call_tool(Path.cwd(), "read", "get_capabilities")
    assert result.is_error is False
    assert result.structured_content["operation"] == "get_capabilities"
    expected = get_capabilities(CapabilitiesRequest()).model_copy(
        update={"operations": tuple(tool.name for tool in first)}
    )
    assert isinstance(result.content[0], types.TextContent)
    assert result.content[0].text.encode() == result_json_bytes(expected)


def test_compare_runs_summary_filters_noise_and_preserves_artifact_changes() -> None:
    """Summarize verified run differences without hiding artifact byte changes."""
    result = CompareRunsSuccess(
        left_run_id="01ARZ3NDEKTSV4RRFFQ69G5FAV",
        right_run_id="01BRZ3NDEKTSV4RRFFQ69G5FAV",
        identical=False,
        changes=(
            RunChange(
                path="benchmark_spec.benchmark_id",
                kind="added",
                right="cluster64_hopfield",
            ),
            RunChange(
                path="experiment_spec.experiment_id",
                kind="changed",
                left="experiment_v10",
                right="experiment_v17",
            ),
            RunChange(
                path="run_spec.stages[0].spec.path",
                kind="changed",
                left="experiments/a/runs/base/stages/build/spec.yaml",
                right="experiments/b/runs/base/stages/build/spec.yaml",
            ),
            RunChange(
                path="run_spec.stages[1].spec.path",
                kind="changed",
                left="experiments/a/runs/base/stages/train/spec.yaml",
                right="experiments/b/runs/base/stages/train/spec.yaml",
            ),
            RunChange(
                path="resolved_stages.train.application.sha256",
                kind="changed",
                left="e" * 64,
                right="f" * 64,
            ),
            RunChange(
                path="resolved_stages.train.completed_at",
                kind="changed",
                left="2026-09-21T01:00:00Z",
                right="2026-09-21T02:00:00Z",
            ),
            RunChange(
                path="stage_specs.build.config.cluster_dimensions",
                kind="changed",
                left=None,
                right=64,
            ),
            RunChange(
                path="resolved_stages.train.completion.source.stored_at.commit",
                kind="changed",
                left="a" * 40,
                right="b" * 40,
            ),
            RunChange(
                path="resolved_stages.train.artifacts.model.file.sha256",
                kind="changed",
                left="c" * 64,
                right="d" * 64,
            ),
            RunChange(
                path="measurements[0].value",
                kind="changed",
                left=0.57,
                right=0.56,
            ),
        ),
    )

    summary = _compare_runs_summary(result)

    assert summary["change_count"] == 10
    assert summary["filtered_noise_count"] == 7
    assert summary["semantic_change_count"] == 3
    assert summary["first_protocol_change"]["path"] == (
        "stage_specs.build.config.cluster_dimensions"
    )
    assert summary["first_artifact_identity_change"]["path"] == (
        "resolved_stages.train.artifacts.model.file.sha256"
    )
    assert summary["measurement_value_changes"][0]["left"] == 0.57
    assert [stage["stage_id"] for stage in summary["stages"]] == ["build", "train"]


@pytest.mark.parametrize("kind", ("run", "benchmark"))
def test_mcp_resources_are_stateless_inside_startup_root(
    tmp_path: Path, kind: str
) -> None:
    """Resolve typed catalog references and exclude unproduced source kinds."""
    index = Catalog(tmp_path)
    index.refresh()
    model = RunResultRef if kind == "run" else ResolvedBenchmarkResultRef
    reference = model(
        sha256="b" * 64,
        bytes=1,
        stored_at=LocalFileRef(
            workspace=tmp_path, commit="a" * 64, path="runs/final.yaml"
        ),
    )
    key = _reference_key(reference)
    with closing(sqlite3.connect(index.path)) as connection, connection:
        connection.execute(
            "INSERT INTO sources VALUES (?, ?, 1, NULL)",
            (key, reference.model_dump_json()),
        )
        if kind == "run":
            connection.execute("INSERT INTO runs VALUES (?, ?, ?)", (key, "{}", "{}"))
        else:
            connection.execute("INSERT INTO benchmarks VALUES (?, ?)", (key, "{}"))
        connection.execute(
            "INSERT INTO sources VALUES (?, ?, 1, NULL)", ("0" * 64, "{}")
        )
    first = resource_registry(tmp_path)
    assert first == resource_registry(tmp_path)
    assert {str(resource.uri) for resource in first} == {
        "viper://catalog/head",
        "viper://guide",
        f"viper://{kind}/{key}",
    }
    loaded = read_resource(tmp_path, f"viper://{kind}/{key}")
    assert isinstance(loaded.contents[0], types.TextResourceContents)
    assert model.model_validate_json(loaded.contents[0].text) == reference
    with pytest.raises(ValueError, match="unknown VIPER resource"):
        read_resource(tmp_path, f"viper://evidence/{'0' * 64}")
    assert resource_templates() == resource_templates()
    assert prompt_registry() == prompt_registry()
    rejected = call_tool(tmp_path, "read", "status", {"path": "../outside"})
    assert rejected.is_error
    assert rejected.structured_content["code"] == "invalid_request"
    assert "escapes the MCP startup root" in rejected.structured_content["message"]


@pytest.mark.parametrize("operation", tuple(KNOWLEDGE_QUERY_REGISTRY))
def test_knowledge_query_schemas_are_discoverable_and_enforced(
    tmp_path: Path, operation: OperationName
) -> None:
    """Expose each query's fields and reject invalid fields as request errors."""
    model = KNOWLEDGE_QUERY_REGISTRY[operation]
    schema = get_schema(SchemaRequest(name=model.__name__))
    assert schema.json_schema == model.model_json_schema()
    tool = next(item for item in tool_registry() if item.name == operation)
    assert tool.input_schema["properties"]["query"]["properties"]
    failed = call_tool(tmp_path, "read", operation, {"query": {"unexpected": 1}})
    assert failed.is_error
    assert failed.structured_content["code"] == "invalid_request"


def test_knowledge_operations_match_python_cli_and_mcp(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Route one exact knowledge query through every public surface."""
    monkeypatch.setattr("viper.api.resolve_root", lambda root, **kwargs: root.resolve())
    (tmp_path / "viper.toml").write_text("[workspace]\nschema_version = 2\n")
    subprocess.run(("git", "init", "--quiet", str(tmp_path)), check=True)
    ontology = OntologySpec(
        ontology_id="viper-core",
        version="1",
        primitives=(
            PrimitiveSpec(
                primitive_id="gated-recurrence",
                dimension="model-family",
                label="Gated recurrence",
                definition="A recurrent state transition with learned gates.",
            ),
        ),
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    wrong_kind = call_tool(
        tmp_path,
        "execute",
        "publish_assertion",
        {
            "record": KnowledgeRecordEnvelope(
                record_kind="ontology",
                value=ontology,
            ).model_dump(mode="json")
        },
    )
    assert wrong_kind.is_error
    assert wrong_kind.structured_content["code"] == "invalid_request"
    published = publish_ontology(
        PublishKnowledgeRequest(
            root=tmp_path,
            record=KnowledgeRecordEnvelope(
                record_kind="ontology",
                value=ontology,
            ),
        )
    )
    knowledge_refresh(KnowledgeRefreshRequest(root=tmp_path))
    query = {"primitive_ids": ["gated-recurrence"]}
    python_result = search_primitives(
        KnowledgeSearchRequest(root=tmp_path, query=query)
    )

    assert (
        main(
            [
                "--json",
                "knowledge",
                "search",
                "search_primitives",
                "--root",
                str(tmp_path),
                "--query",
                json.dumps(query),
            ]
        )
        == 0
    )
    cli_result = json.loads(capsys.readouterr().out)
    mcp_result = call_tool(
        tmp_path,
        "read",
        "search_primitives",
        {"query": query},
    )

    assert published.publication.record.sha256
    assert cli_result["page"] == python_result.page.model_dump(mode="json")
    assert mcp_result.structured_content["page"] == cli_result["page"]
    read_tools = {tool.name for tool in tool_registry("read")}
    execute_tools = {tool.name for tool in tool_registry("execute")}
    assert "search_primitives" in read_tools
    assert "analyze_impact" not in read_tools | execute_tools
    assert "explain_impact" not in read_tools | execute_tools
    assert "publish_ontology" not in read_tools
    assert "publish_ontology" in execute_tools


def test_api_schema_and_capability_discovery() -> None:
    """Return registered schemas and the installed operation inventory."""
    schema = get_schema(SchemaRequest(name="RunPlan"))
    capabilities = get_capabilities(CapabilitiesRequest())

    assert schema.name == "RunPlan"
    assert schema.json_schema["title"] == "RunPlan"
    assert "validate_run_spec" in capabilities.operations
    assert "preflight" in capabilities.operations
    assert "run" in capabilities.operations
    assert "execute_benchmark" in capabilities.operations
    assert "init_workspace" in capabilities.operations
    assert "plan_diff" in capabilities.operations
    assert "lineage" in capabilities.operations
    assert "status" in capabilities.operations
    assert "compare_runs" in capabilities.operations
    assert "explain_impact" not in capabilities.operations
    assert "analyze_impact" not in capabilities.operations
    assert "catalog_refresh" in capabilities.operations
    assert "search_runs" in capabilities.operations
    assert "RunPlan" in capabilities.schemas
    assert "CompareRunsRequest" in capabilities.schemas
    assert "ExecuteBenchmarkRequest" in capabilities.schemas
    assert "InitWorkspaceRequest" in capabilities.schemas
    assert "ExplainImpactRequest" not in capabilities.schemas
    assert "AnalyzeImpactRequest" not in capabilities.schemas
    assert "CatalogRefreshRequest" in capabilities.schemas
    assert "SearchRunsRequest" in capabilities.schemas
    assert capabilities.execution_backends == ("trusted_local",)


def test_validate_stage_returns_typed_success() -> None:
    """Validate a local stage through the public Python operation."""
    path = Path(__file__).parent / "data/download_stage.yaml"

    result = validate_stage(ValidateStageRequest(path=path))

    assert result.status == "ok"
    assert result.operation == "validate_stage"
    assert result.stage_kind == "download"


def test_dispatch_returns_typed_request_failure() -> None:
    """Return stable request errors before an operation is invoked."""
    result = dispatch("validate_stage", {})

    assert isinstance(result, ViperFailure)
    assert result.origin == "request"
    assert result.code == "invalid_request"


def test_result_json_is_deterministic_and_newline_terminated() -> None:
    """Encode the same result into identical compact JSON bytes."""
    result = get_capabilities(CapabilitiesRequest())

    first = result_json_bytes(result)
    second = result_json_bytes(result)

    assert first == second
    assert first.endswith(b"\n")
    assert json.loads(first)["operation"] == "get_capabilities"
    assert json.loads(first)["warnings"] == []


def test_failure_details_redact_credentials() -> None:
    """Remove secret-bearing fields before a failure reaches public JSON."""
    failure = ViperFailure(
        operation="run",
        origin="application",
        code="retrieval_failed",
        message="retrieval failed",
        details={
            "request": {
                "url": "https://example.test/data",
                "authorization": "Bearer private",
            },
            "secret_name": "DATA_TOKEN",
        },
    )

    value = json.loads(result_json_bytes(failure))

    assert value["details"]["request"]["url"] == "https://example.test/data"
    assert value["details"]["request"]["authorization"] == "<redacted>"
    assert value["details"]["secret_name"] == "<redacted>"


def test_status_returns_latest_durable_attempt_state(tmp_path: Path) -> None:
    """Expose a local attempt journal through the typed API."""
    journal_path = tmp_path / "journal.jsonl"
    journal = DurableJournal(journal_path)
    journal.append(
        "allocated",
        "attempt allocated",
        recorded_at=datetime(2026, 8, 22, tzinfo=UTC),
    )

    result = status(StatusRequest(path=journal_path))

    assert result.state == "allocated"
    assert result.next_states == ("preflighting", "terminal")


def test_restore_result_matches_python_api_and_cli(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Route typed and command restore requests through one execution result."""
    (tmp_path / "viper.toml").write_text(
        "[workspace]\nschema_version = 2\n",
        encoding="utf-8",
    )
    selector = ArtifactRestoreSelector(stage_id="train", artifact_name="model")
    expected = RestoreResult(
        run=RunResultRef(
            sha256="a" * 64,
            bytes=12,
            stored_at=LocalFileRef(
                workspace=Path("/workspace"),
                commit="b" * 64,
                path="runs/example/resolved.yaml",
            ),
        ),
        artifacts=(
            RestoredArtifact(
                selector=selector,
                files=(
                    RestoredFile(
                        path=tmp_path / "model.bin",
                        status="restored",
                    ),
                ),
            ),
        ),
    )
    subprocess.run(("git", "init", "--quiet", str(tmp_path)), check=True)
    calls = []

    def fake_restore(
        repository_root: Path,
        run_reference: Path,
        *,
        artifacts: tuple[ArtifactRestoreSelector, ...],
        output: Path | None,
    ) -> RestoreResult:
        """Record the normalized public arguments and return one result."""
        calls.append((repository_root, run_reference, artifacts, output))
        return expected

    monkeypatch.setattr("viper.api.restore_run_artifacts", fake_restore)
    monkeypatch.setattr("viper.api.resolve_root", lambda root, **kwargs: root.resolve())
    request = RestoreRequest(
        run_reference=LocalRunPath(path=Path("runs/example/resolved.yaml")),
        repository_root=tmp_path,
        artifacts=(selector,),
        output=Path("model.bin"),
    )

    direct = restore_artifacts(request)
    status = main(
        [
            "--json",
            "restore",
            "runs/example/resolved.yaml",
            "--root",
            str(tmp_path),
            "--artifacts",
            "train.model",
            "--output",
            "model.bin",
        ]
    )
    output = capsys.readouterr().out

    assert status == 0
    assert json.loads(output) == json.loads(result_json_bytes(direct))
    assert calls == [
        (
            tmp_path,
            Path("runs/example/resolved.yaml"),
            (selector,),
            Path("model.bin"),
        ),
        (
            tmp_path,
            Path("runs/example/resolved.yaml"),
            (selector,),
            Path("model.bin"),
        ),
    ]
    local = expected.run.model_copy(
        update={
            "stored_at": expected.run.stored_at.model_copy(
                update={"workspace": tmp_path}
            )
        }
    )
    mcp = call_tool(
        tmp_path,
        "execute",
        "restore",
        {
            "run_reference": local.model_dump(mode="json"),
            "output": "model.bin",
        },
    )
    assert not mcp.is_error
    assert calls[-1][1] == local
    assert calls[-1][3] == tmp_path / "model.bin"
    previous = len(calls)
    foreign = call_tool(
        tmp_path,
        "execute",
        "restore",
        {
            "run_reference": expected.run.model_dump(mode="json"),
        },
    )
    assert foreign.is_error
    assert foreign.structured_content["origin"] == "request"
    assert len(calls) == previous


def test_run_many_result_matches_python_api_and_cli(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Route typed and command batch requests through one execution result."""
    (tmp_path / "viper.toml").write_text(
        "[workspace]\nschema_version = 2\n",
        encoding="utf-8",
    )
    run_spec = Path("experiments/example/runs/baseline/run/spec.yaml")
    expected = ExperimentExecutionResult(
        runs=(
            ExperimentRunResult(
                variant_id="baseline",
                replicate_id="replicate_01",
                run_id="01ARZ3NDEKTSV4RRFFQ69G5FAV",
                run_spec_path=run_spec,
                status="skipped",
                skip_reason="not started",
            ),
        )
    )
    calls = []

    def fake_run_many(
        repository_root: Path,
        run_specs: tuple[Path, ...],
        *,
        max_concurrency: int,
        timeout_seconds: float | None,
        stop_on_failure: bool,
        trusted_source_repositories: frozenset[str],
    ) -> ExperimentExecutionResult:
        """Record normalized batch arguments and return one result."""
        assert trusted_source_repositories == frozenset()
        calls.append(
            (
                repository_root,
                run_specs,
                max_concurrency,
                timeout_seconds,
                stop_on_failure,
            )
        )
        return expected

    monkeypatch.setattr("viper.api.execute_many", fake_run_many)
    monkeypatch.setattr("viper.api.resolve_root", lambda root, **kwargs: root.resolve())
    request = RunManyRequest(
        run_specs=(run_spec,),
        root=tmp_path,
        max_concurrency=2,
        timeout_seconds=5.0,
        stop_on_failure=True,
    )

    direct = run_many(request)
    status = main(
        [
            "--json",
            "run-many",
            str(run_spec),
            "--root",
            str(tmp_path),
            "--max-concurrency",
            "2",
            "--timeout-seconds",
            "5",
            "--stop-on-failure",
        ]
    )
    output = capsys.readouterr().out

    assert status == 0
    assert direct.result == expected
    assert json.loads(output) == json.loads(result_json_bytes(direct))
    assert calls == [
        (tmp_path, (run_spec,), 2, 5.0, True),
        (tmp_path, (run_spec,), 2, 5.0, True),
    ]


def test_catalog_result_matches_python_api_and_cli(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Route catalog refresh and search through the same typed operations."""
    (tmp_path / "viper.toml").write_text(
        "[workspace]\nschema_version = 2\n",
        encoding="utf-8",
    )
    run_path = Path("runs/example/resolved.yaml")
    expected = CatalogRefreshResult(
        database=tmp_path / ".viper/catalog.sqlite3",
        sha256="a" * 64,
        accepted=1,
        rejected=0,
    )
    calls: list[tuple[Path, ...]] = []

    class FakeCatalog:
        """Record refresh inputs and return the fixed catalog result."""

        def refresh(
            self,
            *,
            runs: tuple[object, ...],
            benchmarks: tuple[object, ...],
            knowledge_fetcher: object = None,
        ) -> CatalogRefreshResult:
            """Return the fixed result after recording one source tuple."""
            assert benchmarks == ()
            assert knowledge_fetcher is None
            calls.append(tuple(Path(str(item)) for item in runs))
            return expected

    monkeypatch.setattr("viper.api.resolve_root", lambda root, **kwargs: root.resolve())
    monkeypatch.setattr("viper.api._local_fetcher", lambda root, fetcher: object())
    monkeypatch.setattr(
        "viper.api._catalog_run_source",
        lambda root, path, repositories, fetcher: path,
    )
    monkeypatch.setattr("viper.api.catalog", lambda root: FakeCatalog())
    request = CatalogRefreshRequest(
        root=tmp_path,
        run_paths=(run_path,),
        trusted_source_repositories=frozenset({"https://example.test/source"}),
    )

    direct = catalog_refresh(request)
    status_code = main(
        [
            "--json",
            "catalog-refresh",
            str(run_path),
            "--root",
            str(tmp_path),
            "--trust-source",
            "https://example.test/source",
        ]
    )
    output = capsys.readouterr().out

    assert status_code == 0
    assert json.loads(output) == json.loads(result_json_bytes(direct))
    assert calls == [(run_path,), (run_path,)]

    monkeypatch.setattr("viper.api.catalog", lambda root: Catalog(root))
    actual_catalog = Catalog(tmp_path)
    actual_catalog.refresh()
    search = search_runs(SearchRunsRequest(root=tmp_path))
    status_code = main(
        ["--json", "search-runs", "--root", str(tmp_path), "--query", "{}"]
    )
    output = capsys.readouterr().out
    assert status_code == 0
    assert json.loads(output) == json.loads(result_json_bytes(search))


@pytest.mark.parametrize(
    "operation",
    ("search_runs", "search_artifacts", "search_measurements", "search_benchmarks"),
)
def test_configuration_only_workspace_queries_match_all_surfaces(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], operation: OperationName
) -> None:
    """Query the local catalog without a checkout or any cloud request."""
    (tmp_path / "viper.toml").write_text("[workspace]\nschema_version = 2\n")
    Catalog(tmp_path).refresh()
    request = REQUEST_REGISTRY[operation].model_validate({"root": tmp_path})
    direct = HANDLER_REGISTRY[operation](request)
    expected = json.loads(result_json_bytes(direct))
    assert main(["--json", operation.replace("_", "-"), "--root", str(tmp_path)]) == 0
    assert json.loads(capsys.readouterr().out) == expected
    assert build_server(tmp_path, "read")
    response = call_tool(tmp_path, "read", operation, {})
    assert not response.is_error, response.structured_content
    assert response.structured_content == expected
    rejected = call_tool(tmp_path, "execute", "run", {"path": "missing.yaml"})
    assert rejected.is_error
    assert not (tmp_path / ".git").exists()


@pytest.mark.parametrize("access", ("read", "execute"))
def test_mcp_advertises_installed_distribution_version(
    tmp_path: Path, access: str
) -> None:
    """Advertise the installed package version in either startup mode."""
    (tmp_path / "viper.toml").write_text("[workspace]\nschema_version = 2\n")
    subprocess.run(("git", "init", "--quiet", str(tmp_path)), check=True)
    server = build_server(tmp_path, cast(Any, access))
    assert server.version == version("viper-provenance")


def test_stage_api_matches_cli_and_mcp(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Route a stage path through one typed complete-run execution owner."""
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "viper.toml").write_text("[workspace]\nschema_version = 2\n")
    subprocess.run(("git", "init", "--quiet", str(root)), check=True)
    stage = root / "stage.yaml"
    stage.write_text("frozen stage")
    reference = RunResultRef(
        sha256="a" * 64,
        bytes=1,
        stored_at=LocalFileRef(workspace=root, commit="b" * 64, path="resolved.yaml"),
    )
    result = SimpleNamespace(
        run_id="01ARZ3NDEKTSV4RRFFQ69G5FAV",
        record=SimpleNamespace(successful_attempt_id=1),
        path=root / "resolved.yaml",
        journal_path=root / "journal.jsonl",
        reference=reference,
        publication_path=None,
    )
    calls = []

    def execute(path: Path, **kwargs: Any) -> Any:
        """Capture the stage selector and return verified run identity."""
        calls.append((path, kwargs))
        return result

    monkeypatch.setattr(api, "execute_stage_run", execute)
    monkeypatch.chdir(tmp_path)
    python_result = api.execute_stage(api.ExecuteStageRequest(stage_spec=stage))
    assert main(["--json", "stage", str(stage)]) == 0
    cli_result = json.loads(capsys.readouterr().out)
    mcp_result = call_tool(
        root, "execute", "execute_stage", {"stage_spec": "stage.yaml"}
    )
    assert not mcp_result.is_error
    assert python_result.model_dump(mode="json") == cli_result
    assert mcp_result.structured_content == cli_result
    assert len(calls) == 3
    assert all(
        path == stage and kwargs["repository_root"] == root for path, kwargs in calls
    )
    assert "execute_stage" not in {tool.name for tool in tool_registry("read")}
    for field in ("bindings", "output"):
        assert field not in api.ExecuteStageRequest.model_fields
        rejected = call_tool(
            root, "execute", "execute_stage", {"stage_spec": "stage.yaml", field: {}}
        )
        assert rejected.is_error
    assert len(calls) == 3


def test_stage_authoring_api_cli_mcp_parity(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Select simple paths and names through the shared authoring adapter."""
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "viper.toml").write_text("[workspace]\nschema_version = 2\n")
    subprocess.run(("git", "init", "--quiet", str(root)), check=True)
    stage_path = root / "stage.yaml"
    producer_path = root / "resolved.yaml"
    for path in (stage_path, producer_path):
        path.write_text("fixture")
    producer = RunResultRef(
        sha256="a" * 64,
        bytes=7,
        stored_at=LocalFileRef(workspace=root, commit="b" * 64, path="resolved.yaml"),
    )
    plan_ref = RunPlanRef(
        sha256="c" * 64,
        bytes=7,
        stored_at=LocalFileRef(
            workspace=root, commit="d" * 64, path="frozen/spec.yaml"
        ),
    )
    calls = []

    def select(
        path: Path, stage_id: str | None, artifact_name: str | None, **kwargs: Any
    ) -> RunArtifactDraft:
        """Observe producer selection without loading scientific code."""
        calls.append((path, stage_id, artifact_name, kwargs))
        return RunArtifactDraft(
            run=producer,
            artifact=StageArtifactRef(
                stage_id=stage_id or "train", artifact_name=artifact_name or "model"
            ),
            path="inputs/model.bin",
            data_role=DataRole.TRAIN,
        )

    freezes = []

    def freeze(path: Path, **kwargs: Any) -> Any:
        """Observe the existing authoring call; do not allocate an attempt."""
        freezes.append((path, kwargs))
        return SimpleNamespace(
            run=SimpleNamespace(run_id="01ARZ3NDEKTSV4RRFFQ69G5FAV"),
            stage_path=root / "frozen/stages/eval/spec.yaml",
            reference=plan_ref,
            publication_path=None,
        )

    monkeypatch.setattr(api, "run_artifact", select)
    monkeypatch.setattr(api, "freeze_saved_stage", freeze)
    monkeypatch.chdir(tmp_path)
    payload: dict[str, Any] = {
        "stage_spec": str(stage_path),
        "output": "predictions",
        "inputs": [
            {"name": "model", "run_path": str(producer_path)},
            {
                "name": "prior",
                "run_path": str(producer_path),
                "stage_id": "train",
                "artifact_name": "model",
            },
        ],
        "trusted_source_repositories": ["https://example.test/source"],
    }
    result = dispatch("freeze_stage_plan", payload)
    assert isinstance(result, api.FreezeStagePlanSuccess)
    assert (
        main(
            [
                "--json",
                "freeze-stage-plan",
                str(stage_path),
                "--input",
                "model",
                str(producer_path),
                "--input",
                "prior",
                str(producer_path),
                "train",
                "model",
                "--output",
                "predictions",
                "--trust-source",
                "https://example.test/source",
            ]
        )
        == 0
    )
    cli_result = json.loads(capsys.readouterr().out)
    mcp_result = call_tool(
        root,
        "execute",
        "freeze_stage_plan",
        {
            **payload,
            "stage_spec": "stage.yaml",
            "inputs": [
                {**item, "run_path": "resolved.yaml"} for item in payload["inputs"]
            ],
        },
    )
    assert not mcp_result.is_error
    assert cli_result == json.loads(result_json_bytes(result))
    assert mcp_result.structured_content == cli_result
    assert len(freezes) == 3
    assert all(item == freezes[0] for item in freezes)
    assert freezes[0][0] == stage_path
    assert freezes[0][1]["output"] == "predictions"
    assert [item.name for item in freezes[0][1]["inputs"]] == ["model", "prior"]
    assert calls[:2] == calls[2:4] == calls[4:]
    assert calls[0][1:3] == (None, None)
    assert calls[1][1:3] == ("train", "model")
    assert calls[0][3]["trusted_source_repositories"] == frozenset(
        {"https://example.test/source"}
    )

    assert "freeze_stage_plan" not in {tool.name for tool in tool_registry("read")}
    outside = tmp_path / "outside.yaml"
    outside.write_text("fixture")
    linked = root / "linked.yaml"
    linked.symlink_to(outside)
    for invalid in (str(outside), "../outside.yaml", "linked.yaml"):
        rejected = call_tool(
            root,
            "execute",
            "freeze_stage_plan",
            {
                "stage_spec": "stage.yaml",
                "inputs": [{"name": "model", "run_path": invalid}],
            },
        )
        assert rejected.is_error
        assert rejected.structured_content["origin"] == "request"
    for invalid_inputs in (
        [{"name": "model", "run_path": "resolved.yaml", "stage_id": "train"}],
        [{"name": "model", "run_path": "resolved.yaml"}] * 2,
    ):
        rejected = call_tool(
            root,
            "execute",
            "freeze_stage_plan",
            {
                "stage_spec": "stage.yaml",
                "inputs": invalid_inputs,
            },
        )
        assert rejected.is_error
        assert rejected.structured_content["origin"] == "request"
    assert len(freezes) == 3
    assert (
        main(["--json", "freeze-stage-plan", str(stage_path), "--input", "model"]) == 1
    )
    assert json.loads(capsys.readouterr().out)["origin"] == "cli"


@pytest.mark.parametrize("operation,attempt_id", (("run", 1), ("retry", 2)))
@pytest.mark.parametrize("delete_plan", (False, True))
def test_run_api_uses_verified_execution_identity(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    operation: OperationName,
    attempt_id: int,
    delete_plan: bool,
) -> None:
    """Return the executor's run ID even if the caller's plan changes or vanishes."""
    plan = tmp_path / "spec.yaml"
    plan.write_text("original input")
    run_id = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
    reference = RunResultRef(
        sha256="a" * 64,
        bytes=1,
        stored_at=LocalFileRef(
            workspace=tmp_path, commit="b" * 64, path="resolved.yaml"
        ),
    )
    result = SimpleNamespace(
        run_id=run_id,
        record=SimpleNamespace(successful_attempt_id=attempt_id),
        path=tmp_path / "resolved.yaml",
        journal_path=tmp_path / "journal.jsonl",
        reference=reference,
        publication_path=None,
    )

    def execute(
        root: Path,
        path: Path,
        *,
        timeout_seconds: float | None,
        retry: bool,
        trusted_source_repositories: frozenset[str],
    ) -> Any:
        """Simulate the execution owner's verified nonserialized handoff."""
        assert (root, path, timeout_seconds, retry) == (
            tmp_path,
            plan,
            4.0,
            operation == "retry",
        )
        assert trusted_source_repositories == frozenset()
        if delete_plan:
            plan.unlink()
        else:
            plan.write_text("run_id: 00000000000000000000000000")
        return result

    monkeypatch.setattr(api, "resolve_root", lambda root, **kwargs: root.resolve())
    monkeypatch.setattr(api, "execute_run", execute)
    request = REQUEST_REGISTRY[operation].model_validate(
        {"root": tmp_path, "run_spec": plan, "timeout_seconds": 4.0}
    )
    success = HANDLER_REGISTRY[operation](request)
    expected = {
        "status": "ok",
        "operation": operation,
        "warnings": [],
        "run_id": run_id,
        "attempt_id": attempt_id,
        "resolved_run": str(result.path),
        "journal": str(result.journal_path),
        "reference": reference.model_dump(mode="json"),
        "publication_path": None,
    }
    if operation == "run":
        expected["resolved_attempt"] = str(
            tmp_path / "attempts" / str(attempt_id) / "resolved.yaml"
        )
    assert json.loads(result_json_bytes(success)) == expected
    assert "run_id" not in RunExecutionResult.model_json_schema()["properties"]


@pytest.mark.parametrize("operation", ("run", "retry"))
@pytest.mark.parametrize(
    "error,code,suffix",
    (
        (RunError("private"), "execution_failed", "failed"),
        (StageExecutionError("private"), "execution_failed", "failed"),
        (VerificationError("private"), "verification_failed", "verification failed"),
        (FileNotFoundError("private"), "not_found", "document path does not exist"),
        (OSError("private"), "io_failed", "document could not be read"),
        (PermissionError("private"), "io_failed", "document could not be read"),
        (TimeoutError("private"), "io_failed", "document could not be read"),
        (
            ValueError("private"),
            "invalid_document",
            "document failed schema validation",
        ),
    ),
)
def test_run_api_preserves_failure_envelopes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    operation: OperationName,
    error: Exception,
    code: api.ErrorCode,
    suffix: str,
) -> None:
    """Preserve expected error code, details, origin and Python exception chaining."""
    path = tmp_path / "spec.yaml"

    def execute(*args: Any, **kwargs: Any) -> Any:
        """Raise the selected execution failure."""
        raise error

    monkeypatch.setattr(api, "resolve_root", lambda root, **kwargs: root.resolve())
    monkeypatch.setattr(api, "execute_run", execute)
    payload = {"root": tmp_path, "run_spec": path}
    request = REQUEST_REGISTRY[operation].model_validate(payload)
    is_document = suffix.startswith("document")
    expected = ViperFailure(
        operation=operation,
        origin="application",
        code=code,
        message=suffix if is_document else f"{operation} {suffix}",
        details={"path": path.as_posix()} if is_document else {},
    )
    with pytest.raises(ViperError) as raised:
        HANDLER_REGISTRY[operation](request)
    assert raised.value.__cause__ is error
    assert raised.value.failure == expected
    assert dispatch(operation, payload) == expected


@pytest.mark.parametrize("operation", ("run", "retry", "execute_benchmark"))
@pytest.mark.parametrize("attempt_status", ("failed", "cancelled", "preempted"))
def test_api_failed_run_retains_durable_recovery_handles(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    operation: OperationName,
    attempt_status: str,
) -> None:
    """Expose the failed attempt's actual paths and reference through dispatch."""
    journal = tmp_path / "journal.jsonl"
    DurableJournal(journal).append(
        "allocated", "allocated", recorded_at=datetime.now(UTC)
    )
    reference = RunResultRef(
        sha256="a" * 64,
        bytes=1,
        stored_at=LocalFileRef(
            workspace=tmp_path, commit="b" * 64, path="resolved.yaml"
        ),
    )
    attempt = SimpleNamespace(
        attempt_id=2,
        status=attempt_status,
        failure=SimpleNamespace(code="execution_failed", stage_id="train"),
    )
    result = RunExecutionResult.model_construct(
        latest_attempt=attempt,
        path=tmp_path / "resolved.yaml",
        journal_path=journal,
        reference=reference,
        publication_path=None,
    )

    result._run_id = "01ARZ3NDEKTSV4RRFFQ69G5FAV"

    def fail(*args: Any, **kwargs: Any) -> Any:
        """Retain the failed run emitted by the executor."""
        raise RunError("private error", result=result)

    monkeypatch.setattr(api, "resolve_root", lambda root, **kwargs: root.resolve())
    monkeypatch.setattr(api, "execute_run", fail)
    monkeypatch.setattr(api, "execute_benchmark_run", fail)
    payload = (
        {
            "resolved_run": tmp_path / "resolved.yaml",
        }
        if operation == "execute_benchmark"
        else {"run_spec": tmp_path / "spec.yaml"}
    )
    failed = dispatch(operation, {"root": tmp_path, **payload})
    assert isinstance(failed, ViperFailure)
    assert failed.details["journal"] == str(journal)
    assert failed.details["attempt_id"] == 2
    assert failed.details["run_id"] == result.run_id
    assert failed.details["attempt_status"] == attempt_status
    assert failed.code == (
        "cancelled" if attempt_status == "cancelled" else "execution_failed"
    )
    assert failed.details["reference"] == reference.model_dump(mode="json")
    assert failed.details["stage_id"] == "train"
    observed = dispatch("status", {"path": failed.details["journal"]})
    assert isinstance(observed, api.StatusSuccess)
    assert observed.state == "allocated"


def test_python_entrypoint_parses_checked_stage_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reject a verified download application even if its local file disappears."""
    plan = tmp_path / "spec.yaml"
    plan.write_text("{}")
    stage = tmp_path / "stage.yaml"
    raw = (Path(__file__).parent / "data/download_stage.yaml").read_bytes()
    stage.write_bytes(raw)
    frozen = RunPlan.model_construct(
        stages=(
            RunStageRef(
                stage_id="download",
                spec=stage.name,
                sha256=hashlib.sha256(raw).hexdigest(),
                bytes=len(raw),
            ),
        )
    )
    monkeypatch.setattr(api, "resolve_root", lambda root, **kwargs: root.resolve())
    monkeypatch.setattr(RunPlan, "model_validate", lambda value: frozen)
    read = Path.read_bytes

    def remove_after_read(path: Path) -> bytes:
        """Delete the selected stage immediately after the first successful read."""
        value = read(path)
        if path == stage:
            path.unlink()
        return value

    monkeypatch.setattr(Path, "read_bytes", remove_after_read)
    with pytest.raises(api.PythonRunError, match="selected stage is not parameterized"):
        api.run(
            lambda context: None,
            argv=["--run", str(plan), "--stage", "download", "--root", str(tmp_path)],
        )


@pytest.mark.parametrize(
    "operation,method,model,page",
    (
        ("search_primitives", "primitives", "PrimitiveQuery", PrimitivePage(items=())),
        (
            "search_assignments",
            "assignments",
            "AssignmentQuery",
            KnowledgePage(items=()),
        ),
        (
            "search_modulations",
            "modulations",
            "ModulationQuery",
            KnowledgePage(items=()),
        ),
        ("search_effects", "effects", "EffectQuery", KnowledgePage(items=())),
        ("search_impacts", "impacts", "ImpactQuery", KnowledgePage(items=())),
        (
            "search_diagnostics",
            "diagnostics",
            "DiagnosticQuery",
            KnowledgePage(items=()),
        ),
        ("search_assertions", "assertions", "AssertionQuery", KnowledgePage(items=())),
        (
            "search_retrieval_judgments",
            "retrieval_judgments",
            "RetrievalJudgmentQuery",
            KnowledgePage(items=()),
        ),
        ("search_similar", "similar", "SimilarityQuery", SimilarityPage(items=())),
    ),
)
def test_each_knowledge_query_routes_through_all_surfaces(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    operation: OperationName,
    method: str,
    model: str,
    page: PrimitivePage | KnowledgePage | SimilarityPage,
) -> None:
    """Route every independently specified method and typed query."""
    (tmp_path / "viper.toml").write_text("[workspace]\nschema_version = 2\n")
    subprocess.run(("git", "init", "--quiet", str(tmp_path)), check=True)
    query = (
        {"view_id": "view", "view_version": "1", "values": [1.0]}
        if (operation == "search_similar")
        else {"limit": 3}
    )
    calls = []

    def search(value: Any) -> Any:
        """Record the validated query reaching only the expected catalog method."""
        assert type(value).__name__ == model
        calls.append(value.model_dump(mode="json"))
        return page

    monkeypatch.setattr(api, "resolve_root", lambda root, **kwargs: root.resolve())
    monkeypatch.setattr(
        api,
        "catalog",
        lambda **kwargs: SimpleNamespace(knowledge=SimpleNamespace(**{method: search})),
    )
    request = KnowledgeSearchRequest(root=tmp_path, query=query)
    direct = HANDLER_REGISTRY[operation](request)
    expected = json.loads(result_json_bytes(direct))
    assert expected["operation"] == operation
    assert expected["page"] == page.model_dump(mode="json")
    assert dispatch(operation, request.model_dump(mode="json")) == direct
    assert (
        main(
            [
                "--json",
                "knowledge",
                "search",
                operation,
                "--root",
                str(tmp_path),
                "--query",
                json.dumps(query),
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out) == expected
    mcp_result = call_tool(tmp_path, "read", operation, {"query": query})
    assert not mcp_result.is_error
    assert mcp_result.structured_content == expected
    assert isinstance(mcp_result.content[0], types.TextContent)
    assert mcp_result.content[0].text.encode() == result_json_bytes(direct)
    assert len(calls) == 4 and all(value == calls[0] for value in calls)
    invalid = KnowledgeSearchRequest(root=tmp_path, query={"unknown": True})
    with pytest.raises(ValidationError):
        HANDLER_REGISTRY[operation](invalid)
    assert isinstance(
        dispatch(operation, invalid.model_dump(mode="json")), ViperFailure
    )
    assert len(calls) == 4


def _knowledge_records(root: Path) -> dict[str, dict[str, Any]]:
    """Construct valid record payloads with independent exact references."""
    created = "2026-01-01T00:00:00Z"

    def ref(digit: str, path: str) -> dict[str, Any]:
        """Describe one synthetic immutable reference."""
        return {
            "sha256": digit * 64,
            "bytes": 10,
            "stored_at": {
                "kind": "local",
                "workspace": str(root),
                "commit": "f" * 64,
                "path": path,
            },
        }

    first = ref("a", "first.yaml")
    second = ref("b", "second.yaml")
    run = {"kind": "resolved_run", **first}
    other_run = {"kind": "resolved_run", **second}
    target = {"kind": "run", "run": run}
    primitive = {
        "ontology_id": "ontology",
        "ontology_version": "1",
        "primitive_id": "term",
    }
    comparison = {
        "input_sha256": ["a" * 64],
        "split_sha256": "a" * 64,
        "eval_spec_sha256": "a" * 64,
        "env_sha256": "a" * 64,
        "reproducibility_sha256": "a" * 64,
        "compute_sha256": "a" * 64,
    }
    component = {"metric_id": "loss", "measurement": first, "value": 1.0}
    return {
        "ontology": {
            "ontology_id": "ontology",
            "version": "1",
            "created_at": created,
            "primitives": [
                {
                    "primitive_id": "term",
                    "dimension": "model",
                    "label": "Term",
                    "definition": "A term",
                }
            ],
        },
        "declared": {
            "origin": "declared",
            "target": target,
            "primitive": primitive,
            "assigned_by": "author",
            "assigned_at": created,
        },
        "inferred": {
            "origin": "inferred",
            "target": target,
            "primitive": primitive,
            "classifier": {
                "kind": "artifact_pointer",
                **ref("c", f".viper/pointers/{'d' * 64}/train/model.pointer.yaml"),
            },
            "confidence": 0.5,
            "assigned_at": created,
        },
        "reviewed": {
            "origin": "reviewed",
            "target": target,
            "primitive": primitive,
            "source_assignment": first,
            "decision": "accepted",
            "reviewed_by": "author",
            "reviewed_at": created,
        },
        "modulation": {
            "baseline_run": run,
            "candidate_run": other_run,
            "created_at": created,
            "changes": [{"dimension": "model", "candidate_assignment": second}],
            "context": {
                "baseline": comparison,
                "candidate": comparison,
                "matched": ["inputs"],
            },
        },
        "effect": {
            "metric_id": "loss",
            "direction": "min",
            "mean_improvement": 1.0,
            "created_at": created,
            "pairs": [
                {
                    "modulation": first,
                    "baseline_measurement": first,
                    "candidate_measurement": second,
                    "baseline_value": 2.0,
                    "candidate_value": 1.0,
                    "improvement": 1.0,
                }
            ],
        },
        "impact_policy": {
            "policy_id": "policy",
            "version": "1",
            "metric_id": "loss",
            "context_sha256": "a" * 64,
            "minimum_pairs": 2,
            "maximum_interval_width": 1.0,
            "low_threshold": 0.1,
            "medium_threshold": 0.2,
            "high_threshold": 0.3,
        },
        "impact": {
            "effect": first,
            "policy": second,
            "impact": "low",
            "assessed_at": created,
        },
        "diagnostic": {
            "run": run,
            "stage_id": "train",
            "components": [component],
            "component_sha256": diagnostic_component_sha256(
                (DiagnosticComponent.model_validate(component),)
            ),
            "created_at": created,
        },
        "assertion": {
            "assertion_id": "claim",
            "kind": "note",
            "text": "Note",
            "evidence": [{"kind": "run", "reference": first}],
            "status": "proposed",
            "authored_by": "author",
            "created_at": created,
        },
        "vector": {
            "view": {
                "kind": "diagnostic",
                "view_id": "view",
                "version": "1",
                "metric_ids": ["loss"],
                "dimensions": 1,
            },
            "source": first,
            "values": [1.0],
            "created_at": created,
        },
        "retrieval_judgment": {
            "query_vector": first,
            "candidate_vector": second,
            "aspects": ["diagnostic"],
            "relevance": 1,
            "reviewed_by": "author",
            "reviewed_at": created,
        },
    }


@pytest.mark.parametrize(
    "operation,method,record_key",
    (
        ("publish_ontology", "publish_ontology", "ontology"),
        ("publish_assignment", "publish_assignment", "declared"),
        ("publish_assignment", "publish_assignment", "inferred"),
        ("publish_assignment", "publish_assignment", "reviewed"),
        ("publish_modulation", "publish_modulation", "modulation"),
        ("publish_effect", "publish_effect", "effect"),
        ("publish_impact_policy", "publish_impact_policy", "impact_policy"),
        ("publish_impact", "publish_impact", "impact"),
        ("publish_diagnostic", "publish_signature", "diagnostic"),
        ("publish_assertion", "publish_assertion", "assertion"),
        ("publish_vector", "publish_vector", "vector"),
        (
            "publish_retrieval_judgment",
            "publish_retrieval_judgment",
            "retrieval_judgment",
        ),
    ),
)
def test_each_knowledge_publication_routes_through_all_surfaces(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    operation: OperationName,
    method: str,
    record_key: str,
) -> None:
    """Use the correct store method for every record, including assignment variants."""
    (tmp_path / "viper.toml").write_text("[workspace]\nschema_version = 2\n")
    subprocess.run(("git", "init", "--quiet", str(tmp_path)), check=True)
    records = _knowledge_records(tmp_path)
    record = {
        "record_kind": operation.removeprefix("publish_"),
        "value": records[record_key],
    }
    timestamp = "2026-01-01T00:00:00Z"
    payload: dict[str, Any] = {"record": record}
    if operation == "publish_impact_policy":
        payload["published_at"] = timestamp
    request = PublishKnowledgeRequest.model_validate({"root": tmp_path, **payload})
    reference = ResolvedFileRef(
        sha256="a" * 64,
        bytes=10,
        stored_at=LocalFileRef(workspace=tmp_path, commit="b" * 64, path="record.yaml"),
    )
    publication = KnowledgePublicationResult(record=reference, manifest=reference)
    calls = []

    def publish(value: Any, **kwargs: Any) -> KnowledgePublicationResult:
        """Record the exact selected publication and timestamp."""
        assert type(value) is type(request.record.value)
        assert value == request.record.value
        calls.append(kwargs)
        return publication

    monkeypatch.setattr(api, "resolve_root", lambda root, **kwargs: root.resolve())
    monkeypatch.setattr(
        api, "open_knowledge", lambda **kwargs: SimpleNamespace(**{method: publish})
    )
    direct = HANDLER_REGISTRY[operation](request)
    expected = json.loads(result_json_bytes(direct))
    assert expected["operation"] == operation
    assert expected["publication"] == publication.model_dump(mode="json")
    assert dispatch(operation, {"root": tmp_path, **payload}) == direct
    argv = [
        "--json",
        "knowledge",
        "publish",
        operation,
        json.dumps(record),
        "--root",
        str(tmp_path),
    ]
    if operation == "publish_impact_policy":
        argv.extend(("--published-at", timestamp))
    assert main(argv) == 0
    assert json.loads(capsys.readouterr().out) == expected
    mcp_result = call_tool(tmp_path, "execute", operation, payload)
    assert not mcp_result.is_error, mcp_result.structured_content
    assert mcp_result.structured_content == expected
    assert isinstance(mcp_result.content[0], types.TextContent)
    assert mcp_result.content[0].text.encode() == result_json_bytes(direct)
    assert (
        calls
        == [
            {"published_at": datetime(2026, 1, 1, tzinfo=UTC)}
            if operation == "publish_impact_policy"
            else {}
        ]
        * 4
    )
    with pytest.raises(ValueError, match="unavailable in read mode"):
        call_tool(tmp_path, "read", operation, payload)
    wrong_record = {
        "record_kind": "vector" if record_key == "ontology" else "ontology",
        "value": records["vector" if record_key == "ontology" else "ontology"],
    }
    wrong = PublishKnowledgeRequest.model_validate(
        {"root": tmp_path, "record": wrong_record}
    )
    # Neither typed calls nor raw dispatch may open a store for invalid requests.
    monkeypatch.setattr(
        api, "open_knowledge", lambda **kwargs: pytest.fail("opened store")
    )
    with pytest.raises(ValueError, match="knowledge record kind differs"):
        HANDLER_REGISTRY[operation](wrong)
    rejected = dispatch(operation, wrong.model_dump(mode="json"))
    assert isinstance(rejected, ViperFailure)
    assert rejected.origin == "request" and rejected.code == "invalid_request"
    if operation == "publish_impact_policy":
        missing = request.model_copy(update={"published_at": None})
        with pytest.raises(ValueError, match="publication requires published_at"):
            HANDLER_REGISTRY[operation](missing)
        rejected = dispatch(operation, missing.model_dump(mode="json"))
        assert isinstance(rejected, ViperFailure)
        assert rejected.origin == "request" and rejected.code == "invalid_request"
    else:
        irrelevant = request.model_copy(
            update={"published_at": datetime(2026, 1, 1, tzinfo=UTC)}
        )
        with pytest.raises(ValueError, match="only accepted"):
            HANDLER_REGISTRY[operation](irrelevant)
        rejected = dispatch(operation, irrelevant.model_dump(mode="json"))
        assert isinstance(rejected, ViperFailure)
        assert rejected.origin == "request" and rejected.code == "invalid_request"
        rejected_mcp = call_tool(
            tmp_path, "execute", operation, {**payload, "published_at": timestamp}
        )
        assert rejected_mcp.is_error
        assert rejected_mcp.structured_content["origin"] == "request"


@pytest.mark.parametrize(
    "operation,target,error,code,message,details",
    (
        (
            "validate_stage",
            "load_stage_spec",
            FileNotFoundError(),
            "not_found",
            "document path does not exist",
            {"path": "missing.yaml"},
        ),
        (
            "preflight",
            "resolve_root",
            RootError("invalid"),
            "invalid_document",
            "workspace root is invalid",
            {"root": "."},
        ),
        (
            "execute_stage",
            "execute_stage_run",
            StageExecutionError("private"),
            "execution_failed",
            "single-stage run failed",
            {},
        ),
        (
            "execute_benchmark",
            "execute_benchmark_run",
            BenchmarkExecutionError("private"),
            "verification_failed",
            "benchmark execution failed",
            {},
        ),
        (
            "execute_benchmark",
            "execute_benchmark_run",
            RunError("private"),
            "execution_failed",
            "benchmark confirmation failed",
            {},
        ),
        (
            "execute_benchmark",
            "execute_benchmark_run",
            VerificationError("private"),
            "verification_failed",
            "benchmark verification failed",
            {},
        ),
        (
            "plan_diff",
            "compare_frozen_plans",
            ValueError("private"),
            "invalid_document",
            "frozen plans could not be compared",
            {"left_run_spec": "left.yaml", "right_run_spec": "right.yaml"},
        ),
        (
            "export_run",
            "execute_run_export",
            RunExportError("private"),
            "verification_failed",
            "run export failed",
            {},
        ),
        (
            "verify_run",
            "_load_model",
            VerificationError("private"),
            "verification_failed",
            "run verification failed",
            {},
        ),
        (
            "lineage",
            "_load_model",
            VerificationError("private"),
            "verification_failed",
            "run verification failed before lineage construction",
            {},
        ),
        (
            "compare_runs",
            "_load_model",
            VerificationError("private"),
            "verification_failed",
            "run verification failed before comparison",
            {"left_path": "left.yaml", "right_path": "right.yaml"},
        ),
        (
            "compare_runs",
            "_load_model",
            ValueError("private"),
            "invalid_document",
            "terminal runs could not be loaded",
            {"left_path": "left.yaml", "right_path": "right.yaml"},
        ),
        (
            "verify_benchmark",
            "_load_model",
            VerificationError("private"),
            "verification_failed",
            "benchmark verification failed",
            {},
        ),
        (
            "verify_pointer",
            "_load_model",
            VerificationError("private"),
            "verification_failed",
            "artifact verification failed",
            {},
        ),
        (
            "init_workspace",
            "create_workspace",
            InitConflict("private"),
            "write_conflict",
            "private",
            {"path": "."},
        ),
        (
            "restore",
            "restore_run_artifacts",
            RestoreError("private"),
            "verification_failed",
            "artifact restore failed",
            {},
        ),
        (
            "catalog_refresh",
            "_catalog_run_source",
            VerificationError("private"),
            "verification_failed",
            "catalog source verification failed",
            {},
        ),
        (
            "catalog_refresh",
            "_catalog_run_source",
            sqlite3.Error("private"),
            "invalid_document",
            "catalog refresh failed",
            {},
        ),
    ),
)
def test_application_error_mapping_preserves_each_handler(
    monkeypatch: pytest.MonkeyPatch,
    operation: OperationName,
    target: str,
    error: Exception,
    code: api.ErrorCode,
    message: str,
    details: dict[str, Any],
) -> None:
    """Retain each handler's existing application failure and exception chaining."""
    fields: dict[str, Any] = {
        "root": ".",
        "repository_root": ".",
        "left_root": ".",
        "right_root": ".",
        "path": "." if operation == "init_workspace" else "missing.yaml",
        "run_spec": "missing.yaml",
        "stage_id": "train",
        "stage_spec": "missing.yaml",
        "resolved_run": "missing.yaml",
        "output": "bundle",
        "left_run_spec": "left.yaml",
        "right_run_spec": "right.yaml",
        "left_path": "left.yaml",
        "right_path": "right.yaml",
        "package": "workspace",
        "run_reference": {"kind": "local_path", "path": "missing.yaml"},
        "run_paths": ["missing.yaml"],
        "trusted_source_repositories": ["https://example.test/workspace"],
    }
    request_type = REQUEST_REGISTRY[operation]
    payload = {
        key: value for key, value in fields.items() if key in request_type.model_fields
    }
    request = request_type.model_validate(payload)

    def fail(*args: Any, **kwargs: Any) -> Any:
        """Raise the selected collaborator error without performing work."""
        raise error

    monkeypatch.setattr(api, "resolve_root", lambda root, **kwargs: root.resolve())
    monkeypatch.setattr(api, "_local_fetcher", lambda *args: None)
    monkeypatch.setattr(api, target, fail)
    with pytest.raises(ViperError) as raised:
        HANDLER_REGISTRY[operation](request)
    expected = ViperFailure(
        operation=operation,
        origin="application",
        code=code,
        message=message,
        details=details,
    )
    assert raised.value.failure == expected
    assert raised.value.__cause__ is error
    assert dispatch(operation, payload) == expected


def test_unknown_schema_failure_preserves_application_origin() -> None:
    """Keep an unknown schema distinct from a malformed schema request."""
    request = SchemaRequest(name="MissingSchema")
    with pytest.raises(ViperError) as raised:
        get_schema(request)
    assert raised.value.failure == ViperFailure(
        operation="get_schema",
        origin="application",
        code="invalid_request",
        message="schema name is not registered",
        details={"name": "MissingSchema"},
    )
    assert dispatch("get_schema", request.model_dump()) == raised.value.failure


@pytest.mark.parametrize(
    "error,code,origin",
    (
        (PermissionError("private"), "io_failed", "application"),
        (TimeoutError("private"), "io_failed", "application"),
        (ValueError("private"), "internal_error", "internal"),
        (ValueError("catalog cursor is invalid"), "invalid_request", "application"),
    ),
)
def test_catalog_backend_failures_remain_distinct(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
    code: str,
    origin: str,
) -> None:
    """Separate malformed requests from failures in a valid catalog operation."""

    def fail(query: Any) -> Any:
        raise error

    monkeypatch.setattr(api, "resolve_root", lambda root, **kwargs: root.resolve())
    monkeypatch.setattr(
        api,
        "catalog",
        lambda **kwargs: SimpleNamespace(knowledge=SimpleNamespace(primitives=fail)),
    )
    result = dispatch("search_primitives", {"root": tmp_path, "query": {"limit": 1}})
    assert isinstance(result, ViperFailure)
    assert result.code == code
    assert result.origin == origin
    assert "private" not in result_json_bytes(result).decode()
