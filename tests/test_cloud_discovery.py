"""Observe discovery using independent stores and a shared cloud provider."""

import hashlib
import shutil
from pathlib import Path
from typing import Any, cast

import pytest

from tests.test_cloud_service import _managed_hub, _PublicDataset
from tests.test_storage import InMemoryViperCloudProvider, _git_origin
from viper._cloud import (
    GcsRepository,
    HuggingFaceRepository,
    RevisionManifest,
    SnapshotCopy,
    ViperCloudError,
    canonical_json_bytes,
)
from viper._discovery import file_records, register_copy, register_discovery
from viper._git_proof import capture_git_file_proof, proof_member_path
from viper._local_scope import scoped_local_resolution
from viper._source import RunFetcher, run_git
from viper._terminal import RestoreError, _terminal_reference
from viper.cloud import PublicationTarget, ViperCloud
from viper.evidence import VerificationError, VerificationPolicy
from viper.execution._offload_worker import drain_once
from viper.huggingface import HuggingFaceProvider
from viper.references import (
    BenchmarkFile,
    GcsStageResultSnapshotRef,
    GitFileRef,
    GitSource,
    LocalStageResultSnapshotRef,
    ResolvedFileRef,
    RunFile,
    resolve_snapshot_file_ref,
    snapshot_for,
)
from viper.serialization import document_digest, serialize_document
from viper.storage import (
    ArtifactStore,
    LocalStoreError,
    ViperCloudDestination,
    publication_status,
    workflow,
)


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


def test_read_exact_publication_key_and_saved_reference(tmp_path, monkeypatch):
    """Resolve an older publication by its complete key or a pinned reference."""
    root, provider, target, copy = _published(tmp_path, monkeypatch)
    assert isinstance(copy.source, LocalStageResultSnapshotRef)
    shutil.rmtree(copy.source.workspace)
    (root / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
    )
    monkeypatch.setattr("viper._offload.start_publication_worker", lambda *args: None)
    with scoped_local_resolution(root):
        store = ArtifactStore(root, targets=(target,))
        ref = resolve_snapshot_file_ref(copy.source, copy.source_files[0])
        assert store.reference("model/a.bin") == ref
        assert provider.fetch_to_path_calls == []
        with pytest.raises(LocalStoreError, match="not found"):
            store.read("a.bin")
        assert store.read("model/a.bin") == b"aaa"
        assert len(provider.fetch_to_path_calls) == 1
        # A different file published under the same path must not silently win.
        alternate = ArtifactStore(root)
        with workflow(root, targets=(target,)) as publication:
            other = alternate.write({"model/a.bin": b"new"})["model/a.bin"]
        drain_once(root)
        assert publication_status(publication.operation_path).status == "complete"
        with pytest.raises(LocalStoreError, match="ambiguous"):
            store.read("model/a.bin")
        (root / "a.ref.json").write_text(ref.model_dump_json())
        assert store.reference("a.ref.json") == ref
        assert store.read("a.ref.json") == b"aaa"
        assert store.read(other) == b"new"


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
    reference = ResolvedFileRef[GitFileRef](
        stored_at=location, sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw)
    )
    proof = capture_git_file_proof(
        reference, lambda kind, oid: run_git(origin, "cat-file", kind, oid)
    )
    store = ArtifactStore(root, targets=(target,))
    store.registry.register_git_file(proof, raw)
    assert store.downloads.lookup(reference) is None
    assert store.registry.file_backings(reference) == ()
    cloud = ViperCloud(root, target.repository, provider=provider)
    stale, stale_members = cloud.publish(
        target.destination, {path: raw, "stale.bin": b"old backing"}
    )
    old = next(member for member in stale_members if member.path == path)
    old_reference = resolve_snapshot_file_ref(stale, old)
    store.resolve(old_reference).unlink()
    assert store.registry.file_backings(reference)
    transfer = provider.fetch_to_path

    def unavailable_old(location, identity, destination):
        """Fail the previously verified backing after its payload disappears."""
        if location == old_reference.stored_at:
            raise ViperCloudError("old backing unavailable")
        return transfer(location, identity, destination)

    monkeypatch.setattr(provider, "fetch_to_path", unavailable_old)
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
        """Model unavailable authoritative Git, independent of cloud storage."""
        raise VerificationError("Git repository does not supply the commit")

    monkeypatch.setattr("viper._source.fetch_git_file_bytes", deny_repository)
    repository = str(location.repository)
    policy = VerificationPolicy(frozenset({repository}))
    with RunFetcher(root, store, "") as fetcher:
        assert fetcher.read(reference) == raw
        with pytest.raises(VerificationError, match="pinned commit in Git"):
            fetcher.read_executable_source(location, policy)
    (root / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
    )
    shutil.copytree(origin / ".git", root / ".git")
    run_git(root, "remote", "add", "origin", repository)
    run_git(
        root,
        "-c",
        "user.name=Viper tests",
        "-c",
        "user.email=viper@example.com",
        "commit",
        "--allow-empty",
        "-m",
        "later",
    )
    assert run_git(root, "rev-parse", "HEAD").decode().strip() != commit
    foreign = tmp_path / "foreign"
    unrelated_commit = _git_origin(foreign, {path: b"different source"})
    run_git(root, "fetch", str(foreign), unrelated_commit)
    unrelated = location.model_copy(update={"commit": unrelated_commit})
    # Merely fetching an unrelated Git object does not approve its execution.
    with RunFetcher(root, store, repository) as fetcher:
        assert fetcher.read_executable_source(location, policy) == raw
        with pytest.raises(VerificationError, match="pinned commit in Git"):
            fetcher.read_executable_source(unrelated, policy)


@pytest.mark.parametrize("envelope_first", [False, True])
def test_git_index_selects_exact_envelope_among_equal_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, envelope_first: bool
) -> None:
    """Index a verified Git envelope regardless of equal-content copy order."""
    root, provider, target, _ = _published(tmp_path, monkeypatch)
    store = ArtifactStore(root, targets=(target,))
    raw = b"source code"
    location = GitFileRef(
        repository="https://example.com/source.git",
        commit=_git_origin(tmp_path / "origin", {"loader.py": raw}),
        path="loader.py",
    )
    reference = ResolvedFileRef[GitFileRef](
        stored_at=location, sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw)
    )
    proof = capture_git_file_proof(
        reference, lambda kind, oid: run_git(tmp_path / "origin", "cat-file", kind, oid)
    )
    store.registry.register_git_file(proof, raw)
    cloud = ViperCloud(root, target.repository, provider=provider)
    envelope = {
        "loader.py": raw,
        proof_member_path(location): canonical_json_bytes(proof),
    }
    ordinary = {"unrelated.bin": raw}
    published_envelope = None
    for index, files in enumerate(
        (envelope, ordinary) if envelope_first else (ordinary, envelope)
    ):
        source = store.snapshot(files)
        published, members = cloud.publish(target.destination, files)
        assert isinstance(published, GcsStageResultSnapshotRef)
        copy = SnapshotCopy(
            source=source,
            source_files=members,
            expected=RevisionManifest(
                owner=published.owner,
                workspace=published.workspace,
                revision=published.revision,
                files=members,
            ),
            dependencies_sha256="0" * 64,
            previous_head=None,
            published=published,
        )
        cloud.verify_copy(copy)
        store.registry.persist_backing(copy, f".viper/store/proofs/{index}.json")
        if files is envelope:
            published_envelope = published
    receiving = ViperCloudDestination(owner="owner", workspace="receiving")
    register_discovery(cloud, receiving, store.registry, (reference,), (), ())
    keys = list(provider.iter_discovery(receiving, f"git/{document_digest(location)}"))
    assert len(keys) == 1
    encoded = provider.read_discovery(receiving, keys[0])
    assert encoded is not None
    locator = ResolvedFileRef.model_validate_json(encoded)
    assert snapshot_for(locator.stored_at) == published_envelope
    assert locator.stored_at.path == proof_member_path(location)


@pytest.mark.parametrize("outage", ["manifest", "payload"])
def test_git_discovery_prefers_complete_backup_and_skips_stale_envelope(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, outage: str
) -> None:
    """Restore an exact Git proof even when the first indexed replica fails."""
    root, provider, target, _ = _published(tmp_path, monkeypatch)
    store = ArtifactStore(root, targets=(target,))
    origin = tmp_path / "origin"
    raw = b"source code"
    location = GitFileRef(
        repository="https://example.com/source.git",
        commit=_git_origin(origin, {"loader.py": raw}),
        path="loader.py",
    )
    reference = ResolvedFileRef[GitFileRef](
        stored_at=location, sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw)
    )
    proof = capture_git_file_proof(
        reference, lambda kind, oid: run_git(origin, "cat-file", kind, oid)
    )
    store.registry.register_git_file(proof, raw)
    cloud = ViperCloud(root, target.repository, provider=provider)
    files = {"loader.py": raw, proof_member_path(location): canonical_json_bytes(proof)}
    source = store.snapshot(files)
    copies = []
    for workspace in ("primary", "backup"):
        destination = ViperCloudDestination(owner="owner", workspace=workspace)
        published, members = cloud.publish(destination, files)
        assert isinstance(published, GcsStageResultSnapshotRef)
        copy = SnapshotCopy(
            source=source,
            source_files=members,
            expected=RevisionManifest(
                owner=published.owner,
                workspace=published.workspace,
                revision=published.revision,
                files=members,
            ),
            dependencies_sha256="0" * 64,
            previous_head=None,
            published=published,
        )
        cloud.verify_copy(copy)
        copies.append(copy)
    metadata = next(
        member for member in members if member.path == proof_member_path(location)
    )

    def locator_key(copy: SnapshotCopy) -> str:
        """Order the locators as the discovery provider does."""
        assert copy.published is not None
        return document_digest(resolve_snapshot_file_ref(copy.published, metadata))

    copies.sort(key=locator_key)
    stale, healthy = copies
    for index, copy in enumerate(copies):
        store.registry.persist_backing(copy, f".viper/store/proofs/{index}.json")
    receiving = target.destination
    register_copy(cloud, receiving, healthy)
    register_discovery(
        cloud,
        receiving,
        store.registry,
        (reference,),
        (healthy,),
        (),
        copies_registered=True,
    )
    prefix = f"git/{document_digest(location)}"
    assert len(list(provider.iter_discovery(receiving, prefix))) == 1
    # An old immutable locator may still be present after earlier publication.
    register_copy(cloud, receiving, stale)
    assert len(list(provider.iter_discovery(receiving, prefix))) == 2
    read_manifest = provider.read_manifest
    transfer = provider.fetch_to_path

    def failing_manifest(snapshot):
        """Simulate the original revision becoming unavailable."""
        if outage == "manifest" and snapshot == stale.published:
            raise ViperCloudError("stale envelope unavailable")
        return read_manifest(snapshot)

    def failing_transfer(location, identity, destination):
        """Simulate disappearance of the first replica's payload."""
        if outage == "payload" and snapshot_for(location) == stale.published:
            raise ViperCloudError("stale envelope unavailable")
        return transfer(location, identity, destination)

    monkeypatch.setattr(provider, "read_manifest", failing_manifest)
    monkeypatch.setattr(provider, "fetch_to_path", failing_transfer)
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    assert ArtifactStore(fresh, targets=(target,)).discover_git(location) == proof
    assert ArtifactStore(fresh, targets=(target,)).read(reference) == raw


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


@pytest.mark.parametrize(
    ("reference_type", "filename"),
    (
        (RunFile, "resolved.yaml"),
        (BenchmarkFile, "benchmark.result.yaml"),
    ),
)
@pytest.mark.parametrize("sidecar", (False, True))
def test_cloned_terminal_recovers_original_inventory(
    tmp_path, monkeypatch, reference_type, filename, sidecar
):
    """Recover a cloned run or benchmark with or without an exact cloud pointer."""
    root, provider, target, _ = _published(tmp_path, monkeypatch)
    producer = tmp_path / "producer"
    store = ArtifactStore(producer)
    relative = f"experiments/probe/runs/baseline/01ARZ3NDEKTSV4RRFFQ69G5FAV/{filename}"
    raw = b"saved terminal"
    source = store.snapshot({relative: raw})
    members = store.snapshot_files(source)
    cloud = ViperCloud(producer, target.repository, provider=provider)
    published, _ = cloud.publish(target.destination, {relative: raw})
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
    reference = reference_type.model_validate(
        resolve_snapshot_file_ref(
            published if sidecar else source, members[0]
        ).model_dump()
    )
    if not sidecar:
        provider.write_discovery(
            target.destination,
            f"paths/{relative}/{document_digest(reference)}.json",
            canonical_json_bytes(reference),
        )
    shutil.rmtree(producer)
    terminal = root / relative
    terminal.parent.mkdir(parents=True)
    terminal.write_bytes(raw)
    if sidecar:
        terminal.with_suffix(".ref.yaml").write_bytes(serialize_document(reference))
    consumer = ArtifactStore(root, targets=(target,))
    assert consumer.registry.snapshot(snapshot_for(reference.stored_at)) is None
    with RunFetcher(root, consumer, "") as fetcher:
        assert (
            _terminal_reference(root, terminal, raw, reference_type, fetcher)
            == reference
        )
        with pytest.raises(RestoreError, match="differs from terminal identity"):
            _terminal_reference(root, terminal, b"changed", reference_type, fetcher)


def test_discovery_rejects_changed_record_and_ambiguous_path(tmp_path, monkeypatch):
    """A path is an index, not authority to rewrite an immutable reference."""
    root, provider, target, copy = _published(tmp_path, monkeypatch)
    relative = (
        "experiments/probe/runs/baseline/01ARZ3NDEKTSV4RRFFQ69G5FAV/resolved.yaml"
    )
    ref = RunFile.model_validate(
        resolve_snapshot_file_ref(copy.source, copy.source_files[0]).model_dump()
    )
    ref = ref.model_copy(
        update={"stored_at": ref.stored_at.model_copy(update={"path": relative})}
    )
    key = f"paths/{relative}/{document_digest(ref)}.json"
    provider.write_discovery(target.destination, key, canonical_json_bytes(ref))
    store = ArtifactStore(root, targets=(target,))
    assert store.discover_terminal(relative, RunFile) == ref
    other = ref.model_copy(update={"sha256": "f" * 64})
    other_key = f"paths/{relative}/{document_digest(other)}.json"
    provider.write_discovery(target.destination, other_key, canonical_json_bytes(other))
    with pytest.raises(ValueError, match="ambiguous"):
        store.discover_terminal(relative, RunFile)
    provider.discovery[
        (target.destination.owner, target.destination.workspace, other_key)
    ] = canonical_json_bytes(ref)
    with pytest.raises(ViperCloudError, match="address"):
        store.discover_terminal(relative, RunFile)


@pytest.mark.parametrize("managed", [True, False])
def test_hub_discovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, managed: bool
) -> None:
    """Keep local recovery evidence intact and project only managed Hub records."""
    root = tmp_path / "private-producer"
    root.mkdir()
    remote = _PublicDataset(tmp_path / "cache")
    provider = (
        _managed_hub(root, remote)
        if managed
        else HuggingFaceProvider(root, "owner/data", "dataset", api=cast(Any, remote))
    )
    monkeypatch.setattr(provider, "_download", remote.download)
    target = PublicationTarget(
        repository=HuggingFaceRepository(repository="owner/data", repo_type="dataset"),
        destination=ViperCloudDestination(owner="owner", workspace="models"),
    )
    cloud = ViperCloud(root, target.repository, provider=provider)
    store = ArtifactStore(root)
    path = "experiments/probe/runs/baseline/01ARZ3NDEKTSV4RRFFQ69G5FAV/resolved.yaml"
    payload = {path: b"synthetic"}
    source = store.snapshot(payload)
    files = store.snapshot_files(source)
    original = RunFile.from_file(resolve_snapshot_file_ref(source, files[0]))
    parent = provider.publication_head()
    published = provider.publish_revision(
        destination=target.destination,
        revision=source.commit,
        sources=payload,
        files=files,
        parent_commit=parent,
    )
    copy = SnapshotCopy(
        source=source,
        source_files=files,
        expected=RevisionManifest(
            owner="owner",
            workspace="models",
            revision=source.commit,
            files=files,
        ),
        dependencies_sha256="0" * 64,
        previous_head=parent,
        published=published,
    )
    store.registry.persist_backing(copy, ".viper/store/proofs/test.json")
    args = (
        cloud,
        target.destination,
        store.registry,
        (original,),
        (copy,),
        (original,),
    )
    register_discovery(*args)
    head = remote.head
    register_discovery(*args, verify_only=True)
    register_discovery(*args)
    assert remote.head == head
    assert copy.source == source and store.registry.backings(source) == (copy,)
    records = [
        raw
        for commit in remote.commits.values()
        for key, raw in commit.items()
        if "/discovery/" in key
    ]
    assert records
    assert any(str(root).encode() in raw for raw in records) is not managed
    expected = resolve_snapshot_file_ref(published if managed else source, files[0])
    assert list(file_records(((target, cloud),), path)) == [expected]
    reader = tmp_path / "reader"
    reader.mkdir()
    client = HuggingFaceProvider(reader, "owner/data", "dataset", api=cast(Any, remote))
    monkeypatch.setattr(client, "_download", remote.download)
    monkeypatch.setattr(client, "configure_fetch", lambda **kwargs: None)
    reading = ViperCloud(reader, target.repository, provider=client)
    monkeypatch.setattr(
        ViperCloud, "for_target", classmethod(lambda cls, root, target: reading)
    )
    monkeypatch.setattr(
        ViperCloud, "for_reference", classmethod(lambda cls, root, reference: reading)
    )
    consumer = ArtifactStore(reader, targets=(target,), allow_foreign_local=False)
    assert consumer.discover_terminal(path, RunFile) == RunFile.from_file(expected)
    assert consumer.snapshot_files(source) == files
    assert consumer.read(original) == b"synthetic"
    if managed:
        assert consumer.snapshot_files(published) == files
        assert consumer.read(expected) == b"synthetic"
        other = store.snapshot({"private": b"unpublished"})
        ref = resolve_snapshot_file_ref(other, store.snapshot_files(other)[0])
        with pytest.raises(ViperCloudError, match="complete snapshot copy"):
            register_discovery(
                cloud, target.destination, store.registry, (ref,), (), ()
            )
        assert remote.head == head
        # A valid descriptor under another content key cannot authorize recovery.
        tree = remote.commits[head]
        alias = next(key for key in tree if "/portable/" in key)
        tree[alias.replace(source.commit, other.commit)] = tree[alias]
        with pytest.raises(ValueError, match="does not match its revision"):
            consumer.discover_snapshot(other)
