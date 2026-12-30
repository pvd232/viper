"""Save snapshot file lists and track their known local copies."""

from __future__ import annotations

import hashlib
import os
import sqlite3
import stat
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import TypeAdapter
from yaml import YAMLError

from ._cloud import (
    LocalSource,
    SnapshotCopy,
    SnapshotInventory,
    SnapshotSources,
    canonical_json_bytes,
    validate_snapshot_copy,
)
from ._git_proof import GitFileProof, verify_git_file_proof
from ._projections import PUBLICATION, RETENTION, STORAGE
from ._schema import SHA256, RelPath
from ._storage_locks import file_lock
from .artifact_values import (
    FileObservation,
    ResolvedArtifact,
    StageArtifactRef,
    artifact_members,
)
from .evidence import VerificationError
from .references import (
    GitFileRef,
    GitSource,
    LocalStageResultSnapshotRef,
    PlanFile,
    ResolvedFileRef,
    SnapshotFileRef,
    StageResultSnapshotRef,
    _FileIdentity,
    is_cloud_file,
    is_local_file,
    resolve_snapshot_file_ref,
    snapshot_for,
)
from .repository import resolve_path
from .serialization import (
    document_digest,
    ensure_directory_synchronized,
    mapping_digest,
    parse_yaml_bytes,
    write_synchronized,
)

RetentionPreference = Literal["inherit", "keep", "offload"]

_ArtifactSelection = StageArtifactRef | RelPath
_RETENTION_ADAPTER = TypeAdapter(RetentionPreference)


def _artifact_key(
    source: StageResultSnapshotRef,
    selection: _ArtifactSelection,
) -> SHA256:
    """Scope retention to a physical snapshot and its original member.

    Independent copies have independent retention policies. The input path
    and stage output alternatives occupy disjoint JSON types.
    """
    return mapping_digest(
        {
            "source": source.model_dump(mode="json"),
            "selection": selection
            if isinstance(selection, str)
            else selection.model_dump(mode="json"),
        }
    )


class StorageRegistryError(RuntimeError):
    """Report invalid stored metadata or conflicting local file records."""


class StorageRegistry:
    """Track snapshot contents and known local file paths in one database."""

    def __init__(
        self,
        repository_root: Path,
        store: RelPath = ".viper/store",
        *,
        observation_only: bool = False,
    ) -> None:
        """Select the database path and optional observation-only access."""
        self.repository_root = repository_root.resolve(strict=True)
        self.store = store
        self._observation_only = observation_only
        self._synchronized_directories: set[Path] = set()
        self.store_root = resolve_path(self.repository_root, store, operation="write")
        self.path = resolve_path(
            self.repository_root,
            f"{store}/registry.sqlite3",
            operation="write",
        )

    @contextmanager
    def _transaction(
        self, *, write: bool = False
    ) -> Generator[sqlite3.Connection, None, None]:
        """Read or update metadata in a short SQLite transaction.

        Keep file hashing and cloud transfers outside this block.
        """
        if write and self._observation_only:
            raise StorageRegistryError("storage observation cannot update registry")
        cnx: sqlite3.Connection | None = None
        try:
            path = resolve_path(
                self.repository_root,
                f"{self.store}/registry.sqlite3",
                operation="write" if write else "read",
            )
            if write:
                path.parent.mkdir(parents=True, exist_ok=True)
            elif self._observation_only:
                with path.open("rb") as stream:
                    wal_mode = 2 in stream.read(20)[18:20]
                sidecars = (
                    resolve_path(
                        self.repository_root,
                        f"{self.store}/registry.sqlite3{suffix}",
                        operation="write",
                    )
                    for suffix in ("-wal", "-shm")
                )
                if wal_mode or any(sidecar.exists() for sidecar in sidecars):
                    raise StorageRegistryError(
                        "storage observation requires rollback journal mode"
                    )

            mode = "rwc" if write else "ro"
            cnx = sqlite3.connect(
                f"{path.as_uri()}?mode={mode}",
                uri=True,
                isolation_level=None,
            )
            cnx.row_factory = sqlite3.Row
            cnx.execute("PRAGMA foreign_keys = ON")
            cnx.execute("PRAGMA synchronous = FULL")
            cnx.execute("BEGIN IMMEDIATE" if write else "BEGIN")

            version = cnx.execute("PRAGMA user_version").fetchone()[0]
            if version == 0 and write:
                tables = cnx.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                ).fetchall()
                if tables:
                    raise StorageRegistryError("unrecognized storage registry")
                for statement in STORAGE:
                    cnx.execute(statement)
                cnx.execute("PRAGMA user_version = 1")
            elif version != 1:
                raise StorageRegistryError("unsupported storage registry version")

            if write:
                for stmt in (*RETENTION, *PUBLICATION):
                    cnx.execute(stmt)
                cnx.execute(
                    "CREATE TABLE IF NOT EXISTS save_epoch ("
                    "singleton INTEGER PRIMARY KEY CHECK(singleton = 1), "
                    "operation TEXT NOT NULL, targets TEXT NOT NULL, "
                    "inventory TEXT NOT NULL)"
                )
            yield cnx
            cnx.commit()
        except VerificationError:
            # A rejected claim leaves the registry intact. Preserve its precise cause.
            raise
        except (OSError, ValueError, TypeError, sqlite3.Error, YAMLError) as error:
            raise StorageRegistryError("storage registry is invalid") from error
        finally:
            if cnx is not None:
                cnx.close()

    @staticmethod
    def _require_open(cnx: sqlite3.Connection) -> None:
        if cnx.execute("SELECT 1 FROM save_epoch").fetchone():
            raise StorageRegistryError("artifact registration epoch is closed")

    def close_save_epoch(self, targets: SHA256) -> str:
        """Fence new registrations and reserve one restartable operation ID."""
        with self._transaction(write=True) as cnx:
            digest = hashlib.sha256()
            for row in cnx.execute("SELECT key, inventory FROM snapshots ORDER BY key"):
                digest.update(row["key"].encode())
                digest.update(hashlib.sha256(row["inventory"]).digest())
            for row in cnx.execute("SELECT key FROM artifact_versions ORDER BY key"):
                digest.update(row["key"].encode())
            inventory = digest.hexdigest()
            row = cnx.execute("SELECT * FROM save_epoch").fetchone()
            if row is not None:
                if row["targets"] != targets or row["inventory"] != inventory:
                    raise StorageRegistryError("closed inventory or target changed")
                return row["operation"]
            operation = uuid4().hex
            cnx.execute(
                "INSERT INTO save_epoch VALUES (1, ?, ?, ?)",
                (operation, targets, inventory),
            )
            return operation

    def open_save_epoch(self) -> None:
        """Explicitly resume registration for a new workload after a handoff."""
        lock = resolve_path(
            self.repository_root, ".viper/publications/save.lock", operation="write"
        )
        lock.parent.mkdir(parents=True, exist_ok=True)
        with file_lock(lock, blocking=False) as acquired:
            if not acquired:
                raise StorageRegistryError("cannot reopen registration during save")
            with self._transaction(write=True) as cnx:
                cnx.execute("DELETE FROM save_epoch")

    @staticmethod
    def _location(row: sqlite3.Row) -> LocalSource:
        """Read a local file record from a database row."""
        return LocalSource(
            path=row["path"],
            observed_stat=(
                row["device"],
                row["inode"],
                row["mtime_ns"],
                row["ctime_ns"],
            ),
            custody=row["custody"],
            retired=bool(row["retired"]),
        )

    @staticmethod
    def _inventory(
        cnx: sqlite3.Connection,
        source: StageResultSnapshotRef | GitSource,
    ) -> SnapshotInventory | None:
        """Load the saved file list and check that database member records agree."""
        key = document_digest(source)
        row = cnx.execute(
            "SELECT inventory FROM snapshots WHERE key = ?",
            (key,),
        ).fetchone()
        if row is None:
            return None

        inventory = SnapshotInventory.model_validate(parse_yaml_bytes(row["inventory"]))
        if inventory.source != source:
            raise StorageRegistryError("registered snapshot address differs")

        indexed = cnx.execute(
            "SELECT path, sha256, bytes FROM snapshot_members "
            "WHERE snapshot_key = ? ORDER BY path",
            (key,),
        ).fetchall()
        expected = tuple(
            (file.path, file.sha256, file.bytes) for file in inventory.source_files
        )
        if tuple(tuple(item) for item in indexed) != expected:
            raise StorageRegistryError("registered membership index differs")
        return inventory

    def inventories(self) -> tuple[SnapshotInventory, ...]:
        """List authenticated registered inventories without reading payload bytes."""
        if not self.path.exists():
            return ()
        with self._transaction() as cnx:
            inventories = []
            for row in cnx.execute("SELECT key, inventory FROM snapshots ORDER BY key"):
                inventory = SnapshotInventory.model_validate(
                    parse_yaml_bytes(row["inventory"])
                )
                if document_digest(inventory.source) != row["key"]:
                    raise StorageRegistryError("registered snapshot address differs")
                if self._inventory(cnx, inventory.source) != inventory:
                    raise StorageRegistryError("registered snapshot inventory differs")
                inventories.append(inventory)
            return tuple(inventories)

    def snapshot(
        self,
        source: StageResultSnapshotRef | GitSource,
    ) -> SnapshotSources | None:
        """Return the full file list and known local paths, including missing files."""
        try:
            path = resolve_path(
                self.repository_root,
                f"{self.store}/registry.sqlite3",
                operation="write",
            )
            if not path.exists():
                return None
        except (OSError, ValueError) as error:
            raise StorageRegistryError("storage registry path is invalid") from error

        with self._transaction() as cnx:
            inventory = self._inventory(cnx, source)
            if inventory is None:
                return None

            rows = cnx.execute(
                "SELECT b.*, m.path AS member_path FROM snapshot_members AS m "
                "JOIN local_bindings AS b ON b.sha256 = m.sha256 AND b.bytes = m.bytes "
                "WHERE m.snapshot_key = ? ORDER BY m.path, b.path",
                (document_digest(source),),
            ).fetchall()
            locations: dict[RelPath, list[LocalSource]] = {}
            for row in rows:
                locations.setdefault(row["member_path"], []).append(self._location(row))
            return SnapshotSources(
                inventory=inventory,
                locations={name: tuple(copies) for name, copies in locations.items()},
            )

    def references_at(self, path: RelPath) -> set[ResolvedFileRef]:
        """Find explicitly registered file publications at one exact key."""
        if not self.path.exists():
            return set()
        with self._transaction() as cnx:
            if not cnx.execute(
                "SELECT 1 FROM sqlite_master WHERE name = 'artifact_versions'"
            ).fetchone():
                return set()
            rows = cnx.execute(
                "SELECT s.inventory FROM snapshots s JOIN snapshot_members m "
                "ON s.key = m.snapshot_key WHERE m.path = ?",
                (path,),
            ).fetchall()
            refs = set()
            for row in rows:
                inventory = SnapshotInventory.model_validate_json(row["inventory"])
                source = inventory.source
                if isinstance(source, GitSource):
                    continue
                if (
                    cnx.execute(
                        "SELECT 1 FROM artifact_versions WHERE key = ?",
                        (_artifact_key(source, path),),
                    ).fetchone()
                    is None
                ):
                    continue
                for member in inventory.source_files:
                    if member.path == path:
                        refs.add(resolve_snapshot_file_ref(source, member))
            return refs

    def register_frozen_plan(self, plan: PlanFile) -> None:
        """Record the original snapshot selected by successful plan freezing."""
        location = plan.stored_at
        if not is_local_file(location):
            raise StorageRegistryError(
                "frozen plan must have an original local snapshot"
            )
        source = snapshot_for(location)
        if source.workspace != self.repository_root or source.store != self.store:
            raise StorageRegistryError("frozen plan belongs to another store")
        key = document_digest(source)
        with self._transaction(write=True) as cnx:
            inventory = self._inventory(cnx, source)
            if (
                inventory is None
                or plan.snapshot_member() not in inventory.source_files
            ):
                raise StorageRegistryError("frozen plan is not a registered member")
            existing = cnx.execute(
                "SELECT snapshot_key FROM frozen_plans WHERE path = ?",
                (location.path,),
            ).fetchone()
            if existing is not None and existing["snapshot_key"] != key:
                raise StorageRegistryError("frozen plan identity changed")
            if existing is None:
                self._require_open(cnx)
            cnx.execute(
                "INSERT OR IGNORE INTO frozen_plans VALUES (?, ?)",
                (location.path, key),
            )

    def frozen_plan(self, path: RelPath) -> PlanFile | None:
        """Read the explicitly registered original plan, never a backup copy."""
        if not self.path.exists():
            return None
        with self._transaction() as cnx:
            if (
                cnx.execute(
                    "SELECT 1 FROM sqlite_master WHERE name = 'frozen_plans'"
                ).fetchone()
                is None
            ):
                return None
            row = cnx.execute(
                "SELECT s.inventory, p.snapshot_key FROM frozen_plans AS p "
                "JOIN snapshots AS s ON s.key = p.snapshot_key WHERE p.path = ?",
                (path,),
            ).fetchone()
            if row is None:
                return None
            inventory = SnapshotInventory.model_validate(
                parse_yaml_bytes(row["inventory"])
            )
            source = inventory.source
            if (
                not isinstance(source, LocalStageResultSnapshotRef)
                or source.workspace != self.repository_root
                or source.store != self.store
                or document_digest(source) != row["snapshot_key"]
            ):
                raise StorageRegistryError("registered frozen plan snapshot differs")
            checked = self._inventory(cnx, source)
            if checked is None:
                raise StorageRegistryError("registered frozen plan is unavailable")
            for member in checked.source_files:
                if member.path == path:
                    return PlanFile.from_file(resolve_snapshot_file_ref(source, member))
            raise StorageRegistryError(
                "registered frozen plan is not a snapshot member"
            )

    def _prepare(
        self,
        member: _FileIdentity,
        location: LocalSource,
    ) -> LocalSource:
        """Check that the verified file still matches its recorded file details."""
        if location.retired:
            return location

        try:
            path = resolve_path(self.repository_root, location.path, operation="read")
            if (
                location.custody != "external"
                and path.parent not in self._synchronized_directories
            ):
                ensure_directory_synchronized(path.parent)
                self._synchronized_directories.add(path.parent)
            descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
            try:
                if location.custody != "external":
                    os.fsync(descriptor)
                status = os.fstat(descriptor)
            finally:
                os.close(descriptor)
        except (OSError, ValueError) as error:
            raise StorageRegistryError("local source is unavailable") from error

        observation = LocalSource.observation(status)
        # Publication links can change ctime while verified bytes stay unchanged.
        if (
            not stat.S_ISREG(status.st_mode)
            or status.st_size != member.bytes
            or observation[:3] != location.observed_stat[:3]
        ):
            raise StorageRegistryError("source changed before registration")
        return location.model_copy(update={"observed_stat": observation})

    def _bind(
        self,
        cnx: sqlite3.Connection,
        member: _FileIdentity,
        location: LocalSource,
    ) -> None:
        """Register a checked local copy and reject conflicting file records."""
        row = cnx.execute(
            "SELECT * FROM local_bindings WHERE path = ? AND retired = 0",
            (location.path,),
        ).fetchone()

        if row is not None:
            same_payload = (
                row["sha256"] == member.sha256 and row["bytes"] == member.bytes
            )
            if location.retired:
                if same_payload:
                    raise StorageRegistryError(
                        "active binding needs explicit retirement"
                    )
            elif row["custody"] == location.custody == "external":
                if not same_payload:
                    cnx.execute(
                        "UPDATE local_bindings SET retired = 1 "
                        "WHERE path = ? AND retired = 0",
                        (location.path,),
                    )
            elif (
                not same_payload
                or row["custody"] != location.custody
                or (
                    (row["device"], row["inode"]) != location.observed_stat[:2]
                    and location.custody != "cache"
                )
            ):
                raise StorageRegistryError("local source already has another binding")

        cnx.execute(
            "INSERT OR REPLACE INTO local_bindings VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                location.path,
                member.sha256,
                member.bytes,
                *location.observed_stat,
                location.custody,
                int(location.retired),
            ),
        )

    def register_snapshot(self, record: SnapshotSources) -> SHA256:
        """Save the snapshot's file list and register its known local copies."""
        prepared = tuple(
            (member, self._prepare(member, location))
            for member in record.inventory.source_files
            for location in record.locations.get(member.path, ())
        )
        key = document_digest(record.inventory.source)

        with self._transaction(write=True) as cnx:
            previous = self._inventory(cnx, record.inventory.source)
            if previous is not None and previous != record.inventory:
                raise StorageRegistryError("original snapshot inventory changed")

            # Backing verification reasserts an existing immutable inventory
            # without enrolling any new snapshot or local source.
            if previous is None or prepared:
                self._require_open(cnx)
            if previous is None:
                cnx.execute(
                    "INSERT INTO snapshots VALUES (?, ?)",
                    (key, canonical_json_bytes(record.inventory)),
                )
                for member in record.inventory.source_files:
                    cnx.execute(
                        "INSERT OR IGNORE INTO payloads VALUES (?, ?)",
                        (member.sha256, member.bytes),
                    )
                    cnx.execute(
                        "INSERT INTO snapshot_members VALUES (?, ?, ?, ?)",
                        (key, member.path, member.sha256, member.bytes),
                    )

            for member, location in prepared:
                self._bind(cnx, member, location)
        return key

    def record_materialization(
        self,
        member: _FileIdentity,
        path: Path,
        *,
        custody: Literal["output", "cache", "external"] = "cache",
        observation: FileObservation | None = None,
    ) -> LocalSource:
        """Bind verified bytes using their supplied observation when available."""
        candidate = path if path.is_absolute() else self.repository_root / path
        relative = candidate.relative_to(self.repository_root).as_posix()
        actual = resolve_path(self.repository_root, relative, operation="read")
        if observation is None:
            observation = LocalSource.observation(actual.stat())
        location = self._prepare(
            member,
            LocalSource(
                path=relative,
                observed_stat=observation,
                custody=custody,
            ),
        )

        with self._transaction(write=True) as cnx:
            cnx.execute(
                "INSERT OR IGNORE INTO payloads VALUES (?, ?)",
                (member.sha256, member.bytes),
            )
            self._bind(cnx, member, location)
        return location

    def register_artifact(
        self,
        source: StageResultSnapshotRef,
        selection: _ArtifactSelection,
        artifact: ResolvedArtifact,
    ) -> SHA256:
        """Register an exact artifact and all of its files.

        The caller supplies a resolved producer artifact or captured input file.
        Every file must belong to the recorded snapshot. Registering it again
        preserves its retention preference.
        """
        files = tuple(artifact_members(artifact).values())
        if isinstance(selection, str) and tuple(file.path for file in files) != (
            selection,
        ):
            raise StorageRegistryError(
                "artifact must contain only the file at the selected path"
            )
        paths = tuple(sorted({file.path for file in files}))
        key = _artifact_key(source, selection)
        snapshot_key = document_digest(source)

        with self._transaction(write=True) as cnx:
            self._require_open(cnx)
            inventory = self._inventory(cnx, source)
            if inventory is None:
                raise StorageRegistryError("artifact snapshot is not registered")
            if not set(files).issubset(inventory.source_files):
                raise StorageRegistryError("artifact differs from its snapshot")

            previous = cnx.execute(
                "SELECT key FROM artifact_versions WHERE key = ?",
                (key,),
            ).fetchone()
            if previous is not None:
                previous_paths = tuple(
                    row["path"]
                    for row in cnx.execute(
                        "SELECT path FROM artifact_members "
                        "WHERE artifact_key = ? ORDER BY path",
                        (key,),
                    )
                )
                if previous_paths != paths:
                    raise StorageRegistryError("registered artifact changed")
                return key

            cnx.execute(
                "INSERT INTO artifact_versions (key, snapshot_key) VALUES (?, ?)",
                (key, snapshot_key),
            )
            cnx.executemany(
                "INSERT INTO artifact_members (artifact_key, snapshot_key, path) "
                "VALUES (?, ?, ?)",
                ((key, snapshot_key, path) for path in paths),
            )
        return key

    def retire_materialization(self, expected: LocalSource) -> bool:
        """Retire the file binding and retain the physical file."""
        with self._transaction(write=True) as cnx:
            changed = cnx.execute(
                "UPDATE local_bindings SET retired = 1 WHERE path = ? "
                "AND device = ? AND inode = ? AND mtime_ns = ? AND ctime_ns = ? "
                "AND custody = ? AND retired = 0",
                (expected.path, *expected.observed_stat, expected.custody),
            )
            return changed.rowcount == 1

    @staticmethod
    def _retention(
        connection: sqlite3.Connection,
        source: StageResultSnapshotRef,
        selection: _ArtifactSelection,
    ) -> RetentionPreference | None:
        """Read a registered preference while preserving an absent registration."""
        row = connection.execute(
            "SELECT preference FROM artifact_versions WHERE key = ?",
            (_artifact_key(source, selection),),
        ).fetchone()
        return (
            None
            if row is None
            else _RETENTION_ADAPTER.validate_python(row["preference"])
        )

    def retention(
        self,
        source: StageResultSnapshotRef,
        selection: _ArtifactSelection,
    ) -> RetentionPreference:
        """Read this artifact's saved preference."""
        with self._transaction() as cnx:
            preference = self._retention(cnx, source, selection)
            if preference is None:
                raise StorageRegistryError("artifact version is not registered")
            return preference

    def artifact_policy(
        self,
        source: StageResultSnapshotRef,
        selection: _ArtifactSelection,
        *,
        default_offload: bool,
        policy_cache: dict[tuple[str, int], bool],
    ) -> tuple[RetentionPreference | None, dict[SnapshotFileRef, bool]]:
        """Read one artifact using byte-policy observations from this request."""
        if not self.path.exists():
            return None, {}
        with self._transaction() as cnx:
            if (
                cnx.execute(
                    "SELECT 1 FROM sqlite_master WHERE name = 'artifact_versions'"
                ).fetchone()
                is None
            ):
                return None, {}
            preference = self._retention(cnx, source, selection)
            if preference is None:
                return None, {}
            members = {}
            for reference in self._artifact_files(cnx, source, selection):
                identity = (reference.sha256, reference.bytes)
                if identity not in policy_cache:
                    policy_cache[identity] = self.offload_permitted(
                        cnx, reference, default_offload=default_offload
                    )
                members[reference.snapshot_member()] = policy_cache[identity]
            return preference, members

    def set_retention(
        self,
        source: StageResultSnapshotRef,
        selection: _ArtifactSelection,
        preference: RetentionPreference,
    ) -> None:
        """Save this artifact's preference for future cleanup decisions."""
        preference = _RETENTION_ADAPTER.validate_python(preference)
        with self._transaction(write=True) as cnx:
            changed = cnx.execute(
                "UPDATE artifact_versions SET preference = ? WHERE key = ?",
                (preference, _artifact_key(source, selection)),
            )
            if changed.rowcount != 1:
                raise StorageRegistryError("artifact version is not registered")

    def artifact_files(
        self,
        source: StageResultSnapshotRef,
        selection: _ArtifactSelection,
    ) -> tuple[ResolvedFileRef, ...]:
        """Return references for every file in the registered artifact."""
        with self._transaction() as cnx:
            return self._artifact_files(cnx, source, selection)

    @staticmethod
    def _artifact_files(
        connection: sqlite3.Connection,
        source: StageResultSnapshotRef,
        selection: _ArtifactSelection,
    ) -> tuple[ResolvedFileRef, ...]:
        """Read exact artifact membership within the caller's metadata transaction."""
        inventory = StorageRegistry._inventory(connection, source)
        rows = connection.execute(
            "SELECT path FROM artifact_members WHERE artifact_key = ? ORDER BY path",
            (_artifact_key(source, selection),),
        ).fetchall()
        if inventory is None or not rows:
            raise StorageRegistryError("artifact version is not registered")
        paths = {row["path"] for row in rows}
        return tuple(
            resolve_snapshot_file_ref(source, file)
            for file in inventory.source_files
            if file.path in paths
        )

    @staticmethod
    def offload_permitted(
        connection: sqlite3.Connection,
        identity: _FileIdentity,
        *,
        default_offload: bool,
    ) -> bool:
        """Check whether every artifact sharing these bytes allows offloading.

        Call this in the database transaction that authorizes deletion.
        Check current preferences again when queued cleanup runs. Other
        deletion checks still apply, including cloud copies and readers.
        Files outside registered artifacts follow the current global default.
        """
        rows = connection.execute(
            "SELECT DISTINCT artifact_versions.key, artifact_versions.preference "
            "FROM artifact_versions "
            "JOIN artifact_members "
            "ON artifact_members.artifact_key = artifact_versions.key "
            "JOIN snapshot_members "
            "ON snapshot_members.snapshot_key = artifact_members.snapshot_key "
            "AND snapshot_members.path = artifact_members.path "
            "WHERE snapshot_members.sha256 = ? AND snapshot_members.bytes = ?",
            (identity.sha256, identity.bytes),
        ).fetchall()
        if not rows:
            return default_offload
        return all(
            row["preference"] == "offload"
            or (row["preference"] == "inherit" and default_offload)
            for row in rows
        )

    def persist_backing(self, copy: SnapshotCopy, proof_path: RelPath) -> None:
        """Install an immutable verified proof before indexing its exact bytes."""
        self.register_backing(copy, proof_path, create=True)

    def register_backing(
        self, copy: SnapshotCopy, proof_path: RelPath, *, create: bool = False
    ) -> None:
        """Index an immutable proof of a verified, unchanged cloud copy.

        The publisher or verified copy importer must establish cloud verification
        before indexing the proof. The registry stores the proof's address and hash;
        the operation and its completed jobs govern publication status.
        """
        validate_snapshot_copy(copy)
        if copy.published is None:
            raise StorageRegistryError("cloud copy has not been verified")
        if create:
            path = resolve_path(self.repository_root, proof_path, operation="write")
            write_synchronized(path, canonical_json_bytes(copy))
        path = resolve_path(self.repository_root, proof_path, operation="read")
        raw = path.read_bytes()
        if SnapshotCopy.model_validate(parse_yaml_bytes(raw)) != copy:
            raise StorageRegistryError("cloud proof differs from the registered copy")
        self.register_snapshot(
            SnapshotSources(
                inventory=SnapshotInventory(
                    source=copy.source, source_files=copy.source_files
                )
            )
        )
        with self._transaction(write=True) as cnx:
            cnx.execute(
                "INSERT OR REPLACE INTO cloud_backings VALUES (?, ?, ?, ?)",
                (
                    document_digest(copy.source),
                    document_digest(copy),
                    proof_path,
                    hashlib.sha256(raw).hexdigest(),
                ),
            )

    def _proof_bytes(self, row: sqlite3.Row, label: str) -> bytes:
        """Read confined proof bytes and compare the saved registry digest."""
        path = resolve_path(self.repository_root, row["proof_path"], operation="read")
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != row["proof_sha256"]:
            raise StorageRegistryError(f"saved {label} proof changed")
        return raw

    def backings(
        self,
        source: StageResultSnapshotRef | GitSource,
        identity: _FileIdentity | None = None,
    ) -> tuple[SnapshotCopy, ...]:
        """Read verified proofs for a snapshot or for identical shared bytes."""
        if not self.path.exists():
            return ()
        with self._transaction() as cnx:
            if (
                cnx.execute(
                    "SELECT 1 FROM sqlite_master WHERE name = 'cloud_backings'"
                ).fetchone()
                is None
            ):
                return ()
            if identity is None:
                rows = cnx.execute(
                    "SELECT proof_path, proof_sha256 FROM cloud_backings "
                    "WHERE snapshot_key = ? ORDER BY copy_key",
                    (document_digest(source),),
                ).fetchall()
            else:
                rows = cnx.execute(
                    "SELECT DISTINCT b.proof_path, b.proof_sha256 "
                    "FROM cloud_backings AS b JOIN snapshot_members AS m "
                    "ON m.snapshot_key = b.snapshot_key "
                    "WHERE m.sha256 = ? AND m.bytes = ? ORDER BY b.proof_path",
                    (identity.sha256, identity.bytes),
                ).fetchall()
        copies = []
        for row in rows:
            raw = self._proof_bytes(row, "cloud")
            copy = validate_snapshot_copy(
                SnapshotCopy.model_validate(parse_yaml_bytes(raw))
            )
            if copy.published is None:
                raise StorageRegistryError("saved cloud copy is incomplete")
            if identity is None:
                if copy.source != source:
                    raise StorageRegistryError("saved cloud proof has another source")
            elif not any(
                file.sha256 == identity.sha256 and file.bytes == identity.bytes
                for file in copy.source_files
            ):
                raise StorageRegistryError("saved cloud proof has different bytes")
            copies.append(copy)
        return tuple(copies)

    def pin_source(self, source: StageResultSnapshotRef | GitSource, key: str) -> None:
        """Preserve this snapshot's local bytes while publication is pending."""
        source_key = document_digest(source)
        with self._transaction(write=True) as cnx:
            if self._inventory(cnx, source) is None:
                raise StorageRegistryError("pending source snapshot is not registered")
            saved = cnx.execute(
                "SELECT snapshot_key FROM publication_sources WHERE key = ?", (key,)
            ).fetchone()
            if saved is not None and saved["snapshot_key"] != source_key:
                raise StorageRegistryError("pending publication source changed")
            cnx.execute(
                "INSERT OR IGNORE INTO publication_sources VALUES (?, ?)",
                (key, source_key),
            )

    def unpin_source(self, key: str) -> None:
        """Release a source after all of its requested copies have verified."""
        with self._transaction(write=True) as cnx:
            cnx.execute("DELETE FROM publication_sources WHERE key = ?", (key,))

    @staticmethod
    def source_is_pending(
        identity: _FileIdentity, connection: sqlite3.Connection
    ) -> bool:
        """Check pending publication of any snapshot sharing these bytes."""
        if (
            connection.execute(
                "SELECT 1 FROM sqlite_master WHERE name = 'publication_sources'"
            ).fetchone()
            is None
        ):
            return False
        return (
            connection.execute(
                "SELECT 1 FROM publication_sources AS p JOIN snapshot_members AS m "
                "ON m.snapshot_key = p.snapshot_key "
                "WHERE m.sha256 = ? AND m.bytes = ? LIMIT 1",
                (identity.sha256, identity.bytes),
            ).fetchone()
            is not None
        )

    def binding(self, identity: _FileIdentity, path: RelPath) -> LocalSource | None:
        """Read the current record for this exact local copy."""
        if not self.path.exists():
            return None
        with self._transaction() as cnx:
            row = cnx.execute(
                "SELECT * FROM local_bindings WHERE path = ? "
                "AND sha256 = ? AND bytes = ? AND retired = 0",
                (path, identity.sha256, identity.bytes),
            ).fetchone()
            return None if row is None else self._location(row)

    def register_verified_file(self, reference: ResolvedFileRef) -> None:
        """Remember a cloud file after its downloaded bytes pass verification.

        The proof establishes availability for the selected file only. Verify the
        other snapshot members separately.
        """
        if not is_cloud_file(reference.stored_at):
            raise StorageRegistryError(
                "verified file needs a self-describing cloud address"
            )
        base = ResolvedFileRef(
            stored_at=reference.stored_at,
            sha256=reference.sha256,
            bytes=reference.bytes,
        )
        key = document_digest(base)
        relative = f"{self.store}/proofs/files/{key}.json"
        self._register_file_proof(base, key, relative, canonical_json_bytes(base))

    def register_git_file(self, proof: GitFileProof, raw: bytes) -> None:
        """Retain Git address membership only after its objects and bytes verify."""
        verify_git_file_proof(proof, raw)
        coordinate = document_digest(proof.reference.stored_at)
        self._register_file_proof(
            proof.reference,
            f"git:{coordinate}",
            f"{self.store}/proofs/git/{coordinate}.json",
            canonical_json_bytes(proof),
        )

    def _register_file_proof(
        self, reference: ResolvedFileRef, key: str, relative: RelPath, raw: bytes
    ) -> None:
        """Save a verified file's proof, then register its hash and size."""
        path = resolve_path(self.repository_root, relative, operation="write")
        write_synchronized(path, raw)
        with self._transaction(write=True) as cnx:
            if key.startswith("git:"):
                previous = cnx.execute(
                    "SELECT sha256, bytes FROM verified_files WHERE key = ?", (key,)
                ).fetchone()
                if previous is not None and tuple(previous) != (
                    reference.sha256,
                    reference.bytes,
                ):
                    raise StorageRegistryError(
                        "Git address has conflicting file identities"
                    )
            cnx.execute(
                "INSERT OR IGNORE INTO payloads VALUES (?, ?)",
                (reference.sha256, reference.bytes),
            )
            cnx.execute(
                "INSERT OR IGNORE INTO verified_files VALUES (?, ?, ?, ?, ?)",
                (
                    key,
                    reference.sha256,
                    reference.bytes,
                    relative,
                    hashlib.sha256(raw).hexdigest(),
                ),
            )

    def git_file_proof(self, location: GitFileRef) -> GitFileProof | None:
        """Read the immutable proof for this exact repository, commit and path."""
        return self.git_file_proof_by_key(f"git:{document_digest(location)}")

    def git_file_proof_by_key(self, key: str) -> GitFileProof | None:
        """Read a saved Git proof using its portable metadata member's key."""
        if not key.startswith("git:"):
            raise ValueError("Git proof key must start with git:")
        if not self.path.exists():
            return None
        with self._transaction() as cnx:
            if (
                cnx.execute(
                    "SELECT 1 FROM sqlite_master WHERE name = 'verified_files'"
                ).fetchone()
                is None
            ):
                return None
            row = cnx.execute(
                "SELECT * FROM verified_files WHERE key = ?",
                (key,),
            ).fetchone()
        if row is None:
            return None
        raw = self._proof_bytes(row, "Git file")
        proof = GitFileProof.model_validate_json(raw)
        if (
            f"git:{document_digest(proof.reference.stored_at)}" != key
            or proof.reference.sha256 != row["sha256"]
            or proof.reference.bytes != row["bytes"]
        ):
            raise StorageRegistryError(
                "saved Git proof has another address or identity"
            )
        return proof

    def file_backings(self, identity: _FileIdentity) -> tuple[ResolvedFileRef, ...]:
        """Read unchanged proofs of individually verified cloud files."""
        if not self.path.exists():
            return ()
        with self._transaction() as cnx:
            if (
                cnx.execute(
                    "SELECT 1 FROM sqlite_master WHERE name = 'verified_files'"
                ).fetchone()
                is None
            ):
                return ()
            rows = cnx.execute(
                "SELECT proof_path, proof_sha256 FROM verified_files "
                "WHERE sha256 = ? AND bytes = ? AND key NOT LIKE 'git:%' ORDER BY key",
                (identity.sha256, identity.bytes),
            ).fetchall()
        result = []
        for row in rows:
            raw = self._proof_bytes(row, "cloud file")
            reference = ResolvedFileRef.model_validate(parse_yaml_bytes(raw))
            if (
                reference.sha256 != identity.sha256
                or reference.bytes != identity.bytes
                or not is_cloud_file(reference.stored_at)
            ):
                raise StorageRegistryError(
                    "saved cloud file proof has another identity"
                )
            result.append(reference)
        return tuple(result)

    def locations(self, identity: _FileIdentity) -> tuple[LocalSource, ...]:
        """List registered local copies of these exact bytes."""
        if not self.path.exists():
            return ()
        with self._transaction() as cnx:
            rows = cnx.execute(
                "SELECT * FROM local_bindings WHERE sha256 = ? AND bytes = ? "
                "AND retired = 0 ORDER BY path",
                (identity.sha256, identity.bytes),
            ).fetchall()
            return tuple(self._location(row) for row in rows)
