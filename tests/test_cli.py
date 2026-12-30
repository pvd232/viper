"""Test VIPER's command-line interface."""

import argparse
import json
import shlex
import struct
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import UTC, datetime, timedelta
from importlib.metadata import version
from io import StringIO
from pathlib import Path
from typing import Literal

import pytest

import viper.cli as cli
import viper.runtime as runtime
from tests.fixtures import catalog_artifact
from viper import _subprocess as subprocess
from viper import ontology as o
from viper import publication
from viper.api import (
    REQUEST_REGISTRY,
    ArtifactQuery,
    CatalogScanSuccess,
    LineageSuccess,
    Response,
    ViperFailure,
    dispatch,
    result_json_bytes,
)
from viper.artifact_values import ArtifactPointer
from viper.catalog import (
    Catalog,
    CatalogArtifact,
    CatalogFile,
    CatalogMeasurement,
    CatalogPage,
    CatalogResult,
    CatalogRun,
    CatalogScanResult,
)
from viper.cli import (
    CLI_OPERATION_REGISTRY,
    CliParseError,
    _operation_and_payload,
    build_parser,
    main,
)
from viper.evidence import VerificationError
from viper.inspection import LineageEdge, LineageNode, RunLineage
from viper.journal import DurableJournal
from viper.mcp import tool_registry
from viper.publication import MetricCitation, Paper, ResultCitation
from viper.references import CallableRef
from viper.serialization import document_digest
from viper.storage import ArtifactStore


class _Distribution:
    """Supply installed-distribution metadata for CLI diagnosis tests."""

    def __init__(self, version: str, root: Path) -> None:
        self.metadata = {"Name": "cffi"}
        self.version = version
        self.root = root

    def locate_file(self, path: str) -> Path:
        """Resolve a package-relative path below the test installation root."""
        return self.root / path


def test_env_doctor_reports_active_interpreter(
    monkeypatch,
    capsys,
    tmp_path: Path,
) -> None:
    """Return a structured healthy report without starting a run."""
    root = tmp_path / "site-packages"
    monkeypatch.setattr(
        runtime.importlib.metadata,
        "distributions",
        lambda: (_Distribution("1.17.0", root),),
    )
    monkeypatch.setattr(runtime.sys, "executable", str(tmp_path / "bin/python"))
    monkeypatch.setattr(runtime.sys, "path", [str(root)])

    status = main(["--json", "env", "check"])
    result = json.loads(capsys.readouterr().out)

    assert status == 0
    assert result["status"] == "ok"
    assert result["operation"] == "env_doctor"
    assert runtime.PythonEnvironmentDiagnosis.model_validate(result["result"]).healthy
    assert result["result"]["interpreter"] == str(tmp_path / "bin/python")


def test_env_doctor_fails_with_duplicate_distribution_evidence(
    monkeypatch,
    capsys,
    tmp_path: Path,
) -> None:
    """Return every conflicting installation and a nonzero CLI status."""
    roots = (tmp_path / "first-site", tmp_path / "second-site")
    monkeypatch.setattr(
        runtime.importlib.metadata,
        "distributions",
        lambda: (
            _Distribution("1.16.0", roots[0]),
            _Distribution("1.17.0", roots[1]),
        ),
    )
    monkeypatch.setattr(runtime.sys, "executable", str(tmp_path / "bin/python"))
    monkeypatch.setattr(runtime.sys, "path", [str(root) for root in roots])
    expected = runtime.diagnose_python_env().model_dump(mode="json")

    status = main(["--json", "env", "check"])
    result = json.loads(capsys.readouterr().out)
    diagnosis = result["details"]["diagnosis"]

    assert status == 1
    assert result["status"] == "error"
    assert result["code"] == "execution_failed"
    assert result["operation"] == "env_doctor"
    assert diagnosis == expected
    decoded = runtime.PythonEnvironmentDiagnosis.model_validate(diagnosis)
    assert not decoded.healthy
    assert diagnosis["interpreter"] == str(tmp_path / "bin/python")
    assert diagnosis["search_paths"] == [str(root) for root in roots]
    assert set(decoded.conflicts) == {"cffi"}
    assert {item.version for item in decoded.conflicts["cffi"]} == {
        "1.16.0",
        "1.17.0",
    }
    assert {str(item.root) for item in decoded.conflicts["cffi"]} == {
        str(root) for root in roots
    }


def test_env_doctor_fails_when_no_distributions_are_installed(
    monkeypatch,
    capsys,
) -> None:
    """Expose the existing empty-environment rejection through the doctor."""
    monkeypatch.setattr(runtime.importlib.metadata, "distributions", lambda: ())

    status = main(["--json", "env", "check"])
    result = json.loads(capsys.readouterr().out)

    assert status == 1
    diagnosed = runtime.PythonEnvironmentDiagnosis.model_validate(
        result["details"]["diagnosis"]
    )
    assert diagnosed.violations == ("no_distributions",)


def test_mcp_stdio_requires_explicit_execution_access(
    monkeypatch, tmp_path: Path
) -> None:
    """Start MCP in read mode unless the caller explicitly selects execution."""
    calls = []
    monkeypatch.setattr(
        "viper.mcp.serve_stdio", lambda root, access: calls.append((root, access))
    )

    assert main(["mcp"]) == 0
    assert calls[-1] == (None, "read")
    assert main(["mcp", "--root", str(tmp_path)]) == 0
    assert calls[-1] == (tmp_path, "read")
    assert main(["mcp", "--root", str(tmp_path), "--access", "execute"]) == 0
    assert calls[-1] == (tmp_path, "execute")


class CommandLineTests(unittest.TestCase):
    """Verify command dispatch through public authoring and validation paths."""

    def test_validate_stage_command_loads_active_example(self) -> None:
        """Validate one canonical stage file and report its stage kind."""
        path = Path(__file__).parent / "data/download_stage.yaml"
        output = StringIO()

        with redirect_stdout(output):
            status = main(["validate", "stage", str(path)])

        self.assertEqual(status, 0)
        self.assertEqual(json.loads(output.getvalue())["stage_kind"], "download")

    def test_cli_json_success_contract(self) -> None:
        """Emit one JSON success document on standard output."""
        process = subprocess.run(
            [sys.executable, "-m", "viper.cli", "--json", "capabilities"],
            check=False,
            capture_output=True,
        )

        self.assertEqual(process.returncode, 0)
        self.assertEqual(process.stderr, b"")
        self.assertEqual(json.loads(process.stdout)["status"], "ok")

    def test_cli_json_failure_contract(self) -> None:
        """Emit one JSON parsing failure with a nonzero exit status."""
        process = subprocess.run(
            [sys.executable, "-m", "viper.cli", "--json", "unknown"],
            check=False,
            capture_output=True,
        )

        self.assertEqual(process.returncode, 1)
        self.assertEqual(process.stderr, b"")
        failure = json.loads(process.stdout)
        self.assertEqual(failure["origin"], "cli")
        self.assertEqual(failure["operation"], None)

    def test_removed_impact_command_is_not_registered(self) -> None:
        """Reject the extracted source-impact command group at the parser boundary."""
        process = subprocess.run(
            [sys.executable, "-m", "viper.cli", "--json", "impact"],
            check=False,
            capture_output=True,
        )

        self.assertEqual(process.returncode, 1)
        failure = json.loads(process.stdout)
        self.assertEqual(failure["origin"], "cli")
        self.assertEqual(failure["operation"], None)

    def test_preflight_failure_uses_nonzero_exit_status(self) -> None:
        """Return a failing exit status when plan checks find an invalid path."""
        process = subprocess.run(
            [
                sys.executable,
                "-m",
                "viper.cli",
                "--json",
                "plan",
                "check",
                "missing/spec.yaml",
            ],
            check=False,
            capture_output=True,
        )

        self.assertEqual(process.returncode, 1)
        self.assertEqual(process.stderr, b"")
        result = json.loads(process.stdout)
        self.assertEqual(result["status"], "ok")
        self.assertIn(
            "failure", [check["status"] for check in result["result"]["checks"]]
        )

    def test_execute_benchmark_command_routes_to_application(self) -> None:
        """Return one typed document failure for missing benchmark inputs."""
        process = subprocess.run(
            [
                sys.executable,
                "-m",
                "viper.cli",
                "--json",
                "benchmark",
                "execute",
                "missing/resolved.yaml",
            ],
            check=False,
            capture_output=True,
        )

        self.assertEqual(process.returncode, 1)
        result = json.loads(process.stdout)
        self.assertEqual(result["operation"], "execute_benchmark")
        self.assertEqual(result["code"], "not_found")

    def test_status_command_reads_attempt_journal(self) -> None:
        """Return one attempt's latest durable state through the JSON command."""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "journal.jsonl"
            DurableJournal(path).append(
                "allocated",
                "attempt allocated",
                recorded_at=datetime(2026, 8, 22, tzinfo=UTC),
            )
            process = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "viper.cli",
                    "--json",
                    "run",
                    "progress",
                    str(path),
                ],
                check=False,
                capture_output=True,
            )

        self.assertEqual(process.returncode, 0)
        result = json.loads(process.stdout)
        self.assertEqual(result["result"]["state"], "allocated")
        self.assertNotIn("next_states", result["result"])

    def test_init_command_generates_project(self) -> None:
        """Infer the package from the directory and accept an explicit override."""
        with tempfile.TemporaryDirectory() as directory:
            for name, options, expected in (
                ("My-Project", [], "my_project"),
                ("other-project", ["--package", "sample_project"], "sample_project"),
            ):
                with self.subTest(name=name):
                    target = Path(directory) / name
                    process = subprocess.run(
                        [
                            sys.executable,
                            "-m",
                            "viper.cli",
                            "--json",
                            "init",
                            str(target),
                            *options,
                        ],
                        check=False,
                        capture_output=True,
                    )
                    self.assertEqual(process.returncode, 0, process.stderr)
                    result = json.loads(process.stdout)
                    self.assertEqual(result["operation"], "init_workspace")
                    self.assertTrue(
                        (target / f"src/{expected}/stages/train.py").is_file()
                    )

    def test_init_defaults_to_current_directory(self) -> None:
        """Initialize both the implicit and explicit current directory in place."""
        with tempfile.TemporaryDirectory() as directory:
            for name, options in (
                ("implicit-project", []),
                ("explicit-project", ["."]),
            ):
                with self.subTest(name=name):
                    root = Path(directory) / name
                    root.mkdir()
                    marker = root / "existing.txt"
                    marker.write_text("preserve")
                    completed = subprocess.run(
                        [sys.executable, "-m", "viper.cli", "--json", "init", *options],
                        cwd=root,
                        capture_output=True,
                        check=False,
                    )
                    self.assertEqual(completed.returncode, 0, completed.stderr)
                    self.assertTrue((root / "viper.toml").is_file())
                    self.assertTrue(
                        (
                            root / "src" / name.replace("-", "_") / "__init__.py"
                        ).is_file()
                    )
                    self.assertEqual(marker.read_text(), "preserve")


@pytest.mark.parametrize(
    "argv,required",
    (
        (["plan", "check", "spec.yaml"], False),
        (["run", "spec.yaml"], False),
        (["stage", "spec.yaml"], False),
        (["stage", "freeze", "spec.yaml"], False),
        (["retry", "spec.yaml"], False),
        (["run", "many", "spec.yaml"], False),
        (["benchmark", "execute", "run.yaml"], False),
        (["run", "export", "run.yaml", "bundle"], True),
        (["catalog", "rebuild", "run.yaml"], True),
        (["knowledge", "journal", "run.yaml"], True),
        (["run", "compare", "left.yaml", "right.yaml"], True),
        (["verify", "run", "run.yaml"], True),
        (["verify", "benchmark", "benchmark.yaml"], True),
        (["verify", "pointer", "pointer.yaml"], True),
        (["export", "pointer", "run.yaml", "train.model"], False),
        (["run", "trace", "run.yaml"], True),
    ),
)
def test_source_approval_options_preserve_required_and_optional_fields(
    argv: list[str],
    required: bool,
) -> None:
    """Pass only explicitly approved repository URLs through the CLI."""
    approvals = ["https://example.test/a", "https://example.test/b"]
    parser = build_parser()
    operation, payload = _operation_and_payload(
        parser.parse_args([*argv, "--trust", approvals[0], "--trust", approvals[1]])
    )
    model = REQUEST_REGISTRY[operation]
    assert model.validate_python(payload)["trusted_source_repositories"] == frozenset(
        approvals
    )
    if required:
        assert main(["--json", *argv]) != 0
    else:
        operation, payload = _operation_and_payload(parser.parse_args(argv))
        assert "trusted_source_repositories" not in payload
        assert (
            model.validate_python(payload)["trusted_source_repositories"] == frozenset()
        )


def test_stage_authoring_cli_preserves_named_input_selections() -> None:
    """Translate short and explicit producer selectors into the typed request."""
    parser = build_parser()
    operation, payload = _operation_and_payload(
        parser.parse_args(
            [
                "stage",
                "freeze",
                "stage.yaml",
                "--input",
                "model",
                "resolved.yaml",
                "--input",
                "prior",
                "resolved.yaml",
                "train",
                "model",
                "--output",
                "predictions",
            ]
        )
    )
    request = REQUEST_REGISTRY[operation].validate_python(payload)
    assert operation == "freeze_stage_plan"
    assert request["stage_spec"] == Path("stage.yaml")
    assert request["output"] == "predictions"
    assert [
        (item.name, item.run_path, item.stage_id, item.artifact_name)
        for item in request["inputs"]
    ] == [
        ("model", Path("resolved.yaml"), None, None),
        ("prior", Path("resolved.yaml"), "train", "model"),
    ]
    with pytest.raises(CliParseError):
        parser.parse_args(["stage", "freeze", "stage.yaml", "--input", "model"])


def test_artifact_filter_flags_share_the_typed_query() -> None:
    """Combine repeatable simple filters with distinct advanced query fields."""
    parsed = build_parser().parse_args(
        [
            "catalog",
            "artifacts",
            "atlas",
            "cell_qc",
            "--stage",
            "prepare",
            "--run",
            "01ARZ3NDEKTSV4RRFFQ69G5FAV",
            "--role",
            "train",
            "--limit",
            "7",
            "--query",
            '{"experiment_id":"example","cursor":"page"}',
        ]
    )
    operation, payload = _operation_and_payload(parsed)
    request = REQUEST_REGISTRY[operation].validate_python(payload)
    assert isinstance(request["query"], ArtifactQuery)
    assert request["query"].model_dump(exclude_defaults=True) == {
        "artifact_names": ("atlas", "cell_qc"),
        "stage_ids": ("prepare",),
        "run_ids": ("01ARZ3NDEKTSV4RRFFQ69G5FAV",),
        "data_roles": ("train",),
        "limit": 7,
        "cursor": "page",
        "experiment_id": "example",
        "newest_first": True,
    }


@pytest.mark.parametrize(
    "flag,field,value",
    [
        ("", "artifact_names", "atlas"),
        ("--stage", "stage_ids", "prepare"),
        ("--run", "run_ids", "01ARZ3NDEKTSV4RRFFQ69G5FAV"),
        ("--role", "data_roles", "train"),
        ("--limit", "limit", "1"),
        ("--offset", "cursor", "1"),
    ],
)
@pytest.mark.parametrize("command", ["catalog artifacts", "catalog locate"])
def test_artifact_query_conflicts_are_typed_cli_errors(
    capsys, flag, field, value, command
) -> None:
    """Reject overlapping representations while preserving one JSON document."""
    status = main(
        [
            "--json",
            *command.split(),
            *([flag] if flag else []),
            value,
            "--query",
            json.dumps({field: value}),
        ]
    )
    captured = capsys.readouterr()
    result = json.loads(captured.out)
    assert status == 1
    assert result["origin"] == "cli"
    assert result["code"] == "invalid_request"
    assert field in result["message"]
    assert captured.err == ""


def test_artifact_listing_is_readable_and_json_stays_exact(
    tmp_path, monkeypatch, capsys
) -> None:
    """Use full run IDs and dates in human output; preserve the typed JSON result."""
    selected = catalog_artifact(tmp_path)
    other_id = "01ARZ3NDEKTSV4RRFFQ69G5FAW"
    catalog_artifact(tmp_path, run_id=other_id)
    calls = []

    def observed(operation, payload):
        calls.append(operation)
        return dispatch(operation, payload)

    monkeypatch.setattr(cli, "dispatch", observed)
    arguments = [
        "catalog",
        "artifacts",
        "--root",
        str(tmp_path),
        "--run",
        selected.run_id,
    ]
    assert main(arguments) == 0
    human = capsys.readouterr()
    assert "ARTIFACT" in human.out and "COMPLETED (UTC)" in human.out
    assert selected.run_id in human.out and other_id not in human.out
    assert "2026-01-01T00:00:00Z" in human.out
    assert "14 B" in human.out
    assert "EXPERIMENT PATH" in human.out
    assert Path(selected.run.stored_at.path).parts[0] in human.out
    assert calls == ["search_artifacts", "search_runs"]
    assert human.err == ""

    calls.clear()
    expected = dispatch(
        "search_artifacts",
        {
            "root": tmp_path,
            "query": {"run_ids": [selected.run_id], "newest_first": True, "limit": 20},
        },
    )
    assert main(["--json", *arguments]) == 0
    assert capsys.readouterr().out.encode() == result_json_bytes(expected)
    assert calls == ["search_artifacts"]


def test_catalog_browser_recent_exact_and_paginated(tmp_path, capsys) -> None:
    """Browse by completion time rather than label, then resolve exact references."""
    old = catalog_artifact(
        tmp_path,
        run_id="01ARZ3NDEKTSV4RRFFQ69G5FAW",
        artifact_name="old",
        completed_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    new = catalog_artifact(
        tmp_path,
        artifact_name="new",
        completed_at=datetime(2026, 1, 3, tzinfo=UTC),
    )
    command = ["catalog", "--root", str(tmp_path)]
    assert main([*command, "--limit", "1"]) == 0
    output = capsys.readouterr().out
    assert new.run_id in output and old.run_id not in output
    continuation = shlex.split(output.split("Next page: ", 1)[1].strip())
    assert continuation[0] == "viper" and continuation[-2:] == ["--offset", "1"]
    assert main(continuation[1:]) == 0
    assert old.run_id in capsys.readouterr().out
    assert main([*command, "--since", "2026-01-02T00:00:00Z"]) == 0
    output = capsys.readouterr().out
    assert new.run_id in output and old.run_id not in output
    assert main([*command, new.run.stored_at.path]) == 0
    output = capsys.readouterr().out
    assert new.run.stored_at.path in output
    assert "source:" in output and old.run_id not in output
    member = new.files[0].file
    for selector in ("new", member.path, str(tmp_path / member.path), member.sha256):
        assert main([*command, selector, "--details"]) == 0
        output = capsys.readouterr().out
        assert member.sha256 in output and old.run_id not in output
    assert main([*command, "--kind", "bundle"]) == 0
    assert "No matching artifacts" in capsys.readouterr().out
    assert main([*command, "--since", "banana"]) == 1
    assert "--since requires" in capsys.readouterr().err


def test_catalog_dates_and_tag_crud(tmp_path, capsys) -> None:
    """Calendar bounds and tag intersections share the verified run selection."""
    today = cli._catalog_day("today")
    start = cli._midnight(today)
    end = cli._midnight(today + timedelta(days=1))
    older = catalog_artifact(
        tmp_path,
        run_id="01ARZ3NDEKTSV4RRFFQ69G5FAW",
        artifact_name="old",
        completed_at=start - timedelta(seconds=1),
    )
    first = catalog_artifact(tmp_path, artifact_name="first", completed_at=start)
    later = catalog_artifact(
        tmp_path,
        run_id="01ARZ3NDEKTSV4RRFFQ69G5FAX",
        artifact_name="later",
        completed_at=end,
    )
    command = ["catalog"]
    root = ["--root", str(tmp_path)]

    def invoke(*args: str) -> str:
        assert main([*command, *args, *root]) == 0
        return capsys.readouterr().out

    def run_ids(*args: str) -> set[str]:
        result = invoke("runs", *args, "--json")
        return {row["run_id"] for row in json.loads(result)["result"]["items"]}

    assert run_ids("--date", "today") == {first.run_id}
    assert run_ids("--since", "yesterday", "--until", "today") == {older.run_id}
    assert (
        run_ids(
            "--date",
            today.isoformat(),
            "--since",
            (start + timedelta(seconds=1)).isoformat(),
        )
        == set()
    )
    assert "No tags" in invoke("tags")
    assert "paper-prep  1 run" in invoke(
        "tag", "create", "paper-prep", "--date", "today"
    )
    invoke("tag", "add", "paper-prep", later.run_id)
    invoke("tag", "create", "mil", first.run_id)
    assert run_ids("--tag", "paper-prep") == {first.run_id, later.run_id}
    paged = invoke(
        "runs",
        "--tag",
        "paper-prep",
        "--since",
        "today",
        "--until",
        end.isoformat(),
        "--limit",
        "1",
    )
    # The upper bound excludes later and therefore there is no second page.
    assert "Next page" not in paged
    paged = invoke(
        "runs",
        "--tag",
        "paper-prep",
        "--since",
        "today",
        "--until",
        (end + timedelta(days=1)).isoformat(),
        "--limit",
        "1",
    )
    assert (
        f"--since {start.isoformat()} --until {(end + timedelta(days=1)).isoformat()}"
        in paged
    )
    assert paged.startswith("\n")
    assert paged.count("Next page: ") == 1 and "Continue using" not in paged
    continuation = shlex.split(paged.split("Next page: ", 1)[1].strip())
    assert continuation[0] == "viper"
    assert main(continuation[1:]) == 0
    next_output = capsys.readouterr().out
    assert "Next page" not in next_output
    assert first.run_id in next_output
    assert run_ids("--tag", "paper-prep", "--tag", "mil") == {first.run_id}
    assert run_ids("--tag", "paper-prep", "--date", "today") == {first.run_id}
    assert run_ids("--tag", "unknown") == set()
    result = invoke("results", "--tag", "paper-prep", "--date", "today", "--json")
    assert [row["run"]["run_id"] for row in json.loads(result)["result"]["items"]] == [
        first.run_id
    ]
    invoke("tag", "rename", "paper-prep", "paper")
    assert run_ids("--tag", "paper-prep") == set()
    invoke("tag", "remove", "paper", "--date", "today")
    assert run_ids("--tag", "paper") == {later.run_id}
    invoke("tag", "delete", "paper")
    assert run_ids("--tag", "paper") == set()
    assert run_ids() == {older.run_id, first.run_id, later.run_id}
    # The catalog is derived; deleting/recreating it cannot erase editable tags.
    Catalog(tmp_path).path.unlink()
    assert first.run_id in invoke("tags", "--json")
    assert "mil" in invoke("tags")


def test_catalog_tag_rejects_invalid_mutations(tmp_path, capsys) -> None:
    """A failed tag mutation preserves the prior labels and never edits runs."""
    artifact = catalog_artifact(tmp_path)
    command = ["catalog", "tag", "--root", str(tmp_path)]
    assert main([*command, "create", "one", artifact.run_id]) == 0
    assert main([*command, "create", "two"]) == 0
    capsys.readouterr()
    path = tmp_path / ".viper/tags.json"
    original = path.read_bytes()
    for args in (
        ("rename", "one", "two"),
        ("add", "one", "invalid-id"),
        ("create", "../invalid"),
        ("delete", "two", artifact.run_id),
        ("remove", "one"),
    ):
        assert main([*command, *args]) == 1
        assert path.read_bytes() == original
    assert Catalog(tmp_path).runs().items[0].run_id == artifact.run_id


def test_catalog_trace_member_resolves_immutable_reference(
    tmp_path, monkeypatch, capsys
):
    """Trace an exact member while retaining its immutable run and source approval."""
    item = catalog_artifact(tmp_path)
    approval = "https://github.com/example/workspace"
    calls = []

    def observed(operation, payload):
        calls.append((operation, payload))
        if operation != "lineage":
            return dispatch(operation, payload)
        validated = REQUEST_REGISTRY[operation].validate_python(payload)
        assert validated["path"] == item.run
        assert validated["trusted_source_repositories"] == frozenset({approval})
        return LineageSuccess(
            operation="lineage",
            result=RunLineage(
                run_id=item.run_id,
                nodes=(
                    LineageNode(
                        node_id="stage:prepare",
                        kind="stage",
                        implementation=CallableRef(
                            path="src/work.py",
                            symbol="prepare",
                            sha256="a" * 64,
                            bytes=1,
                        ),
                    ),
                    LineageNode(
                        node_id="input:prepare:data",
                        kind="input",
                        path="inputs/data.csv",
                    ),
                    LineageNode(node_id="artifact:prepare:atlas", kind="artifact"),
                    LineageNode(node_id="stage:unrelated", kind="stage"),
                ),
                edges=(
                    LineageEdge(
                        source="input:prepare:data",
                        target="stage:prepare",
                        relation="consumes",
                    ),
                    LineageEdge(
                        source="stage:prepare",
                        target="artifact:prepare:atlas",
                        relation="produces",
                    ),
                ),
            ),
        )

    monkeypatch.setattr(cli, "dispatch", observed)
    assert (
        main(
            [
                "run",
                "trace",
                item.files[0].file.path,
                "--root",
                str(tmp_path),
                "--trust",
                approval,
            ]
        )
        == 0
    )
    output = capsys.readouterr().out
    assert "src/work.py:prepare" in output and "inputs/data.csv" in output
    assert "unrelated" not in output
    assert [operation for operation, _ in calls] == ["search_artifacts", "lineage"]


def test_catalog_canonical_grammar_rejects_retired_spellings(capsys):
    """One command grammar, without aliases or redundant record-type flags."""
    for arguments in (
        ["search-runs"],
        ["catalog", "status"],
        ["catalog", "locate", "--artifact", "atlas"],
        ["status"],
        ["env", "doctor"],
        ["runs"],
        ["catalog-sync"],
        ["catalog-pull"],
        ["catalog", "sync"],
        ["verify", "input", "pointer.yaml"],
        ["export-pointer", "run.yaml"],
        ["artifact-policy"],
        ["lineage", "run.yaml", "--trust", "https://example.test/repo"],
        ["catalog", "--type", "runs"],
        ["run", "trace", "run.yaml", "--trust-source", "https://example.test/repo"],
    ):
        assert main(["--json", *arguments]) == 1
        assert json.loads(capsys.readouterr().out)["code"] == "invalid_request"
    for collection, selector, field in (
        ("artifacts", "atlas", "artifact_names"),
        ("runs", "01ARZ3NDEKTSV4RRFFQ69G5FAV", "run_ids"),
        ("measurements", "loss", "metric_ids"),
        ("benchmarks", "speed", "benchmark_ids"),
    ):
        operation, payload = _operation_and_payload(
            build_parser().parse_args(["catalog", collection, selector])
        )
        assert operation == f"search_{collection}"
        assert payload["query"][field] == ([selector])


def test_artifact_listing_handles_empty_pages_and_pagination(tmp_path, capsys) -> None:
    """Keep empty results clear and make the next catalog page directly usable."""
    selected = catalog_artifact(tmp_path)
    catalog_artifact(tmp_path, artifact_name="cell_qc")
    arguments = ["catalog", "artifacts", "--root", str(tmp_path), "--limit", "1"]
    assert main(arguments) == 0
    first = capsys.readouterr().out
    continuation = shlex.split(first.split("Next page: ", 1)[1].strip())
    assert first.startswith("\n")
    assert "cell_qc" in first and "atlas" not in first
    assert main(continuation[1:]) == 0
    second = capsys.readouterr().out
    assert "atlas" in second and "--offset" not in second
    assert (
        main(
            [
                "catalog",
                "artifacts",
                "missing",
                "--root",
                str(tmp_path),
                "--run",
                selected.run_id,
            ]
        )
        == 0
    )
    assert capsys.readouterr().out == "No matching artifacts.\n"


def test_artifact_completion_lookup_failure_preserves_rows_and_warnings(
    tmp_path, monkeypatch, capsys
) -> None:
    """A failed date lookup preserves the successful artifact page and its warning."""
    selected = catalog_artifact(tmp_path)

    def observed(operation, payload):
        if operation == "search_runs":
            return ViperFailure(
                operation=operation,
                origin="application",
                code="io_failed",
                message="catalog unavailable",
            )
        result = dispatch(operation, payload)
        return result.model_copy(update={"warnings": ("fixture warning",)})

    monkeypatch.setattr(cli, "dispatch", observed)
    assert main(["catalog", "artifacts", "--root", str(tmp_path)]) == 0
    captured = capsys.readouterr()
    assert selected.run_id in captured.out and "unknown" in captured.out
    assert (
        "fixture warning" in captured.err
        and "Completion times unavailable" in captured.err
    )


def test_artifact_status_human_output_distinguishes_policy_and_presence(
    tmp_path, capsys
) -> None:
    """Report a keep preference even when its registered local copy is missing."""
    selected = catalog_artifact(tmp_path, preference="keep", missing=True)
    assert (
        main(
            [
                "catalog",
                "locate",
                "--root",
                str(tmp_path),
                "--run",
                selected.run_id,
                "prepare.atlas",
                "--paths",
            ]
        )
        == 0
    )
    captured = capsys.readouterr()
    assert "Preference: keep; policy: keep" in captured.out
    assert "Local: 0/1" in captured.out and "Local file (missing):" in captured.out
    assert str(tmp_path) in captured.out
    assert captured.err == ""


def test_completion_dates_follow_immutable_records_across_run_pages(
    tmp_path, monkeypatch
) -> None:
    """Join repeated run IDs by immutable record identity, including later pages."""
    item = catalog_artifact(tmp_path)
    first = Catalog(tmp_path).runs().items[0]
    second = first.model_copy(
        update={
            "run": first.run.model_copy(update={"sha256": "d" * 64}),
            "completed_at": datetime(2026, 1, 2, tzinfo=UTC),
        }
    )
    result = Response[Literal["search_artifacts"], CatalogPage[CatalogArtifact]](
        operation="search_artifacts",
        result=CatalogPage[CatalogArtifact](
            items=(
                item,
                item.model_copy(update={"run": second.run}),
            )
        ),
    )
    cursors = []

    def paged(operation, payload):
        assert operation == "search_runs"
        cursor = payload["query"].get("cursor")
        cursors.append(cursor)
        return Response[Literal["search_runs"], CatalogPage[CatalogRun]](
            operation="search_runs",
            result=CatalogPage[CatalogRun](
                items=(first,) if cursor is None else (second,),
                next_cursor="next" if cursor is None else None,
            ),
        )

    monkeypatch.setattr(cli, "dispatch", paged)
    dates, warnings = cli._artifact_completion_times(result, tmp_path)
    assert dates == {
        document_digest(first.run): first.completed_at,
        document_digest(second.run): second.completed_at,
    }
    assert cursors == [None, "next"]
    assert warnings == ()


@pytest.mark.parametrize(
    "arguments",
    [
        ["--keep"],
        ["resolved.yaml", "--run", "01ARZ3NDEKTSV4RRFFQ69G5FAV", "--keep"],
        ["--run", "01ARZ3NDE", "--keep"],
        ["resolved.yaml", "--keep", "--offload"],
    ],
)
def test_artifact_policy_rejects_conflicting_or_incomplete_cli_selectors(
    arguments, capsys
) -> None:
    """Reject invalid mutation selectors and preferences before execution."""
    assert main(["--json", "catalog", "retention", *arguments]) != 0
    result = json.loads(capsys.readouterr().out)
    assert result["code"] == "invalid_request"


def test_artifact_status_filters_show_all_matching_runs_and_cursor(
    tmp_path, capsys
) -> None:
    """Repeat artifact filters without run IDs and retain paging and empty output."""
    first = catalog_artifact(tmp_path)
    second = catalog_artifact(
        tmp_path, run_id="01ARZ3NDEKTSV4RRFFQ69G5FAW", artifact_name="slim_atlas"
    )
    catalog_artifact(tmp_path, artifact_name="cell_qc")
    arguments = [
        "catalog",
        "locate",
        "--root",
        str(tmp_path),
        "atlas",
        "slim_atlas",
    ]
    assert main(arguments) == 0
    output = capsys.readouterr().out
    assert first.artifact_name in output and second.artifact_name in output
    assert "prepare" in output
    assert first.run_id in output and second.run_id in output
    assert "cell_qc" not in output
    assert main([*arguments, "--limit", "1"]) == 0
    output = capsys.readouterr().out
    continuation = shlex.split(output.split("Next page: ", 1)[1].strip())
    first_name = "slim_atlas" if "slim_atlas" in output else "atlas"
    assert main(continuation[1:]) == 0
    second_page = capsys.readouterr().out
    assert ("atlas" if first_name == "slim_atlas" else "slim_atlas") in second_page
    assert (
        first.run_id if first_name == "slim_atlas" else second.run_id
    ) in second_page
    assert main(["catalog", "locate", "absent", "--root", str(tmp_path)]) == 0
    assert capsys.readouterr().out == "No matching artifacts.\n"


def test_artifact_status_rejects_invalid_exact_selector(capsys) -> None:
    """Return a CLI error for malformed qualified selection without a traceback."""
    assert (
        main(
            [
                "--json",
                "catalog",
                "locate",
                "--run",
                "01ARZ3NDEKTSV4RRFFQ69G5FAV",
                "a.b.c",
            ]
        )
        == 1
    )
    assert json.loads(capsys.readouterr().out)["origin"] == "cli"


def test_finalize_cli_rejects_missing_or_invalid_attempt_reference(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Reject missing history and malformed references before any recovery."""
    assert main(["--json", "run", "finalize"]) == 1
    assert json.loads(capsys.readouterr().out)["origin"] == "cli"
    assert main(["--json", "run", "finalize", "{}"]) == 1
    failure = json.loads(capsys.readouterr().out)
    assert failure["operation"] == "finalize_run"
    assert failure["code"] == "invalid_request"


def test_every_cli_argument_has_explanatory_help() -> None:
    """Keep every exposed operand and option discoverable through command help."""
    pending = [build_parser()]
    commands = 0
    while pending:
        parser = pending.pop()
        commands += 1
        for action in parser._actions:
            if isinstance(action, argparse._SubParsersAction):
                pending.extend(action.choices.values())
            else:
                assert isinstance(action.help, str) and action.help.strip(), (
                    parser.prog,
                    action.option_strings or action.dest,
                )
    assert commands > len(CLI_OPERATION_REGISTRY)


def test_local_paper_commands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Run trusted workspace bindings and keep their diagnostics out of JSON."""
    (tmp_path / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
    )
    folder = tmp_path / "paper"
    folder.mkdir()
    bindings = folder / "bindings.py"
    bindings.write_text(
        "from viper.publication import Paper\n"
        "print('local diagnostic')\n"
        "paper = Paper('main.tex')\n"
    )
    monkeypatch.chdir(folder)
    monkeypatch.setattr(
        Paper,
        "build",
        lambda self, *, logo: folder / ("logo.pdf" if logo else "built.pdf"),
    )
    monkeypatch.setattr(Paper, "verify", lambda self: folder / "verified.pdf")
    assert main(["paper", "build"]) == 0
    assert capsys.readouterr().out.strip() == str(folder / "built.pdf")
    assert main(["paper", "build", "--logo"]) == 0
    assert capsys.readouterr().out.strip() == str(folder / "logo.pdf")
    assert main(["--json", "paper", "verify", str(bindings)]) == 0
    output = capsys.readouterr()
    assert "local diagnostic" in output.err
    result = json.loads(output.out)
    assert result["operation"] == "verify_paper"
    assert result["result"] == str(folder / "verified.pdf")
    assert {"build_paper", "verify_paper"}.isdisjoint(
        tool.name for tool in tool_registry("execute")
    )


def test_paper_bindings_reject_nonlocal_or_invalid_files(tmp_path: Path) -> None:
    """Refuse escaped scripts, symlinks, remote URIs and missing Paper instances."""
    root = tmp_path / "project"
    root.mkdir()
    (root / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
    )
    outside = tmp_path / "outside.py"
    marker = tmp_path / "executed"
    outside.write_text(f"from pathlib import Path\nPath({str(marker)!r}).touch()\n")
    (root / "link.py").symlink_to(outside)
    (root / "invalid.py").write_text("paper = 1\n")
    for script in (
        outside,
        "../outside.py",
        "link.py",
        "https://example.org/a.py",
        "invalid.py",
    ):
        failure = dispatch("build_paper", {"bindings": script, "root": root})
        assert isinstance(failure, ViperFailure)
        assert failure.code == "invalid_document"
    assert not marker.exists()


@pytest.mark.parametrize("arguments", [[], ["help"]])
def test_no_arguments_and_help_show_grouped_commands(arguments, capsys) -> None:
    """Expose the complete grouped command list without an error envelope."""
    assert main(arguments) == 0
    captured = capsys.readouterr()
    assert "Artifacts and cloud storage:" in captured.out
    assert "viper save" in captured.out
    assert "Developer tools:" in captured.out
    assert captured.err == ""
    assert "{validate-stage," not in captured.out


def test_version_flag(capsys) -> None:
    """Report the installed version without a workspace command."""
    with pytest.raises(SystemExit) as exited:
        main(["--version"])
    assert exited.value.code == 0
    captured = capsys.readouterr()
    assert captured.out == f"viper {version('viper-provenance')}\n"
    assert captured.err == ""


@pytest.mark.parametrize(
    "arguments",
    [
        ["catalog"],
        ["catalog", "help"],
        ["catalog", "results", "help"],
        ["help", "catalog"],
    ],
)
def test_catalog_help_without_workspace(
    arguments, capsys, monkeypatch, tmp_path
) -> None:
    """Bare catalog and explicit help expose genuine commands without querying."""
    monkeypatch.chdir(tmp_path)
    assert main(arguments) == 0
    out = capsys.readouterr()
    assert "Collections: artifacts, runs, results, measurements, benchmarks" in out.out
    assert "catalog tags" in out.out
    assert "--date" in out.out
    assert out.err == ""


def test_contextual_help_and_human_errors(capsys) -> None:
    """Navigate nested help and give concise syntax errors and useful suggestions."""
    assert main(["help", "paper", "verify"]) == 0
    assert "viper paper verify" in capsys.readouterr().out
    assert main(["saev"]) == 1
    error = capsys.readouterr().err
    assert "Did you mean 'save'?" in error
    assert "Try: viper help" in error
    assert "choose from" not in error
    assert main(["catalog", "restore"]) == 1
    assert "Try: viper help catalog restore" in capsys.readouterr().err


def test_json_flag_after_command_preserves_typed_output(capsys) -> None:
    """Allow the natural flag placement without breaking JSON transport."""
    assert main(["capabilities", "--json"]) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out)["operation"] == "get_capabilities"
    assert captured.err == ""


def test_save_preview_cli_renders_human_and_machine_output(tmp_path, capsys) -> None:
    """Preview a clean configured workspace without queue or provider access."""
    (tmp_path / "viper.toml").write_text(
        "[workspace]\nschema_version = 2\n"
        '[storage]\ndestination = "viper://owner/models"\n'
        '[viper_cloud]\nprovider = "gcs"\nbucket = "test-bucket"\n'
    )
    assert main(["save", "--plan", "--root", str(tmp_path)]) == 0
    assert "Preview only" in capsys.readouterr().out
    assert main(["save", "--plan", "--root", str(tmp_path), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["operation"] == "save"
    assert data["result"]["status"] == "plan"
    assert not (tmp_path / ".viper").exists()


def test_status_defaults_to_workspace_summary(tmp_path, capsys) -> None:
    """Inspect a workspace without supplying a run or using cloud credentials."""
    (tmp_path / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
    )
    assert main(["workspace", "summary", "--root", str(tmp_path)]) == 0
    assert ["Tracked", "0"] in [
        line.split() for line in capsys.readouterr().out.splitlines()
    ]
    assert main(["workspace", "summary", "--root", str(tmp_path), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["operation"] == "workspace_status"
    assert data["result"]["destination"] == "local"


def test_short_catalog_command_supports_common_filters(monkeypatch, capsys) -> None:
    """Map short search names and natural filters into the original typed query."""
    requests = []

    def observe(operation, payload):
        requests.append((operation, payload))
        return cli.SearchRunsSuccess(
            operation="search_runs", result=CatalogPage[CatalogRun](items=())
        )

    monkeypatch.setattr(cli, "dispatch", observe)
    assert (
        main(
            [
                "catalog",
                "runs",
                "--experiment",
                "test",
                "--status",
                "succeeded",
                "--limit",
                "3",
            ]
        )
        == 0
    )
    assert "No matching results" in capsys.readouterr().out
    operation, payload = requests[0]
    assert operation == "search_runs"
    assert payload["query"] == {
        "experiment_id": "test",
        "newest_first": True,
        "statuses": ["succeeded"],
        "limit": 3,
    }


@pytest.mark.parametrize(
    "command", ["verify run", "run trace", "run export", "run compare"]
)
def test_cli_run_selectors_preserve_ids_and_uris(command) -> None:
    """Accept catalog IDs and cloud references as well as local run manifests."""
    run_id = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
    uri = "viper://owner/models@" + "a" * 64 + "/run.yaml"
    options = ["--trust", "https://github.com/example/workspace"]
    if command == "run export":
        options += ["bundle"]
    paths = [run_id, uri] if command == "run compare" else [run_id]
    operation, payload = _operation_and_payload(
        build_parser().parse_args([*command.split(), *paths, *options])
    )
    validated = REQUEST_REGISTRY[operation].validate_python(payload)
    if command == "run compare":
        assert validated["left_path"] == run_id
        assert validated["right_path"] == uri
    else:
        assert (
            validated["resolved_run" if command == "run export" else "path"] == run_id
        )


def test_restore_cli_selects_catalog_run_by_full_id() -> None:
    """Use the identifier returned by viper runs without finding a manifest path."""
    run_id = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
    operation, payload = _operation_and_payload(
        build_parser().parse_args(["catalog", "restore", run_id, "prepare.atlas"])
    )
    validated = REQUEST_REGISTRY[operation].validate_python(payload)
    assert validated["run_reference"].run_id == run_id
    assert validated["artifacts"][0].artifact_name == "atlas"


def test_catalog_positional_selectors_and_experiment_path(tmp_path, capsys) -> None:
    """Expose relative provenance paths without expanding the complete manifest."""
    artifact = catalog_artifact(tmp_path)
    assert main(["catalog", "runs", artifact.run_id, "--root", str(tmp_path)]) == 0
    output = capsys.readouterr().out
    assert "EXPERIMENT PATH" in output
    expected = Path(artifact.run.stored_at.path)
    if expected.parts[0] == "experiments" and "runs" in expected.parts:
        expected = Path(*expected.parts[: expected.parts.index("runs")])
    else:
        expected = expected.parent
    assert str(expected) in output
    assert main(["catalog", "atlas", "cell_qc", "--root", str(tmp_path)]) == 0
    assert artifact.run_id in capsys.readouterr().out
    assert (
        main(["catalog", "locate", "atlas", "--offset", "-1", "--root", str(tmp_path)])
        == 1
    )
    assert "nonnegative" in capsys.readouterr().err


def test_catalog_scan_renders_multiline_receipt(capsys, tmp_path) -> None:
    """Separate every scan counter while preserving machine output."""
    receipt = CatalogScanSuccess(
        operation="catalog_scan",
        result=CatalogScanResult(
            database=tmp_path / "catalog.sqlite3",
            sha256="a" * 64,
            accepted=0,
            rejected=0,
            journal_references=151,
            already_indexed=151,
            terminal_files=170,
            unregistered=("candidate/resolved.yaml",),
            unjournaled=("candidate/resolved.yaml",),
        ),
    )
    assert cli._render(receipt, json_output=False, show_paths=True) == 0
    output = capsys.readouterr().out
    assert "·" not in output
    rows = [line.split() for line in output.splitlines()]
    assert ["Already", "indexed", "151"] in rows
    assert ["Total", "170"] in rows
    assert ["Without", "inventory", "1"] in rows
    assert ["Without", "journal", "reference", "1"] in rows
    assert "candidate/resolved.yaml" in output
    assert cli._render(receipt, json_output=True) == 0
    assert capsys.readouterr().out.encode() == result_json_bytes(receipt)


def test_catalog_continuation_preserves_advanced_filters_and_replaces_cursor(
    tmp_path: Path,
) -> None:
    """A copied command retains its root, filters, and exact date intersection."""
    root = tmp_path / "a workspace"
    args = [
        "catalog",
        "runs",
        "--root",
        str(root),
        "--tag",
        "paper-prep",
        "--query",
        json.dumps(
            {
                "cursor": "old:1",
                "source_commit": "a" * 40,
                "completed_after": "2026-12-22T00:00:00Z",
            }
        ),
        "--since=2026-12-23T00:00:00Z",
        "--limit=2",
    ]
    operation, payload = _operation_and_payload(build_parser().parse_args(args))
    command = cli._next_catalog_page(args, payload["query"], "page:3")
    assert command is not None
    next_operation, next_payload = _operation_and_payload(
        build_parser().parse_args(shlex.split(command)[1:])
    )
    assert operation == next_operation
    assert next_payload["root"] == root
    assert next_payload["query"].pop("cursor").endswith(":3")
    payload["query"].pop("cursor")
    assert payload["query"] == next_payload["query"]
    repeated = cli._next_catalog_page(
        shlex.split(command)[1:], next_payload["query"], "page:5"
    )
    assert repeated is not None
    assert repeated.count("--offset") == 1
    assert repeated.endswith("--offset 5")


def test_selected_results_preview_verified_local_json(tmp_path, capsys, monkeypatch):
    """Inspect small JSON outputs without turning their values into measurements."""
    artifact = catalog_artifact(tmp_path)
    store = ArtifactStore(tmp_path)
    snapshot = store.snapshot({"artifacts/scores.json": b'{"hold":0.632,"tune":0.669}'})
    (member,) = store.snapshot_files(snapshot)
    artifact = artifact.model_copy(
        update={"files": (CatalogFile(snapshot=snapshot, file=member),)}
    )
    run = Catalog(tmp_path).runs().items[0]
    result = CatalogResult(
        run=run,
        outputs=(artifact,),
        latest_measurements=(),
        measurement_count=0,
        benchmarks=(),
    )
    response = cli.SearchResultsSuccess(
        operation="search_results", result=CatalogPage[CatalogResult](items=(result,))
    )
    monkeypatch.setattr(cli, "dispatch", lambda operation, payload: response)
    command = ["catalog", "results", "--root", str(tmp_path)]
    assert main([*command, "--details"]) == 0
    output = capsys.readouterr().out
    assert "JSON artifact:" in output and '"hold": 0.632' in output
    assert output.endswith("\n\n")
    assert main([*command, "--json"]) == 0
    assert capsys.readouterr().out.encode() == result_json_bytes(response)
    assert main(command) == 0
    default = capsys.readouterr().out
    assert "JSON artifact:" not in default
    assert "ARTIFACT VALUES" in default and "atlas.hold=0.632" in default
    assert "MEASUREMENTS" not in default and "LATEST METRICS" not in default
    assert "BENCHMARK" not in default
    assert main(["catalog", "results", run.run_id, "--root", str(tmp_path)]) == 0
    assert "atlas.hold=0.632" in capsys.readouterr().out
    other = tmp_path / "indexed"
    other.mkdir()
    assert main(["catalog", "results", run.run_id, "--root", str(other)]) == 0
    assert "atlas.hold=0.632" in capsys.readouterr().out
    destination = tmp_path / "evidence"
    assert main([*command, "--output", str(destination)]) == 0
    ledger = json.loads((destination / "results.json").read_text())
    receipt = ledger["results"][0]["citations"][0]["json_members"][0]
    assert receipt["status"] == "verified_local"
    assert receipt["content"] == '{"hold":0.632,"tune":0.669}'
    capsys.readouterr()
    for location in store.registry.locations(member):
        (tmp_path / location.path).unlink(missing_ok=True)
    assert main([*command, "--details"]) == 0
    assert "Verified local JSON unavailable." in capsys.readouterr().out


def test_results_export_cites_every_page_without_overwriting(tmp_path, capsys):
    """Export all indexed runs even with a single-row query page."""
    first = catalog_artifact(
        tmp_path, completed_at=datetime.now(UTC) - timedelta(hours=1)
    )
    second = catalog_artifact(
        tmp_path,
        run_id="01ARZ3NDEKTSV4RRFFQ69G5FAW",
        completed_at=datetime.now(UTC) - timedelta(hours=2),
    )
    output = tmp_path / "paper" / "evidence"
    command = [
        "catalog",
        "results",
        "--since",
        "24h",
        "--limit",
        "1",
        "--root",
        str(tmp_path),
        "--output",
        str(output),
    ]
    assert main(command) == 0
    assert "Exported 2 runs" in capsys.readouterr().out
    data = (output / "results.json").read_bytes()
    bibliography = (output / "evidence.bib").read_bytes()
    assert bibliography == b""
    assert not (output / "citations.json").exists()
    results = json.loads(data)["results"]
    assert {row["run"]["run_id"] for row in results} == {first.run_id, second.run_id}
    for row in results:
        citation = ArtifactPointer.model_validate(row["citations"][0]["pointer"])
        assert citation.run.sha256 == row["run"]["run"]["sha256"]
        assert citation.artifact.artifact_name == row["outputs"][0]["artifact_name"]
    assert main(command) == 1
    assert "refusing to replace" in capsys.readouterr().err
    assert (output / "results.json").read_bytes() == data
    assert (output / "evidence.bib").read_bytes() == bibliography
    assert main(["catalog", "runs", "--output", str(output)]) == 1
    assert "--output requires catalog results" in capsys.readouterr().err


def _measured_result(tmp_path: Path, expected: dict[str, float]) -> CatalogResult:
    """Record a named metric and expose the same fields through its catalog row."""
    item = catalog_artifact(tmp_path)
    run = Catalog(tmp_path).runs().items[0]
    store = ArtifactStore(tmp_path)
    with store.transaction(write=True) as records:
        data = records.publish(o.Data(format="text", content=b"input"))
        producer = records.begin_call(
            "metric", "a" * 64, (("x", data),), tuple(expected)
        )
        result = o.Result(
            producer=producer,
            fields=tuple(
                (name, int.from_bytes(struct.pack(">d", value), "big"))
                for name, value in expected.items()
            ),
        )
        reference = records.complete(result)
    (measurement,) = store.resolved_files({"measurement.jsonl": b"fixture\n"})
    row = CatalogMeasurement(
        run=run.run,
        run_id=run.run_id,
        measurement=measurement,
        citation=reference,
        attempt_id=1,
        stage_id="prepare",
        metric_id="pearson_delta",
        value=expected,
        position=0,
        origin="executed",
        measured_at=run.completed_at,
    )
    return CatalogResult(
        run=run,
        outputs=(item,),
        latest_measurements=(row,),
        measurement_count=1,
        benchmarks=(),
    )


def test_citations_bind_exact_numeric_fields_and_definition(tmp_path, monkeypatch):
    """Each citation selects an original numeric word, never a run or guessed value."""
    expected = {"tune": 0.67, "hold": -0.0}
    view = _measured_result(tmp_path, expected)
    reference = view.latest_measurements[0].citation
    store = ArtifactStore(tmp_path)
    entries = publication.citations((view,), root=tmp_path)
    assert len(entries) == 3
    methods = {key: v for key, v in entries.items() if isinstance(v, MetricCitation)}
    values = [v for v in entries.values() if isinstance(v, ResultCitation)]
    assert (
        len(methods) == 1 and "value" not in next(iter(methods.values())).model_dump()
    )
    assert {v.field: v.value.hex() for v in values} == {
        k: v.hex() for k, v in expected.items()
    }
    with store.transaction() as records:
        for v in values:
            v.verify(records)
            assert records.resolve(v.reference) == int.from_bytes(
                struct.pack(">d", expected[v.field]), "big"
            )
            assert v.definition_key in methods
            assert ResultCitation.model_validate_json(v.model_dump_json()) == v
        for method in methods.values():
            method.verify(records)
            assert (
                MetricCitation.model_validate_json(method.model_dump_json()) == method
            )
        for invalid in (
            0.67,
            {"tune": 0.67},
            {"tune": True, "hold": -0.0},
            {"tune": float("nan"), "hold": -0.0},
            {"tune": 0.67, "hold": 0.0},
        ):
            with pytest.raises(ValueError):
                publication._citation_fields(records, reference, invalid)
    bib = "\n".join(v.bibtex() for v in entries.values()).encode()
    assert bib.count(b"@misc{") == 3
    assert b"Value 0.67" in bib and b"Value -0.0" in bib
    assert b"metric definition" in bib
    assert all(len(key) == 11 and key.startswith("vp:") for key in entries)
    monkeypatch.setattr(publication, "_citation_key", lambda ref: "vp:00000000")
    with pytest.raises(VerificationError, match="citation key collision"):
        publication.citations((view,), root=tmp_path)


def test_metric_receipt_only_suppresses_exact_native_duplicate(tmp_path: Path):
    """The same named values are displayed once; unmatched receipts remain visible."""
    row = {
        "metric_id": "pearson_delta",
        "seed": 1,
        "results": {"hold": {"model": 0.63}},
    }
    item = _measured_result(tmp_path, {"seed_1_hold_model": 0.63})
    assert cli._covered_metric_receipt([row], item, "prepare")
    assert not cli._covered_metric_receipt([row], item, "other")
    row["results"]["hold"]["model"] = 0.64
    assert not cli._covered_metric_receipt([row], item, "prepare")
