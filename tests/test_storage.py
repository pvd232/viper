"""Tests for repository-local immutable output publication."""

import hashlib
import os
import shutil
from collections.abc import Iterator, Mapping
from pathlib import Path
from unittest.mock import Mock

import pytest
from pydantic import HttpUrl, ValidationError

import viper.execution._restore as restore_module
from tests.fixtures import corrupt_cached_file
from tests.test_verification_acceptance import (
    build_benchmark_fixture,
    build_complete_fixture,
)
from viper import runs
from viper._cloud import (
    GcsRepository,
    LocalSource,
    RevisionManifest,
    SnapshotInventory,
    SnapshotSources,
    ViperCloudError,
    ViperCloudProvider,
    manifest_revision,
)
from viper._schema import SHA256, RelPath
from viper._source import RunFetcher, run_git
from viper._storage_locks import PayloadLocks
from viper._terminal import read_local_benchmark_terminal
from viper._verification.storage import (
    verify_resolved_file_bytes,
)
from viper.artifact_values import (
    ResolvedBundleArtifact,
    ResolvedSingleFileArtifact,
    StageArtifactRef,
)
from viper.artifacts import _observe_local_copy
from viper.cloud import ViperCloud
from viper.evidence import VerificationError
from viper.execution._publication import persist_terminal_reference
from viper.execution._restore import (
    _plan_files,
    _PlannedFile,
    _restore_files,
)
from viper.execution.errors import RestoreError, RunError
from viper.gcs import GcsProgressEvent
from viper.ids import HumanId
from viper.references import (
    BenchmarkFile,
    CloudFileRef,
    CloudStageResultSnapshotRef,
    GcsStageResultSnapshotRef,
    GitFileRef,
    HuggingFaceStageResultSnapshotRef,
    LocalStageResultSnapshotRef,
    PlanFile,
    ResolvedFileRef,
    RunFile,
    SnapshotFileRef,
    StoredFile,
    is_gcs_file,
    is_huggingface_file,
    is_local_file,
)
from viper.runs import RunPlan, RunResult
from viper.serialization import parse_yaml_bytes, serialize_document
from viper.storage import (
    ArtifactStore,
    LocalStoreError,
    PublicationSource,
    StorageConfigurationError,
    StorageSettings,
    ViperCloudDestination,
    _gcs_progress_sink,
    bind_run_destination,
    load_storage_settings,
    workflow,
)

RUN_ID = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
CONSUMER_REPOSITORY = "https://example.com/consumer.git"


def _restore_file(path: str) -> ResolvedFileRef:
    """Create one immutable file reference for restore-planner tests."""
    payload = path.encode()
    return ResolvedFileRef(
        sha256=hashlib.sha256(payload).hexdigest(),
        bytes=len(payload),
        stored_at=StoredFile(
            snapshot=LocalStageResultSnapshotRef(
                workspace=Path("/workspace"), commit="a" * 64
            ),
            path=path,
        ),
    )


def _install_remote_bytes(
    monkeypatch: pytest.MonkeyPatch,
    payload: bytes,
    fetches: list[StoredFile[HuggingFaceStageResultSnapshotRef]],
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

        provider = Mock(spec=ViperCloudProvider)

        def fetch(
            self, location: StoredFile[HuggingFaceStageResultSnapshotRef]
        ) -> bytes:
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
            assert is_huggingface_file(selected.stored_at)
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
    store = ArtifactStore(root)
    (plan_ref,) = store.resolved_files({plan_path: plan_raw})
    terminal = root / plan_path.replace("/spec.yaml", "/resolved.yaml")
    terminal.parent.mkdir(parents=True)
    terminal.write_bytes(
        serialize_document(
            result.model_copy(
                update={
                    "spec": PlanFile.at(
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
    store = ArtifactStore(tmp_path)
    relative = terminal.relative_to(tmp_path).as_posix()
    (published,) = store.resolved_files({relative: terminal.read_bytes()})
    reference = runs.resolve(terminal, root=tmp_path)
    assert reference == RunFile.at(
        sha256=published.sha256, bytes=published.bytes, stored_at=published.stored_at
    )
    assert store.read(reference) == terminal.read_bytes()


def test_resolve_run_reference_rejects_unregistered_or_relocated_terminal(
    tmp_path: Path,
) -> None:
    """Reject unregistered bytes and registered bytes at another run address."""
    terminal = _saved_terminal(tmp_path)
    store = ArtifactStore(tmp_path)
    with pytest.raises(RestoreError, match="no exact registered inventory"):
        runs.resolve(terminal, root=tmp_path)
    other = tmp_path / "other/resolved.yaml"
    other.parent.mkdir()
    other.write_bytes(terminal.read_bytes())
    store.resolved_files({other.relative_to(tmp_path).as_posix(): other.read_bytes()})
    with pytest.raises(RestoreError, match="path is not canonical"):
        runs.resolve(other, root=tmp_path)


def test_benchmark_requires_canonical_registered_original(tmp_path: Path) -> None:
    """Require the registered benchmark at its canonical experiment path."""
    benchmark, run, documents = build_benchmark_fixture()
    plan_raw = documents.fetch(run.spec.stored_at)
    plan = RunPlan.model_validate(parse_yaml_bytes(plan_raw))
    terminal = _save_terminal(tmp_path, run, plan_raw)
    store = ArtifactStore(tmp_path)
    (run_ref,) = store.resolved_files(
        {terminal.relative_to(tmp_path).as_posix(): terminal.read_bytes()}
    )
    benchmark = benchmark.model_copy(
        update={
            "run": RunFile.at(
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
    expected = BenchmarkFile.at(
        sha256=published.sha256, bytes=published.bytes, stored_at=published.stored_at
    )
    assert read_local_benchmark_terminal(tmp_path, canonical) == (expected, benchmark)
    other = tmp_path / "benchmarks" / str(plan.benchmark_id) / canonical.name
    other.parent.mkdir(parents=True)
    other.write_bytes(raw)
    store.resolved_files({other.relative_to(tmp_path).as_posix(): raw})
    with pytest.raises(RestoreError, match="path is not canonical"):
        read_local_benchmark_terminal(tmp_path, other)


def _cloud_terminal(root: Path, terminal: Path) -> RunFile:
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
    store = ArtifactStore(root)
    store.registry.register_snapshot(
        SnapshotSources(
            inventory=SnapshotInventory(source=source, source_files=(member,))
        )
    )
    store.registry.record_materialization(member, terminal, custody="external")
    return RunFile.at(
        sha256=member.sha256,
        bytes=member.bytes,
        stored_at=StoredFile(
            snapshot=GcsStageResultSnapshotRef(
                bucket=source.bucket,
                prefix=source.prefix,
                owner=source.owner,
                workspace=source.workspace,
                revision=source.revision,
            ),
            path=member.path,
        ),
    )


def test_resolve_run_reference_prefers_adjacent_cloud_pointer(tmp_path: Path) -> None:
    """Recover the original cloud address through its registered local backing."""
    terminal = _saved_terminal(tmp_path)
    reference = _cloud_terminal(tmp_path, terminal)
    sidecar = persist_terminal_reference(terminal, reference)
    assert sidecar == terminal.with_name("resolved.ref.yaml")
    assert runs.resolve(terminal, root=tmp_path) == reference


def test_resolve_run_reference_rejects_stale_cloud_pointer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reject a pointer that names a different original cloud revision."""
    terminal = _saved_terminal(tmp_path)
    reference = _cloud_terminal(tmp_path, terminal)
    assert isinstance(reference.stored_at, StoredFile)
    reference = reference.model_copy(
        update={
            "stored_at": reference.stored_at.model_copy(
                update={
                    "snapshot": reference.stored_at.snapshot.model_copy(
                        update={"revision": "b" * 64}
                    )
                }
            )
        }
    )
    persist_terminal_reference(terminal, reference)
    missing = Mock(spec=ViperCloud)
    missing.list_files.side_effect = ViperCloudError("snapshot unavailable")
    monkeypatch.setattr(
        ViperCloud, "for_reference", classmethod(lambda cls, root, selected: missing)
    )
    with pytest.raises(RestoreError, match="no exact registered inventory"):
        runs.resolve(terminal, root=tmp_path)
    missing.list_files.assert_called_once()


def test_resolve_run_reference_rejects_symlink_sidecar(tmp_path: Path) -> None:
    """Reject an indirect reference path before reading the linked file."""
    terminal = _saved_terminal(tmp_path)
    reference = _cloud_terminal(tmp_path, terminal)
    other = tmp_path / "ref.yaml"
    other.write_bytes(serialize_document(reference))
    terminal.with_name("resolved.ref.yaml").symlink_to(other)
    with pytest.raises(RestoreError, match="invalid"):
        runs.resolve(terminal, root=tmp_path)


def test_terminal_reference_rejects_an_unverified_replacement(tmp_path: Path) -> None:
    """Require callers to verify a saved terminal ref before advancing it."""
    terminal = tmp_path / "runs/example/resolved.yaml"
    terminal.parent.mkdir(parents=True)
    terminal.write_bytes(b"status: failed\n")
    failed = RunFile.at(
        sha256=hashlib.sha256(terminal.read_bytes()).hexdigest(),
        bytes=terminal.stat().st_size,
        stored_at=StoredFile(
            snapshot=GcsStageResultSnapshotRef(
                bucket="test-bucket",
                prefix="viper",
                owner="machina",
                workspace="models",
                revision="a" * 64,
            ),
            path="runs/example/resolved.yaml",
        ),
    )
    persist_terminal_reference(terminal, failed)
    assert isinstance(failed.stored_at, StoredFile)
    succeeded = failed.model_copy(
        update={
            "sha256": "b" * 64,
            "stored_at": failed.stored_at.model_copy(
                update={
                    "snapshot": failed.stored_at.snapshot.model_copy(
                        update={"revision": "c" * 64}
                    )
                }
            ),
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


def test_run_fetcher_restores_missing_git_payload_from_its_pinned_commit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Restore absent cached bytes without keeping a second in-memory payload copy."""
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
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    store = ArtifactStore(consumer)
    resolved = ResolvedFileRef(
        stored_at=reference, sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw)
    )
    with RunFetcher(consumer, store, CONSUMER_REPOSITORY) as fetcher:
        assert fetcher(reference) == raw
        store.resolve(resolved).unlink()
        assert fetcher(reference) == raw
    assert fetched == [reference, reference]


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
    store = ArtifactStore(root)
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


@pytest.mark.parametrize("as_path", [False, True])
@pytest.mark.parametrize("payload", [b"evidence", b"short", b"Evidence"])
def test_run_fetcher_checks_download_before_caching(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    as_path: bool,
    payload: bytes,
) -> None:
    """Reject altered download bytes before installing a reusable cache entry."""
    original = b"evidence"
    reference = ResolvedFileRef(
        sha256=hashlib.sha256(original).hexdigest(),
        bytes=len(original),
        stored_at=StoredFile(
            snapshot=HuggingFaceStageResultSnapshotRef(
                repository="example/evidence", repo_type="model", commit="a" * 40
            ),
            path="evidence.bin",
        ),
    )
    fetcher = RunFetcher(tmp_path, ArtifactStore(tmp_path), CONSUMER_REPOSITORY)
    cache_path = (
        tmp_path / ".viper/store/objects" / reference.sha256[:2] / reference.sha256
    )
    _install_remote_bytes(monkeypatch, payload, [], reference)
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


def test_local_publication_preserves_revision(
    tmp_path: Path,
) -> None:
    """Preserve the existing content revision and retrieve its exact payloads."""
    store = ArtifactStore(tmp_path)
    payloads = {"evidence.bin": b"evidence", "run.yaml": b"status: succeeded\n"}
    references = store.resolved_files(payloads)
    for reference in references:
        assert is_local_file(reference.stored_at)
        assert reference.stored_at.snapshot.commit == (
            "6b3583517f00a98549be453449c91a372b034a870bd1616958e6a0fdc2e0b298"
        )
        assert store.read(reference.stored_at) == payloads[reference.stored_at.path]


def test_local_references_survive_an_identical_store_rebuild(tmp_path: Path) -> None:
    """Recover original references from rebuilt content and still reject corruption."""
    original = ArtifactStore(tmp_path)
    files = {"model.bin": b"model bytes"}
    reference = original.resolved_files(files)[0]
    snapshot = original.snapshot(files)
    original.store_root.rename(tmp_path / "original-store")

    rebuilt = ArtifactStore(tmp_path)
    assert rebuilt.resolved_files(files)[0] == reference
    assert rebuilt.snapshot(files) == snapshot
    assert rebuilt.list_snapshot_files(snapshot) == ("model.bin",)
    assert {
        path for path in (rebuilt.store_root / "objects").rglob("*") if path.is_file()
    } == {rebuilt.resolve(reference.stored_at)}
    assert RunFetcher(tmp_path, rebuilt, "").read(reference) == b"model bytes"

    corrupt_cached_file(rebuilt.resolve(reference.stored_at), b"wrong bytes")
    with pytest.raises(VerificationError, match="SHA-256 mismatch"):
        RunFetcher(tmp_path, rebuilt, "").read(reference)


def test_local_store_resolves_foreign_references_only_when_allowed(
    tmp_path: Path,
) -> None:
    """Resolve foreign references while retaining scoped access."""
    producer_root = tmp_path / "producer"
    consumer_root = tmp_path / "consumer"
    producer_root.mkdir()
    consumer_root.mkdir()
    producer = ArtifactStore(producer_root)
    consumer = ArtifactStore(consumer_root)
    reference = producer.resolved_files({"artifact.bin": b"payload"})[0]

    assert consumer.read(reference.stored_at) == b"payload"
    scoped_root = tmp_path / "scoped"
    scoped_root.mkdir()
    scoped = ArtifactStore(scoped_root, allow_foreign_local=False)
    with pytest.raises(LocalStoreError, match="different store"):
        scoped.read(reference.stored_at)


def test_storage_publishes_and_retrieves_one_content_revision(
    tmp_path: Path,
) -> None:
    """Verify stable revision identity and exact retrieval for related files."""
    store = ArtifactStore(tmp_path)
    files = {
        "experiments/example/artifacts/parameters.bin": b"parameters",
        "experiments/example/logs/1.train.stdout.log": b"complete\n",
    }

    first_commit = store.snapshot(files).commit
    second_commit = store.snapshot(files).commit

    assert first_commit == second_commit
    assert (
        store.read(
            StoredFile(
                snapshot=LocalStageResultSnapshotRef(
                    workspace=store.repository_root, commit=first_commit
                ),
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
        self.copy_calls: list[
            tuple[
                StoredFile[GcsStageResultSnapshotRef],
                StoredFile[GcsStageResultSnapshotRef],
            ]
        ] = []
        self.fetch_to_path_calls: list[StoredFile[GcsStageResultSnapshotRef]] = []
        self.discovery: dict[tuple[str, str, str], bytes] = {}
        self.rejected_seals = rejected_seals
        self.seal_calls = 0

    def configure_transfer(self, cache_dir: Path, connections: int) -> None:
        """The simulated provider owns no network connection or cache."""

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
        source: StoredFile[GcsStageResultSnapshotRef],
        target: StoredFile[GcsStageResultSnapshotRef],
        sha256: SHA256,
        bytes: int,
    ) -> None:
        """Reuse one sealed payload under a target revision and path."""
        assert (
            source.snapshot.owner,
            source.snapshot.workspace,
            source.snapshot.revision,
        ) in self.sealed
        raw = self.uploads[
            (
                source.snapshot.owner,
                source.snapshot.workspace,
                source.snapshot.revision,
                source.path,
            )
        ]
        assert len(raw) == bytes
        assert hashlib.sha256(raw).hexdigest() == sha256
        self.uploads[
            (
                target.snapshot.owner,
                target.snapshot.workspace,
                target.snapshot.revision,
                target.path,
            )
        ] = raw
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
        assert is_gcs_file(location)
        if (
            location.snapshot.owner,
            location.snapshot.workspace,
            location.snapshot.revision,
        ) not in self.sealed:
            raise FileNotFoundError("revision is not sealed")
        return self.uploads[
            (
                location.snapshot.owner,
                location.snapshot.workspace,
                location.snapshot.revision,
                location.path,
            )
        ]

    def fetch_to_path(
        self,
        location: CloudFileRef,
        identity: SnapshotFileRef,
        destination: Path,
    ) -> Path:
        """Write one sealed in-memory file to the selected test path."""
        assert is_gcs_file(location)
        assert identity.path == location.path
        self.fetch_to_path_calls.append(location)
        destination.parent.mkdir(parents=True, exist_ok=True)
        raw = self.fetch(location)
        assert len(raw) == identity.bytes
        assert hashlib.sha256(raw).hexdigest() == identity.sha256
        destination.write_bytes(raw)
        return destination

    def read_manifest(self, snapshot: CloudStageResultSnapshotRef) -> RevisionManifest:
        """Return the manifest of a sealed in-memory revision."""
        assert isinstance(snapshot, GcsStageResultSnapshotRef)
        return RevisionManifest(
            owner=snapshot.owner,
            workspace=snapshot.workspace,
            revision=snapshot.revision,
            files=self.sealed[(snapshot.owner, snapshot.workspace, snapshot.revision)],
        )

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

    snapshot, published_files = ViperCloud(
        tmp_path,
        GcsRepository(bucket=client.bucket, prefix=client.prefix),
        provider=client,
    ).publish(
        destination,
        {
            "runs/example/stages/train/resolved.yaml": b"stage_id: train\n",
            "artifacts/model.bin": artifact,
        },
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

    references = ArtifactStore(tmp_path).write(
        {"runs/example/journal.jsonl": b'{"state":"terminal"}\n'},
        destination=destination,
    )
    location = references["runs/example/journal.jsonl"].stored_at
    assert is_gcs_file(location)
    assert client.fetch(location) == b'{"state":"terminal"}\n'


def test_cloud_fetcher_retrieves_the_selected_sealed_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Retrieve a cloud file through the same fetcher used by verification."""
    client = InMemoryViperCloudProvider(tmp_path)
    install_in_memory_cloud(monkeypatch, tmp_path, client)
    raw = b"evidence"
    member = SnapshotFileRef(
        path="runs/example/evidence.yaml",
        sha256=hashlib.sha256(raw).hexdigest(),
        bytes=len(raw),
    )
    location = StoredFile(
        snapshot=GcsStageResultSnapshotRef(
            bucket=client.bucket,
            prefix=client.prefix,
            owner="machina",
            workspace="weekend_models",
            revision=manifest_revision((member,)),
        ),
        path=member.path,
    )
    client.upload(
        owner=location.snapshot.owner,
        workspace=location.snapshot.workspace,
        revision=location.snapshot.revision,
        path=location.path,
        source=raw,
        sha256=member.sha256,
        bytes=member.bytes,
    )
    client.seal(
        owner=location.snapshot.owner,
        workspace=location.snapshot.workspace,
        revision=location.snapshot.revision,
        files=(member,),
    )
    fetcher = RunFetcher(
        tmp_path,
        ArtifactStore(tmp_path),
        "https://example.com/source.git",
    )

    assert fetcher(location) == raw


@pytest.mark.parametrize("method", ["read", "path"])
def test_new_execution_checks_a_previously_read_local_file(
    tmp_path: Path,
    method: str,
) -> None:
    """Reject changed bytes even in a previously verified reader."""
    store = ArtifactStore(tmp_path)
    raw = b"large artifact"
    reference = store.resolved_files({"runs/example/large.bin": raw})[0]
    trusted = RunFetcher(tmp_path, store, CONSUMER_REPOSITORY)

    getattr(trusted, method)(reference)
    path = trusted.path(reference)
    corrupt_cached_file(path, b"other artifact")

    with pytest.raises(VerificationError, match="SHA-256 mismatch"):
        getattr(trusted, method)(reference)
    with pytest.raises(VerificationError, match="SHA-256 mismatch"):
        fetcher = RunFetcher(tmp_path, store, CONSUMER_REPOSITORY)
        getattr(fetcher, method)(reference)


def test_storage_resolved_files_share_one_revision(tmp_path: Path) -> None:
    """Verify a related publication yields exact references in one revision."""
    store = ArtifactStore(tmp_path)
    references = store.resolved_files(
        {
            "experiments/example/logs/1.train.stdout.log": b"out",
            "experiments/example/logs/1.train.stderr.log": b"err",
        }
    )

    locations = tuple(reference.stored_at for reference in references)
    local_locations = tuple(
        location for location in locations if is_local_file(location)
    )
    assert len(local_locations) == len(locations)
    commits = {location.snapshot.commit for location in local_locations}
    assert len(commits) == 1
    assert all(store.read(reference.stored_at) for reference in references)


def test_store_uses_selected_project_root(tmp_path: Path) -> None:
    """Keep immutable bytes beneath the selected root after a working edit."""
    root = tmp_path / "project"
    root.mkdir()
    source = root / "artifacts" / "model.bin"
    source.parent.mkdir()
    source.write_bytes(b"original")
    store = ArtifactStore(root)
    reference = store.resolved_files({"artifacts/model.bin": source.read_bytes()})[0]
    source.write_bytes(b"changed")
    assert store.store_root == root / ".viper" / "store"
    assert store.read(reference.stored_at) == b"original"
    with pytest.raises(LocalStoreError):
        ArtifactStore(root, "../escape")


def test_storage_settings_parse_local_and_cloud_destinations(tmp_path: Path) -> None:
    """Parse the two destination forms and preserve their closed model shape."""
    marker = tmp_path / "viper.toml"
    marker.write_text("[workspace]\nschema_version = 2\n", encoding="utf-8")
    with pytest.raises(StorageConfigurationError, match="declare storage.destination"):
        load_storage_settings(tmp_path)
    with pytest.raises(ValidationError):
        StorageSettings.model_validate({})
    with pytest.raises(StorageConfigurationError, match="declare storage.destination"):
        with workflow(tmp_path):
            pytest.fail("undeclared destination admitted a workflow")
    marker.write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n',
        encoding="utf-8",
    )

    local = load_storage_settings(tmp_path)
    assert local == StorageSettings(destination="local")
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
        (
            "[workspace]\nschema_version = 2\n"
            '[storage]\ndestination = "local"\n'
            '[viper_cloud]\nprovider = "gcs"\nbucket = "test-bucket"\n'
        ),
        encoding="utf-8",
    )
    configured_local = load_storage_settings(tmp_path)
    assert configured_local.destination == "local"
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
    marker.write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n',
        encoding="utf-8",
    )
    artifact = tmp_path / "artifacts" / "model.bin"
    artifact.parent.mkdir()
    artifact.write_bytes(b"parameters")
    destination = "local"

    snapshot, published_files = ArtifactStore(tmp_path).capture(
        {
            "runs/example/stages/train/resolved.yaml": b"stage_id: train\n",
            "artifacts/model.bin": artifact,
        },
        path_custody="output",
    )
    assert isinstance(snapshot, LocalStageResultSnapshotRef)
    store = ArtifactStore(tmp_path)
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

    references = ArtifactStore(tmp_path).write(
        {
            "runs/example/journal.jsonl": b'{"state":"terminal"}\n',
            "artifacts/model.bin": artifact,
        },
        destination=destination,
    )
    assert set(references) == {
        "artifacts/model.bin",
        "runs/example/journal.jsonl",
    }
    assert store.read(references["artifacts/model.bin"].stored_at) == b"parameters"


def test_bind_run_destination_is_idempotent_and_rejects_change(
    tmp_path: Path,
) -> None:
    """Persist the first run destination and reject a later different value."""
    (tmp_path / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n',
        encoding="utf-8",
    )
    local = "local"

    assert bind_run_destination(tmp_path, RUN_ID, local) == local
    assert bind_run_destination(tmp_path, RUN_ID, local) == local
    destination_path = (
        tmp_path / ".viper" / "workspaces" / RUN_ID / "storage-destination.json"
    )
    assert destination_path.read_bytes() == b'"local"\n'

    with pytest.raises(StorageConfigurationError, match="storage_destination_changed"):
        bind_run_destination(
            tmp_path,
            RUN_ID,
            ViperCloudDestination(owner="machina", workspace="weekend_models"),
        )


def _restore_plan(
    root: Path, payloads: dict[str, bytes]
) -> tuple[ArtifactStore, tuple[_PlannedFile, ...]]:
    """Register tiny real sources for the restoration boundary."""
    (root / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
    )
    store = ArtifactStore(root)
    selector = StageArtifactRef(stage_id="train", artifact_name="model")
    return store, tuple(
        _PlannedFile(
            selector=selector,
            reference=reference,
            destination=root / "restored" / Path(reference.stored_at.path).name,
        )
        for reference in store.resolved_files(payloads)
    )


def test_restore_verifies_before_atomic_write(tmp_path: Path) -> None:
    """Leave every destination untouched when one selected file conflicts."""
    store, planned = _restore_plan(
        tmp_path, {"artifacts/first.bin": b"first", "artifacts/second.bin": b"second"}
    )
    first, second = planned
    second.destination.parent.mkdir()
    second.destination.write_bytes(b"occupied")
    with RunFetcher(tmp_path, store, "") as fetcher:
        with pytest.raises(RestoreError, match="different bytes"):
            _restore_files(fetcher, planned)
    assert not first.destination.exists()
    assert second.destination.read_bytes() == b"occupied"


def test_restore_streams_one_verified_read_into_an_independent_external_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bound reads and preserve verified independent external copies."""
    payload = b"0123456789abcdef" * (3 * 1024 * 1024 // 16) + b"end"
    store, planned = _restore_plan(tmp_path, {"artifacts/model.bin": payload})
    item = planned[0]
    source_path = store.resolve(item.reference)
    inode = source_path.stat().st_ino
    hashed = []
    chunks = []
    digest = hashlib.file_digest
    copy = shutil.copyfileobj

    def counted_digest(stream, algorithm):
        """Count complete source hashing without replacing the verifier."""
        if os.fstat(stream.fileno()).st_ino == inode:
            hashed.append(inode)
        return digest(stream, algorithm)

    def bounded_copy(source, destination, length):
        """Observe every actual copy read and reject unbounded requests."""

        class Reader:
            """Expose only bounded reads from the actual verified source."""

            def read(self, size=-1):
                """Reject complete-file buffering at the stream boundary."""
                assert 0 < size <= 1024 * 1024
                chunks.append(size)
                return source.read(size)

        copy(Reader(), destination, length)

    def forbidden_read(self, reference):
        """Reject the former complete-payload reader."""
        raise AssertionError("restore buffered the complete payload")

    monkeypatch.setattr(hashlib, "file_digest", counted_digest)
    monkeypatch.setattr(shutil, "copyfileobj", bounded_copy)
    monkeypatch.setattr(RunFetcher, "read", forbidden_read)
    locks = PayloadLocks(tmp_path)
    with RunFetcher(tmp_path, store, "") as fetcher:
        result = _restore_files(fetcher, planned)
        with locks.exclusive(item.reference) as acquired:
            assert not acquired
    assert hashed == [inode]
    assert len(chunks) >= 4
    assert result[item.selector][0].status == "restored"
    assert item.destination.stat().st_size == len(payload)
    assert item.destination.stat().st_ino != inode
    with item.destination.open("rb") as stream:
        assert digest(stream, "sha256").hexdigest() == item.reference.sha256
    binding = store.registry.binding(item.reference, "restored/model.bin")
    assert binding is not None and binding.custody == "external"
    assert binding in store.registry.locations(item.reference)
    with locks.exclusive(item.reference) as acquired:
        assert acquired


@pytest.mark.parametrize("existing", [False, True])
def test_restore_rejects_destination_rewrite_before_registration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, existing: bool
) -> None:
    """Retain verified evidence when equal-length bytes change before admission."""
    store, planned = _restore_plan(tmp_path, {"artifacts/model.bin": b"model"})
    item = planned[0]
    previous = None
    if existing:
        item.destination.parent.mkdir()
        item.destination.write_bytes(b"model")
        previous = store.registry.record_materialization(
            item.reference, item.destination, custody="output"
        )
    binding = store.registry.binding
    changed = False

    def rewrite_before_registration(identity, path):
        """Change the verified destination at the native probe's admission boundary."""
        nonlocal changed
        if path == "restored/model.bin" and not changed:
            before = item.destination.stat()
            item.destination.write_bytes(b"other")
            os.utime(
                item.destination,
                ns=(before.st_atime_ns, before.st_mtime_ns + 1_000_000_000),
            )
            changed = True
        return binding(identity, path)

    monkeypatch.setattr(store.registry, "binding", rewrite_before_registration)
    with RunFetcher(tmp_path, store, "") as fetcher:
        with pytest.raises(RestoreError, match="registration changed"):
            _restore_files(fetcher, planned)
    assert changed
    assert item.destination.read_bytes() == b"other"
    assert tuple(item.destination.parent.iterdir()) == (item.destination,)
    saved = binding(item.reference, "restored/model.bin")
    assert saved == previous
    if saved is not None:
        assert (
            _observe_local_copy(tmp_path, saved, item.reference.bytes).state
            == "changed"
        )


def test_restore_verifies_an_equal_competing_destination(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Admit the verified winning inode when another writer publishes equal bytes."""
    store, planned = _restore_plan(tmp_path, {"artifacts/model.bin": b"model"})
    item = planned[0]
    link = os.link
    copied_inodes = []

    def competing_install(source, destination):
        """Publish an independent equal file before the temporary copy is linked."""
        if destination == item.destination:
            copied_inodes.append(source.stat().st_ino)
            destination.write_bytes(b"model")
        link(source, destination)

    monkeypatch.setattr(os, "link", competing_install)
    with RunFetcher(tmp_path, store, "") as fetcher:
        result = _restore_files(fetcher, planned)
    assert result[item.selector][0].status == "restored"
    assert len(copied_inodes) == 1
    assert item.destination.stat().st_ino != copied_inodes[0]
    saved = store.registry.binding(item.reference, "restored/model.bin")
    assert saved is not None and saved.custody == "external"
    assert (
        _observe_local_copy(tmp_path, saved, item.reference.bytes).state == "unchanged"
    )
    assert tuple(item.destination.parent.iterdir()) == (item.destination,)


@pytest.mark.parametrize("missing", [False, True])
def test_restore_preserves_live_owned_copies_and_retires_missing_bindings(
    tmp_path: Path, missing: bool
) -> None:
    """Keep live output custody while registering reconstructed copies as external."""
    store, planned = _restore_plan(tmp_path, {"artifacts/model.bin": b"model"})
    item = planned[0]
    item.destination.parent.mkdir()
    item.destination.write_bytes(b"model")
    previous = store.registry.record_materialization(
        item.reference, item.destination, custody="output"
    )
    if missing:
        item.destination.unlink()
    with RunFetcher(tmp_path, store, "") as fetcher:
        result = _restore_files(fetcher, planned)
    binding = store.registry.binding(item.reference, "restored/model.bin")
    assert binding is not None
    assert binding.custody == ("external" if missing else "output")
    assert result[item.selector][0].status == (
        "restored" if missing else "already_present"
    )
    if not missing:
        assert binding.observed_stat[:2] == previous.observed_stat[:2]


def test_restore_retires_stale_ownership_when_the_new_copy_reuses_its_inode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A newly published copy stays external even if an old output inode is reused."""
    store, planned = _restore_plan(tmp_path, {"artifacts/model.bin": b"model"})
    item = planned[0]
    retired = []
    original = store.registry.binding

    def reused_binding(identity, path):
        """Present a stale output binding with the newly allocated inode number."""
        if path == "restored/model.bin":
            observed = LocalSource.observation(item.destination.stat())
            return LocalSource(path=path, observed_stat=observed, custody="output")
        return original(identity, path)

    def retire(binding):
        """Record retirement of the simulated stale output observation."""
        retired.append(binding)
        return True

    monkeypatch.setattr(store.registry, "binding", reused_binding)
    monkeypatch.setattr(store.registry, "retire_materialization", retire)
    with RunFetcher(tmp_path, store, "") as fetcher:
        _restore_files(fetcher, planned)
    assert len(retired) == 1
    binding = original(item.reference, "restored/model.bin")
    assert binding is not None and binding.custody == "external"


def test_restore_rejects_corrupt_source_before_publishing_any_destination(
    tmp_path: Path,
) -> None:
    """A later corrupt source leaves earlier planned destinations absent."""
    store, planned = _restore_plan(
        tmp_path, {"artifacts/first.bin": b"first", "artifacts/second.bin": b"second"}
    )
    corrupt_cached_file(store.resolve(planned[1].reference), b"corrupt")
    with RunFetcher(tmp_path, store, "") as fetcher:
        with pytest.raises(RestoreError, match="recorded identity"):
            _restore_files(fetcher, planned)
    assert all(not item.destination.exists() for item in planned)


@pytest.mark.parametrize("failure", ["read", "changed_source"])
def test_restore_cleans_partial_copy_before_publication(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    """An interrupted or invalidated source leaves neither destination nor temp file."""
    store, planned = _restore_plan(tmp_path, {"artifacts/model.bin": b"model"})
    item = planned[0]
    source_path = store.resolve(item.reference)

    def interrupted_copy(source, destination, length):
        """Fail during copying or invalidate the source before its close check."""
        destination.write(source.read(1))
        if failure == "read":
            raise OSError("interrupted copy")
        corrupt_cached_file(source_path, b"changed")

    monkeypatch.setattr(restore_module.shutil, "copyfileobj", interrupted_copy)
    expected = OSError if failure == "read" else RestoreError
    with RunFetcher(tmp_path, store, "") as fetcher:
        with pytest.raises(expected):
            _restore_files(fetcher, planned)
    assert not item.destination.exists()
    assert tuple(item.destination.parent.iterdir()) == ()
    assert store.registry.binding(item.reference, "restored/model.bin") is None


def test_multi_artifact_restore_uses_declared_paths(tmp_path: Path) -> None:
    """Place several selected artifacts beneath one output directory."""
    prediction = StageArtifactRef(
        stage_id="predict", artifact_name="raw_gene_predictions"
    )
    receipt = StageArtifactRef(stage_id="evaluate", artifact_name="parity_receipt")

    planned = _plan_files(
        root=tmp_path,
        indexed={
            prediction: (
                (
                    _restore_file(
                        "runs/example/artifacts/predict/raw_gene_predictions/"
                        "stored-predictions.npz"
                    ),
                    "raw_gene_predictions.npz",
                ),
            ),
            receipt: (
                (
                    _restore_file(
                        "runs/example/artifacts/evaluate/parity_receipt/"
                        "stored-receipt.json"
                    ),
                    "hopfield_replay_receipt.json",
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
    first = StageArtifactRef(stage_id="first", artifact_name="result")
    second = StageArtifactRef(stage_id="second", artifact_name="result")

    with pytest.raises(RestoreError, match="restore destinations overlap"):
        _plan_files(
            root=tmp_path,
            indexed={
                first: ((_restore_file("runs/first/result.json"), "result.json"),),
                second: ((_restore_file("runs/second/result.json"), "result.json"),),
            },
            selectors=(first, second),
            output=Path("replay"),
        )
