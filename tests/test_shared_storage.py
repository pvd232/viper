"""Observe shared resolution, immutable listing, and bounded transfer staging."""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path
from typing import cast
from unittest.mock import Mock

import pytest
from huggingface_hub import HfApi
from huggingface_hub.utils import httpx as hub_http

from tests.fixtures import corrupt_cached_file
from viper._cloud import (
    HuggingFaceRepository,
    LocalSource,
    RevisionManifest,
    SnapshotInventory,
    SnapshotSources,
    ViperCloudProvider,
    canonical_json_bytes,
)
from viper._local_scope import scoped_local_resolution
from viper._source import RunFetcher
from viper._storage_locks import PayloadLocks
from viper._storage_registry import StorageRegistryError
from viper._subprocess import run as run_subprocess
from viper.cloud import ViperCloud
from viper.evidence import VerificationError
from viper.huggingface import HuggingFaceProvider
from viper.references import (
    GcsStageResultSnapshotRef,
    HuggingFaceStageResultSnapshotRef,
    LocalStageResultSnapshotRef,
    ResolvedFileRef,
    SnapshotFileRef,
    StageResultSnapshotRef,
    StoredFile,
    is_local_file,
    resolve_snapshot_file_ref,
    snapshot_for,
)
from viper.storage import (
    ArtifactStore,
    LocalStoreError,
    content_revision,
    local_artifact_store,
    snapshot_file,
)


class MemoryCloud:
    """Represent verified cloud downloads without network access."""

    def __init__(self, files: dict[str, bytes]) -> None:
        """Bind one complete published inventory and count payload transfers."""
        self.files = files
        self.provider = Mock(spec=ViperCloudProvider)
        self.members = tuple(
            snapshot_file(path, raw) for path, raw in sorted(files.items())
        )
        self.snapshot = GcsStageResultSnapshotRef(
            bucket="private-jep",
            owner="owner",
            workspace="experiments",
            revision=content_revision(self.members),
        )
        self.downloads = 0
        self.fail_download = False

    def list_files(self, snapshot: object) -> tuple[SnapshotFileRef, ...]:
        """Return the sealed full inventory used by the storage resolver."""
        assert snapshot == self.snapshot
        return self.members

    def fetch_to_path(self, reference: ResolvedFileRef, target: Path) -> Path:
        """Honor the provider contract by verifying before returning a path."""
        self.downloads += 1
        if self.fail_download:
            target.write_bytes(b"partial")
            raise VerificationError("cloud download was interrupted")
        raw = self.files[reference.stored_at.path]
        assert len(raw) == reference.bytes
        assert hashlib.sha256(raw).hexdigest() == reference.sha256
        target.write_bytes(raw)
        return target


def test_local_members_share_payload_without_changing_references(
    tmp_path: Path,
) -> None:
    """Different immutable member addresses share one verified physical payload."""
    store = ArtifactStore(tmp_path)
    first = store.resolved_files({"first/weights.bin": b"same weights"})[0]
    second = store.resolved_files({"second/weights.bin": b"same weights"})[0]

    assert first.stored_at != second.stored_at
    assert first.stored_at.path == "first/weights.bin"
    assert second.stored_at.path == "second/weights.bin"
    assert store.resolve(first) == store.resolve(second)
    assert store.resolve(first).read_bytes() == b"same weights"
    assert store.resolve(first).is_relative_to(tmp_path / ".viper/store/objects")


def test_registered_original_is_used_without_a_payload_copy(tmp_path: Path) -> None:
    """Explicitly registered sealed originals serve readers directly."""
    original = tmp_path / "outputs/checkpoint.pt"
    original.parent.mkdir()
    original.write_bytes(b"checkpoint")
    member = snapshot_file("weights.bin", b"checkpoint")
    source = LocalStageResultSnapshotRef(
        workspace=tmp_path, commit=content_revision((member,))
    )
    status = original.stat()
    store = ArtifactStore(tmp_path)
    store.registry.register_snapshot(
        SnapshotSources(
            inventory=SnapshotInventory(source=source, source_files=(member,)),
            locations={
                member.path: (
                    LocalSource(
                        path="outputs/checkpoint.pt",
                        observed_stat=(
                            status.st_dev,
                            status.st_ino,
                            status.st_mtime_ns,
                            status.st_ctime_ns,
                        ),
                        custody="output",
                    ),
                )
            },
        )
    )

    assert store.resolve(resolve_snapshot_file_ref(source, member)) == original
    assert not (tmp_path / ".viper/store/objects").exists()


def test_listing_survives_partial_residency_and_restart(tmp_path: Path) -> None:
    """Payload loss cannot silently turn an immutable bundle into a shorter listing."""
    store = ArtifactStore(tmp_path)
    source = store.snapshot(
        {"bundle/config.json": b"{}", "bundle/weights.bin": b"weights"}
    )
    references = store.resolved_files(
        {"bundle/config.json": b"{}", "bundle/weights.bin": b"weights"}
    )
    store.resolve(references[0]).unlink()
    restarted = ArtifactStore(tmp_path)

    assert restarted.list_snapshot_files(source) == (
        "bundle/config.json",
        "bundle/weights.bin",
    )
    with pytest.raises(LocalStoreError, match="unavailable"):
        restarted.resolve(references[0])
    assert restarted.read(references[1]) == b"weights"


def test_corrupt_registered_original_is_reported(tmp_path: Path) -> None:
    """An original with changed bytes is not silently replaced by another copy."""
    original = tmp_path / "original.bin"
    original.write_bytes(b"right")
    member = snapshot_file("artifact.bin", b"right")
    source = LocalStageResultSnapshotRef(
        workspace=tmp_path, commit=content_revision((member,))
    )
    status = original.stat()
    store = ArtifactStore(tmp_path)
    store.registry.register_snapshot(
        SnapshotSources(
            inventory=SnapshotInventory(source=source, source_files=(member,)),
            locations={
                member.path: (
                    LocalSource(
                        path="original.bin",
                        observed_stat=(
                            status.st_dev,
                            status.st_ino,
                            status.st_mtime_ns,
                            status.st_ctime_ns,
                        ),
                        custody="output",
                    ),
                )
            },
        )
    )
    original.write_bytes(b"wrong")

    with pytest.raises(VerificationError, match="SHA-256 mismatch"):
        store.resolve(resolve_snapshot_file_ref(source, member))


def test_run_fetcher_uses_shared_store_across_executions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ordinary cloud readers share the store instead of creating a second cache."""
    cloud = MemoryCloud({"weights.bin": b"weights"})
    reference = resolve_snapshot_file_ref(cloud.snapshot, cloud.members[0])
    monkeypatch.setattr(
        RunFetcher, "_cloud_service", lambda *_: cast(ViperCloud, cloud)
    )
    first = RunFetcher(tmp_path, ArtifactStore(tmp_path), "")
    path = first.path(reference)
    second = RunFetcher(tmp_path, ArtifactStore(tmp_path), "")

    assert second.read(reference) == b"weights"
    assert second.path(reference) == path
    assert cloud.downloads == 1
    assert path.is_relative_to(tmp_path / ".viper/store/objects")
    assert not (tmp_path / ".viper/cache/verified-objects").exists()


def test_failed_download_never_installs_a_shared_payload(tmp_path: Path) -> None:
    """An interrupted restore preserves inventory while discarding partial bytes."""
    cloud = MemoryCloud({"weights.bin": b"weights"})
    cloud.fail_download = True
    store = ArtifactStore(tmp_path)
    reference = resolve_snapshot_file_ref(cloud.snapshot, cloud.members[0])

    with pytest.raises(VerificationError, match="interrupted"):
        store.resolve(reference, cloud=cast(ViperCloud, cloud))
    assert not store.downloads.path(reference).exists()
    assert store.registry.snapshot(cloud.snapshot) is not None
    assert all(path.is_dir() for path in (tmp_path / ".viper/store/objects").rglob("*"))


def test_bounded_transfer_downloads_stay_in_their_task_cache(tmp_path: Path) -> None:
    """Independent transfer verification does not borrow a source's local bytes."""
    ordinary = ArtifactStore(tmp_path)
    original = ordinary.resolved_files({"weights.bin": b"weights"})[0]
    cloud = MemoryCloud({"weights.bin": b"weights"})
    reference = resolve_snapshot_file_ref(cloud.snapshot, cloud.members[0])
    cache_root = tmp_path / "transfer/cache/verified-objects"
    bounded = ArtifactStore(tmp_path, cache_root=cache_root)

    path = bounded.resolve(reference, cloud=cast(ViperCloud, cloud))
    assert path.is_relative_to(cache_root)
    assert path != ordinary.resolve(original)
    assert cloud.downloads == 1
    assert bounded.registry.snapshot(cloud.snapshot) is None


def test_corrupt_shared_cache_is_repaired_on_the_next_execution(
    tmp_path: Path,
) -> None:
    """Verified cloud restoration may replace a corrupt cache generation."""
    cloud = MemoryCloud({"weights.bin": b"weights"})
    reference = resolve_snapshot_file_ref(cloud.snapshot, cloud.members[0])
    first = ArtifactStore(tmp_path)
    path = first.resolve(reference, cloud=cast(ViperCloud, cloud))
    corrupt_cached_file(path, b"changed")

    restored = ArtifactStore(tmp_path).resolve(reference, cloud=cast(ViperCloud, cloud))
    assert restored == path
    assert restored.read_bytes() == b"weights"
    assert cloud.downloads == 2


def test_republishing_exact_bytes_repairs_shared_cache_without_new_refs(
    tmp_path: Path,
) -> None:
    """Local publication can repair its verified cache without changing identity."""
    store = ArtifactStore(tmp_path)
    reference = store.resolved_files({"weights.bin": b"weights"})[0]
    corrupt_cached_file(store.resolve(reference), b"changed")

    assert store.resolved_files({"weights.bin": b"weights"})[0] == reference
    assert store.read(reference) == b"weights"


def _register_original(
    store: ArtifactStore,
    source: StageResultSnapshotRef,
    member: SnapshotFileRef,
    original: Path,
) -> ResolvedFileRef:
    """Register a verified original without requiring its producing host to exist."""
    status = original.stat()
    store.registry.register_snapshot(
        SnapshotSources(
            inventory=SnapshotInventory(source=source, source_files=(member,)),
            locations={
                member.path: (
                    LocalSource(
                        path=original.relative_to(store.repository_root).as_posix(),
                        observed_stat=(
                            status.st_dev,
                            status.st_ino,
                            status.st_mtime_ns,
                            status.st_ctime_ns,
                        ),
                        custody="output",
                    ),
                )
            },
        )
    )
    return resolve_snapshot_file_ref(source, member)


def _no_cloud_client(*_args: object) -> ViperCloud:
    """Fail if resident artifact access attempts to create a cloud client."""
    raise AssertionError("resident artifact access must not create a cloud client")


def test_fresh_fetcher_reuses_registered_original_without_cloud_client(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Separate runs use the registered original before another cache or cloud."""
    store = ArtifactStore(tmp_path)
    cached = store.resolved_files({"already-cached.bin": b"weights"})[0]
    cached_path = store.resolve(cached)
    original = tmp_path / "outputs/checkpoint.pt"
    original.parent.mkdir()
    original.write_bytes(b"weights")
    published = MemoryCloud({"weights.bin": b"weights"})
    reference = _register_original(
        store, published.snapshot, published.members[0], original
    )
    monkeypatch.setattr(RunFetcher, "_cloud_service", _no_cloud_client)
    first = RunFetcher(tmp_path, store, "")
    second = RunFetcher(tmp_path, ArtifactStore(tmp_path), "")

    assert cached_path != original
    assert first.path(reference) == original
    assert second.read(reference) == b"weights"
    assert second.path(reference) == original
    assert second.snapshot_files(published.snapshot) == published.members
    assert second.list_snapshot_files(published.snapshot) == ("weights.bin",)


def test_fetcher_uses_active_registry_for_foreign_local_reference(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An immutable old-host reference resolves through the current host's binding."""
    departed = tmp_path / "departed-workspace"
    member = snapshot_file("weights.bin", b"weights")
    source = LocalStageResultSnapshotRef(
        workspace=departed, commit=content_revision((member,))
    )
    original = tmp_path / "checkpoint.pt"
    original.write_bytes(b"weights")
    store = ArtifactStore(tmp_path)
    reference = _register_original(store, source, member, original)
    monkeypatch.setattr("viper._source.local_artifact_store", _no_cloud_client)
    fetcher = RunFetcher(tmp_path, store, "")

    assert fetcher.path(reference) == original
    assert fetcher.read(reference) == b"weights"
    assert fetcher(reference.stored_at) == b"weights"
    assert fetcher.list_snapshot_files(source) == ("weights.bin",)
    assert is_local_file(reference.stored_at)
    assert reference.stored_at.snapshot.workspace == departed
    assert not departed.exists()


def test_scoped_fetcher_reads_registered_foreign_identity_without_foreign_io(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Use a local binding without opening the original store or taking its locks."""
    producer_root = tmp_path / "producer"
    active_root = tmp_path / "active"
    producer_root.mkdir()
    active_root.mkdir()
    producer = ArtifactStore(producer_root)
    reference = producer.resolved_files({"weights.bin": b"weights"})[0]
    store = ArtifactStore(active_root, allow_foreign_local=False)
    monkeypatch.setattr("viper._source.local_artifact_store", _no_cloud_client)
    monkeypatch.setattr("viper.storage.local_artifact_store", _no_cloud_client)
    with RunFetcher(active_root, store, "") as fetcher:
        with pytest.raises(LocalStoreError, match="different store"):
            fetcher.read(reference)
    source = LocalStageResultSnapshotRef.model_validate(
        snapshot_for(reference.stored_at)
    )
    member = snapshot_file("weights.bin", b"weights")
    store.registry.register_snapshot(
        SnapshotSources(
            inventory=SnapshotInventory(source=source, source_files=(member,))
        )
    )
    with RunFetcher(active_root, store, "") as fetcher:
        with pytest.raises(LocalStoreError, match="unavailable"):
            fetcher.read(reference)
    original = active_root / "checkpoint.pt"
    original.write_bytes(b"weights")
    store.registry.record_materialization(member, original, custody="external")
    with RunFetcher(active_root, store, "") as fetcher:
        assert fetcher.read(reference) == b"weights"
        assert fetcher.path(reference) == original
        assert set(fetcher._reader_holds) == {(active_root, store.store)}
        assert not fetcher._local_git_roots


def test_scoped_local_resolution_reaches_framework_child(tmp_path: Path) -> None:
    """Keep the original identity and require locally registered payloads in workers."""
    producer_root = tmp_path / "producer"
    active_root = tmp_path / "active"
    producer_root.mkdir()
    active_root.mkdir()
    reference = ArtifactStore(producer_root).resolved_files(
        {"weights.bin": b"weights"}
    )[0]
    assert is_local_file(reference.stored_at)
    assert local_artifact_store(reference.stored_at).read(reference) == b"weights"
    with scoped_local_resolution(active_root):
        assert not ArtifactStore(active_root).allow_foreign_local
        with pytest.raises(LocalStoreError):
            local_artifact_store(reference.stored_at).read(reference)
        program = (
            "from pathlib import Path; "
            "from viper.storage import ArtifactStore; "
            "import sys; "
            "assert not ArtifactStore(Path(sys.argv[1])).allow_foreign_local"
        )
        run_subprocess([sys.executable, "-c", program, str(active_root)], check=True)
    assert local_artifact_store(reference.stored_at).read(reference) == b"weights"


def test_fetcher_propagates_invalid_active_registry_before_legacy_fallback(
    tmp_path: Path,
) -> None:
    """A malformed current registry cannot be bypassed using a healthy old store."""
    producer_root = tmp_path / "producer"
    active_root = tmp_path / "active"
    producer_root.mkdir()
    active_root.mkdir()
    producer = ArtifactStore(producer_root)
    reference = producer.resolved_files({"weights.bin": b"weights"})[0]
    current = ArtifactStore(active_root)
    current.registry.path.parent.mkdir(parents=True)
    current.registry.path.write_bytes(b"malformed SQLite storage registry")
    fetcher = RunFetcher(active_root, current, "")

    with pytest.raises(StorageRegistryError, match="invalid"):
        fetcher.path(reference)
    assert producer.read(reference) == b"weights"


def _huggingface_cloud(
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[ViperCloud, ResolvedFileRef, hub_http.Client, list[str]]:
    """Use the actual HF streaming provider with mocked metadata and HTTP bytes."""
    payload = b"weights"
    member = snapshot_file("weights.bin", payload)
    snapshot = HuggingFaceStageResultSnapshotRef(
        repository="owner/checkpoint", commit="a" * 40, repo_type="model"
    )
    metadata = root / "metadata/manifest.json"
    metadata.parent.mkdir()
    metadata.write_bytes(
        canonical_json_bytes(
            RevisionManifest(
                owner="owner",
                workspace="experiments",
                revision=content_revision((member,)),
                files=(member,),
            )
        )
    )
    provider = HuggingFaceProvider(
        root, snapshot.repository, "model", api=HfApi(token=False)
    )

    def download_metadata(
        location: StoredFile[HuggingFaceStageResultSnapshotRef],
    ) -> Path:
        """Allow ordinary manifest retrieval while rejecting a second payload cache."""
        assert location.path == "manifest.json"
        return metadata

    requests: list[str] = []

    def respond(request: hub_http.Request) -> hub_http.Response:
        """Serve the single immutable payload through the streaming HTTP path."""
        requests.append(request.url.path)
        return hub_http.Response(200, content=payload, request=request)

    client = hub_http.Client(transport=hub_http.MockTransport(respond))
    monkeypatch.setattr(provider, "_download", download_metadata)
    monkeypatch.setattr("viper.huggingface.get_session", lambda: client)
    cloud = ViperCloud(
        root,
        HuggingFaceRepository(repository=snapshot.repository, repo_type="model"),
        provider=provider,
    )
    monkeypatch.setattr(ViperCloud, "for_reference", lambda *_: cloud)
    return cloud, resolve_snapshot_file_ref(snapshot, member), client, requests


def test_managed_huggingface_restore_streams_into_shared_store(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An ordinary HF restore creates its verified payload only in shared storage."""
    _, reference, client, requests = _huggingface_cloud(tmp_path, monkeypatch)
    fetcher = RunFetcher(tmp_path, ArtifactStore(tmp_path), "")

    with client:
        restored = fetcher.path(reference)
    assert restored.read_bytes() == b"weights"
    assert restored.is_relative_to(tmp_path / ".viper/store/objects")
    assert len(requests) == 1
    assert requests[0].endswith("/weights.bin")


def test_bounded_huggingface_restore_keeps_task_cache(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Transfer verification streams to its own cache despite shared local bytes."""
    ordinary = ArtifactStore(tmp_path)
    resident = ordinary.resolved_files({"local-weights.bin": b"weights"})[0]
    _, reference, client, requests = _huggingface_cloud(tmp_path, monkeypatch)
    task_cache = tmp_path / "transfer/cache"
    fetcher = RunFetcher(tmp_path, ordinary, "", cache_root=task_cache)

    with client:
        restored = fetcher.path(reference)
    assert restored.read_bytes() == b"weights"
    assert restored.is_relative_to(task_cache / "verified-objects")
    assert restored != ordinary.resolve(resident)
    assert len(requests) == 1
    assert requests[0].endswith("/weights.bin")


def test_scoped_stream_restores_cloud_payload_once(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Stream from the existing disk cache, not from a second payload buffer."""
    published = MemoryCloud({"weights.bin": b"weights"})
    reference = resolve_snapshot_file_ref(published.snapshot, published.members[0])
    monkeypatch.setattr(RunFetcher, "_cloud_service", lambda *_: published)
    locks = PayloadLocks(tmp_path)
    with RunFetcher(tmp_path, ArtifactStore(tmp_path), "") as fetcher:
        assert published.downloads == 0
        with fetcher.open(reference) as stream:
            assert published.downloads == 1
            assert stream.read() == b"weights"
            assert not stream.writable()
            with locks.exclusive(reference) as acquired:
                assert not acquired
        assert stream.closed
        with fetcher.open(reference) as stream:
            assert stream.read() == b"weights"
        assert published.downloads == 1
    with locks.exclusive(reference) as acquired:
        assert acquired
    assert (
        ArtifactStore(tmp_path)
        .resolve(reference)
        .is_relative_to(tmp_path / ".viper/store/objects")
    )


def test_registered_cache_hit_does_not_construct_cloud_provider(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A later run can reuse a verified shared cache without cloud credentials."""
    published = MemoryCloud({"weights.bin": b"weights"})
    reference = resolve_snapshot_file_ref(published.snapshot, published.members[0])
    store = ArtifactStore(tmp_path)
    resident = store.resolve(reference, cloud=cast(ViperCloud, published))
    monkeypatch.setattr(RunFetcher, "_cloud_service", _no_cloud_client)
    fresh = RunFetcher(tmp_path, ArtifactStore(tmp_path), "")

    assert fresh.read(reference) == b"weights"
    assert fresh.path(reference) == resident
    assert published.downloads == 1


def test_new_snapshot_uses_registered_equal_content_original_without_downloading(
    tmp_path: Path,
) -> None:
    """First access to another snapshot reuses an original with the same bytes."""
    store = ArtifactStore(tmp_path)
    original = tmp_path / "checkpoint.pt"
    original.write_bytes(b"weights")
    old_member = snapshot_file("old/weights.bin", b"weights")
    old_source = LocalStageResultSnapshotRef(
        workspace=tmp_path, commit=content_revision((old_member,))
    )
    _register_original(store, old_source, old_member, original)
    published = MemoryCloud({"new/weights.bin": b"weights"})
    reference = resolve_snapshot_file_ref(published.snapshot, published.members[0])

    resolved = store.resolve(reference, cloud=cast(ViperCloud, published))

    assert resolved == original
    assert resolved.read_bytes() == b"weights"
    assert published.downloads == 0
    # Shared bytes require the exact original membership before reuse.
    assert store.registry.snapshot(published.snapshot) is not None
    assert (
        store.snapshot_files(published.snapshot, cloud=cast(ViperCloud, published))
        == published.members
    )
    assert store.registry.snapshot(published.snapshot) is not None
    assert not (tmp_path / ".viper/store/objects").exists()
    invented = reference.model_copy(
        update={
            "stored_at": reference.stored_at.model_copy(update={"path": "invented.bin"})
        }
    )
    with pytest.raises(VerificationError, match="snapshot inventory"):
        store.read(invented, cloud=cast(ViperCloud, published))
    assert published.downloads == 0
