"""Exercise the regional save fence and ordinary HF admission without network I/O."""

import json
from pathlib import Path

import pytest

from tests.test_cloud_service import _managed_hub, _PublicDataset
from tests.test_gcs_storage import _Client, _client
from tests.test_storage import InMemoryViperCloudProvider, install_in_memory_cloud
from viper import _offload, _workspace_save, api, retention
from viper._cloud import CloudRateLimitError, GcsRepository
from viper._source import run_git
from viper._storage_locks import PayloadLocks
from viper._storage_registry import StorageRegistry, StorageRegistryError
from viper.artifact_values import ResolvedSingleFileArtifact
from viper.cloud import PublicationTarget, ViperCloud
from viper.execution._offload_worker import drain_once, regional_pass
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
def empty_regional(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _RegionalBucket:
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
    return provider


@pytest.fixture
def regional(tmp_path: Path, empty_regional: _RegionalBucket) -> _RegionalBucket:
    """Start with a registered snapshot eligible for handoff."""
    ArtifactStore(tmp_path).write({"one.bin": b"first"}, destination="local")
    return empty_regional


def test_empty_handoff_keeps_registration_open(
    tmp_path: Path, empty_regional: _RegionalBucket
) -> None:
    """An empty retry must not fence the first real snapshot or create a job."""
    for _ in range(2):
        with pytest.raises(_offload.PublicationError, match="registered inventory"):
            _workspace_save.save_workspace(root=tmp_path, handoff=True)
    assert not empty_regional.upload_calls
    assert not list((tmp_path / ".viper/publications").glob("*/operation.json"))
    ArtifactStore(tmp_path).write({"first.bin": b"first"}, destination="local")
    result = api.save(root=tmp_path, handoff=True, timeout_seconds=5)
    assert result.handoff_operation is not None
    assert len(empty_regional.upload_calls) == 1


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


@pytest.fixture
def staging(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[Path, _Client, str]:
    """Use production adapters over an isolated fake GCS bucket and public Hub."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("VIPER_STAGING_BUCKET", "mantra-fixture")
    monkeypatch.setenv(
        "VIPER_HF_TOKEN_SECRET", "projects/fixture/secrets/dummy/versions/1"
    )
    monkeypatch.setenv("VIPER_HF_REPOSITORY", "owner/data")
    run_git(tmp_path, "init", "-q")
    (tmp_path / "viper.toml").write_text(
        "[workspace]\nschema_version = 2\n"
        '[storage]\ndestination = "viper://owner/models"\n'
        '[viper_cloud]\nprovider = "gcs"\nbucket = "mantra-fixture"\n'
    )
    provider, fake = _client(tmp_path)
    remote = _PublicDataset(tmp_path / "hub-cache")
    hf = _managed_hub(tmp_path, remote)
    monkeypatch.setattr(hf, "_download", remote.download)
    monkeypatch.setattr(hf, "configure_offload", lambda: None)

    def service(cls, root, target: PublicationTarget):
        selected = provider if isinstance(target.repository, GcsRepository) else hf
        return ViperCloud(root, target.repository, provider=selected)

    monkeypatch.setattr(ViperCloud, "for_target", classmethod(service))
    monkeypatch.setattr(_workspace_save, "start_publication_worker", drain_once)
    ArtifactStore(tmp_path).write(
        {"one.bin": b"first", "alias": b"first"}, destination="local"
    )
    result = api.save(root=tmp_path, handoff=True, timeout_seconds=5)
    assert result.handoff_operation is not None
    (key,) = [name for name in fake.value.objects if "/blobs/" in name]
    fake.value.objects[key + "-sibling"] = (b"unrelated", {}, 999)
    return result.handoff_operation, fake, key


def test_cleanup(tmp_path: Path, staging: tuple[Path, _Client, str]) -> None:
    """Reader and publication pins defer staging removal without reuploading."""
    path, fake, key = staging
    registry = StorageRegistry(tmp_path)
    (inventory,) = registry.inventories()
    before = dict(fake.value.objects)
    with PayloadLocks(tmp_path).reader(inventory.source_files[0]):
        assert drain_once(tmp_path, regional=path.parent.name) is not None
        status = api.publication_status(root=tmp_path, operation_path=path)
        assert status.status == "complete" and not status.cleaned
        assert fake.value.objects == before
    registry.pin_source(inventory.source, "another-publication")
    drain_once(tmp_path, regional=path.parent.name)
    assert not _offload.load_operation(path).cleaned
    assert fake.value.objects == before
    registry.unpin_source("another-publication")
    drain_once(tmp_path, regional=path.parent.name)
    assert api.publication_status(root=tmp_path, operation_path=path).cleaned
    del before[key]
    assert fake.value.objects == before


@pytest.mark.parametrize(
    "fault",
    [
        "replacement",
        "unowned",
        "external",
        "reopened",
        "journal",
        "digest",
        "missing",
        "target",
        "closure",
        "discovery",
        "proof",
    ],
)
def test_cleanup_rejects(
    tmp_path: Path,
    staging: tuple[Path, _Client, str],
    fault: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reject incomplete proof and byte-identical replacement generations."""
    path, fake, key = staging
    registry = StorageRegistry(tmp_path)
    (inventory,) = registry.inventories()
    with PayloadLocks(tmp_path).reader(inventory.source_files[0]):
        drain_once(tmp_path, regional=path.parent.name)
    operation = _offload.load_operation(path)
    assert operation.published and not operation.cleaned
    job_path = path.parent / "jobs" / f"{operation.jobs[0]}.json"
    job = _offload.load_job(job_path)
    if fault == "replacement":
        raw, metadata, generation = fake.value.objects[key]
        fake.value.objects[key] = (raw, metadata, generation + 1)
    elif fault == "external":
        monkeypatch.delenv("VIPER_STAGING_BUCKET")
    elif fault == "unowned":
        fake.value.objects[key][1].pop("viper-staging")
    elif fault == "reopened":
        registry.open_save_epoch()
    elif fault == "journal":
        (journal,) = [
            p
            for p in path.parent.parent.glob("*/journals/*.json")
            if p.parent.parent != path.parent
        ]
        data = json.loads(journal.read_text())
        data["versions"][job.source_copy_digest].pop("alias")
        journal.write_text(json.dumps(data))
    elif fault in ("digest", "missing"):
        digest = None if fault == "missing" else "0" * 64
        _offload.save_job(
            job_path, job.model_copy(update={"source_copy_digest": digest})
        )
    elif fault == "target":
        config = tmp_path / "viper.toml"
        config.write_text(
            config.read_text().replace("mantra-fixture", "external-bucket")
        )
    elif fault == "proof":
        _offload.save_job(job_path, job.model_copy(update={"copies": ()}))
    else:
        update = (
            {"status": "failed"}
            if fault == "closure"
            else {"published": False, "ready_at": 1e12}
        )
        _offload.save_operation(path, operation.model_copy(update=update))
    before = dict(fake.value.objects)
    drain_once(tmp_path, regional=path.parent.name)
    assert fake.value.objects == before
    assert not _offload.load_operation(path).cleaned


def test_regional_quota_checkpoint(
    tmp_path: Path, staging: tuple[Path, _Client, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A throttled regional worker exits without spending a failed-upload attempt."""
    path, _, _ = staging
    calls = []

    def throttle(*args, **kwargs):
        calls.append(1)
        raise CloudRateLimitError("quota", 3600)

    monkeypatch.setattr("viper.execution._offload_worker._publish_snapshot", throttle)
    ident = path.parent.name
    deadline = drain_once(tmp_path, regional=ident)
    assert deadline and drain_once(tmp_path, regional=ident) == deadline
    operation = _offload.load_operation(path)
    (job,) = _offload._jobs(path, operation)
    assert job.ready_at == deadline == operation.ready_at
    assert job.status == "pending" and job.attempts == 0 and calls == [1]


@pytest.mark.parametrize(
    "fault",
    [
        "digest",
        "missing",
        "generation",
        "deleted",
        "journal",
        "epoch",
        "inventory",
        "target",
        "pin",
        "orphan",
        "pointer",
    ],
)
def test_validate_staging_before_publication(
    tmp_path: Path,
    staging: tuple[Path, _Client, str],
    fault: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failed proof must stop the regional worker before even opening the Hub."""
    path, fake, key = staging
    operation = _offload.load_operation(path)
    (job,) = _offload._jobs(path, operation)
    job_path = path.parent / "jobs" / f"{operation.jobs[0]}.json"
    registry = StorageRegistry(tmp_path)
    calls = []
    original = ViperCloud.for_target

    def service(cls, root, target: PublicationTarget):
        if not isinstance(target.repository, GcsRepository):
            calls.append(target)
            raise AssertionError("unexpected Hub client")
        return original(root, target)

    monkeypatch.setattr(ViperCloud, "for_target", classmethod(service))
    retention.validate_staging(operation)
    if fault in ("digest", "missing"):
        value = None if fault == "missing" else "0" * 64
        _offload.save_job(
            job_path, job.model_copy(update={"source_copy_digest": value})
        )
    elif fault == "generation":
        raw, metadata, generation = fake.value.objects[key]
        fake.value.objects[key] = (raw, metadata, generation + 1)
    elif fault == "deleted":
        fake.value.objects.pop(key)
    elif fault == "journal":
        (journal,) = path.parent.parent.glob("*/journals/*.json")
        data = json.loads(journal.read_text())
        data["versions"][job.source_copy_digest]["alias"] = "12345"
        journal.write_text(json.dumps(data))
    elif fault == "pointer":
        (pointer,) = (tmp_path / ".viper/pointers/versions").glob("*.sha256")
        pointer.write_text("0" * 64 + "\n")
    elif fault == "epoch":
        registry.open_save_epoch()
    elif fault == "inventory":
        with registry._transaction(write=True) as cnx:
            cnx.execute("UPDATE save_epoch SET inventory = ?", ("0" * 64,))
    elif fault == "target":
        monkeypatch.setenv("VIPER_HF_REPOSITORY", "owner/other")
    elif fault == "pin":
        registry.unpin_source(_offload.source_pin(operation, operation.jobs[0]))
    else:
        (job_path.parent / ("0" * 64 + ".json")).write_bytes(job_path.read_bytes())
    before = dict(fake.value.objects)
    with pytest.raises((retention.RunFileEvictionError, StorageRegistryError)):
        retention.validate_staging(operation)
    drain_once(tmp_path, regional=operation.id)
    if fault == "missing":
        monkeypatch.delenv("VIPER_STAGING_BUCKET")
        drain_once(tmp_path)
    if fault in ("generation", "deleted", "epoch", "journal"):
        assert regional_pass(tmp_path, operation.id) == 1
    assert not calls
    assert not _offload.load_operation(path).published
    assert _offload.load_job(job_path).attempts == 0
    assert fake.value.objects == before


def test_staging_cleanup_replays_after_lost_ack(
    tmp_path: Path, staging: tuple[Path, _Client, str]
) -> None:
    """A missing staging generation is safe only after verified publication."""
    path, fake, key = staging
    drain_once(tmp_path, regional=path.parent.name)
    operation = _offload.load_operation(path)
    assert operation.cleaned and key not in fake.value.objects
    _offload.save_operation(path, operation.model_copy(update={"cleaned": False}))
    before = dict(fake.value.objects)
    drain_once(tmp_path, regional=operation.id)
    assert _offload.load_operation(path).cleaned
    assert fake.value.objects == before


@pytest.mark.parametrize(
    "name", ["credentials.json", "logs/train.log", "vp/recovery/example", ".env.local"]
)
def test_private_handoff_stops_before_admission(
    tmp_path: Path, regional: _RegionalBucket, name: str
) -> None:
    """One ineligible file must stop all uploads and leave registration open."""
    store = ArtifactStore(tmp_path)
    store.write({name: b"fixture"}, destination="local")
    with pytest.raises(api.ViperError):
        api.save(root=tmp_path, handoff=True, timeout_seconds=5)
    assert not regional.upload_calls
    store.write({"later": b"later"}, destination="local")


@pytest.mark.parametrize("payload", [b"second", b"first"])
def test_reopened_epoch_keeps_cleaned_backing(
    tmp_path: Path, staging: tuple[Path, _Client, str], payload: bytes
) -> None:
    """Reuse the old HF proof and clean only the newly staged generation."""
    path, fake, key = staging
    assert regional_pass(tmp_path, path.parent.name) == 0
    assert key not in fake.value.objects
    previous = _offload.load_operation(path)
    (old,) = _offload._jobs(path, previous)
    assert previous.cleaned and old.status == "complete"
    assert api.save(root=tmp_path, handoff=True).handoff_operation == path
    store = ArtifactStore(tmp_path)
    store.registry.open_save_epoch()
    store.write({"next.bin": payload}, destination="local")
    result = api.save(root=tmp_path, handoff=True, timeout_seconds=5)
    second = result.handoff_operation
    assert second is not None and second != path and result.queued == 1
    jobs = _offload._jobs(second, _offload.load_operation(second))
    assert old in jobs and len(jobs) == 2
    assert (key in fake.value.objects) == (payload == b"first")
    retention.validate_staging(_offload.load_operation(second))
    assert regional_pass(tmp_path, second.parent.name) == 0
    assert old in _offload._jobs(second, _offload.load_operation(second))
    assert {k for k in fake.value.objects if "/blobs/" in k} == {key + "-sibling"}


@pytest.mark.parametrize("fault", ["wrong-target", "lost-copy", "unfinished"])
def test_reopened_epoch_requires_exact_historical_proof(
    tmp_path: Path,
    staging: tuple[Path, _Client, str],
    monkeypatch: pytest.MonkeyPatch,
    fault: str,
) -> None:
    """A cleaned flag alone cannot replace a supplied generation."""
    path, _, _ = staging
    assert regional_pass(tmp_path, path.parent.name) == 0
    previous = _offload.load_operation(path)
    StorageRegistry(tmp_path).open_save_epoch()
    if fault == "wrong-target":
        monkeypatch.setenv("VIPER_HF_REPOSITORY", "owner/other")
    elif fault == "lost-copy":
        (job,) = _offload._jobs(path, previous)
        _offload.save_job(
            path.parent / "jobs" / f"{previous.jobs[0]}.json",
            job.model_copy(update={"copies": ()}),
        )
    else:
        _offload.save_operation(path, previous.model_copy(update={"cleaned": False}))
    with pytest.raises(api.ViperError):
        api.save(root=tmp_path, handoff=True, timeout_seconds=5)
