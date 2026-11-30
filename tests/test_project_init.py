"""Acceptance tests for the installed project scaffold operation."""

from __future__ import annotations

import ast
import sys
import tomllib
from importlib.metadata import version
from os import environ
from pathlib import Path

from viper import _subprocess as subprocess
from viper.api import (
    InitWorkspaceRequest,
    ViperFailure,
    dispatch,
    init_workspace,
)
from viper.repository import find_root, resolve_root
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
    result = init_workspace(InitWorkspaceRequest(path=target))
    assert result.repository_root == target.resolve()
    assert (target / "src/my_project/stages/train.py").is_file()
    assert (target / "viper.toml").is_file()
    guide = (target / "VIPER.md").read_text()
    assert "PYTHONPATH=src python run.py" in guide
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
    result = init_workspace(InitWorkspaceRequest(path=target))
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
    """Generate the project and execute its focused tests without editing it."""
    target = tmp_path / "starter"
    environment = environ.copy()
    environment["PYTHONPATH"] = str(Path.cwd())

    result = init_workspace(
        InitWorkspaceRequest(path=target, package="sample_workspace")
    )
    completed = subprocess.run(
        [sys.executable, "-m", "pytest", "-q"],
        cwd=target,
        env=environment,
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.repository_root == target.resolve()
    assert len(result.files) == 27
    assert target / "inputs" / "train.csv" in result.files
    assert target / "inspect_model.py" in result.files
    assert target / "viper.toml" in result.files
    assert target / "inputs" / ".gitkeep" in result.files
    ignore_rules = (target / ".gitignore").read_text(encoding="utf-8").splitlines()
    readme = (target / "README.md").read_text(encoding="utf-8")
    runner = (target / "run.py").read_text(encoding="utf-8")

    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "1 passed" in completed.stdout
    assert "experiments/**/artifacts/" in ignore_rules
    assert "freeze-run" not in readme
    assert "execution.benchmark()" in readme
    assert "execution.run(draft)" in runner
    assert "execution.benchmark(result.path)" in runner
    declarations = {
        node.targets[0].id: node.value.func.id
        for node in ast.parse(runner).body
        if isinstance(node, ast.Assign)
        and isinstance(node.targets[0], ast.Name)
        and isinstance(node.value, ast.Call)
        and isinstance(node.value.func, ast.Name)
    }
    assert declarations == {
        "holdout": "stage",
        "data_study": "experiment",
        "prepared": "stage",
        "embedded": "stage",
        "loss": "measure",
        "training": "stage",
        "error": "measure",
    }
    assert not any(isinstance(node, ast.FunctionDef) for node in ast.parse(runner).body)
    assert not (target / "src/sample_workspace/declarations.py").exists()
    reader = (target / "inspect_model.py").read_text()
    reader_nodes = tuple(ast.walk(ast.parse(reader)))
    assert not any(isinstance(node, ast.FunctionDef) for node in reader_nodes)
    assert "artifact(args.run_path).open()" in reader
    assert 'inspect_model.py "<printed Run YAML path>"' in readme
    metadata = tomllib.loads((target / "pyproject.toml").read_text())
    installed = version("viper-provenance")
    dependency = metadata["project"]["dependencies"][0]
    if "b" in installed:
        assert dependency.endswith(f"viper_provenance-{installed}-py3-none-any.whl")
        assert f"/preview-{installed}/" in dependency
    else:
        assert dependency == f"viper-provenance=={installed}"
    assert ".venv/" in ignore_rules


def test_generated_checkpoint_loader_reconstructs_saved_state(tmp_path: Path) -> None:
    """Execute the generated template and restore its actual serialized RNG state."""
    target = tmp_path / "starter"
    create_workspace(target, "sample_workspace")
    environment = environ.copy()
    environment["PYTHONPATH"] = str(target / "src")
    program = """
import json
from pathlib import Path
from types import SimpleNamespace

from sample_workspace.artifact_loaders.resume_state import load
from sample_workspace.config import TrainConfig
from sample_workspace.stages.train import train
from viper.resume import load_resume_state

dataset = Path("features.json")
dataset.write_text(json.dumps({"features": [[1.0]], "targets": [2.0]}))
model = Path("model.bin")
checkpoint = Path("resume_state.pt")
context = SimpleNamespace(
    inputs={"embedding": dataset},
    outputs={"model": model, "resume_state": checkpoint},
    config=TrainConfig(epochs=1), numpy_generators={},
    metrics={"training_loss": SimpleNamespace(record=lambda *args, **kwargs: None)},
)
train(context)
saved = load_resume_state(checkpoint)
assert load(checkpoint) == saved
assert saved.dataloader.state_dict == {"num_yielded": 1}
assert len(saved.main_process_rng.torch_cpu) > 100
assert json.loads(model.read_text()) == {"weights": [1.0]}
checkpoint.write_bytes(b"invalid checkpoint")
try:
    load(checkpoint)
except Exception:
    pass
else:
    raise AssertionError("loader accepted an invalid checkpoint")
"""
    completed = subprocess.run(
        (sys.executable, "-c", program),
        cwd=target,
        env=environment,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
