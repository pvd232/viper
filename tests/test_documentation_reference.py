"""Execute reference and explanation snippets against real local VIPER objects."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest
import torch

from tests._documentation import ROOT, python_blocks
from viper import _subprocess as subprocess
from viper.api import OPERATIONS
from viper.artifact_values import FileObject
from viper.artifacts import artifact
from viper.config import MetricConfig, TrainConfig
from viper.metrics import (
    MeasurementSink,
    MetricContext,
    MetricDraft,
    MetricHandle,
    measure,
    metric,
    metric_definition,
)
from viper.runtime import CUDAComputeSpec, LocalEnvSpec
from viper.stages import StageContext
from viper.storage import ArtifactStore


def _workspace(tmp_path: Path, program: str = "") -> Path:
    """Commit the quickstart dependencies and one extracted document program."""
    root = tmp_path / "workspace"
    (root / "examples/data").mkdir(parents=True)
    for relative in (
        "examples/cpu_quickstart.py",
        "examples/data/tiny.csv",
        "pyproject.toml",
        "uv.lock",
    ):
        shutil.copy(ROOT / relative, root / relative)
    (root / "viper.toml").write_text("[workspace]\nschema_version = 2\n")
    if program:
        (root / "examples/documented_reference.py").write_text(program)
    for command in (
        ("git", "init", "--quiet"),
        ("git", "config", "user.email", "viper@example.com"),
        ("git", "config", "user.name", "VIPER Documentation"),
        ("git", "remote", "add", "origin", "https://github.com/example/viper"),
        ("git", "add", "."),
        ("git", "commit", "--quiet", "-m", "documented reference program"),
    ):
        subprocess.run(
            command,
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        )
    return root


def _execute_program(root: Path) -> subprocess.CompletedProcess[str]:
    """Run the literal document program through its real Python entry point."""
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "src")
    completed = subprocess.run(
        (sys.executable, "-m", "examples.documented_reference"),
        cwd=root,
        env=environment,
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    return completed


@pytest.mark.documentation(("docs/reference/api.md", "python", (0,)))
def test_api_reference_authors_and_executes_a_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Run the printed default plan and load its actual trained estimator."""
    program = python_blocks((ROOT / "docs/reference/api.md").read_text())[0]
    root = _workspace(tmp_path, program)
    monkeypatch.setenv("VIPER_PROGRESS", "1")
    completed = _execute_program(root)
    assert "Run verified  ·  Local artifacts saved" in completed.stderr
    assert "Cloud publication" not in completed.stderr
    lines = completed.stdout.strip().splitlines()
    assert lines[-2] == "succeeded"
    result_path = root / lines[-1]
    assert result_path.is_file()
    model = artifact(result_path, root=root)
    assert isinstance(model, FileObject)
    assert json.loads(model.read_text())["weight"] == pytest.approx(2, abs=1e-5)


@pytest.mark.documentation(("docs/reference/api.md", "python", (3,)))
def test_api_reference_validates_a_stage_and_discovers_capabilities(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Execute the typed calls against a valid saved stage and live registry."""
    (tmp_path / "stage").mkdir()
    shutil.copy(ROOT / "tests/data/download_stage.yaml", tmp_path / "stage/spec.yaml")
    monkeypatch.chdir(tmp_path)
    program = python_blocks((ROOT / "docs/reference/api.md").read_text())[3]
    namespace: dict[str, Any] = {"__name__": "__main__"}
    exec(compile(program, "docs/reference/api.md", "exec"), namespace)
    result = namespace["result"]
    assert result.status == "ok"
    assert result.operation == "validate_stage"
    assert result.stage_kind == "download"
    assert namespace["discovery"].operations == OPERATIONS


@pytest.mark.documentation(("docs/reference/configuration.md", "python", (1,)))
def test_configuration_reference_constructs_a_cuda_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bind a device declaration to real committed source and observed Python."""
    root = _workspace(tmp_path)
    monkeypatch.chdir(root)
    observed_devices: list[int] = []

    def device_name(index: int) -> str:
        """Supply one device observation while exercising the real declaration."""
        observed_devices.append(index)
        return "NVIDIA L4"

    monkeypatch.setattr(torch.cuda, "get_device_name", device_name)
    program = python_blocks((ROOT / "docs/reference/configuration.md").read_text())[1]
    namespace: dict[str, Any] = {"__name__": "__main__"}
    exec(compile(program, "docs/reference/configuration.md", "exec"), namespace)
    environment = namespace["gpu_environment"]
    assert isinstance(environment, LocalEnvSpec)
    assert isinstance(environment.compute, CUDAComputeSpec)
    assert (environment.compute.model, environment.compute.count) == ("NVIDIA L4", 1)
    assert observed_devices == [0]
    assert environment.lockfile == namespace["lockfile_reference"]
    assert environment.lockfile.commit == namespace["source"].commit
    assert environment.lockfile.repository == namespace["source"].repository
    assert (root / environment.lockfile.path).is_file()
    assert (
        environment.python_env.model_dump()
        == namespace["observe_python_env"]().model_dump()
    )


@pytest.mark.documentation(("docs/explanation/how-viper-works.md", "python", (0, 1, 2)))
def test_explanation_metric_records_the_printed_measurement(tmp_path: Path) -> None:
    """Execute the metric declaration and recording fragment with a durable sink."""
    blocks = python_blocks((ROOT / "docs/explanation/how-viper-works.md").read_text())
    namespace: dict[str, Any] = {
        "__name__": "__main__",
        "metric": metric,
        "measure": measure,
        "MetricContext": MetricContext,
        "MetricConfig": MetricConfig,
    }
    for index in (0, 1):
        exec(
            compile(blocks[index], "docs/explanation/how-viper-works.md", "exec"),
            namespace,
        )
    declared = namespace["mse"]
    assert isinstance(declared, MetricDraft)
    assert declared.implementation is namespace["mean_squared_error"]
    metric_id = metric_definition(declared.implementation).metric_id
    sink = MeasurementSink(
        tmp_path / "measurements.jsonl",
        run_id="01ARZ3NDEKTSV4RRFFQ69G5FAV",
        attempt_id=1,
        stage_id="train",
        metric_id=metric_id,
    )
    handle = MetricHandle(
        declared.implementation, sink, MetricContext(config=declared.config)
    )
    namespace.update(
        context=StageContext(
            config=TrainConfig(),
            inputs={},
            outputs={},
            metrics={metric_id: handle},
            numpy_generators={},
        ),
        predictions=(1.0, 3.0),
        targets=(2.0, 5.0),
        epoch=7,
    )
    exec(compile(blocks[2], "docs/explanation/how-viper-works.md", "exec"), namespace)
    assert namespace["loss"] == 2.5
    saved = json.loads(sink.path.read_text())
    assert saved["fields"] == [["mean_squared_error", 0x4004000000000000]]
    assert (saved["producer"]["epoch"], saved["producer"]["step"]) == (7, 7)
    for predictions, targets in (((), ()), ((1.0,), (1.0, 2.0))):
        with pytest.raises(ValueError):
            handle.record(predictions, targets)
    assert len(sink.path.read_text().splitlines()) == 1


@pytest.mark.documentation(
    ("docs/explanation/how-viper-works.md", "python", (0, 1, 3, 4, 5))
)
def test_explanation_declarations_execute_and_open_the_estimator(
    tmp_path: Path,
) -> None:
    """Run the printed declarations with the tutorial's named stage definitions."""
    blocks = python_blocks((ROOT / "docs/explanation/how-viper-works.md").read_text())
    prerequisites = (
        "from examples.cpu_quickstart import fit, load_json, load_state\n"
        "from viper.authoring import experiment, input, replicate, stage, variant\n"
        "from viper.config import MetricConfig\n"
        "from viper.metrics import MetricContext, measure, metric, min\n"
        "from viper.outputs import output\n"
    )
    program = prerequisites + "\n\n".join(blocks[index] for index in (0, 1, 3, 4, 5))
    root = _workspace(tmp_path, program)
    completed = _execute_program(root)
    lines = completed.stdout.strip().splitlines()
    assert "status: succeeded" in lines
    model_line = next(line for line in lines if line.startswith("model: "))
    model_value = json.loads(model_line.removeprefix("model: "))
    assert model_value["weight"] == pytest.approx(2, abs=1e-5)
    result_line = next(line for line in lines if line.startswith("result: "))
    result_path = root / result_line.removeprefix("result: ")
    selected = artifact(result_path, root=root)
    assert isinstance(selected, FileObject)
    assert json.loads(selected.read_text()) == model_value


@pytest.mark.documentation(("docs/releases/0.5.0.md", "python", (0,)))
def test_release_storage_example_writes_and_reads_exact_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Execute the retained storage example in an isolated local workflow."""
    root = _workspace(tmp_path)
    monkeypatch.chdir(root)
    program = python_blocks((ROOT / "docs/releases/0.5.0.md").read_text())[0]
    namespace: dict[str, Any] = {"__name__": "__main__"}
    exec(compile(program, "docs/releases/0.5.0.md", "exec"), namespace)
    reference = namespace["refs"]["example.txt"]
    assert reference.sha256 == hashlib.sha256(b"example").hexdigest()
    assert reference.bytes == len(b"example")
    assert ArtifactStore(root).read(reference) == b"example"
