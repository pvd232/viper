"""Observe discovery using independent stores and a shared cloud provider."""

from pathlib import Path

import pytest

from tests.test_storage import InMemoryViperCloudProvider
from viper._cloud import (
    GcsRepository,
    RevisionManifest,
    SnapshotCopy,
    ViperCloudError,
    canonical_json_bytes,
)
from viper._discovery import register_copy
from viper._local_scope import scoped_local_resolution
from viper._source import RunFetcher
from viper.cloud import PublicationTarget, ViperCloud
from viper.references import (
    LocalStageResultSnapshotRef,
    RunResultRef,
    resolve_snapshot_file_ref,
)
from viper.serialization import document_digest
from viper.storage import ArtifactStore, ViperCloudDestination


def _published(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Create an original two-member snapshot and publish its exact copy."""
    producer = tmp_path / "producer"
    producer.mkdir()
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    store = ArtifactStore(producer)
    source = store.snapshot({"model/a.bin": b"aaa", "model/b.bin": b"bbbb"})
    members = store.snapshot_files(source)
    provider = InMemoryViperCloudProvider(producer)

    target = PublicationTarget(
        repository=GcsRepository(bucket=provider.bucket),
        destination=ViperCloudDestination(owner="owner", workspace="models"),
    )
    cloud = ViperCloud(producer, target.repository, provider=provider)
    published, _ = cloud.publish(
        target.destination, {"model/a.bin": b"aaa", "model/b.bin": b"bbbb"}
    )
    copy = SnapshotCopy(
        source=source,
        source_files=members,
        expected=RevisionManifest(
            owner=target.destination.owner,
            workspace=target.destination.workspace,
            revision=source.commit,
            files=members,
        ),
        dependencies_sha256="0" * 64,
        previous_head=None,
        published=published,
    )
    register_copy(cloud, target.destination, copy)
    monkeypatch.setattr(
        ViperCloud,
        "for_target",
        classmethod(
            lambda cls, root, selected: ViperCloud(
                root, selected.repository, provider=provider
            )
        ),
    )
    monkeypatch.setattr(
        ViperCloud,
        "for_reference",
        classmethod(
            lambda cls, root, reference: ViperCloud(
                root, target.repository, provider=provider
            )
        ),
    )
    return consumer, provider, target, copy


def test_discovery_fetches_only_selected_member(tmp_path, monkeypatch):
    """Discover metadata, verify one payload, and reuse it locally."""
    root, provider, target, copy = _published(tmp_path, monkeypatch)
    assert isinstance(copy.source, LocalStageResultSnapshotRef)
    member = copy.source_files[0]
    reference = resolve_snapshot_file_ref(copy.source, member)
    with scoped_local_resolution(root):
        store = ArtifactStore(root, targets=(target,))
        assert store.snapshot_files(copy.source) == copy.source_files
        assert provider.fetch_to_path_calls == []
        assert store.registry.backings(copy.source) == ()
        assert store.registry.file_backings(reference) == ()
        assert store.resolve(reference).read_bytes() == b"aaa"
        assert len(provider.fetch_to_path_calls) == 1
        assert store.registry.backings(copy.source) == ()
        assert len(store.registry.file_backings(reference)) == 1

        def reject(*args, **kwargs):
            pytest.fail("warm read contacted cloud")

        monkeypatch.setattr(provider, "iter_discovery", reject)
        assert ArtifactStore(root, targets=(target,)).read(reference) == b"aaa"
        assert len(provider.fetch_to_path_calls) == 1


def test_fetcher_prefers_available_original_to_discovery(tmp_path, monkeypatch):
    """A permitted original workspace remains readable during a cloud outage."""
    root, provider, target, copy = _published(tmp_path, monkeypatch)
    assert isinstance(copy.source, LocalStageResultSnapshotRef)
    reference = resolve_snapshot_file_ref(copy.source, copy.source_files[0])

    def reject(*args, **kwargs):
        raise ViperCloudError("discovery unavailable")

    monkeypatch.setattr(provider, "iter_discovery", reject)
    with RunFetcher(root, ArtifactStore(root, targets=(target,)), "") as fetcher:
        assert fetcher.read(reference) == b"aaa"
        assert fetcher(reference.stored_at) == b"aaa"
        assert fetcher.snapshot_files(copy.source) == copy.source_files
    assert provider.fetch_to_path_calls == []


def test_fetcher_discovers_after_original_payload_eviction(tmp_path, monkeypatch):
    """Recover from cloud when original inventory survives without its payload."""
    root, provider, target, copy = _published(tmp_path, monkeypatch)
    assert isinstance(copy.source, LocalStageResultSnapshotRef)
    reference = resolve_snapshot_file_ref(copy.source, copy.source_files[0])
    ArtifactStore(copy.source.workspace).resolve(reference).unlink()
    with RunFetcher(root, ArtifactStore(root, targets=(target,)), "") as fetcher:
        assert fetcher.read(reference) == b"aaa"
    assert len(provider.fetch_to_path_calls) == 1


def test_discovery_rejects_wrong_original_member(tmp_path, monkeypatch):
    """Equal bytes cannot establish membership at an invented original path."""
    root, provider, target, copy = _published(tmp_path, monkeypatch)
    ref = resolve_snapshot_file_ref(copy.source, copy.source_files[0])
    bad = ref.model_copy(
        update={"stored_at": ref.stored_at.model_copy(update={"path": "other.bin"})}
    )
    with scoped_local_resolution(root):
        store = ArtifactStore(root, targets=(target,))
        with pytest.raises(ValueError, match="inventory"):
            store.read(bad)
        assert provider.fetch_to_path_calls == []
        assert store.registry.file_backings(ref) == ()


def test_discovery_rejects_changed_record_and_ambiguous_path(tmp_path, monkeypatch):
    """A path is an index, not authority to rewrite an immutable reference."""
    root, provider, target, copy = _published(tmp_path, monkeypatch)
    relative = (
        "experiments/probe/runs/baseline/01ARZ3NDEKTSV4RRFFQ69G5FAV/resolved.yaml"
    )
    ref = RunResultRef.model_validate(
        resolve_snapshot_file_ref(copy.source, copy.source_files[0]).model_dump()
    )
    ref = ref.model_copy(
        update={"stored_at": ref.stored_at.model_copy(update={"path": relative})}
    )
    key = f"paths/{relative}/{document_digest(ref)}.json"
    provider.write_discovery(target.destination, key, canonical_json_bytes(ref))
    store = ArtifactStore(root, targets=(target,))
    assert store.discover_terminal(relative, RunResultRef) == ref
    other = ref.model_copy(update={"sha256": "f" * 64})
    other_key = f"paths/{relative}/{document_digest(other)}.json"
    provider.write_discovery(target.destination, other_key, canonical_json_bytes(other))
    with pytest.raises(ValueError, match="ambiguous"):
        store.discover_terminal(relative, RunResultRef)
    provider.discovery[
        (target.destination.owner, target.destination.workspace, other_key)
    ] = canonical_json_bytes(ref)
    with pytest.raises(ViperCloudError, match="address"):
        store.discover_terminal(relative, RunResultRef)
