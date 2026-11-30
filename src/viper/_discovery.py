"""Publish immutable storage evidence at deterministic discovery addresses."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from typing import TypeVar

from ._cloud import (
    SnapshotCopy,
    SnapshotInventory,
    ViperCloudDestination,
    ViperCloudError,
    canonical_json_bytes,
    validate_snapshot_copy,
)
from ._git_proof import GIT_PROOF_PREFIX, proof_member_path
from ._schema import ProtocolModel, RelPath, validate_repo_rel_path
from ._storage_registry import StorageRegistry
from .cloud import PublicationTarget, ViperCloud
from .references import (
    GitFileRef,
    GitSource,
    LocalFileRef,
    ResolvedBenchmarkResultRef,
    ResolvedFileRef,
    RunResultRef,
    SnapshotFileRef,
    StageResultSnapshotRef,
    resolve_snapshot_file_ref,
    snapshot_for,
)
from .serialization import document_digest


def _write(
    cloud: ViperCloud,
    destination: ViperCloudDestination,
    directory: str,
    record: ProtocolModel,
    *,
    verify_only: bool = False,
) -> None:
    """Create or check the record at its content-derived address."""
    path = f"{directory}/{document_digest(record)}.json"
    raw = canonical_json_bytes(record)
    if verify_only:
        if cloud.provider.read_discovery(destination, path) != raw:
            raise ViperCloudError("discovery record differs from verified evidence")
    else:
        cloud.provider.write_discovery(destination, path, raw)


def register_copy(
    cloud: ViperCloud,
    destination: ViperCloudDestination,
    copy: SnapshotCopy,
    *,
    verify_only: bool = False,
) -> None:
    """Expose a completed copy and its Git membership locators."""
    validate_snapshot_copy(copy)
    if copy.published is None:
        raise ViperCloudError("discovery requires a verified cloud copy")
    _write(
        cloud,
        destination,
        f"snapshots/{document_digest(copy.source)}/copies",
        copy,
        verify_only=verify_only,
    )
    for member in copy.source_files:
        if member.path.startswith(GIT_PROOF_PREFIX):
            key = member.path.removeprefix(GIT_PROOF_PREFIX).removesuffix(".json")
            if re.fullmatch(r"[0-9a-f]{64}", key):
                _write(
                    cloud,
                    destination,
                    f"git/{key}",
                    resolve_snapshot_file_ref(copy.published, member),
                    verify_only=verify_only,
                )


def register_discovery(
    cloud: ViperCloud,
    destination: ViperCloudDestination,
    registry: StorageRegistry,
    refs: Iterable[ResolvedFileRef],
    copies: Iterable[SnapshotCopy],
    terminals: Iterable[RunResultRef | ResolvedBenchmarkResultRef],
    *,
    verify_only: bool = False,
    copies_registered: bool = False,
) -> None:
    """Expose original inventories and their verified backing before result paths."""
    registered: set[SnapshotCopy] = set()
    inventories: set[SnapshotInventory] = set()
    covered: dict[tuple[str, int], ResolvedFileRef] = {}
    exact: dict[StageResultSnapshotRef | GitSource, set[SnapshotFileRef]] = {}
    git = set()
    known_inventories: dict[
        StageResultSnapshotRef | GitSource, SnapshotInventory | None
    ] = {}
    emitted_files: set[tuple[StageResultSnapshotRef | GitSource, ResolvedFileRef]] = (
        set()
    )

    def register(copy: SnapshotCopy, *, already_registered: bool = False) -> None:
        """Index a copy once and retain its exact member identities."""
        if copy in registered:
            return
        if not already_registered:
            register_copy(cloud, destination, copy, verify_only=verify_only)
        registered.add(copy)
        members = set(copy.source_files)
        if exact.setdefault(copy.source, members) != members:
            raise ViperCloudError("copy inventory differs from its original")
        assert copy.published is not None
        for member in copy.source_files:
            covered.setdefault(
                (member.sha256, member.bytes),
                resolve_snapshot_file_ref(copy.published, member),
            )
            if member.path.startswith(GIT_PROOF_PREFIX):
                git.add(member.path)

    for copy in copies:
        register(copy, already_registered=copies_registered)
    terminal_refs = tuple(terminals)
    for reference in refs:
        source = snapshot_for(reference.stored_at)
        member = reference.snapshot_member()
        if source in exact:
            if member not in exact[source]:
                raise ViperCloudError("reference differs from original inventory")
            continue
        if source not in known_inventories:
            record = registry.snapshot(source)
            known_inventories[source] = None if record is None else record.inventory
        inventory = known_inventories[source]
        if isinstance(reference.stored_at, LocalFileRef) and inventory is None:
            raise ViperCloudError("original snapshot inventory is unavailable")
        if inventory is not None and member not in inventory.source_files:
            raise ViperCloudError("reference differs from original inventory")
        for copy in registry.backings(source):
            register(copy)
            break
        if source in exact:
            if member not in exact[source]:
                raise ViperCloudError("reference differs from original inventory")
            continue
        if inventory is not None and inventory not in inventories:
            _write(
                cloud,
                destination,
                f"snapshots/{document_digest(source)}/inventories",
                inventory,
                verify_only=verify_only,
            )
            inventories.add(inventory)
        identity = (reference.sha256, reference.bytes)
        backing = covered.get(identity)
        if backing is None:
            alternatives = registry.backings(source, identity=reference)
            if alternatives:
                register(alternatives[0])
                backing = covered[identity]
            else:
                files = registry.file_backings(reference)
                if files:
                    backing = files[0]
        if isinstance(reference.stored_at, GitFileRef):
            if proof_member_path(reference.stored_at) in git:
                continue
            if terminal_refs:
                raise ViperCloudError("Git membership proof is unavailable")
        if backing is None:
            if terminal_refs and isinstance(reference.stored_at, LocalFileRef):
                raise ViperCloudError("result dependency has no verified cloud backing")
            continue
        key = (source, backing)
        if key not in emitted_files:
            _write(
                cloud,
                destination,
                f"snapshots/{document_digest(source)}/files/{member.sha256}",
                backing,
                verify_only=verify_only,
            )
            emitted_files.add(key)

    for reference in terminal_refs:
        path = reference.stored_at.path
        if terminal_type(path) is type(reference):
            _write(
                cloud,
                destination,
                f"paths/{path}",
                reference,
                verify_only=verify_only,
            )


def terminal_type(
    path: RelPath,
) -> type[RunResultRef] | type[ResolvedBenchmarkResultRef] | None:
    """Return the reference type for a canonical terminal path."""
    match = re.fullmatch(
        r"experiments/[a-z][a-z0-9_]*/runs/[a-z][a-z0-9_]*/"
        r"[0-9A-HJKMNP-TV-Z]{26}/(resolved\.yaml|benchmark\.result\.yaml)",
        path,
    )
    if match is None:
        return None
    return RunResultRef if match[1] == "resolved.yaml" else ResolvedBenchmarkResultRef


_Record = TypeVar("_Record", bound=ProtocolModel)


def _read_record(
    target: PublicationTarget,
    cloud: ViperCloud,
    directory: RelPath,
    path: RelPath,
    model: type[_Record],
) -> _Record:
    """Check the record's canonical bytes and content-derived address."""
    raw = cloud.provider.read_discovery(target.destination, path)
    if raw is None:
        raise ViperCloudError("listed discovery record disappeared")
    record = model.model_validate_json(raw)
    if (
        path != f"{directory}/{document_digest(record)}.json"
        or raw != canonical_json_bytes(record)
    ):
        raise ViperCloudError("discovery record differs from its address")
    return record


def read_records(
    clients: Iterable[tuple[PublicationTarget, ViperCloud]],
    directory: RelPath,
    model: type[_Record],
) -> Iterator[_Record]:
    """Read unique records in one discovery directory."""
    directory = validate_repo_rel_path(directory)
    seen: set[_Record] = set()
    for target, cloud in clients:
        for path in cloud.provider.iter_discovery(target.destination, directory):
            record = _read_record(target, cloud, directory, path, model)
            if record not in seen:
                seen.add(record)
                yield record


def terminal_records(
    clients: Iterable[tuple[PublicationTarget, ViperCloud]],
) -> Iterator[RunResultRef | ResolvedBenchmarkResultRef]:
    """Enumerate every original result occurrence in the path index."""
    seen: set[RunResultRef | ResolvedBenchmarkResultRef] = set()
    for target, cloud in clients:
        for path in cloud.provider.iter_discovery(target.destination, "paths"):
            directory = path.rsplit("/", 1)[0]
            relative = directory.removeprefix("paths/")
            model = terminal_type(relative)
            if model is None:
                raise ViperCloudError("discovery terminal path is invalid")
            record = _read_record(target, cloud, directory, path, model)
            if record.stored_at.path != relative:
                raise ViperCloudError("discovery terminal has another logical path")
            if record not in seen:
                seen.add(record)
                yield record
