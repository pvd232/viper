"""Observe discovery using independent stores and a shared cloud provider."""

import hashlib
from pathlib import Path

import pytest

from tests.test_storage import InMemoryViperCloudProvider, _git_origin
from viper._cloud import (
    GcsRepository,
    RevisionManifest,
    SnapshotCopy,
    ViperCloudError,
    canonical_json_bytes,
)
from viper._discovery import register_copy
from viper._git_proof import capture_git_file_proof, proof_member_path
from viper._local_scope import scoped_local_resolution
from viper._source import RunFetcher, run_git
from viper.cloud import PublicationTarget, ViperCloud
from viper.evidence import VerificationError, VerificationPolicy
from viper.references import (
    GcsStageResultSnapshotRef,
    GitFileRef,
    GitSource,
    LocalStageResultSnapshotRef,
    ResolvedGitFileRef,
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


def test_exact_cloud_address_does_not_require_discovery(tmp_path, monkeypatch):
    """Read the sealed provider address even when discovery is unavailable."""
    root, provider, target, copy = _published(tmp_path, monkeypatch)
    assert copy.published is not None
    reference = resolve_snapshot_file_ref(copy.published, copy.source_files[0])

    def reject(*args, **kwargs):
        raise ViperCloudError("discovery unavailable")

    monkeypatch.setattr(provider, "iter_discovery", reject)
    store = ArtifactStore(root, targets=(target,))
    assert store.snapshot_files(copy.published) == copy.source_files
    assert store.read(reference) == b"aaa"
    assert len(provider.fetch_to_path_calls) == 1


def test_git_discovery_recovers_payload_when_proof_survives(tmp_path, monkeypatch):
    """A saved Git proof with no cached payload still permits discovery."""
    root, provider, target, _ = _published(tmp_path, monkeypatch)
    raw = b"source code"
    path = "src/model.py"
    origin = tmp_path / "git-origin"
    commit = _git_origin(origin, {path: raw})
    location = GitFileRef(
        repository="https://example.com/source.git", commit=commit, path=path
    )
    reference = ResolvedGitFileRef(
        stored_at=location, sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw)
    )
    proof = capture_git_file_proof(
        reference, lambda kind, oid: run_git(origin, "cat-file", kind, oid)
    )
    store = ArtifactStore(root, targets=(target,))
    store.registry.register_git_file(proof, raw)
    assert store.cached_read(reference) is None
    assert store.registry.file_backings(reference) == ()
    cloud = ViperCloud(root, target.repository, provider=provider)
    published, members = cloud.publish(
        target.destination,
        {path: raw, proof_member_path(reference): canonical_json_bytes(proof)},
    )
    assert isinstance(published, GcsStageResultSnapshotRef)
    copy = SnapshotCopy(
        source=GitSource(repository=location.repository, commit=commit),
        source_files=members,
        expected=RevisionManifest(
            owner=target.destination.owner,
            workspace=target.destination.workspace,
            revision=published.revision,
            files=members,
        ),
        dependencies_sha256="0" * 64,
        previous_head=None,
        published=published,
    )
    register_copy(cloud, target.destination, copy)
    monkeypatch.setattr(
        "viper._source.fetch_git_file_bytes",
        lambda *args, **kwargs: pytest.fail("Git remote contacted"),
    )
    with RunFetcher(root, store, "") as fetcher:
        assert fetcher.read(reference) == raw
        assert fetcher.path(reference).read_bytes() == raw
    assert store.registry.git_file_proof(location) == proof

    def deny_repository(*args, **kwargs):
        """Model a commit that the named Git repository cannot authenticate."""
        raise VerificationError("Git repository does not supply the commit")

    monkeypatch.setattr("viper._source.fetch_git_file_bytes", deny_repository)
    repository = str(location.repository)
    with RunFetcher(root, store, "") as fetcher:
        assert fetcher.read(reference) == raw
        with pytest.raises(VerificationError, match="approve the exact"):
            fetcher.read_executable_source(
                location, VerificationPolicy(frozenset({repository}))
            )
        with pytest.raises(VerificationError, match="explicit approval"):
            fetcher.read_executable_source(
                location, VerificationPolicy(frozenset({f"{repository}#{'0' * 40}"}))
            )
        assert (
            fetcher.read_executable_source(
                location, VerificationPolicy(frozenset({f"{repository}#{commit}"}))
            )
            == raw
        )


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
