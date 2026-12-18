"""Tests for bounded attempt workspaces, journals, and local workers."""

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from viper._source import RunFetcher
from viper._workers.objects import LiveOutputObjects, local_object
from viper.artifact_values import _FileObject
from viper.execution._recovery import (
    read_abandoned_attempts,
    reconcile_abandoned_attempts,
)
from viper.journal import DurableJournal, JournalEntry
from viper.references import GitFileRef, PlanFile
from viper.reuse import input_identity
from viper.roles import DataRole
from viper.storage import ArtifactStore
from viper.worker import (
    WorkerError,
    WorkerRequest,
    execute_worker,
)
from viper.workspace import (
    AttemptWorkspace,
    RunWorkspaceLock,
    WorkspaceError,
    attempt_directories,
    stored_input_path,
)


def test_workspace_enforces_exclusive_run_ownership(tmp_path: Path) -> None:
    """Reject a second owner while one run-workspace lock is active."""
    run = "01JABCDEFGHJKMNPQRSTVWXYZ"
    workspace = AttemptWorkspace.create(tmp_path, run, 1)
    owner = RunWorkspaceLock.for_run(tmp_path, run)
    assert owner.path == workspace.root.parent / ".active.lock"
    assert workspace.terminal == workspace.root / "resolved.yaml"
    for name in ("control", "source", "inputs", "stages", "measurements", "logs"):
        directory = getattr(workspace, name)
        assert directory == workspace.root / name and directory.is_dir()
    with owner, pytest.raises(WorkspaceError, match="active owner"):
        owner.acquire()
    with owner:
        assert owner.held


def test_workspace_rejects_path_escape(tmp_path: Path) -> None:
    """Keep resolved attempt paths beneath the attempt root."""
    workspace = AttemptWorkspace.create(tmp_path, "01JABCDEFGHJKMNPQRSTVWXYZ", 1)

    with pytest.raises(WorkspaceError, match="escapes"):
        workspace.resolve("../../outside")


def test_attempt_allocator_uses_durable_workspace_history(tmp_path: Path) -> None:
    """Allocate one greater than every persisted attempt workspace ID."""
    run_id = "01JABCDEFGHJKMNPQRSTVWXYZ"
    AttemptWorkspace.create(tmp_path, run_id, 1)
    AttemptWorkspace.create(tmp_path, run_id, 3)

    run_root = tmp_path / run_id
    (run_root / "attempt-00").mkdir()
    (run_root / "attempt-04").mkdir()
    (run_root / "attempt-7").write_text("not a directory")
    assert set(attempt_directories(run_root)) == {1, 3}
    assert max(attempt_directories(run_root), default=0) + 1 == 4
    (run_root / "attempt-8").symlink_to(run_root / "attempt-3")
    with pytest.raises(WorkspaceError, match="symlink"):
        max(attempt_directories(run_root), default=0) + 1


def test_stored_input_path_preserves_name_inside_attempt_namespace() -> None:
    """Keep the declared filename while isolating each consuming attempt."""
    path = stored_input_path(
        run_id="01JABCDEFGHJKMNPQRSTVWXYZ",
        attempt_id=2,
        stage_id="evaluate",
        input_name="reference_predictions",
        declared_path="inputs/parity/historical_predictions.npz",
    )

    assert path == (
        ".viper/workspaces/01JABCDEFGHJKMNPQRSTVWXYZ/attempt-2/"
        "inputs/evaluate/reference_predictions/parity/historical_predictions.npz"
    )


def test_run_lock_coordinates_distinct_workspace_objects(tmp_path: Path) -> None:
    """Reject a second coordinator until the operating system releases ownership."""
    run_id = "01JABCDEFGHJKMNPQRSTVWXYZ"
    first = RunWorkspaceLock.for_run(tmp_path, run_id)
    second = RunWorkspaceLock.for_run(tmp_path, run_id)
    first.acquire()

    with pytest.raises(WorkspaceError, match="active owner"):
        second.acquire()

    first.release()
    second.acquire()
    second.release()


def test_journal_persists_ordered_attempt_transitions(tmp_path: Path) -> None:
    """Recover the latest attempt state from synchronized JSON Lines entries."""
    journal = DurableJournal(tmp_path / "control" / "journal.jsonl")
    now = datetime.now(UTC)

    journal.append("allocated", "attempt allocated", recorded_at=now)
    journal.append("preflighting", "preflight started", recorded_at=now)

    assert [entry.sequence for entry in journal.read()] == [1, 2]
    assert journal.latest().state == "preflighting"  # type: ignore[union-attr]


def test_journal_rejects_invalid_attempt_transition(tmp_path: Path) -> None:
    """Reject a durable state change outside the coordinator state machine."""
    journal = DurableJournal(tmp_path / "control" / "journal.jsonl")
    now = datetime.now(UTC)
    journal.append("allocated", "attempt allocated", recorded_at=now)

    with pytest.raises(ValueError, match="allocated -> publishing_stage"):
        journal.append("publishing_stage", "invalid publication", recorded_at=now)


def test_journal_rejects_invalid_persisted_history(tmp_path: Path) -> None:
    """Reject a journal whose stored entries violate the state machine."""
    path = tmp_path / "control" / "journal.jsonl"
    path.parent.mkdir(parents=True)
    now = datetime.now(UTC)
    entries = (
        JournalEntry(
            sequence=1,
            state="allocated",
            recorded_at=now,
            event="attempt allocated",
        ),
        JournalEntry(
            sequence=2,
            state="closing_attempt",
            recorded_at=now,
            event="invalid close",
        ),
    )
    path.write_text(
        "".join(f"{entry.model_dump_json()}\n" for entry in entries),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="allocated -> closing_attempt"):
        DurableJournal(path).read()


def test_trusted_local_worker_receives_context_path(tmp_path: Path) -> None:
    """Supply the versioned context path through the worker environment."""
    context = tmp_path / "control" / "context.json"
    context.parent.mkdir()
    context.write_text(json.dumps({"schema_version": 1}), encoding="utf-8")
    request = WorkerRequest(
        workspace_root=tmp_path,
        working_directory=tmp_path,
        context_path=context,
        command=(
            sys.executable,
            "-c",
            "import os; print(os.environ['VIPER_CONTEXT_PATH'])",
        ),
    )

    result = execute_worker(request)

    assert result.stdout.decode().strip() == str(context)


def test_trusted_local_worker_enforces_timeout(tmp_path: Path) -> None:
    """Terminate a local worker after its declared process duration."""
    context = tmp_path / "context.json"
    context.write_text("{}", encoding="utf-8")
    request = WorkerRequest(
        workspace_root=tmp_path,
        working_directory=tmp_path,
        context_path=context,
        command=(sys.executable, "-c", "import time; time.sleep(1)"),
        timeout_seconds=0.01,
    )

    with pytest.raises(WorkerError, match="timeout"):
        execute_worker(request)


def test_stage_inputs_are_read_only_objects(tmp_path: Path) -> None:
    """Expose content and named bundle members without a second copy."""
    first = tmp_path / "a.bin"
    second = tmp_path / "b.bin"
    first.write_bytes(b"same")
    second.write_bytes(b"same")
    a = local_object(first, input_identity("data", DataRole.TRAIN, first).files)
    b = local_object(second, input_identity("data", DataRole.TRAIN, second).files)
    assert isinstance(a, _FileObject) and isinstance(b, _FileObject)
    assert a == b
    with a.open() as stream:
        assert stream.read() == b"same"
        assert not stream.writable()
        assert stream.seekable()
    assert stream.closed
    bundle = local_object(
        tmp_path, input_identity("data", DataRole.TRAIN, tmp_path).files
    )
    assert not isinstance(bundle, _FileObject)
    assert tuple(bundle) == ("a.bin", "b.bin")
    assert bundle["b.bin"].read_bytes() == b"same"


def test_scientific_input_rejects_path_coercion(tmp_path: Path) -> None:
    """Reject implicit filesystem access and writes through an input value."""
    path = tmp_path / "data.bin"
    path.write_bytes(b"data")
    value = local_object(path, input_identity("data", DataRole.TRAIN, path).files)
    assert isinstance(value, _FileObject)
    assert not hasattr(value, "path")
    assert not hasattr(value, "__fspath__")
    with pytest.raises(TypeError):
        Path(value)  # type: ignore[arg-type]
    with value.open() as stream:
        with pytest.raises(OSError):
            stream.write(b"changed")
    assert path.read_bytes() == b"data"


def test_live_output_value_rejects_changed_bytes(tmp_path: Path) -> None:
    """Bind a mutable sink's identity at selection and check it on each open."""
    target = tmp_path / "output.bin"
    target.write_bytes(b"before")
    outputs = LiveOutputObjects({"value": target})
    value = outputs["value"]
    assert isinstance(value, _FileObject)
    with value.open() as stream:
        assert stream.read() == b"before"
        assert stream.seek(0) == 0
        assert stream.read() == b"before"
    target.write_bytes(b"after!")
    with pytest.raises(ValueError, match="live output bytes differ"):
        value.read_bytes()
    selected = outputs["value"]
    assert isinstance(selected, _FileObject)
    assert selected.read_bytes() == b"after!"
    assert value.identity != selected.identity


def test_live_bundle_member_rejects_rewrite_and_symlink(tmp_path: Path) -> None:
    """Keep member names fixed and reject a stale or redirected member."""
    bundle = tmp_path / "bundle"
    nested = bundle / "nested"
    nested.mkdir(parents=True)
    first = bundle / "a.bin"
    first.write_bytes(b"one")
    second = nested / "b.bin"
    second.write_bytes(b"two")
    outputs = LiveOutputObjects({"bundle": bundle})
    selected = outputs["bundle"]
    assert not isinstance(selected, _FileObject)
    assert tuple(selected) == ("a.bin", "nested/b.bin")
    assert selected["nested/b.bin"].read_bytes() == b"two"
    second.write_bytes(b"new")
    with pytest.raises(ValueError, match="live output bytes differ"):
        selected["nested/b.bin"].read_bytes()
    assert selected["a.bin"].read_bytes() == b"one"
    other = tmp_path / "other"
    nested.rename(other)
    nested.symlink_to(other, target_is_directory=True)
    with pytest.raises(ValueError, match="symbolic link"):
        selected["nested/b.bin"].read_bytes()


def test_bundle_identity_preserves_members_not_single_file_names(
    tmp_path: Path,
) -> None:
    """Renaming a blob preserves its identity; renaming a member changes its tree."""
    first = tmp_path / "first.bin"
    first.write_bytes(b"same")
    before = input_identity("data", DataRole.TRAIN, first)
    original_tree = input_identity("data", DataRole.TRAIN, tmp_path)
    renamed = first.rename(tmp_path / "other.bin")
    assert before == input_identity("data", DataRole.TRAIN, renamed)
    assert original_tree != input_identity("data", DataRole.TRAIN, tmp_path)


@pytest.mark.parametrize("change", ["journal", "terminal"])
def test_abandoned_allocation_rejects_changed_evidence(
    tmp_path: Path, change: str
) -> None:
    """Recovery may not replace evidence that appeared after plan selection."""
    run_id = "01JABCDEFGHJKMNPQRSTVWXYZ"
    run_root = f"experiments/demo/runs/baseline/{run_id}"
    workspace_root = tmp_path / ".viper/workspaces"
    repository = "https://github.com/example/project"
    plan = PlanFile.at(
        sha256="a" * 64,
        bytes=1,
        stored_at=GitFileRef(
            repository=repository, commit="b" * 40, path=f"{run_root}/spec.yaml"
        ),
    )
    with RunWorkspaceLock.for_run(workspace_root, run_id):
        workspace = AttemptWorkspace.create(workspace_root, run_id, 1)
        journal = DurableJournal(workspace.control / "journal.jsonl")
        journal.append(
            "allocated",
            "allocate",
            recorded_at=datetime.now(UTC),
            details={"purpose": "run", "plan": plan.model_dump(mode="json")},
        )
        with RunFetcher(tmp_path, ArtifactStore(tmp_path), repository) as fetcher:
            abandoned = read_abandoned_attempts({1: workspace.root}, {}, fetcher)
        terminal = tmp_path / run_root / "attempts/1/resolved.yaml"
        if change == "journal":
            journal.append(
                "preflighting", "new evidence", recorded_at=datetime.now(UTC)
            )
        else:
            terminal.parent.mkdir(parents=True)
            terminal.write_bytes(b"new terminal evidence")
        raw = journal.path.read_bytes()
        with pytest.raises(WorkspaceError, match="evidence changed|appeared"):
            reconcile_abandoned_attempts(tmp_path, run_root, "local", plan, abandoned)
        assert journal.path.read_bytes() == raw
        if change == "terminal":
            assert terminal.read_bytes() == b"new terminal evidence"
