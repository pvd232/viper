"""Execute documented CLI, configuration, journal, and MCP examples."""

from __future__ import annotations

import importlib.util
import json
import shlex
import shutil
import sys
import tomllib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import anyio
import pytest
from mcp.client import Client
from mcp.client.stdio import StdioServerParameters

from tests._documentation import ROOT, code_blocks
from tests.git_repository import REPOSITORY, run_git
from viper import Artifact, artifact, execution
from viper import _subprocess as subprocess
from viper.artifact_values import ArtifactPointer
from viper.authoring import experiment, plan, replicate, stage, variant
from viper.catalog import catalog
from viper.cli import _operation_and_payload, build_parser, main
from viper.execution.results import RunExecutionResult
from viper.journals import JournalSettings, load_journal_settings, parse_journal
from viper.mcp import call_tool
from viper.outputs import output
from viper.roles import DataRole
from viper.storage import ViperCloudDestination, load_storage_settings


def _blocks(
    request: pytest.FixtureRequest, language: str
) -> Iterator[tuple[str, int, str]]:
    """Read the exact snippets owned by this test's documentation markers."""
    for marker in request.node.iter_markers("documentation"):
        for document, selected_language, indices in marker.args:
            if selected_language == language:
                programs = code_blocks((ROOT / document).read_text(), language)
                for index in indices:
                    yield document, index, programs[index]


def _commands(program: str) -> tuple[list[str], ...]:
    """Preserve shell quoting while joining documented continuation lines."""
    return tuple(
        shlex.split(line)
        for line in program.replace("\\\n", " ").splitlines()
        if line.strip()
    )


def _workspace(root: Path) -> Path:
    """Create an isolated real Git workspace with a local catalog."""
    root.mkdir()
    (root / "viper.toml").write_text(
        "[workspace]\nschema_version = 2\n"
        '[storage]\ndestination = "local"\n'
        "[journals]\nenabled = false\n"
    )
    run_git(root, "init", "--quiet")
    catalog(root=root).rebuild()
    return root


def _cli(arguments: list[str], capsys: pytest.CaptureFixture[str]) -> dict[str, Any]:
    """Execute the actual CLI handler and decode its successful response."""
    capsys.readouterr()
    if "--help" in arguments:
        with pytest.raises(SystemExit) as stopped:
            main(arguments)
        assert stopped.value.code == 0
        assert "usage:" in capsys.readouterr().out
        return {}
    assert main(arguments if "--json" in arguments else ["--json", *arguments]) == 0, (
        capsys.readouterr()
    )
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert payload["status"] == "ok", captured
    return payload


@pytest.fixture
def documented_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[Path, RunExecutionResult]:
    """Execute a tiny committed producer for real CLI and catalog consumers."""
    root = _workspace(tmp_path / "workspace")
    (root / ".gitignore").write_text(".viper/\n__pycache__/\n")
    shutil.copy(ROOT / "uv.lock", root / "uv.lock")
    shutil.copy(ROOT / "pyproject.toml", root / "pyproject.toml")
    source = root / "documentation_command_stages.py"
    source.write_text(
        '"""Small data producer used by documented command consumers."""\n'
        "from viper.artifact_values import _FileObject\n"
        "from viper.config import BuildConfig\n"
        "from viper.stages import StageContext, build\n"
        "def read_bytes(value: _FileObject) -> bytes:\n"
        "    return value.read_bytes()\n"
        "@build(config=BuildConfig)\n"
        "def produce(context: StageContext[BuildConfig]) -> None:\n"
        "    context.outputs['model'].write_bytes(b'{\"weight\": 2.0}\\n')\n"
        "    context.outputs['atlas'].write_bytes(b'atlas-payload\\n')\n"
    )
    run_git(root, "config", "user.name", "VIPER Documentation")
    run_git(root, "config", "user.email", "viper@example.com")
    run_git(root, "remote", "add", "origin", REPOSITORY)
    run_git(root, "add", ".")
    run_git(root, "commit", "--quiet", "-m", "documentation command fixture")
    monkeypatch.chdir(root)
    monkeypatch.syspath_prepend(str(root))
    spec = importlib.util.spec_from_file_location(
        "documentation_command_stages", source
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    prepared = stage(
        module.produce,
        stage_id="download",
        file_access="declared",
        outputs={
            "model": output(
                relative_path="model.json",
                loader=module.read_bytes,
                data_role=DataRole.TRAIN,
            ),
            "atlas": output(
                relative_path="atlas.bin",
                loader=module.read_bytes,
                data_role=DataRole.TRAIN,
            ),
        },
    )
    study = experiment(
        experiment_id="cpu_quickstart",
        variants=(
            variant(
                "baseline",
                stages=(prepared,),
                estimator=prepared.outputs["model"],
            ),
        ),
        replicates=(replicate(seed=7),),
    )
    result = execution.run(plan(experiment=study, reproducibility="relaxed"))
    assert result.status == "succeeded"
    run_git(root, "add", "experiments")
    run_git(root, "commit", "--quiet", "-m", "save documented frozen plan")
    return root, result


@pytest.mark.documentation(
    ("docs/how-to/troubleshooting.md", "bash", (1,)),
    ("docs/reference/api.md", "bash", (0,)),
    ("docs/reference/cli.md", "bash", (8,)),
    ("docs/reference/configuration.md", "bash", (1,)),
    ("docs/reference/protocol.md", "bash", (0, 1)),
)
def test_documented_discovery_commands_execute(
    request: pytest.FixtureRequest,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Run printed help, schema, capabilities, and knowledge CLI commands."""
    root = _workspace(tmp_path / "discovery")
    with (root / "viper.toml").open("w") as config:
        config.write(
            "[workspace]\nschema_version = 2\n"
            '[storage]\ndestination = "viper://researcher/model_runs"\n'
            '[viper_cloud]\nprovider = "gcs"\nbucket = "test-bucket"\n'
        )
    monkeypatch.chdir(root)
    for _, _, program in _blocks(request, "bash"):
        for command in _commands(program):
            assert command.pop(0) == "viper"
            response = _cli(command, capsys)
            if response.get("operation") == "get_schema":
                assert response["name"] == command[-1]
                assert response["json_schema"]
            if response.get("operation") == "search_knowledge":
                assert response["result"]["items"] == []
    assert (root / ".viper/catalog.sqlite3").is_file()


@pytest.mark.documentation(
    ("README.md", "bash", (4,)),
    ("docs/reference/cli.md", "bash", (1, 7)),
    ("docs/reference/configuration.md", "bash", (2,)),
    ("docs/how-to/cloud-storage.md", "bash", (4,)),
)
def test_documented_run_commands_execute(
    request: pytest.FixtureRequest,
    documented_run: tuple[Path, RunExecutionResult],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verify a real run, preflight its saved plan, and change atlas retention."""
    root, result = documented_run
    bindings = {
        "path/to/resolved.yaml": str(result.path),
        "path/to/spec.yaml": str(result.path.with_name("spec.yaml")),
        "RUN_PATH": str(result.path),
        "RUN_ID": str(result.run_id),
        "https://github.com/example/my-workspace": REPOSITORY,
        "https://github.com/example/workspace": REPOSITORY,
    }
    for _, _, program in _blocks(request, "bash"):
        for command in _commands(program):
            assert command.pop(0) == "viper"
            response = _cli([bindings.get(value, value) for value in command], capsys)
            if response["operation"] == "verify_run":
                assert response["run_id"] == result.run_id
            elif response["operation"] == "preflight":
                assert all(
                    c["status"] != "failure" for c in response["result"]["checks"]
                )
            elif response["operation"] == "artifact_policy":
                preference = next(
                    value.removeprefix("--")
                    for value in command
                    if value in {"keep", "offload", "inherit"}
                )
                assert response["preference"] == preference
                assert response["artifact"] == {
                    "stage_id": "download",
                    "artifact_name": "atlas",
                }
            elif response["operation"] == "artifact_status":
                observed = response["result"]["items"][0]
                assert observed["preference"] == "inherit"
                assert observed["artifact"]["run_id"] == result.run_id
                assert observed["artifact"]["artifact_name"] == "atlas"
    parser = build_parser()
    for command_name in ("catalog artifacts", "catalog locate", "catalog retention"):
        with pytest.raises(SystemExit) as exited:
            parser.parse_args([*command_name.split(), "--help"])
        assert exited.value.code == 0
        help_output = capsys.readouterr().out
        examples = [
            shlex.split(line.strip())
            for line in help_output.splitlines()
            if line.strip().startswith("viper ")
        ]
        assert examples, command_name
        for example in examples:
            assert example.pop(0) == "viper"
            arguments = [
                {
                    **bindings,
                    "control_programs": "atlas",
                    "experiments/.../resolved.yaml": str(result.path),
                    "REPOSITORY": REPOSITORY,
                }.get(value, value)
                for value in example
            ]
            # Catalog help also includes generic collection queries and a trace.
            if command_name == "catalog artifacts":
                parser.parse_args(arguments)
                continue
            assert main(arguments) == 0
            captured = capsys.readouterr()
            assert captured.err == ""
            if "--json" in arguments:
                assert json.loads(captured.out)["status"] == "ok"
            elif arguments[:2] == ["catalog", "retention"]:
                assert "Artifact policy" in captured.out and "atlas" in captured.out
            else:
                assert str(result.run_id) in captured.out
                assert "atlas" in captured.out

    atlas = artifact(result.reference, "atlas", stage="download", root=root)
    assert isinstance(atlas, Artifact)
    assert atlas.read_bytes() == b"atlas-payload\n"


@pytest.mark.documentation(
    ("docs/how-to/catalog-knowledge-mcp.md", "json", (0, 1)),
    ("docs/reference/agents.md", "json", (1, 2, 3)),
)
def test_documented_json_requests_use_real_mcp_handlers(
    request: pytest.FixtureRequest,
    documented_run: tuple[Path, RunExecutionResult],
) -> None:
    """Execute copied catalog and status requests against a completed run."""
    root, run = documented_run
    for document, index, program in _blocks(request, "json"):
        arguments = json.loads(program)
        if document.endswith("catalog-knowledge-mcp.md"):
            operation = "search_knowledge"
        else:
            operation = {1: "search_runs", 2: "search_artifacts", 3: "status"}[index]
        if operation == "status":
            arguments["run_id"] = run.run_id
        response = call_tool(root, "read", operation, arguments)
        assert not response.is_error, response.content
        payload = response.structured_content
        assert payload is not None
        if operation == "search_runs":
            assert [item["run_id"] for item in payload["result"]["items"]] == [
                run.run_id
            ]
        elif operation == "search_artifacts":
            assert [item["artifact_name"] for item in payload["result"]["items"]] == [
                "model"
            ]
        elif operation == "status":
            assert payload["result"]["state"] == "terminal"
            journal_path = Path(payload["result"]["path"])
            assert journal_path.is_relative_to(root)
            assert run.run_id in journal_path.parts
            assert journal_path.is_file()
        else:
            assert payload["result"]["items"] == []


@pytest.mark.documentation(("docs/reference/agents.md", "json", (0,)))
def test_documented_mcp_server_configuration_starts_a_real_server(
    tmp_path: Path,
) -> None:
    """Launch the documented JSON server command with temporary path bindings."""
    root = _workspace(tmp_path / "mcp")
    configuration = json.loads(
        code_blocks((ROOT / "docs/reference/agents.md").read_text(), "json")[0]
    )["mcpServers"]["viper"]
    command = configuration["command"].replace(
        "/absolute/path/to/viper/.venv/bin/python", sys.executable
    )
    arguments = [
        value.replace("/absolute/path/to/workspace", str(root))
        for value in configuration["args"]
    ]

    async def exercise() -> None:
        """Read actual server capabilities through the documented transport."""
        server = StdioServerParameters(command=command, args=arguments, cwd=root)
        async with Client(server, read_timeout_seconds=30) as client:
            capabilities = await client.call_tool("get_capabilities", {})
            assert not capabilities.is_error
            payload = capabilities.structured_content
            assert payload is not None
            assert "search_runs" in payload["operations"]
            assert "run" not in payload["operations"]

    anyio.run(exercise)


@pytest.mark.documentation(
    ("docs/how-to/cloud-storage.md", "toml", (0, 1)),
    ("docs/reference/api.md", "toml", (0,)),
    ("docs/reference/configuration.md", "toml", (0,)),
)
def test_documented_storage_configuration_loads(
    request: pytest.FixtureRequest, tmp_path: Path
) -> None:
    """Apply each printed storage configuration through the real settings loader."""
    root = _workspace(tmp_path / "storage")
    for _, _, program in _blocks(request, "toml"):
        values = tomllib.loads(program)
        prefix = "" if "workspace" in values else "[workspace]\nschema_version = 2\n"
        (root / "viper.toml").write_text(prefix + program)
        settings = load_storage_settings(root)
        expected = values["storage"]
        assert settings.offload == expected.get("offload", False)
        if expected["destination"] == "local":
            assert settings.destination == "local"
        else:
            owner, workspace = (
                expected["destination"].removeprefix("viper://").split("/")
            )
            assert settings.destination == ViperCloudDestination(
                owner=owner, workspace=workspace
            )
            assert settings.repository is not None
            actual = settings.repository.model_dump(mode="json")
            for key, value in values["viper_cloud"].items():
                assert actual[key] == value


@pytest.mark.documentation(("docs/how-to/journals.md", "toml", (0, 1)))
def test_documented_journal_configuration_loads(
    request: pytest.FixtureRequest, tmp_path: Path
) -> None:
    """Apply both journal configurations and preserve their operational settings."""
    root = _workspace(tmp_path / "journals")
    for _, _, program in _blocks(request, "toml"):
        (root / "viper.toml").write_text(
            '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
            + program
        )
        assert load_journal_settings(root) == JournalSettings.model_validate(
            tomllib.loads(program)["journals"]
        )


@pytest.mark.documentation(("docs/how-to/journals.md", "markdown", (0,)))
def test_documented_journal_template_preserves_its_scientific_fields() -> None:
    """Parse the printed journal and retain observation links and exact text spans."""
    program = code_blocks((ROOT / "docs/how-to/journals.md").read_text(), "markdown")[0]
    raw = program.encode()
    passages = parse_journal(raw)
    assert [passage.kind for passage in passages] == [
        "hypothesis",
        "note",
        "note",
        "observation",
        "decision",
    ]
    _, provenance, methods, observation, decision = passages
    assert provenance.section == "Inputs and provenance"
    assert provenance.fields["run_id"] and provenance.fields["inputs"]
    assert methods.fields["baseline"] and methods.fields["candidate"]
    assert observation.fields["id"] == "obs-final-loss"
    assert observation.fields["metric"] == "training_mse"
    assert observation.fields["epoch"] == "20"
    assert decision.fields["supports"] == observation.fields["id"]
    for passage in passages:
        assert raw[passage.byte_start : passage.byte_end] == passage.text.encode()


@pytest.mark.documentation(("docs/releases/0.7.2.md", "bash", (0,)))
def test_artifact_policy_replaces_the_historical_retain_command(
    request: pytest.FixtureRequest, capsys: pytest.CaptureFixture[str]
) -> None:
    """Reject the retired spelling and map its replacement to the renamed API."""
    for _, _, program in _blocks(request, "bash"):
        for command in _commands(program):
            assert command[:2] == ["viper", "retain"]
            assert main(["--json", *command[1:]]) == 1
            assert json.loads(capsys.readouterr().out)["code"] == "invalid_request"
            arguments = build_parser().parse_args(
                ["catalog", "retention", "resolved.yaml", "atlas", "keep"]
            )
            operation, payload = _operation_and_payload(arguments)
            assert operation == "artifact_policy"
            assert payload["path"] == Path("resolved.yaml")
            assert payload["artifact"] == "atlas"
            assert payload["preference"] == "keep"


@pytest.mark.documentation(("docs/reference/cli.md", "bash", (5, 6)))
def test_export_pointer_round_trip_from_real_run(
    documented_run: tuple[Path, RunExecutionResult],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Export and verify the reference to an actual completed producer."""
    root, run = documented_run
    snippets = code_blocks((ROOT / "docs/reference/cli.md").read_text(), "bash")
    export, _, destination = snippets[5].partition(" > ")
    command = shlex.split(
        export.replace("RUN_ID", str(run.run_id)).replace(
            "train.model", "download.model"
        )
    )[1:]
    assert main(command) == 0
    raw = capsys.readouterr().out
    pointer = ArtifactPointer.model_validate_json(raw)
    original = artifact(run.reference, "model", stage="download")
    assert pointer == original.pointer
    exported = root / destination.strip()
    exported.parent.mkdir(exist_ok=True)
    exported.write_text(raw)
    reloaded = artifact(ArtifactPointer.model_validate_json(exported.read_text()))
    assert reloaded == original
    assert reloaded.read_bytes() == b'{"weight": 2.0}\n'

    verify = shlex.split(
        snippets[6].replace("https://github.com/example/workspace", REPOSITORY)
    )[1:]
    assert main(["--json", *verify]) == 0
    assert json.loads(capsys.readouterr().out)["result"] == 1
    data = json.loads(raw)
    data["artifact"]["artifact_name"] = "absent"
    exported.write_text(json.dumps(data))
    assert (
        main(["--json", "verify", "pointer", str(exported), "--trust", REPOSITORY]) == 1
    )
    assert json.loads(capsys.readouterr().out)["code"] == "verification_failed"


@pytest.mark.documentation(
    ("docs/how-to/journals.md", "bash", (2,)),
    ("docs/how-to/journals.md", "markdown", (1,)),
)
def test_documented_journal_math(tmp_path: Path) -> None:
    """Pass the printed math through the exact documented CLI."""
    guide = (ROOT / "docs/how-to/journals.md").read_text()
    command = shlex.split(code_blocks(guide, "bash")[2])
    path = tmp_path / command[-1]
    path.parent.mkdir(parents=True)
    path.write_text(code_blocks(guide, "markdown")[1])
    subprocess.run([sys.executable, *command[1:]], cwd=tmp_path, check=True)


@pytest.mark.documentation(("docs/reference/cli.md", "bash", (2,)))
def test_documented_save_plan_executes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Execute the exact printed nonmutating save preview."""
    (tmp_path / "viper.toml").write_text(
        "[workspace]\nschema_version = 2\n"
        '[storage]\ndestination = "viper://owner/models"\n'
        '[viper_cloud]\nprovider = "gcs"\nbucket = "test-bucket"\n'
    )
    monkeypatch.chdir(tmp_path)
    markdown = (ROOT / "docs/reference/cli.md").read_text()
    commands = _commands(code_blocks(markdown, "bash")[2])
    preview = next(
        command
        for command in commands
        if command[:2] == ["viper", "save"] and "--plan" in command
    )
    assert main(preview[1:]) == 0
    assert "Preview only" in capsys.readouterr().out
    assert not (tmp_path / ".viper").exists()
