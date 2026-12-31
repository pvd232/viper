"""Acceptance tests for the installed project scaffold operation."""

from __future__ import annotations

import shlex
import sys
import tomllib
from importlib.metadata import version
from os import environ
from pathlib import Path

import viper
from viper import _subprocess as subprocess
from viper.api import (
    ViperFailure,
    dispatch,
    init_workspace,
)
from viper.repository import find_root, resolve_root, workspace_files
from viper.repository import init_workspace as create_workspace


def test_init_rejects_conflicting_target_without_mutation(
    tmp_path: Path,
) -> None:
    """Preserve an existing runner and reject the entire conflicting scaffold."""
    target = tmp_path / "occupied"
    target.mkdir()
    existing = target / "run.py"
    existing.write_text("keep", encoding="utf-8")

    result = dispatch(
        "init_workspace",
        {"path": target, "package": "sample_project"},
    )

    assert isinstance(result, ViperFailure)
    assert result.code == "write_conflict"
    assert existing.read_text(encoding="utf-8") == "keep"
    assert tuple(target.iterdir()) == (existing,)


def test_init_in_existing_project_preserves_metadata(tmp_path: Path) -> None:
    """Add the scaffold in place while retaining unrelated files and metadata."""
    target = tmp_path / "My-Project"
    target.mkdir()
    existing = {
        "pyproject.toml": (
            b'[project]\nname = "my-project"\nrequires-python = "==3.14.6"\n'
        ),
        "README.md": b"# Existing project\n",
        ".gitignore": b"private/\n",
        ".venv/keep.txt": b"environment",
        ".git/keep.txt": b"repository",
    }
    for name, raw in existing.items():
        path = target / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
    result = init_workspace(path=target)
    assert result.repository_root == target.resolve()
    assert (target / "src/my_project/stages/train.py").is_file()
    assert (target / "viper.toml").is_file()
    guide = (target / "VIPER.md").read_text()
    assert "PYTHONPATH=src python run.py" in guide
    command = next(
        line for line in guide.splitlines() if line.startswith("    uv add ")
    )
    starter = tomllib.loads(workspace_files("my_project")["pyproject.toml"])
    assert shlex.split(command) == ["uv", "add", *starter["project"]["dependencies"]]
    assert "uv add --dev pytest" in guide
    assert "`uv.lock`" in guide
    assert ".viper/*" in guide
    for name, raw in existing.items():
        assert (target / name).read_bytes() == raw


def test_init_rejects_symlinked_scaffold_directory(tmp_path: Path) -> None:
    """Refuse to write generated files through an existing directory symlink."""
    target = tmp_path / "project"
    outside = tmp_path / "outside"
    target.mkdir()
    outside.mkdir()
    (target / "src").symlink_to(outside, target_is_directory=True)
    result = dispatch("init_workspace", {"path": target})
    assert isinstance(result, ViperFailure)
    assert result.code == "write_conflict"
    assert tuple(target.iterdir()) == (target / "src",)
    assert not tuple(outside.iterdir())


def test_init_rejects_invalid_package_before_writing(
    tmp_path: Path,
) -> None:
    """Reject an invalid import name at the request-validation boundary."""
    target = tmp_path / "starter"

    result = dispatch(
        "init_workspace",
        {"path": target, "package": "Bad-Package"},
    )

    assert isinstance(result, ViperFailure)
    assert result.origin == "request"
    assert result.code == "invalid_request"
    assert not target.exists()


def test_init_infers_package_from_target_name(tmp_path: Path) -> None:
    """Use the same inferred name across direct and typed initialization."""
    target = tmp_path / "nested" / "My-Project"
    result = init_workspace(path=target)
    assert target / "src/my_project/stages/train.py" in result.files
    assert "from my_project.stages.train import" in (target / "run.py").read_text()

    direct = tmp_path / "another-project"
    create_workspace(direct)
    assert (direct / "src/another_project/__init__.py").is_file()


def test_init_rejects_invalid_inferred_and_keyword_names(tmp_path: Path) -> None:
    """Require an explicit valid override for unsupported directory names."""
    for name, package in (
        ("123-project", None),
        ("two words", None),
        ("class", None),
        ("project", "class"),
    ):
        target = tmp_path / name
        result = dispatch("init_workspace", {"path": target, "package": package})
        assert isinstance(result, ViperFailure)
        assert result.origin == "request"
        assert result.code == "invalid_request"
        assert not target.exists()

    target = tmp_path / "123-project"
    create_workspace(target, "project_123")
    assert (target / "src/project_123/__init__.py").is_file()


def test_init_establishes_discoverable_root(tmp_path: Path) -> None:
    """Guarantee that project root discovery and resolution == project init path ."""
    target = tmp_path / "outside" / "starter"
    create_workspace(target, "sample_workspace")
    subprocess.run(["git", "init", str(target)], check=True, capture_output=True)
    child = target / "src" / "sample_workspace"
    assert find_root(child) == target.resolve()
    assert resolve_root(child) == target.resolve()
    required = {
        "viper.toml",
        "inputs",
        "benchmarks",
        "experiments",
        ".gitignore",
        "pyproject.toml",
    }
    assert required <= {path.name for path in target.iterdir()}


def test_init_generates_importable_python_project(
    tmp_path: Path,
) -> None:
    """Run the generated tests and retain usable dependency and ignore metadata."""
    target = tmp_path / "starter"
    environment = environ.copy()
    environment["PYTHONPATH"] = str(Path(viper.__file__).resolve().parents[1])
    result = init_workspace(path=target, package="sample_workspace")
    completed = subprocess.run(
        [sys.executable, "-m", "pytest", "-q"],
        cwd=target,
        env=environment,
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.repository_root == target.resolve()
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "1 passed" in completed.stdout
    guide = (target / "README.md").read_text()
    assert "uv sync --extra test" in guide
    assert "`uv.lock`" in guide
    ignore_rules = (target / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "experiments/**/artifacts/" in ignore_rules
    assert ".venv" in ignore_rules
    metadata = tomllib.loads((target / "pyproject.toml").read_text())
    installed = version("viper-provenance")
    dependencies = metadata["project"]["dependencies"]
    if "b" in installed:
        base = (
            "viper-provenance[torch] @ https://github.com/pvd232/viper/releases/download/"
            f"preview-{installed}/viper_provenance-{installed}-py3-none-"
        )
        markers = [
            'sys_platform == "darwin" and platform_machine == "arm64"',
            'sys_platform == "linux" and platform_machine == "x86_64"',
        ]
        assert dependencies == [
            f"{base}macosx_14_0_arm64.whl ; {markers[0]}",
            f"{base}manylinux_2_34_x86_64.whl ; {markers[1]}",
        ]
        assert metadata["tool"]["uv"]["environments"] == markers
    else:
        assert dependencies == [f"viper-provenance[torch]=={installed}"]


def test_scaffold_ignores_generated_runtime_paths(tmp_path: Path) -> None:
    """Ignore linked environments while retaining publication pointers."""
    target = tmp_path / "project"
    create_workspace(target, "sample_workspace")
    subprocess.run(["git", "init", str(target)], check=True, capture_output=True)
    outside = tmp_path / "environment"
    outside.mkdir()
    (target / "lean").mkdir()
    for relative in (".venv", "lean/.lake"):
        path = target / relative
        path.mkdir()
        (path / "cache").touch()
        for linked in (False, True):
            if linked:
                (path / "cache").unlink()
                path.rmdir()
                path.symlink_to(outside, target_is_directory=True)
            result = subprocess.run(
                ["git", "ls-files", "--others", "--exclude-standard", "--", relative],
                cwd=target,
                capture_output=True,
                check=True,
            )
            assert not result.stdout
    scratch = target / ".viper-fetch.abc"
    scratch.mkdir()
    (scratch / "payload").touch()
    subprocess.run(
        ["git", "check-ignore", "--quiet", ".viper-fetch.abc/payload"],
        cwd=target,
        check=True,
    )
    pointer = subprocess.run(
        ["git", "check-ignore", "--quiet", ".viper/pointers/versions/example.sha256"],
        cwd=target,
        check=False,
    )
    assert pointer.returncode == 1
