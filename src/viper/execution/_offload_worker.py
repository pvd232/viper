"""Process queued file uploads in the background publication worker."""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import stat
import time
import traceback
from pathlib import Path

from .._cloud import (
    CloudRateLimitError,
    GcsRepository,
    HuggingFaceRepository,
    LocalSource,
    MissingGcsPayload,
    PublicationSource,
    SnapshotCopy,
    SnapshotInventory,
)
from .._discovery import MissingDiscoveryBacking, register_copy, register_discovery
from .._file_identity import VerifiedFiles, verification_scope
from .._git_proof import proof_member_path
from .._offload import (
    Operation,
    PublicationJob,
    completed_copies,
    copy_matches_target,
    load_job,
    load_operation,
    operation_lock,
    publication_member_path,
    read_publication_status,
    save_job,
    save_operation,
    source_pin,
)
from .._storage_locks import PayloadLocks, WorkflowReaders, file_lock
from .._storage_registry import StorageRegistry
from ..cloud import PublicationTarget, ViperCloud
from ..references import (
    GcsStageResultSnapshotRef,
    GitFileRef,
    ResolvedFileRef,
    _FileIdentity,
    resolve_snapshot_file_ref,
)
from ..repository import resolve_path
from ..retention import cleanup_operation, validate_staging
from ..serialization import document_digest
from ..storage import ArtifactStore
from ._promotion_journal import PublicationJournal

_ATTEMPTS = 3


def _owner_alive(path: Path) -> bool:
    """Use the operating system's workflow lock to establish live ownership."""
    owner = publication_member_path(path, "owner.lock", write=True)
    with file_lock(owner, blocking=False) as acquired:
        return not acquired


def _recover(path: Path) -> Operation:
    """Close orphaned collection conservatively and recover interrupted admissions."""
    with operation_lock(path):
        operation = load_operation(path)
        registry = StorageRegistry(operation.root, operation.store)
        alive = operation.status == "running" and _owner_alive(path)
        if alive:
            return operation
        keys = set(operation.jobs)
        for job_path in publication_member_path(path, "jobs", write=True).glob(
            "*.json"
        ):
            if job_path.stem in keys:
                continue
            job = load_job(job_path)
            key = job_path.stem
            registry.pin_source(job.inventory.source, source_pin(operation, key))
            keys.add(key)
        updates: dict[str, object] = {}
        if keys != set(operation.jobs):
            updates["jobs"] = tuple(sorted(keys))
        if operation.status == "running":
            updates.update(status="failed")
        if updates:
            operation = operation.model_copy(update=updates)
            save_operation(path, operation)
        return operation


def _sources(
    path: Path,
    operation: Operation,
    inventory: SnapshotInventory,
    checked: VerifiedFiles,
) -> dict[str, Path]:
    """Select unchanged registered originals or shared copies for this inventory."""
    registry = StorageRegistry(operation.root, operation.store)
    record = registry.snapshot(inventory.source)
    if record is None or record.inventory != inventory:
        raise ValueError("queued snapshot inventory is unavailable")
    result: dict[str, Path] = {}
    restored: list[tuple[ResolvedFileRef, LocalSource]] = []
    storage = ArtifactStore(
        operation.root,
        operation.store,
        targets=operation.targets,
        allow_foreign_local=False,
    )
    for member in inventory.source_files:
        for location in record.locations.get(member.path, ()):
            if location.retired:
                continue
            try:
                candidate = resolve_path(
                    operation.root, location.path, operation="read"
                )
                status = candidate.lstat()
            except (OSError, ValueError):
                continue
            observation = LocalSource.observation(status)
            if (
                stat.S_ISREG(status.st_mode)
                and status.st_size == member.bytes
                and observation[:3] == location.observed_stat[:3]
            ):
                # Only reseed the locked publication scope for a managed file
                # whose full observation, including ctime, still matches.
                # identify_path checks the descriptor and path again on use.
                if (
                    location.custody != "external"
                    and observation == location.observed_stat
                ):
                    checked[candidate] = (
                        observation,
                        _FileIdentity(sha256=member.sha256, bytes=member.bytes),
                    )
                result[member.path] = candidate
                break
        else:
            reference = resolve_snapshot_file_ref(inventory.source, member)
            resolved = storage.resolve(reference)
            result[member.path] = resolved
            location = registry.binding(
                reference, resolved.relative_to(operation.root).as_posix()
            )
            if location is not None:
                restored.append((reference, location))
    if restored and document_digest(inventory.source) in operation.jobs:
        with operation_lock(path):
            current = load_operation(path)
            references = {
                document_digest(reference): reference for reference in current.refs
            }
            for reference, _ in restored:
                references[document_digest(reference)] = reference
            save_operation(
                path,
                current.model_copy(
                    update={
                        "refs": tuple(references[key] for key in sorted(references)),
                        "locations": (*current.locations, *restored),
                    }
                ),
            )
    return result


def _publish_snapshot(
    path: Path,
    operation: Operation,
    inventory: SnapshotInventory,
    target: PublicationTarget,
    *,
    cloud: ViperCloud | None = None,
) -> SnapshotCopy:
    """Reuse exact journal progress and persist one immutable verified copy proof."""
    key = document_digest(inventory.source)
    target_key = document_digest(target)
    proof_path = publication_member_path(
        path, f"proofs/{key}/{target_key}.json", write=True
    )
    registry = StorageRegistry(operation.root, operation.store)
    if proof_path.exists():
        copy = SnapshotCopy.model_validate_json(proof_path.read_bytes())
        if (
            copy.source != inventory.source
            or copy.source_files != inventory.source_files
            or not copy_matches_target(copy, target)
        ):
            raise ValueError("saved publication proof differs from its request")
        saved = copy
    else:
        saved = next(
            (
                item
                for item in registry.backings(inventory.source)
                if item.source_files == inventory.source_files
                and copy_matches_target(item, target)
            ),
            None,
        )
    relative = proof_path.relative_to(operation.root).as_posix()
    if saved is not None and not isinstance(saved.published, GcsStageResultSnapshotRef):
        registry.persist_backing(saved, relative)
        return saved
    if cloud is None:
        cloud = ViperCloud.for_target(operation.root, target)
    if saved is not None:
        try:
            cloud.verify_copy(saved)
        except MissingGcsPayload:
            pass  # Rebuild from the original sources under the reader locks.
        else:
            registry.persist_backing(saved, relative)
            return saved
    cloud.provider.configure_offload()
    request_hash = hashlib.sha256(f"{operation.id}/{target_key}".encode()).hexdigest()
    with WorkflowReaders(PayloadLocks(operation.root, operation.store)) as readers:
        for member in inventory.source_files:
            readers.hold(member)
        checked: VerifiedFiles = {}
        sources: dict[str, PublicationSource] = dict(
            _sources(path, operation, inventory, checked)
        )
        with (
            verification_scope(checked),
            PublicationJournal(
                publication_member_path(
                    path, f"journals/{target_key}.json", write=True
                ),
                request_hash,
                cloud,
                target.destination,
            ) as journal,
        ):
            copy = journal.publish(inventory, sources)
    registry.persist_backing(copy, proof_path.relative_to(operation.root).as_posix())
    return copy


def _throttle(error: BaseException) -> float | None:
    """Unwrap provider quota delays separately from failed transfers."""
    cause: BaseException | None = error
    while cause is not None:
        if isinstance(cause, CloudRateLimitError):
            return cause.retry_after
        cause = cause.__cause__
    return None


def _retry_delay(error: BaseException, attempts: int) -> float:
    """Honor a provider's explicit quota delay or apply bounded backoff."""
    delay = _throttle(error)
    return delay if delay is not None else float(min(2**attempts, 8))


def _publish_job(
    path: Path,
    operation: Operation,
    key: str,
    *,
    clients: dict[PublicationTarget, ViperCloud] | None = None,
) -> None:
    """Attempt one ready job; failure schedules only this snapshot for retry."""
    job_path = path.parent / "jobs" / f"{key}.json"
    with operation_lock(path):
        job = load_job(job_path)
        if job.status != "pending" or job.ready_at > time.time():
            return
        job = job.model_copy(update={"attempts": job.attempts + 1})
        save_job(job_path, job)
    try:
        verified = []
        for target in operation.targets:
            # A target includes the attached identity and quota project. Keep
            # Hub upload settings separate from its discovery client.
            cloud = clients.get(target) if clients is not None else None
            if cloud is None and isinstance(target.repository, GcsRepository):
                cloud = ViperCloud.for_target(operation.root, target)
                if clients is not None:
                    clients[target] = cloud
            copy = _publish_snapshot(
                path, operation, job.inventory, target, cloud=cloud
            )
            if cloud is None:
                cloud = ViperCloud.for_target(operation.root, target)
            register_copy(cloud, target.destination, copy)
            verified.append(copy)
        copies = tuple(verified)
    except Exception as error:
        traceback.print_exc()
        limited = job.source_copy_digest is not None and _throttle(error) is not None
        deadline = time.time() + _retry_delay(error, job.attempts)
        attempts = job.attempts - int(limited)
        with operation_lock(path):
            if limited:
                current = load_operation(path)
                save_operation(path, current.model_copy(update={"ready_at": deadline}))
            save_job(
                job_path,
                job.model_copy(
                    update={
                        "attempts": attempts,
                        "status": "failed" if attempts >= _ATTEMPTS else "pending",
                        "error": f"{type(error).__name__}: {error}",
                        "ready_at": deadline,
                    }
                ),
            )
        return
    with operation_lock(path):
        save_job(
            job_path,
            job.model_copy(
                update={"status": "complete", "copies": copies, "error": None}
            ),
        )
    StorageRegistry(operation.root, operation.store).unpin_source(
        source_pin(operation, key)
    )


def _pending_backing(
    reference: ResolvedFileRef, inventories: list[SnapshotInventory]
) -> bool:
    """Find an unfinished upload that could supply the missing backing."""
    member = reference.snapshot_member()
    for inventory in inventories:
        if isinstance(reference.stored_at, GitFileRef):
            if member in inventory.source_files and any(
                file.path == proof_member_path(reference.stored_at)
                for file in inventory.source_files
            ):
                return True
        elif any(
            (file.sha256, file.bytes) == (member.sha256, member.bytes)
            for file in inventory.source_files
        ):
            return True
    return False


def _finalize(
    path: Path, operation: Operation, pending: list[SnapshotInventory]
) -> Operation | None:
    """Index results or defer while a queued dependency remains pending."""
    if (
        operation.published
        or operation.attempts >= _ATTEMPTS
        or operation.ready_at > time.time()
    ):
        return operation
    operation = load_operation(path)
    try:
        copies = completed_copies(path, operation)
        registry = StorageRegistry(operation.root, operation.store)
        for target in operation.targets:
            cloud = ViperCloud.for_target(operation.root, target)
            selected = tuple(
                copy for copy in copies if copy_matches_target(copy, target)
            )
            for copy in selected:
                if isinstance(copy.published, GcsStageResultSnapshotRef):
                    try:
                        cloud.verify_copy(copy)
                    except MissingGcsPayload:
                        # A completed job stays complete across finalization retries.
                        # Reuse its locked publication path to restore lost bytes.
                        if not operation.attempts:
                            raise
                        inventory = SnapshotInventory(
                            source=copy.source, source_files=copy.source_files
                        )
                        if (
                            _publish_snapshot(path, operation, inventory, target)
                            != copy
                        ):
                            raise ValueError("repaired copy differs from saved proof")
            register_discovery(
                cloud,
                target.destination,
                registry,
                operation.refs,
                selected,
                operation.terminals.values(),
                copies_registered=True,
            )
        updates = {"published": True, "error": None}
    except Exception as error:
        if isinstance(error, MissingDiscoveryBacking) and _pending_backing(
            error.reference, pending
        ):
            return None
        traceback.print_exc()
        failures = operation.attempts + int(_throttle(error) is None)
        updates = {
            "error": f"{type(error).__name__}: {error}",
            "attempts": failures,
            "ready_at": time.time() + _retry_delay(error, failures),
        }
    with operation_lock(path):
        operation = load_operation(path).model_copy(update=updates)
        save_operation(path, operation)
    return operation


def _cleanup_published(
    path: Path, operation: Operation, seen: set[tuple[str, int, int]], *, resumed: bool
) -> float | None:
    """Retry reader holds; reconsider saved denials after policy or binding changes."""
    if operation.cleaned or operation.status != "succeeded":
        return
    registry_path = StorageRegistry(operation.root, operation.store).path
    marker = resolve_path(operation.root, "viper.toml", operation="read")
    state = (
        operation.id,
        registry_path.stat().st_mtime_ns if registry_path.exists() else 0,
        marker.stat().st_mtime_ns,
    )
    if state in seen:
        return
    if resumed and operation.locations and operation.targets:
        # A deferred cleanup may run long after finalization verified GCS.
        copies = completed_copies(path, operation)
        for target in operation.targets:
            selected = [
                copy
                for copy in copies
                if isinstance(copy.published, GcsStageResultSnapshotRef)
                and copy_matches_target(copy, target)
            ]
            if selected:
                cloud = ViperCloud.for_target(operation.root, target)
                for copy in selected:
                    cloud.verify_copy(copy)
    complete = cleanup_operation(operation.root, operation)
    if complete is None:
        return time.time() + 1
    if not complete:
        seen.add(state)
        return None
    with operation_lock(path):
        current = load_operation(path).model_copy(update={"cleaned": True})
        save_operation(path, current)
    return None


def drain_once(
    root: Path,
    *,
    regional: str | None = None,
    completed: dict[tuple[str, str], PublicationJob] | None = None,
    cleanup_seen: set[tuple[str, int, int]] | None = None,
) -> float | None:
    """Process ready uploads across all workflows before sleeping for retries."""
    if completed is None:
        completed = {}
    if cleanup_seen is None:
        cleanup_seen = set()
    finalize_candidates: list[tuple[Path, Operation]] = []
    cleanup_candidates: list[tuple[Path, Operation, bool]] = []
    pending: dict[str, list[SnapshotInventory]] = {}
    next_wake: float | None = None
    directory = resolve_path(root, ".viper/publications", operation="write")
    if not directory.exists():
        return None
    for child in sorted(directory.iterdir()):
        if regional is not None and child.name != regional:
            continue
        if child.is_symlink() or not child.is_dir():
            continue
        path = child / "operation.json"
        if not path.exists() and not path.is_symlink():
            continue
        try:
            operation = load_operation(path, allow_relocated_local=True)
            if operation.root != root:
                # Historical local receipts may seed a new save, not cleanup.
                continue
            if any(
                isinstance(t.repository, HuggingFaceRepository)
                for t in operation.targets
            ):
                staged = [
                    load_job(
                        publication_member_path(path, f"jobs/{key}.json")
                    ).source_copy_digest
                    for key in operation.jobs
                ]
                # A surviving GPU watcher must never spend ambient credentials
                # or consume retry attempts for an admitted CPU handoff.
                if regional is None:
                    if any(staged) or os.environ.get("VIPER_STAGING_BUCKET"):
                        continue
                    # A damaged job may have lost every supplying digest.
                    # Consult the independent registration fence as well.
                    registry = StorageRegistry(root, operation.store)
                    if registry.path.exists():
                        with registry._transaction() as db:
                            if (
                                db.execute(
                                    "SELECT 1 FROM sqlite_master WHERE type='table' "
                                    "AND name='save_epoch'"
                                ).fetchone()
                                and db.execute(
                                    "SELECT 1 FROM save_epoch WHERE operation=?",
                                    (operation.id,),
                                ).fetchone()
                            ):
                                continue
                else:
                    _check_regional(operation, staged)
                    if not operation.published:
                        if operation.ready_at > time.time():
                            return operation.ready_at
                        try:
                            validate_staging(operation)
                        except BlockingIOError:
                            return time.time() + 1
            elif regional is not None:
                raise ValueError("Expected a regional publication")
            if operation.published:
                cleanup_candidates.append((path, operation, True))
                continue
            operation = _recover(path)
            # Limit reuse to this operation and pass. Finalization and retries
            # open fresh clients to recheck the current remote state.
            clients: dict[PublicationTarget, ViperCloud] = {}
            registry = StorageRegistry(root, operation.store)
            jobs = []
            for key in operation.jobs:
                memo_key = (operation.id, key)
                job_path = path.parent / "jobs" / f"{key}.json"
                if memo_key in completed:
                    publication_member_path(path, f"jobs/{key}.json")
                    job = completed[memo_key]
                else:
                    job = load_job(job_path)
                    if job.status == "complete":
                        registry.unpin_source(source_pin(operation, key))
                        completed[memo_key] = job
                    elif job.status == "pending" and job.ready_at <= time.time():
                        _publish_job(path, operation, key, clients=clients)
                        if regional is not None:
                            deadline = load_operation(path).ready_at
                            if deadline > time.time():
                                return deadline
                        job = load_job(job_path)
                        if job.status == "complete":
                            completed[memo_key] = job
                jobs.append(job)
                if job.status == "pending":
                    pending.setdefault(operation.store, []).append(job.inventory)
            if operation.status != "running" and all(
                job.status == "complete" for job in jobs
            ):
                finalize_candidates.append((path, operation))
            deadlines = [job.ready_at for job in jobs if job.status == "pending"]
            if operation.status == "running":
                deadlines.append(time.time() + 1)
            if deadlines:
                due = max(time.time() + 0.1, min(deadlines))
                next_wake = due if next_wake is None else min(due, next_wake)
        except Exception:
            traceback.print_exc()
    # A result can depend on a snapshot queued by another workflow.
    # Finish ready uploads before checking any result's discovery closure.
    for path, operation in finalize_candidates:
        try:
            finalized = _finalize(path, operation, pending.get(operation.store, []))
            if finalized is None:
                continue
            operation = finalized
            if operation.published:
                cleanup_candidates.append((path, operation, False))
            elif operation.attempts < _ATTEMPTS:
                due = max(time.time() + 0.1, operation.ready_at)
                next_wake = due if next_wake is None else min(due, next_wake)
        except Exception:
            traceback.print_exc()
    for path, operation, resumed in cleanup_candidates:
        try:
            retry_at = _cleanup_published(
                path, operation, cleanup_seen, resumed=resumed
            )
            if retry_at is not None:
                next_wake = retry_at if next_wake is None else min(retry_at, next_wake)
        except Exception:
            traceback.print_exc()
    return next_wake


def _check_regional(operation: Operation, staged: list[str | None]) -> None:
    if (
        len(operation.targets) != 1
        or not staged
        or not all(staged)
        or operation.status != "succeeded"
        or not os.environ.get("VIPER_HF_TOKEN_SECRET")
    ):
        raise ValueError("Expected a closed GCS handoff and a secret reference")
    repository = operation.targets[0].repository
    if (
        not isinstance(repository, HuggingFaceRepository)
        or repository.repo_type != "dataset"
        or repository.repository != os.environ.get("VIPER_HF_REPOSITORY")
    ):
        raise ValueError("Unexpected regional publication target")


def regional_pass(root: Path, ident: str) -> int:
    """Run ready jobs only. Leave delayed retries on the surviving disk."""
    root = root.resolve(strict=True)
    if not re.fullmatch("[a-f0-9]{32}", ident):
        raise ValueError("Invalid handoff ID")
    path = resolve_path(
        root, f".viper/publications/{ident}/operation.json", operation="read"
    )
    lock = resolve_path(root, ".viper/publications/.worker.lock", operation="write")
    with file_lock(lock):
        operation = load_operation(path)
        jobs = [
            load_job(publication_member_path(path, f"jobs/{key}.json"))
            for key in operation.jobs
        ]
        _check_regional(operation, [job.source_copy_digest for job in jobs])
        retry_at = drain_once(root, regional=ident)
        status = read_publication_status(path)
        print(status.model_dump_json(exclude={"error"}), flush=True)
        if status.status == "failed":
            return 1
        if status.status == "complete" and status.cleaned:
            return 0
        if retry_at is None:
            print(
                "Regional publication stopped. Check the staging proof and "
                "retention diagnostics before retrying.",
                flush=True,
            )
            return 1
        print(f"Retry after {retry_at}", flush=True)
        return 75


def drain(root: Path) -> None:
    """Give one supervised drainer ownership; queued contenders close exit races."""
    directory = resolve_path(root, ".viper/publications", operation="write")
    directory.mkdir(parents=True, exist_ok=True)
    lock = resolve_path(root, ".viper/publications/.worker.lock", operation="write")
    with file_lock(lock):
        completed: dict[tuple[str, str], PublicationJob] = {}
        cleanup_seen: set[tuple[str, int, int]] = set()
        while (
            next_wake := drain_once(
                root, completed=completed, cleanup_seen=cleanup_seen
            )
        ) is not None:
            time.sleep(min(max(next_wake - time.time(), 0.1), 1.0))


def main() -> None:
    """Run a detached worker for one workspace's existing queue."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--regional", metavar="OPERATION_ID")
    arguments = parser.parse_args()
    if arguments.regional is not None:
        raise SystemExit(
            regional_pass(arguments.root.resolve(strict=True), arguments.regional)
        )
    drain(arguments.root.resolve(strict=True))


if __name__ == "__main__":
    main()
