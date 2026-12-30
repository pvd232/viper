"""Tests for deterministic inspection of complete frozen run plans."""

from __future__ import annotations

import hashlib
import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock

import pytest

from tests.fixtures import python_environment, reproducibility
from viper import ontology as o
from viper._storage_locks import file_lock
from viper._tags import edit_tags
from viper.catalog import (
    ArtifactQuery,
    BenchmarkQuery,
    Catalog,
    CatalogRunSource,
    MeasurementQuery,
    RunQuery,
)
from viper.evidence import VerificationError, VerifiedRunPlan, VerifiedRunResult
from viper.experiments import (
    ExperimentSpec,
    VariantSpec,
)
from viper.inspection import (
    InspectionError,
    attempt_status,
    compare_runs,
    lineage,
    plan_diff,
)
from viper.journal import DurableJournal
from viper.knowledge import (
    DiagnosticSignature,
    DiagnosticVectorView,
    KnowledgeVector,
    SimilarityQuery,
    knowledge,
)
from viper.metrics import MeasurementSink, RecordedMetric
from viper.references import (
    GitFileRef,
    HuggingFaceStageResultSnapshotRef,
    LocalStageResultSnapshotRef,
    PlanFile,
    ResolvedFileRef,
    RunFile,
    SnapshotFileRef,
    StageResultRef,
    StoredFile,
)
from viper.reuse import (
    ReusedMetricEvidence,
    ReusedStageFile,
    ReuseFileIdentity,
    ReuseInputIdentity,
    StageReuseCandidate,
    StageReuseKey,
    StageReuseReceipt,
    stage_reuse_key_sha256,
)
from viper.runs import (
    AttemptFile,
    JournalFile,
    RunAttempt,
    RunPlan,
    RunResult,
)
from viper.serialization import (
    load_stage_spec,
    parse_yaml_bytes,
    serialize_document,
)
from viper.stages import DownloadApplication
from viper.storage import ArtifactStore, snapshot_file

RUN_ID = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
RUN_ROOT = f"experiments/inspection/runs/baseline/{RUN_ID}"
COMMIT = "a" * 40
EXAMPLE_STAGE = Path(__file__).parent / "data/download_stage.yaml"


def _run(stage_raw: bytes, *, seed: int) -> RunPlan:
    """Build one valid plan bound to the supplied stage bytes."""
    return RunPlan.model_validate(
        {
            "run_id": RUN_ID,
            "experiment_id": "inspection",
            "variant_id": "baseline",
            "replicate_id": "replicate_01",
            "seed": seed,
            "source": {
                "kind": "git",
                "repository": "https://github.com/example/project",
                "commit": COMMIT,
            },
            "env": {
                "kind": "local",
                "compute": "cpu",
                "python_env": python_environment().model_dump(mode="json"),
                "lockfile": {
                    "kind": "git",
                    "repository": "https://github.com/example/project",
                    "commit": COMMIT,
                    "path": "environment.yml",
                },
            },
            "execution_policy": "custom",
            "reproducibility": reproducibility().model_dump(mode="json"),
            "stages": [
                {
                    "stage_id": "download",
                    "spec": f"{RUN_ROOT}/stages/download/spec.yaml",
                    "sha256": hashlib.sha256(stage_raw).hexdigest(),
                    "bytes": len(stage_raw),
                }
            ],
            "estimator": {
                "stage_id": "download",
                "artifact_name": "dataset",
            },
        }
    )


def _write_plan(root: Path, *, seed: int) -> Path:
    """Write one complete frozen plan beneath a temporary repository root."""
    stage_data = parse_yaml_bytes(EXAMPLE_STAGE.read_bytes())
    stage_data.pop("env", None)
    stage_raw = serialize_document(DownloadApplication.model_validate(stage_data))
    stage_path = root / RUN_ROOT / "stages/download/spec.yaml"
    stage_path.parent.mkdir(parents=True)
    stage_path.write_bytes(stage_raw)
    run_path = root / RUN_ROOT / "spec.yaml"
    run_path.write_bytes(serialize_document(_run(stage_raw, seed=seed)))
    return run_path


def _verified_result(root: Path, run_path: Path) -> VerifiedRunResult:
    """Build the connected verified value used by inspection unit tests."""
    raw = run_path.read_bytes()
    run = RunPlan.model_validate(parse_yaml_bytes(raw))
    (stage_ref,) = run.stages
    stage_path = root / stage_ref.spec
    plan_path = run_path.relative_to(root).as_posix()
    files = ArtifactStore(root).resolved_files(
        {plan_path: raw, stage_ref.spec: stage_path.read_bytes()}
    )
    saved_plan = next(file for file in files if file.stored_at.path == plan_path)
    stage = load_stage_spec(stage_path)
    # Both sides of a seed comparison share the same immutable attempt.
    completed = datetime(2026, 8, 22, tzinfo=UTC)
    snapshot = HuggingFaceStageResultSnapshotRef(
        repository="example/inspection", repo_type="dataset", commit=COMMIT
    )
    attempt = RunAttempt(
        attempt_id=1,
        purpose="run",
        status="succeeded",
        started_at=completed - timedelta(minutes=1),
        completed_at=completed,
        resolved_stages=(
            StageResultRef(
                stage_id="download",
                snapshot=snapshot,
                resolved_spec=snapshot_file(
                    "stages/download/resolved.yaml", b"stage metadata"
                ),
            ),
        ),
        journal=JournalFile.at(
            sha256=hashlib.sha256(b"").hexdigest(),
            bytes=0,
            stored_at=StoredFile(
                snapshot=snapshot, path=f"{RUN_ROOT}/attempts/1/journal.jsonl"
            ),
        ),
        invocations=(),
        measurement_files=(),
        log_files=(),
        failure=None,
    )
    attempt_raw = serialize_document(attempt)
    resolved_run = RunResult(
        spec=PlanFile.from_file(saved_plan),
        status="succeeded",
        attempts=(
            AttemptFile.at(
                sha256=hashlib.sha256(attempt_raw).hexdigest(),
                bytes=len(attempt_raw),
                stored_at=GitFileRef(
                    repository=run.source.repository,
                    commit=COMMIT,
                    path=f"{RUN_ROOT}/attempts/1/resolved.yaml",
                ),
            ),
        ),
        successful_attempt_id=1,
        completed_at=completed,
    )
    return VerifiedRunResult(
        result=resolved_run,
        plan=VerifiedRunPlan(
            run=run,
            reference=resolved_run.spec,
            experiment=ExperimentSpec(
                experiment_id="inspection",
                factors=(),
                variant_ids=("baseline",),
                replicates=((run.replicate_id, run.seed),),
                metrics=(),
            ),
            variant=VariantSpec(
                experiment_id="inspection",
                variant_id="baseline",
                levels={},
                config_digests={},
            ),
            benchmark=None,
            stages={stage_ref.stage_id: stage},
        ),
        attempts=(attempt,),
        resolved_stages={},
        measurements=(),
    )


def test_plan_diff_compares_run_and_stage_values(tmp_path: Path) -> None:
    """Return one stable leaf change when the global seed differs."""
    left_root = tmp_path / "left"
    right_root = tmp_path / "right"
    left = _write_plan(left_root, seed=42)
    right = _write_plan(right_root, seed=43)

    result = plan_diff(left, right, left_root=left_root, right_root=right_root)

    assert result.identical is False
    assert tuple(change.path for change in result.changes) == ("run.seed",)
    assert result.changes[0].left == 42
    assert result.changes[0].right == 43


def test_plan_diff_rejects_stage_bytes_outside_run_spec(tmp_path: Path) -> None:
    """Reject a stage file whose bytes differ from its frozen reference."""
    run_path = _write_plan(tmp_path, seed=42)
    stage_path = tmp_path / RUN_ROOT / "stages/download/spec.yaml"
    stage_path.write_bytes(stage_path.read_bytes() + b"\n")

    try:
        plan_diff(run_path, run_path, left_root=tmp_path, right_root=tmp_path)
    except InspectionError as exc:
        assert "byte count" in str(exc)
    else:
        raise AssertionError("tampered stage spec was accepted")


@pytest.mark.parametrize("directory", (False, True))
def test_plan_diff_rejects_stage_symlinks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, directory: bool
) -> None:
    """Reject a stage symlink before reading the referenced document."""
    root = tmp_path / "workspace"
    run_path = _write_plan(root, seed=42)
    stage_path = root / RUN_ROOT / "stages/download/spec.yaml"
    outside = tmp_path / "external"
    outside.mkdir()
    if directory:
        target = outside / stage_path.parent.name
        stage_path.parent.rename(target)
        stage_path.parent.symlink_to(target, target_is_directory=True)
    else:
        target = outside / stage_path.name
        stage_path.rename(target)
        stage_path.symlink_to(target)
    original = Path.read_bytes

    def read_bytes(path: Path) -> bytes:
        """Track whether inspection attempts to read the stage document."""
        assert path != stage_path
        assert path.resolve().is_relative_to(root)
        return original(path)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    with pytest.raises(InspectionError, match="symlink"):
        plan_diff(run_path, run_path, left_root=root, right_root=root)


def test_plan_inspection_parses_only_checked_stage_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A second read of a stage cannot substitute bytes after the hash check."""
    left_root = tmp_path / "left"
    right_root = tmp_path / "right"
    left = _write_plan(left_root, seed=42)
    right = _write_plan(right_root, seed=42)
    stage_path = left_root / RUN_ROOT / "stages/download/spec.yaml"
    original = Path.read_bytes
    reads = 0

    def read_bytes(path: Path) -> bytes:
        """Simulate replacement after the first checked read."""
        nonlocal reads
        if path == stage_path:
            reads += 1
            if reads > 1:
                return b"invalid replacement"
        return original(path)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    assert plan_diff(left, right, left_root=left_root, right_root=right_root).identical
    assert reads == 1


def test_lineage_returns_stable_stage_and_artifact_edges(tmp_path: Path) -> None:
    """Represent each declared artifact as an output of its verified stage."""
    run_path = _write_plan(tmp_path, seed=42)
    verified = _verified_result(tmp_path, run_path)

    result = lineage(verified)

    assert result.run_id == RUN_ID
    assert tuple(node.node_id for node in result.nodes) == (
        "artifact:download:dataset",
        "artifact:download:split",
        "stage:download",
    )
    assert tuple((edge.source, edge.target) for edge in result.edges) == (
        ("stage:download", "artifact:download:dataset"),
        ("stage:download", "artifact:download:split"),
    )


def test_attempt_status_returns_latest_state_and_valid_successors(
    tmp_path: Path,
) -> None:
    """Report the durable state and transitions available from that state."""
    journal_path = tmp_path / "control" / "journal.jsonl"
    journal = DurableJournal(journal_path)
    now = datetime(2026, 8, 22, tzinfo=UTC)
    journal.append("allocated", "attempt allocated", recorded_at=now)
    journal.append("preflighting", "preflight passed", recorded_at=now)

    result = attempt_status(journal_path)

    assert result.entry_count == 2
    assert result.state == "preflighting"
    assert result.event == "preflight passed"
    assert result.next_states == ("running_stage", "terminal")
    assert result.terminal is False


def test_compare_runs_reports_verified_evidence_changes(tmp_path: Path) -> None:
    """Return the exact connected-evidence change between two verified runs."""
    left_root = tmp_path / "left"
    right_root = tmp_path / "right"
    left_path = _write_plan(left_root, seed=42)
    right_path = _write_plan(right_root, seed=43)
    left = _verified_result(left_root, left_path)
    right = _verified_result(right_root, right_path)

    result = compare_runs(left, right)

    assert result.identical is False
    # The new seed changes both the run document and its containing snapshot.
    left_file = left.result.spec.stored_at
    right_file = right.result.spec.stored_at
    assert isinstance(left_file, StoredFile) and isinstance(right_file, StoredFile)
    assert isinstance(left_file.snapshot, LocalStageResultSnapshotRef)
    assert isinstance(right_file.snapshot, LocalStageResultSnapshotRef)
    assert left_file.snapshot.commit != right_file.snapshot.commit
    assert [(change.path, change.left, change.right) for change in result.changes] == [
        ("experiment_spec.replicates[0][1]", 42, 43),
        ("run_spec.seed", 42, 43),
        (
            "terminal_run.spec.sha256",
            hashlib.sha256(left_path.read_bytes()).hexdigest(),
            hashlib.sha256(right_path.read_bytes()).hexdigest(),
        ),
        (
            "terminal_run.spec.stored_at.snapshot.commit",
            left_file.snapshot.commit,
            right_file.snapshot.commit,
        ),
        (
            "terminal_run.spec.stored_at.snapshot.workspace",
            str(left_root),
            str(right_root),
        ),
    ]


def _catalog_source(verified: VerifiedRunResult) -> CatalogRunSource:
    """Bind the verified terminal document to its exact immutable reference."""
    raw = serialize_document(verified.result)
    reference = RunFile.at(
        sha256=hashlib.sha256(raw).hexdigest(),
        bytes=len(raw),
        stored_at=GitFileRef.model_validate(
            {
                "repository": "https://github.com/example/project",
                "commit": COMMIT,
                "path": f"{RUN_ROOT}/resolved.yaml",
            }
        ),
    )
    return CatalogRunSource(reference=reference, verified=verified)


def test_catalog_refresh_is_atomic_and_rebuildable(
    tmp_path: Path,
) -> None:
    """Roll back blocked rebuilds and retain each run's immutable source."""
    root = tmp_path / "project"
    run_path = _write_plan(root, seed=42)
    source = _catalog_source(_verified_result(root, run_path))
    index = Catalog(root)

    first = index.rebuild(runs=(source,))
    page = index.runs()
    assert first.accepted == 1
    assert first.rejected == 0
    assert page.items[0].run == source.reference

    reader = sqlite3.connect(first.database)
    try:
        reader.execute("BEGIN")
        assert reader.execute("SELECT COUNT(*) FROM runs").fetchone() == (1,)
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            index.rebuild()
        assert reader.execute("SELECT COUNT(*) FROM runs").fetchone() == (1,)
    finally:
        reader.close()
    assert index.runs() == page
    second = index.rebuild(runs=(source,))
    assert second.sha256 == hashlib.sha256(index.path.read_bytes()).hexdigest()

    first.database.write_bytes(b"damaged derived index")
    journal = first.database.with_suffix(".sqlite3-journal")
    journal.write_bytes(b"stale rollback journal")
    rebuilt = index.rebuild(runs=(source,))
    assert not journal.exists()
    assert rebuilt.accepted == first.accepted
    assert index.runs() == page

    with closing(sqlite3.connect(index.path)) as connection:
        root_page = connection.execute(
            "SELECT rootpage FROM sqlite_master WHERE name = 'runs'"
        ).fetchone()[0]
        page_size = connection.execute("PRAGMA page_size").fetchone()[0]
    with index.path.open("r+b") as stream:
        stream.seek((root_page - 1) * page_size)
        stream.write(bytes(1))
    index.rebuild(runs=(source,))
    assert index.runs() == page

    invalid = CatalogRunSource(
        reference=source.reference.model_copy(update={"sha256": "c" * 64}),
        verified=source.verified,
    )
    rejected = index.rebuild(runs=(invalid,))
    assert rejected.accepted == 0
    assert rejected.rejected == 1
    assert index.runs().items == ()


def test_catalog_results_retain_immutable_sources(tmp_path: Path) -> None:
    """Page stable rows while retaining exact immutable source references."""
    root = tmp_path / "project"
    run_path = _write_plan(root, seed=42)
    first_verified = _verified_result(root, run_path)
    first = _catalog_source(first_verified)
    second_verified = replace(
        first_verified,
        result=first_verified.result.model_copy(
            update={
                "completed_at": first_verified.result.completed_at
                + timedelta(minutes=1)
            }
        ),
        plan=replace(
            first_verified.plan,
            run=first_verified.plan.run.model_copy(
                update={
                    "run_id": "01ARZ3NDEKTSV4RRFFQ69G5FAW",
                    "variant_id": "candidate",
                }
            ),
        ),
    )
    second = _catalog_source(second_verified)
    index = Catalog(root)
    index.rebuild(runs=(second, first))

    page = index.runs(RunQuery(limit=1))
    assert tuple(item.run_id for item in page.items) == (RUN_ID,)
    assert page.next_cursor is not None
    next_page = index.runs(RunQuery(limit=1, cursor=page.next_cursor))
    assert tuple(item.run_id for item in next_page.items) == (
        "01ARZ3NDEKTSV4RRFFQ69G5FAW",
    )
    assert index.runs(RunQuery(limit=2, cursor=page.next_cursor)) == next_page
    with pytest.raises(ValueError, match="another query"):
        index.runs(RunQuery(statuses=("succeeded",), cursor=page.next_cursor))
    with pytest.raises(ValueError, match="another query"):
        index.artifacts(ArtifactQuery(cursor=page.next_cursor))
    assert tuple(
        item.variant_id
        for item in index.runs(RunQuery(variant_ids=("candidate",))).items
    ) == ("candidate",)
    selected_id = "01ARZ3NDEKTSV4RRFFQ69G5FAW"
    assert tuple(
        item.run_id for item in index.runs(RunQuery(run_ids=(selected_id,))).items
    ) == (selected_id,)
    assert index.runs(RunQuery(run_ids=("01ARZ3NDEKTSV4RRFFQ69G5FAX",))).items == ()
    with pytest.raises(ValueError, match="another query"):
        index.runs(RunQuery(run_ids=(selected_id,), cursor=page.next_cursor))


def test_catalog_keeps_source_ordinals_through_paging(tmp_path: Path) -> None:
    """Filter one row before paging identical scores across two attempts."""
    verified = _verified_result(tmp_path, _write_plan(tmp_path, seed=42))

    def sample(attempt: int, value: float) -> RecordedMetric:
        return MeasurementSink(
            tmp_path / "samples",
            run_id=RUN_ID,
            attempt_id=attempt,
            stage_id="download",
            metric_id="loss",
        ).append(value, measured_at=verified.result.completed_at)

    row = sample(1, 2.0)
    first, second = (
        ResolvedFileRef(
            sha256=str(i) * 64,
            bytes=42,
            stored_at=StoredFile(
                snapshot=LocalStageResultSnapshotRef(
                    workspace=tmp_path, commit="a" * 64
                ),
                path=f"{RUN_ROOT}/attempts/{i}/measurements/download.loss.jsonl",
            ),
        )
        for i in (1, 2)
    )
    # A row skipped by the filter still occupies position zero in its file.
    earlier = sample(1, 0.0)
    retry = sample(2, 3.0)
    source = _catalog_source(
        replace(
            verified,
            measurements=(earlier, row, row, retry),
            measurement_references=(first, first, first, second),
        )
    )
    index = Catalog(tmp_path)
    index.rebuild(runs=(source,))
    page = index.measurements(MeasurementQuery(minimum=2.0, maximum=2.0, limit=1))
    assert page.next_cursor
    next_page = index.measurements(
        MeasurementQuery(minimum=2.0, maximum=2.0, cursor=page.next_cursor)
    )
    (item,) = index.measurements(MeasurementQuery(minimum=3.0)).items
    assert item.citation.selector == (0,)
    assert item.measurement == second
    (result,) = index.results().items
    assert result.run.run == source.reference
    assert result.outputs == index.artifacts().items
    assert result.measurement_count == 4
    assert result.latest_measurements == (item,)
    assert result.benchmarks == ()
    edit_tags(tmp_path, "create", "sweep", run_ids=(RUN_ID,))
    assert (
        index.measurements(MeasurementQuery(tags=("sweep",))).items
        == index.measurements().items
    )
    assert not index.measurements(MeasurementQuery(tags=("missing",))).items
    assert index.artifacts(ArtifactQuery(tags=("sweep",))).items == result.outputs
    assert not index.artifacts(ArtifactQuery(tags=("missing",))).items
    left, right = (r.citation for r in page.items + next_page.items)
    assert left and right and item.citation
    assert left.digest == right.digest != item.citation.digest
    assert (left.selector, right.selector) == ((1,), (2,))
    graph = index.lineage(source.reference)
    assert graph == lineage(source.verified)
    results = {n.citation: n for n in graph.nodes if n.kind == "metric_result"}
    assert len(results) == 4
    assert results[left].node_id != results[right].node_id
    assert results[item.citation].path == second.stored_at.path
    assert all(n.metric_id == "loss" for n in results.values())
    assert {n.node_id for n in results.values()} == {
        e.target
        for e in graph.edges
        if e.source == "stage:download"
        and e.relation == "produces"
        and e.target.startswith("metric-result:")
    }
    original = index.resolve(left)
    repeated = index.resolve(right)
    assert isinstance(original, o.Result)
    assert isinstance(repeated, o.Result)
    assert original.fields == repeated.fields == (("loss", 0x4000000000000000),)
    assert original.producer != repeated.producer
    assert index.resolve(right.select("loss")) == 0x4000000000000000
    repacked = first.model_copy(update={"bytes": 77, "sha256": "c" * 64})
    index.rebuild(
        runs=(
            _catalog_source(
                replace(
                    source.verified,
                    measurement_references=(repacked, repacked, repacked, second),
                )
            ),
        )
    )
    assert index.resolve(left) == original
    assert index.resolve(right) == repeated
    assert (
        index.measurements(MeasurementQuery(tags=("sweep",))).items
        == index.measurements().items
    )


def test_catalog_accepts_existing_unfiltered_cursors(tmp_path: Path) -> None:
    """Preserve 0.7.2 cursors when the new exact run filter is unused."""
    index = Catalog(tmp_path)
    index.rebuild()
    assert (
        index.runs(
            RunQuery(
                cursor="RunQuery.e024af9ae318082547cea8e776d33ff13cc2375c63b47152a1f1fe7af2e9764f:0"
            )
        ).items
        == ()
    )
    assert (
        index.artifacts(
            ArtifactQuery(
                cursor="ArtifactQuery.bfda14e82eb81b67eaad6b55bbc3fda3829e73314d4a7d5b4197d577308b579f:0"
            )
        ).items
        == ()
    )
    assert (
        index.measurements(
            MeasurementQuery(
                cursor="MeasurementQuery.295433f8381f5256fada46485be6da20b0f0762f90bea5261fbb0cf7b5d1d11c:0"
            )
        ).items
        == ()
    )
    assert (
        index.benchmarks(
            BenchmarkQuery(
                cursor="BenchmarkQuery.310c5a7d2248462dd89d15bb36ba741a2952898d1d8a7fc31a9580072a43e895:0"
            )
        ).items
        == ()
    )


def test_catalog_register_run_preserves_existing_records(tmp_path: Path) -> None:
    """Append a run idempotently while keeping other runs and knowledge rows."""
    root = tmp_path / "project"
    first = _catalog_source(_verified_result(root, _write_plan(root, seed=42)))
    second = _catalog_source(
        replace(
            first.verified,
            result=first.verified.result.model_copy(
                update={
                    "completed_at": first.verified.result.completed_at
                    + timedelta(seconds=1)
                }
            ),
        )
    )
    index = Catalog(root)
    index.index_run(first)
    assert index.runs().items[0].run == first.reference
    with closing(sqlite3.connect(index.path)) as connection:
        with connection:
            connection.execute(
                "INSERT INTO knowledge_records VALUES (?, ?, ?, ?)",
                ("retained", "reference", "assignment", "record"),
            )
    index.index_run(second)
    index.index_run(first)
    assert {item.run.sha256 for item in index.runs().items} == {
        first.reference.sha256,
        second.reference.sha256,
    }
    page = index.results(RunQuery(limit=1))
    assert len(page.items) == 1 and page.next_cursor
    next_page = index.results(RunQuery(limit=1, cursor=page.next_cursor))
    assert len(next_page.items) == 1 and next_page.next_cursor is None
    assert {row.run.run for row in page.items + next_page.items} == {
        first.reference,
        second.reference,
    }

    with closing(sqlite3.connect(index.path)) as connection:
        assert connection.execute("SELECT COUNT(*) FROM runs").fetchone() == (2,)
        assert connection.execute("SELECT * FROM knowledge_records").fetchall() == [
            ("retained", "reference", "assignment", "record")
        ]


def test_catalog_register_run_rolls_back_invalid_source(tmp_path: Path) -> None:
    """Retain the prior projection when references or candidates fail validation."""
    source = _catalog_source(_verified_result(tmp_path, _write_plan(tmp_path, seed=42)))
    index = Catalog(tmp_path)
    index.rebuild(runs=(source,))
    before = index.path.read_bytes()
    invalid = replace(
        source, reference=source.reference.model_copy(update={"sha256": "c" * 64})
    )
    with pytest.raises(ValueError, match="terminal run digest differs"):
        index.index_run(invalid)
    assert index.path.read_bytes() == before
    receipt = _reuse_receipt()
    candidate = StageReuseCandidate(
        key=receipt.key,
        source_run=source.reference,
        source_attempt=receipt.source_attempt,
        attempt_id=1,
        source_stage=receipt.source_stage,
        completed_at=receipt.completed_at,
    )
    with pytest.raises(ValueError, match="attempt is absent"):
        index.index_run(replace(source, reuse_candidates=(candidate,)))
    assert index.path.read_bytes() == before
    with pytest.raises(ValueError, match="attempt is absent"):
        index.rebuild(runs=(replace(source, reuse_candidates=(candidate,)),))
    assert index.path.read_bytes() == before
    assert index.runs().items[0].run == source.reference


def test_catalog_writers_reject_a_conflicting_refresh(tmp_path: Path) -> None:
    """Keep registration and replacement from writing the same catalog concurrently."""
    source = _catalog_source(_verified_result(tmp_path, _write_plan(tmp_path, seed=42)))
    index = Catalog(tmp_path)
    index.rebuild(runs=(source,))
    before = index.path.read_bytes()
    with closing(sqlite3.connect(index.path)) as writer:
        writer.execute("BEGIN EXCLUSIVE")
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            index.index_run(source)
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            index.rebuild()
    assert index.path.read_bytes() == before


@pytest.mark.parametrize("version", [1, 2, 99])
def test_catalog_register_run_rejects_unknown_schema(
    tmp_path: Path, version: int
) -> None:
    """Preserve an unsupported catalog's version and bytes."""
    source = _catalog_source(_verified_result(tmp_path, _write_plan(tmp_path, seed=42)))
    index = Catalog(tmp_path)
    index.rebuild(runs=(source,))
    with closing(sqlite3.connect(index.path)) as connection:
        with connection:
            connection.execute(f"PRAGMA user_version = {version}")
    before = index.path.read_bytes()
    with pytest.raises(ValueError, match="schema version is unsupported"):
        index.index_run(source)
    assert index.path.read_bytes() == before


def test_catalog_rejects_unrelated_schema_and_read_creation(tmp_path: Path) -> None:
    """Keep absent and unsupported databases untouched by catalog queries."""
    index = Catalog(tmp_path)
    for read in (index.runs, index.benchmarks):
        with pytest.raises(FileNotFoundError):
            read()
    assert not index.path.parent.exists()

    index.path.parent.mkdir()
    source = _catalog_source(_verified_result(tmp_path, _write_plan(tmp_path, seed=42)))
    with closing(sqlite3.connect(index.path)) as connection, connection:
        connection.execute("CREATE TABLE unrelated (value TEXT)")
        connection.execute("INSERT INTO unrelated VALUES ('preserve')")
    before = index.path.read_bytes()
    with pytest.raises(sqlite3.DatabaseError, match="schema version is unsupported"):
        index.runs()
    with pytest.raises(ValueError, match="schema version is unsupported"):
        index.index_run(source)
    assert index.path.read_bytes() == before

    with closing(sqlite3.connect(index.path)) as connection, connection:
        connection.execute("PRAGMA user_version = 99")
    before = index.path.read_bytes()
    with pytest.raises(sqlite3.DatabaseError, match="schema version is unsupported"):
        index.benchmarks()
    with pytest.raises(ValueError, match="schema version is unsupported"):
        index.refresh_knowledge()
    assert index.path.read_bytes() == before
    index.rebuild(runs=(source,))
    assert index.runs().items[0].run == source.reference


def test_catalog_rejects_wal_without_creating_sidecars(tmp_path: Path) -> None:
    """Refuse a WAL catalog before a read can create shared-memory files."""
    index = Catalog(tmp_path)
    index.rebuild()
    with closing(sqlite3.connect(index.path)) as connection:
        assert connection.execute("PRAGMA journal_mode = WAL").fetchone() == ("wal",)
    before = tuple(sorted(index.path.parent.iterdir()))
    with pytest.raises(sqlite3.DatabaseError, match="rollback journal mode"):
        index.runs()
    assert tuple(sorted(index.path.parent.iterdir())) == before


@pytest.mark.parametrize("cursor", ["-1", "1.5", "True", "!invalid!", ""])
def test_catalog_cursor_rejects_invalid_offsets(tmp_path: Path, cursor: str) -> None:
    """Reject cursors that fail to identify a nonnegative integer offset."""
    index = Catalog(tmp_path)
    index.rebuild()
    with pytest.raises(ValueError, match="offset is invalid"):
        index.runs(RunQuery(cursor=cursor))


def _reuse_receipt() -> StageReuseReceipt:
    """Build one valid reuse receipt for inspection tests."""
    resolved_file = SnapshotFileRef(
        path=f"{RUN_ROOT}/artifacts/download/dataset/dataset.bin",
        sha256="c" * 64,
        bytes=1,
    )
    return StageReuseReceipt(
        key=StageReuseKey(
            stage_id="download",
            stage_sha256="d" * 64,
            inputs=(),
            seed=42,
            env_sha256="e" * 64,
            reproducibility_sha256="f" * 64,
            metric_sha256s=(),
        ),
        source_run=RunFile.at(
            sha256="1" * 64,
            bytes=1,
            stored_at=StoredFile(
                snapshot=LocalStageResultSnapshotRef(
                    workspace=Path("/workspace"), commit="2" * 64
                ),
                path=f"{RUN_ROOT}/resolved.yaml",
            ),
        ),
        source_attempt=AttemptFile.at(
            sha256="3" * 64,
            bytes=1,
            stored_at=StoredFile(
                snapshot=LocalStageResultSnapshotRef(
                    workspace=Path("/workspace"), commit="4" * 64
                ),
                path=f"{RUN_ROOT}/attempts/1/resolved.yaml",
            ),
        ),
        source_stage=StageResultRef(
            stage_id="download",
            snapshot=LocalStageResultSnapshotRef(
                workspace=Path("/workspace"),
                commit="5" * 64,
            ),
            resolved_spec=SnapshotFileRef(
                path=f"{RUN_ROOT}/stages/download/resolved.yaml",
                sha256="6" * 64,
                bytes=1,
            ),
        ),
        files=(
            ReusedStageFile(
                artifact_name="dataset",
                source=resolved_file,
                target=resolved_file,
            ),
        ),
        metrics=(),
        completed_at=datetime(2026, 8, 22, tzinfo=UTC),
    )


def test_reuse_identity_appears_in_inspection_surfaces(tmp_path: Path) -> None:
    """Expose one verified reuse receipt in lineage and run comparison."""
    run_path = _write_plan(tmp_path, seed=42)
    verified = _verified_result(tmp_path, run_path)
    receipt = _reuse_receipt()
    reused = replace(verified, reuse={receipt.key.stage_id: receipt})

    result = lineage(reused)
    key_sha256 = stage_reuse_key_sha256(receipt.key)
    stage = next(node for node in result.nodes if node.node_id == "stage:download")
    source = next(node for node in result.nodes if node.kind == "source_run")
    assert stage.reuse_key_sha256 == key_sha256
    assert source.node_id == f"source-run:{receipt.source_run.sha256}"
    assert any(edge.relation == "reuses" for edge in result.edges)
    assert all(node.kind != "metric_result" for node in result.nodes)

    comparison = compare_runs(verified, reused)
    assert comparison.identical is False
    assert all(
        change.path == "stage_reuse" or change.path.startswith("stage_reuse.download")
        for change in comparison.changes
    )


def test_lineage_preserves_reused_measurement_identity(tmp_path: Path) -> None:
    """A receipt alone cannot identify a row, and reuse never creates a fresh result."""
    verified = _verified_result(tmp_path, _write_plan(tmp_path, seed=42))
    row = MeasurementSink(
        tmp_path / "samples",
        run_id=RUN_ID,
        attempt_id=1,
        stage_id="download",
        metric_id="loss",
    ).append(2.0, measured_at=verified.result.completed_at)
    reference = ResolvedFileRef(
        sha256="7" * 64,
        bytes=42,
        stored_at=StoredFile(
            snapshot=LocalStageResultSnapshotRef(workspace=tmp_path, commit="a" * 64),
            path=f"{RUN_ROOT}/attempts/1/measurements/download.loss.jsonl",
        ),
    )
    evidence = ReusedMetricEvidence(metric_id="loss", measurement=reference)
    receipt = _reuse_receipt().model_copy(update={"metrics": (evidence,)})
    reused = replace(verified, reuse={"download": receipt})
    assert all(n.kind != "metric_result" for n in lineage(reused).nodes)
    with_rows = replace(
        reused, measurements=(row,), measurement_references=(reference,)
    )
    result = lineage(with_rows)
    (node,) = (n for n in result.nodes if n.kind == "metric_result")
    assert node.citation is not None and node.citation.selector == (0,)
    assert [
        (e.source, e.relation) for e in result.edges if e.target == node.node_id
    ] == [("stage:download", "reuses")]
    with pytest.raises(InspectionError, match="reuse receipt"):
        lineage(replace(with_rows, reuse={"download": _reuse_receipt()}))
    with pytest.raises(InspectionError, match="source file"):
        lineage(replace(with_rows, measurement_references=()))


def test_catalog_returns_an_exact_stage_reuse_candidate(tmp_path: Path) -> None:
    """Index one successful stage by its complete canonical reuse key."""
    root = tmp_path / "project"
    run_path = _write_plan(root, seed=42)
    source = _catalog_source(_verified_result(root, run_path))
    key = StageReuseKey(
        stage_id="download",
        stage_sha256="a" * 64,
        inputs=(),
        seed=source.verified.plan.run.seed,
        env_sha256="b" * 64,
        reproducibility_sha256="c" * 64,
        metric_sha256s=(),
    )
    candidate = StageReuseCandidate(
        key=key,
        source_run=source.reference,
        source_attempt=AttemptFile.at(
            sha256="d" * 64,
            bytes=1,
            stored_at=StoredFile(
                snapshot=LocalStageResultSnapshotRef(
                    workspace=Path("/workspace"), commit="e" * 64
                ),
                path="attempt.yaml",
            ),
        ),
        attempt_id=1,
        source_stage=StageResultRef(
            stage_id="download",
            snapshot=LocalStageResultSnapshotRef(
                workspace=Path("/workspace"),
                commit="f" * 64,
            ),
            resolved_spec=SnapshotFileRef(
                path="resolved.yaml",
                sha256="0" * 64,
                bytes=1,
            ),
        ),
        completed_at=source.verified.result.completed_at,
    )
    catalog = Catalog(root)

    catalog.rebuild(runs=(source,))
    with closing(sqlite3.connect(catalog.path)) as connection:
        with connection:
            connection.execute(
                "INSERT INTO stage_reuse_keys VALUES (?, ?, ?, ?, ?, ?)",
                (
                    stage_reuse_key_sha256(key),
                    "source",
                    candidate.completed_at.isoformat(),
                    RUN_ID,
                    1,
                    candidate.model_dump_json(),
                ),
            )

    assert catalog.reuse_candidate(key) == candidate
    changes = (
        {"stage_id": "other"},
        {"stage_sha256": "f" * 64},
        {"seed": 43},
        {"env_sha256": "f" * 64},
        {"reproducibility_sha256": "f" * 64},
        {"metric_sha256s": ("f" * 64,)},
        {
            "inputs": (
                ReuseInputIdentity(
                    input_name="dataset",
                    data_role="train",
                    files=(
                        ReuseFileIdentity(
                            sha256="f" * 64,
                            bytes=1,
                        ),
                    ),
                ),
            )
        },
    )
    for change in changes:
        assert catalog.reuse_candidate(key.model_copy(update=change)) is None


def test_knowledge_retrieval_keeps_exact_indexes_authoritative(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Filter exact records before ranking vectors inside one declared view."""
    (tmp_path / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
    )
    store = knowledge(root=tmp_path)
    created = datetime(2026, 1, 1, tzinfo=UTC)
    run = RunFile.at(
        sha256="a" * 64,
        bytes=10,
        stored_at=StoredFile(
            snapshot=LocalStageResultSnapshotRef(
                workspace=Path("/workspace"), commit="b" * 64
            ),
            path="runs/final.yaml",
        ),
    )
    owner = o.ArtifactRef(digest="c" * 64)
    first_components = (owner.select(0).select("loss"),)
    second_components = (o.ArtifactRef(digest="e" * 64).select("loss"),)

    def signature(*parts: o.ArtifactRef) -> DiagnosticSignature:
        return DiagnosticSignature(
            run=run, stage_id="train", components=parts, created_at=created
        )

    for bad in (
        owner,
        owner.select(0),
        owner.select("x").select("loss"),
        owner.select("Loss"),
    ):
        with pytest.raises(ValueError):
            signature(bad)
    with pytest.raises(ValueError, match="unique and sorted"):
        signature(*first_components, *first_components)
    later = owner.select(1).select("loss")
    assert signature(*first_components, later).metric_ids == ("loss", "loss")
    with pytest.raises(ValueError, match="unique and sorted"):
        signature(later, *first_components)
    first_signature = store.publish(
        DiagnosticSignature(
            run=run,
            stage_id="train",
            components=first_components,
            created_at=created,
        )
    )
    with file_lock(store.head.with_suffix(".lock"), blocking=False):
        with pytest.raises(RuntimeError, match="locked by another publisher"):
            store.publish(
                DiagnosticSignature(
                    run=run,
                    stage_id="blocked",
                    components=first_components,
                    created_at=created,
                )
            )
    second_signature = store.publish(
        DiagnosticSignature(
            run=run,
            stage_id="eval",
            components=second_components,
            created_at=created,
        )
    )
    view = DiagnosticVectorView(
        view_id="diagnostic-v1",
        version="1",
        metric_ids=("loss",),
        dimensions=1,
    )
    first = store.publish(
        KnowledgeVector(
            view=view,
            source=first_signature.record,
            values=(1.0,),
            created_at=created,
        )
    )
    store.publish(
        KnowledgeVector(
            view=view,
            source=second_signature.record,
            values=(-1.0,),
            created_at=created,
        )
    )
    catalog = Catalog(tmp_path)
    scoped_fetch = Mock(wraps=ArtifactStore(tmp_path).read)
    catalog.rebuild(knowledge_fetcher=scoped_fetch)
    assert scoped_fetch.call_count > 2
    before = catalog.path.read_bytes()
    scoped_fetch.side_effect = VerificationError("reference outside approved scope")
    with pytest.raises(VerificationError, match="outside approved scope"):
        catalog.refresh_knowledge(knowledge_fetcher=scoped_fetch)
    assert catalog.path.read_bytes() == before
    reads = Mock(wraps=catalog._knowledge_records)
    monkeypatch.setattr(catalog, "_knowledge_records", reads)
    reads.reset_mock()
    similar = catalog.similar(
        SimilarityQuery(
            view_id=view.view_id,
            view_version=view.version,
            values=(1.0,),
        )
    )
    assert similar.items[0].vector == first.record
    assert similar.items[0].distance == 0.0
    reads.assert_called_once_with()
    assert (
        catalog.similar(
            SimilarityQuery(
                view_id="another-view",
                view_version="1",
                values=(1.0,),
            )
        ).items
        == ()
    )
