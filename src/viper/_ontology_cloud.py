"""Incremental ontology publication using VIPER's verified file store and queue."""

from __future__ import annotations

import hashlib
import os
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import NamedTemporaryFile

from ._cloud import SnapshotCopy, validate_snapshot_copy
from ._deferred import storage
from ._discovery import read_records
from ._offload import copy_matches_target
from ._ontology_pack import (
    DISCOVERY,
    HEADER,
    PREFIX,
    Binding,
    PackIndex,
    encode,
    pack_members,
)
from .evidence import VerificationError
from .references import (
    GitSource,
    SnapshotFileRef,
    StageResultSnapshotRef,
    resolve_snapshot_file_ref,
)
from .repository import resolve_path
from .serialization import document_digest, synchronize_directory, write_synchronized


@dataclass
class Coverage:
    """Track published or enrolled identities without reading record content."""

    records: set[str] = field(default_factory=set)
    bindings: dict[tuple[str, str, int], str] = field(default_factory=dict)

    def add(self, index: PackIndex) -> None:
        """Reject incompatible histories even when the records are identical."""
        self.records.update(index.records)
        for relation, owner, position, digest in index.bindings:
            key = (relation, owner, position)
            if self.bindings.setdefault(key, digest) != digest:
                raise VerificationError("conflicting ontology binding in cloud packs")

    def missing(self, local: Coverage) -> tuple[set[str], tuple[Binding, ...]]:
        """Select only records and bindings absent from the covered history."""
        bindings = []
        for key, digest in local.bindings.items():
            current = self.bindings.get(key)
            if current is None:
                bindings.append((*key, digest))
            elif current != digest:
                raise VerificationError("local ontology binding conflicts with cloud")
        return local.records - self.records, tuple(sorted(bindings))


def local_state(store: storage.ArtifactStore) -> Coverage:
    """Take a consistent inventory of the standalone ontology tables."""
    if not store.registry.path.exists():
        return Coverage()
    with store.registry._transaction() as db:
        if (
            db.execute("SELECT 1 FROM sqlite_master WHERE name='records'").fetchone()
            is None
        ):
            return Coverage()
        return Coverage(
            {row[0] for row in db.execute("SELECT digest FROM records")},
            {
                (relation, owner, position): digest
                for relation, owner, position, digest in db.execute(
                    "SELECT relation,owner,position,digest FROM bindings"
                )
            },
        )


def contains(store: storage.ArtifactStore, digest: str) -> bool:
    """Check one owner without enumerating all records or contacting cloud."""
    if not store.registry.path.exists():
        return False
    with store.registry._transaction() as db:
        return (
            db.execute("SELECT 1 FROM sqlite_master WHERE name='records'").fetchone()
            is not None
            and db.execute("SELECT 1 FROM records WHERE digest=?", (digest,)).fetchone()
            is not None
        )


def _index_path(store: storage.ArtifactStore, member: SnapshotFileRef) -> Path:
    return resolve_path(
        store.repository_root,
        f"{store.store}/ontology-indexes/{member.sha256}.json",
        operation="write",
    )


def _read_index(
    store: storage.ArtifactStore,
    source: StageResultSnapshotRef,
    payload: SnapshotFileRef,
    member: SnapshotFileRef,
    *,
    allow_fetch: bool,
) -> PackIndex | None:
    """Keep verified small indexes after ordinary payload retention/offload."""
    path = _index_path(store, member)
    ref = resolve_snapshot_file_ref(source, member)
    if path.exists():
        raw = path.read_bytes()
    elif allow_fetch:
        raw = store.read(ref)
    else:
        raw = store._objects.read(ref)
        if raw is None:
            return None
    index = PackIndex.decode(raw, member, payload.sha256)
    if allow_fetch and not path.exists():
        write_synchronized(path, raw)
    return index


def local_coverage(store: storage.ArtifactStore, *, allow_fetch: bool) -> Coverage:
    """Include locally enrolled packs so interrupted saves never repack a delta."""
    covered = Coverage()
    for inventory in store.registry.inventories():
        members = pack_members(inventory.source_files)
        if members is None:
            continue
        if isinstance(inventory.source, GitSource):
            raise VerificationError("ontology pack cannot be a Git source")
        payload, member = members
        index = _read_index(
            store, inventory.source, payload, member, allow_fetch=allow_fetch
        )
        if index is not None:
            covered.add(index)
    return covered


def _discovered_copies(store: storage.ArtifactStore):
    """List authenticated pack descriptors without transferring their payloads."""
    seen: set[SnapshotCopy] = set()
    for target, cloud in store.discovery_clients():
        for copy in read_records(((target, cloud),), DISCOVERY, SnapshotCopy):
            validate_snapshot_copy(copy)
            if not copy_matches_target(copy, target):
                raise VerificationError(
                    "ontology publication has a different destination"
                )
            if pack_members(copy.source_files) is None:
                raise VerificationError("ontology discovery points to a non-pack")
            if copy not in seen:
                seen.add(copy)
                yield cloud, copy


def discover(store: storage.ArtifactStore) -> tuple[SnapshotCopy, ...]:
    """List authenticated descriptors without transferring their payloads."""
    return tuple(copy for _, copy in _discovered_copies(store))


def _remote_indexes(
    store: storage.ArtifactStore, copies: Sequence[SnapshotCopy] | None = None
):
    """Read indices, optionally restricted to an already verified hydration set."""
    selected = (
        _discovered_copies(store)
        if copies is None
        else ((None, copy) for copy in copies)
    )
    seen: dict[str, str] = {}
    for cloud, copy in selected:
        validate_snapshot_copy(copy)
        members = pack_members(copy.source_files)
        if members is None:
            if copies is None:
                raise VerificationError("ontology discovery points to a non-pack")
            continue
        if copy.published is None:
            raise VerificationError("ontology publication has no verified destination")
        if store.targets and not any(
            copy_matches_target(copy, target) for target in store.targets
        ):
            raise VerificationError("ontology publication has a different destination")
        payload, member = members
        previous = seen.setdefault(payload.sha256, member.sha256)
        if previous != member.sha256:
            raise VerificationError("different indexes for the same ontology pack")
        if copy not in store.registry.backings(copy.source):
            if copies is not None:
                raise VerificationError(
                    "ontology recovery requires already verified copies"
                )
            assert cloud is not None
            cloud.verify_copy(copy)
            proof = f"{store.store}/proofs/{document_digest(copy)}.json"
            store.registry.persist_backing(copy, proof)
        source = copy.published if copies is None else copy.source
        if isinstance(source, GitSource):
            raise VerificationError("ontology pack cannot be a Git source")
        index = _read_index(store, source, payload, member, allow_fetch=True)
        assert index is not None
        yield copy, payload, index


def prepare(store: storage.ArtifactStore) -> tuple[set[str], tuple[Binding, ...]]:
    """Compare local identities with locally enrolled and remote verified packs."""
    local = local_state(store)
    if not (local.records or local.bindings):
        return set(), ()
    covered = local_coverage(store, allow_fetch=True)
    records, bindings = covered.missing(local)
    if records or bindings:
        for _, _, index in _remote_indexes(store):
            covered.add(index)
        records, bindings = covered.missing(local)
    return records, bindings


def capture(
    store: storage.ArtifactStore, digests: set[str], bindings: tuple[Binding, ...]
) -> None:
    """Stream the delta to an immutable file and admit it to the current workflow."""
    if not (digests or bindings):
        return
    directory = resolve_path(
        store.repository_root, f"{store.store}/ontology-staging", operation="write"
    )
    directory.mkdir(parents=True, exist_ok=True)
    capture_started = False
    with NamedTemporaryFile(dir=directory, suffix=".jsonl", delete=False) as stream:
        path = Path(stream.name)
        try:
            digest = hashlib.sha256()

            def write(raw: bytes) -> None:
                digest.update(raw)
                stream.write(raw)

            write(HEADER)
            with store.registry._transaction() as db:
                for key in sorted(digests):
                    row = db.execute(
                        "SELECT document FROM records WHERE digest=?", (key,)
                    ).fetchone()
                    if row is None or hashlib.sha256(row[0]).hexdigest() != key:
                        raise VerificationError("ontology record changed before save")
                    write(row[0] + b"\n")
            for row in bindings:
                write(encode(["binding", *row]))
            stream.flush()
            os.fsync(stream.fileno())
            address = digest.hexdigest()
            index = PackIndex(address, tuple(sorted(digests)), bindings)
            raw = index.encode()
            capture_started = True
            _, members = store.capture(
                {
                    f"{PREFIX}packs/{address}.jsonl": path,
                    f"{PREFIX}indexes/{address}.json": raw,
                },
                path_custody="cache",
            )
            pair = pack_members(members)
            assert pair is not None
            if pair[0].sha256 != address:
                raise VerificationError("captured ontology payload changed")
            write_synchronized(_index_path(store, pair[1]), raw)
            synchronize_directory(directory)
        finally:
            if not capture_started:
                path.unlink(missing_ok=True)


def restore(
    store: storage.ArtifactStore, copies: Sequence[SnapshotCopy] | None = None
) -> int:
    """Merge missing immutable rows atomically, preserving every original address."""
    local = local_state(store)
    covered = Coverage()
    packs: list[tuple[Path, PackIndex]] = []
    seen: set[str] = set()
    for copy, payload, index in _remote_indexes(store, copies):
        covered.add(index)
        if payload.sha256 in seen:
            continue
        seen.add(payload.sha256)
        needed = Coverage(
            set(index.records), {row[:3]: row[3] for row in index.bindings}
        )
        records, bindings = local.missing(needed)
        if records or bindings:
            source = copy.published if copies is None else copy.source
            if source is None or isinstance(source, GitSource):
                raise VerificationError("ontology pack has an invalid source")
            path = store.resolve(resolve_snapshot_file_ref(source, payload))
            packs.append((path, index))
    if not packs:
        return 0
    # Authenticate all documents first, then merge bindings across pack boundaries.
    with store.transaction(write=True) as registry:
        for path, index in packs:
            with path.open("rb") as stream:
                if stream.readline() != HEADER:
                    raise VerificationError("unknown ontology pack format")
                for digest in index.records:
                    raw = stream.readline()
                    if not raw.endswith(b"\n"):
                        raise VerificationError("truncated ontology document")
                    registry.restore_document(digest, raw[:-1])
                for row in index.bindings:
                    if stream.readline() != encode(["binding", *row]):
                        raise VerificationError("ontology binding differs from index")
                if stream.read(1):
                    raise VerificationError("unexpected ontology pack content")
        for _, index in packs:
            for row in index.bindings:
                registry.restore_binding(*row)
        registry.validate_restored(
            {digest for _, index in packs for digest in index.records},
            {row for _, index in packs for row in index.bindings},
        )
    return len(covered.records - local.records)
