"""Execute reference and explanation snippets against real local VIPER objects."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock, create_autospec

import numpy as np
import pytest
import torch

from tests._documentation import ROOT, python_blocks
from viper import Artifact, api, artifact, methods, metrics, publication
from viper import _subprocess as subprocess
from viper.api import OPERATIONS
from viper.config import TrainConfig
from viper.metrics import (
    MeasurementSink,
    MetricDraft,
    MetricHandle,
    _MetricInputs,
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
    (root / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
    )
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


@pytest.mark.documentation(("docs/reference/api.md", "python", (0, 11)))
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
    monkeypatch.chdir(root)
    (root / "config").mkdir(exist_ok=True)
    snippet = python_blocks((ROOT / "docs/reference/api.md").read_text())[11]
    values = {"run_id": result_path.parent.name}
    exec(snippet, values)
    model = artifact(result_path, root=root)
    assert values["model"] == model
    assert isinstance(model, Artifact)
    assert json.loads(model.read_text())["weight"] == pytest.approx(2, abs=1e-5)


@pytest.mark.documentation(("docs/reference/api.md", "python", (12,)))
def test_api_reference_validates_a_stage_and_discovers_capabilities(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Execute the typed calls against a valid saved stage and live registry."""
    (tmp_path / "stage").mkdir()
    shutil.copy(ROOT / "tests/data/download_stage.yaml", tmp_path / "stage/spec.yaml")
    monkeypatch.chdir(tmp_path)
    program = python_blocks((ROOT / "docs/reference/api.md").read_text())[12]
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
@pytest.mark.usefixtures("metric_workspace")
def test_explanation_metric_records_the_printed_measurement(tmp_path: Path) -> None:
    """Execute the metric declaration and recording fragment with a durable sink."""
    blocks = python_blocks((ROOT / "docs/explanation/how-viper-works.md").read_text())
    namespace: dict[str, Any] = {
        "__name__": "__main__",
        "metric": metric,
        "measure": measure,
    }
    # The metric compiler reads the function's source from its code filename.
    program = tmp_path / "documented_metric.py"
    source = "\n\n".join(blocks[:2])
    program.write_text(source)
    exec(compile(source, str(program), "exec"), namespace)
    declared = namespace["mse"]
    assert isinstance(declared, MetricDraft)
    assert declared.implementation is namespace["training_mse"]
    metric_id = metric_definition(declared.implementation).metric_id
    sink = MeasurementSink(
        tmp_path / "measurements.jsonl",
        run_id="01ARZ3NDEKTSV4RRFFQ69G5FAV",
        attempt_id=1,
        stage_id="train",
        metric_id=metric_id,
    )
    handle = MetricHandle(
        declared.implementation, sink, _MetricInputs(config=declared.config)
    )
    namespace.update(
        context=StageContext(
            config=TrainConfig(),
            inputs={},
            outputs={},
            metrics={declared.implementation: handle},
            numpy_generators={},
        ),
        predictions=(1.0, 3.0),
        targets=(2.0, 5.0),
        epoch=7,
    )
    exec(compile(blocks[2], "docs/explanation/how-viper-works.md", "exec"), namespace)
    assert namespace["loss"] == 2.5
    saved = json.loads(sink.path.read_text())
    assert saved["fields"] == [["value", 0x4004000000000000]]
    assert (saved["producer"]["epoch"], saved["producer"]["step"]) == (7, 7)
    for predictions, targets in (((), ()), ((1.0,), (1.0, 2.0))):
        with pytest.raises(ValueError):
            handle.evaluate(predictions, targets)
    assert len(sink.path.read_text().splitlines()) == 1


@pytest.mark.documentation(
    ("docs/explanation/how-viper-works.md", "python", (0, 1, 3, 4, 5))
)
def test_explanation_declarations_execute_and_open_the_estimator(
    tmp_path: Path,
) -> None:
    """Run the printed declarations with the tutorial's named stage definitions."""
    blocks = python_blocks((ROOT / "docs/explanation/how-viper-works.md").read_text())
    # Define fit and the metric in the same module so both use the same callable.
    tutorial = python_blocks((ROOT / "docs/tutorials/getting-started.md").read_text())
    assert tutorial[0].endswith(blocks[0])
    program = "\n\n".join((tutorial[0], tutorial[1], blocks[1], *blocks[3:6]))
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
    assert isinstance(selected, Artifact)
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


@pytest.mark.documentation(("docs/reference/api.md", "python", (5,)))
def test_documented_paper_citation() -> None:
    """Check the example binds the requested field to the selected run."""
    paper = create_autospec(publication.Paper, instance=True)
    snippet = python_blocks((ROOT / "docs/reference/api.md").read_text())[5]
    exec(snippet, {"paper": paper, "run_id": "01ARZ3NDEKTSV4RRFFQ69G5FAV"})
    paper.cite.assert_called_once_with(
        "p7.hold.pearson_delta",
        run_id="01ARZ3NDEKTSV4RRFFQ69G5FAV",
        metric_id="pearson_delta",
        field="mean_hold",
    )


@pytest.mark.documentation(
    ("docs/reference/api.md", "python", (6, 7, 8)),
    ("docs/engineering/field-provenance.md", "python", (0,)),
)
def test_documented_computation_fields() -> None:
    """Run the registered methods, then follow the selected field across stage calls."""
    snippets = python_blocks((ROOT / "docs/reference/api.md").read_text())
    values: dict[str, Any] = {"__name__": __name__}
    exec(snippets[6], values)
    exec(snippets[8], values)
    assert values["prediction_error"](np.array([1, 3]), np.array([0, 2])) == 1

    # Only a stage can issue references. Keep a distinct selected field
    # on the stage double so copying the raw assignment tuple would fail.
    context = create_autospec(StageContext, instance=True)
    fit = context.result.return_value
    fit.assignments.ref = fit.ref.select.return_value
    context.evaluate.side_effect = [fit, values["score"], values["score"]]
    values["context"] = context
    exec(snippets[7], values)
    fit.ref.select.assert_called_once_with("assignments")
    guide = ROOT / "docs/engineering/field-provenance.md"
    exec(python_blocks(guide.read_text())[0], values)
    context.result.assert_called_once_with("model", methods.kmeans)
    context.evaluate.assert_called_with(
        metrics.silhouette_score, values["points"], fit.assignments
    )


@pytest.mark.documentation(("docs/reference/api.md", "python", (1, 2, 3, 4)))
def test_documented_project_rate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exercise the example against an external project and a prior run fixture."""
    monkeypatch.chdir(tmp_path)
    snippets = python_blocks((ROOT / "docs/reference/api.md").read_text())
    spec = metrics.RationalSpec(
        root=tmp_path,
        module="Local",
        definition="PopulationRate.rate",
        inputs=("kept", "total"),
        sha256="0" * 64,
    )
    monkeypatch.setitem(
        sys.modules,
        "bami.proofs",
        SimpleNamespace(PopulationRate=SimpleNamespace(rate=spec)),
    )
    context = create_autospec(StageContext, instance=True)
    sample = context.evaluate.return_value
    sample.exact.return_value = Fraction(2, 3)
    node = SimpleNamespace(
        kind="metric_result", metric_id="population_rate", citation="rate"
    )
    monkeypatch.setattr(metrics, "compile", Mock(return_value=spec))
    monkeypatch.setattr(metrics, "evaluate", Mock(return_value=sample))
    monkeypatch.setattr(
        api, "lineage", Mock(return_value=SimpleNamespace(nodes=[node]))
    )
    load = Mock(return_value=sample)
    monkeypatch.setattr(metrics, "load", load)
    monkeypatch.setattr(publication, "document", Mock(return_value=b"report"))
    verify = Mock()
    monkeypatch.setattr(publication, "verify", verify)
    monkeypatch.setattr(publication, "verify_result", Mock(return_value=sample))
    values: dict[str, Any] = dict(
        __name__=__name__,
        context=context,
        kept=2,
        total=3,
        epoch=1,
        step=2,
        run_id="run",
    )
    for i in range(1, 5):
        exec(snippets[i], values)
    rate = values["population_rate"]
    assert rate(Fraction(2), Fraction(3)) == values["ratio"] == Fraction(2, 3)
    context.evaluate.assert_called_once_with(
        rate, 2, 3, epoch=1, step=2, require_certified=True
    )
    load.assert_called_with("rate")
    verify.assert_called_once_with(b"report", computation=rate, result=sample)


@pytest.mark.documentation(
    ("docs/engineering/metric-api-preview.md", "python", (0, 1, 2))
)
def test_documented_external_panel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Run the pair formula and exercise the BAMI adapter without a production bank."""
    blocks = python_blocks(
        (ROOT / "docs/engineering/metric-api-preview.md").read_text()
    )
    groups = {"x": np.array([[1, 2]]), "y": np.array([[3, 4]])}
    context = create_autospec(StageContext, instance=True)
    values: dict[str, Any] = dict(__name__=__name__, context=context, groups=groups)
    exec(blocks[0], values)
    score = values["pair_score"]
    assert score(**groups) == {"dot": 11, "distance2": 8}
    exec(blocks[1], values)
    context.evaluate.assert_called_once_with(score, **groups, epoch=1, step=2)
    panel = Mock()
    panel.restart_groups.return_value = groups
    monkeypatch.setenv("BAMI_PORTABLE_INPUTS", str(tmp_path))
    monkeypatch.setitem(
        sys.modules,
        "bami.diagnostics.compiled_restart",
        SimpleNamespace(restart_metric=score),
    )
    monkeypatch.setitem(
        sys.modules,
        "bami.diagnostics.restart_panel",
        SimpleNamespace(recover_panel=lambda path: panel),
    )
    preview = Mock(eligible=True)
    result = Mock()
    monkeypatch.setattr(metrics, "compile", Mock(return_value=preview))
    monkeypatch.setattr(metrics, "evaluate", Mock(return_value=result))
    check = SimpleNamespace(
        subject=result.ref, fields=SimpleNamespace(decision="passed")
    )
    audit = Mock(return_value=check)
    monkeypatch.setattr(metrics, "audit", audit)
    exec(blocks[2], values)
    panel.restart_groups.assert_called_once_with(programs=(13, 15), restarts=(5, 6))
    result.exact.assert_called_once_with("same_minus_swapped")
    audit.assert_called_once_with(result.ref)
