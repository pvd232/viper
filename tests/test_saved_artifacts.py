"""Test the public selector against a verified producer with repeated names."""

import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from tests.test_offload_workflow import _reference_selection, _workspace
from viper import Artifact, artifact
from viper.api import export_pointer
from viper.artifact_values import ArtifactPointer
from viper.authoring import _stage_inputs, input
from viper.catalog import CatalogArtifact, CatalogFile
from viper.cli import main
from viper.evidence import VerificationError
from viper.references import ArtifactRef
from viper.roles import DataRole
from viper.verification import VerificationSession


def test_saved_artifact_selection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Default, catalog and explicit selectors must keep the same occurrence."""
    _workspace(tmp_path)
    fetcher, pointer, producer, member = _reference_selection(tmp_path)
    fetcher.close()
    verify = Mock(return_value=producer)
    monkeypatch.setattr(VerificationSession, "verify_producer", verify)
    monkeypatch.chdir(tmp_path)
    selected = artifact(pointer.run, "model")
    verify.assert_called_once_with(pointer.run)
    assert isinstance(selected, Artifact)
    assert selected.name == "model" and selected.stage_id == "train"
    assert selected.run_id == producer.plan.run.run_id
    assert selected.data_role == DataRole.TRAIN
    assert selected.pointer == pointer
    restored = ArtifactPointer.model_validate_json(selected.pointer.model_dump_json())
    assert artifact(restored) == selected
    assert artifact(restored).pointer == restored
    with pytest.raises(ValueError, match="already specifies"):
        artifact(restored, "model")
    with pytest.raises(ValueError, match="already specifies"):
        artifact(restored, stage="train")
    wrong = restored.model_copy(
        update={
            "artifact": restored.artifact.model_copy(
                update={"artifact_name": "missing"}
            )
        }
    )
    with pytest.raises(ValueError, match="undeclared artifact"):
        artifact(wrong)
    assert selected == artifact(pointer.run)
    assert _stage_inputs((selected,)) == {"model": selected._input}
    assert _stage_inputs({"alias": selected}) == {"alias": selected._input}
    with pytest.raises(ValueError, match="absent"):
        artifact(pointer.run, "missing")
    with pytest.raises(ValueError, match="requires an artifact name"):
        artifact(pointer.run, stage="train")
    with pytest.raises(ValueError, match="beneath inputs"):
        input("alias", source=selected, path="outside/model")
    producer.resolved_stages["alternative"] = producer.resolved_stages["train"]
    with pytest.raises(ValueError, match="ambiguous.*alternative, train"):
        artifact(pointer.run, "model")
    assert selected == artifact(pointer.run, "model", stage="train")
    assert selected == artifact(pointer.run)
    row = CatalogArtifact(
        citation=ArtifactRef(digest=pointer.run.sha256).select("model"),
        run_id=producer.plan.run.run_id,
        kind="file",
        data_role=DataRole.TRAIN,
        files=(
            CatalogFile(
                snapshot=producer.attempts[0].resolved_stages[0].snapshot, file=member
            ),
        ),
        run=pointer.run,
        stage_id="train",
        artifact_name="model",
    )
    assert selected == artifact(row)
    with pytest.raises(ValueError, match="already specifies"):
        artifact(row, "model")


def test_cli_export_pointer_matches_python_selection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Export the same verified occurrence; reject invalid selections on both paths."""
    _workspace(tmp_path)
    fetcher, pointer, producer, _ = _reference_selection(tmp_path)
    fetcher.close()
    verify = Mock(return_value=producer)
    monkeypatch.setattr(VerificationSession, "verify_producer", verify)
    monkeypatch.setattr(
        "viper._artifact_selection.resolve_run_reference",
        lambda run, *, root: pointer.run,
    )
    monkeypatch.chdir(tmp_path)
    run_id = producer.plan.run.run_id
    approval = "https://example.com/project.git"
    expected = artifact(
        run_id,
        "model",
        stage="train",
        trusted_source_repositories=frozenset({approval}),
    ).pointer
    assert export_pointer(run=run_id, name="model", stage="train") == expected

    for selector in ([], ["model"], ["train.model"]):
        verify.reset_mock()
        assert main(["export", "pointer", run_id, *selector, "--trust", approval]) == 0
        result = ArtifactPointer.model_validate_json(capsys.readouterr().out)
        assert result == expected
        verify.assert_called_once_with(pointer.run)

    assert main(["--json", "export", "pointer", run_id, "train.model"]) == 0
    envelope = json.loads(capsys.readouterr().out)
    assert envelope["operation"] == "export_pointer"
    assert ArtifactPointer.model_validate(envelope["result"]) == expected

    producer.resolved_stages["alternative"] = producer.resolved_stages["train"]
    with pytest.raises(ValueError, match="ambiguous"):
        artifact(run_id, "model")
    for selector in ("model", "missing", "train.missing", "train."):
        assert main(["export", "pointer", run_id, selector]) == 1
        output = capsys.readouterr()
        assert output.out == "" and "Error:" in output.err

    verify.side_effect = VerificationError("invalid producer")
    with pytest.raises(VerificationError):
        artifact(run_id, "model", stage="train")
    assert main(["--json", "export", "pointer", run_id, "train.model"]) == 1
    assert json.loads(capsys.readouterr().out)["code"] == "verification_failed"
