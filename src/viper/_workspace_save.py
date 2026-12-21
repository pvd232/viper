"""Save registered workspace snapshots through the existing publication queue."""

from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from . import _offload, _ontology_cloud
from ._cloud import SnapshotInventory, ViperCloudDestination
from ._offload import (
    Operation,
    PublicationError,
    PublicationRetryError,
    copy_matches_target,
    load_operation,
    read_publication_status,
    retry_publication,
    start_publication_worker,
)
from ._progress import reporting
from ._schema import ProtocolModel
from ._storage_locks import file_lock
from ._storage_registry import StorageRegistry, StorageRegistryError
from .cloud import PublicationTarget
from .references import CloudStageResultSnapshotRef
from .repository import resolve_path
from .serialization import document_digest
from .storage import ArtifactStore, load_storage_settings, workflow


class SaveResult(ProtocolModel):
    """Describe a bounded scan of registered snapshots and publication operations."""

    status: Literal["plan", "complete", "incomplete"]
    resident: int
    unsaved: int
    queued: int
    pending_operations: int
    incomplete_operations: tuple[Path, ...]
    ontology_records: int = 0
    ontology_bindings: int = 0


class WorkspaceStatus(ProtocolModel):
    """Summarize locally registered evidence without contacting cloud storage."""

    root: Path
    destination: str
    snapshots: int
    resident: int
    unsaved: int
    active_operations: int
    pending_operations: int
    failed_operations: int
    ontology_records: int = 0
    ontology_bindings: int = 0
    ontology_unsaved_records: int = 0
    ontology_unsaved_bindings: int = 0


def workspace_status(root: Path) -> WorkspaceStatus:
    """Inspect immutable inventories and publication journals without modifying them."""
    settings = load_storage_settings(root)
    destination = settings.destination
    registry = StorageRegistry(root)
    inventories = registry.inventories()
    resident = sum(
        isinstance(item.source, CloudStageResultSnapshotRef)
        or any(
            copy.source_files == item.source_files
            for copy in registry.backings(item.source)
        )
        for item in inventories
    )
    active = pending = failed = 0
    for path, operation in _operations(root).items():
        if operation.status == "running":
            active += 1
        elif operation.targets and not operation.published:
            if read_publication_status(path).status == "failed":
                failed += 1
            else:
                pending += 1
    store = ArtifactStore(root)
    local = _ontology_cloud.local_state(store)
    records, bindings = _ontology_cloud.local_coverage(
        store, allow_fetch=False
    ).missing(local)
    return WorkspaceStatus(
        root=root,
        destination=(
            f"viper://{destination.owner}/{destination.workspace}"
            if isinstance(destination, ViperCloudDestination)
            else "local"
        ),
        snapshots=len(inventories),
        resident=resident,
        unsaved=len(inventories) - resident,
        active_operations=active,
        pending_operations=pending,
        failed_operations=failed,
        ontology_records=len(local.records),
        ontology_bindings=len(local.bindings),
        ontology_unsaved_records=len(records),
        ontology_unsaved_bindings=len(bindings),
    )


@dataclass(frozen=True)
class _SavePlan:
    """Separate existing journal work from newly registered immutable snapshots."""

    resident: int
    unsaved: int
    snapshots: tuple[SnapshotInventory, ...]
    pending: tuple[Path, ...]
    local_terminals: tuple[Operation, ...]


def _operations(root: Path) -> dict[Path, Operation]:
    directory = resolve_path(root, ".viper/publications", operation="write")
    if not directory.exists():
        return {}
    return {
        child / "operation.json": load_operation(child / "operation.json")
        for child in sorted(directory.iterdir())
        if not child.is_symlink()
        and child.is_dir()
        and re.fullmatch(r"[0-9a-f]{32}", child.name)
        and (child / "operation.json").exists()
    }


def _plan(root: Path, target: PublicationTarget) -> _SavePlan:
    registry = StorageRegistry(root)
    operations = _operations(root)
    pending = []
    enrolled = set()
    completed: dict[str, list[PublicationTarget]] = {}
    terminals = set()
    for path, operation in operations.items():
        if not operation.targets:
            if operation.status == "running":
                pending.append(path)
            continue
        enrolled.update(operation.jobs)
        terminals.update(operation.terminals.values())
        if operation.published:
            for key in operation.jobs:
                completed.setdefault(key, []).extend(operation.targets)
        else:
            pending.append(path)
    local_terminals = tuple(
        operation
        for operation in operations.values()
        if not operation.targets
        and operation.status != "running"
        and any(ref not in terminals for ref in operation.terminals.values())
    )
    inventories = registry.inventories()
    resident = 0
    snapshots = []
    for inventory in inventories:
        key = document_digest(inventory.source)
        # A cloud reference is already resident. Existing workflows own their
        # original destinations; do not upload their bytes to a second target.
        if isinstance(inventory.source, CloudStageResultSnapshotRef):
            resident += 1
            continue
        copies = tuple(
            copy
            for copy in registry.backings(inventory.source)
            if copy.source_files == inventory.source_files
        )
        if key in completed:
            if not all(
                any(copy_matches_target(copy, destination) for copy in copies)
                for destination in completed[key]
            ):
                raise StorageRegistryError("completed save is missing a verified copy")
            resident += 1
        elif any(copy_matches_target(copy, target) for copy in copies):
            resident += 1
        elif key not in enrolled:
            snapshots.append(inventory)
    return _SavePlan(
        resident,
        len(inventories) - resident,
        tuple(snapshots),
        tuple(pending),
        local_terminals,
    )


def _wait(path: Path, deadline: float | None) -> bool:
    """Wait for a closed operation; leave active work and timeouts recoverable."""
    if load_operation(path).status == "running":
        return False
    current = read_publication_status(path)
    if current.status == "failed":
        try:
            retry_publication(path)
        except PublicationRetryError:
            if read_publication_status(path).status == "failed":
                raise
    # All operations in this save share one deadline. Inspect each poll's
    # inventory once for both the decision and the progress report.
    remaining = None if deadline is None else deadline - time.monotonic()
    if remaining is not None and remaining <= 0:
        return read_publication_status(path).status == "complete"
    waiter = _offload._PublicationWait(remaining)
    with reporting("Checking publication") as progress:
        while True:
            operation = load_operation(path)
            jobs = _offload._jobs(path, operation)
            result = _offload._status(path, operation, jobs)
            if result.status != "pending":
                if progress:
                    progress.stage(
                        f"Publication {result.status}",
                        _offload._publication_detail(result, jobs),
                    )
                return result.status == "complete"
            if progress:
                progress.update(_offload._publication_detail(result, jobs))
            try:
                waiter.pause(operation, "publication pending", result.completed)
            except TimeoutError:
                return False


def save_workspace(
    root: Path,
    *,
    plan: bool = False,
    timeout_seconds: float | None = None,
    expected_target: PublicationTarget | None = None,
) -> SaveResult:
    """Publish tracked snapshots and resume existing transfers without recomputation."""
    if timeout_seconds is not None and (
        not math.isfinite(timeout_seconds) or timeout_seconds <= 0
    ):
        raise ValueError("save timeout must be a finite positive number")
    settings = load_storage_settings(root)
    if not isinstance(settings.destination, ViperCloudDestination):
        raise PublicationError(
            "Configure storage.destination and viper_cloud in viper.toml before saving."
        )
    assert settings.repository is not None
    target = PublicationTarget(
        repository=settings.repository, destination=settings.destination
    )
    if expected_target is not None and target != expected_target:
        raise PublicationError(
            "VIPER destination differs from the expected save target"
        )
    store = ArtifactStore(root, targets=(target,))
    if plan:
        records, bindings = _ontology_cloud.local_coverage(
            store, allow_fetch=False
        ).missing(_ontology_cloud.local_state(store))
        selected = _plan(root, target)
        return SaveResult(
            status="plan",
            resident=selected.resident,
            unsaved=selected.unsaved + bool(records or bindings),
            queued=len(selected.snapshots) + bool(records or bindings),
            ontology_records=len(records),
            ontology_bindings=len(bindings),
            pending_operations=len(selected.pending),
            incomplete_operations=selected.pending,
        )

    deadline = None if timeout_seconds is None else time.monotonic() + timeout_seconds
    lock = resolve_path(root, ".viper/publications/save.lock", operation="write")
    lock.parent.mkdir(parents=True, exist_ok=True)
    with file_lock(lock, blocking=False) as locked:
        if not locked:
            raise PublicationError("Another viper save is already running.")
        records, bindings = _ontology_cloud.prepare(store)
        selected = _plan(root, target)
        paths = list(selected.pending)
        if selected.snapshots or records or bindings:
            with workflow(root, targets=(target,)) as session:
                for inventory in selected.snapshots:
                    session.admit(inventory)
                _ontology_cloud.capture(store, records, bindings)
            paths.append(session.operation_path)
        # Retain discovery for already-completed local-only runs, including
        # their Git membership proofs. Each original operation has its own
        # terminal address map, so distinct run versions cannot overwrite each other.
        for operation in selected.local_terminals:
            with workflow(root, targets=(target,)) as session:
                for reference in operation.refs:
                    session.hold(reference)
                for terminal in operation.terminals.values():
                    session.record_terminal(terminal)
            paths.append(session.operation_path)
        if paths:
            start_publication_worker(root)
        incomplete = tuple(path for path in paths if not _wait(path, deadline))
        return SaveResult(
            status="incomplete" if incomplete else "complete",
            resident=selected.resident,
            unsaved=selected.unsaved + bool(records or bindings),
            queued=len(selected.snapshots) + bool(records or bindings),
            ontology_records=len(records),
            ontology_bindings=len(bindings),
            pending_operations=len(incomplete),
            incomplete_operations=incomplete,
        )
