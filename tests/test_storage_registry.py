"""Observe inventory persistence and shared physical binding behavior."""

import hashlib
import sqlite3
from pathlib import Path
from typing import Literal

import pytest
from pydantic import ValidationError

from viper._cloud import (
    LocalSource,
    RevisionManifest,
    SnapshotCopy,
    SnapshotInventory,
    SnapshotSources,
    canonical_json_bytes,
    manifest_revision,
)
from viper._storage_registry import StorageRegistry, StorageRegistryError
from viper._verification.storage import read_resolved_file
from viper.artifact_values import (
    ArtifactPointer,
    ResolvedSingleFileArtifact,
    StageArtifactRef,
)
from viper.evidence import VerificationError
from viper.references import (
    GcsStageResultSnapshotRef,
    HuggingFaceStageResultSnapshotRef,
    LocalStageResultSnapshotRef,
    RunFile,
    SnapshotFileRef,
    StoredFile,
    snapshot_location,
)


def _inventory(root: Path, files: dict[str, bytes]) -> SnapshotInventory:
    """Build an original local inventory using the shared revision function."""
    members = tuple(
        SnapshotFileRef(
            path=path, sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw)
        )
        for path, raw in sorted(files.items())
    )
    return SnapshotInventory(
        source=LocalStageResultSnapshotRef(
            workspace=root, commit=manifest_revision(members)
        ),
        source_files=members,
    )


def _location(
    root: Path,
    path: Path,
    *,
    custody: Literal["output", "cache", "external"] = "output",
) -> LocalSource:
    """Capture a real source observation after its producer has finished."""
    status = path.stat()
    return LocalSource(
        path=path.relative_to(root).as_posix(),
        observed_stat=(
            status.st_dev,
            status.st_ino,
            status.st_mtime_ns,
            status.st_ctime_ns,
        ),
        custody=custody,
    )


def test_unregistered_lookup_does_not_initialize_storage(tmp_path: Path) -> None:
    """Leave legacy lookup free of registry creation or payload writes."""
    registry = StorageRegistry(tmp_path)
    inventory = _inventory(tmp_path, {"weights.pt": b"weights"})

    assert registry.snapshot(inventory.source) is None
    assert not registry.path.exists()
    assert not registry.store_root.exists()


def test_inventory_survives_restart_and_payload_absence(tmp_path: Path) -> None:
    """Keep full declared membership after one member disappears locally."""
    weights = tmp_path / "model.pt"
    report = tmp_path / "report.json"
    weights.write_bytes(b"weights")
    report.write_bytes(b"{}")
    inventory = _inventory(tmp_path, {"weights.pt": b"weights", "report.json": b"{}"})
    record = SnapshotSources(
        inventory=inventory,
        locations={
            "weights.pt": (_location(tmp_path, weights),),
            "report.json": (_location(tmp_path, report),),
        },
    )
    registry = StorageRegistry(tmp_path)
    registry.register_snapshot(record)
    registry.register_snapshot(record)
    weights.unlink()

    reopened = StorageRegistry(tmp_path).snapshot(inventory.source)

    assert reopened is not None
    assert reopened.inventory == inventory
    assert tuple(file.path for file in reopened.inventory.source_files) == (
        "report.json",
        "weights.pt",
    )
    assert reopened.locations == record.locations
    assert report.read_bytes() == b"{}"


def test_equal_content_shares_original_without_another_payload(tmp_path: Path) -> None:
    """Share a verified physical payload across independently registered snapshots."""
    original = tmp_path / "checkpoint.pt"
    original.write_bytes(b"weights")
    first = _inventory(tmp_path, {"weights.pt": b"weights"})
    second = _inventory(tmp_path, {"reused.pt": b"weights"})
    registry = StorageRegistry(tmp_path)
    location = registry.record_materialization(
        first.source_files[0], original, custody="output"
    )
    assert registry.snapshot(first.source) is None
    registry.register_snapshot(SnapshotSources(inventory=first))
    registry.register_snapshot(SnapshotSources(inventory=second))

    shared = registry.snapshot(second.source)

    assert shared is not None
    assert first.source != second.source
    assert shared.inventory == second
    assert shared.locations["reused.pt"] == (location,)
    assert original.read_bytes() == b"weights"


def test_registered_inventory_cannot_change(tmp_path: Path) -> None:
    """Reject changed membership under one exact cloud snapshot address."""
    local = _inventory(tmp_path, {"weights.pt": b"weights"})
    source = GcsStageResultSnapshotRef(
        bucket="test-bucket", owner="machina", workspace="jep", revision="a" * 64
    )
    original = SnapshotInventory(source=source, source_files=local.source_files)
    changed = SnapshotInventory(
        source=source,
        source_files=(
            SnapshotFileRef(path="extra.bin", sha256="b" * 64, bytes=1),
            *local.source_files,
        ),
    )
    registry = StorageRegistry(tmp_path)
    registry.register_snapshot(SnapshotSources(inventory=original))

    with pytest.raises(StorageRegistryError, match="inventory changed"):
        registry.register_snapshot(SnapshotSources(inventory=changed))

    saved = registry.snapshot(source)
    assert saved is not None
    assert saved.inventory == original


def test_custody_conflict_rolls_back_new_snapshot(tmp_path: Path) -> None:
    """Do not acquire ownership of an existing external physical path."""
    original = tmp_path / "dataset.bin"
    original.write_bytes(b"data")
    first = _inventory(tmp_path, {"input.bin": b"data"})
    second = _inventory(tmp_path, {"claimed.bin": b"data"})
    registry = StorageRegistry(tmp_path)
    registry.register_snapshot(
        SnapshotSources(
            inventory=first,
            locations={
                "input.bin": (_location(tmp_path, original, custody="external"),)
            },
        )
    )

    with pytest.raises(StorageRegistryError, match="another binding"):
        registry.register_snapshot(
            SnapshotSources(
                inventory=second,
                locations={"claimed.bin": (_location(tmp_path, original),)},
            )
        )

    assert registry.snapshot(second.source) is None
    saved = registry.snapshot(first.source)
    assert saved is not None
    assert saved.locations["input.bin"][0].custody == "external"
    assert original.read_bytes() == b"data"


def test_source_replacement_before_registration_is_rejected(tmp_path: Path) -> None:
    """Reject a saved observation whose path now names a replacement file."""
    original = tmp_path / "checkpoint.pt"
    original.write_bytes(b"weights")
    stale = _location(tmp_path, original)
    replacement = tmp_path / "replacement.pt"
    replacement.write_bytes(b"weights")
    replacement.replace(original)
    inventory = _inventory(tmp_path, {"weights.pt": b"weights"})
    registry = StorageRegistry(tmp_path)

    with pytest.raises(StorageRegistryError, match="source changed"):
        registry.register_snapshot(
            SnapshotSources(inventory=inventory, locations={"weights.pt": (stale,)})
        )

    assert registry.snapshot(inventory.source) is None


def test_dataset_reseal_retires_only_its_old_binding(tmp_path: Path) -> None:
    """Keep original inventory while a declared dataset path gains a new version."""
    dataset = tmp_path / "dataset.bin"
    dataset.write_bytes(b"old data")
    first = _inventory(tmp_path, {"input.bin": b"old data"})
    registry = StorageRegistry(tmp_path)
    old = _location(tmp_path, dataset, custody="external")
    registry.register_snapshot(
        SnapshotSources(inventory=first, locations={"input.bin": (old,)})
    )
    dataset.write_bytes(b"new data")
    second = _inventory(tmp_path, {"input.bin": b"new data"})
    current = _location(tmp_path, dataset, custody="external")

    registry.register_snapshot(
        SnapshotSources(inventory=second, locations={"input.bin": (current,)})
    )

    before = registry.snapshot(first.source)
    after = registry.snapshot(second.source)
    assert before is not None and after is not None
    assert before.inventory == first
    assert before.locations["input.bin"][0].retired
    assert after.locations["input.bin"] == (current,)
    assert dataset.read_bytes() == b"new data"


def test_invalidating_external_binding_does_not_delete_file(tmp_path: Path) -> None:
    """Permit stale input-binding invalidation without granting deletion custody."""
    dataset = tmp_path / "dataset.bin"
    dataset.write_bytes(b"data")
    inventory = _inventory(tmp_path, {"input.bin": b"data"})
    location = _location(tmp_path, dataset, custody="external")
    registry = StorageRegistry(tmp_path)
    registry.register_snapshot(
        SnapshotSources(inventory=inventory, locations={"input.bin": (location,)})
    )

    assert registry.retire_materialization(location)
    saved = registry.snapshot(inventory.source)
    assert saved is not None
    assert saved.locations["input.bin"][0].retired
    assert dataset.read_bytes() == b"data"


@pytest.mark.parametrize("batch", (False, True))
def test_verified_cache_repair_defeats_stale_retirement(
    tmp_path: Path, batch: bool
) -> None:
    """Install a verified replacement without letting an older job retire it."""
    cached = tmp_path / "cached.bin"
    cached.write_bytes(b"weights")
    inventory = _inventory(tmp_path, {"weights.pt": b"weights"})
    old = _location(tmp_path, cached, custody="cache")
    registry = StorageRegistry(tmp_path)
    registry.register_snapshot(
        SnapshotSources(inventory=inventory, locations={"weights.pt": (old,)})
    )
    replacement = tmp_path / "verified.bin"
    replacement.write_bytes(b"weights")
    replacement.replace(cached)

    if batch:
        current = _location(tmp_path, cached, custody="cache")
        registry.register_snapshot(
            SnapshotSources(inventory=inventory, locations={"weights.pt": (current,)})
        )
    else:
        current = registry.record_materialization(inventory.source_files[0], cached)

    assert not registry.retire_materialization(old)
    saved = registry.snapshot(inventory.source)
    assert saved is not None
    assert saved.locations["weights.pt"] == (current,)
    assert not current.retired
    assert cached.read_bytes() == b"weights"


def test_retirement_preserves_inventory_and_does_not_unlink(tmp_path: Path) -> None:
    """Record release without giving the registry independent deletion authority."""
    output = tmp_path / "checkpoint.pt"
    output.write_bytes(b"weights")
    inventory = _inventory(tmp_path, {"weights.pt": b"weights"})
    location = _location(tmp_path, output)
    registry = StorageRegistry(tmp_path)
    registry.register_snapshot(
        SnapshotSources(inventory=inventory, locations={"weights.pt": (location,)})
    )

    assert registry.retire_materialization(location)
    assert not registry.retire_materialization(location)
    saved = registry.snapshot(inventory.source)
    assert saved is not None
    assert saved.inventory == inventory
    assert saved.locations["weights.pt"][0].retired
    assert output.read_bytes() == b"weights"


def test_registered_index_corruption_does_not_become_unmanaged(tmp_path: Path) -> None:
    """Fail closed when saved membership no longer matches its inventory."""
    inventory = _inventory(tmp_path, {"weights.pt": b"weights"})
    registry = StorageRegistry(tmp_path)
    registry.register_snapshot(SnapshotSources(inventory=inventory))
    with sqlite3.connect(registry.path) as connection:
        connection.execute("DELETE FROM snapshot_members")

    with pytest.raises(StorageRegistryError, match="membership index differs"):
        registry.snapshot(inventory.source)


def test_corrupt_registry_does_not_become_unmanaged(tmp_path: Path) -> None:
    """Distinguish absent metadata from an existing unreadable registry."""
    registry = StorageRegistry(tmp_path)
    registry.path.parent.mkdir(parents=True)
    registry.path.write_bytes(b"not a SQLite database")
    inventory = _inventory(tmp_path, {"weights.pt": b"weights"})

    with pytest.raises(StorageRegistryError, match="registry is invalid"):
        registry.snapshot(inventory.source)


def test_pending_publication_protects_shared_bytes_after_restart(
    tmp_path: Path,
) -> None:
    """Keep an equal-content snapshot protected until its upload completes."""
    first = _inventory(tmp_path, {"first.pt": b"weights"})
    second = _inventory(tmp_path, {"second.pt": b"weights"})
    registry = StorageRegistry(tmp_path)
    for inventory in (first, second):
        assert isinstance(inventory.source, LocalStageResultSnapshotRef)
        registry.register_snapshot(SnapshotSources(inventory=inventory))
    registry.pin_source(first.source, "operation:first")
    reopened = StorageRegistry(tmp_path)
    with reopened._transaction() as cnx:
        assert reopened.source_is_pending(second.source_files[0], cnx)
    reopened.unpin_source("operation:first")
    with reopened._transaction() as cnx:
        assert not reopened.source_is_pending(first.source_files[0], cnx)


def test_verified_backing_survives_source_removal_and_checks_proof(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Restore shared bytes from another snapshot while rejecting changed proof."""
    first = _inventory(tmp_path, {"first.pt": b"weights"})
    second = _inventory(tmp_path, {"second.pt": b"weights"})
    manifest = RevisionManifest(
        owner="machina",
        workspace="offload",
        revision=manifest_revision(first.source_files),
        files=first.source_files,
    )
    copy = SnapshotCopy(
        source=first.source,
        source_files=first.source_files,
        expected=manifest,
        dependencies_sha256=hashlib.sha256(b"[]").hexdigest(),
        previous_head=None,
        published=GcsStageResultSnapshotRef(
            bucket="verified-artifacts",
            owner="machina",
            workspace="offload",
            revision=manifest.revision,
        ),
    )
    proof = tmp_path / "proof.json"
    registry = StorageRegistry(tmp_path)

    def interrupted(*args: object, **kwargs: object) -> None:
        """Fail after the exact proof is installed, before database indexing."""
        raise OSError("simulated interruption")

    with monkeypatch.context() as patch:
        patch.setattr(registry, "register_snapshot", interrupted)
        with pytest.raises(OSError, match="simulated interruption"):
            registry.persist_backing(copy, "proof.json")
    assert proof.read_bytes() == canonical_json_bytes(copy)
    assert registry.backings(first.source) == ()
    registry.register_backing(copy, "proof.json")
    registry.persist_backing(copy, "proof.json")
    registry.register_snapshot(SnapshotSources(inventory=second))
    reopened = StorageRegistry(tmp_path)
    assert reopened.backings(second.source) == ()
    assert reopened.backings(second.source, second.source_files[0]) == (copy,)
    proof.write_bytes(proof.read_bytes() + b" ")
    with pytest.raises(StorageRegistryError, match="proof changed"):
        reopened.backings(second.source, second.source_files[0])


def test_wal_registry_still_accepts_explicit_writes(tmp_path: Path) -> None:
    """Preserve metadata mutation while observation rejects WAL side effects."""
    registry = StorageRegistry(tmp_path)
    first = _inventory(tmp_path, {"first.bin": b"first"})
    registry.register_snapshot(SnapshotSources(inventory=first))
    with sqlite3.connect(registry.path) as connection:
        assert connection.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
    second = _inventory(tmp_path, {"second.bin": b"second"})

    registry.register_snapshot(SnapshotSources(inventory=second))

    with sqlite3.connect(registry.path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM snapshots").fetchone()[0] == 2
        assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_pinned_occurrence_survives_relocation_only_after_verification(
    tmp_path: Path,
) -> None:
    """Resolve one pin through all three providers and reject changed evidence."""
    raw = b"sealed run"
    member = _inventory(tmp_path, {"runs/one/resolved.yaml": raw}).source_files[0]
    local = LocalStageResultSnapshotRef(
        workspace=tmp_path, commit=manifest_revision((member,))
    )
    gcs = GcsStageResultSnapshotRef(
        bucket="archive", owner="owner", workspace="models", revision="c" * 64
    )
    hub = HuggingFaceStageResultSnapshotRef(
        repository="owner/models", repo_type="dataset", commit="b" * 40
    )
    selector = StageArtifactRef(stage_id="fit", artifact_name="model")
    occurrences = []
    for snapshot in (local, gcs, hub):
        location = snapshot_location(snapshot, member.path)
        run = RunFile.at(stored_at=location, sha256=member.sha256, bytes=member.bytes)
        copy = RunFile.model_validate_json(run.model_dump_json())
        assert copy.stored_at == location
        assert copy.snapshot_member() == member
        assert read_resolved_file(copy, fetcher=lambda _: raw) == raw
        for corrupt in (b"sealed rum", raw + b"!"):
            with pytest.raises(VerificationError):
                read_resolved_file(copy, fetcher=lambda _: corrupt)
        occurrences.append(ArtifactPointer(run=copy, artifact=selector).occurrence())
        with pytest.raises(ValidationError):
            StoredFile.model_validate({**snapshot.model_dump(), "path": member.path})
    assert len(set(occurrences)) == 1
    with pytest.raises(ValidationError):
        StoredFile[LocalStageResultSnapshotRef].model_validate(
            {"snapshot": hub, "path": member.path}
        )
    with pytest.raises(ValidationError):
        StoredFile(snapshot=local, path="../escape")


def test_retention_is_scoped_to_copy_and_original_selection(tmp_path: Path) -> None:
    """Identical bytes may be kept in one store and offloaded from another."""
    registry = StorageRegistry(tmp_path)
    first, second = (
        _inventory(root, {"model": b"same", "state": b"same"})
        for root in (tmp_path, tmp_path / "replica")
    )
    selection = StageArtifactRef(stage_id="fit", artifact_name="model")
    sibling = StageArtifactRef(stage_id="fit", artifact_name="state")
    for inventory in (first, second):
        assert isinstance(inventory.source, LocalStageResultSnapshotRef)
        registry.register_snapshot(SnapshotSources(inventory=inventory))
        for name, file in zip(
            (selection, sibling), inventory.source_files, strict=True
        ):
            artifact = ResolvedSingleFileArtifact(relative_path=file.path, file=file)
            registry.register_artifact(inventory.source, name, artifact)
            with pytest.raises(StorageRegistryError, match="selected path"):
                registry.register_artifact(inventory.source, "other", artifact)
    assert isinstance(first.source, LocalStageResultSnapshotRef)
    assert isinstance(second.source, LocalStageResultSnapshotRef)
    registry.set_retention(first.source, selection, "keep")
    registry.set_retention(second.source, selection, "offload")
    assert registry.retention(first.source, selection) == "keep"
    assert registry.retention(first.source, sibling) == "inherit"
    assert registry.retention(second.source, selection) == "offload"
