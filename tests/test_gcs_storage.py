"""Verify the production GCS adapter without contacting Google Cloud."""

from __future__ import annotations

import base64
import hashlib
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, Lock, get_ident
from typing import Any, cast
from unittest.mock import patch

import pytest
from google.api_core.exceptions import Forbidden, NotFound, PreconditionFailed
from google.cloud import storage
from google_crc32c import value as crc32c

from tests.test_background_publication import _snapshot
from tests.test_storage import _git_origin
from viper import _offload, _subprocess
from viper._cloud import (
    GcsRepository,
    RevisionManifest,
    SnapshotCopy,
    SnapshotInventory,
    ViperCloudError,
    copy_version_digest,
    manifest_revision,
)
from viper._discovery import copy_version_path, register_copy
from viper._source import run_git
from viper.cloud import PublicationTarget, ViperCloud
from viper.evidence import VerificationError
from viper.execution._offload_worker import (
    _finalize,
    _publish_job,
    _publish_snapshot,
    drain_once,
)
from viper.execution._promotion_journal import PublicationJournal
from viper.gcs import (
    GCS_OPERATION_TIMEOUT_SECONDS,
    GcsProgressEvent,
    GcsProvider,
)
from viper.references import (
    GcsStageResultSnapshotRef,
    ResolvedFileRef,
    SnapshotFileRef,
    StoredFile,
    resolve_snapshot_file_ref,
    snapshot_location,
)
from viper.storage import (
    ArtifactStore,
    ViperCloudDestination,
    import_publication_copies,
)


@pytest.fixture(autouse=True)
def _private_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Isolate simulated generations from actual user evidence."""
    home = tmp_path.parent / (tmp_path.name + "-home")
    home.mkdir(exist_ok=True)
    monkeypatch.setenv("HOME", str(home))


class _Blob:
    """Model the GCS blob operations used by the production adapter."""

    def __init__(self, bucket: _Bucket, name: str) -> None:
        """Bind one object name to the shared fake bucket."""
        self.bucket = bucket
        self.name = name
        self.metadata: dict[str, str] | None = None
        self.generation: int | None = None
        self.metageneration: int | None = None

    def upload_from_string(
        self,
        raw: bytes,
        *,
        content_type: str,
        if_generation_match: int,
        checksum: str,
        timeout: float,
    ) -> None:
        """Create an object only when its key is absent."""
        assert content_type == "application/octet-stream"
        assert if_generation_match == 0
        assert checksum == "crc32c"
        assert timeout == GCS_OPERATION_TIMEOUT_SECONDS
        self.bucket.upload_attempts.append(self.name)
        if self.name in self.bucket.objects:
            raise PreconditionFailed("object exists")
        self.bucket.next_generation += 1
        self.generation = self.bucket.next_generation
        self.bucket.objects[self.name] = (
            raw,
            dict(self.metadata or {}),
            self.generation,
        )

    def delete(
        self,
        *,
        if_generation_match: int,
        if_metageneration_match: int | None = None,
        timeout: float,
    ) -> None:
        """Remove only the live generation named by the uploader."""
        assert timeout == GCS_OPERATION_TIMEOUT_SECONDS
        if self.name not in self.bucket.objects:
            raise NotFound("missing")
        if self.bucket.objects[self.name][2] != if_generation_match:
            raise PreconditionFailed("replaced")
        if (
            if_metageneration_match is not None
            and self.bucket.metagenerations.get(self.name, 1) != if_metageneration_match
        ):
            raise PreconditionFailed("metadata changed")
        del self.bucket.objects[self.name]

    def upload_from_filename(
        self,
        filename: str,
        *,
        content_type: str,
        if_generation_match: int,
        checksum: str,
        timeout: float,
    ) -> None:
        """Model the streaming upload path used for file-backed sources."""
        with Path(filename).open("rb") as stream:
            raw = stream.read()
        self.upload_from_string(
            raw,
            content_type=content_type,
            if_generation_match=if_generation_match,
            checksum=checksum,
            timeout=timeout,
        )

    def download_as_bytes(
        self,
        *,
        checksum: str | None,
        timeout: float,
        start: int | None = None,
        end: int | None = None,
    ) -> bytes:
        """Return the current object bytes."""
        assert checksum in {"crc32c", None}
        assert timeout == GCS_OPERATION_TIMEOUT_SECONDS
        self.bucket.download_calls.append(self.name)
        if self.name not in self.bucket.objects:
            raise NotFound("object missing")
        raw = self.bucket.objects[self.name][0]
        if start is None and end is None:
            return raw
        lower = 0 if start is None else start
        upper = len(raw) - 1 if end is None else end
        return raw[lower : upper + 1]

    def download_to_filename(
        self,
        filename: str,
        *,
        if_generation_match: int,
        checksum: str,
        timeout: float,
    ) -> None:
        """Model a streamed object download pinned to the current generation."""
        assert checksum == "crc32c"
        assert timeout == GCS_OPERATION_TIMEOUT_SECONDS
        self.bucket.file_download_calls.append(self.name)
        raw, _, generation = self.bucket.objects[self.name]
        if generation != if_generation_match:
            raise PreconditionFailed("replaced")
        with Path(filename).open("wb") as stream:
            stream.write(raw)

    def download_to_file(
        self,
        stream: Any,
        *,
        if_generation_match: int,
        checksum: str,
        timeout: float,
    ) -> None:
        """Stream the selected immutable generation to a file-like consumer."""
        assert checksum == "crc32c"
        assert timeout == GCS_OPERATION_TIMEOUT_SECONDS
        self.bucket.stream_download_calls.append(self.name)
        raw, _, generation = self.bucket.objects[self.name]
        assert generation == if_generation_match
        stream.write(raw)

    def reload(self, *, timeout: float) -> None:
        """Load the current object's metadata and generation."""
        self.bucket.reload_calls.append(self.name)
        assert timeout == GCS_OPERATION_TIMEOUT_SECONDS
        if self.name not in self.bucket.objects:
            raise NotFound("object missing")
        raw, metadata, generation = self.bucket.objects[self.name]
        assert raw is not None
        self.metadata = dict(metadata)
        self.generation = generation
        self.metageneration = self.bucket.metagenerations.get(self.name, 1)


class _Bucket:
    """Hold immutable objects and record streaming downloads."""

    def __init__(self) -> None:
        """Start with no cloud objects."""
        self.objects: dict[str, tuple[bytes, dict[str, str], int]] = {}
        self.next_generation = 0
        self.metagenerations: dict[str, int] = {}
        self.upload_attempts: list[str] = []
        self.reload_calls: list[str] = []
        self.download_calls: list[str] = []
        self.file_download_calls: list[str] = []
        self.stream_download_calls: list[str] = []

    def blob(self, name: str) -> _Blob:
        """Return a handle for one object name."""
        return _Blob(self, name)


class _Client:
    """Return one fake bucket through the Google client boundary."""

    def __init__(self) -> None:
        """Create the shared bucket."""
        self.api_endpoint = "https://gcs.test"
        self.selected_bucket: str | None = None
        self.value = _Bucket()

    def bucket(self, name: str) -> _Bucket:
        """Record and return the selected bucket."""
        self.selected_bucket = name
        return self.value

    def list_blobs(
        self, bucket: str, *, prefix: str, page_size: int, timeout: float
    ) -> list[_Blob]:
        """List only objects within the requested provider prefix."""
        assert bucket == self.selected_bucket
        assert page_size == 256 and timeout == GCS_OPERATION_TIMEOUT_SECONDS
        return [
            self.value.blob(key)
            for key in sorted(self.value.objects)
            if key.startswith(prefix)
        ]


def _range_blob(
    client: GcsProvider,
    fake: _Client,
    key: str,
    monkeypatch: pytest.MonkeyPatch,
) -> list[tuple[int, int]]:
    """Expose a real SDK blob whose transport reads fixture bytes."""
    raw, _, generation = fake.value.objects[key]
    blob = (
        storage.Client.create_anonymous_client()
        .bucket("fixture")
        .blob(key, generation=generation)
    )
    blob._properties.update(
        size=str(len(raw)),
        crc32c=base64.b64encode(crc32c(raw).to_bytes(4, "big")).decode(),
    )
    ranges: list[tuple[int, int]] = []
    lock = Lock()

    def download(stream: Any, *, start: int, end: int, **kwargs: Any) -> None:
        """Serve a range only when the SDK pins the correct generation."""
        assert kwargs["if_generation_match"] == generation
        assert kwargs["timeout"] == (GCS_OPERATION_TIMEOUT_SECONDS, 7)
        with lock:
            ranges.append((start, end))
        stream.write(raw[start : end + 1])

    monkeypatch.setattr(blob, "reload", lambda **kwargs: None)
    monkeypatch.setattr(blob, "_prep_and_do_download", download)
    original = fake.value.blob
    monkeypatch.setattr(
        client.bucket, "blob", lambda name: blob if name == key else original(name)
    )
    return ranges


def _client(root: Path) -> tuple[GcsProvider, _Client]:
    """Create the production adapter over an inspectable fake GCS client."""
    fake = _Client()
    client = GcsProvider(
        root,
        "mantra-fixture",
        prefix="viper",
        client=cast(Any, fake),
    )
    return client, fake


def _client_with_progress(
    root: Path,
) -> tuple[GcsProvider, _Client, list[GcsProgressEvent]]:
    """Create the GCS adapter and capture its structured progress events."""
    fake = _Client()
    events: list[GcsProgressEvent] = []
    client = GcsProvider(
        root,
        "mantra-fixture",
        prefix="viper",
        client=cast(Any, fake),
        progress=events.append,
    )
    return client, fake, events


def test_publishes_and_restores_durable_snapshot(tmp_path: Path) -> None:
    """Seal a snapshot, restore identical bytes and preserve its immutable address."""
    client, fake = _client(tmp_path)
    destination = ViperCloudDestination(owner="machina", workspace="mantra")
    path = "data/example.bin"
    raw = b"VIPER storage fixture\n"
    snapshot, (identity,) = client.publish(destination, {path: raw})
    assert isinstance(snapshot, GcsStageResultSnapshotRef)
    assert fake.selected_bucket == "mantra-fixture"
    assert identity.sha256 == hashlib.sha256(raw).hexdigest()
    prefix = f"viper/machina/mantra/{snapshot.revision}"
    assert fake.value.objects[f"viper/machina/mantra/blobs/{identity.sha256}"][0] == raw
    assert f"{prefix}/manifest.json" in fake.value.objects
    location = snapshot_location(snapshot, path)
    assert client.fetch(location) == raw
    client.verify_file(location, identity)
    assert client.publish(destination, {path: raw}) == (snapshot, (identity,))


def test_streams_file_backed_publication(tmp_path: Path) -> None:
    """Upload a confined path through publication while keeping reads bounded."""
    client, fake = _client(tmp_path)
    source = tmp_path / "large.bin"
    source.write_bytes(b"bounded blocks")
    destination = ViperCloudDestination(owner="machina", workspace="mantra")

    with patch.object(
        Path, "read_bytes", side_effect=AssertionError("loaded whole file")
    ):
        snapshot, (identity,) = client.publish(destination, {"data/large.bin": source})

    assert isinstance(snapshot, GcsStageResultSnapshotRef)
    key = f"viper/machina/mantra/blobs/{identity.sha256}"
    assert fake.value.objects[key][0] == b"bounded blocks"


def test_idempotent_upload_verifies_existing_payload_by_streaming(
    tmp_path: Path,
) -> None:
    """Verify reused publication bytes and emit progress for their exact identity."""
    client, fake, events = _client_with_progress(tmp_path)
    destination = ViperCloudDestination(owner="machina", workspace="mantra")
    raw = b"bounded blocks"
    path = "data/large.bin"
    snapshot, files = client.publish(destination, {path: raw})
    assert isinstance(snapshot, GcsStageResultSnapshotRef)
    prefix = f"viper/machina/mantra/{snapshot.revision}"
    key = f"viper/machina/mantra/blobs/{files[0].sha256}"
    events.clear()

    assert (
        client.publish_revision(
            destination=destination,
            revision=snapshot.revision,
            sources={path: raw},
            files=files,
        )
        == snapshot
    )

    assert key not in fake.value.download_calls
    assert fake.value.stream_download_calls == [key, f"{prefix}/manifest.json"]
    location = snapshot_location(snapshot, path)
    assert client.verify_file(location, files[0]) == str(fake.value.objects[key][2])
    assert fake.value.stream_download_calls.count(key) == 1

    _, metadata, generation = fake.value.objects[key]
    assert client.file_version(location) == str(generation)
    fake.value.objects[key] = (b"changed blocks", metadata, generation + 1)
    assert client.file_version(location) == str(generation + 1)
    assert fake.value.stream_download_calls.count(key) == 1

    with pytest.raises(ViperCloudError, match="identity changed"):
        client.verify_file(location, files[0])

    assert fake.value.stream_download_calls.count(key) == 2
    assert (
        GcsProgressEvent(
            phase="upload_reuse",
            bucket="mantra-fixture",
            key=key,
            owner=destination.owner,
            workspace=destination.workspace,
            revision=snapshot.revision,
            path=path,
            bytes=len(raw),
        )
        in events
    )


def test_fresh_provider_checks_copy_versions_without_payloads(tmp_path: Path) -> None:
    """Reject replaced or missing members using only a manifest and metadata."""
    provider, fake = _client(tmp_path)
    repository = GcsRepository(bucket="mantra-fixture")
    cloud = ViperCloud(tmp_path, repository, provider=provider)
    destination = ViperCloudDestination(owner="machina", workspace="mantra")
    data = {"a.bin": b"first", "b.bin": b"second"}
    snapshot, members = cloud.publish(destination, data)
    assert isinstance(snapshot, GcsStageResultSnapshotRef)
    copy = SnapshotCopy(
        source=ArtifactStore(tmp_path).snapshot(data),
        source_files=members,
        expected=provider.read_manifest(snapshot),
        dependencies_sha256="0" * 64,
        previous_head=None,
        published=snapshot,
    )
    _, versions = cloud.verify_copy_with_versions(copy)
    assert versions is not None
    digest = copy_version_digest(copy, versions)

    fresh = GcsProvider(tmp_path, repository.bucket, client=cast(Any, fake))
    reader = ViperCloud(tmp_path, repository, provider=fresh)
    bucket = fake.value
    bucket.download_calls.clear()
    bucket.stream_download_calls.clear()
    assert reader.matches_copy_version(copy, digest)

    prefix = f"viper/machina/mantra/{snapshot.revision}"
    key = f"viper/machina/mantra/blobs/{members[1].sha256}"
    raw, metadata, generation = bucket.objects[key]
    bucket.objects[key] = (raw, metadata, generation + 1)
    assert not reader.matches_copy_version(copy, digest)
    del bucket.objects[key]
    assert not reader.matches_copy_version(copy, digest)
    assert bucket.download_calls == [f"{prefix}/manifest.json"]
    assert not bucket.stream_download_calls
    assert not bucket.file_download_calls


@pytest.mark.parametrize("case", ("committed", "staged", "stale", "malformed"))
def test_clone_requires_committed_matching_versions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """Require committed matching versions and verify bytes on later reads."""
    producer = tmp_path / "producer"
    _git_origin(
        producer,
        {
            "viper.toml": (
                b'[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
            )
        },
    )
    provider, fake = _client(producer)
    target = PublicationTarget(
        repository=GcsRepository(bucket="mantra-fixture"),
        destination=ViperCloudDestination(owner="machina", workspace="mantra"),
    )
    cloud = ViperCloud(producer, target.repository, provider=provider)
    store = ArtifactStore(producer)
    source = store.snapshot({"weights.bin": b"weights"})
    members = store.snapshot_files(source)
    inventory = SnapshotInventory(source=source, source_files=members)
    with PublicationJournal(
        producer / "journal.json", "a" * 64, cloud, target.destination
    ) as journal:
        copy = journal.publish(inventory, {"weights.bin": b"weights"})
    register_copy(cloud, target.destination, copy)
    pin = copy_version_path(copy)
    original = (producer / pin).read_bytes()
    if case == "malformed":
        (producer / pin).write_bytes(b"invalid\n")
    if case != "staged":
        run_git(producer, "add", "--", pin)
        run_git(
            producer,
            "-c",
            "user.name=VIPER",
            "-c",
            "user.email=test@example.com",
            "commit",
            "--quiet",
            "-m",
            "Record verified versions",
        )

    clone = tmp_path / "clone"
    run_git(tmp_path, "clone", "--quiet", str(producer), str(clone))
    run_git(clone, "remote", "set-url", "origin", "https://example.com/team/repo.git")
    if case == "staged":
        (clone / pin).parent.mkdir(parents=True, exist_ok=True)
        (clone / pin).write_bytes(original)
        run_git(clone, "add", "--", pin)
    elif case == "malformed":
        (clone / pin).write_bytes(original)

    key = f"viper/machina/mantra/blobs/{members[0].sha256}"
    bucket = fake.value
    raw, metadata, generation = bucket.objects[key]
    if case == "stale":
        bucket.objects[key] = (raw, metadata, generation + 1)
    bucket.download_calls.clear()
    bucket.stream_download_calls.clear()
    fresh = GcsProvider(clone, "mantra-fixture", client=cast(Any, fake))
    reader = ViperCloud(clone, target.repository, provider=fresh)
    monkeypatch.setattr(ViperCloud, "for_target", classmethod(lambda *args: reader))
    consumer = ArtifactStore(clone, targets=(target,), allow_foreign_local=False)
    assert consumer.snapshot_files(source) == members
    expected = (copy,) if case == "committed" else ()
    assert consumer.registry.backings(source) == expected
    assert key not in bucket.download_calls
    assert not bucket.stream_download_calls
    assert not bucket.file_download_calls

    ref = resolve_snapshot_file_ref(source, members[0])
    if case == "committed":
        bucket.objects[key] = (b"changed", metadata, generation + 1)
        with pytest.raises(ViperCloudError, match="identity changed"):
            consumer.read(ref)
    else:
        assert consumer.read(ref) == raw
    assert bucket.file_download_calls == [key]


def test_rejects_existing_upload_with_spoofed_identity_metadata(
    tmp_path: Path,
) -> None:
    """Reject conflicting bytes before sealing the attempted publication."""
    client, fake = _client(tmp_path)
    raw = b"bounded blocks"
    identity = SnapshotFileRef(
        path="data/large.bin", sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw)
    )
    revision = manifest_revision((identity,))
    prefix = f"viper/machina/mantra/{revision}"
    key = f"viper/machina/mantra/blobs/{identity.sha256}"
    fake.value.next_generation += 1
    fake.value.objects[key] = (
        b"changed blocks",
        {"sha256": identity.sha256, "bytes": str(identity.bytes)},
        fake.value.next_generation,
    )

    with pytest.raises(ViperCloudError, match="different bytes"):
        client.publish_revision(
            destination=ViperCloudDestination(owner="machina", workspace="mantra"),
            revision=revision,
            sources={identity.path: raw},
            files=(identity,),
        )

    assert f"{prefix}/manifest.json" not in fake.value.objects
    assert key not in fake.value.download_calls
    assert fake.value.stream_download_calls == [key]


def test_streams_sealed_file_restore(tmp_path: Path) -> None:
    """Restore a sealed object without returning its complete byte payload."""
    client, _ = _client(tmp_path)
    destination = ViperCloudDestination(owner="machina", workspace="mantra")
    source = tmp_path / "large.bin"
    source.write_bytes(b"bounded blocks")
    snapshot, files = client.publish(destination, {"data/large.bin": source})
    reference = snapshot_location(snapshot, "data/large.bin")
    identity = files[0]

    restored = client.fetch_to_path(
        reference,
        identity,
        destination=tmp_path / "restored/large.bin",
    )

    assert restored.read_bytes() == b"bounded blocks"


def test_stream_restore_emits_source_and_destination_progress(
    tmp_path: Path,
) -> None:
    """Report streamed restore start and completion for one exact GCS object."""
    client, fake, events = _client_with_progress(tmp_path)
    destination = ViperCloudDestination(owner="machina", workspace="mantra")
    snapshot, files = client.publish(destination, {"data/large.bin": b"bounded"})
    assert isinstance(snapshot, GcsStageResultSnapshotRef)
    reference = snapshot_location(snapshot, "data/large.bin")
    identity = files[0]

    restored = client.fetch_to_path(
        reference,
        identity,
        destination=tmp_path / "restored/large.bin",
    )

    assert restored.read_bytes() == b"bounded"
    key = f"viper/machina/mantra/blobs/{identity.sha256}"
    assert fake.value.file_download_calls == [key]
    stream_events = [
        event
        for event in events
        if event.key == key
        and event.phase in {"stream_fetch_start", "stream_fetch_done"}
    ]
    assert [event.phase for event in stream_events] == [
        "stream_fetch_start",
        "stream_fetch_done",
    ]
    assert {event.path for event in stream_events} == {"data/large.bin"}
    assert {event.bytes for event in stream_events} == {len(b"bounded")}


@pytest.mark.parametrize("as_bytes", (False, True))
def test_large_restore_uses_sliced_ranges_and_verifies_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, as_bytes: bool
) -> None:
    """Exercise the real SDK range partitioner and verify the assembled file."""
    fake = _Client()
    events: list[GcsProgressEvent] = []
    client = GcsProvider(
        tmp_path,
        "mantra-fixture",
        client=cast(Any, fake),
        sliced_fetch_min_bytes=1,
        sliced_fetch_chunk_bytes=3,
        sliced_fetch_max_workers=2,
        range_fetch_read_timeout=7,
        progress=events.append,
    )
    destination = ViperCloudDestination(owner="machina", workspace="mantra")
    snapshot, (identity,) = client.publish(destination, {"data/large.bin": b"bounded"})
    assert isinstance(snapshot, GcsStageResultSnapshotRef)
    reference = snapshot_location(snapshot, identity.path)
    key = f"viper/machina/mantra/blobs/{identity.sha256}"
    ranges = _range_blob(client, fake, key, monkeypatch)
    if as_bytes:
        raw = client.fetch(reference)
    else:
        raw = client.fetch_to_path(
            reference, identity, tmp_path / "restored.bin"
        ).read_bytes()
    assert raw == b"bounded"
    assert sorted(ranges) == [(0, 2), (3, 5), (6, 6)]
    assert [
        event.phase for event in events if "stream_fetch_sliced_" in event.phase
    ] == ["stream_fetch_sliced_start", "stream_fetch_sliced_done"]


def test_large_restore_rejects_bad_sliced_bytes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reject a sliced restore whose final bytes differ from the manifest."""
    fake = _Client()
    client = GcsProvider(
        tmp_path,
        "mantra-fixture",
        prefix="viper",
        client=cast(Any, fake),
        sliced_fetch_min_bytes=1,
    )
    destination = ViperCloudDestination(owner="machina", workspace="mantra")
    snapshot, files = client.publish(destination, {"data/large.bin": b"bounded"})
    reference = snapshot_location(snapshot, "data/large.bin")
    identity = files[0]

    def corrupt_download(*, key: str, size: int, destination: Path) -> None:
        destination.write_bytes(b"changed")

    monkeypatch.setattr(client, "_download_sliced_to_path", corrupt_download)

    with pytest.raises(ViperCloudError, match="identity changed"):
        client.fetch_to_path(
            reference,
            identity,
            destination=tmp_path / "restored/large.bin",
        )


def test_rejects_changed_or_missing_cloud_object(tmp_path: Path) -> None:
    """Reject payload substitution and any file omitted by the sealed manifest."""
    client, fake = _client(tmp_path)
    destination = ViperCloudDestination(owner="machina", workspace="mantra")
    path = "data/example.bin"
    snapshot, (identity,) = client.publish(
        destination, {path: b"VIPER storage fixture\n"}
    )
    assert isinstance(snapshot, GcsStageResultSnapshotRef)
    revision = snapshot.revision
    location = snapshot_location(snapshot, path)
    key = f"viper/machina/mantra/blobs/{identity.sha256}"
    _, metadata, generation = fake.value.objects[key]
    fake.value.objects[key] = (b"changed", metadata, generation + 1)

    with pytest.raises(ViperCloudError, match="identity changed"):
        client.fetch(location)
    with pytest.raises(ViperCloudError, match="identity changed"):
        client.verify_file(
            location,
            identity,
        )
    with pytest.raises(ViperCloudError, match="no requested file"):
        client.fetch(
            StoredFile(
                snapshot=GcsStageResultSnapshotRef(
                    bucket="mantra-fixture",
                    prefix="viper",
                    owner="machina",
                    workspace="mantra",
                    revision=revision,
                ),
                path="missing.bin",
            )
        )


def test_missing_gcs_payload_uses_verified_discovery_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Recover through a sealed alternate after the original SDK returns 404."""
    provider, _ = _client(tmp_path)
    repository = GcsRepository(bucket="mantra-fixture")
    original_target = ViperCloudDestination(owner="machina", workspace="original")
    backup_target = ViperCloudDestination(owner="machina", workspace="backup")
    cloud = ViperCloud(tmp_path, repository, provider=provider)
    source, members = cloud.publish(original_target, {"weights.bin": b"weights"})
    backup, _ = cloud.publish(backup_target, {"weights.bin": b"weights"})
    assert isinstance(source, GcsStageResultSnapshotRef)
    assert isinstance(backup, GcsStageResultSnapshotRef)
    copy = SnapshotCopy(
        source=source,
        source_files=members,
        expected=RevisionManifest(
            owner=backup.owner,
            workspace=backup.workspace,
            revision=backup.revision,
            files=members,
        ),
        dependencies_sha256="0" * 64,
        previous_head=None,
        published=backup,
    )
    register_copy(cloud, original_target, copy)
    target = PublicationTarget(repository=repository, destination=original_target)
    monkeypatch.setattr(ViperCloud, "for_target", classmethod(lambda *args: cloud))
    download = _Blob.download_to_filename
    missing = provider._file_key(source.owner, source.workspace, members[0].sha256)

    def disappear(self, *args, **kwargs):
        """Raise the actual SDK exception at the payload transfer boundary."""
        if self.name == missing:
            raise NotFound("object missing")
        return download(self, *args, **kwargs)

    monkeypatch.setattr(_Blob, "download_to_filename", disappear)
    store = ArtifactStore(tmp_path, targets=(target,))
    reference = resolve_snapshot_file_ref(source, members[0])
    assert store.read(reference) == b"weights"
    assert store.registry.file_backings(reference) == (
        resolve_snapshot_file_ref(backup, members[0]),
    )
    other, _ = cloud.publish(original_target, {"other.bin": b"other"})
    invented = resolve_snapshot_file_ref(other, members[0])
    with pytest.raises(VerificationError, match="snapshot inventory"):
        store.read(invented)


def test_discovery_is_immutable_and_workspace_scoped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Read independently published metadata without replacing another writer."""
    first, fake = _client(tmp_path)
    second = GcsProvider(tmp_path, "mantra-fixture", client=cast(Any, fake))
    destination = ViperCloudDestination(owner="machina", workspace="mantra")
    other = ViperCloudDestination(owner="machina", workspace="other")
    a = "snapshots/source/copies/a.json"
    b = "snapshots/source/copies/b.json"
    assert first.read_discovery(destination, a) is None
    assert list(first.iter_discovery(destination, "snapshots")) == []
    first.write_discovery(destination, a, b"a")
    second.write_discovery(destination, b, b"b")
    second.write_discovery(destination, a, b"a")
    assert second.read_discovery(destination, a) == b"a"
    with pytest.raises(ViperCloudError, match="different bytes"):
        second.write_discovery(destination, a, b"changed")
    assert first.read_discovery(destination, a) == b"a"
    assert list(second.iter_discovery(destination, "snapshots/source")) == [a, b]
    assert second.read_discovery(other, a) is None
    with pytest.raises(ValueError):
        first.write_discovery(destination, "../manifest.json", b"escape")

    def denied(*args: Any, **kwargs: Any) -> bytes:
        """Represent a permission failure instead of an absent object."""
        raise Forbidden("access denied")

    monkeypatch.setattr(_Blob, "download_as_bytes", denied)
    with pytest.raises(Forbidden):
        second.read_discovery(destination, a)


def test_revision_manifest_is_separate_from_named_payload(tmp_path: Path) -> None:
    """Keep manifest.json available as a scientific payload name."""
    provider, fake = _client(tmp_path)
    destination = ViperCloudDestination(owner="machina", workspace="mantra")
    snapshot, files = provider.publish(destination, {"manifest.json": b"payload"})
    assert isinstance(snapshot, GcsStageResultSnapshotRef)
    root = f"viper/machina/mantra/{snapshot.revision}"
    assert set(fake.value.objects) == {
        f"{root}/manifest.json",
        f"viper/machina/mantra/blobs/{files[0].sha256}",
    }
    assert provider.list_files(snapshot) == files
    assert provider.fetch(snapshot_location(snapshot, "manifest.json")) == b"payload"


@pytest.mark.parametrize("stored", [b"same", b"else"])
def test_recheck_existing_discovery_bytes_without_metadata(
    tmp_path: Path, stored: bytes
) -> None:
    """An exact generation can be recovered after metadata loss, never overwritten."""
    client, fake = _client(tmp_path)
    target = ViperCloudDestination(owner="test", workspace="data")
    key = "viper/test/data/discovery/result.json"
    fake.value.objects[key] = (stored, {}, 17)
    if stored == b"same":
        client.write_discovery(target, "result.json", b"same")
    else:
        with pytest.raises(ViperCloudError, match="different bytes"):
            client.write_discovery(target, "result.json", b"same")
    assert fake.value.stream_download_calls == [key]
    assert fake.value.objects[key] == (stored, {}, 17)


def test_shared_payloads_across_aliases_and_revisions(tmp_path: Path) -> None:
    """Preserve logical paths and revisions while sending only missing bytes."""
    client, fake = _client(tmp_path)
    dest = ViperCloudDestination(owner="machina", workspace="mantra")
    first, members = client.publish(dest, {"a": b"same", "b": b"same"})
    bucket = fake.value
    key = f"viper/machina/mantra/blobs/{members[0].sha256}"
    assert bucket.upload_attempts.count(key) == bucket.reload_calls.count(key) == 1
    assert bucket.stream_download_calls == [key]
    bucket.upload_attempts.clear()
    bucket.reload_calls.clear()
    bucket.stream_download_calls.clear()
    other = GcsProvider(tmp_path, "mantra-fixture", client=cast(Any, fake))
    second, changed = other.publish(dest, {"a": b"same", "c": b"same", "d": b"new"})
    assert first != second
    assert [m.path for m in other.read_manifest(first).files] == ["a", "b"]
    assert [m.path for m in other.read_manifest(second).files] == ["a", "c", "d"]
    new = f"viper/machina/mantra/blobs/{changed[-1].sha256}"
    assert bucket.reload_calls.count(key) == 1
    assert bucket.stream_download_calls == [new]
    assert [k for k in bucket.upload_attempts if "/blobs/" in k] == [new]
    assert other.fetch(snapshot_location(first, "b")) == b"same"
    assert other.fetch(snapshot_location(second, "c")) == b"same"
    del bucket.objects[key]
    other.publish(dest, {"a": b"same"})
    assert bucket.upload_attempts.count(key) == 1
    assert bucket.stream_download_calls.count(key) == 1


def test_cross_process_generation_reuse(tmp_path: Path) -> None:
    """A new Python interpreter reuses only the same verified object version."""
    client, fake = _client(tmp_path)
    dest = ViperCloudDestination(owner="machina", workspace="mantra")
    _, (member,) = client.publish(dest, {"a": b"shared"})
    key = f"viper/machina/mantra/blobs/{member.sha256}"
    generation = fake.value.objects[key][2]
    script = """
import sys
from pathlib import Path
from tests.test_gcs_storage import _client
from viper.gcs import GcsProvider

root, key, digest, version = sys.argv[1:]
client, fake = _client(Path(root))
bucket = fake.value
bucket.objects[key] = (b"shared", {}, int(version))
assert client._matches(key, sha256=digest, size=6)
assert not bucket.stream_download_calls
foreign = GcsProvider(Path(root), "other-bucket", client=fake)
assert foreign._matches(key, sha256=digest, size=6)
assert bucket.stream_download_calls == [key]
bucket.objects[key] = (b"forged", {"sha256": digest}, int(version) + 1)
assert not client._matches(key, sha256=digest, size=6)
assert bucket.stream_download_calls == [key, key]
"""
    _subprocess.run(
        [sys.executable, "-c", script, tmp_path, key, member.sha256, str(generation)],
        cwd=Path(__file__).resolve().parents[1],
        check=True,
        timeout=30,
    )


def test_corrupt_generation_record_requires_readback(tmp_path: Path) -> None:
    """Truncated local evidence cannot authorize payload reuse."""
    client, fake = _client(tmp_path)
    dest = ViperCloudDestination(owner="machina", workspace="mantra")
    _, (member,) = client.publish(dest, {"a": b"shared"})
    key = f"viper/machina/mantra/blobs/{member.sha256}"
    (record,) = (Path.home() / ".viper-gcs-v1").iterdir()
    record.write_bytes(b"truncated")
    fresh = GcsProvider(tmp_path, "mantra-fixture", client=cast(Any, fake))
    fresh.publish(dest, {"b": b"shared"})
    assert fake.value.stream_download_calls == [key, key]


def test_alias_substitution_cannot_seal(tmp_path: Path) -> None:
    """Check each source independently of the representative for its digest."""
    client, fake = _client(tmp_path)
    dest = ViperCloudDestination(owner="machina", workspace="mantra")
    _, (member,) = client.publish(dest, {"a": b"shared"})
    members = (member, member.model_copy(update={"path": "b"}))
    before = dict(fake.value.objects)
    with pytest.raises(ViperCloudError, match="source identity changed"):
        client.publish_revision(
            destination=dest,
            revision=manifest_revision(members),
            files=members,
            sources={"a": b"shared", "b": b"forged"},
        )
    assert fake.value.objects == before


@pytest.mark.parametrize("replace", [False, True])
def test_upload_mutation_cannot_seal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, replace: bool
) -> None:
    """Refuse a new payload changed between the source check and transfer."""
    client, fake = _client(tmp_path)
    dest = ViperCloudDestination(owner="machina", workspace="mantra")
    upload = _Blob.upload_from_string

    def corrupt(self, raw, **kwargs):
        return upload(self, b"forged" if "/blobs/" in self.name else raw, **kwargs)

    if replace:
        delete = _Blob.delete

        def race(self, **kwargs):
            _, metadata, generation = self.bucket.objects[self.name]
            self.bucket.objects[self.name] = (b"shared", metadata, generation + 1)
            return delete(self, **kwargs)

        monkeypatch.setattr(_Blob, "delete", race)
    monkeypatch.setattr(_Blob, "upload_from_string", corrupt)
    with pytest.raises(ViperCloudError, match="publication failed"):
        client.publish(dest, {"a": b"shared"}, attempts=1)
    assert not any(key.endswith("/manifest.json") for key in fake.value.objects)
    assert not list((Path.home() / ".viper-gcs-v1").glob("*"))
    assert [entry[0] for entry in fake.value.objects.values()] == (
        [b"shared"] if replace else []
    )
    monkeypatch.setattr(_Blob, "upload_from_string", upload)
    snapshot, _ = client.publish(dest, {"renamed": b"shared"}, attempts=1)
    assert client.fetch(snapshot_location(snapshot, "renamed")) == b"shared"


@pytest.mark.parametrize("winner", [b"shared", b"forged"])
def test_concurrent_creator_must_match(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, winner: bytes
) -> None:
    """A competing create after the metadata probe cannot bypass verification."""
    client, fake = _client(tmp_path)
    dest = ViperCloudDestination(owner="machina", workspace="mantra")
    create = _Blob.upload_from_string

    def race(self, raw, **kwargs):
        if "/blobs/" in self.name:
            create(self, winner, **kwargs)
        return create(self, raw, **kwargs)

    monkeypatch.setattr(_Blob, "upload_from_string", race)
    if winner == b"shared":
        snapshot, _ = client.publish(dest, {"a": b"shared"}, attempts=1)
        assert client.fetch(snapshot_location(snapshot, "a")) == winner
    else:
        with pytest.raises(ViperCloudError, match="publication failed"):
            client.publish(dest, {"a": b"shared"}, attempts=1)
        assert not any(k.endswith("/manifest.json") for k in fake.value.objects)
    assert len(fake.value.stream_download_calls) == 1


def test_resume_requires_live_payload(tmp_path: Path) -> None:
    """A saved seal alone cannot authorize success or replace missing bytes."""
    provider, fake = _client(tmp_path)
    cloud = ViperCloud(
        tmp_path, GcsRepository(bucket="mantra-fixture"), provider=provider
    )
    dest = ViperCloudDestination(owner="machina", workspace="mantra")
    store = ArtifactStore(tmp_path)
    sources = {"weights.bin": b"weights"}
    source = store.snapshot(sources)
    inventory = SnapshotInventory(
        source=source, source_files=store.snapshot_files(source)
    )
    path = tmp_path / "journal.json"
    with PublicationJournal(path, "a" * 64, cloud, dest) as journal:
        copy = journal.publish(inventory, {**sources})
    key = next(k for k in fake.value.objects if "/blobs/" in k)
    generation = fake.value.objects.pop(key)[2]
    with PublicationJournal(path, "a" * 64, cloud, dest) as journal:
        with pytest.raises(ViperCloudError, match="payload is missing"):
            journal.publish(inventory, {})
        assert journal.publish(inventory, {**sources}) == copy
    raw, metadata, new = fake.value.objects[key]
    assert raw == b"weights" and new != generation
    fake.value.objects[key] = (b"changed", metadata, new + 1)
    with PublicationJournal(path, "a" * 64, cloud, dest) as journal:
        with pytest.raises(ViperCloudError, match="identity changed"):
            journal.publish(inventory, {**sources})
    assert fake.value.objects[key][0] == b"changed"


@pytest.mark.parametrize("new_operation", [False, True])
def test_worker_rechecks_saved_gcs_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, new_operation: bool
) -> None:
    """Repair a missing member on reuse of either a job proof or registry entry."""
    provider, fake = _client(tmp_path)
    target = PublicationTarget(
        repository=GcsRepository(bucket="mantra-fixture"),
        destination=ViperCloudDestination(owner="machina", workspace="mantra"),
    )
    cloud = ViperCloud(tmp_path, target.repository, provider=provider)
    monkeypatch.setattr(_offload, "start_publication_worker", lambda *a, **kw: None)
    monkeypatch.setattr(ViperCloud, "for_target", classmethod(lambda *args: cloud))
    record = _snapshot(tmp_path, "weights.bin", b"weights")

    def admit() -> Path:
        with _offload.session_scope(tmp_path, targets=(target,)) as session:
            session.admit(record.inventory, locations=record.locations)
            return session.operation_path

    path = admit()
    copy = _publish_snapshot(
        path, _offload.load_operation(path), record.inventory, target
    )
    key = next(k for k in fake.value.objects if "/blobs/" in k)
    del fake.value.objects[key]
    if new_operation:
        path = admit()
    assert (
        _publish_snapshot(path, _offload.load_operation(path), record.inventory, target)
        == copy
    )
    assert fake.value.objects[key][0] == b"weights"

    # A crash after the job completed can leave only finalization pending.
    operation = _offload.load_operation(path)
    _publish_job(path, operation, next(iter(operation.jobs)))
    assert _offload.completed_copies(path, operation) == (copy,)
    del fake.value.objects[key]
    result = _finalize(path, operation, [])
    assert result is not None and not result.published
    assert result.error and "payload is missing" in result.error

    # A retry must repair the missing object even though the job is complete.
    retry = result.model_copy(update={"ready_at": 0.0})
    _offload.save_operation(path, retry)
    repaired = _finalize(path, retry, [])
    assert repaired is not None and repaired.published
    assert fake.value.objects[key][0] == b"weights"


def test_import_gcs_copies_share_one_generation_verified_transfer(
    tmp_path, monkeypatch
):
    """Concurrent snapshot imports share one generation-verified payload."""
    producer = tmp_path / "producer"
    producer.mkdir()
    reader = tmp_path / "reader"
    reader.mkdir()
    provider, fake = _client(producer)
    target = PublicationTarget(
        repository=GcsRepository(bucket="mantra-fixture"),
        destination=ViperCloudDestination(owner="machina", workspace="mantra"),
    )
    store = ArtifactStore(producer)
    cloud = ViperCloud(producer, target.repository, provider=provider)
    copies = []
    for name in ("first", "second", "third"):
        files = {name: b"shared"}
        source = store.snapshot(files)
        published, members = cloud.publish(target.destination, files)
        copies.append(
            SnapshotCopy(
                source=source,
                source_files=members,
                expected=provider.read_manifest(published),
                dependencies_sha256="0" * 64,
                previous_head=None,
                published=published,
            )
        )
    # A fresh worker has none of the publisher's generation receipts.
    home = tmp_path / "fresh-home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    fake.value.file_download_calls.clear()
    fake.value.stream_download_calls.clear()

    def service(cls, root, selected):
        return ViperCloud(
            root,
            selected.repository,
            provider=GcsProvider(root, "mantra-fixture", client=cast(Any, fake)),
        )

    monkeypatch.setattr(ViperCloud, "for_target", classmethod(service))
    fresh = ArtifactStore(reader, targets=(target,))
    with fresh.transaction(write=True):
        pass

    def fetch(copy):
        import_publication_copies((copy,), root=reader, targets=(target,), hydrate=True)

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(fetch, copies[:2]))
    member = copies[0].source_files[0]
    key = f"viper/machina/mantra/blobs/{member.sha256}"
    assert fake.value.file_download_calls == [key]
    assert fake.value.stream_download_calls == []
    for copy in copies[:2]:
        assert fresh.registry.backings(copy.source) == (copy,)
        assert (
            fresh.read(resolve_snapshot_file_ref(copy.source, copy.source_files[0]))
            == b"shared"
        )
    # Replacing the remote generation invalidates the receipt even if local
    # bytes are still valid. Spoofed custom metadata cannot authenticate it.
    raw, metadata, generation = fake.value.objects[key]
    fake.value.objects[key] = (b"forged", metadata, generation + 1)
    with pytest.raises(ViperCloudError, match="identity changed"):
        fetch(copies[2])
    assert fake.value.file_download_calls == [key]
    assert fake.value.stream_download_calls == [key]
    assert fresh.registry.backings(copies[2].source) == ()


def test_gcs_worker_reuses_one_client_per_operation_and_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep credentials separate and recheck each target at finalization."""
    targets = tuple(
        PublicationTarget(
            repository=GcsRepository(bucket="mantra-fixture"),
            destination=ViperCloudDestination(owner="machina", workspace="mantra"),
            google_project_id="test-project",
            gcp_service_account=f"{name}@example.org",
        )
        for name in ("first", "second")
    )
    calls: list[PublicationTarget] = []
    provider, _ = _client(tmp_path)

    def create(root: Path, target: PublicationTarget) -> ViperCloud:
        calls.append(target)
        return ViperCloud(root, target.repository, provider=provider)

    monkeypatch.setattr(ViperCloud, "for_target", staticmethod(create))
    monkeypatch.setattr(_offload, "start_publication_worker", lambda *a, **kw: None)
    for prefix in ("a", "b"):
        with _offload.session_scope(tmp_path, targets=targets) as session:
            for i in range(2):
                data = f"{prefix}{i}".encode()
                record = _snapshot(tmp_path, f"{prefix}{i}.bin", data)
                session.admit(record.inventory, locations=record.locations)
        drain_once(tmp_path)
        status = _offload.read_publication_status(session.operation_path)
        assert status.status == "complete"
        assert calls == [*targets, *targets]
        calls.clear()


@pytest.mark.parametrize("capacity", [1, 2, 8])
def test_verification_preserves_versions_and_limits_concurrency(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capacity: int
) -> None:
    """Exercise aliases, ordered version coverage and a failed member."""
    provider, fake = _client(tmp_path)
    repository = GcsRepository(bucket="mantra-fixture")
    cloud = ViperCloud(tmp_path, repository, provider=provider)
    destination = ViperCloudDestination(owner="machina", workspace="mantra")
    data = {f"{i}.bin": bytes([i // 2]) for i in range(8)}
    snapshot, members = cloud.publish(destination, data)
    assert isinstance(snapshot, GcsStageResultSnapshotRef)
    copy = SnapshotCopy(
        source=ArtifactStore(tmp_path).snapshot(data),
        source_files=members,
        expected=provider.read_manifest(snapshot),
        dependencies_sha256="0" * 64,
        previous_head=None,
        published=snapshot,
    )
    provider.max_workers = 1
    _, expected = cloud.verify_copy_with_versions(copy)
    assert expected is not None
    provider.max_workers = capacity
    verify = cloud.verify_file
    barrier = Barrier(min(capacity, 4), timeout=10)
    threads: set[int] = set()

    def check(reference: ResolvedFileRef) -> str | None:
        threads.add(get_ident())
        barrier.wait()
        return verify(reference)

    with monkeypatch.context() as scoped:
        scoped.setattr(cloud, "verify_file", check)
        _, versions = cloud.verify_copy_with_versions(copy)
    assert len(threads) == min(capacity, 4)
    assert versions is not None
    assert list(versions.items()) == list(expected.items())
    del fake.value.objects[f"viper/machina/mantra/blobs/{members[-1].sha256}"]
    with pytest.raises(ViperCloudError, match="missing"):
        cloud.verify_copy_with_versions(copy)


def test_delete_requires_the_sealed_member_and_exact_generation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reject foreign coordinates and stale generations. Replay a lost response."""
    monkeypatch.setenv("VIPER_STAGING_BUCKET", "mantra-fixture")
    provider, fake = _client(tmp_path)
    destination = ViperCloudDestination(owner="owner", workspace="models")
    snapshot, (member,) = provider.publish(destination, {"payload": b"first"})
    assert isinstance(snapshot, GcsStageResultSnapshotRef)
    location = snapshot_location(snapshot, member.path)
    generation = provider.verify_file(location, member)
    before = dict(fake.value.objects)
    for invalid in ("", "0", "01", "-1", "1.0", "1\n"):
        with pytest.raises(ValueError, match="generation"):
            provider.delete(location, invalid)
    for update in ({"bucket": "other"}, {"prefix": "elsewhere"}):
        foreign = snapshot.model_copy(update=update)
        with pytest.raises(ViperCloudError, match="another repository"):
            provider.delete(snapshot_location(foreign, member.path), generation)
    with pytest.raises(ViperCloudError, match="no requested file"):
        provider.delete(snapshot_location(snapshot, "sibling"), generation)
    with pytest.raises(ViperCloudError, match="generation changed"):
        provider.delete(location, str(int(generation) + 1))
    assert fake.value.objects == before
    provider.delete(location, generation)
    provider.delete(location, generation)
    del before[f"viper/owner/models/blobs/{member.sha256}"]
    assert fake.value.objects == before


def test_staging_does_not_claim_preexisting_payloads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reusing verified bytes cannot turn an external blob into owned staging."""
    monkeypatch.delenv("VIPER_STAGING_BUCKET", raising=False)
    provider, fake = _client(tmp_path)
    destination = ViperCloudDestination(owner="owner", workspace="models")
    snapshot, (member,) = provider.publish(destination, {"payload": b"first"})
    assert isinstance(snapshot, GcsStageResultSnapshotRef)
    location = snapshot_location(snapshot, member.path)
    generation = provider.verify_file(location, member)
    with pytest.raises(ViperCloudError, match="not authorized"):
        provider.delete(location, generation)
    monkeypatch.setenv("VIPER_STAGING_BUCKET", "mantra-fixture")
    provider.publish(destination, {"payload": b"first"})
    with pytest.raises(ViperCloudError, match="not owned"):
        provider.delete(location, generation)
    assert provider.file_version(location) == generation
    assert all(
        "viper-staging" not in meta for _, meta, _ in fake.value.objects.values()
    )


@pytest.mark.parametrize("change", ["generation", "ownership"])
def test_staging_replacement_between_check_and_delete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    """Use the server precondition even after confirming ownership and generation."""
    monkeypatch.setenv("VIPER_STAGING_BUCKET", "mantra-fixture")
    provider, fake = _client(tmp_path)
    destination = ViperCloudDestination(owner="owner", workspace="models")
    snapshot, (member,) = provider.publish(destination, {"payload": b"first"})
    assert isinstance(snapshot, GcsStageResultSnapshotRef)
    location = snapshot_location(snapshot, member.path)
    generation = provider.verify_file(location, member)
    original = _Blob.delete

    def replace(blob: _Blob, **kwargs: Any) -> None:
        raw, metadata, current = fake.value.objects[blob.name]
        if change == "ownership":
            metadata.pop("viper-staging")
            fake.value.metagenerations[blob.name] = 2
        else:
            fake.value.objects[blob.name] = raw, metadata, current + 1
        original(blob, **kwargs)

    monkeypatch.setattr(_Blob, "delete", replace)
    with pytest.raises(ViperCloudError, match="generation changed"):
        provider.delete(location, generation)
    assert provider.file_version(location) == str(
        int(generation) + (change == "generation")
    )
