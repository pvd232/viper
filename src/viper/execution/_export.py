"""Export a verified run and its supporting files into a directory."""

from __future__ import annotations

import hashlib
import inspect
import json
import os
import shutil
import sqlite3
import tempfile
from collections.abc import Iterator, Mapping
from contextlib import closing, contextmanager, nullcontext
from pathlib import Path, PurePosixPath
from typing import Any

import yaml
from pydantic import TypeAdapter, ValidationError

from .. import ontology as o
from .._schema import SHA256, ProtocolModel, RelPath
from .._source import RunFetcher
from .._verification.storage import fetch_git_file_bytes
from .._verified_cache import verify_resolved_file_bytes
from ..config import Config, ConfigTypeRef
from ..evidence import VerificationError, VerificationPolicy
from ..http import ExternalExecutableSpec
from ..references import (
    GitFileRef,
    ResolvedFileRef,
    SnapshotFileRef,
    StageResultSnapshotRef,
    StorageRef,
    snapshot_location,
)
from ..repository import (
    RootError,
    read_local_git_source,
    read_source,
    resolve_execution_path,
    resolve_root,
)
from ..runs import RunPlan, RunResult
from ..serialization import parse_yaml_bytes, unique_json_object
from ..storage import ArtifactStore
from ..verification import verify_run_result
from .errors import RunExportError
from .results import (
    RunBundleEntry,
    RunBundleManifest,
    RunBundleSnapshot,
    RunExportResult,
)

_STORAGE_ADAPTER = TypeAdapter(StorageRef)


def _canonical_json(value: object) -> bytes:
    """Serialize one manifest value with stable object-key ordering."""
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()


def _source_key(source: Mapping[str, Any]) -> str:
    """Return one stable identity for an original payload location."""
    return hashlib.sha256(_canonical_json(dict(source))).hexdigest()


def _host_source(spec: ConfigTypeRef | ExternalExecutableSpec) -> dict[str, Any]:
    """Describe config source or an executable using its hash and identifying fields."""
    if isinstance(spec, ConfigTypeRef):
        return {
            "kind": "viper_source",
            **spec.model_dump(include={"bytes", "path", "sha256", "symbol"}),
        }
    return {
        "kind": "executable",
        **spec.model_dump(include={"bytes", "command", "executable_id", "sha256"}),
    }


class _RecordingFetcher:
    """Record every immutable payload read through the normal execution fetcher."""

    def __init__(
        self, delegate: RunFetcher, *, local_source: Path | None = None
    ) -> None:
        self.delegate = delegate
        self.local_source = local_source
        self.repository_root = delegate.repository_root
        self.payloads: dict[str, tuple[dict[str, Any], bytes]] = {}
        self.snapshots: dict[str, tuple[tuple[RelPath, str], ...]] = {}

    def __call__(self, location: StorageRef) -> bytes:
        """Retrieve and retain one payload by its complete storage locator."""
        source = location.model_dump(mode="json")
        key = _source_key(source)
        if key in self.payloads:
            return self.payloads[key][1]
        if self.local_source is not None and isinstance(location, GitFileRef):
            try:
                raw = read_local_git_source(self.local_source, location)
            except (OSError, ValueError) as exc:
                raise VerificationError(
                    "source requires the pinned local Git history"
                ) from exc
        else:
            raw = self.delegate(location)
        self.payloads[key] = (source, raw)
        return raw

    def read_executable_source(
        self, location: GitFileRef, policy: VerificationPolicy
    ) -> bytes:
        """Save source code only after the reader verifies that it can be trusted."""
        if self.local_source is not None:
            if not policy.permits_source(location.repository):
                raise VerificationError("executable source requires explicit approval")
            return self(location)
        return self._retain_local(
            location.model_dump(mode="json"),
            self.delegate.read_executable_source(location, policy),
        )

    def read(self, reference: ResolvedFileRef) -> bytes:
        """Resolve and retain the exact referenced bytes for portable export."""
        if self.local_source is not None and isinstance(
            reference.stored_at, GitFileRef
        ):
            return verify_resolved_file_bytes(reference, self(reference.stored_at))
        return self._retain_local(
            reference.stored_at.model_dump(mode="json"), self.delegate.read(reference)
        )

    def _retain_local(self, source: dict[str, Any], raw: bytes) -> bytes:
        """Retain one verified host payload under its stable logical identity."""
        self.payloads[_source_key(source)] = (source, raw)
        return raw

    def read_viper_source(self, reference: ConfigTypeRef) -> bytes:
        """Read and retain one installed VIPER config source file."""
        raw = (
            Path(inspect.getfile(Config)).resolve().parent / reference.path
        ).read_bytes()
        return self._retain_local(
            _host_source(reference),
            raw,
        )

    def read_plan_source(self, location: GitFileRef) -> bytes:
        """Read and retain one workspace source dependency from a frozen plan."""
        return self(location)

    def read_external_executable(
        self,
        spec: ExternalExecutableSpec,
        path: Path,
    ) -> bytes:
        """Read and retain one resolved external executable."""
        return self._retain_local(
            _host_source(spec),
            path.read_bytes(),
        )

    def read_external_executable_spec(self, spec: ExternalExecutableSpec) -> bytes:
        """Locate, read, and retain one executable required by a frozen plan."""
        selected = shutil.which(spec.command)
        if selected is None:
            raise RunExportError(f"required executable is unavailable: {spec.command}")
        return self._retain_local(
            _host_source(spec),
            Path(selected).resolve().read_bytes(),
        )

    def list_snapshot_files(
        self,
        snapshot: StageResultSnapshotRef,
    ) -> tuple[RelPath, ...]:
        """Record the complete ordered membership of one immutable snapshot."""
        source = snapshot.model_dump(mode="json")
        snapshot_key = _source_key(source)
        if snapshot_key in self.snapshots:
            return tuple(path for path, _ in self.snapshots[snapshot_key])
        paths = self.delegate.list_snapshot_files(snapshot)
        members = []
        for path in paths:
            location = snapshot_location(snapshot, path)
            self(location)
            members.append((path, _source_key(location.model_dump(mode="json"))))
        self.snapshots[snapshot_key] = tuple(members)
        return paths

    def observe_snapshot(
        self,
        snapshot: StageResultSnapshotRef,
        reference: SnapshotFileRef,
    ) -> None:
        """Retain membership and require the referenced file to belong to it."""
        if reference.path not in self.list_snapshot_files(snapshot):
            raise RunExportError("referenced file is absent from its snapshot")

    @contextmanager
    def metric_records(self, refs: tuple[o.ArtifactRef, ...]) -> Iterator[o.Records]:
        """Keep verified calls and checks from the exact snapshot used by the run."""
        with o.Records.transaction(self.delegate.store.registry) as records:
            yield records
            self._retain_local(
                {"kind": "metric_evidence", "results": [ref.digest for ref in refs]},
                _metric_evidence(records, refs),
            )


class _BundleFetcher:
    """Serve evidence exclusively from the exported bundle."""

    def __init__(
        self,
        root: Path,
        manifest: RunBundleManifest,
        repository_root: Path | None = None,
        *,
        local_only: bool = False,
    ) -> None:
        self.root = root
        self.local_only = local_only
        self.repository_root = repository_root or Path.cwd()
        self.entries = {entry.path: entry for entry in manifest.entries}
        self.metric_db: sqlite3.Connection | None = None
        self.unused_metrics = {
            entry.path
            for entry in manifest.entries
            if entry.source.get("kind") == "metric_evidence"
        }
        self.entries_by_source = {
            _source_key(entry.source): entry.path
            for entry in manifest.entries
            if entry.source.get("kind") != "root_run"
        }
        self.snapshots = {
            snapshot.source_sha256: snapshot.members for snapshot in manifest.snapshots
        }

    def __call__(self, location: StorageRef) -> bytes:
        """Read one bound object or reject the absent original location."""
        return self._read_local(location.model_dump(mode="json"))

    def read(self, reference: ResolvedFileRef) -> bytes:
        """Read and verify one resolved reference from the bundle."""
        return verify_resolved_file_bytes(reference, self(reference.stored_at))

    def read_executable_source(
        self, location: GitFileRef, policy: VerificationPolicy
    ) -> bytes:
        """Compare bundled source with the approved repository's pinned file."""
        if not policy.permits_source(location.repository):
            raise VerificationError("executable source requires explicit approval")
        try:
            authoritative = read_local_git_source(self.repository_root, location)
        except (OSError, ValueError) as exc:
            if self.local_only:
                raise VerificationError(
                    "source requires the pinned local Git history"
                ) from exc
            authoritative = fetch_git_file_bytes(location)
        raw = self(location)
        if raw != authoritative:
            raise VerificationError("bundled executable source differs from Git")
        return raw

    def _read_local(self, source: dict[str, Any]) -> bytes:
        """Read one bundled host payload by its stable logical identity."""
        try:
            path = self.entries_by_source[_source_key(source)]
        except KeyError as exc:
            raise RunExportError("bundle omits a required payload") from exc
        return (self.root / path).read_bytes()

    def read_viper_source(self, reference: ConfigTypeRef) -> bytes:
        """Read one bundled VIPER config source file."""
        return self._read_local(_host_source(reference))

    def read_plan_source(self, location: GitFileRef) -> bytes:
        """Read one bundled workspace source dependency from a frozen plan."""
        return self(location)

    def read_external_executable(
        self,
        spec: ExternalExecutableSpec,
        path: Path,
    ) -> bytes:
        """Read one bundled executable selected by a resolved retrieval."""
        return self.read_external_executable_spec(spec)

    def read_external_executable_spec(self, spec: ExternalExecutableSpec) -> bytes:
        """Read one bundled executable selected by a planned retrieval."""
        return self._read_local(_host_source(spec))

    def list_snapshot_files(
        self,
        snapshot: StageResultSnapshotRef,
    ) -> tuple[RelPath, ...]:
        """Return the complete retained membership of one snapshot."""
        key = _source_key(snapshot.model_dump(mode="json"))
        try:
            members = self.snapshots[key]
        except KeyError as exc:
            raise RunExportError("bundle has no snapshot membership") from exc
        paths = []
        for member in members:
            entry = self.entries[member]
            try:
                location = _STORAGE_ADAPTER.validate_python(entry.source)
            except (TypeError, ValueError) as error:
                raise RunExportError(
                    "snapshot member has no storage binding"
                ) from error
            if location != snapshot_location(snapshot, location.path):
                raise RunExportError("snapshot member belongs to another snapshot")
            paths.append(location.path)
        return tuple(paths)

    def observe_snapshot(
        self,
        snapshot: StageResultSnapshotRef,
        reference: SnapshotFileRef,
    ) -> None:
        """Require each referenced file to belong to its declared snapshot."""
        if reference.path not in self.list_snapshot_files(snapshot):
            raise RunExportError("referenced file is absent from its snapshot")

    @contextmanager
    def metric_records(self, refs: tuple[o.ArtifactRef, ...]) -> Iterator[o.Records]:
        """Resolve stage receipts exclusively from the manifest-bound record set."""
        source = {"kind": "metric_evidence", "results": [ref.digest for ref in refs]}
        raw = self._read_local(source)
        entry = self.entries[self.entries_by_source[_source_key(source)]]
        if hashlib.sha256(raw).hexdigest() != entry.sha256:
            raise RunExportError("bundle metric evidence changed")
        # Shared ownership across streams disallows worker and assignment
        # collisions. Require every stream to carry its own full closure.
        with (
            nullcontext(self.metric_db)
            if self.metric_db is not None
            else closing(sqlite3.connect(":memory:"))
        ) as db:
            db.execute("PRAGMA query_only = OFF")
            records = _metric_snapshot(db, raw)
            if _metric_evidence(records, refs) != raw:
                raise RunExportError("different metric evidence or publication order")
            yield records
            self.unused_metrics.discard(entry.path)


def _metric_evidence(records: o.Records, refs: tuple[o.ArtifactRef, ...]) -> bytes:
    """Serialize only the stage's ordered calls and their audits, dependencies first."""
    documents: dict[bytes, None] = {}

    def include(record: ProtocolModel) -> None:
        documents[o._encode(record)] = None

    def outcome(ref: o.ArtifactRef, subject: o.ArtifactRef | None = None) -> None:
        result = (
            records.read(ref, o.MetricResult)
            if subject is None
            else records.read(ref, o.VerificationResult)
        )
        owner = o.ArtifactRef(digest=result.producer.digest)
        execution = records.read(owner, o.Execution)
        assignment = records.read(execution.assignment, o.Assignment)
        if (
            len(assignment.calls) != 1
            or result.producer != owner.select(0)
            or records.lookup("assignment", assignment.scope) != execution.assignment
            or records.lookup("execution", execution.assignment.digest) != owner
            or records.lookup("result", execution.assignment.digest) != ref
            or any(
                records.lookup("worker", worker) != owner for worker in execution.starts
            )
        ):
            raise o.PublicationError("invalid stage metric ownership")
        call = assignment.calls[0]
        include(records.read(call.definition, o.Definition))
        arguments = call.arguments
        if subject is not None:
            if not arguments or arguments[0] != ("subject", subject):
                raise o.PublicationError("metric audit belongs to another result")
            arguments = arguments[1:]
        for _, data in arguments:
            include(records.read(data, o.Data))
        include(assignment)
        include(execution)
        include(result)

    for ref in refs:
        outcome(ref)
        for check in records.checks(ref):
            outcome(check, ref)
    return b"\n".join(documents)


def _metric_snapshot(db: sqlite3.Connection, raw: bytes) -> o.Records:
    """Rebuild trusted bindings through the same publication checks as a live run."""
    records = o.Records(db, initialize=True)
    for document in raw.split(b"\n"):
        record = o._decode(document)
        if isinstance(record, o.Data | o.Definition):
            records.publish(record)
        elif isinstance(record, o.Assignment):
            records.issue(record)
        elif isinstance(record, o.Execution):
            records.start(record)
        elif isinstance(record, o.MetricResult):
            records.complete(record)
        elif isinstance(record, o.VerificationResult):
            check = records.complete(record)
            call = records.read(record.producer, o.Application)
            # The primary verdict binds the original authorization. Later checks
            # are additional observations and never replace the primary receipt.
            (_, subject), _, (_, proof) = call.arguments
            if not records.checks(subject):
                records.attach("authorization", subject, records.read(proof, o.Data))
            records.link_check(subject, check)
        else:
            raise o.PublicationError("unexpected record in metric evidence")
    db.execute("PRAGMA query_only = ON")
    return records


def _entry(
    path: RelPath,
    source: dict[str, Any],
    raw: bytes,
) -> RunBundleEntry:
    """Record a bundled file's path, origin, size, and SHA-256 hash."""
    return RunBundleEntry(
        path=path,
        bytes=len(raw),
        sha256=hashlib.sha256(raw).hexdigest(),
        source=source,
    )


def _manifest_bytes(manifest: RunBundleManifest) -> bytes:
    """Serialize one bundle manifest deterministically."""
    return _canonical_json(manifest.model_dump(mode="json"))


def _source_repository(
    resolved_run: RunResult,
    *,
    repository_root: Path,
    store: ArtifactStore,
) -> str:
    """Read the run's source identity from its frozen plan."""
    if isinstance(resolved_run.spec.stored_at, GitFileRef):
        return str(resolved_run.spec.stored_at.repository)
    bootstrap = RunFetcher(
        repository_root,
        store,
        "",
    )
    try:
        raw = bootstrap.read(resolved_run.spec)
        run = RunPlan.model_validate(parse_yaml_bytes(raw))
    except (yaml.YAMLError, ValueError, TypeError) as exc:
        raise RunExportError("run specification is invalid") from exc
    return str(run.source.repository)


def export_run(
    resolved_run_path: Path,
    output: Path,
    *,
    root: Path | None = None,
    trusted_source_repositories: frozenset[str] | None = None,
) -> RunExportResult:
    """Export a resolved run with its checked measurements and dependencies.

    The manifest locates the stored run. By default the caller's active workspace
    or explicit root supplies the trusted Git history. A supplied trust set
    replaces that default and permits approved Git retrieval.
    """
    checkout = root
    if root is None:
        root, terminal_path = resolve_execution_path(
            resolved_run_path, require_git=False
        )
    else:
        root = root.resolve()
        terminal_path = (root / resolved_run_path).resolve()
    destination = output.resolve()
    if not terminal_path.is_relative_to(root):
        raise RunExportError("resolved run path is outside the workspace root")
    if destination.exists() or destination.is_symlink():
        raise RunExportError("bundle output already exists")
    terminal_raw = terminal_path.read_bytes()
    try:
        resolved_run = RunResult.model_validate(parse_yaml_bytes(terminal_raw))
    except (yaml.YAMLError, ValueError, TypeError) as exc:
        raise RunExportError("terminal run document is invalid") from exc
    # The submitted run can locate evidence but cannot nominate its own trust root.
    local_source = None
    if trusted_source_repositories is None:
        try:
            local_source = resolve_root(checkout)
            trusted_source_repositories = frozenset(
                {str(read_source(local_source).repository)}
            )
        except (OSError, ValueError) as exc:
            raise RunExportError(
                "export requires a local Git workspace or explicit source trust"
            ) from exc
    store = ArtifactStore(root)
    source_repository = _source_repository(
        resolved_run,
        repository_root=root,
        store=store,
    )
    delegate = RunFetcher(
        root,
        store,
        source_repository,
    )
    recording = _RecordingFetcher(delegate, local_source=local_source)
    verify_run_result(
        resolved_run,
        policy=VerificationPolicy(
            trusted_source_repositories=trusted_source_repositories
        ),
        fetcher=recording,
    )
    payloads = recording.payloads
    entries = [_entry("root/resolved.yaml", {"kind": "root_run"}, terminal_raw)]
    objects: dict[RelPath, bytes] = {"root/resolved.yaml": terminal_raw}
    for key, (source, raw) in sorted(payloads.items()):
        path: RelPath = f"objects/{key[:2]}/{key}"
        entries.append(_entry(path, source, raw))
        objects[path] = raw
    snapshots = tuple(
        RunBundleSnapshot(
            source_sha256=key,
            members=tuple(f"objects/{item[:2]}/{item}" for _, item in members),
        )
        for key, members in sorted(recording.snapshots.items())
    )
    manifest = RunBundleManifest(
        root_run="root/resolved.yaml",
        entries=tuple(sorted(entries, key=lambda item: item.path)),
        snapshots=snapshots,
    )
    manifest_raw = _manifest_bytes(manifest)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(
        tempfile.mkdtemp(prefix=f".{destination.name}.", dir=destination.parent)
    )
    try:
        for path, raw in sorted(objects.items()):
            target = temporary / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
        (temporary / "manifest.json").write_bytes(manifest_raw)
        os.replace(temporary, destination)
    except BaseException:
        shutil.rmtree(temporary, ignore_errors=True)
        raise
    return RunExportResult(
        bundle_path=destination,
        manifest_sha256=hashlib.sha256(manifest_raw).hexdigest(),
        file_count=len(entries),
        total_bytes=sum(item.bytes for item in entries),
    )


def _load_manifest(path: Path) -> tuple[RunBundleManifest, bytes]:
    """Load a duplicate-key-safe JSON bundle manifest."""
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise RunExportError("bundle manifest is unavailable") from exc

    try:
        value = json.loads(raw, object_pairs_hook=unique_json_object)
        return RunBundleManifest.model_validate(value), raw
    except (json.JSONDecodeError, ValidationError, ValueError) as exc:
        raise RunExportError("bundle manifest is invalid") from exc


def verify_run_bundle(
    bundle_path: Path,
    *,
    trusted_source_repositories: frozenset[str] | None = None,
    expected_manifest_sha256: SHA256 | None = None,
    root: Path | None = None,
) -> RunExportResult:
    """Verify evidence and compare executable source with the trusted Git history.

    By default the active workspace or explicit root must contain the pinned
    source in its own Git history. Supply a trust set to permit approved remote
    Git retrieval. An explicit empty set approves no executable source.

    Pass the original export's manifest digest to authenticate the complete set
    and order of audit records, including later replays.
    """
    bundle = bundle_path.resolve()
    if not bundle.is_dir() or bundle_path.is_symlink():
        raise RunExportError("bundle path is not a regular directory")
    manifest, manifest_raw = _load_manifest(bundle / "manifest.json")
    manifest_sha256 = hashlib.sha256(manifest_raw).hexdigest()
    if (
        expected_manifest_sha256 is not None
        and manifest_sha256 != expected_manifest_sha256
    ):
        raise RunExportError("bundle manifest SHA-256 differs")
    expected = {
        PurePosixPath("manifest.json"),
        *(PurePosixPath(e.path) for e in manifest.entries),
    }
    observed: set[PurePosixPath] = set()
    for path in bundle.rglob("*"):
        if path.is_symlink():
            raise RunExportError("bundle contains a symlink")
        if path.is_file():
            observed.add(PurePosixPath(path.relative_to(bundle).as_posix()))
    if observed != expected:
        raise RunExportError("bundle files differ from the manifest")
    for entry in manifest.entries:
        raw = (bundle / entry.path).read_bytes()
        if len(raw) != entry.bytes:
            raise RunExportError(f"bundle byte count differs: {entry.path}")
        if hashlib.sha256(raw).hexdigest() != entry.sha256:
            raise RunExportError(f"bundle SHA-256 differs: {entry.path}")
    try:
        resolved_run = RunResult.model_validate(
            parse_yaml_bytes((bundle / manifest.root_run).read_bytes())
        )
        local_only = trusted_source_repositories is None
        if trusted_source_repositories is None:
            root = resolve_root(root)
            trusted_source_repositories = frozenset({str(read_source(root).repository)})
        elif root is None:
            try:
                root = resolve_root()
            except RootError:
                # An explicitly trusted remote may have no local checkout.
                root = None
        fetcher = _BundleFetcher(bundle, manifest, root, local_only=local_only)
        with closing(sqlite3.connect(":memory:")) as db:
            fetcher.metric_db = db
            verify_run_result(
                resolved_run,
                policy=VerificationPolicy(
                    trusted_source_repositories=trusted_source_repositories
                ),
                fetcher=fetcher,
            )
            if fetcher.unused_metrics:
                raise RunExportError("unreferenced metric evidence")
    except (
        RunExportError,
        VerificationError,
        yaml.YAMLError,
        ValueError,
        TypeError,
    ) as exc:
        raise RunExportError("bundle evidence graph is invalid") from exc
    return RunExportResult(
        bundle_path=bundle,
        manifest_sha256=manifest_sha256,
        file_count=len(manifest.entries),
        total_bytes=sum(item.bytes for item in manifest.entries),
    )
