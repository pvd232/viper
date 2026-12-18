"""Exercise documented shell requests at isolated external-process boundaries."""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tomllib
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pytest
from _pytest.config import get_config
from packaging.requirements import Requirement
from packaging.utils import parse_wheel_filename

from tests._documentation import ROOT, code_blocks
from tools import build_test_impact_graph, select_impacted_tests, select_unittest_tests
from viper import _subprocess as subprocess
from viper.api import OPERATIONS
from viper.journals import JournalEncoderSpec

PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]

_BOUNDARY = r"""
import json
import os
import shlex
import shutil
from viper import _subprocess as subprocess
import sys
from pathlib import Path

executable, *arguments = sys.argv[1:]
command = Path(executable).name
cwd = Path.cwd()
trace = Path(os.environ["VIPER_DOC_TRACE"])
request = {
    "command": command,
    "args": arguments,
    "cwd": str(cwd),
    "virtual_env": os.environ.get("VIRTUAL_ENV"),
}
with trace.open("a") as stream:
    stream.write(json.dumps(request) + "\n")
print("DOC_BOUNDARY " + command, flush=True)

def activate_environment(target):
    "Create the isolated shell activation files."
    target.mkdir(parents=True, exist_ok=True)
    binary = target / "bin"
    binary.mkdir(exist_ok=True)
    for name in ("python", "viper"):
        shutil.copy2(Path(os.environ["VIPER_DOC_BIN"]) / name, binary / name)
    (binary / "activate").write_text(
        "export VIRTUAL_ENV=" + shlex.quote(str(target.resolve())) + "\n"
        'export PATH="$VIRTUAL_ENV/bin:$PATH"\n'
    )

if command == "git":
    if arguments[0] == "clone":
        destination = cwd / (
            arguments[2] if len(arguments) > 2 else Path(arguments[1]).stem
        )
        destination.mkdir()
        source = Path(os.environ["VIPER_DOC_SOURCE"])
        for name in ("pyproject.toml", "uv.lock"):
            shutil.copy(source / name, destination / name)
        (destination / "examples").symlink_to(
            source / "examples", target_is_directory=True
        )
        print(destination)
    else:
        result = subprocess.run([os.environ["VIPER_DOC_GIT"], *arguments])
        raise SystemExit(result.returncode)
elif command == "viper":
    result = subprocess.run([sys.executable, "-m", "viper.cli", *arguments])
    raise SystemExit(result.returncode)
elif command == "uv" and arguments[0] == "sync":
    activate_environment(cwd / ".venv")
elif command == "python":
    if arguments[:2] == ["-m", "venv"]:
        activate_environment(cwd / arguments[2])
    elif arguments == ["-c", "import sys; print(sys.executable)"]:
        print(executable)
    elif arguments == ["-m", "build"]:
        distribution = cwd / "dist"
        distribution.mkdir()
        version = os.environ["VIPER_DOC_VERSION"]
        for name in (
            f"viper_provenance-{version}-py3-none-any.whl",
            f"viper_provenance-{version}.tar.gz",
        ):
            (distribution / name).write_bytes(b"documented build boundary fixture")
"""

_RELEASE_INSTALLS = (
    ("docs/releases/0.1.0.md", 0),
    ("docs/releases/0.1.0.md", 1),
    ("docs/releases/0.1.0a1.md", 1),
    ("docs/releases/0.1.0a2.md", 0),
    ("docs/releases/0.1.0a3.md", 0),
    ("docs/releases/0.1.0a4.md", 0),
    ("docs/releases/0.1.1.md", 0),
    ("docs/releases/0.1.1.md", 1),
    ("docs/releases/0.1.2.md", 0),
    ("docs/releases/0.2.0.md", 0),
    ("docs/releases/0.3.0.md", 0),
    ("docs/releases/0.5.0.md", 0),
    ("docs/releases/0.5.0b1.md", 0),
    ("docs/releases/0.5.0b2.md", 0),
    ("docs/releases/0.5.0b3.md", 0),
    ("docs/releases/0.5.0b4.md", 0),
    ("docs/releases/0.5.0b5.md", 0),
)


def _run_fence(
    tmp_path: Path, document: str, index: int, *, initialize: bool = False
) -> tuple[Path, list[dict[str, Any]], subprocess.CompletedProcess[str]]:
    """Run raw Bash with external requests captured and local VIPER calls real."""
    script = code_blocks((ROOT / document).read_text(), "bash")[index]
    root = tmp_path / "checkout"
    root.mkdir()
    boundary = tmp_path / "boundary"
    boundary.mkdir()
    binary = boundary / "bin"
    binary.mkdir()
    # A shebang splits interpreter paths at spaces. Let the shell quote the
    # active Python path and pass the invoked command through unchanged.
    (binary / "boundary.py").write_text(_BOUNDARY)
    for name in ("python", "uv", "git", "viper", "make", "gcloud", "hf"):
        executable = binary / name
        executable.write_text(
            "#!/bin/sh\n"
            'exec "$VIPER_DOC_PYTHON" "$VIPER_DOC_BIN/boundary.py" "$0" "$@"\n'
        )
        executable.chmod(0o755)
    for directory in ("tests", "tools", "src", "examples"):
        if "viper init\n" not in script and not initialize:
            (root / directory).symlink_to(ROOT / directory, target_is_directory=True)
    if "viper init\n" not in script and not initialize:
        for name in ("pyproject.toml", "uv.lock", "Makefile"):
            shutil.copy(ROOT / name, root / name)
    environment = os.environ.copy()
    environment.update(
        PATH=str(binary),
        PYTHONPATH=str(ROOT / "src"),
        VIPER_DOC_TRACE=str(boundary / "requests.jsonl"),
        VIPER_DOC_BIN=str(binary),
        VIPER_DOC_PYTHON=sys.executable,
        VIPER_DOC_SOURCE=str(ROOT),
        VIPER_DOC_GIT=shutil.which("git") or "/usr/bin/git",
        VIPER_DOC_VERSION=(
            Path(document).stem
            if document.startswith("docs/releases/")
            else PROJECT["version"]
        ),
        VIPER_DOC_FINAL_CWD=str(boundary / "cwd"),
        VIPER_DOC_FINAL_ENV=str(boundary / "venv"),
        GIT_CONFIG_GLOBAL="/dev/null",
        GIT_CONFIG_NOSYSTEM="1",
        GIT_AUTHOR_NAME="VIPER Documentation",
        GIT_AUTHOR_EMAIL="viper@example.com",
        GIT_COMMITTER_NAME="VIPER Documentation",
        GIT_COMMITTER_EMAIL="viper@example.com",
    )
    created = subprocess.run(
        (str(binary / "python"), "-m", "venv", ".venv"),
        cwd=root,
        env=environment,
        check=True,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert "DOC_BOUNDARY python" in created.stdout
    environment["VIRTUAL_ENV"] = str(root / ".venv")
    environment["PATH"] = str(root / ".venv/bin") + os.pathsep + environment["PATH"]
    if initialize:
        subprocess.run(
            (str(binary / "viper"), "init"),
            cwd=root,
            env=environment,
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        )
    Path(environment["VIPER_DOC_TRACE"]).unlink()
    observed_script = script + (
        '\nprintf "%s\\n" "$PWD" > "$VIPER_DOC_FINAL_CWD"\n'
        'printf "%s\\n" "${VIRTUAL_ENV-}" > "$VIPER_DOC_FINAL_ENV"\n'
    )
    completed = subprocess.run(
        (
            "/bin/bash",
            "--noprofile",
            "--norc",
            "-euo",
            "pipefail",
            "-c",
            observed_script,
        ),
        cwd=root,
        env=environment,
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    calls = [
        json.loads(line)
        for line in Path(environment["VIPER_DOC_TRACE"]).read_text().splitlines()
    ]
    assert calls
    assert all("DOC_BOUNDARY " + call["command"] in completed.stdout for call in calls)
    final_root = Path((boundary / "cwd").read_text().strip())
    final_environment = Path((boundary / "venv").read_text().strip())
    assert final_root.is_dir()
    assert (final_environment / "bin/activate").is_file()
    return root, calls, completed


def _requirement(argument: str) -> Requirement:
    """Interpret a local extra selection using the package's real project name."""
    return Requirement(
        PROJECT["name"] + argument[1:] if argument.startswith(".") else argument
    )


@pytest.mark.documentation(
    ("README.md", "bash", (0, 1)),
    ("docs/releases/0.1.0.md", "bash", (0, 1)),
    ("docs/releases/0.1.0a1.md", "bash", (1,)),
    ("docs/releases/0.1.0a2.md", "bash", (0,)),
    ("docs/releases/0.1.0a3.md", "bash", (0,)),
    ("docs/releases/0.1.0a4.md", "bash", (0,)),
    ("docs/releases/0.1.1.md", "bash", (0, 1)),
    ("docs/releases/0.1.2.md", "bash", (0,)),
    ("docs/releases/0.2.0.md", "bash", (0,)),
    ("docs/releases/0.3.0.md", "bash", (0,)),
    ("docs/releases/0.5.0.md", "bash", (0,)),
    ("docs/releases/0.5.0b1.md", "bash", (0,)),
    ("docs/releases/0.5.0b2.md", "bash", (0,)),
    ("docs/releases/0.5.0b3.md", "bash", (0,)),
    ("docs/releases/0.5.0b4.md", "bash", (0,)),
    ("docs/releases/0.5.0b5.md", "bash", (0,)),
)
@pytest.mark.parametrize(
    "document,index", (("README.md", 0), ("README.md", 1), *_RELEASE_INSTALLS)
)
def test_installer_boundaries_preserve_current_and_historical_versions(
    tmp_path: Path, document: str, index: int
) -> None:
    """Check installer boundaries, requested versions, and local follow-ups."""
    root, calls, completed = _run_fence(tmp_path, document, index)
    install = calls[0]
    arguments = install["args"]
    if install["command"] == "uv":
        assert arguments[0] == "add"
    else:
        assert arguments[:3] == ["-m", "pip", "install"]
        assert set(arguments[3:-1]) <= {"--upgrade", "--editable", "-e"}
    requested = arguments[-1]
    version = (
        Path(document).stem
        if document.startswith("docs/releases/")
        else PROJECT["version"]
    )
    if version == "0.1.0":
        version = "0.1.1"
    if requested.startswith("https://"):
        url = urlparse(requested)
        name, wheel_version, _, _ = parse_wheel_filename(Path(url.path).name)
        assert name == PROJECT["name"]
        assert str(wheel_version) == version
        assert requested.startswith(
            PROJECT["urls"]["Repository"] + f"/releases/download/preview-{version}/"
        )
    else:
        requirement = _requirement(requested)
        assert requirement.name == PROJECT["name"]
        assert str(requirement.specifier) == "==" + version
        assert requirement.extras <= PROJECT["optional-dependencies"].keys()
    for call in calls[1:]:
        assert call["command"] == "viper"
        if call["args"][0] == "init":
            project = Path(call["cwd"]) / (
                call["args"][1] if len(call["args"]) > 1 else "."
            )
            assert (project / "run.py").is_file()
            assert (project / "inspect_model.py").is_file()
            assert (project / "pyproject.toml").is_file()
        else:
            assert call["args"] == ["--json", "capabilities"]
            payload = json.loads(
                next(
                    line
                    for line in completed.stdout.splitlines()
                    if line.startswith("{")
                )
            )
            assert payload["operations"] == list(OPERATIONS)
    assert root.is_dir()


@pytest.mark.documentation(
    ("README.md", "bash", (2, 3)),
    ("CONTRIBUTING.md", "bash", (0,)),
    ("docs/development/testing.md", "bash", (0,)),
    ("docs/tutorials/getting-started.md", "bash", (0,)),
)
@pytest.mark.parametrize(
    "document,index",
    (
        ("README.md", 2),
        ("README.md", 3),
        ("CONTRIBUTING.md", 0),
        ("docs/development/testing.md", 0),
        ("docs/tutorials/getting-started.md", 0),
    ),
)
def test_setup_boundaries_create_and_activate_the_selected_workspace(
    tmp_path: Path, document: str, index: int
) -> None:
    """Execute setup boundaries and inspect their activation and local Git state."""
    root, calls, _ = _run_fence(tmp_path, document, index)
    final = Path((tmp_path / "boundary/cwd").read_text().strip())
    assert (tmp_path / "boundary/venv").read_text().strip() == str(final / ".venv")
    for call in calls:
        arguments = call["args"]
        if call["command"] == "uv":
            assert arguments[0] == "sync"
            extras = [
                arguments[i + 1]
                for i, value in enumerate(arguments)
                if value == "--extra"
            ]
            metadata = tomllib.loads(
                (Path(call["cwd"]) / "pyproject.toml").read_text()
            )["project"]
            assert extras and set(extras) <= metadata["optional-dependencies"].keys()
            if (Path(call["cwd"]) / "uv.lock").exists():
                assert "--locked" in arguments
        elif call["command"] == "git" and arguments[0] == "clone":
            assert arguments == ["clone", PROJECT["urls"]["Repository"] + ".git"]
            assert (root / "viper/examples/cpu_quickstart.py").is_file()
        elif call["command"] == "python" and arguments[:3] == ["-m", "pip", "install"]:
            assert arguments[3] == "--editable"
            assert _requirement(arguments[4]).extras == {"test", "release"}
        elif call["command"] == "python":
            if arguments and arguments[0].endswith(".py"):
                assert (Path(call["cwd"]) / arguments[0]).is_file()
            else:
                assert arguments in (["-m", "venv", ".venv"], ["-m", "pytest", "-q"])
                if arguments[1] == "pytest":
                    assert (Path(call["cwd"]) / "tests").is_dir()
        else:
            assert call["command"] in {"viper", "git"}
    if document == "README.md" and index == 3:
        assert (final / "run.py").is_file()
        assert (final / "inspect_model.py").is_file()
        result = subprocess.run(
            ("git", "log", "-1", "--format=%s"),
            cwd=final,
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        )
        assert result.stdout.strip() == "Initialize VIPER workspace"
        assert calls[-1]["args"] == ["inspect_model.py", "<printed Run YAML path>"]


@pytest.mark.documentation(
    ("CONTRIBUTING.md", "bash", (1,)),
    ("docs/development/testing.md", "bash", (1,)),
    ("docs/how-to/troubleshooting.md", "bash", (0,)),
)
@pytest.mark.parametrize(
    "document,index",
    (
        ("CONTRIBUTING.md", 1),
        ("docs/development/testing.md", 1),
        ("docs/how-to/troubleshooting.md", 0),
    ),
)
def test_diagnostic_boundaries_observe_the_activated_command_paths(
    tmp_path: Path, document: str, index: int
) -> None:
    """Execute diagnostic boundaries and observe Bash's active interpreter selection."""
    root, calls, completed = _run_fence(tmp_path, document, index)
    assert len(calls) == 1
    assert calls[0]["args"] == ["-c", "import sys; print(sys.executable)"]
    assert calls[0]["virtual_env"] == str(root / ".venv")
    assert str(root / ".venv/bin/python") in completed.stdout
    if document.endswith("troubleshooting.md"):
        assert str(root / ".venv/bin/viper") in completed.stdout


@pytest.mark.documentation(
    ("CONTRIBUTING.md", "bash", (2, 3, 4)),
    ("examples/README.md", "bash", (0,)),
    ("tests/README.md", "bash", (0, 1, 2, 3, 4)),
    ("docs/README.md", "bash", (0,)),
    ("docs/development/documentation-architecture.md", "bash", (0,)),
    ("docs/development/documentation-review.md", "bash", (0,)),
    ("docs/development/testing.md", "bash", (2, 3, 4, 5, 6, 7, 10, 11)),
    ("docs/reference/agents.md", "bash", (1,)),
    ("docs/releases/0.1.0a1.md", "bash", (0,)),
)
@pytest.mark.parametrize(
    "document,index",
    (
        *(("CONTRIBUTING.md", i) for i in (2, 3, 4)),
        ("examples/README.md", 0),
        *(("tests/README.md", i) for i in range(5)),
        ("docs/README.md", 0),
        ("docs/development/documentation-architecture.md", 0),
        ("docs/development/documentation-review.md", 0),
        *(("docs/development/testing.md", i) for i in (2, 3, 4, 5, 6, 7, 10, 11)),
        ("docs/reference/agents.md", 1),
        ("docs/releases/0.1.0a1.md", 0),
    ),
)
def test_validation_boundaries_dispatch_owned_gates_and_expand_build_outputs(
    tmp_path: Path, document: str, index: int
) -> None:
    """Check recursive gate boundaries, test selections, and shell expansion."""
    root, calls, _ = _run_fence(tmp_path, document, index)
    targets = set(re.findall(r"^([\w-]+):", (ROOT / "Makefile").read_text(), re.M))
    for call in calls:
        arguments = call["args"]
        if call["command"] == "make":
            assert len(arguments) == 1 and arguments[0] in targets
        elif arguments[:2] == ["-m", "pytest"]:
            configuration = get_config()
            try:
                configuration.parse(arguments[2:])
                assert all(
                    (ROOT / item.partition("::")[0]).exists()
                    for item in configuration.args
                )
                if configuration.option.markexpr:
                    markers = set(
                        re.findall(r"[A-Za-z_]\w*", configuration.option.markexpr)
                    )
                    known = {
                        item.partition(":")[0]
                        for item in configuration.getini("markers")
                    }
                    assert markers - {"and", "or", "not"} <= known
            finally:
                configuration._ensure_unconfigure()
        elif arguments == ["-m", "build"]:
            assert len(tuple((root / "dist").iterdir())) == 2
        else:
            assert arguments[:3] == ["-m", "twine", "check"]
            assert len(arguments[3:]) == 2
            assert all((root / item).is_file() for item in arguments[3:])


@pytest.mark.documentation(("docs/development/testing.md", "bash", (8, 9)))
@pytest.mark.parametrize("index", (8, 9))
def test_codeql_pipeline_boundaries_connect_the_owned_argument_parsers(
    tmp_path: Path, index: int
) -> None:
    """Check analyzer boundaries and the graph handoff between real CLI owners."""
    _, calls, _ = _run_fence(tmp_path, "docs/development/testing.md", index)
    assert len(calls) == 2 and all(call["command"] == "python" for call in calls)
    assert calls[0]["args"][0] == "tools/build_test_impact_graph.py"
    build = build_test_impact_graph._parser().parse_args(calls[0]["args"][1:])
    if index == 8:
        assert calls[1]["args"][0] == "tools/select_impacted_tests.py"
        selection = select_impacted_tests._parser().parse_args(calls[1]["args"][1:])
        assert build.analyzed_roots == ["src", "tests", "tools"]
        assert (ROOT / selection.observers).is_file()
        assert selection.declaration == ["src/viper/storage.py:ArtifactStore"]
    else:
        assert calls[1]["args"][:2] == ["-m", "tools.select_unittest_tests"]
        selection = select_unittest_tests._parser().parse_args(calls[1]["args"][2:])
        assert build.analyzed_roots == selection.analyzed_root
        assert build.repository == selection.source_root
        assert selection.fallback == "tests"
    assert build.output == selection.graph
    assert build.cache.is_absolute() and build.codeql.is_absolute()


@pytest.mark.documentation(
    ("docs/how-to/cloud-storage.md", "bash", (0, 1)),
    ("docs/how-to/journals.md", "bash", (1,)),
)
@pytest.mark.parametrize(
    "document,index",
    (
        ("docs/how-to/cloud-storage.md", 0),
        ("docs/how-to/cloud-storage.md", 1),
        ("docs/how-to/journals.md", 1),
    ),
)
def test_provider_boundaries_dispatch_login_and_pinned_model_requests(
    tmp_path: Path, document: str, index: int
) -> None:
    """Check provider boundaries for login and pinned model requests."""
    _, calls, _ = _run_fence(tmp_path, document, index)
    assert len(calls) == 1
    call = calls[0]
    if document.endswith("cloud-storage.md"):
        expected = (
            ("gcloud", ["auth", "application-default", "login"])
            if index == 0
            else ("hf", ["auth", "login"])
        )
        assert (call["command"], call["args"]) == expected
    else:
        fields = JournalEncoderSpec.model_fields
        assert call["command"] == "hf"
        assert call["args"] == [
            "download",
            fields["model_id"].default,
            "--revision",
            fields["revision"].default,
            "--include",
            "*.safetensors",
            "--include",
            "*.json",
            "--include",
            "*.txt",
        ]


@pytest.mark.documentation(
    ("docs/how-to/retry-restore-compare.md", "bash", (1,)),
    ("docs/reference/agents.md", "bash", (0,)),
)
@pytest.mark.parametrize(
    "document,index,extra,module",
    (
        ("docs/how-to/retry-restore-compare.md", 1, "jax", "examples.jax_training"),
        ("docs/reference/agents.md", 0, "mcp", "viper.mcp"),
    ),
)
def test_optional_dependency_boundaries_request_the_owned_module(
    tmp_path: Path, document: str, index: int, extra: str, module: str
) -> None:
    """Execute optional-install boundaries and verify the subsequent module request."""
    _, calls, _ = _run_fence(tmp_path, document, index)
    assert len(calls) == 2
    assert calls[0]["args"][:3] == ["-m", "pip", "install"]
    requirement = _requirement(calls[0]["args"][-1])
    assert requirement.extras == {extra}
    assert extra in PROJECT["optional-dependencies"]
    assert calls[1]["args"][:2] == ["-m", module]
    source = ROOT / (module.replace(".", "/") + ".py")
    if module.startswith("viper."):
        source = ROOT / "src" / (module.replace(".", "/") + ".py")
        assert calls[1]["args"][2:] == [
            "--root",
            "/absolute/path/to/workspace",
            "--access",
            "read",
        ]
    assert source.is_file()


@pytest.mark.documentation(("docs/releases/0.5.0b4.md", "bash", (1,)))
def test_historical_runner_boundaries_select_generated_entrypoints(
    tmp_path: Path,
) -> None:
    """Execute historical runner boundaries against a real generated local project."""
    root, calls, _ = _run_fence(
        tmp_path, "docs/releases/0.5.0b4.md", 1, initialize=True
    )
    assert [call["args"] for call in calls] == [
        ["run.py"],
        ["inspect_model.py", "<printed Run YAML path>"],
    ]
    assert all((root / call["args"][0]).is_file() for call in calls)
