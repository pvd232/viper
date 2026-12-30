"""Save registered workspace snapshots through the existing publication queue."""

from __future__ import annotations

import hashlib
import math
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from viper._offload import operations

from . import _offload, _ontology_cloud
from ._cloud import (
    GcsRepository,
    HuggingFaceRepository,
    SnapshotInventory,
    ViperCloudDestination,
    ViperCloudError,
    copy_version_digest,
)
from ._deferred import _hf_publication
from ._offload import (
    Operation,
    PublicationError,
    PublicationJob,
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
from .cloud import PublicationTarget, ViperCloud
from .execution._promotion_journal import PublicationJournal
from .execution.errors import RunPromotionError
from .references import (
    CloudStageResultSnapshotRef,
    GcsStageResultSnapshotRef,
    ResolvedFileRef,
    TerminalFile,
)
from .repository import resolve_path
from .serialization import document_digest, mapping_digest
from .storage import ArtifactStore, load_storage_settings, workflow


class SaveResult(ProtocolModel):
    """Describe a bounded scan of registered snapshots and publication operations."""

    status: Literal["plan", "complete", "incomplete"]
    resident: int
    unsaved: int
    queued: int
    pending_operations: int
    incomplete_operations: tuple[Path, ...]
    handoff_operation: Path | None = None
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
    for path, operation in operations(root).items():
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


def _plan(root: Path, target: PublicationTarget) -> _SavePlan:
    registry = StorageRegistry(root)
    journals = operations(root)
    pending = []
    enrolled = set()
    completed = set()
    terminals = set()
    for path, operation in journals.items():
        if not operation.targets:
            if operation.status == "running":
                pending.append(path)
            continue
        if target not in operation.targets:
            continue
        enrolled.update(operation.jobs)
        terminals.update(operation.terminals.values())
        if operation.published:
            completed.update(operation.jobs)
        else:
            pending.append(path)
    local_terminals = tuple(
        operation
        for operation in journals.values()
        if not operation.targets
        and operation.status != "running"
        and any(ref not in terminals for ref in operation.terminals.values())
    )
    inventories = registry.inventories()
    resident = 0
    snapshots = []
    for inventory in inventories:
        key = document_digest(inventory.source)
        source = inventory.source
        if (
            isinstance(source, GcsStageResultSnapshotRef)
            and ViperCloud._repository_for(source) == target.repository
            and source.owner == target.destination.owner
            and source.workspace == target.destination.workspace
        ):
            resident += 1
            continue
        copies = tuple(
            copy
            for copy in registry.backings(inventory.source)
            if copy.source_files == inventory.source_files
        )
        if key in completed:
            if not any(copy_matches_target(copy, target) for copy in copies):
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
    waiter = _offload._PublicationWait(deadline)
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


def _hf_target(target: PublicationTarget) -> PublicationTarget:
    """Take the approved dataset from the launcher, never from run artifacts."""
    repository = os.environ.get("VIPER_HF_REPOSITORY", "")
    if (
        not isinstance(target.repository, GcsRepository)
        or not re.fullmatch(
            r"[a-zA-Z0-9_][a-zA-Z0-9_-]*/[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,95}",
            repository,
        )
        or repository.endswith((".", "-", ".git"))
        or any(part in repository for part in ("..", "--", "-/"))
    ):
        raise PublicationError(
            "handoff requires GCS and VIPER_HF_REPOSITORY=owner/dataset"
        )
    return PublicationTarget(
        repository=HuggingFaceRepository(repository=repository, repo_type="dataset"),
        destination=target.destination,
    )


def _handoff(
    root: Path,
    target: PublicationTarget,
    hf: PublicationTarget,
    epoch: str,
    inventories: tuple[SnapshotInventory, ...],
) -> Path:
    """Require published, registered GCS proof and the journal's exact generations."""
    expected = {document_digest(item.source): item for item in inventories}
    if not expected:
        raise PublicationError("handoff requires a registered inventory")
    cloud = ViperCloud.for_target(root, target)
    jobs: dict[str, PublicationJob] = {}
    refs: dict[str, ResolvedFileRef] = {}
    terminals: dict[str, TerminalFile] = {}
    target_key = document_digest(target)
    journals = operations(root)
    cleaned = _offload.cleaned_handoff_jobs(journals, hf)
    for path, operation in journals.items():
        if target not in operation.targets:
            continue
        if not operation.published or operation.status != "succeeded":
            raise PublicationError("incomplete GCS operation")
        refs.update((document_digest(ref), ref) for ref in operation.refs)
        for name, terminal in operation.terminals.items():
            if terminals.setdefault(name, terminal) != terminal:
                raise PublicationError("conflicting handoff terminal versions")
        copies = _offload.completed_copies(path, operation)
        if not copies:
            continue
        journal_path = _offload.publication_member_path(
            path, f"journals/{target_key}.json", write=True
        )
        if not journal_path.exists():
            continue
        request = hashlib.sha256(f"{operation.id}/{target_key}".encode()).hexdigest()
        with PublicationJournal(
            journal_path, request, cloud, target.destination
        ) as journal:
            for copy in copies:
                if not copy_matches_target(copy, target):
                    continue
                key = document_digest(copy.source)
                if journal.progress.copies.get(key) != copy:
                    continue
                digest = document_digest(copy)
                versions = journal.progress.versions.get(digest)
                if not versions or any(
                    not re.fullmatch("[1-9][0-9]*", version)
                    for version in versions.values()
                ):
                    raise PublicationError("GCS generation proof is missing or changed")
                if (
                    key not in expected
                    or expected[key].source_files != copy.source_files
                ):
                    raise PublicationError("GCS inventory changed")
                proof = copy_version_digest(copy, versions)
                prior = cleaned.get(key)
                if prior is not None:
                    if (
                        prior.inventory != expected[key]
                        or prior.source_copy_digest != digest
                    ):
                        raise PublicationError(
                            "historical handoff differs from GCS proof"
                        )
                    job = prior
                else:
                    if not cloud.matches_copy_version(copy, proof):
                        raise PublicationError(
                            "GCS generation proof is missing or changed"
                        )
                    job = PublicationJob(
                        inventory=expected[key], source_copy_digest=digest
                    )
                if jobs.setdefault(key, job) != job:
                    raise PublicationError("ambiguous supplying GCS copy")
    if jobs.keys() != expected.keys():
        raise PublicationError("handoff requires complete GCS proof for every snapshot")
    covered = {
        (file.sha256, file.bytes) for item in inventories for file in item.source_files
    }
    if any(
        (ref.sha256, ref.bytes) not in covered
        for ref in (*refs.values(), *terminals.values())
    ):
        raise PublicationError("handoff contains local-only files")
    settings = load_storage_settings(root)
    if (
        settings.repository != target.repository
        or settings.destination != target.destination
        or _hf_target(target) != hf
        or StorageRegistry(root).inventories() != inventories
    ):
        raise PublicationError("handoff inventory or target changed")
    operation = Operation(
        id=epoch,
        root=root,
        store=".viper/store",
        targets=(hf,),
        status="succeeded",
        jobs=tuple(sorted(jobs)),
        refs=tuple(refs[key] for key in sorted(refs)),
        terminals=terminals,
    )
    return _offload.admit_handoff(operation, jobs)


def save_workspace(
    root: Path,
    *,
    plan: bool = False,
    handoff: bool = False,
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
    hf = _hf_target(target) if handoff else None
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
        epoch = None
        inventories: tuple[SnapshotInventory, ...] = ()
        if hf is not None:
            # Freeze derived packs locally before fencing new registration.
            if records or bindings:
                with workflow(root, targets=()):
                    _ontology_cloud.capture(store, records, bindings)
            # An empty workspace cannot supply a regional publication job.
            # Reject it before fencing so the first write and retry remain possible.
            candidates = store.registry.inventories()
            if not candidates:
                raise PublicationError("handoff requires a registered inventory")
            try:
                for item in candidates:
                    _hf_publication.check_inventory(item.source_files)
            except ViperCloudError as error:
                raise PublicationError(
                    "inventory is ineligible for public handoff"
                ) from error
            targets = mapping_digest(
                {"gcs": document_digest(target), "hf": document_digest(hf)}
            )
            epoch = store.registry.close_save_epoch(targets)
            inventories = store.registry.inventories()
            if candidates != inventories:
                raise PublicationError("handoff inventory changed during preflight")
        selected = _plan(root, target)
        paths = list(selected.pending)
        if selected.snapshots or (hf is None and (records or bindings)):
            with workflow(root, targets=(target,)) as session:
                for inventory in selected.snapshots:
                    session.admit(inventory)
                if hf is None:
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
        admitted = None
        if hf is not None and epoch is not None and not incomplete:
            try:
                admitted = _handoff(root, target, hf, epoch, inventories)
            except (RunPromotionError, ViperCloudError) as error:
                raise PublicationError("could not verify the GCS handoff") from error
        return SaveResult(
            handoff_operation=admitted,
            status="incomplete" if incomplete else "complete",
            resident=selected.resident,
            unsaved=selected.unsaved + bool(records or bindings),
            queued=len(selected.snapshots) + bool(records or bindings),
            ontology_records=len(records),
            ontology_bindings=len(bindings),
            pending_operations=len(incomplete),
            incomplete_operations=incomplete,
        )
