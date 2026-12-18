"""Planned acceptance tests for the PAC-02 output lifecycle."""

from __future__ import annotations

import inspect
from pathlib import Path
from typing import cast, get_type_hints

import pytest
from pydantic import ValidationError

import viper.artifact_values as artifacts
from viper.artifact_values import _FileObject
from viper.authoring import (
    BaseSpecDraft,
    StageDraftOutputRef,
    _freeze_stage,
    download,
    stage,
)
from viper.http import HttpRequestSpec, HttpRetrievalPolicy
from viper.ids import OutputName
from viper.outputs import (
    OutputDraft,
    output,
)
from viper.roles import DataRole
from viper.stages import DownloadApplication, DownloadResult, StageApplication

PAIR_BLOCK_ID = "P1-PAC-02"
REQUIREMENT_ID = "PAC-02"
PLANNED_DESTINATION = "tests/test_output_contract.py"


def _load_bytes(path: _FileObject) -> bytes:
    """Load one completed output for acceptance assertions."""
    return path.read_bytes()


def _draft(path: str) -> OutputDraft:
    """Declare one output through the approved public constructor."""
    return output(relative_path=path, loader=_load_bytes, data_role=DataRole.TRAIN)


def _request() -> HttpRequestSpec:
    """Declare one deterministic HTTP response for download validation."""
    return HttpRequestSpec.model_validate(
        {
            "url": "https://data.example.org/train.csv",
            "version": "2026-09-08",
            "expected_body_sha256": "0" * 64,
            "expected_body_bytes": 1,
        }
    )


def _policy() -> HttpRetrievalPolicy:
    """Allow only the deterministic test origin."""
    return HttpRetrievalPolicy(
        allowed_schemes=frozenset({"https"}),
        allowed_hosts=frozenset({"data.example.org"}),
        allowed_ports=frozenset({443}),
        max_redirects=0,
        max_body_bytes=1,
        timeout_seconds=1,
    )


def test_output_constructor_returns_an_output_draft() -> None:
    """Name pre-execution writes as outputs rather than artifacts."""
    assert isinstance(_draft("model.json"), OutputDraft)


def test_plain_file_freezes_without_a_workspace_loader(tmp_path: Path) -> None:
    """Persist the built-in check without looking up workspace source code."""
    plain = output(relative_path="train.csv", data_role=DataRole.TRAIN)
    selected = download(
        inputs={"dataset": _request()}, outputs={"dataset": plain}, policy=_policy()
    )
    application = _freeze_stage(
        tmp_path,
        "experiments/example/runs/baseline/01ARZ3NDEKTSV4RRFFQ69G5FAV",
        "download",
        {},
        selected.spec,
    )
    assert application.outputs["dataset"].loader is None
    assert (
        type(application).model_validate_json(application.model_dump_json())
        == application
    )


def test_resume_state_requires_a_loader() -> None:
    """Preserve the semantic checks on training state."""
    with pytest.raises(ValidationError, match="resume_state"):
        BaseSpecDraft(
            kind="train",
            outputs={
                "model": output(relative_path="model.bin", data_role=DataRole.TRAIN),
                "resume_state": output(
                    relative_path="resume.bin", data_role=DataRole.TRAIN
                ),
            },
        )


def test_flexible_stage_outputs_accept_workspace_names() -> None:
    """Return output references through the same mapping interface."""
    selected = download(
        inputs={"features": _request(), "index": _request()},
        outputs={
            "features": _draft("features.parquet"),
            "index": _draft("search.index"),
        },
        policy=_policy(),
    )
    assert selected.spec.outputs["features"].path == "features.parquet"
    assert selected.outputs["index"].output_name == "index"


@pytest.mark.parametrize(
    "outputs",
    [
        {},
        {"not-a-name": _draft("value.bin")},
        {"valid": {"path": "value.bin", "data_role": "train", "loader": 42}},
    ],
)
def test_output_mapping_validates_keys_and_values(outputs: dict) -> None:
    """Reject missing, invalidly named, and invalidly typed declarations."""
    with pytest.raises(ValidationError):
        download(inputs={"valid": _request()}, outputs=outputs, policy=_policy())


def test_draft_output_references_use_output_name() -> None:
    """Keep pre-execution output identity distinct from recorded artifacts."""
    annotations = get_type_hints(StageDraftOutputRef, include_extras=True)
    assert annotations["output_name"] == OutputName
    assert "artifact_name" not in annotations


@pytest.mark.parametrize(
    "kind,missing",
    [
        ("train", "model"),
        ("train", "resume_state"),
        ("eval", "predictions"),
    ],
)
def test_required_stage_output_names(kind: str, missing: str) -> None:
    """Enforce canonical training and evaluation names on the authoring draft."""
    values = {
        "model": _draft("model.json"),
        "resume_state": _draft("resume.pt"),
        "predictions": _draft("predictions.json"),
    }
    del values[missing]
    with pytest.raises(ValidationError, match=missing):
        BaseSpecDraft(kind=kind, outputs=values)


def test_stage_authoring_accepts_outputs_not_artifacts() -> None:
    """Use outputs for promises made before stage execution."""
    parameters = inspect.signature(stage).parameters
    assert "outputs" in parameters
    assert "artifacts" not in parameters


def test_download_authoring_accepts_outputs_not_artifacts() -> None:
    """Use outputs for files promised by an HTTP download stage."""
    parameters = inspect.signature(download).parameters
    assert "outputs" in parameters
    assert "artifacts" not in parameters


def test_download_spec_declares_outputs_before_execution() -> None:
    """Keep download promises separate from completed artifacts."""
    assert "outputs" in StageApplication.model_fields
    assert "artifacts" not in StageApplication.model_fields
    assert "outputs" in DownloadApplication.model_fields
    assert "artifacts" not in DownloadApplication.model_fields
    assert "artifacts" in DownloadResult.model_fields


def test_download_requires_matching_input_and_output_names() -> None:
    """Bind each HTTP request to the output that receives its body."""
    selected = download(
        inputs={"dataset": _request()},
        outputs={"other": _draft("train.csv")},
        policy=_policy(),
    )
    with pytest.raises(ValidationError, match="input and output names must match"):
        _freeze_stage(
            Path(__file__).resolve().parents[1],
            "experiments/example/runs/baseline/01ARZ3NDEKTSV4RRFFQ69G5FAV",
            "download",
            {},
            selected.spec,
        )


def test_download_rejects_bundle_outputs() -> None:
    """Require every downloaded response body to resolve as one file."""
    bundle = output(
        relative_path="downloaded",
        loader=_load_bytes,
        data_role=DataRole.TRAIN,
        kind="bundle",
    )
    selected = download(
        inputs={"dataset": _request()},
        outputs={"dataset": bundle},
        policy=_policy(),
    )
    with pytest.raises(ValidationError, match="outputs must be single files"):
        _freeze_stage(
            Path(__file__).resolve().parents[1],
            "experiments/example/runs/baseline/01ARZ3NDEKTSV4RRFFQ69G5FAV",
            "download",
            {},
            selected.spec,
        )


def test_resolved_results_remain_artifacts() -> None:
    """Retain artifact terminology after VIPER observes completed bytes."""
    assert hasattr(artifacts, "ResolvedArtifact")
    assert hasattr(artifacts, "ResolvedSingleFileArtifact")


def test_mapping_deserializes_to_the_declared_value_type() -> None:
    """Validate workspace-defined output values at the draft boundary."""
    selected = download(
        inputs={"report": _request()},
        outputs={
            "report": cast(
                OutputDraft,
                {
                    "path": "report.json",
                    "loader": _load_bytes,
                    "data_role": "test",
                },
            )
        },
        policy=_policy(),
    )
    assert isinstance(selected.spec.outputs["report"], OutputDraft)
