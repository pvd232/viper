"""Tests for repository-local immutable output publication."""

import hashlib
import shutil
from collections.abc import Iterator, Mapping
from io import BufferedReader
from pathlib import Path

import pytest
from pydantic import HttpUrl, ValidationError

from tests.test_verification_acceptance import (
    build_benchmark_fixture,
    build_complete_fixture,
)
from viper import execution
from viper._cloud import (
    GcsRepository,
    SnapshotInventory,
    SnapshotSources,
    ViperCloudError,
    ViperCloudProvider,
    manifest_revision,
)
from viper._schema import SHA256, RelPath
from viper._source import RunFetcher, run_git
from viper._verification.storage import (
    read_resolved_file,
    read_snapshot_file,
    verify_resolved_file_bytes,
)
from viper.artifact_values import ResolvedBundleArtifact, ResolvedSingleFileArtifact
from viper.cloud import ViperCloud
from viper.evidence import VerificationError
from viper.execution._publication import persist_terminal_reference
from viper.execution._restore import (
    _IndexedFile,
    _plan_files,
    _PlannedFile,
    _restore_files,
    read_local_benchmark_terminal,
)
from viper.execution.errors import RestoreError, RunError
from viper.gcs import GcsProgressEvent
from viper.ids import HumanId
from viper.references import (
    CloudFileRef,
    CloudStageResultSnapshotRef,
    GcsFileRef,
    GcsStageResultSnapshotRef,
    GitFileRef,
    HuggingFaceFileRef,
    LocalFileRef,
    LocalStageResultSnapshotRef,
    ResolvedBenchmarkResultRef,
    ResolvedFileRef,
    RunPlanRef,
    RunResultRef,
    SnapshotFileRef,
)
from viper.restoration import ArtifactRestoreSelector
from viper.runs import RunPlan, RunResult
from viper.serialization import parse_yaml_bytes, serialize_document
from viper.storage import (
    LocalArtifactStore,
    LocalSnapshotPublisher,
    LocalStorageDestination,
    LocalStoreError,
    PublicationSource,
    StorageConfigurationError,
    StorageSettings,
    ViperCloudDestination,
    ViperCloudSnapshotPublisher,
    _gcs_progress_sink,
    bind_run_destination,
    create_snapshot_publisher,
    load_storage_settings,
    publish_resolved_files,
)

RUN_ID = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
CONSUMER_REPOSITORY = "https://example.com/consumer.git"


def _restore_file(path: str) -> ResolvedFileRef:
    """Create one immutable file reference for restore-planner tests."""
    payload = path.encode()
    return ResolvedFileRef(
        sha256=hashlib.sha256(payload).hexdigest(),
        bytes=len(payload),
        stored_at=LocalFileRef(
            workspace=Path("/workspace"),
            commit="a" * 64,
            path=path,
        ),
    )


def _install_remote_bytes(
    monkeypatch: pytest.MonkeyPatch,
    payload: bytes,
    fetches: list[HuggingFaceFileRef],
    reference: ResolvedFileRef,
) -> None:
    """Route one complete immutable HF inventory through a fake cloud facade."""
    identity = SnapshotFileRef(
        path=reference.stored_at.path,
        sha256=reference.sha256,
        bytes=reference.bytes,
    )

    class _Remote:
        """Implement the inventory and verified-path facade used by storage."""

        provider = object()

        def fetch(self, location: HuggingFaceFileRef) -> bytes:
            """Return the selected payload and record its transport request."""
            fetches.append(location)
            return payload

        def list_files(
            self, snapshot: CloudStageResultSnapshotRef
        ) -> tuple[SnapshotFileRef, ...]:
            """Expose the complete identity expected by the selected reference."""
            return (identity,)

        def fetch_to_path(self, selected: ResolvedFileRef, destination: Path) -> Path:
            """Verify bytes before satisfying the cloud path-transfer contract."""
            assert isinstance(selected.stored_at, HuggingFaceFileRef)
            raw = verify_resolved_file_bytes(selected, self.fetch(selected.stored_at))
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(raw)
            return destination

    remote = _Remote()
    monkeypatch.setattr(
        ViperCloud,
        "for_reference",
        classmethod(lambda cls, root, selected: remote),
    )


def _saved_terminal(root: Path) -> Path:
    """Write a canonical terminal and register its pinned plan."""
    result, documents, _ = build_complete_fixture()
    return _save_terminal(root, result, documents.fetch(result.spec.stored_at))


def _save_terminal(root: Path, result: RunResult, plan_raw: bytes) -> Path:
    """Save a terminal without registering its own publication."""
    plan_path = result.spec.stored_at.path
    store = LocalArtifactStore(root)
    (plan_ref,) = store.resolved_files({plan_path: plan_raw})
    terminal = root / plan_path.replace("/spec.yaml", "/resolved.yaml")
    terminal.parent.mkdir(parents=True)
    terminal.write_bytes(
        serialize_document(
            result.model_copy(
                update={
                    "spec": RunPlanRef(
                        sha256=plan_ref.sha256,
                        bytes=plan_ref.bytes,
                        stored_at=plan_ref.stored_at,
                    )
                }
            )
        )
    )
    return terminal


def test_resolve_run_reference_identifies_local_terminal_bytes(tmp_path: Path) -> None:
    """Recover the registered original without manufacturing another publication."""
    terminal = _saved_terminal(tmp_path)
    store = LocalArtifactStore(tmp_path)
    relative = terminal.relative_to(tmp_path).as_posix()
    (published,) = store.resolved_files({relative: terminal.read_bytes()})
    reference = execution.resolve_run_reference(tmp_path, terminal)
    assert reference == RunResultRef(
        sha256=published.sha256, bytes=published.bytes, stored_at=published.stored_at
    )
    assert store.read(reference) == terminal.read_bytes()


def test_resolve_run_reference_rejects_unregistered_or_relocated_terminal(
    tmp_path: Path,
) -> None:
    """Reject unregistered bytes and registered bytes at another run address."""
    terminal = _saved_terminal(tmp_path)
    store = LocalArtifactStore(tmp_path)
    with pytest.raises(RestoreError, match="no exact registered inventory"):
        execution.resolve_run_reference(tmp_path, terminal)
    other = tmp_path / "other/resolved.yaml"
    other.parent.mkdir()
    other.write_bytes(terminal.read_bytes())
    store.resolved_files({other.relative_to(tmp_path).as_posix(): other.read_bytes()})
    with pytest.raises(RestoreError, match="path is not canonical"):
        execution.resolve_run_reference(tmp_path, other)


def test_benchmark_requires_canonical_registered_original(tmp_path: Path) -> None:
    """Require the registered benchmark at its canonical experiment path."""
    benchmark, run, documents = build_benchmark_fixture()
    plan_raw = documents.fetch(run.spec.stored_at)
    plan = RunPlan.model_validate(parse_yaml_bytes(plan_raw))
    terminal = _save_terminal(tmp_path, run, plan_raw)
    store = LocalArtifactStore(tmp_path)
    (run_ref,) = store.resolved_files(
        {terminal.relative_to(tmp_path).as_posix(): terminal.read_bytes()}
    )
    benchmark = benchmark.model_copy(
        update={
            "run": RunResultRef(
                sha256=run_ref.sha256, bytes=run_ref.bytes, stored_at=run_ref.stored_at
            )
        }
    )
    canonical = terminal.with_name("benchmark.result.yaml")
    raw = serialize_document(benchmark)
    canonical.write_bytes(raw)
    with pytest.raises(RestoreError, match="no exact registered inventory"):
        read_local_benchmark_terminal(tmp_path, canonical)
    (published,) = store.resolved_files(
        {canonical.relative_to(tmp_path).as_posix(): raw}
    )
    expected = ResolvedBenchmarkResultRef(
        sha256=published.sha256, bytes=published.bytes, stored_at=published.stored_at
    )
    assert read_local_benchmark_terminal(tmp_path, canonical) == (expected, benchmark)
    other = tmp_path / "benchmarks" / str(plan.benchmark_id) / canonical.name
    other.parent.mkdir(parents=True)
    other.write_bytes(raw)
    store.resolved_files({other.relative_to(tmp_path).as_posix(): raw})
    with pytest.raises(RestoreError, match="path is not canonical"):
        read_local_benchmark_terminal(tmp_path, other)


def _cloud_terminal(root: Path, terminal: Path) -> RunResultRef:
    """Register one cloud original and its checked local materialization."""
    raw = terminal.read_bytes()
    member = SnapshotFileRef(
        path=terminal.relative_to(root).as_posix(),
        sha256=hashlib.sha256(raw).hexdigest(),
        bytes=len(raw),
    )
    source = GcsStageResultSnapshotRef(
        bucket="test-bucket",
        prefix="viper",
        owner="machina",
        workspace="models",
        revision="a" * 64,
    )
    store = LocalArtifactStore(root)
    store.registry.register_snapshot(
        SnapshotSources(
            inventory=SnapshotInventory(source=source, source_files=(member,))
        )
    )
    store.registry.record_materialization(source, member, terminal, custody="external")
    return RunResultRef(
        sha256=member.sha256,
        bytes=member.bytes,
        stored_at=GcsFileRef(
            bucket=source.bucket,
            prefix=source.prefix,
            owner=source.owner,
            workspace=source.workspace,
            revision=source.revision,
            path=member.path,
        ),
    )


def test_resolve_run_reference_prefers_adjacent_cloud_pointer(tmp_path: Path) -> None:
    """Recover the original cloud address through its registered local backing."""
    terminal = _saved_terminal(tmp_path)
    reference = _cloud_terminal(tmp_path, terminal)
    sidecar = persist_terminal_reference(terminal, reference)
    assert sidecar == terminal.with_name("resolved.ref.yaml")
    assert execution.resolve_run_reference(tmp_path, terminal) == reference


def test_resolve_run_reference_rejects_stale_cloud_pointer(tmp_path: Path) -> None:
    """Reject a pointer that names a different original cloud revision."""
    terminal = _saved_terminal(tmp_path)
    reference = _cloud_terminal(tmp_path, terminal)
    reference = reference.model_copy(
        update={
            "stored_at": reference.stored_at.model_copy(update={"revision": "b" * 64})
        }
    )
    persist_terminal_reference(terminal, reference)
    with pytest.raises(RestoreError, match="no exact registered inventory"):
        execution.resolve_run_reference(tmp_path, terminal)


def test_resolve_run_reference_rejects_symlink_sidecar(tmp_path: Path) -> None:
    """Reject an indirect reference path before reading the linked file."""
    terminal = _saved_terminal(tmp_path)
    reference = _cloud_terminal(tmp_path, terminal)
    other = tmp_path / "ref.yaml"
    other.write_bytes(serialize_document(reference))
    terminal.with_name("resolved.ref.yaml").symlink_to(other)
    with pytest.raises(RestoreError, match="invalid"):
        execution.resolve_run_reference(tmp_path, terminal)


def test_terminal_reference_rejects_an_unverified_replacement(tmp_path: Path) -> None:
    """Require callers to verify a saved terminal ref before advancing it."""
    terminal = tmp_path / "runs/example/resolved.yaml"
    terminal.parent.mkdir(parents=True)
    terminal.write_bytes(b"status: failed\n")
    failed = RunResultRef(
        sha256=hashlib.sha256(terminal.read_bytes()).hexdigest(),
        bytes=terminal.stat().st_size,
        stored_at=GcsFileRef(
            bucket="test-bucket",
            prefix="viper",
            owner="machina",
            workspace="models",
            revision="a" * 64,
            path="runs/example/resolved.yaml",
        ),
    )
    persist_terminal_reference(terminal, failed)
    succeeded = failed.model_copy(
        update={
            "sha256": "b" * 64,
            "stored_at": failed.stored_at.model_copy(update={"revision": "c" * 64}),
        }
    )

    with pytest.raises(RunError, match="terminal cloud reference differs"):
        persist_terminal_reference(terminal, succeeded)


def _git_origin(
    root: Path, files: Mapping[str, bytes], *, object_format: str = "sha1"
) -> str:
    """Create real commit and tree objects for a fake local Git transport."""
    root.mkdir()
    run_git(root, "init", "--quiet", f"--object-format={object_format}")
    for relative, raw in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
    run_git(root, "add", ".")
    run_git(
        root,
        "-c",
        "user.name=Viper tests",
        "-c",
        "user.email=viper@example.com",
        "commit",
        "--quiet",
        "-m",
        "source",
    )
    return run_git(root, "rev-parse", "HEAD").decode().strip()


def _read_git_origin(origin: Path, location: GitFileRef, checkout: Path) -> bytes:
    """Clone the local fixture when necessary, then read its exact pinned file."""
    if not checkout.exists():
        checkout.parent.mkdir(parents=True, exist_ok=True)
        run_git(origin, "clone", "--quiet", str(origin), str(checkout))
    return run_git(checkout, "show", f"{location.commit}:{location.path}")


def test_run_fetcher_reuses_one_external_git_file_within_an_execution(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fetch each immutable external Git file once per RunFetcher."""
    origin = tmp_path / "origin"
    relative = "src/producer/loader.py"
    commit = _git_origin(origin, {relative: b"source"})
    reference = GitFileRef(
        repository=HttpUrl("https://example.com/producer.git"),
        commit=commit,
        path=relative,
    )
    fetched: list[GitFileRef] = []

    def fetch(location: GitFileRef, *, checkout: Path) -> bytes:
        fetched.append(location)
        return _read_git_origin(origin, location, checkout)

    monkeypatch.setattr("viper._source.fetch_git_file_bytes", fetch)
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    with RunFetcher(
        consumer, LocalArtifactStore(consumer), CONSUMER_REPOSITORY
    ) as fetcher:
        assert fetcher(reference) == b"source"
        with monkeypatch.context() as context:
            context.setattr(
                "viper._verified_cache.tempfile.mkstemp",
                lambda *args, **kwargs: pytest.fail(
                    "valid cached source was saved again"
                ),
            )
            assert fetcher(reference) == b"source"
    assert fetched == [reference]


def test_run_fetcher_does_not_retain_an_external_git_file_over_its_budget(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fetch again after eviction when the payload exceeded the in-memory budget."""
    origin = tmp_path / "origin"
    raw = b"checkpoint"
    relative = "artifacts/model.bin"
    commit = _git_origin(origin, {relative: raw})
    reference = GitFileRef(
        repository=HttpUrl("https://example.com/producer.git"),
        commit=commit,
        path=relative,
    )
    fetched: list[GitFileRef] = []

    def fetch(location: GitFileRef, *, checkout: Path) -> bytes:
        fetched.append(location)
        return _read_git_origin(origin, location, checkout)

    monkeypatch.setattr("viper._source.fetch_git_file_bytes", fetch)
    monkeypatch.setattr("viper._source._MAX_EXTERNAL_GIT_CACHE_BYTES", 5)
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    store = LocalArtifactStore(consumer)
    resolved = ResolvedFileRef(
        stored_at=reference, sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw)
    )
    with RunFetcher(consumer, store, CONSUMER_REPOSITORY) as fetcher:
        assert fetcher(reference) == raw
        store.resolve(resolved).unlink()
        assert fetcher(reference) == raw
    assert fetched == [reference, reference]


def test_run_fetcher_reuses_one_checkout_for_files_from_the_same_commit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Share a Git checkout, then reuse proved content in a new fetcher."""
    origin = tmp_path / "origin"
    paths = ("src/producer/loader.py", "src/producer/model.py")
    files = {path: path.encode() for path in paths}
    commit = _git_origin(origin, files)
    references = tuple(
        GitFileRef(
            repository=HttpUrl("https://example.com/producer.git"),
            commit=commit,
            path=path,
        )
        for path in paths
    )
    checkouts: list[Path] = []

    def fetch(location: GitFileRef, *, checkout: Path) -> bytes:
        checkouts.append(checkout)
        return _read_git_origin(origin, location, checkout)

    monkeypatch.setattr("viper._source.fetch_git_file_bytes", fetch)
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    with RunFetcher(
        consumer, LocalArtifactStore(consumer), CONSUMER_REPOSITORY
    ) as fetcher:
        assert [fetcher(reference) for reference in references] == list(files.values())
    assert len(checkouts) == 2
    assert checkouts[0] == checkouts[1]
    with RunFetcher(
        consumer, LocalArtifactStore(consumer), CONSUMER_REPOSITORY
    ) as second:
        assert second(references[0]) == files[paths[0]]
    assert len(checkouts) == 2
    assert checkouts[0].is_relative_to(consumer / ".viper/cache/git-checkouts")


@pytest.mark.parametrize("object_format", ["sha1", "sha256"])
@pytest.mark.parametrize("raw", [b"", b"NEW_CODE\n"])
def test_run_fetcher_uses_only_proven_git_bytes_after_checkout_is_removed(
    tmp_path: Path, object_format: str, raw: bytes
) -> None:
    """A durable Git proof preserves offline access without trusting another hash."""
    root = tmp_path / "source"
    relative = "src/nested module.py"
    commit = _git_origin(
        root, {"a.py": b"other", relative: raw}, object_format=object_format
    )
    location = GitFileRef(
        repository="https://example.com/source.git", commit=commit, path=relative
    )
    reference = ResolvedFileRef(
        stored_at=location, sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw)
    )
    store = LocalArtifactStore(root)
    with RunFetcher(root, store, str(location.repository)) as fetcher:
        assert fetcher.read(reference) == raw
    shutil.rmtree(root / ".git")
    unrelated = b"OLD_CODE\n"
    stale = reference.model_copy(
        update={
            "sha256": hashlib.sha256(unrelated).hexdigest(),
            "bytes": len(unrelated),
        }
    )
    other = store.resolved_files({"unrelated/source.py": unrelated})[0]
    with RunFetcher(root, store, str(location.repository)) as offline:
        assert offline(location) == raw
        assert offline.path(reference).read_bytes() == raw
        with pytest.raises(VerificationError):
            offline.read(stale)
        with pytest.raises(VerificationError):
            offline.path(stale)
        with pytest.raises(VerificationError):
            offline.remember_path(stale, store.resolve(other))
        assert offline(location) == raw
    assert store.registry.git_file_proof(location) is not None


def test_run_fetcher_reuses_verified_bytes_across_executions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Serve a second execution from the content-addressed workspace cache."""
    payload = b"resolved evidence"
    location = HuggingFaceFileRef(
        repository="example/evidence",
        commit="a" * 40,
        path="runs/example/resolved.yaml",
        repo_type="dataset",
    )
    reference = ResolvedFileRef(
        sha256=hashlib.sha256(payload).hexdigest(),
        bytes=len(payload),
        stored_at=location,
    )
    fetches: list[HuggingFaceFileRef] = []

    _install_remote_bytes(monkeypatch, payload, fetches, reference)
    store = LocalArtifactStore(tmp_path)

    assert (
        read_resolved_file(
            reference,
            fetcher=RunFetcher(tmp_path, store, CONSUMER_REPOSITORY),
        )
        == payload
    )
    assert (
        read_resolved_file(
            reference,
            fetcher=RunFetcher(tmp_path, store, CONSUMER_REPOSITORY),
        )
        == payload
    )
    assert fetches == [location]


def test_run_fetcher_retains_cloud_service_across_files_and_snapshots(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Share manifest caches within a backend while separating buckets and prefixes."""
    created: list[tuple[str, str]] = []

    payload = b"verified file"

    class Remote:
        """Serve complete one-file revisions through a pooled cloud facade."""

        provider = object()

        def fetch(self, location: GcsFileRef) -> bytes:
            """Return the same verified bytes from the fixture's revisions."""
            return payload

        def list_files(
            self, snapshot: GcsStageResultSnapshotRef
        ) -> tuple[SnapshotFileRef, ...]:
            """Keep each immutable revision's declared member list truthful."""
            path = "other.bin" if snapshot.revision == "b" * 64 else "data.bin"
            return (
                SnapshotFileRef(
                    path=path,
                    sha256=hashlib.sha256(payload).hexdigest(),
                    bytes=len(payload),
                ),
            )

        def fetch_to_path(self, selected: ResolvedFileRef, destination: Path) -> Path:
            """Return a streamed path only after exact-file verification."""
            assert isinstance(selected.stored_at, GcsFileRef)
            raw = verify_resolved_file_bytes(selected, self.fetch(selected.stored_at))
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(raw)
            return destination

    def service(
        cls: type[ViperCloud],
        root: Path,
        reference: GcsFileRef | GcsStageResultSnapshotRef,
    ) -> Remote:
        """Count real facade construction independently of the selected revision."""
        created.append((reference.bucket, reference.prefix))
        return Remote()

    monkeypatch.setattr("viper._source.ViperCloud.for_reference", classmethod(service))
    monkeypatch.setattr("viper._source.ViperCloud.for_snapshot", classmethod(service))
    fetcher = RunFetcher(tmp_path, LocalArtifactStore(tmp_path), CONSUMER_REPOSITORY)
    location = GcsFileRef(
        bucket="first-bucket",
        prefix="viper",
        owner="machina",
        workspace="models",
        revision="a" * 64,
        path="data.bin",
    )
    assert fetcher(location) == b"verified file"
    assert (
        fetcher(location.model_copy(update={"path": "other.bin", "revision": "b" * 64}))
        == b"verified file"
    )
    snapshot = GcsStageResultSnapshotRef(
        bucket=location.bucket,
        prefix=location.prefix,
        owner=location.owner,
        workspace=location.workspace,
        revision=location.revision,
    )
    assert fetcher.list_snapshot_files(snapshot) == ("data.bin",)
    assert created == [("first-bucket", "viper")]
    fetcher(location.model_copy(update={"bucket": "second-bucket"}))
    fetcher(location.model_copy(update={"prefix": "separate"}))
    assert created == [
        ("first-bucket", "viper"),
        ("second-bucket", "viper"),
        ("first-bucket", "separate"),
    ]


@pytest.mark.parametrize("as_path", [False, True])
@pytest.mark.parametrize("payload", [b"evidence", b"short", b"Evidence"])
def test_run_fetcher_checks_download_once_before_caching(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    as_path: bool,
    payload: bytes,
) -> None:
    """Hash a valid download once and reject altered bytes before caching."""
    original = b"evidence"
    reference = ResolvedFileRef(
        sha256=hashlib.sha256(original).hexdigest(),
        bytes=len(original),
        stored_at=HuggingFaceFileRef(
            repository="example/evidence",
            repo_type="model",
            commit="a" * 40,
            path="evidence.bin",
        ),
    )
    fetcher = RunFetcher(tmp_path, LocalArtifactStore(tmp_path), CONSUMER_REPOSITORY)
    cache_path = (
        tmp_path / ".viper/store/objects" / reference.sha256[:2] / reference.sha256
    )
    sha256 = hashlib.sha256
    hashed: list[bytes] = []

    def count_hash(raw: bytes = b"", *, usedforsecurity: bool = True):
        """Count full byte hashes while computing the actual digest."""
        if raw == payload:
            hashed.append(raw)
        return sha256(raw, usedforsecurity=usedforsecurity)

    _install_remote_bytes(monkeypatch, payload, [], reference)
    monkeypatch.setattr(hashlib, "sha256", count_hash)
    read = fetcher.path if as_path else fetcher.read

    if payload != original:
        message = (
            "byte-count mismatch"
            if len(payload) != len(original)
            else "SHA-256 mismatch"
        )
        with pytest.raises(VerificationError, match=message):
            read(reference)
        assert not cache_path.exists()
        return

    result = read(reference)
    assert (result.read_bytes() if isinstance(result, Path) else result) == original
    assert cache_path.read_bytes() == original
    assert hashed == [original]


@pytest.mark.parametrize("path_first", [False, True])
def test_run_fetcher_shares_first_content_check_between_read_and_path(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    path_first: bool,
) -> None:
    """Check a pre-existing file once across byte reads and path reads."""
    payload = b"stored evidence"
    store = LocalArtifactStore(tmp_path)
    (reference,) = store.resolved_files({"evidence.bin": payload})
    location = reference.stored_at
    assert isinstance(location, LocalFileRef)
    snapshot = LocalStageResultSnapshotRef(
        workspace=location.workspace,
        store=location.store,
        commit=location.commit,
    )
    member = SnapshotFileRef(
        path=location.path, sha256=reference.sha256, bytes=reference.bytes
    )
    fetcher = RunFetcher(tmp_path, store, CONSUMER_REPOSITORY)
    sha256 = hashlib.sha256
    file_digest = hashlib.file_digest
    checks: list[str] = []

    def count_bytes(raw: bytes = b"", *, usedforsecurity: bool = True):
        """Count checks of byte content."""
        if raw == payload:
            checks.append("bytes")
        return sha256(raw, usedforsecurity=usedforsecurity)

    def count_file(stream: BufferedReader, digest: str):
        """Count checks that stream a file from disk."""
        checks.append("path")
        return file_digest(stream, digest)

    monkeypatch.setattr(hashlib, "sha256", count_bytes)
    monkeypatch.setattr(hashlib, "file_digest", count_file)
    if path_first:
        assert fetcher.path(reference).read_bytes() == payload
    else:
        assert fetcher.read(reference) == payload
    assert read_resolved_file(reference, fetcher=fetcher) == payload
    assert read_snapshot_file(snapshot, member, fetcher=fetcher) == payload
    assert fetcher.path(reference).read_bytes() == payload
    assert fetcher.read(reference) == payload
    assert checks == ["path" if path_first else "bytes"]
    conflicting = reference.model_copy(update={"sha256": "0" * 64})
    with pytest.raises(VerificationError, match="snapshot inventory"):
        fetcher.path(conflicting)


def test_local_publication_reuses_hashes_and_preserves_revision(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Hash each publication payload once and preserve its existing revision ID."""
    store = LocalArtifactStore(tmp_path)
    payloads = {"evidence.bin": b"evidence", "run.yaml": b"status: succeeded\n"}
    sha256 = hashlib.sha256
    hashed: list[bytes] = []

    def count_bytes(raw: bytes = b"", *, usedforsecurity: bool = True):
        """Count hashes of publication payloads separately from the revision hash."""
        if raw in payloads.values():
            hashed.append(raw)
        return sha256(raw, usedforsecurity=usedforsecurity)

    monkeypatch.setattr(hashlib, "sha256", count_bytes)
    references = store.resolved_files(payloads)
    assert hashed == list(payloads.values())
    for reference in references:
        assert isinstance(reference.stored_at, LocalFileRef)
        assert reference.stored_at.commit == (
            "6b3583517f00a98549be453449c91a372b034a870bd1616958e6a0fdc2e0b298"
        )
        assert store.fetch(reference.stored_at) == payloads[reference.stored_at.path]


def test_run_fetcher_repairs_corrupt_verified_cache_entry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Refetch instead of serving cached bytes with the wrong identity."""
    payload = b"resolved evidence"
    location = HuggingFaceFileRef(
        repository="example/evidence",
        commit="a" * 40,
        path="runs/example/resolved.yaml",
        repo_type="dataset",
    )
    reference = ResolvedFileRef(
        sha256=hashlib.sha256(payload).hexdigest(),
        bytes=len(payload),
        stored_at=location,
    )
    fetches: list[HuggingFaceFileRef] = []

    _install_remote_bytes(monkeypatch, payload, fetches, reference)
    store = LocalArtifactStore(tmp_path)
    fetcher = RunFetcher(tmp_path, store, CONSUMER_REPOSITORY)
    fetcher.read(reference)
    cache_path = (
        tmp_path / ".viper/store/objects" / reference.sha256[:2] / reference.sha256
    )
    cache_path.write_bytes(b"corrupt")

    assert RunFetcher(tmp_path, store, CONSUMER_REPOSITORY).read(reference) == payload
    assert cache_path.read_bytes() == payload
    assert fetches == [location, location]


@pytest.mark.parametrize("corrupt_cache", [False, True])
def test_snapshot_reads_reuse_verified_cache_across_executions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    corrupt_cache: bool,
) -> None:
    """Fetch GCS snapshot metadata once, or refetch if its cached identity changes."""
    payload = b"immutable stage metadata"
    snapshot = GcsStageResultSnapshotRef(
        bucket="example-evidence",
        prefix="viper",
        owner="example",
        workspace="study",
        revision="a" * 64,
    )
    reference = SnapshotFileRef(
        path="stages/build/resolved.yaml",
        sha256=hashlib.sha256(payload).hexdigest(),
        bytes=len(payload),
    )
    fetches: list[GcsFileRef] = []

    class Remote:
        """Count verified transfers from a complete simulated cloud snapshot."""

        provider = object()

        def fetch(self, location: GcsFileRef) -> bytes:
            """Return the original metadata from the simulated cloud store."""
            fetches.append(location)
            return payload

        def list_files(
            self, selected: CloudStageResultSnapshotRef
        ) -> tuple[SnapshotFileRef, ...]:
            """Expose the complete sealed inventory needed by shared storage."""
            assert selected == snapshot
            return (reference,)

        def fetch_to_path(self, selected: ResolvedFileRef, destination: Path) -> Path:
            """Honor exact-file verification before returning a downloaded path."""
            assert isinstance(selected.stored_at, GcsFileRef)
            raw = verify_resolved_file_bytes(selected, self.fetch(selected.stored_at))
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(raw)
            return destination

    remote = Remote()
    monkeypatch.setattr(
        ViperCloud,
        "for_reference",
        classmethod(lambda cls, root, reference: remote),
    )
    store = LocalArtifactStore(tmp_path)
    assert (
        read_snapshot_file(
            snapshot,
            reference,
            fetcher=RunFetcher(tmp_path, store, CONSUMER_REPOSITORY),
        )
        == payload
    )
    cache = tmp_path / ".viper/store/objects" / reference.sha256[:2] / reference.sha256
    if corrupt_cache:
        cache.write_bytes(b"changed metadata")
    assert (
        read_snapshot_file(
            snapshot,
            reference,
            fetcher=RunFetcher(tmp_path, store, CONSUMER_REPOSITORY),
        )
        == payload
    )
    assert len(fetches) == (2 if corrupt_cache else 1)
    assert cache.read_bytes() == payload
    assert all(location.revision == snapshot.revision for location in fetches)
    assert all(location.path == reference.path for location in fetches)


def test_run_fetcher_does_not_duplicate_local_store_objects(tmp_path: Path) -> None:
    """Read workspace-local immutable bytes from their owning store."""
    store = LocalArtifactStore(tmp_path)
    reference = store.resolved_files({"evidence.bin": b"evidence"})[0]
    resolved = ResolvedFileRef.model_validate(reference.model_dump(mode="python"))

    assert (
        RunFetcher(tmp_path, store, CONSUMER_REPOSITORY).read(resolved) == b"evidence"
    )
    assert not (tmp_path / ".viper/cache/verified-objects").exists()


def test_local_references_survive_an_identical_store_rebuild(tmp_path: Path) -> None:
    """Recover original references from rebuilt content and still reject corruption."""
    original = LocalArtifactStore(tmp_path)
    files = {"model.bin": b"model bytes"}
    reference = original.resolved_files(files)[0]
    snapshot = original.snapshot(files)
    original.store_root.rename(tmp_path / "original-store")

    rebuilt = LocalArtifactStore(tmp_path)
    assert rebuilt.resolved_files(files)[0] == reference
    assert rebuilt.snapshot(files) == snapshot
    assert rebuilt.list_snapshot_files(snapshot) == ("model.bin",)
    assert {
        path for path in (rebuilt.store_root / "objects").rglob("*") if path.is_file()
    } == {rebuilt.path(reference.stored_at)}
    assert RunFetcher(tmp_path, rebuilt, "").read(reference) == b"model bytes"

    rebuilt.path(reference.stored_at).write_bytes(b"wrong bytes")
    with pytest.raises(VerificationError, match="SHA-256 mismatch"):
        RunFetcher(tmp_path, rebuilt, "").read(reference)


def test_local_store_rejects_a_reference_owned_by_another_workspace(
    tmp_path: Path,
) -> None:
    """Reject a local reference when a different store attempts retrieval."""
    producer_root = tmp_path / "producer"
    consumer_root = tmp_path / "consumer"
    producer_root.mkdir()
    consumer_root.mkdir()
    producer = LocalArtifactStore(producer_root)
    consumer = LocalArtifactStore(consumer_root)
    reference = producer.resolved_files({"artifact.bin": b"payload"})[0]

    with pytest.raises(LocalStoreError, match="different store"):
        consumer.fetch(reference.stored_at)


def test_storage_publishes_and_retrieves_one_content_revision(
    tmp_path: Path,
) -> None:
    """Verify stable revision identity and exact retrieval for related files."""
    store = LocalArtifactStore(tmp_path)
    files = {
        "experiments/example/artifacts/parameters.bin": b"parameters",
        "experiments/example/logs/1.train.stdout.log": b"complete\n",
    }

    first_commit = store.publish(files)
    second_commit = store.publish(files)

    assert first_commit == second_commit
    assert (
        store.fetch(
            LocalFileRef(
                workspace=store.repository_root,
                commit=first_commit,
                path="experiments/example/artifacts/parameters.bin",
            )
        )
        == b"parameters"
    )


class InMemoryViperCloudProvider(ViperCloudProvider):
    """Hold unsealed uploads separately from retrievable revisions."""

    def __init__(self, root: Path, *, rejected_seals: int = 0) -> None:
        """Configure how many seal calls fail before the revision appears."""
        super().__init__(root)
        self.bucket = "test-bucket"
        self.prefix = "viper"
        self.uploads: dict[tuple[str, str, str, str], bytes] = {}
        self.sealed: dict[tuple[str, str, str], tuple[SnapshotFileRef, ...]] = {}
        self.upload_calls: list[tuple[str, str, str, str]] = []
        self.copy_calls: list[tuple[GcsFileRef, GcsFileRef]] = []
        self.fetch_to_path_calls: list[GcsFileRef] = []
        self.discovery: dict[tuple[str, str, str], bytes] = {}
        self.rejected_seals = rejected_seals
        self.seal_calls = 0

    def write_discovery(
        self, destination: ViperCloudDestination, path: RelPath, raw: bytes
    ) -> None:
        """Keep immutable discovery records in the simulated repository."""
        key = (destination.owner, destination.workspace, path)
        if self.discovery.setdefault(key, raw) != raw:
            raise ViperCloudError("discovery record contains different bytes")

    def read_discovery(
        self, destination: ViperCloudDestination, path: RelPath
    ) -> bytes | None:
        """Return a discovery record from the simulated repository."""
        return self.discovery.get((destination.owner, destination.workspace, path))

    def iter_discovery(
        self, destination: ViperCloudDestination, prefix: RelPath
    ) -> Iterator[RelPath]:
        """List simulated records in the selected discovery directory."""
        for owner, workspace, path in sorted(self.discovery):
            if (owner, workspace) == (
                destination.owner,
                destination.workspace,
            ) and path.startswith(f"{prefix}/"):
                yield path

    def upload(
        self,
        *,
        owner: HumanId,
        workspace: HumanId,
        revision: SHA256,
        path: RelPath,
        source: PublicationSource,
        sha256: SHA256,
        bytes: int,
    ) -> None:
        """Save an upload without making it retrievable."""
        raw = source.read_bytes() if isinstance(source, Path) else source
        assert len(raw) == bytes
        assert hashlib.sha256(raw).hexdigest() == sha256
        key = (owner, workspace, revision, path)
        self.upload_calls.append(key)
        existing = self.uploads.setdefault(key, raw)
        assert existing == raw

    def copy(
        self,
        *,
        source: GcsFileRef,
        target: GcsFileRef,
        sha256: SHA256,
        bytes: int,
    ) -> None:
        """Reuse one sealed payload under a target revision and path."""
        assert (source.owner, source.workspace, source.revision) in self.sealed
        raw = self.uploads[
            (source.owner, source.workspace, source.revision, source.path)
        ]
        assert len(raw) == bytes
        assert hashlib.sha256(raw).hexdigest() == sha256
        self.uploads[(target.owner, target.workspace, target.revision, target.path)] = (
            raw
        )
        self.copy_calls.append((source, target))

    def seal(
        self,
        *,
        owner: HumanId,
        workspace: HumanId,
        revision: SHA256,
        files: tuple[SnapshotFileRef, ...],
    ) -> None:
        """Expose all uploaded files after the configured failures."""
        self.seal_calls += 1
        if self.seal_calls <= self.rejected_seals:
            raise RuntimeError("seal unavailable")
        self.sealed[(owner, workspace, revision)] = files

    def fetch(self, location: CloudFileRef) -> bytes:
        """Read a file only when its revision is sealed."""
        assert isinstance(location, GcsFileRef)
        if (location.owner, location.workspace, location.revision) not in self.sealed:
            raise FileNotFoundError("revision is not sealed")
        return self.uploads[
            (location.owner, location.workspace, location.revision, location.path)
        ]

    def fetch_to_path(
        self,
        location: CloudFileRef,
        identity: SnapshotFileRef,
        destination: Path,
    ) -> Path:
        """Write one sealed in-memory file to the selected test path."""
        assert isinstance(location, GcsFileRef)
        assert identity.path == location.path
        self.fetch_to_path_calls.append(location)
        destination.parent.mkdir(parents=True, exist_ok=True)
        raw = self.fetch(location)
        assert len(raw) == identity.bytes
        assert hashlib.sha256(raw).hexdigest() == identity.sha256
        destination.write_bytes(raw)
        return destination

    def list_files(
        self, snapshot: CloudStageResultSnapshotRef
    ) -> tuple[SnapshotFileRef, ...]:
        """List the files exposed by a sealed revision."""
        assert isinstance(snapshot, GcsStageResultSnapshotRef)
        return self.sealed[(snapshot.owner, snapshot.workspace, snapshot.revision)]

    def publish_revision(
        self,
        *,
        destination: ViperCloudDestination,
        revision: SHA256,
        sources: Mapping[RelPath, PublicationSource],
        files: tuple[SnapshotFileRef, ...],
    ) -> GcsStageResultSnapshotRef:
        """Publish one revision through the same upload-then-seal protocol."""
        identities = {file.path: file for file in files}
        for path, source in sources.items():
            identity = identities[path]
            self.upload(
                owner=destination.owner,
                workspace=destination.workspace,
                revision=revision,
                path=path,
                source=source,
                sha256=identity.sha256,
                bytes=identity.bytes,
            )
        self.seal(
            owner=destination.owner,
            workspace=destination.workspace,
            revision=revision,
            files=files,
        )
        return GcsStageResultSnapshotRef(
            bucket=self.bucket,
            prefix=self.prefix,
            owner=destination.owner,
            workspace=destination.workspace,
            revision=revision,
        )

    def file_ref(
        self,
        snapshot: CloudStageResultSnapshotRef,
        path: RelPath,
    ) -> GcsFileRef:
        """Address one file inside an in-memory snapshot."""
        assert isinstance(snapshot, GcsStageResultSnapshotRef)
        return GcsFileRef(
            bucket=self.bucket,
            prefix=self.prefix,
            owner=snapshot.owner,
            workspace=snapshot.workspace,
            revision=snapshot.revision,
            path=path,
        )

    def publish_reuse(
        self,
        *,
        destination: ViperCloudDestination,
        resolved_stage_path: RelPath,
        resolved_stage: bytes,
        source_snapshot: CloudStageResultSnapshotRef,
        files: Mapping[RelPath, SnapshotFileRef],
        source_bytes: Mapping[RelPath, bytes],
    ) -> GcsStageResultSnapshotRef:
        """Model the GCS provider's server-side reuse optimization."""
        del source_bytes
        assert isinstance(source_snapshot, GcsStageResultSnapshotRef)
        stage_file = SnapshotFileRef(
            path=resolved_stage_path,
            sha256=hashlib.sha256(resolved_stage).hexdigest(),
            bytes=len(resolved_stage),
        )
        target_files = (
            stage_file,
            *(
                SnapshotFileRef(
                    path=target_path,
                    sha256=source_file.sha256,
                    bytes=source_file.bytes,
                )
                for target_path, source_file in sorted(files.items())
            ),
        )
        revision = manifest_revision(target_files)
        self.upload(
            owner=destination.owner,
            workspace=destination.workspace,
            revision=revision,
            path=resolved_stage_path,
            source=resolved_stage,
            sha256=stage_file.sha256,
            bytes=stage_file.bytes,
        )
        target_snapshot = GcsStageResultSnapshotRef(
            bucket=self.bucket,
            prefix=self.prefix,
            owner=destination.owner,
            workspace=destination.workspace,
            revision=revision,
        )
        for target_path, source_file in files.items():
            self.copy(
                source=self.file_ref(source_snapshot, source_file.path),
                target=self.file_ref(target_snapshot, target_path),
                sha256=source_file.sha256,
                bytes=source_file.bytes,
            )
        self.seal(
            owner=destination.owner,
            workspace=destination.workspace,
            revision=revision,
            files=target_files,
        )
        return target_snapshot


def install_in_memory_cloud(
    monkeypatch: pytest.MonkeyPatch,
    root: Path,
    provider: InMemoryViperCloudProvider,
) -> ViperCloud:
    """Route internal cloud construction to one test provider."""
    cloud = ViperCloud(
        root,
        GcsRepository(bucket=provider.bucket, prefix=provider.prefix),
        provider=provider,
    )
    monkeypatch.setattr("viper.storage.viper_cloud", lambda selected: cloud)
    monkeypatch.setattr(
        ViperCloud,
        "for_reference",
        classmethod(lambda cls, selected, reference: cloud),
    )
    monkeypatch.setattr(
        ViperCloud,
        "for_snapshot",
        classmethod(lambda cls, selected, snapshot: cloud),
    )
    return cloud


def test_cloud_publication_is_atomic_and_retryable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Expose cloud files only after sealing one deterministic revision."""
    artifact = tmp_path / "artifacts" / "model.bin"
    artifact.parent.mkdir()
    artifact.write_bytes(b"parameters")
    destination = ViperCloudDestination(owner="machina", workspace="weekend_models")
    client = InMemoryViperCloudProvider(tmp_path, rejected_seals=1)
    install_in_memory_cloud(monkeypatch, tmp_path, client)

    publisher = create_snapshot_publisher(
        tmp_path,
        destination,
    )
    assert isinstance(publisher, ViperCloudSnapshotPublisher)
    snapshot, published_files = publisher.publish(
        resolved_stage_path="runs/example/stages/train/resolved.yaml",
        resolved_stage=b"stage_id: train\n",
        files={"artifacts/model.bin": artifact},
    )

    assert isinstance(snapshot, GcsStageResultSnapshotRef)
    assert client.seal_calls == 2
    listed = client.list_files(snapshot)
    assert published_files == listed
    assert tuple(file.path for file in listed) == (
        "artifacts/model.bin",
        "runs/example/stages/train/resolved.yaml",
    )
    assert listed[0].sha256 == hashlib.sha256(b"parameters").hexdigest()
    assert listed[0].bytes == len(b"parameters")

    references = publish_resolved_files(
        tmp_path,
        destination,
        {"runs/example/journal.jsonl": b'{"state":"terminal"}\n'},
    )
    location = references["runs/example/journal.jsonl"].stored_at
    assert isinstance(location, GcsFileRef)
    assert client.fetch(location) == b'{"state":"terminal"}\n'


def test_cloud_fetcher_retrieves_the_selected_sealed_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Retrieve a cloud file through the same fetcher used by verification."""
    client = InMemoryViperCloudProvider(tmp_path)
    install_in_memory_cloud(monkeypatch, tmp_path, client)
    raw = b"evidence"
    location = GcsFileRef(
        bucket=client.bucket,
        prefix=client.prefix,
        owner="machina",
        workspace="weekend_models",
        revision="0" * 64,
        path="runs/example/evidence.yaml",
    )
    client.upload(
        owner=location.owner,
        workspace=location.workspace,
        revision=location.revision,
        path=location.path,
        source=raw,
        sha256=hashlib.sha256(raw).hexdigest(),
        bytes=len(raw),
    )
    client.seal(
        owner=location.owner,
        workspace=location.workspace,
        revision=location.revision,
        files=(
            SnapshotFileRef(
                path=location.path,
                sha256=hashlib.sha256(raw).hexdigest(),
                bytes=len(raw),
            ),
        ),
    )
    fetcher = RunFetcher(
        tmp_path,
        LocalArtifactStore(tmp_path),
        "https://example.com/source.git",
    )

    assert fetcher(location) == raw


def test_cloud_fetcher_streams_one_verified_path_per_execution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reuse a streamed immutable object without fetching or hashing it again."""
    client = InMemoryViperCloudProvider(tmp_path)
    install_in_memory_cloud(monkeypatch, tmp_path, client)
    raw = b"large artifact"
    location = GcsFileRef(
        bucket=client.bucket,
        prefix=client.prefix,
        owner="machina",
        workspace="weekend_models",
        revision="1" * 64,
        path="runs/example/large.bin",
    )
    reference = ResolvedFileRef(
        sha256=hashlib.sha256(raw).hexdigest(),
        bytes=len(raw),
        stored_at=location,
    )
    client.upload(
        owner=location.owner,
        workspace=location.workspace,
        revision=location.revision,
        path=location.path,
        source=raw,
        sha256=reference.sha256,
        bytes=reference.bytes,
    )
    client.seal(
        owner=location.owner,
        workspace=location.workspace,
        revision=location.revision,
        files=(
            SnapshotFileRef(
                path=location.path,
                sha256=reference.sha256,
                bytes=reference.bytes,
            ),
        ),
    )
    fetcher = RunFetcher(
        tmp_path,
        LocalArtifactStore(tmp_path),
        CONSUMER_REPOSITORY,
    )

    first = fetcher.path(reference)
    second = fetcher.path(reference)

    assert first == second
    assert first.read_bytes() == raw
    assert client.fetch_to_path_calls == [location]


def test_cloud_fetcher_rejects_corrupt_verified_cache_path(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rehash a cross-execution cache hit before returning its local path."""
    client = InMemoryViperCloudProvider(tmp_path)
    install_in_memory_cloud(monkeypatch, tmp_path, client)
    raw = b"large artifact"
    location = GcsFileRef(
        bucket=client.bucket,
        prefix=client.prefix,
        owner="machina",
        workspace="weekend_models",
        revision="1" * 64,
        path="runs/example/large.bin",
    )
    reference = ResolvedFileRef(
        sha256=hashlib.sha256(raw).hexdigest(),
        bytes=len(raw),
        stored_at=location,
    )
    client.upload(
        owner=location.owner,
        workspace=location.workspace,
        revision=location.revision,
        path=location.path,
        source=raw,
        sha256=reference.sha256,
        bytes=reference.bytes,
    )
    client.seal(
        owner=location.owner,
        workspace=location.workspace,
        revision=location.revision,
        files=(
            SnapshotFileRef(
                path=location.path,
                sha256=reference.sha256,
                bytes=reference.bytes,
            ),
        ),
    )
    first = RunFetcher(
        tmp_path,
        LocalArtifactStore(tmp_path),
        CONSUMER_REPOSITORY,
    ).path(reference)
    first.write_bytes(b"wrong artifact")

    repaired = RunFetcher(
        tmp_path,
        LocalArtifactStore(tmp_path),
        CONSUMER_REPOSITORY,
    ).path(reference)

    assert repaired.read_bytes() == raw
    assert client.fetch_to_path_calls == [location, location]


def test_run_fetcher_reuses_remembered_verified_path_for_cloud_reference(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reuse a just-published local file without restoring it from cloud."""
    client = InMemoryViperCloudProvider(tmp_path)
    install_in_memory_cloud(monkeypatch, tmp_path, client)
    raw = b"published artifact"
    source = tmp_path / "outputs/artifact.bin"
    source.parent.mkdir(parents=True)
    source.write_bytes(raw)
    location = GcsFileRef(
        bucket=client.bucket,
        prefix=client.prefix,
        owner="machina",
        workspace="weekend_models",
        revision="2" * 64,
        path="runs/example/artifact.bin",
    )
    reference = ResolvedFileRef(
        sha256=hashlib.sha256(raw).hexdigest(),
        bytes=len(raw),
        stored_at=location,
    )
    fetcher = RunFetcher(tmp_path, LocalArtifactStore(tmp_path), CONSUMER_REPOSITORY)
    monkeypatch.setattr(
        hashlib,
        "file_digest",
        lambda *args, **kwargs: pytest.fail("publication already checked these bytes"),
    )

    fetcher.remember_path(reference, source)

    assert fetcher.path(reference) == source
    assert fetcher.read(reference) == raw
    assert client.fetch_to_path_calls == []


@pytest.mark.parametrize("method", ["read", "path"])
def test_new_execution_checks_a_previously_read_local_file(
    tmp_path: Path,
    method: str,
) -> None:
    """Reuse a check within one execution and detect changes in the next."""
    store = LocalArtifactStore(tmp_path)
    raw = b"large artifact"
    reference = store.resolved_files({"runs/example/large.bin": raw})[0]
    trusted = RunFetcher(tmp_path, store, CONSUMER_REPOSITORY)

    getattr(trusted, method)(reference)
    path = trusted.path(reference)
    path.write_bytes(b"other artifact")

    assert trusted.path(reference) == path
    with pytest.raises(VerificationError, match="SHA-256 mismatch"):
        fetcher = RunFetcher(tmp_path, store, CONSUMER_REPOSITORY)
        getattr(fetcher, method)(reference)


def test_storage_resolved_files_share_one_revision(tmp_path: Path) -> None:
    """Verify a related publication yields exact references in one revision."""
    store = LocalArtifactStore(tmp_path)
    references = store.resolved_files(
        {
            "experiments/example/logs/1.train.stdout.log": b"out",
            "experiments/example/logs/1.train.stderr.log": b"err",
        }
    )

    locations = tuple(reference.stored_at for reference in references)
    local_locations = tuple(
        location for location in locations if isinstance(location, LocalFileRef)
    )
    assert len(local_locations) == len(locations)
    commits = {location.commit for location in local_locations}
    assert len(commits) == 1
    assert all(store.fetch(reference.stored_at) for reference in references)


def test_store_uses_selected_project_root(tmp_path: Path) -> None:
    """Keep immutable bytes beneath the selected root after a working edit."""
    root = tmp_path / "project"
    root.mkdir()
    source = root / "artifacts" / "model.bin"
    source.parent.mkdir()
    source.write_bytes(b"original")
    store = LocalArtifactStore(root)
    reference = store.resolved_files({"artifacts/model.bin": source.read_bytes()})[0]
    source.write_bytes(b"changed")
    assert store.store_root == root / ".viper" / "store"
    assert store.fetch(reference.stored_at) == b"original"
    with pytest.raises(LocalStoreError):
        LocalArtifactStore(root, "../escape")


def test_storage_settings_parse_local_and_cloud_destinations(tmp_path: Path) -> None:
    """Parse the two destination forms and preserve their closed model shape."""
    marker = tmp_path / "viper.toml"
    marker.write_text("[workspace]\nschema_version = 2\n", encoding="utf-8")

    local = load_storage_settings(tmp_path)
    assert local == StorageSettings(destination=LocalStorageDestination())
    assert StorageSettings.model_validate_json(local.model_dump_json()) == local

    marker.write_text(
        "[workspace]\nschema_version = 2\n"
        '[storage]\ndestination = "viper://machina/weekend-models"\n'
        '[viper_cloud]\nprovider = "gcs"\nbucket = "test-bucket"\n',
        encoding="utf-8",
    )
    cloud = load_storage_settings(tmp_path)
    assert cloud.destination == ViperCloudDestination(
        owner="machina",
        workspace="weekend_models",
    )
    assert cloud.repository == GcsRepository(bucket="test-bucket")
    assert StorageSettings.model_validate_json(cloud.model_dump_json()) == cloud

    marker.write_text(
        "[workspace]\nschema_version = 2\n"
        '[viper_cloud]\nprovider = "gcs"\nbucket = "test-bucket"\n',
        encoding="utf-8",
    )
    configured_local = load_storage_settings(tmp_path)
    assert configured_local.destination == LocalStorageDestination()
    assert configured_local.repository == GcsRepository(bucket="test-bucket")

    marker.write_text(
        "[workspace]\nschema_version = 2\n"
        '[storage]\ndestination = "https://example.com/project"\n',
        encoding="utf-8",
    )
    with pytest.raises(StorageConfigurationError, match="destination is invalid"):
        load_storage_settings(tmp_path)


def test_gcs_progress_sink_defaults_to_stderr(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Show GCS cloud progress by default without writing to stdout."""
    monkeypatch.delenv("VIPER_GCS_PROGRESS", raising=False)
    sink = _gcs_progress_sink()
    assert sink is not None

    sink(
        GcsProgressEvent(
            phase="upload_start",
            bucket="test-bucket",
            key="viper/machina/models/a/artifact.bin",
            path="artifact.bin",
            bytes=7,
        )
    )

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "phase=upload_start" in captured.err
    assert "path=artifact.bin" in captured.err


def test_gcs_progress_sink_honors_quiet_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Disable automatic GCS progress output when the workspace requests quiet mode."""
    monkeypatch.setenv("VIPER_GCS_PROGRESS", "0")

    assert _gcs_progress_sink() is None


def test_local_publishers_share_destination_neutral_interface(
    tmp_path: Path,
) -> None:
    """Publish stage and standalone bytes through the local destination boundary."""
    marker = tmp_path / "viper.toml"
    marker.write_text("[workspace]\nschema_version = 2\n", encoding="utf-8")
    artifact = tmp_path / "artifacts" / "model.bin"
    artifact.parent.mkdir()
    artifact.write_bytes(b"parameters")
    destination = LocalStorageDestination()

    publisher = create_snapshot_publisher(tmp_path, destination)
    assert isinstance(publisher, LocalSnapshotPublisher)
    snapshot, published_files = publisher.publish(
        resolved_stage_path="runs/example/stages/train/resolved.yaml",
        resolved_stage=b"stage_id: train\n",
        files={"artifacts/model.bin": artifact},
    )
    assert isinstance(snapshot, LocalStageResultSnapshotRef)
    store = LocalArtifactStore(tmp_path)
    assert set(store.list_snapshot_files(snapshot)) == {
        "artifacts/model.bin",
        "runs/example/stages/train/resolved.yaml",
    }
    assert {file.path for file in published_files} == set(
        store.list_snapshot_files(snapshot)
    )
    model_file = next(
        file for file in published_files if file.path == "artifacts/model.bin"
    )
    assert model_file.sha256 == hashlib.sha256(b"parameters").hexdigest()

    references = publish_resolved_files(
        tmp_path,
        destination,
        {
            "runs/example/journal.jsonl": b'{"state":"terminal"}\n',
            "artifacts/model.bin": artifact,
        },
    )
    assert set(references) == {
        "artifacts/model.bin",
        "runs/example/journal.jsonl",
    }
    assert store.fetch(references["artifacts/model.bin"].stored_at) == b"parameters"


def test_bind_run_destination_is_idempotent_and_rejects_change(
    tmp_path: Path,
) -> None:
    """Persist the first run destination and reject a later different value."""
    (tmp_path / "viper.toml").write_text(
        "[workspace]\nschema_version = 2\n",
        encoding="utf-8",
    )
    local = LocalStorageDestination()

    assert bind_run_destination(tmp_path, RUN_ID, local) == local
    assert bind_run_destination(tmp_path, RUN_ID, local) == local
    destination_path = (
        tmp_path / ".viper" / "workspaces" / RUN_ID / "storage-destination.json"
    )
    assert destination_path.read_bytes() == b'{"kind":"local"}\n'

    with pytest.raises(StorageConfigurationError, match="storage_destination_changed"):
        bind_run_destination(
            tmp_path,
            RUN_ID,
            ViperCloudDestination(owner="machina", workspace="weekend_models"),
        )


def test_restore_verifies_before_atomic_write(tmp_path: Path) -> None:
    """Leave every destination untouched when one selected file conflicts."""
    selector = ArtifactRestoreSelector(stage_id="train", artifact_name="model")
    first = b"first"
    second = b"second"
    references = (
        ResolvedFileRef(
            sha256=hashlib.sha256(first).hexdigest(),
            bytes=len(first),
            stored_at=LocalFileRef(
                workspace=Path("/workspace"),
                commit="a" * 64,
                path="artifacts/first.bin",
            ),
        ),
        ResolvedFileRef(
            sha256=hashlib.sha256(second).hexdigest(),
            bytes=len(second),
            stored_at=LocalFileRef(
                workspace=Path("/workspace"),
                commit="a" * 64,
                path="artifacts/second.bin",
            ),
        ),
    )
    first_destination = tmp_path / "restored/first.bin"
    second_destination = tmp_path / "restored/second.bin"
    second_destination.parent.mkdir()
    second_destination.write_bytes(b"occupied")
    planned = tuple(
        _PlannedFile(
            selector=selector,
            reference=reference,
            destination=destination,
        )
        for reference, destination in zip(
            references,
            (first_destination, second_destination),
            strict=True,
        )
    )
    payloads = {
        "artifacts/first.bin": first,
        "artifacts/second.bin": second,
    }

    with pytest.raises(RestoreError, match="different bytes"):
        _restore_files(
            lambda location: payloads[location.path],
            planned,
        )

    assert not first_destination.exists()
    assert second_destination.read_bytes() == b"occupied"


def test_multi_artifact_restore_uses_declared_paths(tmp_path: Path) -> None:
    """Place several selected artifacts beneath one output directory."""
    prediction = ArtifactRestoreSelector(
        stage_id="predict", artifact_name="raw_gene_predictions"
    )
    receipt = ArtifactRestoreSelector(
        stage_id="evaluate", artifact_name="parity_receipt"
    )

    planned = _plan_files(
        root=tmp_path,
        indexed={
            prediction: (
                _IndexedFile(
                    reference=_restore_file(
                        "runs/example/artifacts/predict/raw_gene_predictions/"
                        "stored-predictions.npz"
                    ),
                    declared_path="raw_gene_predictions.npz",
                ),
            ),
            receipt: (
                _IndexedFile(
                    reference=_restore_file(
                        "runs/example/artifacts/evaluate/parity_receipt/"
                        "stored-receipt.json"
                    ),
                    declared_path="hopfield_replay_receipt.json",
                ),
            ),
        },
        selectors=(prediction, receipt),
        output=Path("replay"),
    )

    assert tuple(item.destination for item in planned) == (
        tmp_path / "replay/raw_gene_predictions.npz",
        tmp_path / "replay/hopfield_replay_receipt.json",
    )


@pytest.mark.parametrize(
    "artifact",
    (
        {
            "kind": "file",
            "file": {
                "path": "stored/result.bin",
                "sha256": "a" * 64,
                "bytes": 1,
            },
        },
        {
            "kind": "bundle",
            "members": (
                {
                    "relative_path": "first.bin",
                    "file": {
                        "path": "stored/first.bin",
                        "sha256": "a" * 64,
                        "bytes": 1,
                    },
                },
                {
                    "relative_path": "second.bin",
                    "file": {
                        "path": "stored/second.bin",
                        "sha256": "b" * 64,
                        "bytes": 1,
                    },
                },
            ),
        },
    ),
)
def test_resolved_artifact_requires_its_declared_path(
    artifact: dict[str, object],
) -> None:
    """Reject a resolved artifact that omits the author's output path."""
    model = (
        ResolvedSingleFileArtifact
        if artifact["kind"] == "file"
        else ResolvedBundleArtifact
    )

    with pytest.raises(ValidationError, match="relative_path"):
        model.model_validate(artifact)


def test_multi_artifact_restore_rejects_overlapping_declared_paths(
    tmp_path: Path,
) -> None:
    """Reject selected artifacts that declare the same destination path."""
    first = ArtifactRestoreSelector(stage_id="first", artifact_name="result")
    second = ArtifactRestoreSelector(stage_id="second", artifact_name="result")

    with pytest.raises(RestoreError, match="restore destinations overlap"):
        _plan_files(
            root=tmp_path,
            indexed={
                first: (
                    _IndexedFile(
                        reference=_restore_file("runs/first/result.json"),
                        declared_path="result.json",
                    ),
                ),
                second: (
                    _IndexedFile(
                        reference=_restore_file("runs/second/result.json"),
                        declared_path="result.json",
                    ),
                ),
            },
            selectors=(first, second),
            output=Path("replay"),
        )


def test_local_snapshot_reuse_remaps_source_files(tmp_path: Path) -> None:
    """Publish verified local bytes under the target run's artifact paths."""
    source_artifact = tmp_path / "source" / "model.bin"
    source_artifact.parent.mkdir()
    source_artifact.write_bytes(b"parameters")
    publisher = LocalSnapshotPublisher(tmp_path)
    source_snapshot, _ = publisher.publish(
        resolved_stage_path="runs/source/stages/train/resolved.yaml",
        resolved_stage=b"stage_id: train\n",
        files={"runs/source/artifacts/model.bin": source_artifact},
    )
    source_file = SnapshotFileRef(
        path="runs/source/artifacts/model.bin",
        sha256=hashlib.sha256(b"parameters").hexdigest(),
        bytes=len(b"parameters"),
    )

    target_snapshot = publisher.publish_reuse(
        resolved_stage_path="runs/target/stages/train/resolved.yaml",
        resolved_stage=b"stage_id: train\ncompletion: reused\n",
        source_snapshot=source_snapshot,
        files={"runs/target/artifacts/model.bin": source_file},
        source_bytes={"runs/target/artifacts/model.bin": b"parameters"},
    )

    store = LocalArtifactStore(tmp_path)
    assert store.list_snapshot_files(target_snapshot) == (
        "runs/target/artifacts/model.bin",
        "runs/target/stages/train/resolved.yaml",
    )
    assert (
        store.fetch(
            LocalFileRef(
                workspace=store.repository_root,
                commit=target_snapshot.commit,
                path="runs/target/artifacts/model.bin",
            )
        )
        == b"parameters"
    )


def test_cloud_snapshot_reuse_copies_existing_payload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Copy a sealed cloud payload and upload only the target stage document."""
    artifact = tmp_path / "source" / "model.bin"
    artifact.parent.mkdir()
    artifact.write_bytes(b"parameters")
    destination = ViperCloudDestination(owner="machina", workspace="weekend_models")
    client = InMemoryViperCloudProvider(tmp_path)
    install_in_memory_cloud(monkeypatch, tmp_path, client)
    publisher = ViperCloudSnapshotPublisher(tmp_path, destination)
    source_snapshot, _ = publisher.publish(
        resolved_stage_path="runs/source/stages/train/resolved.yaml",
        resolved_stage=b"stage_id: train\n",
        files={"runs/source/artifacts/model.bin": artifact},
    )
    assert isinstance(source_snapshot, GcsStageResultSnapshotRef)
    source_files = client.list_files(source_snapshot)
    source_file = next(
        file for file in source_files if file.path.endswith("artifacts/model.bin")
    )
    source_uploads = len(client.upload_calls)

    publisher.publish_reuse(
        resolved_stage_path="runs/target/stages/train/resolved.yaml",
        resolved_stage=b"stage_id: train\ncompletion: reused\n",
        source_snapshot=source_snapshot,
        files={"runs/target/artifacts/model.bin": source_file},
        source_bytes={"runs/target/artifacts/model.bin": b"parameters"},
    )

    assert len(client.upload_calls) == source_uploads + 1
    assert len(client.copy_calls) == 1
    source, target = client.copy_calls[0]
    assert source.path == "runs/source/artifacts/model.bin"
    assert target.path == "runs/target/artifacts/model.bin"
    assert (
        client.uploads[(target.owner, target.workspace, target.revision, target.path)]
        is client.uploads[
            (source.owner, source.workspace, source.revision, source.path)
        ]
    )
    assert client.fetch(target) == b"parameters"
