"""Exercise the regional save fence and ordinary HF admission without network I/O."""

from pathlib import Path

import pytest

from tests.test_storage import InMemoryViperCloudProvider, install_in_memory_cloud
from viper import _offload, _workspace_save, api
from viper._cloud import GcsRepository
from viper._source import run_git
from viper._storage_registry import StorageRegistry, StorageRegistryError
from viper.artifact_values import ResolvedSingleFileArtifact
from viper.cloud import PublicationTarget, ViperCloud
from viper.execution._offload_worker import drain_once
from viper.references import CloudFileRef, LocalStageResultSnapshotRef, SnapshotFileRef
from viper.serialization import document_digest
from viper.storage import ArtifactStore


class _RegionalBucket(InMemoryViperCloudProvider):
    generation = "42"

    def verify_file(self, reference: CloudFileRef, identity: SnapshotFileRef) -> str:
        """Attach a generation to the existing fake provider's content check."""
        super().verify_file(reference, identity)
        return self.generation

    def file_version(self, reference: CloudFileRef) -> str:
        """Model a replacement that preserves identical bytes."""
        return self.generation


@pytest.fixture
def regional(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _RegionalBucket:
    """Allow only the GCS operation to run during save."""
    (tmp_path / "viper.toml").write_text(
        "[workspace]\nschema_version = 2\n"
        '[storage]\ndestination = "viper://owner/models"\n'
        '[viper_cloud]\nprovider = "gcs"\nbucket = "test-bucket"\n'
    )
    provider = _RegionalBucket(tmp_path)
    cloud = install_in_memory_cloud(monkeypatch, tmp_path, provider)

    def service(cls, root, target: PublicationTarget):
        assert isinstance(target.repository, GcsRepository)
        return cloud

    monkeypatch.setattr(ViperCloud, "for_target", classmethod(service))
    monkeypatch.setattr(_offload, "start_publication_worker", lambda root: None)
    monkeypatch.setattr(_workspace_save, "start_publication_worker", drain_once)
    monkeypatch.setenv("VIPER_HF_REPOSITORY", "owner/data")
    ArtifactStore(tmp_path).write({"one.bin": b"first"}, destination="local")
    return provider


def test_handoff(tmp_path: Path, regional: _RegionalBucket) -> None:
    """Fence registration, publish once and recover the same HF job after retry."""
    assert api.save(root=tmp_path, plan=True, handoff=True).status == "plan"
    store = ArtifactStore(tmp_path)
    store.write({"two.bin": b"second"}, destination="local")
    result = api.save(root=tmp_path, handoff=True, timeout_seconds=5)
    path = result.handoff_operation
    assert result.status == "complete" and path is not None
    operation = _offload.load_operation(path)
    assert operation.status == "succeeded" and not operation.published
    assert operation.targets[0].repository.provider == "huggingface"
    assert len(operation.jobs) == len(regional.upload_calls) == 2
    registry = StorageRegistry(tmp_path)
    for job in _offload._jobs(path, operation):
        (copy,) = registry.backings(job.inventory.source)
        assert job.source_copy_digest == document_digest(copy)
        with registry._transaction() as db:
            assert registry.source_is_pending(job.inventory.source_files[0], db)
    assert _workspace_save._plan(tmp_path, operation.targets[0]).pending == (path,)
    assert api.save(root=tmp_path, handoff=True).handoff_operation == path
    assert len(regional.upload_calls) == 2
    assert (
        len(
            [
                op
                for op in _offload.operations(tmp_path).values()
                if op.targets == operation.targets
            ]
        )
        == 1
    )
    run_git(tmp_path, "init", "-q")
    assert not api.publication_status(root=tmp_path, operation_path=path).cleaned
    gcs_path, gcs = next(
        (p, op)
        for p, op in _offload.operations(tmp_path).items()
        if op.targets and op.targets != operation.targets
    )
    _offload.save_operation(gcs_path, gcs.model_copy(update={"cleaned": True}))
    assert api.publication_status(root=tmp_path, operation_path=gcs_path).cleaned
    with pytest.raises(StorageRegistryError, match="closed"):
        store.write({"late.bin": b"late"}, destination="local")
    item = registry.inventories()[0]
    assert isinstance(item.source, LocalStageResultSnapshotRef)
    member = item.source_files[0]
    artifact = ResolvedSingleFileArtifact(relative_path=member.path, file=member)
    with pytest.raises(StorageRegistryError, match="closed"):
        registry.register_artifact(item.source, member.path, artifact)
    registry.open_save_epoch()
    registry.register_artifact(item.source, member.path, artifact)
    store.write({"late.bin": b"late"}, destination="local")


@pytest.mark.parametrize(
    "fault", ["target", "generation", "journal", "inventory", "local-only"]
)
def test_handoff_rejects(
    tmp_path: Path,
    regional: _RegionalBucket,
    monkeypatch: pytest.MonkeyPatch,
    fault: str,
) -> None:
    """Never authorize release with stale proof or an altered final selection."""
    assert api.save(root=tmp_path, timeout_seconds=5).status == "complete"
    if fault == "local-only":
        path, operation = next(
            (p, op) for p, op in _offload.operations(tmp_path).items() if op.jobs
        )
        extra = operation.refs[0].model_copy(update={"sha256": "0" * 64})
        _offload.save_operation(
            path, operation.model_copy(update={"refs": (*operation.refs, extra)})
        )
    before = _offload.operations(tmp_path)
    if fault == "generation":
        regional.generation = "43"
    elif fault == "journal":
        for path in (tmp_path / ".viper/publications").glob("*/journals/*.json"):
            path.write_text("{}")
    elif fault in {"target", "inventory"}:
        original = _workspace_save._plan

        def changed(root, target):
            plan = original(root, target)
            if fault == "target":
                monkeypatch.setenv("VIPER_HF_REPOSITORY", "other/data")
            elif fault == "inventory":
                monkeypatch.setattr(StorageRegistry, "inventories", lambda self: ())
            return plan

        monkeypatch.setattr(_workspace_save, "_plan", changed)
    with pytest.raises(api.ViperError):
        api.save(root=tmp_path, handoff=True)
    assert _offload.operations(tmp_path) == before


def test_interrupted_handoff(
    tmp_path: Path, regional: _RegionalBucket, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A lost final write leaves no visible partial work and reuses the source pin."""
    api.save(root=tmp_path, timeout_seconds=5)
    original = _offload.write_synchronized
    attempted = []

    def interrupt(path, raw):
        if path.name == "operation.json":
            attempted.append(path)
            raise OSError("disk interrupted")
        original(path, raw)

    with monkeypatch.context() as context:
        context.setattr(_offload, "write_synchronized", interrupt)
        with pytest.raises(api.ViperError):
            api.save(root=tmp_path, handoff=True)
    assert not attempted[0].exists()
    assert api.save(root=tmp_path, handoff=True).handoff_operation == attempted[0]
    monkeypatch.setenv("VIPER_HF_REPOSITORY", "other/data")
    with pytest.raises(api.ViperError):
        api.save(root=tmp_path, handoff=True)
    assert len(regional.upload_calls) == 1


def test_handoff_timeout(
    tmp_path: Path, regional: _RegionalBucket, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An incomplete GCS save leaves registration fenced and no HF work visible."""
    with monkeypatch.context() as context:
        context.setattr(_workspace_save, "start_publication_worker", lambda root: None)
        result = api.save(root=tmp_path, handoff=True, timeout_seconds=0.01)
    assert result.status == "incomplete" and result.handoff_operation is None
    assert not regional.upload_calls
    with pytest.raises(StorageRegistryError, match="closed"):
        ArtifactStore(tmp_path).write({"late": b"late"}, destination="local")
    assert api.save(root=tmp_path, handoff=True, timeout_seconds=5).handoff_operation
