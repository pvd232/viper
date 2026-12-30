"""Tests for VIPER's typed Python API."""

import inspect
import json
import sqlite3
from datetime import UTC, datetime, timedelta
from importlib.metadata import version
from pathlib import Path
from types import SimpleNamespace
from typing import (
    Any,
    Literal,
    assert_type,
    cast,
    get_args,
    get_origin,
    get_overloads,
    get_type_hints,
)

import pytest
from mcp import types
from pydantic import TypeAdapter

from tests.fixtures import catalog_artifact
from tests.test_verification_acceptance import POLICY, build_complete_fixture
from viper import _subprocess as subprocess
from viper import (
    api,
    artifact,
    artifact_values,
    artifacts,
    authoring,
    benchmark,
    bundles,
    catalog,
    cloud,
    diagnostics,
    execution,
    http,
    metrics,
    ontology,
    outputs,
    references,
    runs,
    stages,
)
from viper._batch_publication import Publication, _Inputs, _Verifier
from viper._metric_batch import _Values
from viper.api import (
    HANDLER_REGISTRY,
    REQUEST_REGISTRY,
    CompareRunsSuccess,
    OperationName,
    SuccessModel,
    ViperError,
    ViperFailure,
    catalog_rebuild,
    dispatch,
    get_capabilities,
    get_schema,
    knowledge_refresh,
    restore_artifacts,
    result_json_bytes,
    run_many,
    search_knowledge,
    search_runs,
    status,
    validate_stage,
)
from viper.artifact_values import StageArtifactRef
from viper.artifacts import ArtifactStorageStatus, artifact_storage
from viper.catalog import (
    Catalog,
    CatalogArtifact,
    CatalogPage,
    CatalogRefreshResult,
    RunQuery,
)
from viper.cli import _compare_runs_summary, main
from viper.evidence import VerificationError
from viper.execution._publication import terminal_record
from viper.execution._stage import StageExecutionError
from viper.execution.errors import (
    BenchmarkExecutionError,
    RestoreError,
    RunError,
)
from viper.execution.results import (
    ExperimentExecutionResult,
    ExperimentRunResult,
    RunExecutionResult,
    RunRegistration,
)
from viper.inspection import AttemptJournalStatus, Change
from viper.journal import DurableJournal
from viper.knowledge import (
    CatalogKnowledgeRecord,
    JournalAssertion,
    KnowledgeRecordEnvelope,
    SimilarityMatch,
)
from viper.mcp import (
    build_server,
    call_tool,
    tool_registry,
)
from viper.references import LocalStageResultSnapshotRef, PlanFile, RunFile, StoredFile
from viper.repository import InitConflict, RootError
from viper.restoration import (
    RestoredArtifact,
    RestoredFile,
    RestoreResult,
)
from viper.runs import AttemptFailure, AttemptFile, JournalFile, RunAttempt
from viper.serialization import document_digest, serialize_document
from viper.storage import ArtifactStore, StorageConfigurationError, TransferLimits


@pytest.mark.parametrize("explicit_roots", (False, True))
def test_compare_runs_resolves_each_workspace_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, explicit_roots: bool
) -> None:
    """Compare separate workspaces and preserve both paths in failure details."""
    resolved, store, _ = build_complete_fixture()
    roots = (tmp_path / "left", tmp_path / "right")
    for root in roots:
        (root / "saved").mkdir(parents=True)
        (root / "viper.toml").write_text(
            '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
        )
        subprocess.run(("git", "init", "--quiet", str(root)), check=True)
        (root / "saved/resolved.yaml").write_bytes(serialize_document(resolved))
    monkeypatch.chdir(tmp_path)
    paths = tuple(
        Path("saved/resolved.yaml")
        if explicit_roots
        else root.relative_to(tmp_path) / "saved/resolved.yaml"
        for root in roots
    )
    request = dict(
        left=paths[0],
        right=paths[1],
        left_root=roots[0] if explicit_roots else None,
        right_root=roots[1] if explicit_roots else None,
        trusted_source_repositories=POLICY.trusted_source_repositories,
    )
    probes: list[Path] = []
    run = subprocess.run

    def observe_git(arguments: Any, **kwargs: Any) -> Any:
        """Record actual workspace-validation subprocesses."""
        if list(arguments[-2:]) == ["rev-parse", "--show-toplevel"]:
            probes.append(Path(arguments[2]))
        return run(arguments, **kwargs)

    monkeypatch.setattr(subprocess, "run", observe_git)
    result = api.compare_runs(
        **request, left_fetcher=store.fetch, right_fetcher=store.fetch
    )
    assert result.identical
    assert probes == list(roots)

    (roots[1] / "saved/resolved.yaml").write_text("invalid: document\n")
    with pytest.raises(ViperError) as raised:
        api.compare_runs(**request, left_fetcher=store.fetch, right_fetcher=store.fetch)
    assert raised.value.failure.operation == "compare_runs"
    assert raised.value.failure.code == "invalid_document"
    assert raised.value.failure.details == {
        "left_path": str(paths[0]),
        "right_path": str(paths[1]),
    }


def test_public_exports_match_operation_registries() -> None:
    """Keep the static import surface aligned with registered models and handlers."""
    expected = sorted(
        {
            "APIModel",
            "SuccessModel",
            "Response",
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
            *(
                name
                for name, model in api.SCHEMA_REGISTRY.items()
                if model in api._MODELS
            ),
            *(
                handler.__name__
                for handler in HANDLER_REGISTRY.values()
                if handler.__name__
                not in ("run_request", "retry_request", "export_run")
            ),
        }
    )
    assert api.__all__ == expected
    assert all(hasattr(api, name) for name in expected)


def test_python_return_types_match_transport_payloads() -> None:
    """Expose the declared payload to introspection for every registered operation."""
    for operation in api.OPERATIONS:
        success = api.operation_success_model(operation)
        expected = (
            success.model_fields["result"].annotation
            if issubclass(success, api.Response)
            else success
        )
        python_call = getattr(api, HANDLER_REGISTRY[operation].__name__)
        assert get_type_hints(python_call)["return"] == expected
        assert (
            inspect.signature(python_call, eval_str=True).return_annotation == expected
        )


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
        schema = request.json_schema()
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
        assert tool.input_schema == schema
        output = TypeAdapter(cast(Any, success | ViperFailure)).json_schema()
        output["type"] = "object"
        assert tool.output_schema == output

    result = call_tool(Path.cwd(), "read", "get_capabilities")
    assert result.is_error is False
    assert result.structured_content["operation"] == "get_capabilities"
    expected = get_capabilities().model_copy(
        update={"operations": tuple(tool.name for tool in first)}
    )
    assert isinstance(result.content[0], types.TextContent)
    assert result.content[0].text.encode() == result_json_bytes(expected)


def test_compare_runs_summary_filters_noise_and_preserves_artifact_changes() -> None:
    """Summarize verified run differences without hiding artifact byte changes."""
    result = CompareRunsSuccess(
        operation="compare_runs",
        result=api.Comparison(
            left_run_id="01ARZ3NDEKTSV4RRFFQ69G5FAV",
            right_run_id="01BRZ3NDEKTSV4RRFFQ69G5FAV",
            changes=(
                Change(
                    path="benchmark_spec.benchmark_id",
                    kind="added",
                    right="cluster64_hopfield",
                ),
                Change(
                    path="experiment_spec.experiment_id",
                    kind="changed",
                    left="experiment_v10",
                    right="experiment_v17",
                ),
                Change(
                    path="run_spec.stages[0].spec.path",
                    kind="changed",
                    left="experiments/a/runs/base/stages/build/spec.yaml",
                    right="experiments/b/runs/base/stages/build/spec.yaml",
                ),
                Change(
                    path="run_spec.stages[1].spec.path",
                    kind="changed",
                    left="experiments/a/runs/base/stages/train/spec.yaml",
                    right="experiments/b/runs/base/stages/train/spec.yaml",
                ),
                Change(
                    path="resolved_stages.train.application.sha256",
                    kind="changed",
                    left="e" * 64,
                    right="f" * 64,
                ),
                Change(
                    path="resolved_stages.train.completed_at",
                    kind="changed",
                    left="2026-09-21T01:00:00Z",
                    right="2026-09-21T02:00:00Z",
                ),
                Change(
                    path="stage_specs.build.config.cluster_dimensions",
                    kind="changed",
                    left=None,
                    right=64,
                ),
                Change(
                    path="resolved_stages.train.completion.source.stored_at.commit",
                    kind="changed",
                    left="a" * 40,
                    right="b" * 40,
                ),
                Change(
                    path="resolved_stages.train.artifacts.model.file.sha256",
                    kind="changed",
                    left="c" * 64,
                    right="d" * 64,
                ),
                Change(
                    path="measurements[0].value",
                    kind="changed",
                    left=0.57,
                    right=0.56,
                ),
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


def test_mcp_request_stays_inside_startup_root(tmp_path: Path) -> None:
    """Keep typed tools confined to the startup workspace."""
    Catalog(tmp_path).rebuild()
    rejected = call_tool(tmp_path, "read", "status", {"path": "../outside"})
    assert rejected.is_error
    assert rejected.structured_content["code"] == "invalid_request"
    assert "escapes the MCP startup root" in rejected.structured_content["message"]


def test_knowledge_query_schemas_are_discoverable_and_enforced(tmp_path: Path) -> None:
    """Expose all query kinds through one discriminated schema."""
    tool = next(item for item in tool_registry() if item.name == "search_knowledge")
    schema = tool.input_schema["properties"]["query"]
    assert set(schema["discriminator"]["mapping"]) == {
        "diagnostics",
        "assertions",
        "similar",
    }
    for kind, model in schema["discriminator"]["mapping"].items():
        assert get_schema(name=model.split("/")[-1]).json_schema
        failed = call_tool(
            tmp_path,
            "read",
            "search_knowledge",
            {"query": {"kind": kind, "unexpected": 1}},
        )
        assert failed.is_error
        assert failed.structured_content["code"] == "invalid_request"


def test_knowledge_operations_match_python_cli_and_mcp(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Publish through the CLI, refresh, and query every public surface."""
    monkeypatch.setattr("viper.api.resolve_root", lambda root, **kwargs: root.resolve())
    (tmp_path / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
    )
    subprocess.run(("git", "init", "--quiet", str(tmp_path)), check=True)
    assertion = JournalAssertion.model_validate(
        {
            "assertion_id": "claim",
            "kind": "note",
            "text": "Note",
            "evidence": [
                {
                    "kind": "run",
                    "reference": {
                        "sha256": "a" * 64,
                        "bytes": 10,
                        "stored_at": {
                            "snapshot": {
                                "kind": "local",
                                "workspace": str(tmp_path),
                                "commit": "f" * 64,
                            },
                            "path": "first.yaml",
                        },
                    },
                }
            ],
            "status": "proposed",
            "authored_by": "author",
            "created_at": "2026-01-01T00:00:00Z",
        }
    )
    wrong_kind = call_tool(
        tmp_path,
        "execute",
        "publish_knowledge",
        {
            "record": {
                "record_kind": "diagnostic",
                "value": assertion.model_dump(mode="json"),
            }
        },
    )
    assert wrong_kind.is_error
    assert wrong_kind.structured_content["code"] == "invalid_request"
    record = KnowledgeRecordEnvelope(record_kind="assertion", value=assertion)
    assert (
        main(
            [
                "--json",
                "knowledge",
                "publish",
                record.model_dump_json(),
                "--root",
                str(tmp_path),
            ]
        )
        == 0
    )
    published = json.loads(capsys.readouterr().out)
    knowledge_refresh(root=tmp_path)
    query = {"kind": "assertions", "kinds": ["note"]}
    python_result = search_knowledge(
        root=tmp_path, query=TypeAdapter(api.KnowledgeQuery).validate_python(query)
    )

    assert (
        main(
            [
                "--json",
                "knowledge",
                "search",
                "--root",
                str(tmp_path),
                json.dumps(query),
            ]
        )
        == 0
    )
    cli_result = json.loads(capsys.readouterr().out)
    mcp_result = call_tool(
        tmp_path,
        "read",
        "search_knowledge",
        {"query": query},
    )

    assert published["result"]["record"]["sha256"]
    assert cli_result["result"] == python_result.model_dump(mode="json")
    assert mcp_result.structured_content["result"] == cli_result["result"]
    read_tools = {tool.name for tool in tool_registry("read")}
    execute_tools = {tool.name for tool in tool_registry("execute")}
    assert "search_knowledge" in read_tools
    assert "analyze_impact" not in read_tools | execute_tools
    assert "explain_impact" not in read_tools | execute_tools
    assert "publish_knowledge" not in read_tools
    assert "publish_knowledge" in execute_tools


def test_api_schema_and_capability_discovery() -> None:
    """Return registered schemas and the installed operation inventory."""
    schema = get_schema(name="RunPlan")
    capabilities = get_capabilities()

    assert schema.name == "RunPlan"
    assert schema.json_schema["title"] == "RunPlan"
    assert capabilities.operations == api.OPERATIONS
    assert "RunPlan" in capabilities.schemas
    assert capabilities.execution_backends == ("trusted_local",)


def test_validate_stage_returns_typed_success() -> None:
    """Validate a local stage through the public Python operation."""
    path = Path(__file__).parent / "data/download_stage.yaml"

    result = validate_stage(path=path)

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
    result = get_capabilities()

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


def test_status_returns_latest_durable_attempt_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Expose a local attempt journal through the typed API."""
    journal_path = tmp_path / "journal.jsonl"
    journal = DurableJournal(journal_path)
    journal.append(
        "allocated",
        "attempt allocated",
        recorded_at=datetime(2026, 8, 22, tzinfo=UTC),
    )

    result = assert_type(status(path=journal_path), AttemptJournalStatus)

    assert result.state == "allocated"
    assert result.next_states == ("preflighting", "terminal")

    success = api.StatusSuccess
    monkeypatch.setattr(
        api, "StatusSuccess", lambda **kwargs: success(**kwargs, warnings=("stale",))
    )
    with pytest.warns(UserWarning, match="stale"):
        assert status(path=journal_path) == result
    response = dispatch("status", {"path": journal_path})
    assert isinstance(response, success)
    assert response.warnings == ("stale",)
    assert response.result == result


def test_restore_result_matches_python_api_and_cli(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Route typed and command restore requests through one execution result."""
    (tmp_path / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n',
        encoding="utf-8",
    )
    selector = StageArtifactRef(stage_id="train", artifact_name="model")
    expected = RestoreResult(
        run=RunFile.at(
            sha256="a" * 64,
            bytes=12,
            stored_at=StoredFile(
                snapshot=LocalStageResultSnapshotRef(
                    workspace=Path("/workspace"), commit="b" * 64
                ),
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
        run_reference: Path,
        *,
        root: Path,
        artifacts: tuple[StageArtifactRef, ...],
        output: Path | None,
    ) -> RestoreResult:
        """Record the normalized public arguments and return one result."""
        calls.append((root, run_reference, artifacts, output))
        return expected

    monkeypatch.setattr("viper.api.restore_run_artifacts", fake_restore)
    monkeypatch.setattr("viper.api.resolve_root", lambda root, **kwargs: root.resolve())
    request = dict(
        run=Path("runs/example/resolved.yaml"),
        root=tmp_path,
        artifacts=(selector,),
        output=Path("model.bin"),
    )

    direct = restore_artifacts(**request)
    status = main(
        [
            "--json",
            "catalog",
            "restore",
            "runs/example/resolved.yaml",
            "train.model",
            "--root",
            str(tmp_path),
            "--output",
            "model.bin",
        ]
    )
    output = capsys.readouterr().out

    assert status == 0
    assert direct == expected
    assert json.loads(output) == api.RestoreSuccess(
        operation="restore", result=direct
    ).model_dump(mode="json")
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
    assert isinstance(expected.run.stored_at, StoredFile)
    local = expected.run.model_copy(
        update={
            "stored_at": expected.run.stored_at.model_copy(
                update={
                    "snapshot": expected.run.stored_at.snapshot.model_copy(
                        update={"workspace": tmp_path}
                    )
                }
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

    (tmp_path / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
    )
    nested = tmp_path / "nested"
    nested.mkdir()
    monkeypatch.chdir(nested)
    manifest = Path("experiments/example/resolved.yaml")
    target = tmp_path / manifest
    target.parent.mkdir(parents=True)
    target.touch()
    for path in (Path("..") / manifest, manifest, target):
        restore_artifacts(
            run=path,
            artifacts=(selector,),
            output=Path("model.bin"),
        )
        assert calls[-1] == (tmp_path, target, (selector,), Path("model.bin"))


def test_run_many_result_matches_python_api_and_cli(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Route typed and command batch requests through one execution result."""
    (tmp_path / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n',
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
    request = dict(
        run_specs=(run_spec,),
        root=tmp_path,
        max_concurrency=2,
        timeout_seconds=5.0,
        stop_on_failure=True,
    )

    direct = run_many(**request)
    status = main(
        [
            "--json",
            "run",
            "many",
            str(run_spec),
            "--root",
            str(tmp_path),
            "--workers",
            "2",
            "--timeout",
            "5",
            "--failfast",
        ]
    )
    output = capsys.readouterr().out

    assert status == 0
    assert direct == expected
    assert json.loads(output) == api.RunManySuccess(
        operation="run_many", result=direct
    ).model_dump(mode="json")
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
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n',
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

        def rebuild(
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
    request = dict(
        root=tmp_path,
        run_paths=(run_path,),
        trusted_source_repositories=frozenset({"https://example.test/source"}),
    )

    direct = catalog_rebuild(**request)
    status_code = main(
        [
            "--json",
            "catalog",
            "rebuild",
            str(run_path),
            "--root",
            str(tmp_path),
            "--trust",
            "https://example.test/source",
        ]
    )
    output = capsys.readouterr().out

    assert status_code == 0
    assert direct == expected
    assert json.loads(output) == api.CatalogRebuildSuccess(
        operation="catalog_rebuild", result=direct
    ).model_dump(mode="json")
    assert calls == [(run_path,), (run_path,)]

    monkeypatch.setattr("viper.api.catalog", lambda root: Catalog(root))
    actual_catalog = Catalog(tmp_path)
    actual_catalog.rebuild()
    orphan = "experiments/orphan/runs/baseline/01ARZ3NDEKTSV4RRFFQ69G5FAV/resolved.yaml"
    (tmp_path / orphan).parent.mkdir(parents=True)
    (tmp_path / orphan).write_text("unregistered terminal bytes")
    scan = api.catalog_scan(root=tmp_path)
    assert scan.accepted == 0
    assert scan.terminal_files == 1
    assert scan.journal_references == scan.already_indexed == 0
    assert scan.unregistered == scan.unjournaled == (orphan,)
    assert main(["--json", "catalog", "scan", "--root", str(tmp_path)]) == 0
    assert json.loads(capsys.readouterr().out) == api.CatalogScanSuccess(
        operation="catalog_scan", result=scan
    ).model_dump(mode="json")
    result_view = api.search_results(root=tmp_path, query=api.RunQuery())
    assert result_view.items == ()
    assert main(["--json", "catalog", "results", "--root", str(tmp_path)]) == 0
    assert json.loads(capsys.readouterr().out) == api.SearchResultsSuccess(
        operation="search_results", result=result_view
    ).model_dump(mode="json")
    search = search_runs(root=tmp_path)
    status_code = main(
        ["--json", "catalog", "runs", "--root", str(tmp_path), "--query", "{}"]
    )
    output = capsys.readouterr().out
    assert status_code == 0
    assert json.loads(output) == api.SearchRunsSuccess(
        operation="search_runs", result=search
    ).model_dump(mode="json")


@pytest.mark.parametrize(
    "operation",
    ("search_runs", "search_artifacts", "search_measurements", "search_benchmarks"),
)
def test_configuration_only_workspace_queries_match_all_surfaces(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], operation: OperationName
) -> None:
    """Query the local catalog without a checkout or any cloud request."""
    (tmp_path / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
    )
    Catalog(tmp_path).rebuild()
    request = REQUEST_REGISTRY[operation].validate_python({"root": tmp_path})
    response = HANDLER_REGISTRY[operation](**request)
    assert isinstance(response, api.Response)
    assert getattr(api, operation)(**request) == response.result
    expected = json.loads(result_json_bytes(response))
    assert (
        main(
            [
                "--json",
                "catalog",
                operation.removeprefix("search_"),
                "--root",
                str(tmp_path),
            ]
        )
        == 0
    )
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
    (tmp_path / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
    )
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
    (root / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
    )
    subprocess.run(("git", "init", "--quiet", str(root)), check=True)
    stage = root / "stage.yaml"
    stage.write_text("frozen stage")
    reference = RunFile.at(
        sha256="a" * 64,
        bytes=1,
        stored_at=StoredFile(
            snapshot=LocalStageResultSnapshotRef(workspace=root, commit="b" * 64),
            path="resolved.yaml",
        ),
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
    python_result = api.execute_stage(path=stage)
    assert main(["--json", "stage", str(stage)]) == 0
    cli_result = json.loads(capsys.readouterr().out)
    mcp_result = call_tool(root, "execute", "execute_stage", {"path": "stage.yaml"})
    assert not mcp_result.is_error
    assert python_result.model_dump(mode="json") == cli_result
    assert mcp_result.structured_content == cli_result
    assert len(calls) == 3
    assert all(path == stage and kwargs["root"] == root for path, kwargs in calls)
    assert "execute_stage" not in {tool.name for tool in tool_registry("read")}
    for field in ("bindings", "output"):
        assert (
            field not in REQUEST_REGISTRY["execute_stage"].json_schema()["properties"]
        )
        rejected = call_tool(
            root, "execute", "execute_stage", {"path": "stage.yaml", field: {}}
        )
        assert rejected.is_error
    assert len(calls) == 3


def test_stage_authoring_mcp_rejects_invalid_input_selections(tmp_path: Path) -> None:
    """Confine nested producer paths and reject ambiguous named selections."""
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
    )
    subprocess.run(("git", "init", "--quiet", str(root)), check=True)
    for name in ("stage.yaml", "resolved.yaml"):
        (root / name).write_text("fixture")
    outside = tmp_path / "outside.yaml"
    outside.write_text("fixture")
    (root / "linked.yaml").symlink_to(outside)
    invalid_inputs = [
        [{"name": "model", "run_path": path}]
        for path in (str(outside), "../outside.yaml", "linked.yaml")
    ]
    invalid_inputs.extend(
        (
            [{"name": "model", "run_path": "resolved.yaml", "stage_id": "train"}],
            [{"name": "model", "run_path": "resolved.yaml"}] * 2,
        )
    )
    for inputs in invalid_inputs:
        rejected = call_tool(
            root,
            "execute",
            "freeze_stage_plan",
            {"stage_spec": "stage.yaml", "inputs": inputs},
        )
        assert rejected.is_error
        assert rejected.structured_content["origin"] == "request"
    with pytest.raises(ValueError, match="unavailable"):
        call_tool(root, "read", "freeze_stage_plan", {"stage_spec": "stage.yaml"})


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
    reference = RunFile.at(
        sha256="a" * 64,
        bytes=1,
        stored_at=StoredFile(
            snapshot=LocalStageResultSnapshotRef(workspace=tmp_path, commit="b" * 64),
            path="resolved.yaml",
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
    request = REQUEST_REGISTRY[operation].validate_python(
        {"root": tmp_path, "path": plan, "timeout_seconds": 4.0}
    )
    success = HANDLER_REGISTRY[operation](**request)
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
    assert isinstance(success, api.RunCompletion)
    assert (
        success.resolved_attempt
        == tmp_path / "attempts" / str(attempt_id) / "resolved.yaml"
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
        (OSError("private"), "io_failed", "input/output operation failed"),
        (PermissionError("private"), "io_failed", "input/output operation failed"),
        (TimeoutError("private"), "io_failed", "input/output operation failed"),
        (
            ValueError("private"),
            "invalid_document",
            "document failed validation",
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
    payload = {"root": tmp_path, "path": path}
    request = REQUEST_REGISTRY[operation].validate_python(payload)
    translated = code not in {"execution_failed", "cancelled"}
    expected = ViperFailure(
        operation=operation,
        origin="application",
        code=code,
        message=suffix if translated else f"{operation} {suffix}",
        details={"path": path.as_posix()} if translated else {},
    )
    with pytest.raises(ViperError) as raised:
        HANDLER_REGISTRY[operation](**request)
    assert raised.value.__cause__ is error
    assert raised.value.failure == expected
    assert dispatch(operation, payload) == expected


@pytest.mark.parametrize("operation", ("run", "retry", "execute_benchmark"))
@pytest.mark.parametrize("attempt_status", ("failed", "cancelled", "preempted"))
def test_api_failed_run_retains_durable_recovery_handles(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    operation: OperationName,
    attempt_status: Literal["failed", "cancelled", "preempted"],
) -> None:
    """Expose the failed attempt's actual paths and reference through dispatch."""
    journal = tmp_path / "journal.jsonl"
    started = datetime.now(UTC)
    DurableJournal(journal).append("allocated", "allocated", recorded_at=started)
    store = ArtifactStore(tmp_path)
    # Persist two attempts so the public failure must report the latest one.
    attempts: list[AttemptFile] = []
    for attempt_id in (1, 2):
        prefix = f"attempts/{attempt_id}"
        (saved_journal,) = store.resolved_files(
            {f"{prefix}/journal.jsonl": journal.read_bytes()}
        )
        completed = started + timedelta(seconds=1)
        attempt = RunAttempt(
            attempt_id=attempt_id,
            purpose="run",
            status=attempt_status,
            started_at=started,
            completed_at=completed,
            resolved_stages=(),
            invocations=(),
            measurement_files=(),
            log_files=(),
            journal=JournalFile.at(
                sha256=saved_journal.sha256,
                bytes=saved_journal.bytes,
                stored_at=saved_journal.stored_at,
            ),
            failure=AttemptFailure(
                code="execution_failed"
                if attempt_status == "failed"
                else attempt_status,
                stage_id="train",
                message="execution interrupted",
                occurred_at=completed,
            ),
        )
        (saved,) = store.resolved_files(
            {f"{prefix}/resolved.yaml": serialize_document(attempt)}
        )
        attempts.append(
            AttemptFile.at(
                sha256=saved.sha256, bytes=saved.bytes, stored_at=saved.stored_at
            )
        )
        started = completed
    plan = PlanFile.at(
        sha256="a" * 64,
        bytes=1,
        stored_at=StoredFile(
            snapshot=LocalStageResultSnapshotRef(workspace=tmp_path, commit="b" * 64),
            path="spec.yaml",
        ),
    )
    record = terminal_record(
        plan=plan,
        previous_attempts=tuple(attempts[:-1]),
        attempt=attempt,
        reference=attempts[-1],
        completed_at=attempt.completed_at,
    )
    (terminal,) = store.resolved_files({"resolved.yaml": serialize_document(record)})
    reference = RunFile.at(
        sha256=terminal.sha256, bytes=terminal.bytes, stored_at=terminal.stored_at
    )
    result = RunExecutionResult(
        record=record,
        latest_attempt=attempt,
        path=tmp_path / "resolved.yaml",
        journal_path=journal,
        reference=reference,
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
            "path": tmp_path / "resolved.yaml",
        }
        if operation == "execute_benchmark"
        else {"path": tmp_path / "spec.yaml"}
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
    assert observed.result.state == "allocated"


@pytest.mark.parametrize(
    "query",
    (
        {"kind": "diagnostics", "limit": 3},
        {"kind": "assertions", "limit": 3},
        {"kind": "similar", "view_id": "view", "view_version": "1", "values": [1.0]},
    ),
)
def test_knowledge_query_routes_to_the_selected_catalog_method(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    query: dict[str, Any],
) -> None:
    """Pass each validated query to the catalog method named by its kind."""
    request = REQUEST_REGISTRY["search_knowledge"].validate_python(
        dict(root=tmp_path, query=query)
    )
    typed = request["query"]
    page = (
        CatalogPage[SimilarityMatch](items=())
        if typed.kind == "similar"
        else CatalogPage[CatalogKnowledgeRecord](items=())
    )
    calls = []

    def search(
        value: Any,
    ) -> CatalogPage[CatalogKnowledgeRecord] | CatalogPage[SimilarityMatch]:
        """Observe the typed query reaching the selected method."""
        calls.append(value)
        return page

    monkeypatch.setattr(api, "resolve_root", lambda root, **kwargs: root.resolve())
    monkeypatch.setattr(
        api,
        "catalog",
        lambda **kwargs: SimpleNamespace(**{typed.kind: search}),
    )
    assert search_knowledge(**request) == page
    assert calls == [typed]


@pytest.mark.parametrize(
    "operation,target,error,code,details",
    (
        (
            "validate_stage",
            "load_stage_spec",
            FileNotFoundError(),
            "not_found",
            {"path": "missing.yaml"},
        ),
        (
            "preflight",
            "resolve_root",
            RootError("private"),
            "invalid_document",
            {"root": "."},
        ),
        (
            "execute_stage",
            "execute_stage_run",
            StageExecutionError("private"),
            "execution_failed",
            {},
        ),
        (
            "execute_benchmark",
            "execute_benchmark_run",
            BenchmarkExecutionError("private"),
            "verification_failed",
            {"path": "missing.yaml"},
        ),
        (
            "execute_benchmark",
            "execute_benchmark_run",
            RunError("private"),
            "execution_failed",
            {},
        ),
        (
            "plan_diff",
            "compare_frozen_plans",
            ValueError("private"),
            "invalid_document",
            {"left_run_spec": "left.yaml", "right_run_spec": "right.yaml"},
        ),
        (
            "init_workspace",
            "create_workspace",
            InitConflict("private"),
            "write_conflict",
            {"path": "."},
        ),
        (
            "catalog_rebuild",
            "_catalog_run_source",
            sqlite3.Error("private"),
            "invalid_document",
            {},
        ),
        (
            "catalog_pull",
            "catalog",
            StorageConfigurationError("private"),
            "invalid_document",
            {},
        ),
        (
            "export_run",
            "execute_run_export",
            OSError("private"),
            "io_failed",
            {"path": "missing.yaml"},
        ),
        (
            "publication_status",
            "observe_publication",
            api.PublicationError("private"),
            "publication_failed",
            {"operation_path": "operation.json"},
        ),
        (
            "retry_publication",
            "recover_publication",
            api.PublicationRetryError("private"),
            "invalid_request",
            {"operation_path": "operation.json"},
        ),
    ),
)
def test_application_errors_preserve_failure_contract(
    monkeypatch: pytest.MonkeyPatch,
    operation: OperationName,
    target: str,
    error: Exception,
    code: api.ErrorCode,
    details: dict[str, Any],
) -> None:
    """Classify expected failures consistently, retaining paths and exception causes."""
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
        "operation_path": "operation.json",
        "run_reference": {"kind": "local_path", "path": "missing.yaml"},
        "run_paths": ["missing.yaml"],
        "trusted_source_repositories": ["https://example.test/workspace"],
    }
    request_type = REQUEST_REGISTRY[operation]
    payload = {
        key: value
        for key, value in fields.items()
        if key in request_type.json_schema()["properties"]
    }
    request = request_type.validate_python(payload)

    def fail(*args: Any, **kwargs: Any) -> Any:
        """Raise the selected collaborator error without performing work."""
        raise error

    monkeypatch.setattr(api, "resolve_root", lambda root, **kwargs: root.resolve())
    monkeypatch.setattr(api, "_local_fetcher", lambda *args: None)
    monkeypatch.setattr(api, "_publication_path", lambda *args: Path("operation.json"))
    monkeypatch.setattr(api, target, fail)
    with pytest.raises(ViperError) as raised:
        HANDLER_REGISTRY[operation](**request)
    failure = raised.value.failure
    assert failure.operation == operation
    assert failure.origin == "application"
    assert failure.code == code
    assert failure.details == details
    assert failure.message
    assert "private" not in result_json_bytes(failure).decode()
    assert raised.value.__cause__ is error
    assert dispatch(operation, payload) == failure


def test_unknown_schema_failure_preserves_application_origin() -> None:
    """Keep an unknown schema distinct from a malformed schema request."""
    request = dict(name="MissingSchema")
    with pytest.raises(ViperError) as raised:
        get_schema(**request)
    assert raised.value.failure == ViperFailure(
        operation="get_schema",
        origin="application",
        code="invalid_request",
        message="schema name is not registered",
        details={"name": "MissingSchema"},
    )
    assert dispatch("get_schema", request) == raised.value.failure


@pytest.mark.parametrize(
    "error,code,origin",
    (
        (PermissionError("private"), "io_failed", "application"),
        (TimeoutError("private"), "io_failed", "application"),
        (ValueError("private"), "internal_error", "internal"),
        (
            ValueError("catalog cursor offset is invalid"),
            "invalid_request",
            "application",
        ),
        (
            ValueError("catalog cursor belongs to another query"),
            "invalid_request",
            "application",
        ),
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
        lambda **kwargs: SimpleNamespace(assertions=fail),
    )
    result = dispatch(
        "search_knowledge",
        {"root": tmp_path, "query": {"kind": "assertions", "limit": 1}},
    )
    assert isinstance(result, ViperFailure)
    assert result.code == code
    assert result.origin == origin
    assert "private" not in result_json_bytes(result).decode()


def test_unknown_operation_failure_retains_cause_for_python_callers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Keep unexpected failures visible locally and redact them at dispatch."""
    error = RuntimeError("private implementation failure")

    def fail(path: Path) -> Any:
        """Simulate an unexpected loader defect."""
        raise error

    monkeypatch.setattr(api, "load_stage_spec", fail)
    request = dict(path=Path("stage.yaml"))
    with pytest.raises(RuntimeError) as raised:
        validate_stage(**request)
    assert raised.value is error
    result = dispatch("validate_stage", request)
    assert isinstance(result, ViperFailure)
    assert result.origin == "internal"
    assert result.code == "internal_error"
    assert "private" not in result_json_bytes(result).decode()


@pytest.mark.parametrize(
    "selection", [None, "atlas", {"stage_id": "prepare", "artifact_name": "atlas"}]
)
def test_artifact_status_matches_domain_cli_and_read_mcp(
    tmp_path, capsys, selection
) -> None:
    """Observe the same immutable selection across all supported public surfaces."""
    item = catalog_artifact(tmp_path, preference="keep")
    expected = artifact_storage(item, root=tmp_path)
    before = {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    payload = {"root": tmp_path, "run_id": item.run_id, "artifact": selection}
    result = dispatch("artifact_status", payload)
    assert isinstance(result, api.Response) and result.operation == "artifact_status"
    assert result.result == expected
    assert (
        api.Response[
            Literal["artifact_status"],
            ArtifactStorageStatus | CatalogPage[ArtifactStorageStatus],
        ].model_validate_json(result_json_bytes(result))
        == result
    )
    assert call_tool(
        tmp_path,
        "read",
        "artifact_status",
        {"run_id": item.run_id, "artifact": selection},
    ).structured_content == result.model_dump(mode="json")
    arguments = [
        "--json",
        "catalog",
        "locate",
        "--root",
        str(tmp_path),
        "--run",
        item.run_id,
    ]
    if selection is not None:
        arguments += [
            "atlas" if isinstance(selection, str) else "prepare.atlas",
        ]
    assert main(arguments) == 0
    rendered = json.loads(capsys.readouterr().out)
    assert rendered["result"]["items"] == [result.result.model_dump(mode="json")]
    assert {
        path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()
    } == before
    assert not (tmp_path / ".git").exists()


@pytest.mark.parametrize(
    "run_id,selection,code",
    [
        ("01ARZ3NDEKTSV4RRFFQ69G5FAW", "atlas", "not_found"),
        ("01ARZ3NDEKTSV4RRFFQ69G5FAV", "absent", "not_found"),
        (
            "01ARZ3NDEKTSV4RRFFQ69G5FAV",
            {"stage_id": "absent", "artifact_name": "atlas"},
            "not_found",
        ),
        ("01ARZ3NDEKTSV4RRFFQ69G5FAV", None, "invalid_request"),
        ("01ARZ3NDEKTSV4RRFFQ69G5FAV", "atlas", "invalid_request"),
        ("01ARZ3NDE", "atlas", "invalid_request"),
    ],
)
@pytest.mark.parametrize("operation", ["artifact_status", "artifact_policy"])
def test_artifact_status_rejects_absent_ambiguous_and_partial_selection(
    tmp_path, run_id, selection, code, operation
) -> None:
    """Require an exact run identity and an unambiguous indexed artifact."""
    catalog_artifact(tmp_path)
    catalog_artifact(tmp_path, stage_id="second")
    result = dispatch(
        operation,
        {
            "root": tmp_path,
            "run_id": run_id,
            "artifact": selection,
            **({"preference": "keep"} if operation == "artifact_policy" else {}),
        },
    )
    assert isinstance(result, ViperFailure)
    assert result.operation == operation
    assert result.code == code
    if code == "invalid_request" and len(run_id) == 26:
        assert result.details["artifacts"] == ["prepare.atlas", "second.atlas"]


@pytest.mark.parametrize("operation", ["artifact_status", "artifact_policy"])
def test_artifact_status_checks_selector_ambiguity_beyond_one_catalog_page(
    tmp_path,
    operation,
) -> None:
    """A later matching stage prevents an arbitrary bare-name selection."""
    item = catalog_artifact(tmp_path)
    rows = [
        item.model_copy(update={"stage_id": f"q_{number:03}", "artifact_name": "other"})
        for number in range(500)
    ]
    rows.append(item.model_copy(update={"stage_id": "zz"}))
    with sqlite3.connect(Catalog(tmp_path).path) as connection:
        connection.executemany(
            "INSERT INTO artifacts VALUES (?, ?)",
            [(document_digest(row.run), row.model_dump_json()) for row in rows],
        )
    result = dispatch(
        operation,
        {
            "root": tmp_path,
            "run_id": item.run_id,
            "artifact": "atlas",
            **({"preference": "keep"} if operation == "artifact_policy" else {}),
        },
    )
    assert isinstance(result, ViperFailure)
    assert result.code == "invalid_request"
    assert "zz.atlas" in result.details["artifacts"]
    if operation == "artifact_policy":
        return
    exact = dispatch(
        "artifact_status",
        {
            "root": tmp_path,
            "run_id": item.run_id,
            "artifact": {"stage_id": "prepare", "artifact_name": "atlas"},
        },
    )
    assert isinstance(exact, api.Response) and exact.operation == "artifact_status"
    assert isinstance(exact.result, ArtifactStorageStatus)
    assert exact.result.artifact == item


@pytest.mark.parametrize("operation", ["artifact_status", "artifact_policy"])
def test_artifact_status_rejects_multiple_run_records_for_one_id(
    tmp_path, operation
) -> None:
    """Keep a repeated run ID from silently selecting one immutable revision."""
    item = catalog_artifact(tmp_path)
    run = Catalog(tmp_path).runs(RunQuery()).items[0]
    reference = run.run.model_copy(update={"sha256": "d" * 64})
    alternate = run.model_copy(update={"run": reference})
    with sqlite3.connect(Catalog(tmp_path).path) as connection:
        key = document_digest(reference)
        connection.execute(
            "INSERT INTO runs VALUES (?, ?, '{}')", (key, alternate.model_dump_json())
        )
        connection.execute(
            "INSERT INTO artifacts VALUES (?, ?)",
            (key, item.model_copy(update={"run": reference}).model_dump_json()),
        )
    result = dispatch(
        operation,
        {
            "root": tmp_path,
            "run_id": item.run_id,
            "artifact": "atlas",
            **({"preference": "keep"} if operation == "artifact_policy" else {}),
        },
    )
    assert isinstance(result, ViperFailure)
    assert result.operation == operation
    assert result.code == "invalid_request"
    assert "multiple indexed run records" in result.message
    with pytest.raises(RestoreError, match="ambiguous"):
        runs.resolve(item.run_id, root=tmp_path)


@pytest.mark.parametrize("invalid", [False, True])
@pytest.mark.parametrize("operation", ["artifact_status", "artifact_policy"])
def test_artifact_status_catalog_failures_are_classified(
    tmp_path, invalid, operation
) -> None:
    """Keep an absent derived catalog distinct from a corrupt catalog."""
    (tmp_path / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
    )
    if invalid:
        (tmp_path / ".viper").mkdir()
        (tmp_path / ".viper/catalog.sqlite3").write_bytes(b"invalid catalog")
    result = dispatch(
        operation,
        {
            "root": tmp_path,
            "run_id": "01ARZ3NDEKTSV4RRFFQ69G5FAV",
            **({"preference": "keep"} if operation == "artifact_policy" else {}),
        },
    )
    assert isinstance(result, ViperFailure)
    assert result.operation == operation
    assert result.code == ("invalid_document" if invalid else "not_found")
    assert result.origin == "application"


@pytest.mark.parametrize(
    "selection", [None, "atlas", {"stage_id": "prepare", "artifact_name": "atlas"}]
)
@pytest.mark.parametrize("inferred_root", [False, True])
def test_artifact_policy_run_selection_matches_api_cli_and_execute_mcp(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys,
    selection,
    inferred_root: bool,
) -> None:
    """Pass the exact catalog selection to the verified mutation boundary."""
    item = catalog_artifact(tmp_path)
    nested = tmp_path / "nested"
    nested.mkdir()
    monkeypatch.chdir(nested)
    received = []

    def apply_retention(
        selected: CatalogArtifact, preference: str, *, root: Path
    ) -> StageArtifactRef:
        """Require the selected row without a second artifact selector."""
        assert selected == item
        assert preference == "keep"
        assert root == tmp_path
        received.append(selected)
        return StageArtifactRef(
            stage_id=selected.stage_id, artifact_name=selected.artifact_name
        )

    monkeypatch.setattr(api, "set_artifact_policy", apply_retention)
    payload = {"run_id": item.run_id, "artifact": selection, "preference": "keep"}
    if not inferred_root:
        payload["root"] = tmp_path
    result = dispatch("artifact_policy", payload)
    assert isinstance(result, api.ArtifactPolicySuccess)
    assert result.operation == "artifact_policy"
    assert "retain" not in REQUEST_REGISTRY
    assert "retain" not in HANDLER_REGISTRY
    for retired in (
        "retain",
        "RetainRequest",
        "RetainSuccess",
        "retain_saved_artifact",
    ):
        assert not hasattr(api, retired)
    with pytest.raises(ValueError, match="unavailable"):
        call_tool(tmp_path, "execute", "retain", payload)
    assert call_tool(
        tmp_path, "execute", "artifact_policy", payload
    ).structured_content == result.model_dump(mode="json")
    with pytest.raises(ValueError, match="unavailable"):
        call_tool(tmp_path, "read", "artifact_policy", payload)
    arguments = [
        "--json",
        "catalog",
        "retention",
        item.run_id,
        "prepare.atlas" if isinstance(selection, dict) else "atlas",
        "keep",
    ]
    if not inferred_root:
        arguments += ["--root", str(tmp_path)]
    assert main(arguments) == 0
    rendered = capsys.readouterr().out
    assert json.loads(rendered)["operation"] == "artifact_policy"
    assert rendered.encode() == result_json_bytes(result)
    assert received == [item, item, item]


@pytest.mark.parametrize(
    "selector",
    [
        {},
        {"path": "resolved.yaml", "run_id": "01ARZ3NDEKTSV4RRFFQ69G5FAV"},
        {"run_id": "01ARZ3NDE"},
    ],
)
def test_artifact_policy_requires_exactly_one_complete_selector(selector) -> None:
    """Reject missing, conflicting, and abbreviated selectors before mutation."""
    result = dispatch("artifact_policy", {**selector, "preference": "keep"})
    assert isinstance(result, ViperFailure)
    assert result.code == "invalid_request"
    assert result.operation == "artifact_policy"


def test_artifact_policy_legacy_path_preserves_inference_and_selection(
    monkeypatch, capsys
) -> None:
    """Keep path-based dispatch and its inferred workspace behavior unchanged."""
    received = []
    selected = StageArtifactRef(stage_id="prepare", artifact_name="atlas")

    def apply_retention(path, preference, *, artifact, root):
        """Capture the established path-based retention call."""
        received.append((path, preference, artifact, root))
        return selected

    monkeypatch.setattr(api, "set_artifact_policy", apply_retention)
    result = dispatch(
        "artifact_policy", {"path": "resolved.yaml", "preference": "keep"}
    )
    assert isinstance(result, api.ArtifactPolicySuccess)
    assert (
        main(["--json", "catalog", "retention", "resolved.yaml", "atlas", "keep"]) == 0
    )
    assert capsys.readouterr().out.encode() == result_json_bytes(result)
    assert received == [
        (Path("resolved.yaml"), "keep", None, None),
        (Path("resolved.yaml"), "keep", "atlas", None),
    ]


def test_artifact_policy_index_requires_verified_producer_before_policy_change(
    tmp_path,
) -> None:
    """Reject an indexed row whose producer bytes fail existing verification."""
    item = catalog_artifact(tmp_path)
    result = dispatch(
        "artifact_policy",
        {"root": tmp_path, "run_id": item.run_id, "preference": "keep"},
    )
    assert isinstance(result, ViperFailure)
    assert result.operation == "artifact_policy"
    assert result.code == "verification_failed"
    assert artifact_storage(item, root=tmp_path).preference == "inherit"


def test_artifact_status_query_pages_match_cli_and_mcp(tmp_path, capsys) -> None:
    """Observe repeated name filters through one paged API across every adapter."""
    first = catalog_artifact(tmp_path, preference="keep")
    second = catalog_artifact(
        tmp_path, run_id="01ARZ3NDEKTSV4RRFFQ69G5FAW", artifact_name="slim_atlas"
    )
    catalog_artifact(tmp_path, artifact_name="cell_qc")
    before = {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    query: dict[str, Any] = {"artifact_names": ["atlas", "slim_atlas"], "limit": 1}
    result = dispatch("artifact_status", {"root": tmp_path, "query": query})
    assert isinstance(result, api.Response) and result.operation == "artifact_status"
    assert isinstance(result.result, CatalogPage)
    assert [item.artifact for item in result.result.items] == [first]
    assert result.result.next_cursor is not None
    assert (
        api.Response[
            Literal["artifact_status"],
            ArtifactStorageStatus | CatalogPage[ArtifactStorageStatus],
        ].model_validate_json(result_json_bytes(result))
        == result
    )
    assert (
        main(
            [
                "--json",
                "catalog",
                "locate",
                "--root",
                str(tmp_path),
                "atlas",
                "slim_atlas",
                "--query",
                '{"newest_first":false}',
                "--limit",
                "1",
            ]
        )
        == 0
    )
    assert capsys.readouterr().out.encode() == result_json_bytes(result)
    query["cursor"] = result.result.next_cursor
    next_result = dispatch("artifact_status", {"root": tmp_path, "query": query})
    assert (
        isinstance(next_result, api.Response)
        and next_result.operation == "artifact_status"
    )
    assert isinstance(next_result.result, CatalogPage)
    assert [item.artifact for item in next_result.result.items] == [second]
    assert next_result.result.next_cursor is None
    assert call_tool(
        tmp_path, "read", "artifact_status", {"query": query}
    ).structured_content == next_result.model_dump(mode="json")
    assert {
        path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()
    } == before


@pytest.mark.parametrize(
    "payload",
    [
        {"artifact": "atlas"},
        {"run_id": "01ARZ3NDEKTSV4RRFFQ69G5FAV", "query": {}},
        {"artifact": "atlas", "query": {}},
    ],
)
def test_artifact_status_rejects_mixed_selection_modes(payload) -> None:
    """Reject conflicting exact and query operands before workspace access."""
    result = dispatch("artifact_status", payload)
    assert isinstance(result, ViperFailure)
    assert result.code == "invalid_request"


def _annotation_classes(hint: Any) -> set[type]:
    """Expand unions, generics and callable argument lists after alias resolution."""
    target = get_origin(hint) or hint
    found: set[type] = set()
    if inspect.isclass(target) and target.__module__.startswith("viper."):
        found.add(target)
    for arg in hint if isinstance(hint, list) else get_args(hint):
        found.update(_annotation_classes(arg))
    return found


def _public_classes(entry: Any) -> set[type]:
    """Inspect fields, overloads, inherited methods and properties."""
    if get_origin(entry) is not None:
        return _annotation_classes(entry)
    members = [entry]
    if inspect.isclass(entry):
        for name, member in inspect.getmembers_static(entry):
            if name.startswith("_") and name not in {"__init__", "__call__"}:
                continue
            if isinstance(member, property):
                member = member.fget
            if isinstance(member, (classmethod, staticmethod)):
                member = member.__func__
            if inspect.isfunction(member) and member.__module__.startswith("viper."):
                members.append(member)
    # Deferred imports in these modules keep the worker dependency set small.
    imports = {
        artifact_values.__name__: dict(_SavedInput=benchmark._SavedInput),
        cloud.__name__: dict(TransferLimits=TransferLimits),
        runs.__name__: dict(RunRegistration=RunRegistration),
        diagnostics.__name__: dict(
            o=ontology,
            Publication=Publication,
            _Inputs=_Inputs,
            _Values=_Values,
            _Verifier=_Verifier,
        ),
        "viper._metric_access": dict(ArtifactRef=ontology.ArtifactRef),
    }
    # A method's deferred annotations can refer to parameters scoped to its
    # enclosing class. Include inherited parameters for inherited methods.
    parameters = {
        parameter.__name__: parameter
        for owner in (reversed(entry.__mro__) if inspect.isclass(entry) else ())
        for parameter in owner.__type_params__
    }
    classes: set[type] = set()
    for member in members:
        for fn in (member, *get_overloads(member)):
            namespace = {**imports.get(fn.__module__, {}), **parameters}
            hints = get_type_hints(inspect.unwrap(fn), localns=namespace)
            for name, hint in hints.items():
                if not name.startswith("_"):
                    classes.update(_annotation_classes(hint))
    return classes


def test_public_run_operations() -> None:
    """Expose each saved-run operation in its owning module only."""
    for module, name in (
        (execution, "export"),
        (bundles, "verify"),
        (cloud, "publish"),
        (runs, "resolve"),
        (runs, "register_for_publication"),
    ):
        assert callable(getattr(module, name))
    for old in (
        "export_run",
        "verify_run_bundle",
        "promote_run_to_cloud",
        "resolve_run_reference",
        "enroll",
    ):
        assert not hasattr(execution, old)


def test_no_storage_types_in_authoring() -> None:
    """Keep storage implementation types out of calls and directly reached objects."""
    assert not hasattr(authoring, "run_artifact")
    assert not hasattr(authoring, "RunArtifactDraft")
    assert not hasattr(artifact_values, "FileObject")
    assert not hasattr(artifact_values, "ArtifactObject")
    assert not hasattr(artifact_values, "artifact_value")
    assert not hasattr(references, "FileIdentity")
    entry_points = (
        authoring.input,
        artifact,
        authoring.download,
        authoring.stage,
        authoring.plan,
        authoring.experiment,
        authoring.variant,
        authoring.replicate,
        authoring.factor,
        authoring.matrix,
        execution.run,
        execution.run_many,
        execution.stage,
        execution.retry,
        execution.benchmark,
        runs.resolve,
        execution.restore,
        execution.export,
        bundles.verify,
        cloud.publish,
        runs.register_for_publication,
        outputs.output,
        benchmark.benchmark,
        stages.StageContext,
        artifact_values.Readable,
        *(getattr(artifacts, name) for name in artifacts.__all__),
        http.http,
        http.invoke_http,
        http.HttpContext,
        http.HttpResult,
        metrics.metric,
        metrics.measure,
        metrics.select_rows,
        metrics.compile,
        metrics.evaluate,
        metrics.load,
        metrics.audit,
        metrics.MetricHandle,
        catalog.CatalogMeasurement,
        *(getattr(diagnostics, name) for name in diagnostics.__all__),
    )
    forbidden = {artifact_values._FileObject, references._FileIdentity}
    direct: set[type] = set()
    for entry in entry_points:
        assert entry not in forbidden
        classes = _public_classes(entry)
        assert classes.isdisjoint(forbidden), entry
        direct.update(classes)
    for cls in direct:
        assert _public_classes(cls).isdisjoint(forbidden), cls
