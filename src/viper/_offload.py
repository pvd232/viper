"""Queue immutable snapshots and keep their local files safe until work ends."""

from __future__ import annotations

import fcntl
import os
import re
import sys
import time
from collections.abc import Callable, Generator, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from threading import RLock
from typing import Literal
from uuid import uuid4

from pydantic import Field

import viper._subprocess as subprocess

from ._cloud import (
    LocalSource,
    SnapshotCopy,
    SnapshotInventory,
    canonical_json_bytes,
    validate_snapshot_copy,
)
from ._file_identity import VerifiedFiles, verification_scope
from ._progress import size
from ._schema import SHA256, AbsolutePath, ProtocolModel, RelPath
from ._storage_locks import PayloadLocks, WorkflowReaders, file_lock
from ._storage_registry import StorageRegistry
from .cloud import PublicationTarget, ViperCloud
from .evidence import VerificationPolicy
from .references import (
    BenchmarkFile,
    GitSource,
    ResolvedFileRef,
    RunFile,
    StageResultSnapshotRef,
    TerminalFile,
    _FileIdentity,
    resolve_snapshot_file_ref,
    snapshot_for,
)
from .repository import resolve_path
from .serialization import (
    document_digest,
    ensure_directory_synchronized,
    parse_yaml_bytes,
    replace_synchronized,
    write_synchronized,
)

_CURRENT: ContextVar[PublicationSession | None] = ContextVar(
    "viper_publication_session", default=None
)


class PublicationError(RuntimeError):
    """Report pending, failed, or inconsistent background publication."""


class PublicationRetryError(PublicationError):
    """Report a retry rejected by the locked publication state."""


class PublicationStatus(ProtocolModel):
    """Report background publication separately from experiment results."""

    operation_path: Path
    status: Literal["pending", "complete", "failed"]
    completed: int = Field(ge=0)
    total: int = Field(ge=0)
    cleaned: bool = False
    error: str | None = None


class Operation(ProtocolModel):
    """Persist one workflow's collection boundary and publication outcome."""

    id: str = Field(pattern=r"^[0-9a-f]{32}$")
    root: AbsolutePath
    store: RelPath
    targets: tuple[PublicationTarget, ...]
    status: Literal["running", "succeeded", "failed"] = "running"
    refs: tuple[ResolvedFileRef, ...] = ()
    locations: tuple[tuple[ResolvedFileRef, LocalSource], ...] = ()
    jobs: tuple[SHA256, ...] = ()
    terminals: dict[RelPath, TerminalFile] = Field(default_factory=dict)
    published: bool = False
    cleaned: bool = False
    attempts: int = 0
    ready_at: float = 0.0
    error: str | None = None


class PublicationJob(ProtocolModel):
    """Persist one original snapshot and its verified destination copies."""

    inventory: SnapshotInventory
    source_copy_digest: SHA256 | None = None
    status: Literal["pending", "complete", "failed"] = "pending"
    attempts: int = 0
    ready_at: float = 0.0
    copies: tuple[SnapshotCopy, ...] = ()
    error: str | None = None


def current_session() -> PublicationSession | None:
    """Return the workflow owning this thread's Viper file access."""
    return _CURRENT.get()


@contextmanager
def bind_session(session: PublicationSession) -> Generator[None, None, None]:
    """Share an existing workflow explicitly with a managed child thread."""
    token = _CURRENT.set(session)
    try:
        with verification_scope(session.verified_files):
            yield
    finally:
        _CURRENT.reset(token)


def _operation_root(path: Path) -> Path:
    """Check the lexical queue address before opening any record or lock."""
    path = path.absolute()
    if (
        len(path.parents) < 4
        or path.name != "operation.json"
        or path.parent.parent.name != "publications"
        or path.parent.parent.parent.name != ".viper"
        or re.fullmatch(r"[0-9a-f]{32}", path.parent.name) is None
    ):
        raise PublicationError("publication record has an invalid address")
    root = path.parents[3]
    if root.resolve(strict=True) != root:
        raise PublicationError("publication workspace contains a symlink")
    return root


def publication_member_path(
    operation_path: Path, member: str, *, write: bool = False
) -> Path:
    """Confine one operation-owned record, directory, or lock before I/O."""
    root = _operation_root(operation_path)
    directory = operation_path.absolute().parent.relative_to(root)
    return resolve_path(
        root, (directory / member).as_posix(), operation="write" if write else "read"
    )


def _check_operation(
    path: Path, operation: Operation, *, allow_relocated_local: bool = False
) -> None:
    """Check the record address, allowing historical local receipts for scans only."""
    root = _operation_root(path)
    historical = (
        allow_relocated_local
        and operation.status != "running"
        and operation.published
        and not operation.targets
        and not operation.jobs
        and operation.store == ".viper/store"
    )
    if (
        (operation.root != root and not historical)
        or operation.id != path.parent.name
        or len(operation.jobs) != len(set(operation.jobs))
        or any(path != ref.stored_at.path for path, ref in operation.terminals.items())
    ):
        raise PublicationError("publication record has inconsistent coordinates")


@contextmanager
def operation_lock(path: Path) -> Generator[None, None, None]:
    """Lock short metadata updates and release the lock before transfers."""
    publication_member_path(path, "operation.json")
    lock = publication_member_path(path, "operation.lock", write=True)
    with file_lock(lock):
        yield


def load_operation(path: Path, *, allow_relocated_local: bool = False) -> Operation:
    """Read a confined workflow record; never rewrite the original coordinates."""
    selected = publication_member_path(path, "operation.json")
    operation = Operation.model_validate(parse_yaml_bytes(selected.read_bytes()))
    _check_operation(selected, operation, allow_relocated_local=allow_relocated_local)
    return operation


def operations(root: Path) -> dict[Path, Operation]:
    directory = resolve_path(root, ".viper/publications", operation="write")
    if not directory.exists():
        return {}
    return {
        child / "operation.json": load_operation(
            child / "operation.json", allow_relocated_local=True
        )
        for child in sorted(directory.iterdir())
        if not child.is_symlink()
        and child.is_dir()
        and re.fullmatch(r"[0-9a-f]{32}", child.name)
        and (child / "operation.json").exists()
    }


def terminals(root: Path) -> Iterator[TerminalFile]:
    """Yield terminal references from closed publication operations."""
    for operation in operations(root).values():
        if operation.status != "running":
            yield from operation.terminals.values()


def save_operation(path: Path, operation: Operation) -> None:
    """Replace the workflow record while its metadata lock is held."""
    selected = publication_member_path(path, "operation.json", write=True)
    _check_operation(selected, operation)
    replace_synchronized(selected, canonical_json_bytes(operation))


def _job_path(path: Path, *, write: bool = False) -> Path:
    """Check one canonical job key and confine its record before I/O."""
    if (
        path.parent.name != "jobs"
        or path.suffix != ".json"
        or re.fullmatch(r"[0-9a-f]{64}", path.stem) is None
    ):
        raise PublicationError("queued snapshot key has an invalid address")
    return publication_member_path(
        path.parent.parent / "operation.json", f"jobs/{path.name}", write=write
    )


def _check_job(path: Path, job: PublicationJob) -> None:
    """Bind one job record to its exact original snapshot key."""
    if document_digest(job.inventory.source) != path.stem:
        raise PublicationError("queued snapshot key differs from its inventory")


def load_job(path: Path) -> PublicationJob:
    """Read a confined job and verify the inventory's exact source key."""
    selected = _job_path(path)
    job = PublicationJob.model_validate(parse_yaml_bytes(selected.read_bytes()))
    _check_job(selected, job)
    return job


def save_job(path: Path, job: PublicationJob) -> None:
    """Atomically persist a snapshot's current publication progress."""
    selected = _job_path(path, write=True)
    _check_job(selected, job)
    replace_synchronized(selected, canonical_json_bytes(job))


def source_pin(operation: Operation, key: str) -> str:
    """Name this operation's durable obligation to keep the upload source."""
    return f"{operation.id}/{key}"


def cleaned_handoff_jobs(
    journals: dict[Path, Operation], target: PublicationTarget
) -> dict[str, PublicationJob]:
    """Recover exact registered HF proofs whose staged payloads were retired."""
    cleaned: dict[str, PublicationJob] = {}
    for path, previous in journals.items():
        if (
            previous.targets != (target,)
            or previous.store != ".viper/store"
            or previous.status != "succeeded"
            or not previous.published
            or not previous.cleaned
        ):
            continue
        jobs = _jobs(path, previous)
        if not any(job.source_copy_digest for job in jobs):
            continue
        completed_copies(path, previous)
        for key, job in zip(previous.jobs, jobs, strict=True):
            if not job.source_copy_digest or cleaned.setdefault(key, job) != job:
                raise PublicationError("inconsistent historical handoff proof")
    return cleaned


def admit_handoff(operation: Operation, jobs: dict[str, PublicationJob]) -> Path:
    """Publish the operation last so a drainer never sees partial HF admission."""
    path = resolve_path(
        operation.root,
        f".viper/publications/{operation.id}/operation.json",
        operation="write",
    )
    _check_operation(path, operation)
    ensure_directory_synchronized(path.parent)
    registry = StorageRegistry(operation.root, operation.store)
    lock = publication_member_path(path, "operation.lock", write=True)
    with file_lock(lock):
        directory = publication_member_path(path, "jobs", write=True)
        if any(item.stem not in jobs for item in directory.glob("*.json")):
            raise PublicationError("handoff inventory changed")
        if path.exists():
            saved = load_operation(path)
            if (
                saved.targets != operation.targets
                or saved.store != operation.store
                or saved.status != "succeeded"
                or saved.jobs != operation.jobs
                or saved.terminals != operation.terminals
            ):
                raise PublicationError("handoff operation changed")
            for key, job in zip(saved.jobs, _jobs(path, saved), strict=True):
                expected = jobs[key]
                if (
                    job.inventory != expected.inventory
                    or job.source_copy_digest != expected.source_copy_digest
                ):
                    raise PublicationError("handoff source changed")
            return path
        for key, job in jobs.items():
            member = _job_path(directory / f"{key}.json", write=True)
            _check_job(member, job)
            write_synchronized(member, canonical_json_bytes(job))
            if job.status != "complete":
                registry.pin_source(job.inventory.source, source_pin(operation, key))
        write_synchronized(path, canonical_json_bytes(operation))
    return path


def start_publication_worker(root: Path) -> None:
    """Wake the detached drainer after durable work is saved.

    Launch failure leaves the saved request available to a later wake or restart.
    """
    directory = resolve_path(root, ".viper/publications", operation="write")
    directory.mkdir(parents=True, exist_ok=True)
    try:
        log_path = resolve_path(
            root, ".viper/publications/worker.log", operation="write"
        )
        with log_path.open("ab") as log:
            environment = dict(os.environ)
            source_root = str(Path(__file__).resolve().parent.parent)
            environment["PYTHONPATH"] = os.pathsep.join(
                part
                for part in (source_root, environment.get("PYTHONPATH", ""))
                if part
            )
            subprocess.Popen(
                (
                    sys.executable,
                    "-m",
                    "viper.execution._offload_worker",
                    str(root),
                ),
                cwd=root,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                start_new_session=True,
            )
    except OSError as error:
        with resolve_path(
            root, ".viper/publications/worker.log", operation="write"
        ).open("a", encoding="utf-8") as log:
            log.write(f"worker launch failed; requests remain pending: {error}\n")


class PublicationSession:
    """Own one workflow's readers and durably admit completed originals."""

    def __init__(
        self,
        root: Path,
        targets: tuple[PublicationTarget, ...] = (),
        store: RelPath = ".viper/store",
    ) -> None:
        """Create local recovery metadata before provider construction."""
        self.root = root.resolve(strict=True)
        self.store = store
        self.targets = targets
        self.id = uuid4().hex
        self.operation_path = resolve_path(
            self.root,
            f".viper/publications/{self.id}/operation.json",
            operation="write",
        )
        ensure_directory_synchronized(self.operation_path.parent)
        self._owner = os.open(
            self.operation_path.parent / "owner.lock",
            os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW,
            0o600,
        )
        fcntl.flock(self._owner, fcntl.LOCK_EX)
        self._mutex = RLock()
        self._closed = False
        self._successful = True
        self._started = False
        self.before_close: Callable[[], None] | None = None
        self._readers: dict[tuple[Path, str], WorkflowReaders] = {}
        self._refs: dict[str, ResolvedFileRef] = {}
        self._terminals: dict[RelPath, TerminalFile] = {}
        self._locations: dict[tuple[str, str], tuple[ResolvedFileRef, LocalSource]] = {}
        self.verified_files: VerifiedFiles = {}
        self.enrolled_runs: dict[
            tuple[RunFile, BenchmarkFile | None, VerificationPolicy],
            tuple[StageResultSnapshotRef, ...],
        ] = {}
        try:
            write_synchronized(
                self.operation_path,
                canonical_json_bytes(
                    Operation(
                        id=self.id,
                        root=self.root,
                        store=store,
                        targets=targets,
                    )
                ),
            )
        except BaseException:
            os.close(self._owner)
            raise

    def hold(
        self,
        reference: _FileIdentity,
        repository_root: Path | None = None,
        store: RelPath = ".viper/store",
    ) -> None:
        """Protect these bytes through the entire owning workflow."""
        root = (repository_root or self.root).resolve(strict=True)
        with self._mutex:
            if self._closed:
                raise PublicationError("workflow has already closed")
            namespace = (root, store)
            if namespace not in self._readers:
                self._readers[namespace] = WorkflowReaders(PayloadLocks(root, store))
            self._readers[namespace].hold(reference)
            if isinstance(reference, ResolvedFileRef):
                base = ResolvedFileRef(
                    sha256=reference.sha256,
                    bytes=reference.bytes,
                    stored_at=reference.stored_at,
                )
                self._refs[document_digest(base)] = base

    def _remember(self, reference: ResolvedFileRef, location: LocalSource) -> None:
        """Remember only the observed copy used by this workflow."""
        self.hold(reference, store=self.store)
        base = ResolvedFileRef(
            sha256=reference.sha256,
            bytes=reference.bytes,
            stored_at=reference.stored_at,
        )
        self._locations[document_digest(base), document_digest(location)] = (
            base,
            location,
        )

    def has_verified_copies(self, inventory: SnapshotInventory) -> bool:
        """Return whether every publication target has a verified snapshot copy."""
        if not self.targets:
            return False

        registry = StorageRegistry(self.root, self.store)
        copies = registry.backings(inventory.source)

        return all(
            any(
                copy.source_files == inventory.source_files
                and copy_matches_target(copy, target)
                for copy in copies
            )
            for target in self.targets
        )

    def admit(
        self,
        inventory: SnapshotInventory,
        *,
        locations: dict[str, tuple[LocalSource, ...]] | None = None,
    ) -> None:
        """Save a recoverable upload request before returning to computation."""
        registry = StorageRegistry(self.root, self.store)
        key = document_digest(inventory.source)
        with self._mutex:
            if self._closed:
                raise PublicationError("workflow has already closed")
            record = registry.snapshot(inventory.source)
            if record is None or record.inventory != inventory:
                raise PublicationError("snapshot must be registered before queueing")
            for member in inventory.source_files:
                reference = resolve_snapshot_file_ref(inventory.source, member)
                self.hold(reference, store=self.store)
                for location in (locations or {}).get(member.path, ()):
                    self._remember(reference, location)
            if not self.targets:
                return
            path = _job_path(
                self.operation_path.parent / "jobs" / f"{key}.json", write=True
            )
            with operation_lock(self.operation_path):
                operation = load_operation(self.operation_path)
                if key not in operation.jobs:
                    write_synchronized(
                        path, canonical_json_bytes(PublicationJob(inventory=inventory))
                    )
                    registry.pin_source(inventory.source, source_pin(operation, key))
                    operation = operation.model_copy(
                        update={"jobs": (*operation.jobs, key)}
                    )
                    save_operation(self.operation_path, operation)
            if not self._started:
                self._started = True
                start_publication_worker(self.root)

    def record_path(
        self,
        reference: ResolvedFileRef,
        path: Path,
        repository_root: Path | None = None,
        store: RelPath = ".viper/store",
    ) -> None:
        """Select the verified local copy and preserve foreign file ownership."""
        root = (repository_root or self.root).resolve(strict=True)
        self.hold(reference, repository_root=root, store=store)
        if root != self.root or store != self.store:
            return
        try:
            relative = path.relative_to(root).as_posix()
        except ValueError:
            return
        status = path.stat()
        observed = LocalSource.observation(status)
        location = StorageRegistry(root, store).binding(reference, relative)
        with self._mutex:
            if (
                location is not None
                and location.observed_stat == observed
                and not location.retired
            ):
                self._remember(reference, location)

    def record_terminal(self, reference: TerminalFile) -> None:
        """Record the final reference for a result path."""
        with self._mutex:
            self.hold(reference)
            self._terminals[reference.stored_at.path] = reference

    def note_result(self, succeeded: bool) -> None:
        """Record a failed run even if the workflow returns normally."""
        with self._mutex:
            self._successful = self._successful and succeeded

    def refs(self) -> tuple[ResolvedFileRef, ...]:
        """Return all file references recorded by this workflow."""
        with self._mutex:
            refs = {
                document_digest(ref): ref
                for ref in load_operation(self.operation_path).refs
            }
            refs.update(self._refs)
            return tuple(refs[key] for key in sorted(refs))

    def close(self, succeeded: bool = True) -> None:
        """Close collection, release readers, and leave cloud work queued."""
        with self._mutex:
            if self._closed:
                return
            self._successful = self._successful and succeeded
            try:
                if self.before_close is not None:
                    with bind_session(self):
                        self.before_close()
                self._closed = True
                with operation_lock(self.operation_path):
                    operation = load_operation(self.operation_path)
                    refs = {
                        document_digest(reference): reference
                        for reference in operation.refs
                    }
                    refs.update(self._refs)
                    locations = {
                        (document_digest(ref), document_digest(source)): (ref, source)
                        for ref, source in operation.locations
                    }
                    locations.update(self._locations)
                    operation = operation.model_copy(
                        update={
                            "status": "succeeded" if self._successful else "failed",
                            "refs": tuple(refs[key] for key in sorted(refs)),
                            "terminals": self._terminals,
                            "locations": tuple(
                                locations[key] for key in sorted(locations)
                            ),
                        }
                    )
                    if not self.targets:
                        operation = operation.model_copy(update={"published": True})
                    save_operation(self.operation_path, operation)
            finally:
                self._closed = True
                for readers in self._readers.values():
                    readers.close()
                os.close(self._owner)
        if self.targets or self._has_backed_selections():
            start_publication_worker(self.root)

    def _has_backed_selections(self) -> bool:
        """Avoid starting a drainer when local-only work has nothing to offload."""
        registry = StorageRegistry(self.root, self.store)
        seen = set()
        for reference, _ in self._locations.values():
            identity = (reference.sha256, reference.bytes)
            if identity in seen:
                continue
            seen.add(identity)
            source = snapshot_for(reference.stored_at)
            if registry.backings(source, identity=reference) or registry.file_backings(
                reference
            ):
                return True
        return False


@contextmanager
def session_scope(
    root: Path,
    *,
    targets: tuple[PublicationTarget, ...] = (),
    session: PublicationSession | None = None,
    store: RelPath = ".viper/store",
) -> Generator[PublicationSession, None, None]:
    """Borrow the outer workflow or establish one owner at the native boundary."""
    root = root.resolve(strict=True)
    owner = session or current_session()
    created = owner is None
    if owner is None:
        owner = PublicationSession(root, targets, store)
    elif owner.root != root:
        raise PublicationError("nested workflow belongs to another workspace")
    elif targets and owner.targets != targets:
        raise PublicationError("nested workflow changes publication destinations")
    succeeded = False
    with bind_session(owner):
        try:
            yield owner
            succeeded = True
        finally:
            if not succeeded:
                owner.note_result(False)
            if created:
                if succeeded:
                    owner.close(True)
                else:
                    try:
                        owner.close(False)
                    except Exception:
                        # Preserve the exception from the scientific workflow.
                        # Recovery treats the still-open record as unsuccessful.
                        pass


def _jobs(path: Path, operation: Operation) -> tuple[PublicationJob, ...]:
    """Read the validated set of jobs owned by one operation."""
    return tuple(
        load_job(path.parent / "jobs" / f"{key}.json") for key in operation.jobs
    )


def _status(
    path: Path, operation: Operation, jobs: tuple[PublicationJob, ...]
) -> PublicationStatus:
    """Summarize the observed operation and job states once."""
    if operation.published and any(job.status != "complete" for job in jobs):
        raise PublicationError("completed publication contains unfinished jobs")
    errors = [job.error for job in jobs if job.status == "failed"]
    if operation.attempts >= 3:
        errors.append(operation.error)
    return PublicationStatus(
        operation_path=path,
        status="complete" if operation.published else "failed" if errors else "pending",
        completed=sum(job.status == "complete" for job in jobs),
        total=len(jobs),
        cleaned=operation.cleaned,
        error=None
        if operation.published
        else next((error for error in errors if error), None),
    )


def _wake_if_idle(operation: Operation) -> None:
    """Restart an idle publication worker during workspace save."""
    path = resolve_path(
        operation.root,
        ".viper/publications/.worker.lock",
        operation="write",
    )
    with file_lock(path, blocking=False) as acquired:
        if not acquired:
            return
    start_publication_worker(operation.root)


class _PublicationWait:
    """Back off while a job is unchanged, respecting the caller's deadline."""

    def __init__(self, deadline: float | None) -> None:
        """Start with an immediate check that a drainer is available."""
        self.deadline = deadline
        self.next_probe = 0.0
        self.delay = 0.1
        self.completed = -1

    def pause(self, operation: Operation, message: str, completed: int = 0) -> None:
        """Restart a stopped drainer and wait briefly for the next change."""
        now = time.monotonic()
        if self.deadline is not None and now >= self.deadline:
            raise TimeoutError(message)
        if now >= self.next_probe:
            _wake_if_idle(operation)
            self.next_probe = time.monotonic() + 5.0
        if self.completed != completed:
            self.delay, self.completed = 0.1, completed
        remaining = (
            self.delay if self.deadline is None else self.deadline - time.monotonic()
        )
        if remaining <= 0:
            raise TimeoutError(message)
        time.sleep(min(self.delay, remaining))
        self.delay = min(2.0, self.delay * 2)


def _publication_detail(
    result: PublicationStatus, jobs: tuple[PublicationJob, ...]
) -> str:
    """Report verified payload separately from pending snapshots."""
    if result.status == "pending" and result.completed == result.total:
        return "Finalizing verified copies"
    verified = sum(
        member.bytes
        for job in jobs
        if job.status == "complete"
        for member in job.inventory.source_files
    )
    summary = (
        f"{result.completed}/{result.total} snapshots  ·  {size(verified)} verified"
    )
    for job in jobs:
        if job.status == "pending" and job.attempts:
            if job.error:
                return f"{summary}  ·  Retrying snapshot"
            largest = max(
                job.inventory.source_files, key=lambda file: file.bytes, default=None
            )
            if largest:
                name = re.sub(r"[^a-zA-Z0-9_.-]", "_", Path(largest.path).name)[:48]
                return f"{summary}  ·  Pending {name} ({size(largest.bytes)})"
    return summary


def read_publication_status(operation_path: Path) -> PublicationStatus:
    """Inspect the current publication once, including open workflows."""
    path = operation_path.absolute()
    operation = load_operation(path)
    return _status(path, operation, _jobs(path, operation))


def read_publication_copies(
    operation_path: Path,
    source: StageResultSnapshotRef | GitSource,
) -> tuple[SnapshotCopy, ...]:
    """Read completed copies once. Pending snapshots have no copies yet."""
    path = operation_path.absolute()
    key = document_digest(source)
    operation = load_operation(path)
    if not operation.targets:
        return ()
    if key not in operation.jobs:
        raise PublicationError("snapshot is not enrolled in this workflow")
    job = load_job(path.parent / "jobs" / f"{key}.json")
    if job.status == "failed":
        raise PublicationError(job.error or "snapshot publication failed")
    return job.copies if job.status == "complete" else ()


def copy_matches_target(copy: SnapshotCopy, target: PublicationTarget) -> bool:
    """Match the cloud address, independently of the credentials used to publish."""
    validate_snapshot_copy(copy)
    return (
        copy.published is not None
        and ViperCloud._repository_for(copy.published) == target.repository
        and copy.expected.owner == target.destination.owner
        and copy.expected.workspace == target.destination.workspace
    )


def _verify_copy_targets(
    copies: tuple[SnapshotCopy, ...],
    targets: tuple[PublicationTarget, ...],
    subject: str,
) -> None:
    """Require an exact one-to-one match between verified copies and destinations."""
    remaining = list(targets)
    for copy in copies:
        for target in remaining:
            if copy_matches_target(copy, target):
                remaining.remove(target)
                break
        else:
            raise PublicationError(f"{subject} was published to a different target")
    if remaining:
        raise PublicationError(f"{subject} publication is missing a target")


def completed_copies(path: Path, operation: Operation) -> tuple[SnapshotCopy, ...]:
    """Check that every queued snapshot has a verified copy at each target."""
    if operation.status == "running":
        raise PublicationError("workflow is still open")
    registry = StorageRegistry(operation.root, operation.store)
    copies = []
    for job in _jobs(path, operation):
        if job.status != "complete":
            raise PublicationError("publication is incomplete")
        _verify_copy_targets(job.copies, operation.targets, "snapshot")
        registered = registry.backings(job.inventory.source)
        for copy in job.copies:
            if (
                copy.source != job.inventory.source
                or copy.source_files != job.inventory.source_files
                or copy not in registered
            ):
                raise PublicationError("completed copy differs from its verified proof")
        copies.extend(job.copies)
    return tuple(copies)


def retry_publication(operation_path: Path) -> PublicationStatus:
    """Reset only eligible failed work under the operation lock, then wake."""
    path = operation_path.absolute()
    # Validate the durable record before creating its lock.
    load_operation(path)
    with operation_lock(path):
        operation = load_operation(path)
        jobs = _jobs(path, operation)
        if _status(path, operation, jobs).status != "failed":
            raise PublicationRetryError("retry requires failed publication work")
        updated = []
        for key, job in zip(operation.jobs, jobs, strict=True):
            if job.status == "failed":
                job = job.model_copy(
                    update={
                        "status": "pending",
                        "attempts": 0,
                        "ready_at": 0.0,
                        "error": None,
                    }
                )
                save_job(path.parent / "jobs" / f"{key}.json", job)
            updated.append(job)
        if operation.attempts >= 3:
            operation = operation.model_copy(
                update={"attempts": 0, "ready_at": 0.0, "error": None}
            )
            save_operation(path, operation)
        result = _status(path, operation, tuple(updated))
    start_publication_worker(operation.root)
    return result
