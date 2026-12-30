"""Read and write the cloud discovery index."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from pathlib import Path

from viper._schema import SHA256

from ._cloud import (
    SnapshotCopy,
    SnapshotInventory,
    ViperCloudDestination,
    ViperCloudError,
    canonical_json_bytes,
    validate_snapshot_copy,
)
from ._git_proof import GIT_PROOF_PREFIX, GitFileProof, proof_member_path
from ._ontology_pack import DISCOVERY, pack_members
from ._schema import ProtocolModel, RelPath, validate_repo_rel_path
from ._storage_registry import StorageRegistry
from .cloud import PublicationTarget, ViperCloud
from .references import (
    BenchmarkFile,
    GitFileRef,
    GitSource,
    HuggingFaceStageResultSnapshotRef,
    LocalStageResultSnapshotRef,
    ResolvedFileRef,
    RunFile,
    SnapshotFileRef,
    StageResultSnapshotRef,
    _FileIdentity,
    is_local_file,
    resolve_snapshot_file_ref,
    snapshot_for,
)
from .repository import read_local_git_source, read_source, resolve_path
from .serialization import document_digest


class MissingDiscoveryBacking(ViperCloudError):
    """Identify a result dependency that has no verified cloud backing yet."""

    def __init__(self, reference: ResolvedFileRef, message: str) -> None:
        """Keep the missing reference available to the publication worker."""
        super().__init__(message)
        self.reference = reference


def _write(
    cloud: ViperCloud,
    destination: ViperCloudDestination,
    directory: str,
    record: ProtocolModel,
    *,
    verify_only: bool = False,
) -> None:
    """Write the record at its digest key, or check an existing record."""
    path = f"{directory}/{document_digest(record)}.json"
    raw = canonical_json_bytes(record)
    if verify_only:
        if cloud.provider.read_discovery(destination, path) != raw:
            raise ViperCloudError("discovery record differs from verified evidence")
    else:
        cloud.provider.write_discovery(destination, path, raw)


def copy_version_path(copy: SnapshotCopy) -> RelPath:
    """Locate the Git pointer for one exact published copy."""
    return f".viper/pointers/versions/{document_digest(copy)}.sha256"


def committed_copy_version(root: Path, copy: SnapshotCopy) -> SHA256 | None:
    """Read the verification digest from the checked-out Git commit."""
    path = copy_version_path(copy)
    try:
        resolve_path(root, path, operation="read")
        source = read_source(root)
        location = GitFileRef(
            repository=source.repository,
            commit=source.commit,
            path=path,
        )
        raw = read_local_git_source(root, location)
    except (OSError, ValueError):
        return None

    if not re.fullmatch(rb"[0-9a-f]{64}\n", raw):
        return None

    return raw[:-1].decode("ascii")


def register_copy(
    cloud: ViperCloud,
    destination: ViperCloudDestination,
    copy: SnapshotCopy,
    *,
    verify_only: bool = False,
) -> None:
    """Index a completed snapshot copy and its Git proofs."""
    validate_snapshot_copy(copy)
    published = copy.published
    if published is None:
        raise ViperCloudError("discovery requires a verified cloud copy")
    if cloud.provider.portable_discovery and isinstance(
        copy.source, LocalStageResultSnapshotRef
    ):
        # Index the sealed address, never the producer's filesystem. A caller
        # holding an original reference can also look up its content ID.
        if (
            not isinstance(published, HuggingFaceStageResultSnapshotRef)
            or ViperCloud._repository_for(published) != cloud.repository
        ):
            raise ViperCloudError(
                "public discovery requires a copy in the approved dataset"
            )
        commit = copy.source.commit
        copy = copy.model_copy(update={"source": published})
        _write(
            cloud,
            destination,
            f"snapshots/{commit}/portable",
            copy,
            verify_only=verify_only,
        )
    ontology_pack = pack_members(copy.source_files)
    _write(
        cloud,
        destination,
        f"snapshots/{document_digest(copy.source)}/copies",
        copy,
        verify_only=verify_only,
    )
    if ontology_pack is not None:
        _write(cloud, destination, DISCOVERY, copy, verify_only=verify_only)
    for member in copy.source_files:
        if member.path.startswith(GIT_PROOF_PREFIX):
            key = member.path.removeprefix(GIT_PROOF_PREFIX).removesuffix(".json")
            if re.fullmatch(r"[0-9a-f]{64}", key):
                _write(
                    cloud,
                    destination,
                    f"git/{key}",
                    resolve_snapshot_file_ref(published, member),
                    verify_only=verify_only,
                )


def git_proof_backing(
    registry: StorageRegistry,
    proof: GitFileProof,
    *,
    preferred: Iterable[SnapshotCopy] = (),
) -> ResolvedFileRef | None:
    """Find a verified proof and its source file in the same cloud snapshot."""
    metadata = SnapshotFileRef(
        path=proof_member_path(proof.reference),
        **_FileIdentity._from_bytes(canonical_json_bytes(proof)).model_dump(),
    )
    reference = proof.reference
    for copies in (
        preferred,
        registry.backings(snapshot_for(reference.stored_at), identity=reference),
    ):
        for copy in copies:
            if (
                copy.published is not None
                and reference.snapshot_member() in copy.source_files
                and metadata in copy.source_files
            ):
                return resolve_snapshot_file_ref(copy.published, metadata)
    sources = {
        snapshot_for(reference.stored_at)
        for reference in registry.file_backings(proof.reference)
        if reference.stored_at.path == proof.reference.stored_at.path
    }
    return next(
        (
            locator
            for locator in registry.file_backings(metadata)
            if locator.stored_at.path == proof_member_path(proof.reference)
            and snapshot_for(locator.stored_at) in sources
        ),
        None,
    )


def register_discovery(
    cloud: ViperCloud,
    destination: ViperCloudDestination,
    registry: StorageRegistry,
    refs: Iterable[ResolvedFileRef],
    copies: Iterable[SnapshotCopy],
    terminals: Iterable[RunFile | BenchmarkFile],
    *,
    verify_only: bool = False,
    copies_registered: bool = False,
) -> None:
    """Index dependencies before publishing result paths."""
    registered: dict[SnapshotCopy, None] = {}
    inventories: set[SnapshotInventory] = set()
    covered: dict[tuple[str, int], ResolvedFileRef] = {}
    exact: dict[StageResultSnapshotRef | GitSource, set[SnapshotFileRef]] = {}
    known_inventories: dict[
        StageResultSnapshotRef | GitSource, SnapshotInventory | None
    ] = {}
    emitted_files: set[tuple[StageResultSnapshotRef | GitSource, ResolvedFileRef]] = (
        set()
    )

    def register(copy: SnapshotCopy, *, already_registered: bool = False) -> None:
        """Register the copy once and track the files it covers."""
        if copy in registered:
            return
        if not already_registered:
            register_copy(cloud, destination, copy, verify_only=verify_only)
        registered[copy] = None
        members = set(copy.source_files)
        if exact.setdefault(copy.source, members) != members:
            raise ViperCloudError("copy inventory differs from its original")
        assert copy.published is not None
        for member in copy.source_files:
            covered.setdefault(
                (member.sha256, member.bytes),
                resolve_snapshot_file_ref(copy.published, member),
            )

    for copy in copies:
        register(copy, already_registered=copies_registered)
    terminal_refs = tuple(terminals)
    for reference in refs:
        source = snapshot_for(reference.stored_at)
        member = reference.snapshot_member()
        if isinstance(reference.stored_at, GitFileRef):
            proof = registry.git_file_proof(reference.stored_at)
            if proof is not None and proof.reference.snapshot_member() == member:
                locator = git_proof_backing(registry, proof, preferred=registered)
                if locator is not None:
                    if not any(
                        copy.published == snapshot_for(locator.stored_at)
                        and locator.snapshot_member() in copy.source_files
                        for copy in registered
                    ):
                        _write(
                            cloud,
                            destination,
                            f"git/{document_digest(reference.stored_at)}",
                            locator,
                            verify_only=verify_only,
                        )
                    continue
            if terminal_refs:
                raise MissingDiscoveryBacking(
                    reference, "Git membership proof is unavailable"
                )
            continue
        if source in exact:
            if member not in exact[source]:
                raise ViperCloudError("reference differs from original inventory")
            continue
        if source not in known_inventories:
            record = registry.snapshot(source)
            known_inventories[source] = None if record is None else record.inventory
        inventory = known_inventories[source]
        if is_local_file(reference.stored_at) and inventory is None:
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
            if cloud.provider.portable_discovery and isinstance(
                source, LocalStageResultSnapshotRef
            ):
                raise MissingDiscoveryBacking(
                    reference, "public discovery requires a complete snapshot copy"
                )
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
        if backing is None:
            if terminal_refs and is_local_file(reference.stored_at):
                raise MissingDiscoveryBacking(
                    reference, "result dependency has no verified cloud backing"
                )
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
            if cloud.provider.portable_discovery and is_local_file(reference.stored_at):
                source = snapshot_for(reference.stored_at)
                member = reference.snapshot_member()
                published = next(
                    (
                        copy.published
                        for copy in registered
                        if copy.source == source and member in copy.source_files
                    ),
                    None,
                )
                if published is None:
                    raise MissingDiscoveryBacking(
                        reference, "public terminal requires a verified copy"
                    )
                reference = type(reference).from_file(
                    resolve_snapshot_file_ref(published, member)
                )
            _write(
                cloud,
                destination,
                f"paths/{path}",
                reference,
                verify_only=verify_only,
            )


def terminal_type(
    path: RelPath,
) -> type[RunFile] | type[BenchmarkFile] | None:
    """Return the reference type for a canonical terminal path."""
    match = re.fullmatch(
        r"experiments/[a-z][a-z0-9_]*/runs/[a-z][a-z0-9_]*/"
        r"[0-9A-HJKMNP-TV-Z]{26}/(resolved\.yaml|benchmark\.result\.yaml)",
        path,
    )
    if match is None:
        return None
    return RunFile if match[1] == "resolved.yaml" else BenchmarkFile


def _read_record[Record: ProtocolModel](
    target: PublicationTarget,
    cloud: ViperCloud,
    directory: RelPath,
    path: RelPath,
    model: type[Record],
) -> Record:
    """Read a record and verify its digest key and encoding."""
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


def read_records[Record: ProtocolModel](
    clients: Iterable[tuple[PublicationTarget, ViperCloud]],
    directory: RelPath,
    model: type[Record],
) -> Iterator[Record]:
    """Read unique records in one discovery directory."""
    directory = validate_repo_rel_path(directory)
    seen: set[Record] = set()
    for target, cloud in clients:
        for path in cloud.provider.iter_discovery(target.destination, directory):
            record = _read_record(target, cloud, directory, path, model)
            if record not in seen:
                seen.add(record)
                yield record


def terminal_records(
    clients: Iterable[tuple[PublicationTarget, ViperCloud]],
) -> Iterator[RunFile | BenchmarkFile]:
    """List distinct run and benchmark references in the path index."""
    seen: set[RunFile | BenchmarkFile] = set()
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


def file_records(
    clients: Iterable[tuple[PublicationTarget, ViperCloud]], key: RelPath
) -> Iterator[ResolvedFileRef]:
    """Select exact members of published snapshots without downloading payloads."""
    for target, cloud in clients:
        for path in cloud.provider.iter_discovery(target.destination, "snapshots"):
            parts = path.split("/")
            if len(parts) != 4 or parts[2] not in ("copies", "inventories"):
                continue
            directory = path.rsplit("/", 1)[0]
            if parts[2] == "copies":
                copy = validate_snapshot_copy(
                    _read_record(target, cloud, directory, path, SnapshotCopy)
                )
                if copy.published is None:
                    raise ViperCloudError("discovery requires a verified cloud copy")
                source, members = copy.source, copy.source_files
            else:
                inventory = _read_record(
                    target, cloud, directory, path, SnapshotInventory
                )
                source, members = inventory.source, inventory.source_files
                if isinstance(source, (LocalStageResultSnapshotRef, GitSource)):
                    continue
            if parts[1] != document_digest(source):
                raise ViperCloudError("discovered inventory differs from its address")
            if not isinstance(source, GitSource):
                for member in members:
                    if member.path == key:
                        yield resolve_snapshot_file_ref(source, member)
