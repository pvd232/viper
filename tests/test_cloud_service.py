"""Acceptance tests for provider-neutral ViperCloud dispatch."""

from __future__ import annotations

import hashlib
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import Mock

import huggingface_hub
import pytest
from huggingface_hub import CommitOperationAdd
from huggingface_hub.errors import HfHubHTTPError, RepositoryNotFoundError
from huggingface_hub.utils import httpx as hub_http

import viper._subprocess as subprocess
from tests.fixtures import MemoryHub, corrupt_cached_file, hub_http_error
from tests.test_storage import InMemoryViperCloudProvider
from viper import cloud as cloud_api
from viper._cloud import (
    CloudRateLimitError,
    GcsRepository,
    HuggingFaceRepository,
    RevisionManifest,
    SnapshotCopy,
    SnapshotInventory,
    ViperCloudDestination,
    ViperCloudError,
    canonical_json_bytes,
    copy_version_digest,
    manifest_revision,
)
from viper._discovery import register_copy
from viper._source import RunFetcher
from viper.cloud import PublicationTarget, ViperCloud
from viper.execution._promotion_journal import PublicationJournal
from viper.execution._promotion_transfer import (
    TransferSpace,
    directory_bytes,
)
from viper.execution.errors import RunPromotionError
from viper.huggingface import HuggingFaceProvider, configure_hub_network
from viper.references import (
    GcsStageResultSnapshotRef,
    HuggingFaceStageResultSnapshotRef,
    ResolvedFileRef,
    RunFile,
    SnapshotFileRef,
    StoredFile,
    is_gcs_file,
    is_huggingface_file,
    resolve_snapshot_file_ref,
    snapshot_location,
)
from viper.serialization import document_digest
from viper.storage import (
    ArtifactStore,
    TransferLimits,
    snapshot_file,
)


class _HuggingFaceApi:
    """Capture one atomic repository commit in memory."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.create_repo_calls = 0
        self.create_commit_calls = 0

    def create_repo(self, **kwargs: Any) -> None:
        self.create_repo_calls += 1

    def create_commit(self, *, operations: list[Any], **kwargs: Any) -> Any:
        self.create_commit_calls += 1
        for operation in operations:
            with operation.as_file() as payload:
                self.files[operation.path_in_repo] = payload.read()
        return SimpleNamespace(oid="a" * 40)


def test_hugging_face_repository_publishes_one_self_describing_reference(
    tmp_path: Path,
) -> None:
    """Keep provider selection inside ViperCloud and return an HF file ref."""
    api = _HuggingFaceApi()
    provider = HuggingFaceProvider(
        tmp_path,
        "machina/viper-artifacts",
        "dataset",
        api=cast(Any, api),
    )
    cloud = ViperCloud(
        tmp_path,
        HuggingFaceRepository(
            repository="machina/viper-artifacts",
            repo_type="dataset",
        ),
        provider=provider,
    )

    snapshot, (identity,) = cloud.publish(
        ViperCloudDestination(owner="machina", workspace="models"),
        {"runs/example/resolved.yaml": b"status: succeeded\n"},
    )

    reference = resolve_snapshot_file_ref(snapshot, identity)
    assert is_huggingface_file(reference.stored_at)
    assert reference.stored_at.snapshot.repository == "machina/viper-artifacts"
    assert reference.stored_at.snapshot.commit == "a" * 40
    assert api.create_repo_calls == 1
    assert api.create_commit_calls == 1
    assert set(api.files) == {
        "manifest.json",
        "files/runs/example/resolved.yaml",
    }


def test_hugging_face_snapshot_resolves_through_the_same_service(
    tmp_path: Path,
) -> None:
    """Create the configured provider from a self-describing HF snapshot ref."""
    snapshot = HuggingFaceStageResultSnapshotRef(
        repository="machina/viper-artifacts",
        commit="a" * 40,
        repo_type="dataset",
    )

    cloud = ViperCloud.for_reference(tmp_path, snapshot)

    assert isinstance(cloud.repository, HuggingFaceRepository)
    assert cloud.repository.repository == snapshot.repository
    assert cloud.repository.repo_type == snapshot.repo_type


@pytest.mark.parametrize("retry_after, delay", [("12", 13), (None, 3601)])
def test_hub_commit_waits_after_rate_limit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    retry_after: str | None,
    delay: int,
) -> None:
    """Retry rejected commits with the same payload after the quota delay."""
    api = _HuggingFaceApi()
    provider = HuggingFaceProvider(
        tmp_path, "owner/copies", "dataset", api=cast(Any, api)
    )
    original = api.create_commit
    headers = {} if retry_after is None else {"Retry-After": retry_after}
    failure = hub_http_error("commit quota", 429, headers)
    calls = []
    waits = []

    def limited(**kwargs: Any) -> Any:
        """Reject the first write before accepting the identical operations."""
        calls.append(kwargs)
        if len(calls) == 1:
            raise failure
        return original(**kwargs)

    monkeypatch.setattr(api, "create_commit", limited)
    monkeypatch.setattr("viper.huggingface.time.sleep", waits.append)
    snapshot, _ = provider.publish(
        ViperCloudDestination(owner="owner", workspace="models"),
        {"weights.bin": b"weights"},
        attempts=1,
    )
    assert isinstance(snapshot, HuggingFaceStageResultSnapshotRef)
    assert snapshot.commit == "a" * 40
    assert calls[0] == calls[1]
    assert waits == [delay]
    assert api.files["files/weights.bin"] == b"weights"


@pytest.mark.parametrize(
    "status, attempts, delays", [(429, 4, 3), (503, 1, 0), (401, 1, 0)]
)
def test_hub_commit_retry_is_bounded_and_only_handles_quota_rejection(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    status: int,
    attempts: int,
    delays: int,
) -> None:
    """Return persistent quota failures and other failures to journal recovery."""
    api = _HuggingFaceApi()
    provider = HuggingFaceProvider(
        tmp_path, "owner/copies", "dataset", api=cast(Any, api)
    )
    commit = Mock(side_effect=hub_http_error("failed", status))
    wait = Mock()
    monkeypatch.setattr(api, "create_commit", commit)
    monkeypatch.setattr("viper.huggingface.time.sleep", wait)
    with pytest.raises(ViperCloudError):
        provider.publish(
            ViperCloudDestination(owner="owner", workspace="models"),
            {"weights.bin": b"weights"},
            attempts=1,
        )
    assert commit.call_count == attempts
    assert wait.call_count == delays


@pytest.mark.parametrize(
    "blocked",
    [("google",), ("huggingface_hub",), ("google", "huggingface_hub", "requests")],
)
def test_cloud_sdks_are_optional(blocked: tuple[str, ...], tmp_path: Path) -> None:
    """Import local execution and verify missing providers in a fresh interpreter."""
    script = """
import importlib.abc
import os
import sys
from pathlib import Path
from unittest.mock import Mock, patch

os.environ["HF_HUB_DISABLE_XET"] = "1"
blocked = set(sys.argv[1:])
class Missing(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split(".")[0] in blocked:
            raise ModuleNotFoundError(f"No module named {fullname!r}", name=fullname)

sys.meta_path.insert(0, Missing())
from viper import execution, storage, verification
from viper._cloud import GcsRepository, HuggingFaceRepository, ViperCloudError
from viper.cloud import PublicationTarget, ViperCloud
from viper.execution._offload_worker import _retry_delay
from viper.execution._promotion_transfer import TransferSpace

assert "google.cloud.storage" not in sys.modules
assert "huggingface_hub" not in sys.modules
store = storage.ArtifactStore(Path.cwd())
ref = store.resolved_files({"evidence.bin": b"evidence"})[0]
assert store.read(ref.stored_at) == b"evidence"
assert _retry_delay(RuntimeError("local error"), 1) == 2
for sdk, repo, extra in (
    ("google", GcsRepository(bucket="unused"), "gcs"),
    ("huggingface_hub",
     HuggingFaceRepository(repository="owner/unused", repo_type="dataset"), "hf"),
):
    if sdk not in blocked:
        continue
    try:
        ViperCloud(Path.cwd(), repo)
    except ViperCloudError as error:
        assert f"viper-provenance[{extra}]" in str(error)
        assert isinstance(error.__cause__, ModuleNotFoundError)
    else:
        raise AssertionError(f"{sdk} unexpectedly available")

space = TransferSpace(
    Path.cwd() / "transfer",
    storage.TransferLimits(staging_bytes=1024, cache_bytes=1024, connections=1),
)
if "google" not in blocked:
    with patch("viper.gcs.storage.Client", return_value=Mock()):
        cloud = ViperCloud(Path.cwd(), GcsRepository(bucket="unused"))
    assert isinstance(cloud.provider, sys.modules["viper.gcs"].GcsProvider)
    space.configure_cloud(cloud)
    assert cloud.provider.max_workers == 1
    assert "huggingface_hub" not in sys.modules
elif "huggingface_hub" not in blocked:
    with patch("viper.huggingface.HfApi", return_value=Mock()):
        cloud = ViperCloud(Path.cwd(), HuggingFaceRepository(
            repository="owner/unused", repo_type="dataset"))
    assert isinstance(
        cloud.provider, sys.modules["viper.huggingface"].HuggingFaceProvider
    )
    space.configure_cloud(cloud)
    assert cloud.provider.upload_threads == 1
    assert "google.cloud.storage" not in sys.modules
if "google" in blocked:
    target = PublicationTarget(
        repository=GcsRepository(bucket="unused"),
        destination=storage.ViperCloudDestination(owner="owner", workspace="unused"),
        google_project_id="unused", gcp_service_account="unused@example.com",
    )
    try:
        ViperCloud.for_target(Path.cwd(), target)
    except ViperCloudError as error:
        assert "viper-provenance[gcs]" in str(error)
    else:
        raise AssertionError("GCS attached identity unexpectedly available")
"""
    result = subprocess.run(
        [sys.executable, "-c", script, *blocked],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr


def test_gcs_repository_receives_progress_sink(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pass GCS progress reporting through the provider-neutral cloud service."""
    captured: dict[str, Any] = {}

    class _Provider(InMemoryViperCloudProvider):
        def __init__(
            self,
            root: Path,
            bucket: str,
            *,
            prefix: str,
            progress: Any,
        ) -> None:
            captured["root"] = root
            captured["bucket"] = bucket
            captured["prefix"] = prefix
            captured["progress"] = progress
            super().__init__(root)

    monkeypatch.setattr("viper.gcs.GcsProvider", _Provider)
    events: list[Any] = []

    cloud = ViperCloud(
        tmp_path,
        GcsRepository(bucket="test-bucket", prefix="artifacts"),
        progress=events.append,
    )

    assert isinstance(cloud.provider, _Provider)
    assert captured == {
        "root": tmp_path.resolve(),
        "bucket": "test-bucket",
        "prefix": "artifacts",
        "progress": events.append,
    }


def test_fresh_workspace_materializes_each_provider_reference(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Materialize GCS and Hugging Face refs without a producer workspace."""
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    raw = b"parameters"
    identity = {
        "sha256": hashlib.sha256(raw).hexdigest(),
        "bytes": len(raw),
    }
    destination = ViperCloudDestination(owner="machina", workspace="models")

    gcs_provider = InMemoryViperCloudProvider(fresh)
    gcs_snapshot, gcs_files = gcs_provider.publish(
        destination,
        {"artifacts/model.bin": raw},
    )
    gcs_location = snapshot_location(gcs_snapshot, gcs_files[0].path)
    assert is_gcs_file(gcs_location)
    gcs_reference = ResolvedFileRef(stored_at=gcs_location, **identity)
    gcs_cloud = ViperCloud(
        fresh,
        GcsRepository(bucket=gcs_provider.bucket, prefix=gcs_provider.prefix),
        provider=gcs_provider,
    )

    remote_file = tmp_path / "remote/model.bin"
    remote_file.parent.mkdir()
    remote_file.write_bytes(raw)
    hf_provider = HuggingFaceProvider(
        fresh,
        "machina/viper-artifacts",
        "dataset",
        api=cast(Any, _HuggingFaceApi()),
    )
    manifest = remote_file.with_name("manifest.json")
    manifest.write_bytes(
        canonical_json_bytes(
            RevisionManifest(
                owner=destination.owner,
                workspace=destination.workspace,
                revision=manifest_revision(gcs_files),
                files=gcs_files,
            )
        )
    )
    monkeypatch.setattr(
        hf_provider,
        "_download",
        lambda location: manifest if location.path == "manifest.json" else remote_file,
    )
    hf_reference = ResolvedFileRef(
        stored_at=StoredFile(
            snapshot=HuggingFaceStageResultSnapshotRef(
                repository="machina/viper-artifacts",
                commit="a" * 40,
                repo_type="dataset",
            ),
            path="artifacts/model.bin",
        ),
        **identity,
    )
    hf_cloud = ViperCloud(
        fresh,
        HuggingFaceRepository(
            repository="machina/viper-artifacts",
            repo_type="dataset",
        ),
        provider=hf_provider,
    )

    gcs_path = gcs_cloud.fetch_to_path(gcs_reference, fresh / "inputs/gcs.bin")
    hf_path = hf_cloud.fetch_to_path(hf_reference, fresh / "inputs/hf.bin")
    assert gcs_path.read_bytes() == raw
    assert hf_path.read_bytes() == raw
    assert not (fresh / ".viper/store").exists()


@pytest.mark.parametrize("lost_response", (False, True))
def test_republication_recovers_commit_after_lost_response(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lost_response: bool
) -> None:
    """Reuse the same verified destination commit when publication resumes."""
    api = MemoryHub(tmp_path / "hub")
    provider = HuggingFaceProvider(
        tmp_path, "owner/copies", "dataset", api=cast(Any, api)
    )
    monkeypatch.setattr(provider, "_download", api.download)
    cloud = ViperCloud(
        tmp_path,
        HuggingFaceRepository(repository="owner/copies", repo_type="dataset"),
        provider=provider,
    )
    destination = ViperCloudDestination(owner="owner", workspace="models")
    source = ArtifactStore(tmp_path).snapshot({"weights.bin": b"weights"})
    files = (
        SnapshotFileRef(
            path="weights.bin",
            bytes=7,
            sha256=hashlib.sha256(b"weights").hexdigest(),
        ),
    )
    path = tmp_path / "progress.json"
    api.fail_after_commit = lost_response
    with PublicationJournal(path, "a" * 64, cloud, destination) as journal:
        if lost_response:
            with pytest.raises(RunPromotionError, match="outcome is unresolved"):
                journal.publish(
                    SnapshotInventory(source=source, source_files=files),
                    {"weights.bin": b"weights"},
                )
        else:
            journal.publish(
                SnapshotInventory(source=source, source_files=files),
                {"weights.bin": b"weights"},
            )
    committed, count = api.head, len(api.commits)
    with PublicationJournal(path, "a" * 64, cloud, destination) as journal:
        copy = journal.publish(
            SnapshotInventory(source=source, source_files=files),
            {"weights.bin": b"weights"},
        )
        assert isinstance(copy.published, HuggingFaceStageResultSnapshotRef)
        assert copy.published.commit == committed
        assert copy.expected.files == files
        assert journal.progress.versions == {
            document_digest(copy): {"weights.bin": copy.published.commit}
        }
        versions = journal.progress.versions[document_digest(copy)]
        digest = copy_version_digest(copy, versions)
        with monkeypatch.context() as checks:
            checks.setattr(provider, "_chunks", Mock(side_effect=AssertionError))
            assert cloud.matches_copy_version(copy, digest)
            assert not cloud.matches_copy_version(copy, "0" * 64)
            checks.delitem(api.commits[copy.published.commit], "files/weights.bin")
            assert not cloud.matches_copy_version(copy, digest)

        assert digest != copy_version_digest(copy, {"weights.bin": "changed"})

        with pytest.raises(ValueError, match="file versions differ"):
            copy_version_digest(copy, {})
        with pytest.raises(RunPromotionError, match="publication journal is locked"):
            with PublicationJournal(path, "a" * 64, cloud, destination):
                pytest.fail("a second writer acquired the lock")
    assert len(api.commits) == count
    with pytest.raises(RunPromotionError, match="publication journal differs"):
        with PublicationJournal(path, "d" * 64, cloud, destination):
            pytest.fail("a different request opened the saved progress")


@pytest.mark.parametrize("change", ("none", "bytes", "size", "outside"))
def test_republication_rejects_changed_upload_sources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    """Reject changed bytes and escaping source paths before acceptance."""
    api = MemoryHub(tmp_path / "hub")
    provider = HuggingFaceProvider(
        tmp_path, "owner/copies", "dataset", api=cast(Any, api)
    )
    monkeypatch.setattr(provider, "_download", api.download)
    cloud = ViperCloud(
        tmp_path,
        HuggingFaceRepository(repository="owner/copies", repo_type="dataset"),
        provider=provider,
    )
    destination = ViperCloudDestination(owner="owner", workspace="models")
    source = ArtifactStore(tmp_path).snapshot({"weights.bin": b"weights"})
    files = (snapshot_file("weights.bin", b"weights"),)
    payload = tmp_path / "weights.bin"
    payload.write_bytes(b"weights")
    publish = provider.publish_revision
    progress = tmp_path / "progress.json"

    def upload(**kwargs: Any):
        """Mutate after the journal saves the original upload identity."""
        saved = json.loads(progress.read_bytes())
        assert all(copy["published"] is None for copy in saved["copies"].values())
        if change in {"bytes", "size"}:
            payload.write_bytes(b"WEIGHTS" if change == "bytes" else b"short")
        return publish(**kwargs)

    monkeypatch.setattr(provider, "publish_revision", upload)
    with PublicationJournal(progress, "a" * 64, cloud, destination) as journal:
        if change == "outside":
            with pytest.raises(ViperCloudError, match="source is invalid"):
                journal.publish(
                    SnapshotInventory(source=source, source_files=files),
                    {"weights.bin": tmp_path.parent / "x"},
                )
            assert not journal.progress.copies
        elif change in {"bytes", "size"}:
            with pytest.raises(ViperCloudError, match="file identity changed"):
                journal.publish(
                    SnapshotInventory(source=source, source_files=files),
                    {"weights.bin": payload},
                )
            assert all(
                copy.published is None for copy in journal.progress.copies.values()
            )
        else:
            copy = journal.publish(
                SnapshotInventory(source=source, source_files=files),
                {"weights.bin": payload},
            )
            assert (
                copy.expected.files[0].sha256 == hashlib.sha256(b"weights").hexdigest()
            )


def test_republication_keeps_an_uncertain_write_pending(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Check saved progress before making another upload attempt."""
    api = MemoryHub(tmp_path / "hub")
    provider = HuggingFaceProvider(
        tmp_path, "owner/copies", "dataset", api=cast(Any, api)
    )
    monkeypatch.setattr(provider, "_download", api.download)
    cloud = ViperCloud(
        tmp_path,
        HuggingFaceRepository(repository="owner/copies", repo_type="dataset"),
        provider=provider,
    )
    destination = ViperCloudDestination(owner="owner", workspace="models")
    source = ArtifactStore(tmp_path).snapshot({"file.bin": b"x"})
    files = (
        SnapshotFileRef(
            path="file.bin", bytes=1, sha256=hashlib.sha256(b"x").hexdigest()
        ),
    )
    attempts = []

    def interrupted(**kwargs: Any) -> None:
        """Simulate a connection failure with an unknown remote outcome."""
        attempts.append(kwargs)
        raise ConnectionError("upload response unavailable")

    monkeypatch.setattr(api, "create_commit", interrupted)
    # The provider cannot establish the old head or an exact committed result.
    monkeypatch.setattr(
        provider,
        "recover_publication",
        Mock(side_effect=ViperCloudError("remote publication outcome is unresolved")),
    )
    for _ in range(2):
        with PublicationJournal(
            tmp_path / "progress.json", "a" * 64, cloud, destination
        ) as journal:
            with pytest.raises(
                (RunPromotionError, ViperCloudError), match="outcome is unresolved"
            ):
                journal.publish(
                    SnapshotInventory(source=source, source_files=files),
                    {"file.bin": b"x"},
                )
    assert len(attempts) == 1


@pytest.mark.parametrize("status", [200, 404, 429])
def test_native_hub_transport(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    """Exercise the installed Hub transport, its response type and file checks."""
    factories = []
    monkeypatch.setattr(huggingface_hub, "set_client_factory", factories.append)
    configure_hub_network(2)
    assert len(factories) == 1
    monkeypatch.setattr(
        hub_http.HTTPTransport,
        "handle_request",
        Mock(return_value=hub_http.Response(status, content=b"weights")),
    )
    with factories[0]() as configured:
        assert isinstance(configured, hub_http.Client)
        monkeypatch.setattr("viper.huggingface.get_session", lambda: configured)
        provider = HuggingFaceProvider(
            tmp_path,
            "owner/copies",
            "dataset",
            api=huggingface_hub.HfApi(token=False),
        )
        provider.stream_files = True
        location = StoredFile(
            snapshot=HuggingFaceStageResultSnapshotRef(
                repository="owner/copies", repo_type="dataset", commit="a" * 40
            ),
            path="file",
        )
        identity = SnapshotFileRef(
            path="file", bytes=7, sha256=hashlib.sha256(b"weights").hexdigest()
        )
        manifest = RevisionManifest(
            owner="owner",
            workspace="models",
            revision=manifest_revision((identity,)),
            files=(identity,),
        )
        monkeypatch.setattr(provider, "read_manifest", lambda snapshot: manifest)
        target = tmp_path / "restored"
        if status == 200:
            assert (
                provider.fetch_to_path(location, identity, target).read_bytes()
                == b"weights"
            )
        else:
            with pytest.raises(ViperCloudError) as failure:
                provider.fetch_to_path(location, identity, target)
            cause = failure.value.__cause__
            assert isinstance(cause, HfHubHTTPError)
            assert cause.response.status_code == status
            assert not target.exists()
            assert not list(tmp_path.glob(".restored.*"))


@pytest.mark.parametrize("body", (b"weights", b"short", b"WEIGHTS", b"weights-extra"))
def test_streamed_hub_file_checks_size_and_hash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, body: bytes
) -> None:
    """Check streamed files and discard temporary bytes after a failed check."""
    requests = []

    def respond(request: hub_http.Request) -> hub_http.Response:
        """Serve the chosen body through the normal HTTP streaming interface."""
        requests.append(request.url.path)
        return hub_http.Response(200, content=body)

    client = hub_http.Client(transport=hub_http.MockTransport(respond))
    monkeypatch.setattr("viper.huggingface.get_session", lambda: client)
    provider = HuggingFaceProvider(tmp_path, "owner/copies", "dataset")
    provider.stream_files = True
    location = StoredFile(
        snapshot=HuggingFaceStageResultSnapshotRef(
            repository="owner/copies", repo_type="dataset", commit="a" * 40
        ),
        path="weights.bin",
    )
    identity = SnapshotFileRef(
        path="weights.bin", bytes=7, sha256=hashlib.sha256(b"weights").hexdigest()
    )
    manifest = RevisionManifest(
        owner="owner",
        workspace="models",
        revision=manifest_revision((identity,)),
        files=(identity,),
    )
    monkeypatch.setattr(provider, "read_manifest", lambda snapshot: manifest)
    target = tmp_path / "restored.bin"
    with client:
        if body == b"weights":
            assert (
                provider.fetch_to_path(location, identity, target).read_bytes() == body
            )
        else:
            with pytest.raises(ViperCloudError):
                provider.fetch_to_path(location, identity, target)
            assert not target.exists()
            assert not list(tmp_path.glob(".restored.bin.*"))
    assert len(requests) == 1


def test_directory_bytes_counts_files_once_and_skips_directory_links(
    tmp_path: Path,
) -> None:
    """Count hard links and internal aliases once without following directory loops."""
    root = tmp_path / "cache"
    nested = root / "nested"
    nested.mkdir(parents=True)
    payload = nested / "weights.bin"
    payload.write_bytes(b"weights")
    (root / "hard-link").hardlink_to(payload)
    (root / "file-link").symlink_to(payload)
    (root / "directory-link").symlink_to(nested, target_is_directory=True)
    (root / "loop").symlink_to(root, target_is_directory=True)
    (root / "missing-link").symlink_to(root / "absent")
    assert directory_bytes(root) == 7
    assert directory_bytes(tmp_path / "absent") == 0


@pytest.mark.parametrize("target_kind", ("file", "directory", "missing"))
def test_directory_bytes_rejects_links_outside_the_copy(
    tmp_path: Path, target_kind: str
) -> None:
    """Reject outside symlink targets even when they are directories or absent."""
    root = tmp_path / "cache"
    root.mkdir()
    outside = tmp_path / "outside"
    if target_kind == "file":
        outside.write_bytes(b"outside")
    elif target_kind == "directory":
        outside.mkdir()
    (root / "escape").symlink_to(
        outside, target_is_directory=target_kind == "directory"
    )
    with pytest.raises(RunPromotionError, match="cached file escapes"):
        directory_bytes(root)


@pytest.mark.parametrize(
    "layout",
    ("files", "no_cache", "missing", "cache_escape", "staging_escape", "cache_alias"),
)
def test_transfer_space_counts_cross_boundary_links(
    tmp_path: Path, layout: str
) -> None:
    """Count shared files in both budgets and reject links that escape them."""
    space = TransferSpace(
        tmp_path / "copy",
        TransferLimits(staging_bytes=128, cache_bytes=64, connections=1),
    )
    if layout == "missing":
        space.root.rmdir()
    elif layout != "no_cache":
        space.cache.mkdir()
        payload = space.root / "weights.bin"
        payload.write_bytes(b"weights")
        (space.cache / "shared").hardlink_to(payload)
        (space.cache / "alias").symlink_to(space.cache / "shared")
        nested = space.cache / "nested"
        nested.mkdir()
        (nested / "more").write_bytes(b"abc")
        (space.cache / "directory-link").symlink_to(nested, target_is_directory=True)
        (space.cache / "missing-link").symlink_to(space.cache / "absent")
        if layout == "cache_escape":
            (space.cache / "escape").symlink_to(payload)
        elif layout == "staging_escape":
            (space.root / "escape").symlink_to(tmp_path / "outside")
        elif layout == "cache_alias":
            # A directory alias into staging must not hide files from the cache budget.
            space.cache.rename(space.root / "renamed")
            space.cache.symlink_to(space.root / "renamed", target_is_directory=True)
    if layout in {"cache_escape", "staging_escape", "cache_alias"}:
        with pytest.raises(RunPromotionError, match="cached file escapes"):
            space.check()
        return
    expected = directory_bytes(space.root), directory_bytes(space.cache)
    if layout == "missing":
        with pytest.raises(FileNotFoundError):
            space.check()
    else:
        space.check()
    assert (space.peak_bytes, space.peak_cache_bytes) == expected
    if layout == "files":
        assert expected == (10, 10)


def test_transfer_space_checks_capacity_and_preserves_source_files(
    tmp_path: Path,
) -> None:
    """Reject oversized work and remove only the copy's verified downloads."""
    limits = TransferLimits(staging_bytes=64, cache_bytes=32, connections=2)
    space = TransferSpace(tmp_path / "copy", limits)
    fetcher = RunFetcher(
        tmp_path,
        ArtifactStore(tmp_path),
        "https://example.test/code",
        cache_root=space.cache,
    )
    with pytest.raises(RunPromotionError, match="staging budget is insufficient"):
        space.check(40, 40)
    with pytest.raises(RunPromotionError, match="cache budget is insufficient"):
        space.check(33)
    (local,) = ArtifactStore(tmp_path).resolved_files({"original.bin": b"weights"})
    original = fetcher.path(local)
    remote = ResolvedFileRef(
        stored_at=StoredFile(
            snapshot=HuggingFaceStageResultSnapshotRef(
                repository="owner/copies", repo_type="dataset", commit="a" * 40
            ),
            path="weights.bin",
        ),
        bytes=7,
        sha256=local.sha256,
    )
    fetcher.store.downloads.write(remote, b"weights")
    cached = fetcher.store.downloads.path(remote)
    fetcher.remember_path(remote, cached)
    space.check()
    assert space.peak_bytes == space.peak_cache_bytes == 7
    space.check(25, reclaim=fetcher)
    assert cached.exists()
    space.check(26, reclaim=fetcher)
    assert remote not in fetcher._verified_paths
    with pytest.raises(RunPromotionError, match="cache budget is insufficient"):
        space.check(33, reclaim=fetcher)
    assert not cached.exists()
    assert original.read_bytes() == b"weights"
    assert fetcher.path(local) == original
    assert directory_bytes(space.root) == 0
    shared = RunFetcher(tmp_path, ArtifactStore(tmp_path), "")
    with pytest.raises(RunPromotionError, match="cleanup requires the copy's cache"):
        space.release(shared)


@pytest.mark.parametrize("provider", ("huggingface", "gcs"))
@pytest.mark.parametrize(
    "reply",
    (
        "valid",
        "failed",
        "wrong_host",
        "wrong_roots",
        "wrong_identity",
        "wrong_destination",
        "wrong_size",
        "wrong_path",
        "wrong_sources",
        "missing_host",
        "extra_host",
        "missing_root",
        "extra_root",
        "incomplete",
        "invalid_json",
    ),
)
def test_additional_publication_uses_a_separate_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reply: str, provider: str
) -> None:
    """Pass the exact copy request to a child and validate the returned hosts."""
    original = RunFile.at(
        stored_at=StoredFile(
            snapshot=GcsStageResultSnapshotRef(
                bucket="original", owner="owner", workspace="runs", revision="a" * 64
            ),
            path="run.yaml",
        ),
        sha256="b" * 64,
        bytes=8,
    )
    if provider == "huggingface":
        location = StoredFile(
            snapshot=HuggingFaceStageResultSnapshotRef(
                repository="owner/additional", repo_type="dataset", commit="c" * 40
            ),
            path="run.yaml",
        )
        host = HuggingFaceRepository(repository="owner/additional", repo_type="dataset")
    else:
        location = StoredFile(
            snapshot=GcsStageResultSnapshotRef(
                bucket="additional", owner="owner", workspace="runs", revision="c" * 64
            ),
            path="run.yaml",
        )
        host = GcsRepository(bucket="additional")
    copied = RunFile.at(
        stored_at=location, sha256=original.sha256, bytes=original.bytes
    )
    limits = TransferLimits(staging_bytes=2048, cache_bytes=1024, connections=2)
    calls = []

    def run(command, **kwargs):
        """Check process settings and return a controlled publication response."""
        request = json.loads(kwargs["input"])
        calls.append(request)
        assert command[-1] == "viper.execution._promotion_worker"
        assert kwargs["env"]["HF_HUB_DISABLE_XET"] == "1"
        assert kwargs["env"]["HF_HUB_DISABLE_TELEMETRY"] == "1"
        assert kwargs["cwd"] == tmp_path
        assert request["schema_version"] == 2
        assert request["inventory"]["schema_version"] == 1
        assert request["limits"] == limits.model_dump()
        assert request["inventory"]["roots"] == [original.model_dump(mode="json")]
        assert request["hosts"] == [host.model_dump(mode="json")]
        response = {
            "passed": True,
            "host": host.model_dump(mode="json"),
            "source_roots": [original.model_dump(mode="json")],
            "destination_roots": [copied.model_dump(mode="json")],
        }
        if reply == "wrong_host":
            response["host"][
                "repository" if provider == "huggingface" else "bucket"
            ] = "other"
        if reply == "wrong_roots":
            response["source_roots"] = []
        if reply == "wrong_identity":
            response["destination_roots"][0]["sha256"] = "d" * 64
        if reply == "wrong_destination":
            field = "repository" if provider == "huggingface" else "workspace"
            response["destination_roots"][0]["stored_at"][field] = "other"
        if reply == "wrong_size":
            response["destination_roots"][0]["bytes"] += 1
        if reply == "wrong_path":
            response["destination_roots"][0]["stored_at"]["path"] = "other.yaml"
        if reply == "wrong_sources":
            response["source_roots"][0]["sha256"] = "e" * 64
        if reply == "missing_root":
            response["destination_roots"] = []
        if reply == "extra_root":
            response["destination_roots"].append(copied.model_dump(mode="json"))
        if reply == "incomplete":
            response["passed"] = False
        publications = [response]
        if reply == "missing_host":
            publications = []
        if reply == "extra_host":
            publications.append(response)
        return cloud_api.subprocess.CompletedProcess(
            args=command,
            returncode=1 if reply == "failed" else 0,
            stdout="invalid"
            if reply == "invalid_json"
            else json.dumps({"publications": publications}),
            stderr="copy interrupted\n" if reply == "failed" else "",
        )

    monkeypatch.setattr(cloud_api.subprocess, "run", run)
    if reply == "valid":
        assert cloud_api.publish(
            original,
            ViperCloudDestination(owner="owner", workspace="runs"),
            root=tmp_path,
            hosts=(host,),
            limits=limits,
        ) == (copied,)
    else:
        message = (
            "copy interrupted" if reply == "failed" else "publication result is invalid"
        )
        with pytest.raises(RunPromotionError, match=message):
            cloud_api.publish(
                original,
                ViperCloudDestination(owner="owner", workspace="runs"),
                root=tmp_path,
                hosts=(host,),
                limits=limits,
            )
    assert len(calls) == 1


@pytest.mark.parametrize("budget, downloads", ((64, 2), (9, 3)))
def test_republication_retains_bounded_destination_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, budget: int, downloads: int
) -> None:
    """Reuse compared files, evict under pressure, and recheck in a fresh reader."""
    space = TransferSpace(
        tmp_path / "copy",
        TransferLimits(staging_bytes=128, cache_bytes=budget, connections=2),
    )
    store = ArtifactStore(tmp_path)
    payloads = {"a.bin": b"weights", "b.bin": b"another"}
    source = store.snapshot(payloads)
    api = MemoryHub(tmp_path / "hub")
    host = HuggingFaceRepository(repository="owner/additional", repo_type="dataset")
    provider = HuggingFaceProvider(
        tmp_path, host.repository, "dataset", api=cast(Any, api)
    )
    monkeypatch.setattr(provider, "_download", api.download)
    cloud = ViperCloud(tmp_path, host, provider=provider)
    monkeypatch.setattr(ViperCloud, "for_reference", lambda *_: cloud)
    calls = []

    def respond(request: hub_http.Request) -> hub_http.Response:
        """Count payload transfers separately from manifest reads."""
        calls.append(request.url.path)
        return api.response(request)

    client = hub_http.Client(transport=hub_http.MockTransport(respond))
    monkeypatch.setattr("viper.huggingface.get_session", lambda: client)
    destination = ViperCloudDestination(owner="owner", workspace="models")
    source_reader = RunFetcher(tmp_path, store, "", cache_root=space.cache / "source")
    # The comparison keeps its source readable, while this destination namespace
    # has no resident originals that could bypass the remote-only cache exercise.
    destination_store = ArtifactStore(tmp_path, store=".viper/destination-store")
    reader = RunFetcher(
        tmp_path, destination_store, "", cache_root=space.cache / "destination"
    )
    with (
        client,
        PublicationJournal(
            tmp_path / "progress.json", "a" * 64, cloud, destination
        ) as journal,
    ):
        members = tuple(snapshot_file(path, raw) for path, raw in payloads.items())
        copy = journal.publish(
            SnapshotInventory(source=source, source_files=members), dict(payloads)
        )
        assert copy.published is not None
        refs = [resolve_snapshot_file_ref(copy.published, member) for member in members]
        calls.clear()
        for reference in (*refs, refs[0]):
            if reference not in reader._verified_paths:
                space.check(reference.bytes, reclaim=reader)
            assert (
                reader.path(reference).read_bytes()
                == payloads[reference.stored_at.path]
            )
            space.check()
        assert sum(path.endswith(".bin") for path in calls) == downloads
        assert space.peak_cache_bytes <= budget
        cached = reader.path(refs[0])
        corrupt_cached_file(cached, b"changed")
        fresh = RunFetcher(
            tmp_path, destination_store, "", cache_root=reader.cache_root
        )
        assert fresh.path(refs[0]).read_bytes() == b"weights"
        assert sum(path.endswith(".bin") for path in calls) == downloads + 1
        space.release(reader)
        assert all(
            source_reader.path(ref).is_file() for ref in store.resolved_files(payloads)
        )


def test_hub_discovery_recovers_concurrent_append(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pin reads and preserve another publisher's write during a conflict."""
    api = MemoryHub(tmp_path / "cache")
    a = HuggingFaceProvider(tmp_path, "owner/copies", "dataset", api=cast(Any, api))
    b = HuggingFaceProvider(tmp_path, "owner/copies", "dataset", api=cast(Any, api))
    for provider in (a, b):
        monkeypatch.setattr(provider, "_download", api.download)
    destination = ViperCloudDestination(owner="owner", workspace="models")
    other = ViperCloudDestination(owner="owner", workspace="other")
    first = "snapshots/source/copies/a.json"
    second = "snapshots/source/copies/b.json"
    assert a.read_discovery(destination, first) is None
    assert list(b.iter_discovery(destination, "snapshots")) == []
    create = api.create_commit
    competed = False

    def concurrent(**kwargs: Any) -> Any:
        """Insert a competing writer before the first conditional commit."""
        nonlocal competed
        if not competed:
            competed = True
            create(
                operations=[
                    CommitOperationAdd(
                        path_in_repo=f"viper/owner/models/discovery/{second}",
                        path_or_fileobj=BytesIO(b"second"),
                    )
                ],
                commit_message="Competing publication",
            )
        return create(**kwargs)

    monkeypatch.setattr(api, "create_commit", concurrent)
    a.write_discovery(destination, first, b"first")
    assert competed
    head = api.head
    b.write_discovery(destination, first, b"first")
    assert api.head == head
    assert b.read_discovery(destination, first) == b"first"
    assert a.read_discovery(destination, second) == b"second"
    assert list(a.iter_discovery(destination, "snapshots")) == [first, second]
    assert a.read_discovery(other, first) is None
    with pytest.raises(ViperCloudError, match="different bytes"):
        b.write_discovery(destination, first, b"changed")
    assert api.head == head
    with pytest.raises(ValueError):
        b.read_discovery(destination, "../manifest.json")
    monkeypatch.setattr(
        api, "get_paths_info", Mock(side_effect=hub_http_error("denied", 403))
    )
    with pytest.raises(HfHubHTTPError):
        a.read_discovery(destination, first)


def test_hub_connection_failure_uses_sealed_alternate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Recover an exact reference after a native HTTPX connection error."""
    api = MemoryHub(tmp_path / "cache")
    provider = HuggingFaceProvider(
        tmp_path, "owner/copies", "dataset", api=cast(Any, api)
    )
    monkeypatch.setattr(provider, "_download", api.download)
    repository = HuggingFaceRepository(repository="owner/copies", repo_type="dataset")
    cloud = ViperCloud(tmp_path, repository, provider=provider)
    primary = ViperCloudDestination(owner="owner", workspace="primary")
    backup = ViperCloudDestination(owner="owner", workspace="backup")
    original, members = cloud.publish(primary, {"weights.bin": b"weights"})
    copied, _ = cloud.publish(backup, {"weights.bin": b"weights"})
    assert isinstance(original, HuggingFaceStageResultSnapshotRef)
    assert isinstance(copied, HuggingFaceStageResultSnapshotRef)
    copy = SnapshotCopy(
        source=original,
        source_files=members,
        expected=RevisionManifest(
            owner=backup.owner,
            workspace=backup.workspace,
            revision=manifest_revision(members),
            files=members,
        ),
        dependencies_sha256="0" * 64,
        previous_head=None,
        published=copied,
    )
    register_copy(cloud, primary, copy)
    target = PublicationTarget(repository=repository, destination=primary)
    monkeypatch.setattr(ViperCloud, "for_target", classmethod(lambda *args: cloud))
    provider.stream_files = True
    requests = []

    def respond(request: hub_http.Request) -> hub_http.Response:
        """Fail only the original payload transfer."""
        requests.append(request.url.path)
        if f"/resolve/{original.commit}/files/weights.bin" in request.url.path:
            raise hub_http.ConnectError("primary unavailable", request=request)
        return api.response(request)

    with hub_http.Client(transport=hub_http.MockTransport(respond)) as client:
        monkeypatch.setattr("viper.huggingface.get_session", lambda: client)
        store = ArtifactStore(tmp_path, targets=(target,))
        assert store.read(resolve_snapshot_file_ref(original, members[0])) == b"weights"
    assert len(requests) == 2


def test_hub_fetch_rejects_file_inherited_from_another_revision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An inherited Hub file is not a member of a later disjoint publication."""
    api = MemoryHub(tmp_path / "cache")
    provider = HuggingFaceProvider(
        tmp_path, "owner/copies", "dataset", api=cast(Any, api)
    )
    monkeypatch.setattr(provider, "_download", api.download)
    destination = ViperCloudDestination(owner="owner", workspace="models")
    earlier, members = provider.publish(destination, {"a.bin": b"weights"})
    later, _ = provider.publish(destination, {"b.bin": b"other"})
    assert isinstance(later, HuggingFaceStageResultSnapshotRef)
    assert "files/a.bin" in api.commits[later.commit]
    assert provider.fetch(snapshot_location(earlier, "a.bin")) == b"weights"
    inherited = snapshot_location(later, "a.bin")
    with pytest.raises(ViperCloudError, match="sealed"):
        provider.fetch(inherited)
    with pytest.raises(ViperCloudError, match="sealed"):
        provider.fetch_to_path(inherited, members[0], tmp_path / "restored.bin")
    with pytest.raises(ViperCloudError, match="sealed"):
        provider.verify_file(inherited, members[0])
    assert not (tmp_path / "restored.bin").exists()


def test_hub_verification_rejects_changed_identity_and_payload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reject changed sealed identity and changed destination bytes."""
    api = MemoryHub(tmp_path / "cache")
    provider = HuggingFaceProvider(
        tmp_path, "owner/copies", "dataset", api=cast(Any, api)
    )
    monkeypatch.setattr(provider, "_download", api.download)
    payload = b"unique verification fixture"
    snapshot, (identity,) = provider.publish(
        ViperCloudDestination(owner="owner", workspace="models"),
        {"weights.bin": payload},
    )
    location = snapshot_location(snapshot, "weights.bin")
    provider.read_manifest(snapshot)
    assert isinstance(snapshot, HuggingFaceStageResultSnapshotRef)
    assert provider.verify_file(location, identity) == snapshot.commit

    with pytest.raises(ViperCloudError, match="identity changed"):
        provider.verify_file(location, identity.model_copy(update={"sha256": "0" * 64}))

    api.commits[snapshot.commit]["files/weights.bin"] = b"X" * len(payload)
    with pytest.raises(ViperCloudError, match="identity changed"):
        provider.verify_file(location, identity)


def test_hub_manifest_does_not_collide_with_payload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Preserve a payload named manifest.json inside the commit's files directory."""
    api = MemoryHub(tmp_path / "cache")
    provider = HuggingFaceProvider(
        tmp_path, "owner/copies", "dataset", api=cast(Any, api)
    )
    monkeypatch.setattr(provider, "_download", api.download)
    destination = ViperCloudDestination(owner="owner", workspace="models")
    snapshot, files = provider.publish(destination, {"manifest.json": b"payload"})
    assert isinstance(snapshot, HuggingFaceStageResultSnapshotRef)
    assert set(api.commits[snapshot.commit]) == {"manifest.json", "files/manifest.json"}
    assert provider.list_files(snapshot) == files
    assert provider.fetch(snapshot_location(snapshot, "manifest.json")) == b"payload"


class _PublicDataset(MemoryHub):
    """Expose the managed dataset metadata and record conditional commits."""

    def __init__(self, cache: Path) -> None:
        super().__init__(cache)
        self.parents: list[str] = []
        self.metadata = dict(id="owner/data", author="owner", private=False)
        self.creation = Mock()

    def create_repo(self, **kwargs: Any) -> None:
        """Observe explicit creation without contacting the Hub."""
        self.creation(**kwargs)

    def repo_info(self, *args: Any, **kwargs: Any) -> SimpleNamespace:
        """List inherited paths at the current head."""
        return SimpleNamespace(
            **self.metadata,
            sha=self.head,
            siblings=[SimpleNamespace(rfilename=p) for p in self.commits[self.head]],
        )

    def create_commit(self, **kwargs: Any) -> SimpleNamespace:
        """Require the same parent condition for payload and discovery."""
        self.parents.append(kwargs["parent_commit"])
        return super().create_commit(**kwargs)


def _managed_hub(root: Path, api: _PublicDataset) -> HuggingFaceProvider:
    return HuggingFaceProvider(
        root,
        "owner/data",
        "dataset",
        token="scoped",
        approved_repository="owner/data",
        api=cast(Any, api),
    )


def _write_payload(
    provider: HuggingFaceProvider, parent: str | None, raw: bytes = b"x"
):
    files = (snapshot_file("a", b"x"),)
    return provider.publish_revision(
        destination=ViperCloudDestination(owner="owner", workspace="models"),
        revision=manifest_revision(files),
        sources={"a": raw},
        files=files,
        parent_commit=parent,
    )


def test_token(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Require an explicit token and use it for pinned downloads too."""
    monkeypatch.setenv("HF_TOKEN", "ambient")
    for token in (None, "", " "):
        with pytest.raises(ViperCloudError, match="token"):
            HuggingFaceProvider(
                tmp_path,
                "owner/data",
                "dataset",
                approved_repository="owner/data",
                token=token,
            )
    provider = HuggingFaceProvider(
        tmp_path,
        "owner/data",
        "dataset",
        approved_repository="owner/data",
        token="scoped",
    )
    assert provider.api.token == "scoped"
    download = Mock(return_value=str(tmp_path / "cached"))
    monkeypatch.setattr("viper.huggingface.hf_hub_download", download)
    api = _PublicDataset(tmp_path / "cache")
    snapshot = _write_payload(_managed_hub(tmp_path, api), api.head)
    provider._download(StoredFile(snapshot=snapshot, path="manifest.json"))
    assert download.call_args.kwargs["token"] == "scoped"
    assert b"scoped" not in canonical_json_bytes(snapshot)
    assert b"scoped" not in api.commits[api.head]["manifest.json"]


@pytest.mark.parametrize(
    "fault",
    [
        "type",
        "owner",
        "unapproved",
        "redirect",
        "private",
        "gated",
        "oversized",
        "operations",
        "inherited",
        "collision",
        "private_path",
        "bytes",
        "parent",
    ],
)
def test_target_rejects(tmp_path: Path, fault: str) -> None:
    """A rejected managed publication cannot create a repository or upload."""
    api = _PublicDataset(tmp_path / "cache")
    if fault == "private":
        api.metadata["private"] = True
    elif fault == "gated":
        api.metadata["gated"] = "manual"
    elif fault == "owner":
        api.metadata["author"] = "other"
    elif fault == "redirect":
        api.metadata["id"] = "other/data"
    elif fault == "inherited":
        api.commits[api.head] = {f"files/b{i}": b"" for i in range(10_000)}
    with pytest.raises(ViperCloudError):
        provider = HuggingFaceProvider(
            tmp_path,
            "owner/data",
            "model" if fault == "type" else "dataset",
            token="scoped",
            api=cast(Any, api),
            approved_repository=None if fault == "unapproved" else "owner/data",
        )
        if fault == "oversized":
            provider.preflight(
                (snapshot_file("a", b"").model_copy(update={"bytes": 200_000_000_001}),)
            )
        elif fault == "operations":
            provider.preflight(tuple(snapshot_file(f"{i:03}", b"") for i in range(100)))
        elif fault == "collision":
            provider.preflight((snapshot_file("a", b""), snapshot_file("a/b", b"")))
        elif fault == "private_path":
            provider.preflight((snapshot_file(".git/config", b""),))
        _write_payload(
            provider,
            None if fault == "parent" else api.head,
            b"y" if fault == "bytes" else b"x",
        )
    assert not api.parents
    api.creation.assert_not_called()


def test_new_hub_dataset_is_explicitly_public(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only an actual 404 permits creation, followed by a fresh metadata check."""
    api = _PublicDataset(tmp_path / "cache")
    info = api.repo_info()
    missing = RepositoryNotFoundError(
        "missing", response=hub_http_error("404", 404).response
    )
    monkeypatch.setattr(api, "repo_info", Mock(side_effect=[missing, info]))
    provider = _managed_hub(tmp_path, api)
    assert provider.publication_head() == api.head
    api.creation.assert_called_once_with(
        repo_id="owner/data", repo_type="dataset", private=False, exist_ok=False
    )


@pytest.mark.parametrize("case", ["lost", "stale", "multiple", "unreachable"])
def test_publish_recovers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """Scan only the pinned interval and never guess an ambiguous outcome."""
    api = _PublicDataset(tmp_path / "cache")
    provider = _managed_hub(tmp_path, api)
    monkeypatch.setattr(provider, "_download", api.download)
    files = (snapshot_file("a", b"x"),)
    expected = RevisionManifest(
        owner="owner",
        workspace="models",
        revision=manifest_revision(files),
        files=files,
    )
    previous = provider.publication_head()
    if case == "stale":
        provider.write_discovery(
            ViperCloudDestination(owner="owner", workspace="models"), "x", b"value"
        )
        with pytest.raises(HfHubHTTPError):
            _write_payload(provider, previous)
        head = provider.publication_head()
        assert provider.recover_publication(expected, previous, head=head) is None
        _write_payload(provider, head)
        assert api.parents == [previous, previous, head]
        return
    api.fail_after_commit = True
    with pytest.raises(ConnectionError):
        _write_payload(provider, previous)
    if case == "multiple":
        _write_payload(provider, api.head)
    if case == "unreachable":
        previous = "f" * 40
    if case == "lost":
        recovered = provider.recover_publication(expected, previous, head=api.head)
        assert recovered is not None and recovered.commit == api.head
        assert api.parents == [previous]
    else:
        with pytest.raises(ViperCloudError, match="unresolved"):
            provider.recover_publication(expected, previous, head=api.head)


def test_hub_serializes_discovery_with_payload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two provider instances must share the same repository lock."""
    api = _PublicDataset(tmp_path / "cache")
    a, b = _managed_hub(tmp_path, api), _managed_hub(tmp_path, api)
    entered, release, started = Event(), Event(), Event()
    commit = api.create_commit

    def pause(**kwargs: Any):
        entered.set()
        assert release.wait(5)
        return commit(**kwargs)

    def discover():
        started.set()
        b.write_discovery(
            ViperCloudDestination(owner="owner", workspace="models"),
            "snapshot",
            b"value",
        )

    monkeypatch.setattr(api, "create_commit", pause)
    info = Mock(wraps=api.repo_info)
    monkeypatch.setattr(api, "repo_info", info)
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(_write_payload, a, api.head)
        try:
            assert entered.wait(5)
            second = pool.submit(discover)
            assert started.wait(5)
            with pytest.raises(TimeoutError):
                second.result(timeout=0.1)
            assert info.call_count == 1
        finally:
            release.set()
        snapshot = first.result()
        second.result()
    assert api.parents == ["0" * 40, snapshot.commit]


def test_rate_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Exercise the actual SDK against a 429 with no network or retry sleep."""
    provider = HuggingFaceProvider(
        tmp_path,
        "owner/data",
        "dataset",
        approved_repository="owner/data",
        token="scoped",
    )

    def reject(request: hub_http.Request) -> hub_http.Response:
        assert request.headers["authorization"] == "Bearer scoped"
        return hub_http.Response(429, headers={"Retry-After": "25"})

    with hub_http.Client(transport=hub_http.MockTransport(reject)) as client:
        monkeypatch.setattr("huggingface_hub.utils._http._GLOBAL_CLIENT", client)
        monkeypatch.setattr(
            "viper.huggingface.time.sleep", Mock(side_effect=AssertionError)
        )
        with pytest.raises(CloudRateLimitError) as caught:
            provider.publication_head()
        assert caught.value.retry_after == 26
        assert client.event_hooks["response"] == []


def test_hub_regional_worker_rejects_ambient_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Omitting both managed arguments must never authorize regional writes."""
    api = _PublicDataset(tmp_path / "cache")
    monkeypatch.setenv("VIPER_HF_REPOSITORY", "owner/data")
    monkeypatch.setenv("HF_TOKEN", "ambient")
    provider = HuggingFaceProvider(
        tmp_path, "owner/data", "dataset", api=cast(Any, api)
    )
    with pytest.raises(ViperCloudError, match="approval"):
        provider.publication_head()
    api.creation.assert_not_called()


def test_hub_migration_defers_commit_quota(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The copy process must not wait for a quota reset."""
    api = _PublicDataset(tmp_path / "cache")
    provider = HuggingFaceProvider(
        tmp_path, "owner/data", "dataset", api=cast(Any, api)
    )
    monkeypatch.setattr("viper.huggingface._configure_transfer_network", Mock())
    provider.configure_transfer(tmp_path / "transfer", 1)
    limited = Mock(side_effect=hub_http_error("quota", 429))
    monkeypatch.setattr(api, "create_commit", limited)
    monkeypatch.setattr(
        "viper.huggingface.time.sleep", Mock(side_effect=AssertionError)
    )
    with pytest.raises(CloudRateLimitError) as caught:
        _write_payload(provider, api.head)
    assert caught.value.retry_after == 3601
    limited.assert_called_once()
