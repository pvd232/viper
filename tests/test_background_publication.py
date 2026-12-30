"""Test background publication using saved verification records."""

from __future__ import annotations

import fcntl
import hashlib
import os
import sys
import textwrap
import time
from collections.abc import Generator
from pathlib import Path
from typing import Any, cast

import pytest
from huggingface_hub.utils import httpx as hub_http

from tests.fixtures import MemoryHub, hub_http_error
from tests.test_storage import InMemoryViperCloudProvider, _git_origin
from viper import _offload, _workspace_save
from viper import _subprocess as subprocess
from viper._cloud import (
    GcsRepository,
    HuggingFaceRepository,
    LocalSource,
    SnapshotInventory,
    SnapshotSources,
    ViperCloudDestination,
    ViperCloudError,
    canonical_json_bytes,
    manifest_revision,
    source_file,
)
from viper._git_proof import capture_git_file_proof, proof_member_path
from viper._offload import (
    Operation,
    PublicationError,
    PublicationJob,
    PublicationRetryError,
    PublicationSession,
    completed_copies,
    current_session,
    load_job,
    load_operation,
    operation_lock,
    read_publication_copies,
    read_publication_status,
    retry_publication,
    save_job,
    save_operation,
    session_scope,
    start_publication_worker,
)
from viper._source import run_git
from viper._storage_locks import PayloadLocks
from viper._storage_registry import StorageRegistry
from viper.cloud import PublicationTarget, ViperCloud
from viper.execution import _offload_worker
from viper.execution._offload_worker import drain_once
from viper.execution._promotion_journal import (
    PublicationJournal,
)
from viper.execution.errors import RunPromotionError
from viper.huggingface import HuggingFaceProvider
from viper.references import (
    GitFileRef,
    LocalStageResultSnapshotRef,
    ResolvedFileRef,
    RunFile,
    resolve_snapshot_file_ref,
    snapshot_for,
)
from viper.serialization import document_digest
from viper.storage import ArtifactStore


@pytest.fixture
def target() -> PublicationTarget:
    """Select a fake repository without constructing cloud credentials."""
    return PublicationTarget(
        repository=GcsRepository(bucket="test-bucket"),
        destination=ViperCloudDestination(owner="machina", workspace="queue"),
    )


@pytest.fixture(autouse=True)
def no_detached_workers(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep tests in process while exercising the actual durable drainer."""
    monkeypatch.setattr(_offload, "start_publication_worker", lambda *a, **k: None)


def _snapshot(
    root: Path, name: str, raw: bytes, *, external: bool = False
) -> SnapshotSources:
    """Register an original output without making a second payload copy."""
    original = root / name
    original.parent.mkdir(parents=True, exist_ok=True)
    original.write_bytes(raw)
    identity = source_file(root, name, original)
    source = LocalStageResultSnapshotRef(
        workspace=root, commit=manifest_revision((identity,))
    )
    status = original.stat()
    record = SnapshotSources(
        inventory=SnapshotInventory(source=source, source_files=(identity,)),
        locations={
            name: (
                LocalSource(
                    path=name,
                    observed_stat=(
                        status.st_dev,
                        status.st_ino,
                        status.st_mtime_ns,
                        status.st_ctime_ns,
                    ),
                    custody="external" if external else "output",
                ),
            )
        },
    )
    StorageRegistry(root).register_snapshot(record)
    return record


def _cloud(
    root: Path, target: PublicationTarget, monkeypatch: pytest.MonkeyPatch
) -> InMemoryViperCloudProvider:
    """Use existing cloud dispatch and exact verification with an in-memory host."""
    provider = InMemoryViperCloudProvider(root)
    cloud = ViperCloud(root, target.repository, provider=provider)
    monkeypatch.setattr(
        ViperCloud, "for_target", classmethod(lambda cls, root, target: cloud)
    )
    return provider


def test_admission_is_durable_without_foreground_cloud_work(
    tmp_path: Path, target: PublicationTarget, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Queue exact originals and hold them before allowing computation to continue."""
    record = _snapshot(tmp_path, "weights.bin", b"weights")
    member = record.inventory.source_files[0]
    reference = resolve_snapshot_file_ref(record.inventory.source, member)

    def reject_provider(*args: object, **kwargs: object) -> None:
        """Fail if admission tries to initialize any network service."""
        raise AssertionError("provider construction during admission")

    monkeypatch.setattr(ViperCloud, "for_target", reject_provider)
    with session_scope(tmp_path, targets=(target,)) as session:
        session.admit(record.inventory, locations=record.locations)
        session.admit(record.inventory, locations=record.locations)
        operation = load_operation(session.operation_path)
        assert operation.status == "running"
        assert len(operation.jobs) == 1
        assert (tmp_path / "weights.bin").read_bytes() == b"weights"
        assert not (tmp_path / ".viper/store/objects").exists()
        registry = StorageRegistry(tmp_path)
        with registry._transaction() as connection:
            assert registry.source_is_pending(reference, connection)
        with PayloadLocks(tmp_path).exclusive(reference) as acquired:
            assert not acquired
        assert read_publication_status(session.operation_path).status == "pending"
    assert load_operation(session.operation_path).status != "running"


def test_nested_scopes_retain_readers_until_the_outer_workflow_finishes(
    tmp_path: Path,
) -> None:
    """Keep a producer's bytes through later inference and diagnostic calls."""
    record = _snapshot(tmp_path, "weights.bin", b"weights")
    reference = resolve_snapshot_file_ref(
        record.inventory.source, record.inventory.source_files[0]
    )
    with session_scope(tmp_path) as outer:
        with session_scope(tmp_path) as inner:
            assert inner is outer is current_session()
            inner.hold(reference)
        assert load_operation(outer.operation_path).status == "running"
        with PayloadLocks(tmp_path).exclusive(reference) as acquired:
            assert not acquired
    assert current_session() is None
    with PayloadLocks(tmp_path).exclusive(reference) as acquired:
        assert acquired


def test_snapshot_copies_complete_while_the_workflow_remains_open(
    tmp_path: Path, target: PublicationTarget, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Publish individual proofs during the workflow and complete after closure."""
    provider = _cloud(tmp_path, target, monkeypatch)
    record = _snapshot(tmp_path, "weights.bin", b"weights")
    with session_scope(tmp_path, targets=(target,)) as session:
        session.admit(record.inventory, locations=record.locations)
        assert drain_once(tmp_path) is not None
        copies = read_publication_copies(
            session.operation_path, record.inventory.source
        )
        assert len(copies) == 1
        assert copies[0].source == record.inventory.source
        assert copies[0].source_files == record.inventory.source_files
        assert read_publication_status(session.operation_path).status == "pending"
        assert not _workspace_save._wait(session.operation_path, deadline=None)
        key = (
            f"snapshots/{document_digest(record.inventory.source)}/copies/"
            f"{document_digest(copies[0])}.json"
        )
        assert provider.read_discovery(target.destination, key) == canonical_json_bytes(
            copies[0]
        )
        with pytest.raises(PublicationError, match="still open"):
            completed_copies(
                session.operation_path, load_operation(session.operation_path)
            )
    assert drain_once(tmp_path) is None
    assert read_publication_status(session.operation_path).status == "complete"
    operation = load_operation(session.operation_path)
    assert operation.status == "succeeded"
    assert completed_copies(session.operation_path, operation) == copies
    assert not session.operation_path.with_name("receipt.json").exists()
    assert len(provider.upload_calls) == 1
    assert provider.fetch_to_path_calls == []
    assert StorageRegistry(tmp_path).backings(record.inventory.source) == copies
    assert (tmp_path / "weights.bin").read_bytes() == b"weights"


def test_retry_only_resets_failed_work_once(
    tmp_path: Path,
    target: PublicationTarget,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The locked owner rejects repeated retries and preserves completed jobs."""
    record = _snapshot(tmp_path, "weights.bin", b"weights")
    with session_scope(tmp_path, targets=(target,)) as session:
        session.admit(record.inventory, locations=record.locations)
    path = session.operation_path
    job_path = path.parent / "jobs" / f"{document_digest(record.inventory.source)}.json"
    with operation_lock(path):
        job = load_job(job_path)
        save_job(job_path, job.model_copy(update={"status": "failed", "attempts": 3}))
    wakes = []
    monkeypatch.setattr(_offload, "start_publication_worker", wakes.append)
    assert read_publication_status(path).status == "failed"
    assert wakes == []
    assert retry_publication(path).status == "pending"
    assert wakes == [tmp_path]
    before = job_path.read_bytes()
    with pytest.raises(PublicationRetryError, match="requires failed"):
        retry_publication(path)
    assert wakes == [tmp_path]
    assert job_path.read_bytes() == before


def test_publication_rejects_swapped_job_before_retry(
    tmp_path: Path,
    target: PublicationTarget,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A valid job document at the wrong key cannot authorize recovery."""
    record = _snapshot(tmp_path, "first.bin", b"one")
    other = _snapshot(tmp_path, "second.bin", b"two")
    with session_scope(tmp_path, targets=(target,)) as session:
        session.admit(record.inventory, locations=record.locations)
    path = session.operation_path
    job_path = path.parent / "jobs" / f"{document_digest(record.inventory.source)}.json"
    raw = canonical_json_bytes(
        PublicationJob(inventory=other.inventory, status="failed")
    )
    job_path.write_bytes(raw)
    wakes = []
    monkeypatch.setattr(_offload, "start_publication_worker", wakes.append)
    with pytest.raises(PublicationError, match="key differs"):
        read_publication_status(path)
    with pytest.raises(PublicationError, match="key differs"):
        retry_publication(path)
    assert job_path.read_bytes() == raw
    assert wakes == []


def test_passive_publication_status_rejects_symlink_job_directory(
    tmp_path: Path,
    target: PublicationTarget,
) -> None:
    """Status rejects redirected jobs without writing recovery metadata."""
    record = _snapshot(tmp_path, "weights.bin", b"weights")
    with session_scope(tmp_path, targets=(target,)) as session:
        session.admit(record.inventory, locations=record.locations)
    directory = session.operation_path.parent / "jobs"
    moved = tmp_path / "redirected"
    directory.rename(moved)
    directory.symlink_to(moved, target_is_directory=True)
    with pytest.raises(ValueError, match="symlink"):
        read_publication_status(session.operation_path)


def test_a_failed_snapshot_does_not_block_ready_uploads_and_can_be_retried(
    tmp_path: Path, target: PublicationTarget, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep failed sources, finish unrelated work, and reuse verified work on retry."""
    provider = _cloud(tmp_path, target, monkeypatch)
    publish = provider.publish_revision

    def fail_bad(**kwargs: Any) -> Any:
        """Reject just one snapshot while accepting ready work behind it."""
        if "bad.bin" in kwargs["sources"]:
            raise OSError("temporarily unavailable")
        return publish(**kwargs)

    monkeypatch.setattr(provider, "publish_revision", fail_bad)
    bad = _snapshot(tmp_path, "bad.bin", b"retry me")
    good = _snapshot(tmp_path, "good.bin", b"publish now")
    with session_scope(tmp_path, targets=(target,)) as session:
        session.admit(bad.inventory, locations=bad.locations)
        session.admit(good.inventory, locations=good.locations)
    bad_key = document_digest(bad.inventory.source)
    for _ in range(3):
        with operation_lock(session.operation_path):
            job_path = session.operation_path.parent / "jobs" / f"{bad_key}.json"
            job = load_job(job_path)
            save_job(job_path, job.model_copy(update={"ready_at": 0.0}))
        drain_once(tmp_path)
    assert read_publication_status(session.operation_path).status == "failed"
    assert (
        len(read_publication_copies(session.operation_path, good.inventory.source)) == 1
    )
    registry = StorageRegistry(tmp_path)
    with registry._transaction() as connection:
        assert registry.source_is_pending(bad.inventory.source_files[0], connection)
        assert not registry.source_is_pending(
            good.inventory.source_files[0], connection
        )
    assert (tmp_path / "bad.bin").read_bytes() == b"retry me"
    monkeypatch.setattr(provider, "publish_revision", publish)
    retry_publication(session.operation_path)
    drain_once(tmp_path)
    assert read_publication_status(session.operation_path).status == "complete"
    assert sum(call[-1] == "good.bin" for call in provider.upload_calls) == 1


def test_orphaned_workflows_publish_without_authorizing_cleanup(
    tmp_path: Path, target: PublicationTarget, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Recover admitted work after process death and retain scientific-failure state."""
    _cloud(tmp_path, target, monkeypatch)
    record = _snapshot(tmp_path, "weights.bin", b"weights")
    session = PublicationSession(tmp_path, (target,))
    session.admit(record.inventory, locations=record.locations)
    for readers in session._readers.values():
        readers.close()
    os.close(session._owner)
    drain_once(tmp_path)
    operation = load_operation(session.operation_path)
    assert operation.status != "running"
    assert operation.status == "failed"
    assert operation.published
    assert (tmp_path / "weights.bin").exists()


def test_runtime_subclass_refs_are_saved_as_base_file_refs(tmp_path: Path) -> None:
    """Keep run-kind tags out of the ordinary reference collection."""
    record = _snapshot(tmp_path, "resolved.yaml", b"run")
    base = resolve_snapshot_file_ref(
        record.inventory.source, record.inventory.source_files[0]
    )
    run = RunFile(**base.model_dump())
    with session_scope(tmp_path) as session:
        session.hold(run)
        session.note_result(False)
    operation = load_operation(session.operation_path)
    assert operation.status == "failed"
    assert "kind" not in operation.refs[0].model_dump()
    assert operation.refs[0] == base


def test_workflow_exception_survives_a_failed_close(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Preserve the scientific exception when closing metadata also fails."""

    def fail_close(self: PublicationSession, succeeded: bool = True) -> None:
        """Simulate local metadata becoming unavailable on exit."""
        del succeeded
        os.close(self._owner)
        raise OSError("disk unavailable")

    monkeypatch.setattr(PublicationSession, "close", fail_close)
    with pytest.raises(RuntimeError, match="training failed"):
        with session_scope(tmp_path):
            raise RuntimeError("training failed")


def test_worker_starter_detaches_and_keeps_launch_failure_recoverable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Launch without waiting, and retain requests when process creation fails."""
    calls: list[dict[str, Any]] = []

    def launch(*arguments: object, **options: Any) -> None:
        """Record the production process launch without starting a provider."""
        assert arguments
        calls.append(options)
        raise OSError("process limit reached")

    monkeypatch.setattr(_offload.subprocess, "Popen", launch)
    start_publication_worker(tmp_path)
    assert calls[0]["start_new_session"] is True
    assert calls[0]["stdin"] == subprocess.DEVNULL
    assert calls[0]["stdout"] is calls[0]["stderr"]
    assert (
        "requests remain pending"
        in (tmp_path / ".viper/publications/worker.log").read_text()
    )


def test_detached_worker_finishes_after_the_producer_process_exits(
    tmp_path: Path,
) -> None:
    """Publish admitted originals in a real child after its original parent dies."""
    repository = Path(__file__).resolve().parents[1]
    worker = textwrap.dedent(
        """
        import sys
        import time
        from pathlib import Path
        from tests.test_storage import InMemoryViperCloudProvider
        from viper._cloud import GcsRepository
        from viper.cloud import ViperCloud
        from viper.execution._offload_worker import drain
        root = Path(sys.argv[1])
        time.sleep(0.3)
        provider = InMemoryViperCloudProvider(root)
        cloud = ViperCloud(root, GcsRepository(bucket="test-bucket"), provider=provider)
        ViperCloud.for_target = classmethod(lambda cls, root, target: cloud)
        drain(root)
        """
    )
    producer = textwrap.dedent(
        """
        import os
        import sys
        from pathlib import Path
        from viper import _offload
        from viper import _subprocess as subprocess
        from viper._cloud import GcsRepository, ViperCloudDestination
        from viper._offload import PublicationSession, bind_session
        from viper.cloud import PublicationTarget
        from viper.storage import ArtifactStore
        root = Path(sys.argv[1])
        target = PublicationTarget(
            repository=GcsRepository(bucket="test-bucket"),
            destination=ViperCloudDestination(owner="machina", workspace="detached"),
        )
        _offload.start_publication_worker = lambda *args, **kwargs: None
        session = PublicationSession(root, (target,))
        original = root / "weights.bin"
        original.write_bytes(b"durable checkpoint")
        with bind_session(session):
            ArtifactStore(root)._publish(
                {"weights.bin": original}, path_custody="output"
            )
        with (root / "child.log").open("ab") as log:
            subprocess.Popen(
                [sys.executable, "-c", sys.argv[2], str(root)],
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                start_new_session=True,
            )
        print(session.operation_path, flush=True)
        os._exit(0)
        """
    )
    environment = dict(os.environ)
    environment["PYTHONPATH"] = os.pathsep.join(
        (str(repository / "src"), str(repository))
    )
    result = subprocess.run(
        (sys.executable, "-c", producer, str(tmp_path), worker),
        check=True,
        capture_output=True,
        text=True,
        env=environment,
        timeout=30,
    )
    path = Path(result.stdout.strip())
    deadline = time.monotonic() + 25
    while read_publication_status(path).status == "pending":
        if time.monotonic() >= deadline:
            pytest.fail((tmp_path / "child.log").read_text())
        time.sleep(0.1)
    assert read_publication_status(path).status == "complete"
    assert load_operation(path).status == "failed"
    assert (tmp_path / "weights.bin").read_bytes() == b"durable checkpoint"


def test_local_only_work_does_not_start_an_upload_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep the ordinary local default free of unnecessary background processes."""
    calls = []
    monkeypatch.setattr(
        _offload, "start_publication_worker", lambda *a, **k: calls.append(a)
    )
    record = _snapshot(tmp_path, "weights.bin", b"weights")
    with session_scope(tmp_path) as session:
        session.admit(record.inventory, locations=record.locations)
    assert not calls
    assert read_publication_status(session.operation_path).status == "complete"
    assert load_operation(session.operation_path).targets == ()


def test_reused_shared_bytes_are_portable_without_reuploading_them(
    tmp_path: Path, target: PublicationTarget, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Carry original membership and prior-host backing for a new logical alias."""
    provider = _cloud(tmp_path, target, monkeypatch)
    original = _snapshot(tmp_path, "original.bin", b"shared weights")
    with session_scope(tmp_path, targets=(target,)) as first:
        first.admit(original.inventory, locations=original.locations)
    drain_once(tmp_path)
    previous = read_publication_copies(first.operation_path, original.inventory.source)
    alias = _snapshot(tmp_path, "renamed.bin", b"shared weights")
    reference = resolve_snapshot_file_ref(
        alias.inventory.source, alias.inventory.source_files[0]
    )
    other_target = target.model_copy(
        update={
            "destination": ViperCloudDestination(owner="machina", workspace="later")
        }
    )
    with session_scope(tmp_path, targets=(other_target,)) as second:
        second.record_path(reference, tmp_path / "renamed.bin")
    drain_once(tmp_path)
    source = document_digest(alias.inventory.source)
    inventory_key = (
        f"snapshots/{source}/inventories/{document_digest(alias.inventory)}.json"
    )
    assert provider.read_discovery(
        other_target.destination, inventory_key
    ) == canonical_json_bytes(alias.inventory)
    keys = list(
        provider.iter_discovery(other_target.destination, f"snapshots/{source}/files")
    )
    assert len(keys) == 1
    raw = provider.read_discovery(other_target.destination, keys[0])
    assert raw is not None
    backing = ResolvedFileRef.model_validate_json(raw)
    assert backing.sha256 == reference.sha256
    assert backing.stored_at.path == "original.bin"
    assert previous[0].published == snapshot_for(backing.stored_at)
    assert not load_operation(second.operation_path).jobs
    assert len(provider.upload_calls) == 1
    assert sum(call[-1] == "original.bin" for call in provider.upload_calls) == 1
    assert not any(call[-1] == "renamed.bin" for call in provider.upload_calls)


def test_completed_copy_proof_rejects_tampering(
    tmp_path: Path, target: PublicationTarget, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Validate completed jobs against independently saved registry proof."""
    _cloud(tmp_path, target, monkeypatch)
    record = _snapshot(tmp_path, "weights.bin", b"weights")
    with session_scope(tmp_path, targets=(target,)) as session:
        session.admit(record.inventory, locations=record.locations)
    drain_once(tmp_path)
    operation = load_operation(session.operation_path)
    job_path = session.operation_path.parent / "jobs" / f"{operation.jobs[0]}.json"
    job = load_job(job_path)
    save_job(job_path, job.model_copy(update={"copies": ()}))
    with pytest.raises(PublicationError, match="missing a target"):
        completed_copies(session.operation_path, operation)


def test_reading_an_existing_cloud_file_carries_its_individual_backing(
    tmp_path: Path, target: PublicationTarget, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep a portable file proof without inventing or republishing its whole bundle."""
    provider = _cloud(tmp_path, target, monkeypatch)
    cloud = ViperCloud(tmp_path, target.repository, provider=provider)
    snapshot, files = cloud.publish(
        target.destination, {"weights.bin": b"weights", "unused.bin": b"other"}
    )
    reference = resolve_snapshot_file_ref(
        snapshot, next(file for file in files if file.path == "weights.bin")
    )
    with session_scope(tmp_path, targets=(target,)) as session:
        ArtifactStore(tmp_path).resolve(reference, cloud=cloud)
    assert not load_operation(session.operation_path).jobs
    assert not StorageRegistry(tmp_path).backings(snapshot)
    drain_once(tmp_path)
    key = (
        f"snapshots/{document_digest(snapshot)}/files/{reference.sha256}/"
        f"{document_digest(reference)}.json"
    )
    assert provider.read_discovery(target.destination, key) == canonical_json_bytes(
        reference
    )
    assert len(provider.upload_calls) == 2
    assert sum(call[-1] == "weights.bin" for call in provider.upload_calls) == 1
    assert len(provider.fetch_to_path_calls) == 1


def test_worker_restores_remote_snapshot_members_and_keeps_their_cleanup_selection(
    tmp_path: Path, target: PublicationTarget, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Publish a cloud producer's full bundle even when only one member was read."""
    provider = _cloud(tmp_path, target, monkeypatch)
    cloud = ViperCloud(tmp_path, target.repository, provider=provider)
    snapshot, files = cloud.publish(
        target.destination, {"config.json": b"{}", "weights.bin": b"large weights"}
    )
    destination = target.model_copy(
        update={"destination": ViperCloudDestination(owner="machina", workspace="copy")}
    )
    storage = ArtifactStore(tmp_path)
    inventory = SnapshotInventory(source=snapshot, source_files=files)
    storage.registry.register_snapshot(SnapshotSources(inventory=inventory))
    config = resolve_snapshot_file_ref(
        snapshot, next(file for file in files if file.path == "config.json")
    )
    with session_scope(tmp_path, targets=(destination,)) as session:
        session.admit(inventory)
        storage.resolve(config, cloud=cloud)
        token = _offload._CURRENT.set(None)
        try:
            drain_once(tmp_path)
        finally:
            _offload._CURRENT.reset(token)
        persisted = load_operation(session.operation_path)
        assert len(persisted.locations) == 1  # Worker downloaded the unread weights.
    closed = load_operation(session.operation_path)
    assert len(closed.locations) == 2  # Closing merges worker and foreground copies.
    assert len(closed.refs) == 2
    drain_once(tmp_path)
    assert read_publication_status(session.operation_path).status == "complete"
    copies = read_publication_copies(session.operation_path, snapshot)
    assert copies[0].source_files == files
    assert (
        sum(
            ref.snapshot.workspace == target.destination.workspace
            and ref.path == "weights.bin"
            for ref in provider.fetch_to_path_calls
        )
        == 1
    )


@pytest.fixture
def hub(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Generator[tuple[HuggingFaceProvider, MemoryHub, PublicationTarget], None, None]:
    """Use the real Hub provider with an HTTP transport holding committed bytes."""
    api = MemoryHub(tmp_path / "hub-cache")
    provider = HuggingFaceProvider(
        tmp_path, "owner/copies", "dataset", api=cast(Any, api)
    )
    target = PublicationTarget(
        repository=HuggingFaceRepository(
            repository="owner/copies", repo_type="dataset"
        ),
        destination=ViperCloudDestination(owner="machina", workspace="queue"),
    )
    cloud = ViperCloud(tmp_path, target.repository, provider=provider)
    monkeypatch.setattr(provider, "_download", api.download)
    monkeypatch.setattr(
        ViperCloud, "for_target", classmethod(lambda cls, root, target: cloud)
    )
    with hub_http.Client(transport=hub_http.MockTransport(api.response)) as client:
        monkeypatch.setattr("viper.huggingface.get_session", lambda: client)
        yield provider, api, target


def test_hub_worker_verification_streams_payloads_without_a_hub_payload_cache(
    tmp_path: Path,
    hub: tuple[HuggingFaceProvider, MemoryHub, PublicationTarget],
) -> None:
    """Verify uploaded weights through bounded staging instead of a second cache."""
    _, api, target = hub
    record = _snapshot(tmp_path, "weights.bin", b"weights")
    with session_scope(tmp_path, targets=(target,)) as session:
        session.admit(record.inventory, locations=record.locations)
    drain_once(tmp_path)
    assert read_publication_status(session.operation_path).status == "complete"
    assert not tuple(api.cache.rglob("weights.bin"))
    assert tuple(api.cache.rglob("manifest.json"))


def test_hub_quota_delay_is_queued_while_another_snapshot_publishes(
    tmp_path: Path,
    hub: tuple[HuggingFaceProvider, MemoryHub, PublicationTarget],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Keep an hour-long quota delay out of the shared worker's execution path."""
    _, api, target = hub
    commit = api.create_commit
    waits: list[float] = []
    failure = hub_http_error("quota exceeded", 429, {"Retry-After": "3600"})

    def limited(**kwargs: Any) -> Any:
        """Reject one snapshot while allowing other ready uploads."""
        if any(
            operation.path_in_repo == "files/bad.bin"
            for operation in kwargs["operations"]
        ):
            raise failure
        return commit(**kwargs)

    monkeypatch.setattr(api, "create_commit", limited)
    monkeypatch.setattr("viper.huggingface.time.sleep", waits.append)
    bad = _snapshot(tmp_path, "bad.bin", b"retry later")
    good = _snapshot(tmp_path, "good.bin", b"upload now")
    with session_scope(tmp_path, targets=(target,)) as session:
        session.admit(bad.inventory, locations=bad.locations)
        session.admit(good.inventory, locations=good.locations)
    started = time.time()
    drain_once(tmp_path)
    key = document_digest(bad.inventory.source)
    job = load_job(session.operation_path.parent / "jobs" / f"{key}.json")
    assert not waits
    assert job.attempts == 1 and job.status == "pending"
    assert job.ready_at >= started + 3601
    assert (
        len(read_publication_copies(session.operation_path, good.inventory.source)) == 1
    )


def test_completed_observations_and_an_active_worker_do_not_spawn_waiters(
    tmp_path: Path, target: PublicationTarget, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Observe many generation acknowledgments without creating blocked processes."""
    _cloud(tmp_path, target, monkeypatch)
    record = _snapshot(tmp_path, "weights.bin", b"weights")
    calls: list[object] = []
    with session_scope(tmp_path, targets=(target,)) as session:
        session.admit(record.inventory, locations=record.locations)
        monkeypatch.setattr(
            _offload, "start_publication_worker", lambda *a, **k: calls.append(a)
        )
        descriptor = os.open(
            session.operation_path.parents[1] / ".worker.lock",
            os.O_CREAT | os.O_RDWR,
            0o600,
        )
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            assert (
                read_publication_copies(session.operation_path, record.inventory.source)
                == ()
            )
        finally:
            os.close(descriptor)
        assert not calls
        drain_once(tmp_path)
        for _ in range(5):
            assert (
                len(
                    read_publication_copies(
                        session.operation_path, record.inventory.source
                    )
                )
                == 1
            )
        assert not calls


@pytest.mark.parametrize("producer_succeeds", [True, False])
@pytest.mark.parametrize("git_source", [False, True])
def test_delayed_dependency_preserves_finalization_attempts(
    tmp_path: Path,
    target: PublicationTarget,
    monkeypatch: pytest.MonkeyPatch,
    producer_succeeds: bool,
    git_source: bool,
) -> None:
    """Wait for a pending producer without exhausting the consumer's retries."""
    provider = _cloud(tmp_path, target, monkeypatch)
    (tmp_path / "viper.toml").write_text("[storage]\noffload = false\n")
    if git_source:
        origin = tmp_path / "origin"
        raw = b"def load(path): return path.read_bytes()\n"
        location = GitFileRef(
            repository="https://example.com/source.git",
            commit=_git_origin(origin, {"loader.py": raw}),
            path="loader.py",
        )
        dependency = ResolvedFileRef[GitFileRef](
            stored_at=location,
            sha256=source_file(origin, location.path, raw).sha256,
            bytes=len(raw),
        )
        proof = capture_git_file_proof(
            dependency, lambda kind, oid: run_git(origin, "cat-file", kind, oid)
        )
        store = ArtifactStore(tmp_path)
        store.registry.register_git_file(proof, raw)
        snapshot = store.snapshot(
            {
                location.path: raw,
                proof_member_path(location): canonical_json_bytes(proof),
            }
        )
        source = store.registry.snapshot(snapshot)
        assert source is not None
    else:
        source = _snapshot(tmp_path, "weights.bin", b"weights")
        dependency = resolve_snapshot_file_ref(
            source.inventory.source, source.inventory.source_files[0]
        )
    relative = (
        "experiments/probe/runs/baseline/01ARZ3NDEKTSV4RRFFQ69G5FAV/resolved.yaml"
    )
    result = _snapshot(tmp_path, relative, b"terminal")
    terminal = RunFile.model_validate(
        resolve_snapshot_file_ref(
            result.inventory.source, result.inventory.source_files[0]
        ).model_dump()
    )
    with session_scope(tmp_path, targets=(target,)) as producer:
        producer.admit(source.inventory, locations=source.locations)
    with session_scope(tmp_path, targets=(target,)) as consumer:
        consumer.admit(result.inventory, locations=result.locations)
        consumer.hold(dependency)
        consumer.record_terminal(terminal)
    job_path = (
        producer.operation_path.parent
        / "jobs"
        / f"{document_digest(source.inventory.source)}.json"
    )
    delayed = load_job(job_path).model_copy(update={"ready_at": time.time() + 3600})
    save_job(job_path, delayed)
    monkeypatch.setattr(_offload_worker, "_retry_delay", lambda *args: 0)
    for _ in range(4):
        assert drain_once(tmp_path) == delayed.ready_at
        assert load_operation(consumer.operation_path).attempts == 0
        assert read_publication_status(consumer.operation_path).status == "pending"
        assert not list(provider.iter_discovery(target.destination, "paths"))
    if producer_succeeds:
        save_job(job_path, delayed.model_copy(update={"ready_at": 0.0}))
        drain_once(tmp_path)
        assert read_publication_status(consumer.operation_path).status == "complete"
        key = f"paths/{relative}/{document_digest(terminal)}.json"
        assert provider.read_discovery(target.destination, key) == canonical_json_bytes(
            terminal
        )
    else:
        save_job(
            job_path,
            delayed.model_copy(
                update={"status": "failed", "attempts": 3, "error": "producer failed"}
            ),
        )
        for _ in range(3):
            drain_once(tmp_path)
        assert read_publication_status(consumer.operation_path).status == "failed"
        assert not list(provider.iter_discovery(target.destination, "paths"))


def test_discovery_retries_preserve_verified_payloads(
    tmp_path: Path, target: PublicationTarget, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Retry interrupted discovery without transferring the sealed payload again."""
    provider = _cloud(tmp_path, target, monkeypatch)
    (tmp_path / "viper.toml").write_text("[storage]\noffload = false\n")
    run_path = (
        "experiments/probe/runs/baseline/01ARZ3NDEKTSV4RRFFQ69G5FAV/resolved.yaml"
    )
    record = _snapshot(tmp_path, run_path, b"terminal")
    ref = RunFile.model_validate(
        resolve_snapshot_file_ref(
            record.inventory.source, record.inventory.source_files[0]
        ).model_dump()
    )
    write = provider.write_discovery
    interrupted = {"copy": False, "terminal": False}

    def fail_once(destination, path, raw):
        """Fail once at each of the two publication boundaries."""
        category = "terminal" if path.startswith("paths/") else "copy"
        if not interrupted[category]:
            interrupted[category] = True
            raise ConnectionError("lost discovery response")
        write(destination, path, raw)

    monkeypatch.setattr(provider, "write_discovery", fail_once)
    monkeypatch.setattr(_offload_worker, "_retry_delay", lambda *args: 0)
    with session_scope(tmp_path, targets=(target,)) as session:
        session.admit(record.inventory, locations=record.locations)
        session.record_terminal(ref)
    path = session.operation_path
    drain_once(tmp_path)
    assert read_publication_status(path).status == "pending"
    assert len(provider.upload_calls) == 1
    drain_once(tmp_path)
    assert read_publication_status(path).status == "pending"
    assert len(provider.upload_calls) == 1
    assert not list(provider.iter_discovery(target.destination, "paths"))
    drain_once(tmp_path)
    assert read_publication_status(path).status == "complete"
    assert len(provider.upload_calls) == 1
    key = f"paths/{run_path}/{document_digest(ref)}.json"
    assert provider.read_discovery(target.destination, key) == canonical_json_bytes(ref)


def test_save_discovers_relocated_local_terminal(
    tmp_path: Path, target: PublicationTarget, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Publish the original terminal after relocation without rewriting its receipt."""
    original = tmp_path / "original"
    original.mkdir()
    (original / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
    )
    run_path = (
        "experiments/probe/runs/baseline/01ARZ3NDEKTSV4RRFFQ69G5FAV/resolved.yaml"
    )
    record = _snapshot(original, run_path, b"terminal")
    ref = RunFile.model_validate(
        resolve_snapshot_file_ref(
            record.inventory.source, record.inventory.source_files[0]
        ).model_dump()
    )
    with session_scope(original) as session:
        session.admit(record.inventory, locations=record.locations)
        session.record_terminal(ref)
    relative = session.operation_path.relative_to(original)
    original_receipt = session.operation_path.read_bytes()

    root = original.rename(tmp_path / "relocated")
    path = root / relative
    (root / "viper.toml").write_text(
        "[workspace]\nschema_version = 2\n"
        '[storage]\ndestination = "viper://machina/queue"\n'
        '[viper_cloud]\nprovider = "gcs"\nbucket = "test-bucket"\n'
    )
    provider = _cloud(root, target, monkeypatch)
    monkeypatch.setattr(_workspace_save, "start_publication_worker", drain_once)
    with pytest.raises(PublicationError, match="inconsistent coordinates"):
        load_operation(path)
    assert _workspace_save.save_workspace(root, plan=True).queued == 1
    assert not provider.upload_calls
    assert _workspace_save.save_workspace(root, timeout_seconds=5).status == "complete"
    key = f"paths/{run_path}/{document_digest(ref)}.json"
    assert provider.read_discovery(target.destination, key) == canonical_json_bytes(ref)
    assert path.read_bytes() == original_receipt
    previous = tuple(provider.upload_calls)
    assert _workspace_save.save_workspace(root, timeout_seconds=5).status == "complete"
    assert tuple(provider.upload_calls) == previous
    assert path.read_bytes() == original_receipt
    assert (root / run_path).read_bytes() == b"terminal"


@pytest.mark.parametrize(
    "defect", ("running", "pending", "cloud", "jobs", "id", "store")
)
def test_relocated_journal_scan_rejects_nonhistorical_records(
    tmp_path: Path, target: PublicationTarget, defect: str
) -> None:
    """Do not turn relocated active work or inconsistent coordinates into receipts."""
    operation = Operation(
        id="a" * 32,
        root=tmp_path / "original",
        store=".viper/store",
        targets=(),
        status="succeeded",
        published=True,
    )
    changes = {
        "running": {"status": "running"},
        "pending": {"published": False},
        "cloud": {"targets": (target,)},
        "jobs": {"jobs": ("a" * 64,)},
        "id": {"id": "b" * 32},
        "store": {"store": ".viper/other"},
    }
    path = tmp_path / ".viper" / "publications" / operation.id / "operation.json"
    path.parent.mkdir(parents=True)
    path.write_bytes(canonical_json_bytes(operation.model_copy(update=changes[defect])))
    with pytest.raises(PublicationError, match="inconsistent coordinates"):
        load_operation(path, allow_relocated_local=True)


def test_third_discovery_attempt_stays_pending_until_registration_finishes(
    tmp_path: Path, target: PublicationTarget, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Avoid declaring failure while the final permitted upload is succeeding."""
    _cloud(tmp_path, target, monkeypatch)
    record = _snapshot(tmp_path, "weights.bin", b"weights")
    with session_scope(tmp_path, targets=(target,)) as session:
        session.admit(record.inventory, locations=record.locations)
    with operation_lock(session.operation_path):
        operation = load_operation(session.operation_path)
        save_operation(
            session.operation_path,
            operation.model_copy(update={"attempts": 2}),
        )
    register = _offload_worker.register_discovery
    observed: list[str] = []

    def inspect(*args: Any, **kwargs: Any) -> Any:
        """Observe status during the final metadata registration."""
        observed.append(read_publication_status(session.operation_path).status)
        return register(*args, **kwargs)

    monkeypatch.setattr(_offload_worker, "register_discovery", inspect)
    drain_once(tmp_path)
    assert observed == ["pending"]
    assert read_publication_status(session.operation_path).status == "complete"


@pytest.mark.parametrize("change", ("changed", "missing", "extra"))
def test_captured_sources_are_checked_before_intent_or_provider_io(
    tmp_path: Path,
    target: PublicationTarget,
    monkeypatch: pytest.MonkeyPatch,
    change: str,
) -> None:
    """Reject changed payloads or membership before recording an upload intent."""
    provider = _cloud(tmp_path, target, monkeypatch)
    cloud = ViperCloud(tmp_path, target.repository, provider=provider)
    sources = {
        "config.json": tmp_path / "config.json",
        "weights.bin": tmp_path / "weights.bin",
    }
    sources["config.json"].write_bytes(b"{}")
    sources["weights.bin"].write_bytes(b"weights")
    members = tuple(
        source_file(tmp_path, name, path) for name, path in sorted(sources.items())
    )
    inventory = SnapshotInventory(
        source=LocalStageResultSnapshotRef(
            workspace=tmp_path, commit=manifest_revision(members)
        ),
        source_files=members,
    )
    if change == "changed":
        sources["weights.bin"].write_bytes(b"WEIGHTS")
    elif change == "missing":
        del sources["weights.bin"]
    else:
        extra = tmp_path / "extra.bin"
        extra.write_bytes(b"unexpected")
        sources["extra.bin"] = extra
    journal_path = tmp_path / "publication.json"
    with PublicationJournal(
        journal_path, "a" * 64, cloud, target.destination
    ) as journal:
        with pytest.raises(RunPromotionError, match="inventory"):
            journal.publish(inventory, dict(sources))
        assert journal.progress.copies == {}
        assert not journal_path.exists()
    assert not provider.upload_calls
    assert provider.seal_calls == 0
    assert not provider.fetch_to_path_calls


def test_remote_hash_mismatch_leaves_captured_intent_unpublished(
    tmp_path: Path,
    hub: tuple[HuggingFaceProvider, MemoryHub, PublicationTarget],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Keep the source and pending intent when actual remote verification fails."""
    provider, api, target = hub
    record = _snapshot(tmp_path, "weights.bin", b"weights")
    cloud = ViperCloud(tmp_path, target.repository, provider=provider)
    provider.stream_files = True
    publish = provider.publish_revision

    def corrupt_remote(**kwargs: Any) -> Any:
        """Change committed payload bytes while retaining their original manifest."""
        snapshot = publish(**kwargs)
        api.commits[snapshot.commit]["files/weights.bin"] = b"WEIGHTS"
        return snapshot

    monkeypatch.setattr(provider, "publish_revision", corrupt_remote)
    path = tmp_path / "publication.json"
    key = document_digest(record.inventory.source)
    with PublicationJournal(path, "b" * 64, cloud, target.destination) as journal:
        with pytest.raises(ViperCloudError, match="identity changed"):
            journal.publish(record.inventory, {"weights.bin": tmp_path / "weights.bin"})
        assert journal.progress.copies[key].published is None
    assert api.head != "0" * 40
    with PublicationJournal(path, "b" * 64, cloud, target.destination) as saved:
        assert saved.progress.copies[key].published is None
        assert saved.progress.copies[key].source_files == record.inventory.source_files
    assert (tmp_path / "weights.bin").read_bytes() == b"weights"


def test_failed_durable_admission_does_not_accept_or_pin_the_snapshot(
    tmp_path: Path, target: PublicationTarget, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Return a persistence error before accepting work that could be lost."""
    record = _snapshot(tmp_path, "weights.bin", b"weights")
    writer = _offload.write_synchronized
    launches: list[object] = []

    def fail_job_commit(path: Path, raw: bytes) -> None:
        """Fail only the job-file commit, leaving other durable writers unchanged."""
        if path.parent.name == "jobs":
            raise OSError("job storage unavailable")
        writer(path, raw)

    monkeypatch.setattr(_offload, "write_synchronized", fail_job_commit)
    monkeypatch.setattr(
        _offload, "start_publication_worker", lambda *a, **k: launches.append(a)
    )
    with session_scope(tmp_path, targets=(target,)) as session:
        with pytest.raises(OSError, match="job storage unavailable"):
            session.admit(record.inventory, locations=record.locations)
        operation = load_operation(session.operation_path)
        assert not operation.jobs
        assert not tuple((session.operation_path.parent / "jobs").glob("*.json"))
        assert not launches
        registry = StorageRegistry(tmp_path)
        with registry._transaction() as connection:
            assert not registry.source_is_pending(
                record.inventory.source_files[0], connection
            )
        assert registry.snapshot(record.inventory.source) is not None
        assert (tmp_path / "weights.bin").read_bytes() == b"weights"


def test_workspace_save_restarts_a_drainer_that_dies_after_the_first_probe(
    tmp_path: Path, target: PublicationTarget, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Recheck worker liveness while waiting for a real saved job to complete."""
    _cloud(tmp_path, target, monkeypatch)
    record = _snapshot(tmp_path, "weights.bin", b"weights")
    clock = [0.0]
    descriptor: int | None = None
    starts: list[Path] = []

    def progress(seconds: float) -> None:
        """Advance time and release the original worker lock."""
        nonlocal descriptor
        if descriptor is not None:
            os.close(descriptor)
            descriptor = None
            clock[0] += 5.1
        else:
            clock[0] += seconds

    def restart(root: Path, **kwargs: Any) -> None:
        """Process the persisted job after workspace save detects the missing worker."""
        starts.append(root)
        drain_once(root)

    with session_scope(tmp_path, targets=(target,)) as session:
        session.admit(record.inventory, locations=record.locations)
    descriptor = os.open(
        session.operation_path.parents[1] / ".worker.lock",
        os.O_CREAT | os.O_RDWR,
        0o600,
    )
    fcntl.flock(descriptor, fcntl.LOCK_EX)
    monkeypatch.setattr(_offload.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(_offload.time, "sleep", progress)
    monkeypatch.setattr(_offload, "start_publication_worker", restart)
    try:
        assert _workspace_save._wait(session.operation_path, deadline=20)
        copies = read_publication_copies(
            session.operation_path, record.inventory.source
        )
    finally:
        if descriptor is not None:
            os.close(descriptor)
            descriptor = None
    assert len(copies) == 1 and copies[0].published is not None
    assert starts == [tmp_path]
    assert clock[0] >= 5


@pytest.mark.parametrize("case", ["managed", "external", "changed"])
def test_worker_reuses_only_unchanged_managed_bytes(
    tmp_path: Path,
    target: PublicationTarget,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    """A same-size edit with restored mtime must invalidate registered evidence."""
    provider = _cloud(tmp_path, target, monkeypatch)
    record = _snapshot(
        tmp_path, "weights.bin", b"original", external=case == "external"
    )
    with session_scope(tmp_path, targets=(target,)) as session:
        session.admit(record.inventory, locations=record.locations)
    path = tmp_path / "weights.bin"
    if case == "changed":
        status = path.stat()
        path.write_bytes(b"modified")
        os.utime(path, ns=(status.st_atime_ns, status.st_mtime_ns))
        assert path.stat().st_ctime_ns != status.st_ctime_ns

    reads = []
    digest = hashlib.file_digest

    def count(stream, *args, **kwargs):
        current = os.fstat(stream.fileno())
        if os.path.samestat(current, path.stat()):
            reads.append(current.st_size)
        return digest(stream, *args, **kwargs)

    monkeypatch.setattr(hashlib, "file_digest", count)
    drain_once(tmp_path)
    assert reads == ([] if case == "managed" else [8])
    if case == "changed":
        assert not provider.upload_calls
        assert read_publication_status(session.operation_path).status != "complete"
    else:
        assert read_publication_status(session.operation_path).status == "complete"
