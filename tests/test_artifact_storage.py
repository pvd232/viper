"""Observe artifact policies and recorded storage without accessing payloads."""

import hashlib
import json
import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Literal, NoReturn

import pytest

import viper.artifacts as artifact_module
from tests.fixtures import catalog_artifact
from viper._artifact_selection import select_artifact
from viper._cloud import (
    RevisionManifest,
    SnapshotCopy,
    SnapshotInventory,
    SnapshotSources,
    manifest_revision,
)
from viper._offload import PublicationSession
from viper._storage_registry import StorageRegistry, StorageRegistryError
from viper.artifact_values import (
    ResolvedBundleArtifact,
    ResolvedSingleFileArtifact,
    StageArtifactRef,
)
from viper.artifacts import (
    ArtifactStorageStatus,
    artifact_storage,
    artifact_storage_many,
)
from viper.catalog import CatalogArtifact, CatalogFile
from viper.cli import main
from viper.cloud import ViperCloud
from viper.references import (
    GcsStageResultSnapshotRef,
    LocalStageResultSnapshotRef,
    ResolvedFileRef,
    SnapshotFileRef,
    _FileIdentity,
)
from viper.retention import set_artifact_retention
from viper.storage import ArtifactStore


def _settings(root: Path, offload: bool) -> None:
    """Select the current local workspace default without publication targets."""
    (root / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\noffload = '
        + str(offload).lower()
        + "\n"
    )


def _bundle(root: Path, *, shared: bool = False) -> CatalogArtifact:
    """Register three distinct resident members behind an existing catalog identity."""
    template = catalog_artifact(root)
    registry = StorageRegistry(root)
    files = []
    for name, raw in (("first", b"one"), ("second", b"two"), ("third", b"three")):
        raw = b"one" if shared else raw
        path = root / f"bundle/{name}.bin"
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(raw)
        file = SnapshotFileRef(
            path=path.relative_to(root).as_posix(),
            sha256=hashlib.sha256(raw).hexdigest(),
            bytes=len(raw),
        )
        registry.record_materialization(file, path, custody="output")
        files.append(file)
    source = LocalStageResultSnapshotRef(
        workspace=root, commit=manifest_revision(tuple(files))
    )
    registry.register_snapshot(
        SnapshotSources(
            inventory=SnapshotInventory(source=source, source_files=tuple(files))
        )
    )
    registry.register_artifact(
        source,
        StageArtifactRef(
            stage_id=template.stage_id, artifact_name=template.artifact_name
        ),
        ResolvedBundleArtifact(
            relative_path="bundle",
            members=tuple(
                ResolvedSingleFileArtifact(
                    relative_path=Path(file.path).name, file=file
                )
                for file in files
            ),
        ),
    )
    return template.model_copy(
        update={
            "kind": "bundle",
            "files": tuple(CatalogFile(snapshot=source, file=file) for file in files),
        }
    )


@pytest.mark.parametrize(
    ("preference", "offload", "effective"),
    [
        ("inherit", False, "keep"),
        ("inherit", True, "offload"),
        ("keep", True, "keep"),
        ("offload", False, "offload"),
    ],
)
def test_storage_observes_preference_and_current_default(
    tmp_path: Path,
    preference: Literal["inherit", "keep", "offload"],
    offload: bool,
    effective: str,
) -> None:
    """Apply explicit preferences independently from the current workspace default."""
    artifact = catalog_artifact(tmp_path, preference=preference)
    _settings(tmp_path, offload)

    status = artifact_storage(artifact, root=tmp_path)

    assert status.preference == preference
    assert status.default_offload is offload
    assert status.effective_policy == effective
    assert ArtifactStorageStatus.model_validate_json(status.model_dump_json()) == status
    assert status.members[0].local[0].state == "unchanged"


def test_storage_distinguishes_partial_changed_and_missing_members(
    tmp_path: Path,
) -> None:
    """Observe a partial bundle while distinguishing replaced bytes from absence."""
    artifact = _bundle(tmp_path)
    (tmp_path / artifact.files[1].file.path).write_bytes(b"new")
    (tmp_path / artifact.files[2].file.path).unlink()

    status = artifact_storage(artifact, root=tmp_path)

    assert [member.local[0].state for member in status.members] == [
        "unchanged",
        "changed",
        "missing",
    ]


def test_storage_reports_unreadable_local_observation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Preserve permission failures as unknown access rather than physical absence."""
    artifact = catalog_artifact(tmp_path)
    target = (
        tmp_path / StorageRegistry(tmp_path).locations(artifact.files[0].file)[0].path
    )
    original = Path.lstat

    def denied(path: Path) -> Any:
        """Deny only the registered payload observation."""
        if path == target:
            raise PermissionError("observation denied")
        return original(path)

    monkeypatch.setattr(Path, "lstat", denied)
    status = artifact_storage(artifact, root=tmp_path)
    assert status.members[0].local[0].state == "unreadable"


@pytest.mark.parametrize("missing", ["database", "tables", "registration"])
def test_storage_preserves_unknown_registration(tmp_path: Path, missing: str) -> None:
    """Leave absent policy metadata unknown without creating or repairing storage."""
    artifact = catalog_artifact(tmp_path)
    registry = StorageRegistry(tmp_path)
    if missing == "database":
        registry.path.unlink()
    else:
        with sqlite3.connect(registry.path) as connection:
            if missing == "tables":
                connection.execute("DROP TABLE artifact_members")
                connection.execute("DROP TABLE artifact_versions")
            else:
                connection.execute("DELETE FROM artifact_members")
                connection.execute("DELETE FROM artifact_versions")
    before = {path.relative_to(tmp_path) for path in tmp_path.rglob("*")}

    status = artifact_storage(artifact, root=tmp_path)

    assert status.preference is None
    assert status.effective_policy == "unknown"
    assert all(member.offload_allowed_by_policy is None for member in status.members)
    assert {path.relative_to(tmp_path) for path in tmp_path.rglob("*")} == before


def test_storage_shares_policy_and_keeps_cleanup_readiness_separate(
    tmp_path: Path,
) -> None:
    """Shared retention produces mixed eligibility despite pending publication."""
    artifact = _bundle(tmp_path)
    _settings(tmp_path, True)
    registry = StorageRegistry(tmp_path)
    member = artifact.files[0]
    other = StageArtifactRef(stage_id="other", artifact_name="retained")
    registry.register_artifact(
        member.snapshot,
        other,
        ResolvedSingleFileArtifact(relative_path=member.file.path, file=member.file),
    )
    registry.set_retention(member.snapshot, other, "keep")
    registry.pin_source(member.snapshot, "pending-publication")

    status = artifact_storage(artifact, root=tmp_path)

    assert status.preference == "inherit"
    assert status.effective_policy == "mixed"
    assert [member.offload_allowed_by_policy for member in status.members] == [
        False,
        True,
        True,
    ]


def test_storage_reports_recorded_shared_remote_path_and_checks_proof(
    tmp_path: Path,
) -> None:
    """Preserve another snapshot's matching file path and reject altered local proof."""
    artifact = catalog_artifact(tmp_path)
    original = artifact.files[0].file
    remote_member = original.model_copy(update={"path": "other/location.bin"})
    source = LocalStageResultSnapshotRef(
        workspace=tmp_path, commit=manifest_revision((remote_member,))
    )
    manifest = RevisionManifest(
        owner="test",
        workspace="observed",
        revision=manifest_revision((remote_member,)),
        files=(remote_member,),
    )
    copy = SnapshotCopy(
        source=source,
        source_files=(remote_member,),
        expected=manifest,
        dependencies_sha256=hashlib.sha256(b"[]").hexdigest(),
        previous_head=None,
        published=GcsStageResultSnapshotRef(
            bucket="recorded-bucket",
            owner="test",
            workspace="observed",
            revision=manifest.revision,
        ),
    )
    registry = StorageRegistry(tmp_path)
    registry.persist_backing(copy, "recorded-proof.json")

    status = artifact_storage(artifact, root=tmp_path)

    assert len(status.members[0].remote) == 1
    reference = status.members[0].remote[0]
    assert reference.stored_at.path == "other/location.bin"
    assert (reference.sha256, reference.bytes) == (original.sha256, original.bytes)
    proof = tmp_path / "recorded-proof.json"
    proof.write_bytes(proof.read_bytes() + b" ")
    with pytest.raises(StorageRegistryError, match="proof changed"):
        artifact_storage(artifact, root=tmp_path)


def test_storage_rejects_changed_catalog_membership(tmp_path: Path) -> None:
    """Reject catalog membership that differs from the authoritative registration."""
    artifact = catalog_artifact(tmp_path)
    changed = artifact.files[0].model_copy(
        update={"file": artifact.files[0].file.model_copy(update={"sha256": "f" * 64})}
    )
    with pytest.raises(StorageRegistryError, match="registered membership"):
        artifact_storage(
            artifact.model_copy(update={"files": (changed,)}), root=tmp_path
        )


@pytest.mark.parametrize("batch", [False, True])
def test_storage_observation_has_no_payload_or_mutation_effects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, batch: bool
) -> None:
    """Keep observation on stat and read-only metadata while inferring the workspace."""
    artifact = catalog_artifact(tmp_path)
    registry = StorageRegistry(tmp_path)
    payloads = {
        tmp_path / location.path
        for member in artifact.files
        for location in registry.locations(member.file)
    }
    nested = tmp_path / "nested"
    nested.mkdir()
    monkeypatch.chdir(nested)
    original_open = Path.open
    original_transaction = StorageRegistry._transaction

    def open_metadata(path: Path, *args: Any, **kwargs: Any) -> Any:
        """Reject any attempt to open registered payload bytes."""
        assert path not in payloads
        return original_open(path, *args, **kwargs)

    def forbidden(*args: object, **kwargs: object) -> NoReturn:
        """Reject resolver, cloud, hashing, or publication work during observation."""
        raise AssertionError("storage observation attempted an effect")

    @contextmanager
    def readonly(
        owner: StorageRegistry, *, write: bool = False
    ) -> Generator[sqlite3.Connection, None, None]:
        """Require every registry access to use its read-only connection mode."""
        assert not write
        with original_transaction(owner, write=write) as connection:
            yield connection

    monkeypatch.setattr(Path, "open", open_metadata)
    monkeypatch.setattr(StorageRegistry, "_transaction", readonly)
    monkeypatch.setattr(ArtifactStore, "resolve", forbidden)
    monkeypatch.setattr(ArtifactStore, "discovery_clients", forbidden)
    monkeypatch.setattr(ViperCloud, "fetch", forbidden)
    monkeypatch.setattr(PublicationSession, "__init__", forbidden)
    monkeypatch.setattr(hashlib, "file_digest", forbidden)
    before = {
        path.relative_to(tmp_path): (path.stat().st_size, path.stat().st_mtime_ns)
        for path in tmp_path.rglob("*")
        if path.is_file()
    }

    status = (
        artifact_storage_many((artifact, artifact))[0]
        if batch
        else artifact_storage(artifact)
    )

    assert status.members[0].local[0].state == "unchanged"
    assert {
        path.relative_to(tmp_path): (path.stat().st_size, path.stat().st_mtime_ns)
        for path in tmp_path.rglob("*")
        if path.is_file()
    } == before


def test_artifact_selection_preserves_defaults_names_and_ambiguity() -> None:
    """Share one pure selector between explicit mutation and local inspection."""
    first = StageArtifactRef(stage_id="train", artifact_name="model")
    second = StageArtifactRef(stage_id="evaluate", artifact_name="report")
    duplicate_name = StageArtifactRef(stage_id="other", artifact_name="model")
    assert select_artifact((first,)) == first
    assert select_artifact((first, second), "report") == second
    assert select_artifact((first, second), default=first) == first
    assert select_artifact((first, duplicate_name), duplicate_name) == duplicate_name
    with pytest.raises(ValueError, match="ambiguous.*evaluate, train.*stage="):
        select_artifact((first, second))
    with pytest.raises(ValueError, match="ambiguous.*other, train.*stage="):
        select_artifact((first, duplicate_name), "model")
    for selection in ("missing", second):
        with pytest.raises(ValueError, match="absent"):
            select_artifact((first,), selection)


def test_storage_observes_each_shared_identity_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Observe shared policy and physical copies once while preserving members."""
    artifact = _bundle(tmp_path, shared=True)
    counts = {"policy": 0, "locations": 0, "backings": 0, "file_backings": 0, "stat": 0}
    permission = StorageRegistry.offload_permitted
    observe_local = artifact_module._observe_local_copy

    def observed_policy(
        connection: sqlite3.Connection,
        identity: _FileIdentity,
        *,
        default_offload: bool,
    ) -> bool:
        """Count the authoritative shared-byte policy evaluation."""
        counts["policy"] += 1
        return permission(connection, identity, default_offload=default_offload)

    def observed_stat(*args: Any, **kwargs: Any) -> Any:
        """Count observation of every registered physical copy."""
        counts["stat"] += 1
        return observe_local(*args, **kwargs)

    def counted(name: str) -> Any:
        """Observe an existing registry reader without changing its behavior."""
        method = getattr(StorageRegistry, name)

        def read(*args: Any, **kwargs: Any) -> Any:
            """Count this metadata read before delegating to the existing owner."""
            counts[name] += 1
            return method(*args, **kwargs)

        return read

    monkeypatch.setattr(
        StorageRegistry, "offload_permitted", staticmethod(observed_policy)
    )
    monkeypatch.setattr(artifact_module, "_observe_local_copy", observed_stat)
    for name in ("locations", "backings", "file_backings"):
        monkeypatch.setattr(StorageRegistry, name, counted(name))

    status = artifact_storage(artifact, root=tmp_path)

    assert tuple(member.file for member in status.members) == artifact.files
    assert counts == {
        "policy": 1,
        "locations": 1,
        "backings": 1,
        "file_backings": 1,
        "stat": 3,
    }
    assert all(member.local == status.members[0].local for member in status.members)


@pytest.mark.parametrize("sidecars", [False, True])
@pytest.mark.parametrize("interface", ["python", "cli"])
def test_storage_rejects_wal_without_changing_files(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    sidecars: bool,
    interface: str,
) -> None:
    """Reject WAL observation before SQLite can create or alter its sidecars."""
    artifact = catalog_artifact(tmp_path)
    registry = StorageRegistry(tmp_path)
    connection = sqlite3.connect(registry.path)
    try:
        assert connection.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
        connection.execute("PRAGMA user_version=1")
        connection.commit()
        if not sidecars:
            connection.close()
        for suffix in ("-wal", "-shm"):
            assert Path(f"{registry.path}{suffix}").exists() is sidecars
        before = {
            path: (path.read_bytes(), path.stat().st_mtime_ns)
            for path in tmp_path.rglob("*")
            if path.is_file()
        }

        if interface == "python":
            with pytest.raises(StorageRegistryError, match="rollback journal mode"):
                artifact_storage(artifact, root=tmp_path)
        else:
            assert (
                main(
                    [
                        "--json",
                        "catalog",
                        "locate",
                        "--root",
                        str(tmp_path),
                        "--run",
                        str(artifact.run_id),
                    ]
                )
                != 0
            )
            result = json.loads(capsys.readouterr().out)
            assert result["code"] == "invalid_document"
            assert result["message"] == "document failed validation"

        assert {
            path: (path.read_bytes(), path.stat().st_mtime_ns)
            for path in tmp_path.rglob("*")
            if path.is_file()
        } == before
    finally:
        connection.close()


def test_wal_keep_preserves_mutation_resolution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep WAL-backed retention functional through actual member resolution."""
    artifact = catalog_artifact(tmp_path)
    registry = StorageRegistry(tmp_path)
    connection = sqlite3.connect(registry.path)
    try:
        assert connection.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
    finally:
        connection.close()

    resolved: list[ResolvedFileRef] = []
    original = ArtifactStore.resolve

    def record_resolution(storage: ArtifactStore, reference: ResolvedFileRef) -> Path:
        """Record each real member resolution during retention."""
        resolved.append(reference)
        return original(storage, reference)

    monkeypatch.setattr(ArtifactStore, "resolve", record_resolution)
    selection = StageArtifactRef(
        stage_id=artifact.stage_id,
        artifact_name=artifact.artifact_name,
    )
    source = artifact.files[0].snapshot

    set_artifact_retention(source, selection, "keep", root=tmp_path)

    assert registry.retention(source, selection) == "keep"
    assert len(resolved) == len(artifact.files)


def test_observation_only_registry_rejects_mutation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reject observation writes before directories or connections can change."""
    artifact = catalog_artifact(tmp_path)
    registry = StorageRegistry(tmp_path, observation_only=True)
    selection = StageArtifactRef(
        stage_id=artifact.stage_id,
        artifact_name=artifact.artifact_name,
    )
    source = artifact.files[0].snapshot
    before = registry.path.read_bytes()

    def forbidden(*args: object, **kwargs: object) -> NoReturn:
        """Reject directory creation or SQLite connection during the denied write."""
        raise AssertionError("observation write reached the filesystem")

    monkeypatch.setattr(Path, "mkdir", forbidden)
    monkeypatch.setattr(sqlite3, "connect", forbidden)

    with pytest.raises(StorageRegistryError, match="cannot update registry"):
        registry.set_retention(source, selection, "keep")

    assert registry.path.read_bytes() == before


def test_storage_batch_reuses_byte_observations_and_preserves_preferences(
    tmp_path, monkeypatch
) -> None:
    """Share byte observations while preserving preferences and request freshness."""
    first = catalog_artifact(tmp_path, preference="keep")
    second = first.model_copy(update={"artifact_name": "shared"})
    unregistered = first.model_copy(update={"artifact_name": "unregistered"})
    selected = (first, second, unregistered)
    registry = StorageRegistry(tmp_path)
    member = first.files[0]
    second_selection = StageArtifactRef(
        stage_id=second.stage_id, artifact_name=second.artifact_name
    )
    registry.register_artifact(
        member.snapshot,
        second_selection,
        ResolvedSingleFileArtifact(relative_path=member.file.path, file=member.file),
    )
    registry.set_retention(member.snapshot, second_selection, "offload")
    observe = artifact_module._observe_local_copy
    counts = {"policy": 0, "stat": 0, "backings": 0}
    backing = artifact_module._recorded_remote_copies
    permission = StorageRegistry.offload_permitted

    def counted_policy(connection, identity, *, default_offload):
        """Count the shared-byte policy query across distinct artifact selections."""
        counts["policy"] += 1
        return permission(connection, identity, default_offload=default_offload)

    def counted_stat(*args, **kwargs):
        """Count actual physical copy observations."""
        counts["stat"] += 1
        return observe(*args, **kwargs)

    def counted_backing(*args, **kwargs):
        """Count historical backing reads by shared byte identity."""
        counts["backings"] += 1
        return backing(*args, **kwargs)

    monkeypatch.setattr(
        StorageRegistry, "offload_permitted", staticmethod(counted_policy)
    )
    monkeypatch.setattr(artifact_module, "_observe_local_copy", counted_stat)
    monkeypatch.setattr(artifact_module, "_recorded_remote_copies", counted_backing)
    kept, offloaded, unknown = artifact_storage_many(selected, root=tmp_path)
    assert kept.workspace == offloaded.workspace == unknown.workspace == tmp_path
    assert (kept.preference, offloaded.preference, unknown.preference) == (
        "keep",
        "offload",
        None,
    )
    assert [
        status.members[0].offload_allowed_by_policy
        for status in (kept, offloaded, unknown)
    ] == [False, False, None]
    assert (
        kept.members[0].local == offloaded.members[0].local == unknown.members[0].local
    )
    assert counts == {"policy": 1, "stat": 1, "backings": 1}

    registry.set_retention(
        member.snapshot,
        StageArtifactRef(stage_id=first.stage_id, artifact_name=first.artifact_name),
        "offload",
    )
    refreshed = artifact_storage_many(selected, root=tmp_path)
    assert [status.preference for status in refreshed] == ["offload", "offload", None]
    assert [status.members[0].offload_allowed_by_policy for status in refreshed] == [
        True,
        True,
        None,
    ]
    assert counts == {"policy": 2, "stat": 2, "backings": 2}
