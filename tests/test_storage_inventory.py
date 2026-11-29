"""Observe immutable local inventory independently of resident payload files."""

from pathlib import Path

import pytest

from viper.references import LocalStageResultSnapshotRef, resolve_snapshot_file_ref
from viper.storage import (
    LocalArtifactStore,
    LocalStoreError,
    content_revision,
    snapshot_file,
)


@pytest.mark.parametrize("complete", (False, True))
def test_unregistered_inventory_rejects_resident_legacy_layout(
    tmp_path: Path,
    complete: bool,
) -> None:
    """Neither complete nor partial historical directories authorize membership."""
    files = {"bundle/a.bin": b"first", "bundle/b.bin": b"second"}
    source = LocalStageResultSnapshotRef(
        workspace=tmp_path, commit=content_revision(files)
    )
    directory = tmp_path / ".viper/store" / source.commit
    for name, raw in files.items():
        if name.endswith("b.bin") and not complete:
            continue
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
    store = LocalArtifactStore(tmp_path)
    with pytest.raises(LocalStoreError, match="inventory is not registered"):
        store.list_snapshot_files(source)
    reference = resolve_snapshot_file_ref(
        source, snapshot_file("bundle/a.bin", files["bundle/a.bin"])
    )
    with pytest.raises(LocalStoreError, match="inventory is not registered"):
        store.resolve(reference)
    assert store.registry.snapshot(source) is None
    assert (directory / "bundle/a.bin").read_bytes() == files["bundle/a.bin"]


def test_registered_inventory_is_persisted_before_eviction(tmp_path: Path) -> None:
    """Publication registers complete membership before any payload disappears."""
    files = {"bundle/a.bin": b"first", "bundle/b.bin": b"second"}
    store = LocalArtifactStore(tmp_path)
    source = store.snapshot(files)
    assert store.list_snapshot_files(source) == tuple(files)
    reference = resolve_snapshot_file_ref(
        source, snapshot_file("bundle/a.bin", files["bundle/a.bin"])
    )
    store.resolve(reference).unlink()
    assert LocalArtifactStore(tmp_path).list_snapshot_files(source) == tuple(files)


def test_registered_inventory_uses_canonical_posix_member_order(tmp_path: Path) -> None:
    """Publication order cannot change the sealed member ordering."""
    files = {"checkpoint/weights.pt": b"weights", "checkpoint.json": b"{}"}
    store = LocalArtifactStore(tmp_path)
    source = store.snapshot(files)
    assert source.commit == content_revision(files)
    assert store.list_snapshot_files(source) == tuple(sorted(files))
