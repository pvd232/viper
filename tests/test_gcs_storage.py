"""Verify the production GCS adapter without contacting Google Cloud."""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from threading import Lock
from typing import Any, cast
from unittest.mock import patch

import pytest
from google.api_core.exceptions import Forbidden, NotFound, PreconditionFailed
from requests import RequestException

from viper._cloud import (
    GcsRepository,
    RevisionManifest,
    SnapshotCopy,
    ViperCloudError,
    manifest_revision,
)
from viper._discovery import register_copy
from viper.cloud import PublicationTarget, ViperCloud
from viper.evidence import VerificationError
from viper.gcs import (
    GCS_OPERATION_TIMEOUT_SECONDS,
    GcsProgressEvent,
    GcsProvider,
    probe_gcs_storage,
)
from viper.references import (
    GcsFileRef,
    GcsStageResultSnapshotRef,
    SnapshotFileRef,
    resolve_snapshot_file_ref,
)
from viper.storage import ArtifactStore, ViperCloudDestination


class _Blob:
    """Model the GCS blob operations used by the production adapter."""

    def __init__(self, bucket: _Bucket, name: str) -> None:
        """Bind one object name to the shared fake bucket."""
        self.bucket = bucket
        self.name = name
        self.metadata: dict[str, str] | None = None
        self.generation: int | None = None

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
        if self.name in self.bucket.objects:
            raise PreconditionFailed("object exists")
        self.bucket.next_generation += 1
        self.generation = self.bucket.next_generation
        self.bucket.objects[self.name] = (
            raw,
            dict(self.metadata or {}),
            self.generation,
        )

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
        checksum: str,
        timeout: float,
    ) -> None:
        """Model a streamed object download to one local file."""
        assert checksum == "crc32c"
        assert timeout == GCS_OPERATION_TIMEOUT_SECONDS
        self.bucket.file_download_calls.append(self.name)
        with Path(filename).open("wb") as stream:
            stream.write(self.bucket.objects[self.name][0])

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
        assert timeout == GCS_OPERATION_TIMEOUT_SECONDS
        raw, metadata, generation = self.bucket.objects[self.name]
        assert raw is not None
        self.metadata = dict(metadata)
        self.generation = generation


class _Bucket:
    """Hold immutable objects and model one server-side copy."""

    def __init__(self) -> None:
        """Start with no cloud objects."""
        self.objects: dict[str, tuple[bytes, dict[str, str], int]] = {}
        self.next_generation = 0
        self.copy_calls: list[tuple[str, str]] = []
        self.download_calls: list[str] = []
        self.file_download_calls: list[str] = []
        self.stream_download_calls: list[str] = []

    def blob(self, name: str) -> _Blob:
        """Return a handle for one object name."""
        return _Blob(self, name)

    def copy_blob(
        self,
        source: _Blob,
        destination_bucket: _Bucket,
        *,
        new_name: str,
        if_generation_match: int,
        if_source_generation_match: int | None,
        timeout: float,
    ) -> _Blob:
        """Copy the selected source generation into one absent destination."""
        assert destination_bucket is self
        assert if_generation_match == 0
        assert timeout == GCS_OPERATION_TIMEOUT_SECONDS
        if new_name in self.objects:
            raise PreconditionFailed("object exists")
        raw, metadata, generation = self.objects[source.name]
        assert generation == if_source_generation_match
        self.next_generation += 1
        self.objects[new_name] = (raw, dict(metadata), self.next_generation)
        self.copy_calls.append((source.name, new_name))
        return self.blob(new_name)


class _Client:
    """Return one fake bucket through the Google client boundary."""

    def __init__(self) -> None:
        """Create the shared bucket."""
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


class _RangeResponse:
    """Model one successful authorized range response."""

    def __init__(self, raw: bytes) -> None:
        """Store the bytes returned by iter_content."""
        self.status_code = 206
        self.raw = raw

    def iter_content(self, *, chunk_size: int) -> list[bytes]:
        """Return the response bytes as one chunk."""
        assert chunk_size == 1024 * 1024
        return [self.raw]

    def close(self) -> None:
        """Release the response stream."""


class _FlakyRangeSession:
    """Fail the first range request and succeed on retry."""

    def __init__(self, raw: bytes) -> None:
        """Record the payload returned after one transient failure."""
        self.raw = raw
        self.calls = 0
        self.timeouts: list[object] = []

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str],
        stream: bool,
        timeout: object,
    ) -> _RangeResponse:
        """Model the authorized requests session used by the range downloader."""
        assert method == "GET"
        assert "alt=media" in url
        assert headers == {"Range": f"bytes=0-{len(self.raw) - 1}"}
        assert stream is True
        self.calls += 1
        self.timeouts.append(timeout)
        if self.calls == 1:
            raise RequestException("transient range stall")
        return _RangeResponse(self.raw)


class _ConcurrentRangeSession:
    """Record the maximum number of simultaneous range requests."""

    def __init__(self, raw: bytes) -> None:
        """Store the payload and initialize the concurrency counters."""
        self.raw = raw
        self.active = 0
        self.max_active = 0
        self.lock = Lock()

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str],
        stream: bool,
        timeout: object,
    ) -> _RangeResponse:
        """Return one requested byte range while counting active requests."""
        assert method == "GET"
        assert "alt=media" in url
        assert headers["Range"].startswith("bytes=")
        assert stream is True
        del timeout
        with self.lock:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        try:
            time.sleep(0.01)
            start_text, stop_text = headers["Range"].removeprefix("bytes=").split("-")
            start = int(start_text)
            stop = int(stop_text) + 1
            return _RangeResponse(self.raw[start:stop])
        finally:
            with self.lock:
                self.active -= 1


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
    """Seal a probe, restore identical bytes, and retain its durable reference."""
    client, fake = _client(tmp_path)
    destination = ViperCloudDestination(owner="machina", workspace="mantra")
    receipt_path = tmp_path / ".viper" / "probes" / "gcs.json"

    receipt = probe_gcs_storage(
        tmp_path,
        destination,
        client,
        receipt_path,
    )

    assert fake.selected_bucket == "mantra-fixture"
    assert receipt.passed is True
    assert receipt.sha256 == receipt.restored_sha256
    assert json.loads(receipt_path.read_text()) == receipt.model_dump(mode="json")
    revision = receipt.artifact_uri.split("@", 1)[1].split("/", 1)[0]
    file_key = f"viper/machina/mantra/{revision}/files/.viper/probes/gcs-storage.bin"
    assert file_key in fake.value.objects
    assert f"viper/machina/mantra/{revision}/manifest.json" in fake.value.objects
    assert fake.value.objects[file_key][0] == b"VIPER GCS storage probe\n"
    location = GcsFileRef(
        bucket="mantra-fixture",
        prefix="viper",
        owner="machina",
        workspace="mantra",
        revision=revision,
        path=".viper/probes/gcs-storage.bin",
    )
    client.verify_file(
        location,
        SnapshotFileRef(
            path=location.path,
            sha256=receipt.sha256,
            bytes=len(b"VIPER GCS storage probe\n"),
        ),
    )

    repeated = probe_gcs_storage(
        tmp_path,
        destination,
        client,
        receipt_path,
    )
    assert repeated == receipt


def test_streams_file_backed_publication(tmp_path: Path) -> None:
    """Upload a root-confined path without calling its ``read_bytes`` method."""
    client, fake = _client(tmp_path)
    source = tmp_path / "large.bin"
    source.write_bytes(b"bounded blocks")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()

    with patch.object(
        Path,
        "read_bytes",
        side_effect=AssertionError("loaded whole file"),
    ):
        client.upload(
            owner="machina",
            workspace="mantra",
            revision="b" * 64,
            path="data/large.bin",
            source=source,
            sha256=digest,
            bytes=source.stat().st_size,
        )

    key = f"viper/machina/mantra/{'b' * 64}/files/data/large.bin"
    assert fake.value.objects[key][0] == b"bounded blocks"


def test_idempotent_upload_verifies_existing_payload_by_streaming(
    tmp_path: Path,
) -> None:
    """Accept an existing upload only after streaming its immutable bytes."""
    client, fake = _client(tmp_path)
    raw = b"bounded blocks"
    digest = hashlib.sha256(raw).hexdigest()
    key = f"viper/machina/mantra/{'b' * 64}/files/data/large.bin"

    client.upload(
        owner="machina",
        workspace="mantra",
        revision="b" * 64,
        path="data/large.bin",
        source=raw,
        sha256=digest,
        bytes=len(raw),
    )
    client.upload(
        owner="machina",
        workspace="mantra",
        revision="b" * 64,
        path="data/large.bin",
        source=raw,
        sha256=digest,
        bytes=len(raw),
    )

    assert key not in fake.value.download_calls
    assert fake.value.stream_download_calls == [key]


def test_rejects_existing_upload_with_spoofed_identity_metadata(
    tmp_path: Path,
) -> None:
    """Reject an upload collision when metadata matches but bytes differ."""
    client, fake = _client(tmp_path)
    raw = b"bounded blocks"
    digest = hashlib.sha256(raw).hexdigest()
    key = f"viper/machina/mantra/{'b' * 64}/files/data/large.bin"
    fake.value.next_generation += 1
    fake.value.objects[key] = (
        b"changed blocks",
        {"sha256": digest, "bytes": str(len(raw))},
        fake.value.next_generation,
    )

    with pytest.raises(ViperCloudError, match="different bytes"):
        client.upload(
            owner="machina",
            workspace="mantra",
            revision="b" * 64,
            path="data/large.bin",
            source=raw,
            sha256=digest,
            bytes=len(raw),
        )

    assert key not in fake.value.download_calls
    assert fake.value.stream_download_calls == [key]


def test_idempotent_upload_emits_reuse_progress(tmp_path: Path) -> None:
    """Report metadata-backed upload reuse with the exact object path."""
    client, fake, events = _client_with_progress(tmp_path)
    raw = b"bounded blocks"
    digest = hashlib.sha256(raw).hexdigest()
    path = "data/large.bin"
    revision = "b" * 64
    key = f"viper/machina/mantra/{revision}/files/{path}"

    client.upload(
        owner="machina",
        workspace="mantra",
        revision=revision,
        path=path,
        source=raw,
        sha256=digest,
        bytes=len(raw),
    )
    client.upload(
        owner="machina",
        workspace="mantra",
        revision=revision,
        path=path,
        source=raw,
        sha256=digest,
        bytes=len(raw),
    )

    assert key not in fake.value.download_calls
    assert fake.value.stream_download_calls == [key]
    assert events[-1] == GcsProgressEvent(
        phase="upload_reuse",
        bucket="mantra-fixture",
        key=key,
        owner="machina",
        workspace="mantra",
        revision=revision,
        path=path,
        bytes=len(raw),
    )


def test_streams_sealed_file_restore(tmp_path: Path) -> None:
    """Restore a sealed object without returning its complete byte payload."""
    client, _ = _client(tmp_path)
    destination = ViperCloudDestination(owner="machina", workspace="mantra")
    source = tmp_path / "large.bin"
    source.write_bytes(b"bounded blocks")
    snapshot, files = client.publish(destination, {"data/large.bin": source})
    reference = client.file_ref(snapshot, "data/large.bin")
    identity = files[0]

    restored = client.fetch_to_path(
        reference,
        identity,
        destination=tmp_path / "restored/large.bin",
    )

    assert restored.read_bytes() == b"bounded blocks"


def test_reuses_loaded_manifest_for_repeated_snapshot_reads(tmp_path: Path) -> None:
    """Use cached manifests while restoring several files from one snapshot."""
    client, fake, events = _client_with_progress(tmp_path)
    destination = ViperCloudDestination(owner="machina", workspace="mantra")
    snapshot, identities = client.publish(
        destination,
        {
            "runs/source/a.bin": b"alpha",
            "runs/source/b.bin": b"beta",
        },
    )
    assert isinstance(snapshot, GcsStageResultSnapshotRef)

    first = client.file_ref(snapshot, "runs/source/a.bin")
    second = client.file_ref(snapshot, "runs/source/b.bin")
    assert client.fetch(first) == b"alpha"
    client.verify_file(second, identities[1])
    assert client.list_files(snapshot) == identities

    manifest_key = f"viper/machina/mantra/{snapshot.revision}/manifest.json"
    assert fake.value.download_calls.count(manifest_key) == 0
    manifest_events = [event.phase for event in events if event.key == manifest_key]
    assert manifest_events.count("seal_done") == 1
    assert manifest_events.count("manifest_cache_hit") == 3
    fetch_events = [
        event
        for event in events
        if event.path == "runs/source/a.bin"
        and event.phase in {"fetch_start", "fetch_done"}
    ]
    assert [event.phase for event in fetch_events] == ["fetch_start", "fetch_done"]
    assert {event.bytes for event in fetch_events} == {len(b"alpha")}


def test_fetch_streams_payload_through_temporary_file(tmp_path: Path) -> None:
    """Restore byte-returning payloads through bounded authorized range reads."""
    fake = _Client()
    fake._http = _FlakyRangeSession(b"alpha")  # type: ignore[attr-defined]
    client = GcsProvider(
        tmp_path,
        "mantra-fixture",
        prefix="viper",
        client=cast(Any, fake),
        sliced_fetch_min_bytes=1,
        range_fetch_read_timeout=7,
    )
    destination = ViperCloudDestination(owner="machina", workspace="mantra")
    snapshot, _ = client.publish(destination, {"runs/source/a.bin": b"alpha"})
    assert isinstance(snapshot, GcsStageResultSnapshotRef)
    reference = client.file_ref(snapshot, "runs/source/a.bin")
    key = f"viper/machina/mantra/{snapshot.revision}/files/runs/source/a.bin"
    fake.value.download_calls.clear()
    fake.value.file_download_calls.clear()

    assert client.fetch(reference) == b"alpha"

    assert key not in fake.value.download_calls
    assert key not in fake.value.file_download_calls
    assert fake._http.calls == 2  # type: ignore[attr-defined]
    assert fake._http.timeouts == [  # type: ignore[attr-defined]
        (GCS_OPERATION_TIMEOUT_SECONDS, 7),
        (GCS_OPERATION_TIMEOUT_SECONDS, 7),
    ]


def test_stream_restore_emits_source_and_destination_progress(
    tmp_path: Path,
) -> None:
    """Report streamed restore start and completion for one exact GCS object."""
    client, fake, events = _client_with_progress(tmp_path)
    destination = ViperCloudDestination(owner="machina", workspace="mantra")
    snapshot, files = client.publish(destination, {"data/large.bin": b"bounded"})
    assert isinstance(snapshot, GcsStageResultSnapshotRef)
    reference = client.file_ref(snapshot, "data/large.bin")
    identity = files[0]

    restored = client.fetch_to_path(
        reference,
        identity,
        destination=tmp_path / "restored/large.bin",
    )

    assert restored.read_bytes() == b"bounded"
    key = f"viper/machina/mantra/{snapshot.revision}/files/data/large.bin"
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


def test_large_restore_uses_sliced_ranges_and_verifies_bytes(
    tmp_path: Path,
) -> None:
    """Restore large GCS objects through byte ranges and verify the result."""
    fake = _Client()
    fake._http = _ConcurrentRangeSession(b"bounded")  # type: ignore[attr-defined]
    events: list[GcsProgressEvent] = []
    client = GcsProvider(
        tmp_path,
        "mantra-fixture",
        prefix="viper",
        client=cast(Any, fake),
        sliced_fetch_min_bytes=1,
        sliced_fetch_chunk_bytes=3,
        sliced_fetch_max_workers=2,
        progress=events.append,
    )
    destination = ViperCloudDestination(owner="machina", workspace="mantra")
    snapshot, files = client.publish(destination, {"data/large.bin": b"bounded"})
    assert isinstance(snapshot, GcsStageResultSnapshotRef)
    reference = client.file_ref(snapshot, "data/large.bin")
    identity = files[0]
    key = f"viper/machina/mantra/{snapshot.revision}/files/data/large.bin"

    restored = client.fetch_to_path(
        reference,
        identity,
        destination=tmp_path / "restored/large.bin",
    )

    assert restored.read_bytes() == b"bounded"
    assert fake.value.download_calls.count(key) == 0
    assert fake._http.max_active == 2  # type: ignore[attr-defined]
    stream_events = [
        event
        for event in events
        if event.key == key
        and event.phase in {"stream_fetch_sliced_start", "stream_fetch_sliced_done"}
    ]
    assert [event.phase for event in stream_events] == [
        "stream_fetch_sliced_start",
        "stream_fetch_sliced_done",
    ]


def test_large_fetch_uses_sliced_ranges_and_verifies_bytes(
    tmp_path: Path,
) -> None:
    """Restore large byte-returning fetches through the same sliced path."""
    fake = _Client()
    events: list[GcsProgressEvent] = []
    client = GcsProvider(
        tmp_path,
        "mantra-fixture",
        prefix="viper",
        client=cast(Any, fake),
        sliced_fetch_min_bytes=1,
        sliced_fetch_chunk_bytes=3,
        progress=events.append,
    )
    destination = ViperCloudDestination(owner="machina", workspace="mantra")
    snapshot, _ = client.publish(destination, {"data/large.bin": b"bounded"})
    assert isinstance(snapshot, GcsStageResultSnapshotRef)
    reference = client.file_ref(snapshot, "data/large.bin")
    key = f"viper/machina/mantra/{snapshot.revision}/files/data/large.bin"

    assert client.fetch(reference) == b"bounded"

    assert fake.value.download_calls.count(key) == 3
    stream_events = [
        event
        for event in events
        if event.key == key
        and event.phase in {"stream_fetch_sliced_start", "stream_fetch_sliced_done"}
    ]
    assert [event.phase for event in stream_events] == [
        "stream_fetch_sliced_start",
        "stream_fetch_sliced_done",
    ]


def test_sliced_range_fetch_retries_transient_read_failure(
    tmp_path: Path,
) -> None:
    """Retry one transient authorized range-read failure before succeeding."""
    fake = _Client()
    fake._http = _FlakyRangeSession(b"bounded")  # type: ignore[attr-defined]
    events: list[GcsProgressEvent] = []
    client = GcsProvider(
        tmp_path,
        "mantra-fixture",
        prefix="viper",
        client=cast(Any, fake),
        range_fetch_read_timeout=7,
        progress=events.append,
    )
    progress: list[int] = []
    destination = tmp_path / "range.bin"
    destination.write_bytes(b"\0" * len(b"bounded"))

    written = client._download_range_to_path(
        key="viper/machina/mantra/revision/data/large.bin",
        start=0,
        stop=len(b"bounded"),
        destination=destination,
        progress=progress.append,
    )

    assert written == len(b"bounded")
    assert destination.read_bytes() == b"bounded"
    assert progress == [len(b"bounded")]
    assert fake._http.calls == 2  # type: ignore[attr-defined]
    assert fake._http.timeouts == [  # type: ignore[attr-defined]
        (GCS_OPERATION_TIMEOUT_SECONDS, 7),
        (GCS_OPERATION_TIMEOUT_SECONDS, 7),
    ]
    retry_events = [
        event for event in events if event.phase == "stream_fetch_range_retry"
    ]
    assert len(retry_events) == 1
    assert retry_events[0].bytes == len(b"bounded")


@pytest.mark.parametrize("bad_status", (False, True))
def test_failed_stream_closes_response_before_retry(
    tmp_path: Path, bad_status: bool
) -> None:
    """Release an HTTP response on both status failure and interrupted streaming."""

    class Response(_RangeResponse):
        """Expose failure and close observations for one range response."""

        def __init__(self, *, fail: bool) -> None:
            """Configure the selected failure mode."""
            super().__init__(b"bounded")
            self.fail = fail
            self.closed = False
            if fail and bad_status:
                self.status_code = 500

        def iter_content(self, *, chunk_size: int) -> list[bytes]:
            """Simulate a transport interruption or return the payload."""
            if self.fail:
                raise RequestException("interrupted stream")
            return super().iter_content(chunk_size=chunk_size)

        def close(self) -> None:
            """Record explicit stream closure."""
            self.closed = True

    first, second = Response(fail=True), Response(fail=False)
    responses = iter((first, second))

    class Session:
        """Check that retry happens only after the preceding response closes."""

        def request(self, *_args: object, **_kwargs: object) -> Response:
            """Return the next response after the previous one closes."""
            response = next(responses)
            if response is second:
                assert first.closed
            return response

    fake = _Client()
    fake._http = Session()  # type: ignore[attr-defined]
    client = GcsProvider(tmp_path, "mantra-fixture", client=cast(Any, fake))
    destination = tmp_path / "range.bin"
    destination.write_bytes(b"\0" * 7)
    kwargs = dict(
        key="range",
        start=0,
        stop=7,
        destination=destination,
        progress=lambda size: None,
    )
    if bad_status:
        with pytest.raises(ViperCloudError, match="expected HTTP 206"):
            client._download_range_to_path(**kwargs)
        assert first.closed and not second.closed
    else:
        assert client._download_range_to_path(**kwargs) == 7
        assert first.closed and second.closed
        assert destination.read_bytes() == b"bounded"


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
    reference = client.file_ref(snapshot, "data/large.bin")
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
    receipt = probe_gcs_storage(
        tmp_path,
        destination,
        client,
        tmp_path / "probe.json",
    )
    revision = receipt.artifact_uri.split("@", 1)[1].split("/", 1)[0]
    path = ".viper/probes/gcs-storage.bin"
    location = GcsFileRef(
        bucket="mantra-fixture",
        prefix="viper",
        owner="machina",
        workspace="mantra",
        revision=revision,
        path=path,
    )
    key = f"viper/machina/mantra/{revision}/files/{path}"
    _, metadata, generation = fake.value.objects[key]
    fake.value.objects[key] = (b"changed", metadata, generation + 1)

    with pytest.raises(ViperCloudError, match="identity changed"):
        client.fetch(location)
    with pytest.raises(ViperCloudError, match="identity changed"):
        client.verify_file(
            location,
            SnapshotFileRef(
                path=path,
                sha256=receipt.sha256,
                bytes=len(b"VIPER GCS storage probe\n"),
            ),
        )
    with pytest.raises(ViperCloudError, match="no requested file"):
        client.fetch(
            GcsFileRef(
                bucket="mantra-fixture",
                prefix="viper",
                owner="machina",
                workspace="mantra",
                revision=revision,
                path="missing.bin",
            )
        )


def test_server_side_copy_preserves_identity_and_requires_a_sealed_source(
    tmp_path: Path,
) -> None:
    """Copy a sealed file without downloading it and expose it only after sealing."""
    client, fake, events = _client_with_progress(tmp_path)
    raw = b"parameters"
    digest = hashlib.sha256(raw).hexdigest()
    source = GcsFileRef(
        bucket="mantra-fixture",
        prefix="viper",
        owner="machina",
        workspace="mantra",
        revision="a" * 64,
        path="runs/source/model.bin",
    )
    client.upload(
        owner=source.owner,
        workspace=source.workspace,
        revision=source.revision,
        path=source.path,
        source=raw,
        sha256=digest,
        bytes=len(raw),
    )
    with pytest.raises(ViperCloudError, match="not sealed"):
        client.copy(
            source=source,
            target=GcsFileRef(
                bucket="mantra-fixture",
                prefix="viper",
                owner="machina",
                workspace="mantra",
                revision="b" * 64,
                path="runs/target/model.bin",
            ),
            sha256=digest,
            bytes=len(raw),
        )

    source_file = SnapshotFileRef(
        path=source.path,
        sha256=digest,
        bytes=len(raw),
    )
    actual_revision = manifest_revision((source_file,))
    client.upload(
        owner=source.owner,
        workspace=source.workspace,
        revision=actual_revision,
        path=source.path,
        source=raw,
        sha256=digest,
        bytes=len(raw),
    )
    client.seal(
        owner=source.owner,
        workspace=source.workspace,
        revision=actual_revision,
        files=(source_file,),
    )
    target_path = "runs/target/model.bin"
    target_file = SnapshotFileRef(path=target_path, sha256=digest, bytes=len(raw))
    target_revision_value = manifest_revision((target_file,))
    target_key = f"viper/machina/mantra/{target_revision_value}/files/{target_path}"
    client.copy(
        source=source.model_copy(update={"revision": actual_revision}),
        target=GcsFileRef(
            bucket="mantra-fixture",
            prefix="viper",
            owner="machina",
            workspace="mantra",
            revision=target_revision_value,
            path=target_path,
        ),
        sha256=digest,
        bytes=len(raw),
    )
    fake.value.download_calls.clear()
    fake.value.stream_download_calls.clear()
    client.copy(
        source=source.model_copy(update={"revision": actual_revision}),
        target=GcsFileRef(
            bucket="mantra-fixture",
            prefix="viper",
            owner="machina",
            workspace="mantra",
            revision=target_revision_value,
            path=target_path,
        ),
        sha256=digest,
        bytes=len(raw),
    )
    client.seal(
        owner="machina",
        workspace="mantra",
        revision=target_revision_value,
        files=(target_file,),
    )

    assert fake.value.copy_calls
    assert target_key not in fake.value.download_calls
    assert fake.value.stream_download_calls == [target_key]
    copy_events = [
        event
        for event in events
        if event.key == target_key and event.phase.startswith("copy")
    ]
    assert [event.phase for event in copy_events] == [
        "copy_start",
        "copy_done",
        "copy_start",
        "copy_reuse",
    ]
    assert {event.path for event in copy_events} == {target_path}
    assert {event.bytes for event in copy_events} == {len(raw)}
    assert (
        client.fetch(
            GcsFileRef(
                bucket="mantra-fixture",
                prefix="viper",
                owner="machina",
                workspace="mantra",
                revision=target_revision_value,
                path=target_path,
            )
        )
        == raw
    )


def test_rejects_existing_copy_target_with_spoofed_identity_metadata(
    tmp_path: Path,
) -> None:
    """Reject a copy collision when target metadata matches but bytes differ."""
    client, fake = _client(tmp_path)
    raw = b"parameters"
    digest = hashlib.sha256(raw).hexdigest()
    source_path = "runs/source/model.bin"
    source_file = SnapshotFileRef(path=source_path, sha256=digest, bytes=len(raw))
    actual_revision = manifest_revision((source_file,))
    client.upload(
        owner="machina",
        workspace="mantra",
        revision=actual_revision,
        path=source_path,
        source=raw,
        sha256=digest,
        bytes=len(raw),
    )
    client.seal(
        owner="machina",
        workspace="mantra",
        revision=actual_revision,
        files=(source_file,),
    )
    target_path = "runs/target/model.bin"
    target_file = SnapshotFileRef(path=target_path, sha256=digest, bytes=len(raw))
    target_revision_value = manifest_revision((target_file,))
    target_key = f"viper/machina/mantra/{target_revision_value}/files/{target_path}"
    fake.value.next_generation += 1
    fake.value.objects[target_key] = (
        b"changed",
        {"sha256": digest, "bytes": str(len(raw))},
        fake.value.next_generation,
    )

    with pytest.raises(ViperCloudError, match="different bytes"):
        client.copy(
            source=GcsFileRef(
                bucket="mantra-fixture",
                prefix="viper",
                owner="machina",
                workspace="mantra",
                revision=actual_revision,
                path=source_path,
            ),
            target=GcsFileRef(
                bucket="mantra-fixture",
                prefix="viper",
                owner="machina",
                workspace="mantra",
                revision=target_revision_value,
                path=target_path,
            ),
            sha256=digest,
            bytes=len(raw),
        )

    assert target_key not in fake.value.download_calls
    assert fake.value.stream_download_calls == [target_key]


def test_publish_reuse_loads_source_manifest_once_before_parallel_copies(
    tmp_path: Path,
) -> None:
    """Preload one source manifest before publishing several reused files."""
    source_client, fake = _client(tmp_path)
    destination = ViperCloudDestination(owner="machina", workspace="mantra")
    source_snapshot, source_files = source_client.publish(
        destination,
        {
            "runs/source/a.bin": b"alpha",
            "runs/source/b.bin": b"beta",
            "runs/source/c.bin": b"gamma",
        },
    )
    assert isinstance(source_snapshot, GcsStageResultSnapshotRef)
    client = GcsProvider(
        tmp_path,
        "mantra-fixture",
        prefix="viper",
        client=cast(Any, fake),
        max_workers=4,
    )
    file_map = {
        "runs/target/a.bin": source_files[0],
        "runs/target/b.bin": source_files[1],
        "runs/target/c.bin": source_files[2],
    }
    fake.value.download_calls.clear()

    client.publish_reuse(
        destination=destination,
        resolved_stage_path="runs/target/stage.json",
        resolved_stage=b'{"stage": true}\n',
        source_snapshot=source_snapshot,
        files=file_map,
        source_bytes={},
    )

    manifest_key = f"viper/machina/mantra/{source_snapshot.revision}/manifest.json"
    assert fake.value.download_calls.count(manifest_key) == 1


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
    missing = provider._file_key(
        source.owner, source.workspace, source.revision, members[0].path
    )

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
        f"{root}/files/manifest.json",
    }
    assert provider.list_files(snapshot) == files
    assert provider.fetch(provider.file_ref(snapshot, "manifest.json")) == b"payload"
