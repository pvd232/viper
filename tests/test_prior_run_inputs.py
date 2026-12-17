"""Verify prior-run artifact pointers created during plan compilation."""

import hashlib
from pathlib import Path

import pytest

from tests.test_storage import InMemoryViperCloudProvider, install_in_memory_cloud
from viper._source import RunFetcher
from viper._verification.storage import fetch_local_file_bytes
from viper.artifact_values import ArtifactPointer, StageArtifactRef
from viper.authoring import RunArtifactDraft, _freeze_input
from viper.inputs import StoredInputRef
from viper.references import (
    GcsStageResultSnapshotRef,
    LocalStageResultSnapshotRef,
    PointerFile,
    RunFile,
    StoredFile,
    is_gcs_file,
    is_local_file,
)
from viper.roles import DataRole
from viper.serialization import parse_yaml_bytes
from viper.storage import ArtifactStore, ViperCloudDestination


def _publish_run(root: Path, path: str, raw: bytes = b"resolved run") -> RunFile:
    """Publish one terminal document and return its bound local reference."""
    reference = ArtifactStore(root).resolved_files({path: raw})[0]
    return RunFile.model_validate(reference.model_dump(mode="python"))


def test_prior_run_input_publishes_verified_pointer(tmp_path) -> None:
    """Publish one exact pointer for a selected prior-run artifact."""
    run = _publish_run(
        tmp_path,
        "experiments/source/runs/base/run/resolved.yaml",
    )
    draft = RunArtifactDraft(
        run=run,
        artifact=StageArtifactRef(stage_id="download", artifact_name="dataset"),
        path="inputs/datasets/toy/current.bin",
        data_role=DataRole.TRAIN,
    )

    frozen = _freeze_input(tmp_path, {}, draft)

    assert isinstance(frozen, StoredInputRef)
    assert frozen.materialization == "attempt_workspace"
    assert isinstance(frozen.pointer, PointerFile)
    raw = ArtifactStore(tmp_path).read(frozen.pointer.stored_at)
    assert len(raw) == frozen.pointer.bytes
    assert hashlib.sha256(raw).hexdigest() == frozen.pointer.sha256
    assert ArtifactPointer.model_validate(parse_yaml_bytes(raw)) == ArtifactPointer(
        run=run,
        artifact=draft.artifact,
    )
    assert frozen.pointer.stored_at.path == (
        f".viper/pointers/{run.sha256}/download/dataset.pointer.yaml"
    )


def test_prior_run_input_rejects_non_input_destination_before_pointer_publication(
    tmp_path: Path,
) -> None:
    """Reject an invalid consumer path before publishing its artifact pointer."""
    run = _publish_run(
        tmp_path,
        "experiments/source/runs/base/run/resolved.yaml",
    )
    with pytest.raises(ValueError, match="stored input path must be beneath inputs/"):
        RunArtifactDraft(
            run=run,
            artifact=StageArtifactRef(stage_id="download", artifact_name="dataset"),
            path="experiments/consumer/dataset.bin",
            data_role=DataRole.TRAIN,
        )

    assert not (tmp_path / ".viper/pointers").exists()


def test_prior_run_pointer_uses_the_selected_cloud_destination(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Publish a generated pointer directly to the bound cloud project."""
    run = RunFile.at(
        sha256="a" * 64,
        bytes=10,
        stored_at=StoredFile(
            snapshot=GcsStageResultSnapshotRef(
                bucket="test-bucket",
                prefix="viper",
                owner="machina",
                workspace="source_models",
                revision="b" * 64,
            ),
            path="experiments/source/runs/base/run/resolved.yaml",
        ),
    )
    draft = RunArtifactDraft(
        run=run,
        artifact=StageArtifactRef(stage_id="download", artifact_name="dataset"),
        path="inputs/datasets/toy/current.bin",
        data_role=DataRole.TRAIN,
    )
    destination = ViperCloudDestination(owner="machina", workspace="weekend_models")
    client = InMemoryViperCloudProvider(tmp_path)
    install_in_memory_cloud(monkeypatch, tmp_path, client)

    frozen = _freeze_input(
        tmp_path,
        {},
        draft,
        destination=destination,
    )

    assert isinstance(frozen, StoredInputRef)
    pointer = frozen.pointer
    assert isinstance(pointer, PointerFile)
    assert is_gcs_file(pointer.stored_at)
    assert pointer.stored_at.snapshot.owner == destination.owner
    assert pointer.stored_at.snapshot.workspace == destination.workspace


def test_cloud_pointer_rejects_a_local_producer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stop before publishing a pointer that cannot work off-machine."""
    draft = RunArtifactDraft(
        run=RunFile.at(
            sha256="a" * 64,
            bytes=10,
            stored_at=StoredFile(
                snapshot=LocalStageResultSnapshotRef(
                    workspace=tmp_path, commit="b" * 64
                ),
                path="experiments/source/runs/base/run/resolved.yaml",
            ),
        ),
        artifact=StageArtifactRef(stage_id="download", artifact_name="dataset"),
        path="inputs/datasets/toy/current.bin",
        data_role=DataRole.TRAIN,
    )

    client = InMemoryViperCloudProvider(tmp_path)
    install_in_memory_cloud(monkeypatch, tmp_path, client)
    with pytest.raises(ValueError, match="storage_graph_unreachable"):
        _freeze_input(
            tmp_path,
            {},
            draft,
            destination=ViperCloudDestination(
                owner="machina",
                workspace="weekend_models",
            ),
        )


def test_local_pointer_accepts_a_run_from_another_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep a cross-workspace pointer connected to its producer store."""
    producer = tmp_path / "producer"
    consumer = tmp_path / "consumer"
    producer.mkdir()
    consumer.mkdir()
    run = _publish_run(producer, "runs/source/resolved.yaml")
    draft = RunArtifactDraft(
        run=run,
        artifact=StageArtifactRef(stage_id="build", artifact_name="dataset"),
        path="inputs/dataset.bin",
        data_role=DataRole.TRAIN,
    )

    stored = _freeze_input(consumer, {}, draft)

    assert is_local_file(run.stored_at)
    assert isinstance(stored, StoredInputRef)
    assert isinstance(stored.pointer, PointerFile)
    assert is_local_file(stored.pointer.stored_at)
    assert (
        RunFetcher(
            consumer,
            ArtifactStore(consumer),
            "",
        )(run.stored_at)
        == b"resolved run"
    )
    assert stored.pointer.stored_at.snapshot.workspace == consumer
    pointer_raw = ArtifactStore(consumer).read(stored.pointer.stored_at)
    assert ArtifactPointer.model_validate(parse_yaml_bytes(pointer_raw)).run == run
    monkeypatch.chdir(consumer)
    assert fetch_local_file_bytes(run.stored_at) == b"resolved run"


def test_local_pointer_rejects_a_missing_producer_revision(tmp_path) -> None:
    """Reject a producer reference whose content revision is unavailable."""
    producer = tmp_path / "producer"
    consumer = tmp_path / "consumer"
    producer.mkdir()
    consumer.mkdir()
    run = _publish_run(producer, "runs/source/resolved.yaml")
    assert is_local_file(run.stored_at)
    run = run.model_copy(
        update={
            "stored_at": run.stored_at.model_copy(
                update={
                    "snapshot": run.stored_at.snapshot.model_copy(
                        update={"commit": "0" * 64}
                    )
                }
            )
        }
    )
    draft = RunArtifactDraft(
        run=run,
        artifact=StageArtifactRef(stage_id="build", artifact_name="dataset"),
        path="inputs/dataset.bin",
        data_role=DataRole.TRAIN,
    )

    with pytest.raises(ValueError, match="storage_graph_unreachable"):
        _freeze_input(consumer, {}, draft)

    assert not (consumer / ".viper/pointers").exists()
