"""Exercise native reader lifetimes and process-exit cleanup protection."""

from __future__ import annotations

import hashlib
import multiprocessing
import os
from multiprocessing.synchronize import Event
from pathlib import Path
from unittest.mock import Mock

import pytest

from tests.fixtures import corrupt_cached_file
from viper._cloud import source_file
from viper._file_identity import identify_path, verification_scope
from viper._source import RunFetcher
from viper._storage_locks import PayloadLocks, WorkflowReaders
from viper._verified_cache import VerifiedObjectCache
from viper.artifact_values import open_file
from viper.evidence import VerificationError
from viper.references import _FileIdentity
from viper.reuse import input_identity
from viper.roles import DataRole
from viper.storage import ArtifactStore, workflow


def _identity() -> _FileIdentity:
    """Return one valid content identity used only to name a lock."""
    return _FileIdentity(sha256="1" * 64, bytes=8)


def _reader_process(root: str, ready: Event, finish: Event) -> None:
    """Exit abruptly while holding a reader so the OS must release it."""
    with PayloadLocks(Path(root)).reader(_identity()):
        ready.set()
        if not finish.wait(10):
            os._exit(2)
        os._exit(0)


def test_reader_defers_cleanup_until_workflow_completion(tmp_path: Path) -> None:
    """A later admitted consumer keeps its payload resident between stage calls."""
    locks = PayloadLocks(tmp_path)
    with WorkflowReaders(locks) as readers:
        readers.hold(_identity())
        with locks.exclusive(_identity()) as acquired:
            assert not acquired
        readers.hold(_identity())
        with locks.exclusive(_identity()) as acquired:
            assert not acquired
    with locks.exclusive(_identity()) as acquired:
        assert acquired


def test_overlapping_workflows_keep_independent_reader_holds(tmp_path: Path) -> None:
    """One completed workflow cannot release another workflow's reader."""
    locks = PayloadLocks(tmp_path)
    first = WorkflowReaders(locks)
    second = WorkflowReaders(locks)
    try:
        first.hold(_identity())
        second.hold(_identity())
        first.close()
        with locks.exclusive(_identity()) as acquired:
            assert not acquired
    finally:
        first.close()
        second.close()
    with locks.exclusive(_identity()) as acquired:
        assert acquired


def test_exception_releases_reader_without_authorizing_deletion(tmp_path: Path) -> None:
    """Reader lifetime ends on failure; publication and retention gates still apply."""
    locks = PayloadLocks(tmp_path)
    with pytest.raises(RuntimeError, match="experiment failed"):
        with WorkflowReaders(locks) as readers:
            readers.hold(_identity())
            raise RuntimeError("experiment failed")
    with locks.exclusive(_identity()) as acquired:
        assert acquired


def test_process_exit_releases_reader_without_a_registry_counter(
    tmp_path: Path,
) -> None:
    """An interrupted worker leaves no permanent reader subscription or count."""
    context = multiprocessing.get_context("spawn")
    ready = context.Event()
    finish = context.Event()
    process = context.Process(
        target=_reader_process,
        args=(str(tmp_path), ready, finish),
    )
    process.start()
    locks = PayloadLocks(tmp_path)
    try:
        assert ready.wait(10)
        with locks.exclusive(_identity()) as acquired:
            assert not acquired
        finish.set()
        process.join(10)
        assert process.exitcode == 0
        with locks.exclusive(_identity()) as acquired:
            assert acquired
    finally:
        finish.set()
        if process.is_alive():
            process.kill()
        process.join(10)


def test_closed_workflow_rejects_new_readers(tmp_path: Path) -> None:
    """A completed scope cannot silently acquire untracked new readers."""
    readers = WorkflowReaders(PayloadLocks(tmp_path))
    readers.close()
    with pytest.raises(RuntimeError, match="already closed"):
        readers.hold(_identity())


@pytest.mark.parametrize(
    "route", ["lookup", "read", "resolve", "read_resolved", "adopt"]
)
def test_writable_cache_hit_detaches_existing_links(tmp_path: Path, route: str) -> None:
    """A legacy cache entry may still share an inode with a user's output."""
    store = ArtifactStore(tmp_path)
    reference = store.resolved_files({"atlas.bin": b"original"})[0]
    cache = store.downloads
    path = cache.path(reference)
    path.chmod(0o644)
    output = tmp_path / "output.bin"
    output.hardlink_to(path)

    if route == "lookup":
        assert cache.lookup(reference) == path
    elif route == "read":
        assert cache.read(reference) == b"original"
    elif route == "resolve":
        assert store.resolve(reference) == path
    elif route == "read_resolved":
        assert store.read_resolved(reference) == (b"original", path)
    else:
        assert store.adopt_verified_reference(reference, path) == path

    assert not path.stat().st_mode & 0o222
    assert not output.samefile(path)
    assert output.stat().st_mode & 0o200
    output.write_bytes(b"modified")
    assert store.resolve(reference).read_bytes() == b"original"


def test_workflow_reuses_checked_payload_but_rehashes_changed_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reuse a live observation, never a persisted stat-only trust decision."""
    (tmp_path / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
    )
    store = ArtifactStore(tmp_path)
    reference = store.resolved_files({"atlas.bin": b"original"})[0]
    original_hash = hashlib.file_digest
    checked = []

    def count(stream, *args, **kwargs):
        """Count complete SHA-256 verification calls."""
        if os.fstat(stream.fileno()).st_size == reference.bytes:
            checked.append(stream.name)
        return original_hash(stream, *args, **kwargs)

    monkeypatch.setattr(hashlib, "file_digest", count)
    with workflow(tmp_path):
        with RunFetcher(tmp_path, store, "") as first:
            path = first.path(reference)
        assert len(checked) == 1
        assert store.adopt_verified_reference(reference, path) == path
        with RunFetcher(tmp_path, ArtifactStore(tmp_path), "") as second:
            assert second.path(reference) == path
        assert len(checked) == 1
        with PayloadLocks(tmp_path).exclusive(reference) as acquired:
            assert not acquired
        corrupt_cached_file(path, b"modified")
        with pytest.raises(VerificationError, match="SHA-256 mismatch"):
            ArtifactStore(tmp_path).resolve(reference)
        assert len(checked) > 1


@pytest.mark.parametrize("replace", [False, True])
def test_checked_observation_rejects_changed_file_at_worker_open(
    tmp_path: Path, replace: bool
) -> None:
    """Neither overwrites nor replacements can consume a stale checked identity."""
    path = tmp_path / "payload"
    path.write_bytes(b"original")
    identity = _FileIdentity(sha256=hashlib.sha256(b"original").hexdigest(), bytes=8)
    observation = VerifiedObjectCache.observe_path(identity, path)
    if replace:
        path.unlink()
    path.write_bytes(b"modified")
    with pytest.raises(ValueError, match="changed before opening"):
        with open_file(path, expected=identity, observation=observation):
            pytest.fail("changed bytes must not reach a consumer")


def test_post_hash_mutation_never_becomes_verified(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An observation must come from the same stable descriptor that was hashed."""
    (tmp_path / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
    )
    path = tmp_path / "payload"
    path.write_bytes(b"original")
    identity = _FileIdentity(sha256=hashlib.sha256(b"original").hexdigest(), bytes=8)
    digest = hashlib.file_digest

    def mutate(stream, *args, **kwargs):
        result = digest(stream, *args, **kwargs)
        path.write_bytes(b"modified")
        return result

    with workflow(tmp_path):
        monkeypatch.setattr(hashlib, "file_digest", mutate)
        with pytest.raises(VerificationError, match="changed during verification"):
            VerifiedObjectCache.observe_path(identity, path)
        monkeypatch.setattr(hashlib, "file_digest", digest)
        with pytest.raises(VerificationError, match="SHA-256 mismatch"):
            VerifiedObjectCache.observe_path(identity, path)


def test_transfer_capture_and_reader_share_only_unchanged_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One full pass per unchanged payload per workflow, including after replacement."""
    path = tmp_path / "body"
    path.write_bytes(b"original")
    digest = Mock(wraps=hashlib.file_digest)
    monkeypatch.setattr(hashlib, "file_digest", digest)
    with verification_scope({}):
        expected, _ = identify_path(path)
        member = source_file(tmp_path, "out.bin", path)
        (input_file,) = input_identity("data", DataRole.TRAIN, path).files
        assert member.sha256 == input_file.sha256 == expected.sha256
        VerifiedObjectCache.observe_path(member, path)
        assert digest.call_count == 1
        with pytest.raises(VerificationError, match="SHA-256 mismatch"):
            VerifiedObjectCache.observe_path(_identity(), path)
        replacement = tmp_path / "replacement"
        replacement.write_bytes(b"modified")
        os.replace(replacement, path)
        with pytest.raises(VerificationError, match="SHA-256 mismatch"):
            VerifiedObjectCache.observe_path(member, path)
        assert digest.call_count == 2
        assert source_file(tmp_path, "out.bin", path).sha256 != member.sha256
    assert digest.call_count == 3
    with verification_scope({}):
        identify_path(path)
    assert digest.call_count == 4
