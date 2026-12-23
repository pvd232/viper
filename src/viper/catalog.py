"""Build and query the local provenance catalog."""

from __future__ import annotations

import hashlib
import json
import math
import sqlite3
from collections.abc import Generator, Iterable, Iterator, Sequence
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Generic, Literal, TypeVar

from pydantic import (
    AwareDatetime,
    BaseModel,
    Field,
    FiniteFloat,
    TypeAdapter,
)

from . import ontology as o
from ._discovery import terminal_records, terminal_type
from ._measurement import citations, display, observations
from ._metric_call import Observation, PortableObservation, SpecificationObservation
from ._offload import terminals
from ._projections import CATALOG
from ._schema import (
    SHA256,
    ArtifactName,
    BenchmarkId,
    GitCommit,
    ProtocolModel,
    RelPath,
)
from ._source import RunFetcher
from ._tags import Tag, matching_ids
from ._verification.paths import run_root
from ._verification.storage import RecordResolver, read_resolved_file
from .artifact_values import artifact_members
from .benchmark import BenchmarkMetricResult, BenchmarkResult
from .evidence import (
    StorageFetcher,
    VerificationError,
    VerificationPolicy,
    VerifiedBenchmarkResult,
    VerifiedRunResult,
    _normalized_stage,
    catalog_reuse_candidates,
)
from .ids import ExperimentId, MetricId, ReplicateId, RunId, StageId, VariantId
from .inspection import RunLineage, lineage
from .knowledge import (
    AssertionQuery,
    CatalogKnowledgeRecord,
    DiagnosticQuery,
    DiagnosticSignature,
    JournalAssertion,
    KnowledgeManifest,
    KnowledgeRecordEnvelope,
    KnowledgeVector,
    SimilarityMatch,
    SimilarityQuery,
)
from .metrics import recorded_id, stage_recording
from .references import (
    BenchmarkFile,
    ResolvedFileRef,
    RunFile,
    SnapshotFileRef,
    StageResultSnapshotRef,
    is_local_file,
    mismatch,
)
from .repository import RootError, read_source, resolve_path
from .reuse import (
    StageReuseCandidate,
    StageReuseKey,
    reuse_digest,
    stage_reuse_key_sha256,
)
from .roles import DataRole
from .runs import RunAttempt
from .serialization import document_digest, parse_yaml_bytes, serialize_document
from .stages import ComputationApplication, DownloadApplication
from .storage import ArtifactStore, local_artifact_store, snapshot_file, storage_root
from .verification import VerificationSession

CatalogRunStatus = Literal["succeeded", "failed", "cancelled"]

CatalogBenchmarkStatus = Literal["verified", "passed", "failed"]

MeasurementOrigin = Literal["executed", "reused"]


class CatalogRun(ProtocolModel):
    """Return one verified run with its immutable terminal reference."""

    run: RunFile
    run_id: RunId
    experiment_id: ExperimentId
    variant_id: VariantId
    replicate_id: ReplicateId
    status: CatalogRunStatus
    source_commit: GitCommit
    env_sha256: SHA256
    reproducibility_sha256: SHA256
    benchmark_id: BenchmarkId | None
    verification: Literal["verified"] = "verified"
    completed_at: AwareDatetime


class CatalogFile(ProtocolModel):
    """Identify one file inside a verified stage snapshot."""

    snapshot: StageResultSnapshotRef
    file: SnapshotFileRef


class CatalogArtifact(ProtocolModel):
    """Select one verified output with artifact(row) or inspect its recorded files."""

    run: RunFile
    run_id: RunId
    stage_id: StageId
    artifact_name: ArtifactName
    kind: Literal["file", "bundle"]
    data_role: DataRole
    files: tuple[CatalogFile, ...] = Field(min_length=1)
    citation: o.ArtifactRef


class CatalogMeasurement(ProtocolModel):
    """Identify a scalar or named measurement by its citation and source file."""

    run: RunFile
    measurement: ResolvedFileRef
    citation: o.ArtifactRef
    run_id: RunId
    attempt_id: int = Field(strict=True, ge=1)
    stage_id: StageId
    metric_id: MetricId
    value: FiniteFloat | dict[str, FiniteFloat]
    position: int | None = Field(default=None, ge=0, strict=True)
    epoch: int | None = Field(default=None, ge=0)
    step: int | None = Field(default=None, ge=0)
    origin: MeasurementOrigin
    measured_at: AwareDatetime
    observation: Observation | None = Field(
        default=None, exclude_if=lambda v: v is None
    )

    def model_post_init(self, context: object) -> None:
        """Check scalar or named values against the certified result."""
        if isinstance(self.observation, PortableObservation | SpecificationObservation):
            if isinstance(self.value, dict):
                if tuple((name, x.hex()) for name, x in self.value.items()) != tuple(
                    (k, float(q).hex()) for k, q in self.observation.exact
                ):
                    raise ValueError("changed named metric values")
            else:
                self.observation.check_scalar(self.value)


class CatalogBenchmark(ProtocolModel):
    """Return one independently verified benchmark result."""

    result: BenchmarkFile
    run: RunFile
    benchmark_id: BenchmarkId
    status: CatalogBenchmarkStatus
    metrics: tuple[BenchmarkMetricResult, ...] = Field(min_length=1)


class CatalogResult(ProtocolModel):
    """Derived run summary joined from existing verified catalog rows."""

    run: CatalogRun
    outputs: tuple[CatalogArtifact, ...]
    latest_measurements: tuple[CatalogMeasurement, ...]
    measurement_count: int = Field(ge=0)
    benchmarks: tuple[CatalogBenchmark, ...]


class _RunQueryContext(ProtocolModel):
    """Shared workspace run selectors and pagination."""

    tags: tuple[Tag, ...] = Field(default=(), exclude_if=lambda value: not value)
    experiment_id: ExperimentId | None = None
    variant_ids: tuple[VariantId, ...] = ()
    run_ids: tuple[RunId, ...] = Field(default=(), exclude_if=lambda value: not value)
    completed_before: AwareDatetime | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    completed_after: AwareDatetime | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    newest_first: bool = Field(default=False, exclude_if=lambda value: not value)
    run_path: RelPath | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    limit: int = Field(default=50, ge=1, le=500)
    cursor: str | None = None


class RunQuery(_RunQueryContext):
    """Filter verified runs by exact recorded identities."""

    replicate_ids: tuple[ReplicateId, ...] = ()
    statuses: tuple[CatalogRunStatus, ...] = ()
    source_commit: GitCommit | None = None
    env_sha256: SHA256 | None = None
    reproducibility_sha256: SHA256 | None = None
    benchmark_id: BenchmarkId | None = None
    input_sha256: SHA256 | None = None
    artifact_sha256: SHA256 | None = None


class ArtifactQuery(_RunQueryContext):
    """Filter verified artifacts by run, stage, role, or file identity."""

    stage_ids: tuple[StageId, ...] = ()
    artifact_names: tuple[ArtifactName, ...] = ()
    data_roles: tuple[DataRole, ...] = ()
    sha256: SHA256 | None = None
    path: RelPath | None = Field(default=None, exclude_if=lambda value: value is None)
    kind: Literal["file", "bundle"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    source_commit: GitCommit | None = None


class MeasurementQuery(_RunQueryContext):
    """Filter verified measurements by run, stage, metric or origin.

    Setting minimum or maximum restricts the results to scalar measurements.
    Both bounds are inclusive.
    """

    # Existing measurement cursors include this field even when it is empty.
    run_ids: tuple[RunId, ...] = ()
    stage_ids: tuple[StageId, ...] = ()
    metric_ids: tuple[MetricId, ...] = ()
    input_sha256: SHA256 | None = None
    env_sha256: SHA256 | None = None
    minimum: float | None = Field(default=None, allow_inf_nan=False)
    maximum: float | None = Field(default=None, allow_inf_nan=False)
    origins: tuple[MeasurementOrigin, ...] = ()


class BenchmarkQuery(_RunQueryContext):
    """Filter verified benchmark results by run and evaluated evidence."""

    benchmark_ids: tuple[BenchmarkId, ...] = ()
    statuses: tuple[CatalogBenchmarkStatus, ...] = ()
    metric_ids: tuple[MetricId, ...] = ()
    source_commit: GitCommit | None = None
    env_sha256: SHA256 | None = None
    input_sha256: SHA256 | None = None
    artifact_sha256: SHA256 | None = None


ItemT = TypeVar("ItemT", bound=BaseModel)
PageT = TypeVar("PageT", bound=BaseModel)


class CatalogPage(ProtocolModel, Generic[ItemT]):
    """Return one deterministic page from an exact catalog query."""

    items: tuple[ItemT, ...]
    next_cursor: str | None = None


class CatalogRefreshResult(ProtocolModel):
    """Report the sources accepted or rejected by a catalog update."""

    database: Path
    sha256: SHA256 = Field(
        description="Observed database bytes; concurrent writes can change the hash."
    )
    accepted: int = Field(ge=0)
    rejected: int = Field(ge=0)


class CatalogScanResult(CatalogRefreshResult):
    """Expose local terminal coverage independently of indexing success."""

    journal_references: int = Field(ge=0)
    already_indexed: int = Field(ge=0)
    terminal_files: int = Field(ge=0)
    unregistered: tuple[RelPath, ...]
    unjournaled: tuple[RelPath, ...]


@dataclass(frozen=True)
class CatalogRunSource:
    """Pair one immutable terminal reference with its verified contents."""

    reference: RunFile
    verified: VerifiedRunResult
    reuse_candidates: tuple[StageReuseCandidate, ...] = ()

    @classmethod
    def from_verified(
        cls, reference: RunFile, verified: VerifiedRunResult
    ) -> CatalogRunSource:
        """Collect reuse candidates from independently verified run evidence."""
        return cls(reference, verified, catalog_reuse_candidates(reference, verified))


_CATALOG_VERSION = 3
_SCHEMA = f"PRAGMA user_version = {_CATALOG_VERSION};" + ";".join(CATALOG)


def _source_error(
    reference: ResolvedFileRef, result: BaseModel, label: str
) -> str | None:
    """Explain a mismatch with the canonical terminal document bytes."""
    difference = mismatch(serialize_document(result), reference.bytes, reference.sha256)
    if difference is None:
        return None
    field = "digest" if difference[0] == "SHA-256" else difference[0]
    return f"{label} {field} differs from its immutable reference"


def _digests(value: object) -> tuple[str, ...]:
    """Collect SHA-256 fields from one resolved input tree."""
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    if isinstance(value, dict):
        found = [
            item
            for key, item in value.items()
            if key == "sha256" and isinstance(item, str)
        ]
        for item in value.values():
            found.extend(_digests(item))
        return tuple(found)
    if isinstance(value, (list, tuple)):
        return tuple(digest for item in value for digest in _digests(item))
    return ()


def _successful_attempt(verified: VerifiedRunResult) -> RunAttempt | None:
    """Return the attempt selected by the terminal run."""
    selected = verified.result.successful_attempt_id
    return next(
        (attempt for attempt in verified.attempts if attempt.attempt_id == selected),
        None,
    )


def _run_row(source: CatalogRunSource) -> CatalogRun:
    """Build one searchable run row from verified evidence."""
    run = source.verified.plan.run
    return CatalogRun(
        run=source.reference,
        **run.model_dump(include=set(CatalogRun.model_fields)),
        status=source.verified.result.status,
        source_commit=run.source.commit,
        env_sha256=document_digest(run.env),
        reproducibility_sha256=document_digest(run.reproducibility),
        completed_at=source.verified.result.completed_at,
    )


def _stage_owner(
    records: o.Records,
    verified: VerifiedRunResult,
    attempt: RunAttempt,
    stage_id: StageId,
) -> o.ArtifactRef:
    """Project one verified source occurrence, independent of snapshot packing."""
    stage = verified.plan.stages[stage_id]
    reuse = verified.reuse.get(stage_id)
    run_id = verified.plan.run.run_id
    attempt_id = attempt.attempt_id
    if reuse is not None:
        # Native verification checks this canonical relative path against the
        # original attempt. Storage provider, workspace and commit are immaterial.
        path = Path(reuse.source_attempt.stored_at.path)
        run_id = path.parts[-4]
        attempt_id = int(path.parts[-2])
        implementation = reuse.key.stage_sha256
    elif isinstance(stage, ComputationApplication):
        implementation = reuse_digest(_normalized_stage(stage))
    else:
        implementation = document_digest(stage)
    outputs = verified.resolved_stages[stage_id].artifacts
    names = tuple(sorted(outputs))
    definition = records.publish(
        o.Definition(
            purpose="stage", implementation=implementation, inputs=(), outputs=names
        )
    )
    request = records.issue(
        o.Assignment(
            scope=f"stage/{run_id}/{attempt_id}/{stage_id}",
            calls=(o.Application(definition=definition, arguments=()),),
        )
    )
    fields = []
    for name in names:
        artifact = outputs[name]
        members = sorted(
            (relative, file.bytes, file.sha256)
            for relative, file in artifact_members(artifact).items()
        )
        data = o.Data(
            format=f"viper/{artifact.kind}/1",
            content=json.dumps(members, separators=(",", ":")).encode(),
        )
        fields.append((name, records.publish(data)))
    return records._archive(
        o.ReferenceResult(producer=request.select(0), fields=tuple(fields))
    )


def _artifact_rows(
    source: CatalogRunSource, records: o.Records
) -> tuple[CatalogArtifact, ...]:
    """Build artifact rows from the successful verified stage snapshots."""
    attempt = _successful_attempt(source.verified)
    if attempt is None:
        return ()
    snapshots = {stage.stage_id: stage.snapshot for stage in attempt.resolved_stages}
    rows: list[CatalogArtifact] = []
    for stage_id, resolved in sorted(source.verified.resolved_stages.items()):
        snapshot = snapshots[stage_id]
        owner = _stage_owner(records, source.verified, attempt, stage_id)
        for name, artifact in sorted(resolved.artifacts.items()):
            declared = source.verified.plan.stages[stage_id].outputs[name]
            files = tuple(
                CatalogFile(snapshot=snapshot, file=file)
                for file in artifact_members(artifact).values()
            )
            rows.append(
                CatalogArtifact(
                    run=source.reference,
                    run_id=source.verified.plan.run.run_id,
                    stage_id=stage_id,
                    artifact_name=name,
                    kind=artifact.kind,
                    data_role=declared.data_role,
                    files=files,
                    citation=owner.select(name),
                )
            )
    return tuple(rows)


def _measurement_rows(
    source: CatalogRunSource, owners: o.Records, root: Path | None = None
) -> Iterator[CatalogMeasurement]:
    """Number verified JSONL records in file order before querying the catalog."""
    verified = source.verified
    for measurement, reference, citation in observations(
        verified.measurements,
        verified.measurement_references,
        verified.plan.experiment.metrics,
        owners,
        root=root,
    ):
        entry = stage_recording(measurement)
        yield CatalogMeasurement(
            position=entry.position if entry else None,
            run=source.reference,
            measurement=reference,
            citation=citation,
            origin="executed",
            **display(measurement),
        )


def _query_key(query: BaseModel) -> str:
    """Bind a cursor to the query kind and filters, independent of page size."""
    filters = query.model_copy(update={"cursor": None, "limit": 1})
    return f"{type(query).__name__}.{document_digest(filters)}"


def _cursor_offset(query: BaseModel) -> int:
    """Decode a nonnegative offset bound to the current query."""
    cursor = getattr(query, "cursor")
    if cursor is None:
        return 0
    key, _, cursor = cursor.rpartition(":")
    if not cursor.isascii() or not cursor.isdecimal():
        raise ValueError("catalog cursor offset is invalid")
    if key != _query_key(query):
        raise ValueError("catalog cursor belongs to another query")
    return int(cursor)


def _validate_reuse_candidate(
    source: CatalogRunSource,
    candidate: StageReuseCandidate,
) -> None:
    """Keep every indexed candidate inside its verified successful attempt."""
    if candidate.source_run != source.reference:
        raise ValueError("reuse candidate belongs to another run")
    successful_id = source.verified.result.successful_attempt_id
    attempt = next(
        (
            item
            for item, reference in zip(
                source.verified.attempts, source.verified.result.attempts, strict=True
            )
            if item.attempt_id == candidate.attempt_id
            and reference == candidate.source_attempt
        ),
        None,
    )
    if attempt is None:
        raise ValueError(
            "reuse candidate attempt is absent or differs from its reference"
        )
    if attempt.attempt_id != successful_id:
        raise ValueError("reuse candidate does not use the successful attempt")
    if candidate.source_stage not in attempt.resolved_stages:
        raise ValueError("reuse candidate stage is absent from its attempt")


def catalog_database_path(root: Path) -> Path:
    """Select the workspace catalog through the existing path confinement check."""
    return resolve_path(root, ".viper/catalog.sqlite3", operation="write")


def _check_catalog_files(path: Path) -> None:
    """Require confined rollback-mode catalog files before opening SQLite."""
    root = path.parent.parent
    if path != catalog_database_path(root):
        raise ValueError("catalog path differs from its workspace")
    for suffix in ("-journal", "-wal", "-shm"):
        sidecar = resolve_path(
            root, f".viper/catalog.sqlite3{suffix}", operation="write"
        )
        if sidecar.exists() and (suffix != "-journal" or not sidecar.is_file()):
            raise sqlite3.DatabaseError("catalog requires rollback journal mode")
    if path.is_file():
        with path.open("rb") as stream:
            header = stream.read(20)
        if 2 in header[18:20]:
            raise sqlite3.DatabaseError("catalog requires rollback journal mode")


class _InvalidCatalog(sqlite3.DatabaseError):
    """Identify a derived index that requires replacement during full rebuild."""


def connect_catalog_reader(path: Path, *, recover: bool = False) -> sqlite3.Connection:
    """Read a supported catalog, allowing SQLite recovery during explicit rebuild."""
    _check_catalog_files(path)
    if not path.is_file():
        raise FileNotFoundError("catalog is missing; populate it with catalog_rebuild")
    mode = "rw" if recover else "ro"
    connection = sqlite3.connect(path.as_uri() + f"?mode={mode}", uri=True)
    try:
        connection.execute("BEGIN")
        if connection.execute("PRAGMA user_version").fetchone()[0] != _CATALOG_VERSION:
            raise _InvalidCatalog("catalog schema version is unsupported")
        if recover and connection.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise _InvalidCatalog("catalog integrity check failed")
    except BaseException:
        connection.close()
        raise
    return connection


@contextmanager
def _catalog_writer(path: Path) -> Generator[sqlite3.Connection]:
    """Commit one catalog update using SQLite's transaction and writer lock."""
    _check_catalog_files(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=5.0)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if (
            version == 0
            and not connection.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
        ):
            for statement in _SCHEMA.split(";"):
                if statement.strip():
                    connection.execute(statement)
        elif version != _CATALOG_VERSION:
            raise ValueError("catalog schema version is unsupported")
        o.Records(connection, initialize=True)
        yield connection


def _record_source(
    connection: sqlite3.Connection,
    reference: RunFile | BenchmarkFile,
    error: str | None,
    *,
    incremental: bool,
) -> str | None:
    """Record rebuild rejection or replace an exact source within registration."""
    key = document_digest(reference)
    if incremental:
        if error is not None:
            raise ValueError(error)
        tables = (
            (
                "runs",
                "inputs",
                "artifacts",
                "files",
                "measurements",
                "stage_reuse_keys",
            )
            if isinstance(reference, RunFile)
            else ("benchmarks",)
        )
        for table in ("sources", *tables):
            connection.execute(f"DELETE FROM {table} WHERE source_key = ?", (key,))
    connection.execute(
        "INSERT INTO sources VALUES (?, ?, ?, ?)",
        (key, reference.model_dump_json(), error is None, error),
    )
    return key if error is None else None


def _has_run(connection: sqlite3.Connection, reference: RunFile) -> bool:
    """Check whether the exact candidate run is indexed in this transaction."""
    return (
        connection.execute(
            "SELECT 1 FROM runs JOIN sources USING (source_key)"
            " WHERE source_key = ? AND accepted = 1",
            (document_digest(reference),),
        ).fetchone()
        is not None
    )


def _write_run_source(
    connection: sqlite3.Connection,
    source: CatalogRunSource,
    *,
    preserve_reuse_sources: bool = False,
    root: Path | None = None,
) -> bool:
    """Index a verified run, its files, measurements, and reusable stages."""
    key = _record_source(
        connection,
        source.reference,
        _source_error(source.reference, source.verified.result, "terminal run"),
        incremental=preserve_reuse_sources,
    )
    if key is None:
        return False
    row = _run_row(source)
    run_lineage = lineage(source.verified)
    connection.execute(
        "INSERT INTO runs VALUES (?, ?, ?)",
        (key, row.model_dump_json(), run_lineage.model_dump_json()),
    )
    inputs = tuple(
        stage.inputs
        for stage_id in source.verified.resolved_stages
        if isinstance(
            stage := source.verified.plan.stages[stage_id],
            (DownloadApplication, ComputationApplication),
        )
    )
    for digest in sorted(set(_digests(inputs))):
        connection.execute("INSERT INTO inputs VALUES (?, ?)", (key, digest))
    records = o.Records(connection, initialize=True)
    for artifact in _artifact_rows(source, records):
        connection.execute(
            "INSERT INTO artifacts VALUES (?, ?)", (key, artifact.model_dump_json())
        )
        for item in artifact.files:
            connection.execute(
                "INSERT INTO files VALUES (?, ?, ?)",
                (key, artifact.artifact_name, item.file.sha256),
            )
    for measurement in _measurement_rows(source, records, root):
        connection.execute(
            "INSERT INTO measurements VALUES (?, ?)",
            (key, measurement.model_dump_json()),
        )
    for candidate in source.reuse_candidates:
        _validate_reuse_candidate(source, candidate)
        key_sha256 = stage_reuse_key_sha256(candidate.key)
        if preserve_reuse_sources and candidate.key.stage_id in source.verified.reuse:
            existing = connection.execute(
                "SELECT 1 FROM stage_reuse_keys WHERE key_sha256 = ? LIMIT 1",
                (key_sha256,),
            ).fetchone()
            if existing is not None:
                continue
        connection.execute(
            "INSERT INTO stage_reuse_keys VALUES (?, ?, ?, ?, ?, ?)",
            (
                key_sha256,
                key,
                candidate.completed_at.isoformat(),
                row.run_id,
                candidate.attempt_id,
                candidate.model_dump_json(),
            ),
        )
    return True


def _knowledge_bytes(
    reference: ResolvedFileRef, fetcher: StorageFetcher | None
) -> bytes:
    """Read exact knowledge bytes using the caller's scoped resolver when supplied."""
    if not is_local_file(reference.stored_at):
        raise ValueError("catalog knowledge rebuild currently requires local files")
    if fetcher is not None:
        return read_resolved_file(reference, fetcher=fetcher)
    return local_artifact_store(reference.stored_at).read(reference)


def _knowledge_chain(
    heads: tuple[ResolvedFileRef, ...],
    fetcher: StorageFetcher | None,
) -> tuple[CatalogKnowledgeRecord, ...]:
    """Walk manifest heads and return each immutable record once."""
    manifests: set[str] = set()
    records: dict[str, CatalogKnowledgeRecord] = {}

    def visit(manifest_ref: ResolvedFileRef, path: frozenset[str]) -> None:
        """Walk one chain while distinguishing cycles from shared history."""
        manifest_key = document_digest(manifest_ref)
        if manifest_key in path:
            raise ValueError("knowledge manifest chain contains a cycle")
        if manifest_key in manifests:
            return
        manifests.add(manifest_key)
        manifest = KnowledgeManifest.model_validate(
            parse_yaml_bytes(_knowledge_bytes(manifest_ref, fetcher))
        )
        record_key = document_digest(manifest.record)
        if record_key not in records:
            envelope = KnowledgeRecordEnvelope.model_validate(
                parse_yaml_bytes(_knowledge_bytes(manifest.record, fetcher))
            )
            records[record_key] = CatalogKnowledgeRecord(
                reference=manifest.record,
                record=envelope,
            )
        if manifest.previous is not None:
            visit(manifest.previous, path | {manifest_key})

    for head in heads:
        visit(head, frozenset())
    return tuple(records[key] for key in sorted(records))


def _write_benchmark_source(
    connection: sqlite3.Connection,
    reference: BenchmarkFile,
    verified: VerifiedBenchmarkResult,
    *,
    incremental: bool = False,
) -> bool:
    """Write a benchmark against its exact accepted candidate run."""
    error = _source_error(reference, verified.result, "benchmark")
    if error is None and not _has_run(connection, verified.result.run):
        error = "benchmark run is absent from the accepted catalog sources"
    key = _record_source(connection, reference, error, incremental=incremental)
    if key is None:
        return False
    result = verified.result
    benchmark_id = verified.run.plan.run.benchmark_id
    if benchmark_id is None:
        raise ValueError("verified benchmark run has no benchmark ID")
    records = o.Records(connection)
    specs = {m.metric_id: m for m in verified.run.plan.experiment.metrics}
    for row in verified.confirmation_measurements:
        spec = specs.get(recorded_id(row))
        if spec is not None and spec.dependencies:
            citations((row,), spec, records)
    benchmark = CatalogBenchmark(
        result=reference,
        benchmark_id=benchmark_id,
        **result.model_dump(include=set(CatalogBenchmark.model_fields)),
    )
    connection.execute(
        "INSERT INTO benchmarks VALUES (?, ?)",
        (key, benchmark.model_dump_json()),
    )
    return True


def _payloads(
    connection: sqlite3.Connection,
    table: Literal["runs", "artifacts", "measurements", "benchmarks"],
    model: type[ItemT],
    *,
    source_keys: set[str] | None = None,
) -> tuple[ItemT, ...]:
    """Decode a fixed table, optionally restricted to one page of run keys."""
    if source_keys is not None:
        if not source_keys:
            return ()
        placeholders = ",".join("?" for _ in source_keys)
        rows = connection.execute(
            f"SELECT payload_json FROM {table} WHERE source_key IN ({placeholders})",
            tuple(sorted(source_keys)),
        )
    else:
        rows = connection.execute(f"SELECT payload_json FROM {table}")
    return tuple(model.model_validate_json(row[0]) for row in rows)


def _run_digests(
    connection: sqlite3.Connection, table: Literal["inputs", "files"], digest: str
) -> set[str]:
    """Select exact run keys associated with one recorded digest."""
    return {
        row[0]
        for row in connection.execute(
            f"SELECT source_key FROM {table} WHERE sha256 = ?", (digest,)
        )
    }


def _matching_runs(
    connection: sqlite3.Connection,
    query: RunQuery | ArtifactQuery | MeasurementQuery | BenchmarkQuery,
    tagged_ids: set[RunId] | None,
) -> dict[str, CatalogRun]:
    """Apply shared exact run filters to one catalog snapshot."""
    source = None if isinstance(query, MeasurementQuery) else query.source_commit
    env = None if isinstance(query, ArtifactQuery) else query.env_sha256
    inputs = (
        _run_digests(connection, "inputs", query.input_sha256)
        if not isinstance(query, ArtifactQuery) and query.input_sha256 is not None
        else None
    )
    artifacts = (
        _run_digests(connection, "files", query.artifact_sha256)
        if isinstance(query, (RunQuery, BenchmarkQuery))
        and query.artifact_sha256 is not None
        else None
    )
    runs: dict[str, CatalogRun] = {}
    for item in _payloads(connection, "runs", CatalogRun):
        key = document_digest(item.run)
        if (
            (query.experiment_id is None or item.experiment_id == query.experiment_id)
            and (not query.variant_ids or item.variant_id in query.variant_ids)
            and (not query.run_ids or item.run_id in query.run_ids)
            and (tagged_ids is None or item.run_id in tagged_ids)
            and (
                query.completed_after is None
                or item.completed_at >= query.completed_after
            )
            and (
                query.completed_before is None
                or item.completed_at < query.completed_before
            )
            and (query.run_path is None or item.run.stored_at.path == query.run_path)
            and (source is None or item.source_commit == source)
            and (env is None or item.env_sha256 == env)
            and (inputs is None or key in inputs)
            and (artifacts is None or key in artifacts)
        ):
            runs[key] = item
    return runs


def _page(query: BaseModel, values: Sequence[BaseModel], model: type[PageT]) -> PageT:
    """Build one typed page from already ordered query results."""
    offset = _cursor_offset(query)
    limit = getattr(query, "limit")
    items = values[offset : offset + limit]
    next_offset = offset + len(items)
    cursor = f"{_query_key(query)}:{next_offset}" if next_offset < len(values) else None
    return model(items=items, next_cursor=cursor)


class Catalog:
    """rebuild and query one derived SQLite catalog."""

    def __init__(self, root: Path | None = None):
        """Bind the catalog to one workspace root."""
        self.root = storage_root(root)
        self.path = catalog_database_path(self.root)

    def resolve(self, citation: o.ArtifactRef) -> object:
        """Resolve a stage output or an observation from an admitted run."""
        with closing(connect_catalog_reader(self.path)) as connection:
            return o.Records(connection).resolve(citation)

    def rebuild(
        self,
        *,
        runs: tuple[CatalogRunSource, ...] = (),
        benchmarks: tuple[tuple[BenchmarkFile, VerifiedBenchmarkResult], ...] = (),
        knowledge: tuple[ResolvedFileRef, ...] = (),
        knowledge_fetcher: StorageFetcher | None = None,
    ) -> CatalogRefreshResult:
        """Rebuild the complete index, recreating a damaged or unsupported database."""
        if self.path.is_file():
            try:  # closing(...) guarantees the cnx is closed immediately afterward
                with closing(connect_catalog_reader(self.path, recover=True)):
                    pass
            except sqlite3.DatabaseError as error:
                if not isinstance(error, _InvalidCatalog) and (
                    error.sqlite_errorcode & 255
                ) not in {sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB}:
                    raise
                self.path.with_suffix(".sqlite3-journal").unlink(missing_ok=True)
                self.path.unlink()
        return self._rebuild(
            runs=runs,
            benchmarks=benchmarks,
            knowledge=knowledge,
            knowledge_fetcher=knowledge_fetcher,
        )

    def _index(
        self,
        references: Iterable[RunFile | BenchmarkFile],
        *,
        store: ArtifactStore,
        trusted_source_repositories: frozenset[str],
    ) -> CatalogRefreshResult:
        """Verify and index terminal references, retaining existing entries ."""
        try:
            repository = str(read_source(self.root).repository)
        except RootError:
            repository = ""
        trusted = trusted_source_repositories | (
            frozenset({repository}) if repository else frozenset()
        )
        known: set[str] = set()
        if self.path.is_file():
            with closing(connect_catalog_reader(self.path)) as connection:
                known = {
                    row[0]
                    for row in connection.execute(
                        "SELECT source_key FROM sources WHERE accepted = 1"
                    )
                }
        accepted = 0
        with RunFetcher(self.root, store, repository) as fetcher:
            records = RecordResolver(fetcher)
            session = VerificationSession(
                VerificationPolicy(trusted_source_repositories=trusted), records
            )
            for reference in references:
                key = document_digest(reference)
                if key in known:
                    continue
                if isinstance(reference, RunFile):
                    verified = session.verify_run_reference(reference)
                    if (
                        reference.stored_at.path
                        != f"{run_root(verified.plan.run)}/resolved.yaml"
                    ):
                        raise VerificationError("run result path differs from its plan")
                    self.index_run(CatalogRunSource.from_verified(reference, verified))
                else:
                    result = records.resolve(
                        reference,
                        BenchmarkResult.model_validate,
                        "benchmark result is invalid",
                    )
                    benchmark = session.verify_benchmark(result)
                    relative = run_root(benchmark.run.plan.run)
                    if (
                        reference.stored_at.path != f"{relative}/benchmark.result.yaml"
                        or result.run.stored_at.path != f"{relative}/resolved.yaml"
                    ):
                        raise VerificationError(
                            "benchmark result path differs from its plan"
                        )
                    self.index_benchmark(reference, benchmark)
                    candidate_key = document_digest(result.run)
                    if candidate_key not in known:
                        accepted += 1
                        known.add(candidate_key)
                known.add(key)
                accepted += 1
        if not self.path.exists():
            with _catalog_writer(self.path):
                pass
        with self.path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        return CatalogRefreshResult(
            database=self.path,
            sha256=digest,
            accepted=accepted,
            rejected=0,
        )

    def pull(
        self, *, trusted_source_repositories: frozenset[str] = frozenset()
    ) -> CatalogRefreshResult:
        """Verify new cloud results and add them to the local catalog ."""
        store = ArtifactStore(self.root)
        clients = store.discovery_clients()
        if not clients:
            raise ValueError("catalog pull requires a cloud workspace")
        return self._index(
            terminal_records(clients),
            store=store,
            trusted_source_repositories=trusted_source_repositories,
        )

    def index_run(self, source: CatalogRunSource) -> None:
        """Atomically index one verified run while retaining all other records.

        Registering the run again replaces only its own catalog entries.
        A conflicting transaction raises ``sqlite3.OperationalError`` after 5 s.
        Invalid references and unsupported schemas raise ``ValueError``.
        """
        with _catalog_writer(self.path) as connection:
            _write_run_source(
                connection, source, preserve_reuse_sources=True, root=self.root
            )

    def index_benchmark(
        self, reference: BenchmarkFile, verified: VerifiedBenchmarkResult
    ) -> None:
        """Index one verified benchmark while retaining the existing catalog."""
        with _catalog_writer(self.path) as connection:
            candidate = verified.result.run
            if not _has_run(connection, candidate):
                _write_run_source(
                    connection,
                    CatalogRunSource.from_verified(candidate, verified.run),
                    preserve_reuse_sources=True,
                    root=self.root,
                )
            _write_benchmark_source(connection, reference, verified, incremental=True)

    def refresh_knowledge(
        self,
        heads: tuple[ResolvedFileRef, ...] = (),
        *,
        knowledge_fetcher: StorageFetcher | None = None,
    ) -> CatalogRefreshResult:
        """Replace knowledge rows while preserving execution and reuse indexes."""
        return self._rebuild(
            runs=(),
            benchmarks=(),
            knowledge=heads,
            preserve_execution=True,
            knowledge_fetcher=knowledge_fetcher,
        )

    def _rebuild(
        self,
        *,
        runs: tuple[CatalogRunSource, ...],
        benchmarks: tuple[tuple[BenchmarkFile, VerifiedBenchmarkResult], ...],
        knowledge: tuple[ResolvedFileRef, ...],
        preserve_execution: bool = False,
        knowledge_fetcher: StorageFetcher | None = None,
    ) -> CatalogRefreshResult:
        """Replace selected projections and commit them together."""
        accepted = 0
        rejected = 0
        with _catalog_writer(self.path) as connection:
            tables = ("knowledge_records",)
            if not preserve_execution:
                tables += (
                    "bindings",
                    "records",
                    "sources",
                    "runs",
                    "inputs",
                    "artifacts",
                    "files",
                    "measurements",
                    "benchmarks",
                    "stage_reuse_keys",
                )
            for table in tables:
                connection.execute(f"DELETE FROM {table}")
            for source in runs:
                if _write_run_source(connection, source, root=self.root):
                    accepted += 1
                else:
                    rejected += 1
            for reference, verified in benchmarks:
                if _write_benchmark_source(connection, reference, verified):
                    accepted += 1
                else:
                    rejected += 1
            heads = list(knowledge)
            local_head = resolve_path(
                self.root, ".viper/knowledge/head.json", operation="write"
            )
            if local_head.is_file():
                heads.append(
                    TypeAdapter(ResolvedFileRef).validate_json(local_head.read_bytes())
                )
            for item in _knowledge_chain(tuple(heads), knowledge_fetcher):
                accepted += connection.execute(
                    "INSERT OR IGNORE INTO knowledge_records VALUES (?, ?, ?, ?)",
                    (
                        document_digest(item.reference),
                        item.reference.model_dump_json(),
                        item.record.record_kind,
                        item.model_dump_json(),
                    ),
                ).rowcount
        return CatalogRefreshResult(
            database=self.path,
            sha256=hashlib.sha256(self.path.read_bytes()).hexdigest(),
            accepted=accepted,
            rejected=rejected,
        )

    def runs(self, query: RunQuery = RunQuery()) -> CatalogPage[CatalogRun]:
        """Return verified runs matching every exact filter."""
        with closing(connect_catalog_reader(self.path)) as connection:
            return self._runs(connection, query)

    def _runs(
        self, connection: sqlite3.Connection, query: RunQuery
    ) -> CatalogPage[CatalogRun]:
        """Select and page run identities in the caller's reader."""
        return _page(
            query, self._select_runs(connection, query), CatalogPage[CatalogRun]
        )

    def _select_runs(
        self, connection: sqlite3.Connection, query: RunQuery
    ) -> list[CatalogRun]:
        """Select all matching runs once, using one catalog and tag snapshot."""
        runs = _matching_runs(connection, query, matching_ids(self.root, query.tags))
        return sorted(
            (
                item
                for item in runs.values()
                if (not query.replicate_ids or item.replicate_id in query.replicate_ids)
                and (not query.statuses or item.status in query.statuses)
                and (
                    query.reproducibility_sha256 is None
                    or item.reproducibility_sha256 == query.reproducibility_sha256
                )
                and (
                    query.benchmark_id is None
                    or item.benchmark_id == query.benchmark_id
                )
            ),
            key=lambda item: (
                item.completed_at,
                item.run_id,
                document_digest(item.run),
            ),
            reverse=query.newest_first,
        )

    def results(self, query: RunQuery = RunQuery()) -> CatalogPage[CatalogResult]:
        """Project each run's outputs, latest metric observations, and benchmarks."""
        with closing(connect_catalog_reader(self.path)) as connection:
            page = self._runs(connection, query)
            keys = {document_digest(run.run) for run in page.items}
            outputs: dict[str, list[CatalogArtifact]] = {key: [] for key in keys}
            latest: dict[str, dict[tuple[StageId, MetricId], CatalogMeasurement]] = {
                key: {} for key in keys
            }
            counts = dict.fromkeys(keys, 0)
            benchmarks: dict[str, list[CatalogBenchmark]] = {key: [] for key in keys}
            if keys:
                for row in _payloads(
                    connection, "artifacts", CatalogArtifact, source_keys=keys
                ):
                    if (key := document_digest(row.run)) in keys:
                        outputs[key].append(row)
                for row in _payloads(
                    connection, "measurements", CatalogMeasurement, source_keys=keys
                ):
                    if (key := document_digest(row.run)) not in keys:
                        continue
                    counts[key] += 1
                    metric_key = (row.stage_id, row.metric_id)
                    previous = latest[key].get(metric_key)
                    if previous is None or (
                        row.measured_at,
                        row.attempt_id,
                        row.position if row.position is not None else -1,
                        document_digest(row.measurement),
                    ) > (
                        previous.measured_at,
                        previous.attempt_id,
                        previous.position if previous.position is not None else -1,
                        document_digest(previous.measurement),
                    ):
                        latest[key][metric_key] = row
                for row in _payloads(connection, "benchmarks", CatalogBenchmark):
                    if (key := document_digest(row.run)) in keys:
                        benchmarks[key].append(row)
        items = []
        for run in page.items:
            key = document_digest(run.run)
            items.append(
                CatalogResult(
                    run=run,
                    outputs=tuple(
                        sorted(
                            outputs[key],
                            key=lambda row: (row.stage_id, row.artifact_name),
                        )
                    ),
                    latest_measurements=tuple(
                        row for _, row in sorted(latest[key].items())
                    ),
                    measurement_count=counts[key],
                    benchmarks=tuple(
                        sorted(
                            benchmarks[key], key=lambda row: document_digest(row.result)
                        )
                    ),
                )
            )
        return CatalogPage[CatalogResult](
            items=tuple(items), next_cursor=page.next_cursor
        )

    def artifacts(
        self, query: ArtifactQuery = ArtifactQuery()
    ) -> CatalogPage[CatalogArtifact]:
        """Return verified artifacts matching every exact filter."""
        with closing(connect_catalog_reader(self.path)) as connection:
            runs = _matching_runs(
                connection, query, matching_ids(self.root, query.tags)
            )
            rows = _payloads(connection, "artifacts", CatalogArtifact)
        values = sorted(
            (
                item
                for item in rows
                if document_digest(item.run) in runs
                and (not query.stage_ids or item.stage_id in query.stage_ids)
                and (
                    not query.artifact_names
                    or item.artifact_name in query.artifact_names
                )
                and (not query.data_roles or item.data_role in query.data_roles)
                and (query.kind is None or item.kind == query.kind)
                and (
                    query.path is None
                    or any(file.file.path == query.path for file in item.files)
                )
                and (
                    query.sha256 is None
                    or any(file.file.sha256 == query.sha256 for file in item.files)
                )
            ),
            key=lambda item: (
                *(
                    (runs[document_digest(item.run)].completed_at,)
                    if query.newest_first
                    else ()
                ),
                item.run_id,
                item.stage_id,
                item.artifact_name,
                document_digest(item.run),
            ),
            reverse=query.newest_first,
        )
        return _page(query, values, CatalogPage[CatalogArtifact])

    def measurements(
        self,
        query: MeasurementQuery = MeasurementQuery(),
    ) -> CatalogPage[CatalogMeasurement]:
        """Return verified measurements matching every exact filter."""
        with closing(connect_catalog_reader(self.path)) as connection:
            runs = _matching_runs(
                connection, query, matching_ids(self.root, query.tags)
            )
            rows = _payloads(connection, "measurements", CatalogMeasurement)
        values = sorted(
            (
                item
                for item in rows
                if document_digest(item.run) in runs
                and (not query.stage_ids or item.stage_id in query.stage_ids)
                and (not query.metric_ids or item.metric_id in query.metric_ids)
                and (
                    query.minimum is None
                    or isinstance(item.value, float)
                    and item.value >= query.minimum
                )
                and (
                    query.maximum is None
                    or isinstance(item.value, float)
                    and item.value <= query.maximum
                )
                and (not query.origins or item.origin in query.origins)
            ),
            key=lambda item: (
                *(
                    (runs[document_digest(item.run)].completed_at,)
                    if query.newest_first
                    else ()
                ),
                item.run_id,
                item.stage_id,
                item.metric_id,
                item.epoch is None,
                -1 if item.epoch is None else item.epoch,
                item.step is None,
                -1 if item.step is None else item.step,
                item.measured_at,
                document_digest(item.measurement),
                document_digest(item.run),
                item.position if item.position is not None else -1,
                item.citation.selector,
            ),
            reverse=query.newest_first,
        )
        return _page(query, values, CatalogPage[CatalogMeasurement])

    def benchmarks(
        self, query: BenchmarkQuery = BenchmarkQuery()
    ) -> CatalogPage[CatalogBenchmark]:
        """Return verified benchmark results matching every exact filter."""
        with closing(connect_catalog_reader(self.path)) as connection:
            runs = _matching_runs(
                connection, query, matching_ids(self.root, query.tags)
            )
            rows = _payloads(connection, "benchmarks", CatalogBenchmark)
        values = sorted(
            (
                item
                for item in rows
                if document_digest(item.run) in runs
                and (
                    not query.benchmark_ids or item.benchmark_id in query.benchmark_ids
                )
                and (not query.statuses or item.status in query.statuses)
                and (
                    not query.metric_ids
                    or any(
                        metric.metric_id in query.metric_ids for metric in item.metrics
                    )
                )
            ),
            key=lambda item: (
                *(
                    (runs[document_digest(item.run)].completed_at,)
                    if query.newest_first
                    else ()
                ),
                # pyrefly: ignore[unnecessary-type-conversion]
                str(item.benchmark_id),
                # pyrefly: ignore[unnecessary-type-conversion]
                str(runs[document_digest(item.run)].run_id),
                document_digest(item.result),
            ),
            reverse=query.newest_first,
        )
        return _page(query, values, CatalogPage[CatalogBenchmark])

    def lineage(self, run: RunFile) -> RunLineage:
        """Return the stored lineage graph for one immutable run reference."""
        key = document_digest(run)
        with closing(connect_catalog_reader(self.path)) as connection:
            row = connection.execute(
                "SELECT lineage_json FROM runs WHERE source_key = ?",
                (key,),
            ).fetchone()
        if row is None:
            raise KeyError("run is absent from the catalog")
        return RunLineage.model_validate_json(row[0])

    def reuse_candidate(self, key: StageReuseKey) -> StageReuseCandidate | None:
        """Return the newest verified candidate for one exact reuse key."""
        if not self.path.is_file():
            return None
        try:
            with closing(connect_catalog_reader(self.path)) as connection:
                row = connection.execute(
                    """
                    SELECT payload_json
                    FROM stage_reuse_keys
                    WHERE key_sha256 = ?
                    ORDER BY completed_at DESC, run_id DESC, attempt_id DESC
                    LIMIT 1
                    """,
                    (stage_reuse_key_sha256(key),),
                ).fetchone()
        except FileNotFoundError:
            return None
        if row is None:
            return None
        candidate = StageReuseCandidate.model_validate_json(row[0])
        if candidate.key != key:
            raise ValueError("catalog reuse-key digest collision")
        return candidate

    def _knowledge_records(self) -> tuple[CatalogKnowledgeRecord, ...]:
        """Load every typed knowledge row in stable reference order."""
        with closing(connect_catalog_reader(self.path)) as connection:
            rows = connection.execute(
                "SELECT payload_json FROM knowledge_records ORDER BY reference_key"
            ).fetchall()
        return tuple(CatalogKnowledgeRecord.model_validate_json(row[0]) for row in rows)

    def diagnostics(
        self, query: DiagnosticQuery = DiagnosticQuery()
    ) -> CatalogPage[CatalogKnowledgeRecord]:
        """Return diagnostic signatures matching exact run and metric fields."""
        values = tuple(
            item
            for item in self._knowledge_records()
            if isinstance(item.record.value, DiagnosticSignature)
            and (not query.runs or item.record.value.run in query.runs)
            and (not query.stage_ids or item.record.value.stage_id in query.stage_ids)
            and (
                not query.metric_ids
                or set(query.metric_ids) <= set(item.record.value.metric_ids)
            )
        )
        return _page(query, values, CatalogPage[CatalogKnowledgeRecord])

    def assertions(
        self, query: AssertionQuery = AssertionQuery()
    ) -> CatalogPage[CatalogKnowledgeRecord]:
        """Return journal assertions matching exact review and evidence fields."""
        values = tuple(
            item
            for item in self._knowledge_records()
            if isinstance(item.record.value, JournalAssertion)
            and (not query.kinds or item.record.value.kind in query.kinds)
            and (not query.statuses or item.record.value.status in query.statuses)
            and (
                not query.evidence_kinds
                or set(query.evidence_kinds)
                <= {evidence.kind for evidence in item.record.value.evidence}
            )
        )
        return _page(query, values, CatalogPage[CatalogKnowledgeRecord])

    def scan(
        self, *, trusted_source_repositories: frozenset[str] = frozenset()
    ) -> CatalogScanResult:
        """Index journal references and report local files lacking exact evidence."""
        store = ArtifactStore(self.root)
        references = {document_digest(ref): ref for ref in terminals(self.root)}
        known: set[str] = set()
        if self.path.is_file():
            with closing(connect_catalog_reader(self.path)) as connection:
                known = {
                    row[0]
                    for row in connection.execute(
                        "SELECT source_key FROM sources WHERE accepted = 1"
                    )
                }
        indexed = self._index(
            references.values(),
            store=store,
            trusted_source_repositories=trusted_source_repositories,
        )
        registered = {
            inventory.source_files[0]
            for inventory in store.registry.inventories()
            if len(inventory.source_files) == 1
        }
        journaled = {ref.snapshot_member() for ref in references.values()}
        local = set()
        for pattern in ("resolved.yaml", "benchmark.result.yaml"):
            for file in self.root.glob(f"experiments/*/runs/*/*/{pattern}"):
                path = file.relative_to(self.root).as_posix()
                if terminal_type(path) is None:
                    continue
                try:
                    checked = resolve_path(self.root, path, operation="read")
                    if checked.is_file():
                        local.add(snapshot_file(path, checked.read_bytes()))
                except (OSError, ValueError):
                    continue
        return CatalogScanResult(
            **indexed.model_dump(),
            journal_references=len(references),
            already_indexed=len(known & references.keys()),
            terminal_files=len(local),
            unregistered=tuple(sorted(member.path for member in local - registered)),
            unjournaled=tuple(sorted(member.path for member in local - journaled)),
        )

    def similar(self, query: SimilarityQuery) -> CatalogPage[SimilarityMatch]:
        """Rank vectors by exact cosine distance inside one declared view."""
        index = {
            document_digest(item.reference): item for item in self._knowledge_records()
        }
        matches: list[SimilarityMatch] = []
        query_norm = math.sqrt(sum(value * value for value in query.values))
        if query_norm == 0:
            raise ValueError("similarity query vector cannot be zero")
        for item in index.values():
            vector = item.record.value
            if not isinstance(vector, KnowledgeVector):
                continue
            if (
                vector.view.view_id != query.view_id
                or vector.view.version != query.view_version
            ):
                continue
            if len(vector.values) != len(query.values):
                raise ValueError("similarity query width differs from its view")
            source = index.get(document_digest(vector.source))
            if source is None:
                raise ValueError("knowledge vector source is absent from the catalog")
            source_value = source.record.value
            if query.metric_ids and not (
                isinstance(source_value, DiagnosticSignature)
                and set(query.metric_ids) <= set(source_value.metric_ids)
            ):
                continue
            if query.assertion_statuses and not (
                isinstance(source_value, JournalAssertion)
                and source_value.status in query.assertion_statuses
            ):
                continue
            vector_norm = math.sqrt(sum(value * value for value in vector.values))
            if vector_norm == 0:
                raise ValueError("stored knowledge vector cannot be zero")
            similarity = sum(
                left * right for left, right in zip(query.values, vector.values)
            ) / (query_norm * vector_norm)
            distance = max(0.0, 1.0 - similarity)
            matches.append(
                SimilarityMatch(
                    source=source,
                    vector=item.reference,
                    distance=distance,
                )
            )
        matches.sort(key=lambda item: (item.distance, document_digest(item.vector)))
        return CatalogPage[SimilarityMatch](items=tuple(matches[: query.limit]))


def catalog(*, root: Path | None = None) -> Catalog:
    """Open the derived catalog beneath one workspace root."""
    return Catalog(root)


__all__ = [
    "ArtifactQuery",
    "BenchmarkQuery",
    "Catalog",
    "CatalogArtifact",
    "CatalogBenchmark",
    "CatalogFile",
    "CatalogMeasurement",
    "CatalogRefreshResult",
    "CatalogResult",
    "CatalogRun",
    "CatalogRunSource",
    "CatalogScanResult",
    "MeasurementQuery",
    "RunQuery",
    "catalog",
]
