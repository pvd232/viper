"""Acceptance test for a complete two-stage trusted-local VIPER run."""

from __future__ import annotations

import ast
import csv
import hashlib
import importlib.util
import inspect
import json
import os
import shlex
import shutil
import sqlite3
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import Mock
from uuid import UUID

import httpx
import pytest
from pydantic import ValidationError

import viper.api as run_api
import viper.config as current_config
import viper.execution as execution_module
from tests._documentation import ROOT, code_blocks
from tests.fixtures import (
    RECOVERY_PROGRAM,
    MemoryHub,
    discovered_copies,
    http_policy,
    http_request,
    hub_handler,
    metric_signature,
    python_environment,
    reproducibility,
    resume_state,
)
from tests.git_repository import REPOSITORY, run_git
from tests.test_storage import InMemoryViperCloudProvider, install_in_memory_cloud
from tools.repair_catalog import repair
from viper import Artifact, artifact, config, keys, runs
from viper import _subprocess as subprocess
from viper import cloud as cloud_api
from viper import ontology as o
from viper._cloud import (
    GcsRepository,
    HuggingFaceRepository,
    PublicationSource,
    RevisionManifest,
    SnapshotInventory,
    ViperCloudProvider,
    canonical_json_bytes,
    manifest_revision,
    resolve_publication_source,
)
from viper._git_proof import capture_git_file_proof, proof_member_path
from viper._graph import PromotionInventory, RunGraphReader
from viper._local_scope import scoped_local_resolution
from viper._modules import load_module
from viper._source import RunFetcher
from viper._verification.storage import read_attempt_reference
from viper._workers.objects import reference_object
from viper.artifact_values import (
    ArtifactPointer,
    ResolvedSingleFileArtifact,
    StageArtifactRef,
    _FileObject,
)
from viper.authoring import (
    ComputationDraft,
    FrozenPlanFiles,
    RunPlanDraft,
    _compile_plan,
    _save_compiled_plan,
    download,
    experiment,
    freeze_run_plan,
    input,
    plan,
    replicate,
    stage,
    variant,
)
from viper.authoring import input as external_input
from viper.catalog import Catalog, CatalogRunSource
from viper.cli import main as cli_main
from viper.cloud import PublicationTarget, ViperCloud
from viper.config import ConfigTypeRef
from viper.evidence import (
    VerificationError,
    VerificationPolicy,
    VerifiedArtifact,
    VerifiedRunResult,
    VerifiedSnapshotFile,
    catalog_reuse_candidates,
    verified_input_identity,
)
from viper.execution import _attempt, _batch, _metric
from viper.execution import retry as execute_retry
from viper.execution import run as execute_run
from viper.execution._attempt import execute_attempt
from viper.execution._materialization import (
    capture_external_input,
    resolve_inputs,
    verify_captured_inputs,
)
from viper.execution._offload_worker import drain_once
from viper.execution._promotion import _copy_snapshot, publish_exact_graph
from viper.execution._promotion_journal import (
    PublicationJournal,
)
from viper.execution._promotion_transfer import (
    TransferSpace,
    directory_bytes,
)
from viper.execution._promotion_worker import CopyRequest, copy_graphs
from viper.execution._publication import terminal_record, write_attempt_document
from viper.execution._stage import (
    _resolve_artifact,
)
from viper.execution.errors import RunAdmissionError, RunError, RunPromotionError
from viper.execution.results import RunExecutionResult
from viper.experiments import (
    ExperimentSpec,
    VariantSpec,
    stage_config_sha256,
)
from viper.huggingface import HuggingFaceProvider
from viper.inputs import (
    ExternalInputRef,
    ResolvedExternalInputRef,
    StoredInputRef,
)
from viper.journal import DurableJournal
from viper.mcp import call_tool
from viper.metrics import (
    FloatComparator,
    MetricDependency,
    MetricObjectiveSpec,
    MetricSpec,
    measure,
    recorded_value,
)
from viper.metrics import (
    min as minimize,
)
from viper.outputs import OutputSpec, output
from viper.preflight import preflight_plan
from viper.references import (
    BenchmarkFile,
    CallableRef,
    GitFileRef,
    GitSource,
    HuggingFaceStageResultSnapshotRef,
    LocalStageResultSnapshotRef,
    PlanFile,
    PointerFile,
    ResolvedFileRef,
    RunFile,
    SnapshotFileRef,
    StageResultRef,
    StoredFile,
    is_gcs_file,
    is_huggingface_file,
    is_local_file,
    resolve_snapshot_file_ref,
    snapshot_for,
    snapshot_location,
)
from viper.reuse import ReusedStageCompletion
from viper.roles import DataRole
from viper.runs import (
    AttemptFailure,
    AttemptFailureCode,
    AttemptFile,
    AttemptStatus,
    JournalFile,
    RunAttempt,
    RunPlan,
    RunResult,
    RunStageRef,
)
from viper.runtime import (
    CUDAComputeSpec,
    LocalEnvSpec,
    observe_gce_provisioning,
)
from viper.runtime import GCEEnvSpec as GCEEnvironmentSpec
from viper.runtime import LocalEnvSpec as LocalEnvironmentSpec
from viper.serialization import (
    document_digest,
    load_stage_document,
    parse_yaml_bytes,
    serialize_document,
)
from viper.stages import (
    ComputationApplication,
    ComputationResult,
    DownloadApplication,
    StageImplementationRef,
    StageInvocationReceipt,
    TrainApplication,
)
from viper.storage import (
    ArtifactStore,
    LocalStoreError,
    TransferLimits,
    ViperCloudDestination,
    ViperCloudError,
    import_publication_copies,
    load_storage_settings,
    publication_status,
    snapshot_file,
    workflow,
)
from viper.verification import verify_run_result
from viper.workspace import (
    AttemptWorkspace,
    RunWorkspaceLock,
    WorkspaceError,
    captured_input_path,
    captured_input_snapshot_path,
    workspace_policy,
)

RUN_ID = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
RUN_ROOT = f"experiments/example/runs/baseline/{RUN_ID}"


@pytest.mark.parametrize("consumer_name", ("original.npz", "bank.npz", "bank"))
def test_reuse_identity_ignores_the_consumer_filename(consumer_name: str) -> None:
    """Keep the content identity stable when a stored input is renamed."""
    payload = b"saved control program bank"
    reference = SnapshotFileRef(
        path="experiments/producer/artifacts/original.npz",
        sha256=hashlib.sha256(payload).hexdigest(),
        bytes=len(payload),
    )
    artifact = ResolvedSingleFileArtifact(relative_path=consumer_name, file=reference)
    value = VerifiedArtifact(
        data_role=DataRole.TRAIN,
        artifact=artifact,
        files=(VerifiedSnapshotFile(reference=reference, content=payload),),
    )

    identity = verified_input_identity("control_program_bank", value)

    assert identity.input_name == "control_program_bank"
    assert identity.data_role == "train"
    assert len(identity.files) == 1
    assert identity.files[0].relative_path is None
    assert identity.files[0].sha256 == hashlib.sha256(payload).hexdigest()
    assert identity.files[0].bytes == len(payload)


def test_bundle_resolution_sorts_serialized_member_paths(tmp_path: Path) -> None:
    """Order bundle members by their persisted POSIX paths."""
    bundle = tmp_path / "runs/selected/artifacts/train/training"
    hyphenated = bundle / "a-b.bin"
    nested = bundle / "a/b.bin"
    hyphenated.parent.mkdir(parents=True)
    nested.parent.mkdir(parents=True)
    hyphenated.write_bytes(b"hyphenated")
    nested.write_bytes(b"nested")
    declaration = OutputSpec(
        kind="bundle",
        path="runs/selected/artifacts/train/training",
        relative_path="training",
        loader=CallableRef(
            path="loaders.py",
            symbol="load_training",
            sha256="0" * 64,
            bytes=1,
        ),
        data_role=DataRole.TRAIN,
    )

    artifact = _resolve_artifact(tmp_path, declaration, output_path=bundle)

    assert artifact.kind == "bundle"
    assert tuple(member.relative_path for member in artifact.members) == (
        "a-b.bin",
        "a/b.bin",
    )


def test_trusted_source_repositories_reach_run_execution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Forward the caller's explicit trust from the public run entry point."""
    trusted = frozenset({"https://example.com/prior.git"})
    observed: dict[str, object] = {}

    def execute(root: Path, path: Path, **kwargs) -> RunExecutionResult:
        observed.update(root=root, path=path, **kwargs)
        return RunExecutionResult.model_construct()

    monkeypatch.setattr(execution_module, "_run", execute)
    repository_root = Path(__file__).parents[1]

    execution_module.run(
        Path(__file__).resolve(),
        root=repository_root,
        trusted_source_repositories=trusted,
    )

    assert observed["trusted_source_repositories"] == trusted


def test_trusted_source_repositories_reach_retry_execution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Forward the caller's explicit trust from the public retry entry point."""
    trusted = frozenset({"https://example.com/prior.git"})
    observed: dict[str, object] = {}

    def retry(root: Path, path: Path, **kwargs) -> RunExecutionResult:
        observed.update(root=root, path=path, **kwargs)
        return RunExecutionResult.model_construct()

    monkeypatch.setattr(execution_module, "_run", retry)
    repository_root = Path(__file__).parents[1]

    execution_module.retry(
        Path(__file__).resolve(),
        root=repository_root,
        trusted_source_repositories=trusted,
    )

    assert observed["trusted_source_repositories"] == trusted
    assert observed["retry"] is True


def test_trusted_source_repositories_extend_only_the_current_source() -> None:
    """Trust the run source and caller-approved prior-run source only."""
    current = "https://example.com/current.git"
    approved = "https://example.com/approved.git"
    policy = workspace_policy(
        GitSource(repository=current, commit="a" * 40), frozenset({approved})
    )

    assert policy.permits_source(current)
    assert policy.permits_source(approved)
    assert not policy.permits_source("https://example.com/unapproved.git")


@pytest.mark.parametrize(
    ("status", "failure_code", "expected_status"),
    [
        ("succeeded", None, "succeeded"),
        ("failed", "execution_failed", "failed"),
        ("cancelled", "cancelled", "cancelled"),
        ("preempted", "preempted", "failed"),
    ],
)
def test_terminal_record_projects_latest_attempt(
    tmp_path: Path,
    status: AttemptStatus,
    failure_code: AttemptFailureCode | None,
    expected_status: str,
) -> None:
    """Build the terminal projection without executing or loading a stage."""
    snapshot = LocalStageResultSnapshotRef(workspace=tmp_path, commit="a" * 64)
    plan = PlanFile.at(
        sha256="b" * 64,
        bytes=1,
        stored_at=StoredFile(snapshot=snapshot, path="spec.yaml"),
    )
    first = AttemptFile.at(
        sha256="c" * 64,
        bytes=1,
        stored_at=StoredFile(snapshot=snapshot, path="attempts/1/resolved.yaml"),
    )
    latest = AttemptFile.at(
        sha256="d" * 64,
        bytes=1,
        stored_at=StoredFile(snapshot=snapshot, path="attempts/2/resolved.yaml"),
    )
    started = datetime(2026, 9, 13, tzinfo=UTC)
    completed = datetime(2026, 9, 13, 0, 1, tzinfo=UTC)
    finalized = datetime(2026, 9, 13, 0, 2, tzinfo=UTC)
    stage = StageResultRef(
        stage_id="prepare",
        snapshot=snapshot,
        resolved_spec=SnapshotFileRef(
            path="stages/prepare/resolved.yaml", sha256="e" * 64, bytes=1
        ),
    )
    attempt = RunAttempt(
        attempt_id=2,
        purpose="run",
        status=status,
        started_at=started,
        completed_at=completed,
        resolved_stages=(stage,),
        invocations=(),
        journal=JournalFile.at(
            sha256="f" * 64,
            bytes=1,
            stored_at=StoredFile(snapshot=snapshot, path="attempts/2/journal.jsonl"),
        ),
        measurement_files=(),
        log_files=(),
        failure=(
            AttemptFailure(
                code=failure_code,
                stage_id=None,
                message="attempt interrupted",
                occurred_at=completed,
            )
            if failure_code is not None
            else None
        ),
    )

    record = terminal_record(
        plan=plan,
        previous_attempts=(first,),
        attempt=attempt,
        reference=latest,
        completed_at=finalized,
    )

    assert record.spec == plan
    assert record.attempts == (first, latest)
    assert record.status == expected_status
    assert record.successful_attempt_id == (2 if status == "succeeded" else None)
    assert record.completed_at == finalized


def test_failed_attempt_replaces_provisional_document(tmp_path: Path) -> None:
    """Finalize failure bytes at a path used by provisional success evidence."""
    path = tmp_path / RUN_ROOT / "attempts/1/resolved.yaml"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"provisional success\n")
    started = datetime(2026, 9, 13, tzinfo=UTC)
    completed = datetime(2026, 9, 13, 0, 1, tzinfo=UTC)
    journal = JournalFile.at(
        sha256="a" * 64,
        bytes=1,
        stored_at=StoredFile(
            snapshot=LocalStageResultSnapshotRef(workspace=tmp_path, commit="b" * 64),
            path=f"{RUN_ROOT}/attempts/1/journal.jsonl",
        ),
    )
    failed = RunAttempt(
        attempt_id=1,
        purpose="run",
        status="failed",
        started_at=started,
        completed_at=completed,
        resolved_stages=(),
        invocations=(),
        journal=journal,
        measurement_files=(),
        log_files=(),
        failure=AttemptFailure(
            code="verification_failed",
            stage_id="restore",
            message="artifact.loadability: loader invocation failed",
            occurred_at=completed,
        ),
    )

    reference = write_attempt_document(
        tmp_path,
        RUN_ROOT,
        failed,
        "local",
        replace_existing=True,
    )

    recorded = RunAttempt.model_validate(parse_yaml_bytes(path.read_bytes()))
    assert recorded.status == "failed"
    assert recorded.failure == failed.failure
    assert reference.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()


def freeze_protocol_plan(
    root: Path,
    *,
    stages: tuple[tuple[str, DownloadApplication | TrainApplication], ...],
    source: GitSource,
    env: LocalEnvironmentSpec | GCEEnvironmentSpec,
) -> FrozenPlanFiles:
    """Publish an already-constructed protocol plan for execution-focused tests."""
    files: dict[str, bytes] = {}
    references: list[RunStageRef] = []
    for stage_id, spec in stages:
        stage_path = f"{RUN_ROOT}/stages/{stage_id}/spec.yaml"
        raw = serialize_document(spec)
        files[stage_path] = raw
        references.append(
            RunStageRef(
                stage_id=stage_id,
                spec=stage_path,
                sha256=hashlib.sha256(raw).hexdigest(),
                bytes=len(raw),
            )
        )
    run = RunPlan(
        run_id=RUN_ID,
        experiment_id="example",
        variant_id="baseline",
        replicate_id="r1",
        seed=7,
        source=source,
        env=env,
        reproducibility=reproducibility(),
        execution_policy="custom",
        stages=tuple(references),
        estimator=StageArtifactRef(stage_id="train", artifact_name=keys.MODEL),
    )
    run_path = f"{RUN_ROOT}/spec.yaml"
    run_raw = serialize_document(run)
    files[run_path] = run_raw
    store = ArtifactStore(root)
    commit = store.snapshot(files).commit
    paths = tuple(root / path for path in files)
    for path, raw in zip(paths, files.values(), strict=True):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
    return FrozenPlanFiles(
        run=run,
        reference=PlanFile.at(
            sha256=hashlib.sha256(run_raw).hexdigest(),
            bytes=len(run_raw),
            stored_at=StoredFile(
                snapshot=LocalStageResultSnapshotRef(
                    workspace=store.repository_root, commit=commit
                ),
                path=run_path,
            ),
        ),
        files=paths,
    )


@pytest.fixture(autouse=True)
def no_detached_publication_workers(monkeypatch: pytest.MonkeyPatch) -> None:
    """Drain cloud test work explicitly with the in-memory provider."""
    monkeypatch.setattr(
        "viper._offload.start_publication_worker", lambda *args, **kwargs: None
    )


def _drain_native_publication(
    monkeypatch: pytest.MonkeyPatch,
    root: Path,
    provider: InMemoryViperCloudProvider,
    *operations: Path | None,
) -> None:
    """Complete queued test transfers without constructing a live cloud client."""

    def for_target(
        cls: type[ViperCloud], selected_root: Path, target: PublicationTarget
    ) -> ViperCloud:
        assert selected_root == root
        return ViperCloud(root, target.repository, provider=provider)

    monkeypatch.setattr(ViperCloud, "for_target", classmethod(for_target))
    for _ in range(2):
        drain_once(root)
    for operation in operations:
        assert operation is not None
        assert publication_status(operation).status == "complete"


@pytest.fixture
def http_bodies() -> dict[str, bytes]:
    """Provide a mutable response body for acquisition-replay tests."""
    return {"/prior": b"prior"}


@pytest.fixture
def http_source(
    request: pytest.FixtureRequest, http_bodies: dict[str, bytes]
) -> Iterator[tuple[str, int]]:
    """Serve the deterministic bodies selected by each test."""
    bodies = getattr(request, "param", http_bodies)

    class Handler(BaseHTTPRequestHandler):
        """Return the deterministic HTTP exchange used by the acceptance run."""

        def do_GET(self) -> None:
            """Redirect the initial request and serve the selected body."""
            if self.path == "/redirect":
                self.send_response(302)
                self.send_header("Location", "/prior")
                self.end_headers()
                return
            if self.path in bodies:
                body = bodies[self.path]
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_error(404)

        def log_message(self, format: str, *args: object) -> None:
            """Suppress HTTP server logs inside the acceptance output."""

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield "127.0.0.1", server.server_port
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def test_local_fetcher_dispatches_hugging_face_inputs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Retrieve a Hugging Face input through its declared remote backend."""
    reference = StoredFile(
        snapshot=HuggingFaceStageResultSnapshotRef(
            repository="example/dataset", commit="a" * 40, repo_type="dataset"
        ),
        path="data.bin",
    )

    class _Remote:
        """Expose the cloud listing and verified streamed-download interfaces."""

        provider = Mock(spec=ViperCloudProvider)

        def list_files(
            self, snapshot: HuggingFaceStageResultSnapshotRef
        ) -> tuple[SnapshotFileRef, ...]:
            """Return the complete immutable inventory for this remote snapshot."""
            assert snapshot.repository == reference.snapshot.repository
            assert snapshot.commit == reference.snapshot.commit
            return (snapshot_file(reference.path, b"remote bytes"),)

        def fetch_to_path(self, resolved: ResolvedFileRef, destination: Path) -> Path:
            """Write and verify the exact file selected by the caller."""
            assert resolved.stored_at == reference
            raw = b"remote bytes"
            assert resolved.bytes == len(raw)
            assert resolved.sha256 == hashlib.sha256(raw).hexdigest()
            destination.write_bytes(raw)
            return destination

    monkeypatch.setattr(
        ViperCloud,
        "for_reference",
        classmethod(lambda cls, root, location: _Remote()),
    )
    fetcher = RunFetcher(
        tmp_path,
        ArtifactStore(tmp_path),
        REPOSITORY,
    )

    assert fetcher(reference) == b"remote bytes"


def test_retry_recovers_abandoned_and_verification_failed_attempts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Recover a lost coordinator and reuse work rejected at terminal verification."""
    root = tmp_path / "project"
    frozen = _freeze_retry_plan(root)
    (root / "embed_failures_remaining.txt").write_text("0\n", encoding="utf-8")
    orphan = AttemptWorkspace.create(root / ".viper/workspaces", frozen.run.run_id, 1)
    journal = DurableJournal(orphan.control / "journal.jsonl")
    journal.append(
        "allocated",
        "attempt allocated",
        recorded_at=datetime.now(UTC),
        details={"purpose": "run", "plan": frozen.reference.model_dump(mode="json")},
    )
    journal.append(
        "preflighting",
        "coordinator exited during preflight",
        recorded_at=datetime.now(UTC),
    )
    with pytest.raises(RunAdmissionError) as admission:
        execute_run(frozen.files[-1], root=root)
    assert admission.value.reason == "history_exists"

    def reject_terminal_result(resolved_run, *args, **kwargs):
        """Fail final verification after real stages have published their evidence."""
        if resolved_run.status == "succeeded":
            raise VerificationError("planned terminal verification failure")
        return verify_run_result(resolved_run, *args, **kwargs)

    with monkeypatch.context() as context:
        context.setattr(
            "viper.execution._attempt.verify_run_result", reject_terminal_result
        )
        with pytest.raises(RunError, match="attempt 2 failed") as rejected:
            execute_retry(frozen.files[-1], root=root)
    failed = rejected.value.result
    assert failed is not None
    store = ArtifactStore(root)
    fetcher = RunFetcher(root, store, REPOSITORY)
    attempts = tuple(
        read_attempt_reference(reference, frozen.run, fetcher=fetcher)
        for reference in failed.record.attempts
    )
    assert [attempt.attempt_id for attempt in attempts] == [1, 2]
    assert [attempt.failure.code for attempt in attempts if attempt.failure] == [
        "coordinator_lost",
        "verification_failed",
    ]
    assert failed.latest_attempt.failure is not None
    assert (
        failed.latest_attempt.failure.message == "planned terminal verification failure"
    )
    assert len(failed.latest_attempt.resolved_stages) == 2
    persisted = RunAttempt.model_validate(
        parse_yaml_bytes((failed.path.parent / "attempts/2/resolved.yaml").read_bytes())
    )
    assert persisted.status == "failed"
    assert persisted.failure == failed.latest_attempt.failure

    recovered = execute_retry(frozen.files[-1], root=root)
    verified = verify_run_result(
        recovered.record,
        policy=VerificationPolicy(trusted_source_repositories=frozenset({REPOSITORY})),
        fetcher=fetcher,
    )
    assert recovered.status == "succeeded"
    assert [attempt.attempt_id for attempt in verified.attempts] == [1, 2, 3]
    assert set(verified.reuse) == {"prepare", "embed"}
    assert all(
        receipt.source_attempt == failed.record.attempts[-1]
        for receipt in verified.reuse.values()
    )
    assert (root / "build_calls.txt").read_text(encoding="utf-8") == "1\n"
    assert (root / "embed_calls.txt").read_text(encoding="utf-8") == "1\n"


def test_train_stage_captures_local_external_input(
    tmp_path: Path,
) -> None:
    """Execute source-frozen stages through immutable local publication."""
    root = tmp_path / "project"
    root.mkdir()
    run_git(root, "init", "--quiet")
    run_git(root, "config", "user.email", "viper@example.com")
    run_git(root, "config", "user.name", "VIPER Test")
    run_git(root, "remote", "add", "origin", REPOSITORY)

    train_config = config.TrainConfig.model_validate(
        {"epochs": 1, "batch_size": 1, "learning_rate": 0.1}
    )
    metric_source = (
        b"from viper.metrics import metric\n\n"
        b"@metric\n"
        b"def parameter_bytes(model, prior, *, config):\n"
        b"    assert config.unit == 'bytes'\n"
        b"    return float(len(model.read_bytes()) + len(prior.read_bytes()))\n"
    )
    stateful_metric_source = (
        b"from viper.metrics import StatefulMetric, metric\n\n"
        b"@metric\n"
        b"class EpochMean(StatefulMetric):\n"
        b"    def __init__(self, *, config):\n"
        b"        assert config.window == 2\n"
        b"        self.values = []\n"
        b"    def update(self, value):\n"
        b"        self.values.append(float(value))\n"
        b"    def compute(self):\n"
        b"        return sum(self.values) / len(self.values)\n"
    )
    parameter_bytes = MetricSpec(
        signature=metric_signature("model", "prior", keyword_only=("config",)),
        config_type=config.type_ref(config.MetricConfig),
        metric_id="parameter_bytes",
        implementation=CallableRef(
            path="project/metrics/parameter_bytes.py",
            symbol="parameter_bytes",
            sha256=hashlib.sha256(metric_source).hexdigest(),
            bytes=len(metric_source),
        ),
        config=config.MetricConfig.model_validate({"unit": "bytes"}),
        mode="stateless",
        dependencies=(
            MetricDependency(
                source="artifact",
                name=keys.MODEL,
                data_role=DataRole.TRAIN,
            ),
            MetricDependency(source="input", name="prior", data_role=DataRole.TRAIN),
        ),
        comparator=FloatComparator(),
    )
    epoch_mean = MetricSpec(
        signature="stateful",
        config_type=config.type_ref(config.MetricConfig),
        metric_id="epoch_mean",
        implementation=CallableRef(
            path="project/metrics/epoch_mean.py",
            symbol="EpochMean",
            sha256=hashlib.sha256(stateful_metric_source).hexdigest(),
            bytes=len(stateful_metric_source),
        ),
        config=config.MetricConfig.model_validate({"window": 2}),
        mode="stateful",
    )
    experiment = ExperimentSpec(
        experiment_id="example",
        factors=(),
        variant_ids=("baseline",),
        replicates=(("r1", 7),),
        metrics=(parameter_bytes, epoch_mean),
    )
    variant = VariantSpec(
        experiment_id="example",
        variant_id="baseline",
        levels={},
        config_digests={"train": stage_config_sha256("train", train_config)},
    )
    source_files = {
        "viper.toml": (
            b'[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
        ),
        "environment.yml": b"name: viper-test\n",
        "project/loaders/bytes_file.py": (
            b"def load(path):\n    return path.read_bytes()\n"
        ),
        "project/loaders/resume_state.py": (
            "def load(path):\n"
            f"    return {resume_state().model_dump(mode='python')!r}\n"
        ).encode(),
        "project/metrics/parameter_bytes.py": metric_source,
        "project/metrics/epoch_mean.py": stateful_metric_source,
        "project/config/train.py": (
            b"from pydantic import Field\n"
            b"from viper import config\n\n"
            b"class TinyTrainConfig(config.TrainConfig):\n"
            b"    epochs: int = Field(gt=0)\n"
            b"    batch_size: int = Field(gt=0)\n"
            b"    learning_rate: float = Field(gt=0)\n"
        ),
        "jobs/train.py": (
            b"from project.config.train import TinyTrainConfig\n"
            b"from project.metrics.epoch_mean import EpochMean\n"
            b"from viper.stages import train\n\n"
            b"@train(config=TinyTrainConfig)\n"
            b"def train(context):\n"
            b"    assert context.config.epochs == 1\n"
            b"    assert context.config.batch_size == 1\n"
            b"    assert context.config.learning_rate == 0.1\n"
            b"    assert context.inputs['prior'].read_bytes() == b'prior'\n"
            b"    context.outputs['model'].parent.mkdir(\n"
            b"        parents=True, exist_ok=True\n"
            b"    )\n"
            b"    context.outputs['model'].write_bytes(b'parameters')\n"
            b"    context.outputs['resume_state'].write_bytes(b'resume')\n"
            b"    live_metric = context.metrics[EpochMean]\n"
            b"    live_metric.update(1.0)\n"
            b"    live_metric.update(3.0)\n"
            b"    live_metric.evaluate(epoch=0, step=1)\n"
        ),
        "inputs/raw/prior.bin": b"prior",
        "experiments/example/spec.yaml": serialize_document(experiment),
        "experiments/example/variants/baseline/spec.yaml": serialize_document(variant),
    }
    for relative_path, raw in source_files.items():
        path = root / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
    run_git(root, "add", ".")
    run_git(root, "commit", "--quiet", "-m", "source")
    source_commit = run_git(root, "rev-parse", "HEAD")

    source = GitSource.model_validate(
        {"repository": REPOSITORY, "commit": source_commit}
    )
    lockfile = GitFileRef.model_validate(
        {
            "repository": REPOSITORY,
            "commit": source_commit,
            "path": "environment.yml",
        }
    )
    if os.environ.get("VIPER_LIVE_GCE") == "1":
        environment = GCEEnvironmentSpec(
            provisioning=observe_gce_provisioning(),
            machine_type="g2-standard-12",
            compute=CUDAComputeSpec(model="NVIDIA L4", count=1),
            lockfile=lockfile,
            python_env=python_environment(),
        )
    else:
        environment = LocalEnvironmentSpec(
            lockfile=lockfile,
            python_env=python_environment(),
        )

    train = TrainApplication(
        implementation=StageImplementationRef(
            path="jobs/train.py",
            symbol="train",
            sha256=hashlib.sha256(source_files["jobs/train.py"]).hexdigest(),
            bytes=len(source_files["jobs/train.py"]),
            dependencies=(
                SnapshotFileRef(
                    path=epoch_mean.implementation.path,
                    sha256=epoch_mean.implementation.sha256,
                    bytes=epoch_mean.implementation.bytes,
                ),
            ),
        ),
        config_type=ConfigTypeRef(
            owner="workspace",
            path="project/config/train.py",
            symbol="TinyTrainConfig",
            sha256=hashlib.sha256(source_files["project/config/train.py"]).hexdigest(),
            bytes=len(source_files["project/config/train.py"]),
        ),
        metric_ids=("parameter_bytes", "epoch_mean"),
        objective=MetricObjectiveSpec(
            metric_id="epoch_mean",
            direction="min",
        ),
        inputs={
            "prior": ExternalInputRef(
                source="inputs/raw/prior.bin",
                data_role=DataRole.TRAIN,
            )
        },
        config=train_config,
        file_access="declared",
        outputs={  # pyright: ignore[reportArgumentType]
            keys.MODEL: OutputSpec(
                path=f"{RUN_ROOT}/artifacts/train/model/model.bin",
                relative_path="model.bin",
                loader=CallableRef(
                    path="project/loaders/bytes_file.py",
                    symbol="load",
                    sha256=hashlib.sha256(
                        source_files["project/loaders/bytes_file.py"]
                    ).hexdigest(),
                    bytes=len(source_files["project/loaders/bytes_file.py"]),
                ),
                data_role=DataRole.TRAIN,
            ),
            keys.RESUME_STATE: OutputSpec(
                path=f"{RUN_ROOT}/artifacts/train/resume_state/resume_state.bin",
                relative_path="resume_state.bin",
                loader=CallableRef(
                    path="project/loaders/resume_state.py",
                    symbol="load",
                    sha256=hashlib.sha256(
                        source_files["project/loaders/resume_state.py"]
                    ).hexdigest(),
                    bytes=len(source_files["project/loaders/resume_state.py"]),
                ),
                data_role=DataRole.TRAIN,
            ),
        },
    )
    frozen = freeze_protocol_plan(
        root,
        stages=(("train", train),),
        source=source,
        env=environment,
    )
    run_git(root, "add", "experiments/example/runs")
    run_git(root, "commit", "--quiet", "-m", "plan")

    result = execute_run(frozen.files[-1], root=root)

    assert result.status == result.record.status == "succeeded"
    store = ArtifactStore(root)
    verified = verify_run_result(
        result.record,
        policy=VerificationPolicy(trusted_source_repositories=frozenset({REPOSITORY})),
        fetcher=RunFetcher(root, store, REPOSITORY),
    )

    resolved_train = verified.resolved_stages["train"]
    assert isinstance(resolved_train, ComputationResult)
    assert resolved_train.kind == "train"
    assert resolved_train.artifacts[keys.MODEL].relative_path == "model.bin"
    assert (
        resolved_train.artifacts[keys.RESUME_STATE].relative_path == "resume_state.bin"
    )
    resolved_input = resolved_train.inputs["prior"]

    assert isinstance(resolved_input, ResolvedExternalInputRef)
    expected_runtime_path = captured_input_path(
        run_id=RUN_ID,
        attempt_id=verified.attempts[-1].attempt_id,
        stage_id="train",
        input_name="prior",
        source_path="inputs/raw/prior.bin",
    )
    expected_snapshot_path = captured_input_snapshot_path(
        stage_id="train",
        input_name="prior",
        source_path="inputs/raw/prior.bin",
    )
    assert resolved_input.file.path == expected_snapshot_path
    train_stage_ref = next(
        reference
        for reference in verified.attempts[-1].resolved_stages
        if reference.stage_id == "train"
    )
    assert isinstance(train_stage_ref.snapshot, LocalStageResultSnapshotRef)
    verified_capture = verified.inputs["train"]["prior"]
    assert len(verified_capture.references) == 1
    expected_capture = verified_capture.references[0]
    assert expected_capture.stored_at == StoredFile(
        snapshot=LocalStageResultSnapshotRef(
            workspace=root,
            store=train_stage_ref.snapshot.store,
            commit=train_stage_ref.snapshot.commit,
        ),
        path=expected_snapshot_path,
    )
    assert expected_capture.sha256 == resolved_input.file.sha256
    assert next(
        recorded_value(row)
        for row in verified.measurements
        if row.fields[0][0] == "parameter_bytes"
    ) == float(len(b"parameters") + len(b"prior"))
    assert (
        store.read(
            StoredFile(
                snapshot=LocalStageResultSnapshotRef(
                    workspace=root,
                    store=train_stage_ref.snapshot.store,
                    commit=train_stage_ref.snapshot.commit,
                ),
                path=expected_snapshot_path,
            )
        )
        == b"prior"
    )
    assert not (
        root
        / train_stage_ref.snapshot.store
        / train_stage_ref.snapshot.commit
        / ".viper"
    ).exists()
    invocation = StageInvocationReceipt.model_validate(
        parse_yaml_bytes(store.read(verified.attempts[-1].invocations[-1].stored_at))
    )
    assert invocation.file_access is not None
    assert invocation.file_access.reads == (expected_runtime_path,)
    assert invocation.file_access.writes == (
        f"{RUN_ROOT}/artifacts/train/model/model.bin",
        f"{RUN_ROOT}/artifacts/train/resume_state/resume_state.bin",
        f"{RUN_ROOT}/attempts/1/measurements/train.epoch_mean.jsonl",
    )


def test_local_input_is_captured_by_attempt(tmp_path: Path) -> None:
    """Copy one declared source to its canonical attempt-owned path."""
    root = tmp_path / "project"
    source = root / "inputs/raw/dataset.bin"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"dataset")
    workspace = AttemptWorkspace.create(root / ".viper/workspaces", RUN_ID, 1)
    declared = ExternalInputRef(
        source="inputs/raw/dataset.bin",
        data_role=DataRole.TRAIN,
    )

    resolved, captured = capture_external_input(
        root,
        workspace,
        run_id=RUN_ID,
        attempt_id=1,
        stage_id="train",
        input_name="dataset",
        input_ref=declared,
    )

    expected = captured_input_path(
        run_id=RUN_ID,
        attempt_id=1,
        stage_id="train",
        input_name="dataset",
        source_path=declared.source,
    )
    assert captured == root / expected
    assert captured.read_bytes() == b"dataset"
    assert resolved.source == declared.source
    assert resolved.file.path == captured_input_snapshot_path(
        stage_id="train",
        input_name="dataset",
        source_path=declared.source,
    )
    assert resolved.file.sha256 == hashlib.sha256(b"dataset").hexdigest()
    assert resolved.file.bytes == len(b"dataset")


def test_stored_input_reuses_verified_local_payload(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Share a verified prior-run file without another input payload copy."""
    root = tmp_path / "project"
    root.mkdir()
    pointer_raw = b"pointer"
    pointer_reference = PointerFile.model_construct(
        kind="artifact_pointer",
        sha256=hashlib.sha256(pointer_raw).hexdigest(),
        bytes=len(pointer_raw),
        stored_at=StoredFile.model_construct(
            path=(
                f".viper/pointers/{'a' * 64}/predict/raw_gene_predictions.pointer.yaml"
            )
        ),
    )
    stage = TrainApplication.model_construct(
        file_access="declared",
        inputs={
            "reference_predictions": StoredInputRef.model_construct(
                pointer=pointer_reference,
                path="inputs/parity/historical_predictions.npz",
                data_role=DataRole.TRAIN,
                materialization="attempt_workspace",
            ),
            "reference_predictions_copy": StoredInputRef.model_construct(
                pointer=pointer_reference,
                path="inputs/parity/historical_predictions_copy.npz",
                data_role=DataRole.TRAIN,
                materialization="attempt_workspace",
            ),
        },
    )
    snapshot = SnapshotFileRef(
        path="artifact-store/predictions.npz",
        sha256=hashlib.sha256(b"predictions").hexdigest(),
        bytes=len(b"predictions"),
    )
    cached_predictions = root / ".viper/store/objects/predictions"
    cached_predictions.parent.mkdir(parents=True)
    cached_predictions.write_bytes(b"predictions")
    verified = VerifiedArtifact(
        artifact=ResolvedSingleFileArtifact(
            relative_path="historical_predictions.npz",
            file=snapshot,
        ),
        files=(
            VerifiedSnapshotFile(
                reference=snapshot,
                local_path=cached_predictions,
            ),
        ),
        data_role=DataRole.TRAIN,
    )
    producer_run = RunFile.model_construct(
        kind="resolved_run", sha256="b" * 64, bytes=1
    )
    monkeypatch.setattr(
        "viper.execution._materialization.parse_yaml_bytes",
        lambda raw: ArtifactPointer.model_construct(
            run=producer_run,
            artifact=StageArtifactRef(
                stage_id="predict", artifact_name="raw_gene_predictions"
            ),
        ),
    )
    verified_runs = []
    monkeypatch.setattr(
        "viper.execution._materialization.verify_pointer_producer",
        lambda *args, **kwargs: verified_runs.append(object()) or object(),
    )
    monkeypatch.setattr(
        "viper.execution._materialization.verify_producer_artifact",
        lambda *args, **kwargs: (
            StageResultRef.model_construct(
                stage_id="predict",
                snapshot=LocalStageResultSnapshotRef.model_construct(),
                resolved_spec=snapshot,
            ),
            verified,
        ),
    )
    workspace = AttemptWorkspace.create(root / ".viper/workspaces", RUN_ID, 2)

    class Fetcher:
        """Supply the resolved pointer through the verified-read interface."""

        def __call__(self, location: object) -> bytes:
            return pointer_raw

        def read(self, reference: object) -> bytes:
            return pointer_raw

    _, paths, _, _, _ = resolve_inputs(
        root,
        workspace,
        RUN_ID,
        2,
        "evaluate",
        stage,
        {},
        {},
        {},
        Fetcher(),  # type: ignore[arg-type]
        VerificationPolicy(trusted_source_repositories=frozenset()),
    )

    assert paths["reference_predictions"] == cached_predictions
    assert paths["reference_predictions_copy"] == cached_predictions
    assert paths["reference_predictions"].read_bytes() == b"predictions"
    assert paths["reference_predictions"].samefile(cached_predictions)
    assert paths["reference_predictions_copy"].read_bytes() == b"predictions"
    assert paths["reference_predictions_copy"].samefile(cached_predictions)
    assert len(verified_runs) == 1
    assert not any(workspace.inputs.rglob("*.npz"))
    assert not (root / "inputs/parity/historical_predictions.npz").exists()


def test_future_input_materializes_verified_producer_snapshot(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Restore a prior-stage artifact when its worker checkout is already gone."""
    root = tmp_path / "project"
    root.mkdir()
    workspace = AttemptWorkspace.create(root / ".viper/workspaces", RUN_ID, 1)
    artifact_path = "experiments/example/runs/base/run/artifacts/build/data/data.bin"
    artifact_file = SnapshotFileRef(
        path=artifact_path,
        sha256=hashlib.sha256(b"rebuilt").hexdigest(),
        bytes=len(b"rebuilt"),
    )
    artifact = ResolvedSingleFileArtifact(
        relative_path="data.bin",
        file=artifact_file,
    )
    verified = VerifiedArtifact(
        artifact=artifact,
        files=(VerifiedSnapshotFile(reference=artifact_file, content=b"rebuilt"),),
        data_role=DataRole.TRAIN,
    )
    producer = StageResultRef.model_construct(
        stage_id="build",
        snapshot=LocalStageResultSnapshotRef.model_construct(),
        resolved_spec=artifact_file,
    )
    stage = TrainApplication.model_construct(
        file_access="declared",
        inputs={
            "data": StageArtifactRef(stage_id="build", artifact_name="data"),
        },
    )
    producer_spec = SimpleNamespace(
        outputs={
            "data": OutputSpec.model_construct(
                path=artifact_path,
                data_role=DataRole.TRAIN,
            )
        }
    )
    producer_result = SimpleNamespace(artifacts={"data": artifact})
    monkeypatch.setattr(
        "viper.execution._materialization.verify_snapshot_artifact",
        lambda *args, **kwargs: verified,
    )

    _, paths, _, _, _ = resolve_inputs(
        root,
        workspace,
        RUN_ID,
        1,
        "train",
        stage,
        {"build": producer},
        {"build": producer_result},  # type: ignore[dict-item]
        {"build": producer_spec},  # type: ignore[dict-item]
        SimpleNamespace(),  # type: ignore[arg-type]
        VerificationPolicy(trusted_source_repositories=frozenset()),
    )

    assert paths["data"] == root / artifact_path
    assert paths["data"].read_bytes() == b"rebuilt"


def test_stage_does_not_materialize_unused_bound_input(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Bind both exact producer values, but restore only the opened value."""
    store = ArtifactStore(tmp_path)
    snapshot = store.snapshot(
        {
            "artifacts/build/used.bin": b"used",
            "artifacts/build/unused.bin": b"unused",
            "stages/build/resolved.yaml": b"receipt",
        }
    )
    members = {file.path: file for file in store.snapshot_files(snapshot)}
    producer = StageResultRef(
        stage_id="build",
        snapshot=snapshot,
        resolved_spec=members["stages/build/resolved.yaml"],
    )
    names = ("used", "unused")
    artifacts = {
        name: ResolvedSingleFileArtifact(
            relative_path=f"{name}.bin",
            file=members[f"artifacts/build/{name}.bin"],
        )
        for name in names
    }
    missing = resolve_snapshot_file_ref(snapshot, artifacts["unused"].file)
    store.resolve(missing).unlink()
    stage = TrainApplication.model_construct(
        inputs={
            name: StageArtifactRef(stage_id="build", artifact_name=name)
            for name in names
        },
        file_access="unrestricted",
    )
    spec = SimpleNamespace(
        outputs={
            name: OutputSpec.model_construct(
                path=artifact.file.path, data_role=DataRole.TRAIN
            )
            for name, artifact in artifacts.items()
        }
    )
    workspace = AttemptWorkspace.create(tmp_path / ".viper/workspaces", RUN_ID, 1)
    with RunFetcher(tmp_path, store, REPOSITORY) as fetcher:
        observed = Mock(wraps=fetcher.path)
        monkeypatch.setattr(fetcher, "path", observed)
        _, paths, _, references, identities = resolve_inputs(
            tmp_path,
            workspace,
            RUN_ID,
            1,
            "train",
            stage,
            {"build": producer},
            {"build": SimpleNamespace(artifacts=artifacts)},  # type: ignore[dict-item]
            {"build": spec},  # type: ignore[dict-item]
            fetcher,
            VerificationPolicy(trusted_source_repositories=frozenset()),
        )
        assert not paths
        assert set(references) == set(names)
        values = {
            identity.input_name: reference_object(
                identity.files,
                tuple((ref, None) for ref in references[identity.input_name]),
                fetcher.open,
            )
            for identity in identities
        }
        observed.assert_not_called()
        used = values["used"]
        unused = values["unused"]
        assert isinstance(used, _FileObject)
        assert isinstance(unused, _FileObject)
        assert used.read_bytes() == b"used"
        observed.assert_called_once_with(references["used"][0])
        with pytest.raises(LocalStoreError, match="unavailable"):
            unused.read_bytes()


def test_local_input_rejects_symlink_escape(tmp_path: Path) -> None:
    """Reject a declared source link before VIPER reads outside bytes."""
    root = tmp_path / "project"
    source = root / "inputs/raw/dataset.bin"
    source.parent.mkdir(parents=True)
    outside = tmp_path / "outside.bin"
    outside.write_bytes(b"outside")
    source.symlink_to(outside)
    workspace = AttemptWorkspace.create(root / ".viper/workspaces", RUN_ID, 1)

    with pytest.raises(RunError, match="input.local.capture"):
        capture_external_input(
            root,
            workspace,
            run_id=RUN_ID,
            attempt_id=1,
            stage_id="train",
            input_name="dataset",
            input_ref=ExternalInputRef(
                source="inputs/raw/dataset.bin",
                data_role=DataRole.TRAIN,
            ),
        )


def test_local_input_mutation_fails_attempt(tmp_path: Path) -> None:
    """Reject a captured input whose bytes change during stage execution."""
    root = tmp_path / "project"
    source = root / "inputs/raw/dataset.bin"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"dataset")
    workspace = AttemptWorkspace.create(root / ".viper/workspaces", RUN_ID, 1)
    resolved, captured = capture_external_input(
        root,
        workspace,
        run_id=RUN_ID,
        attempt_id=1,
        stage_id="train",
        input_name="dataset",
        input_ref=ExternalInputRef(
            source="inputs/raw/dataset.bin",
            data_role=DataRole.TRAIN,
        ),
    )
    captured.write_bytes(b"changed")

    with pytest.raises(RunError, match="input.local.identity"):
        verify_captured_inputs({"dataset": resolved.file}, {"dataset": captured})


def test_download_source_closure_runs_before_reuse_or_stage_process() -> None:
    """Keep source closure on the fail-fast path before any consumer execution."""
    source = inspect.getsource(execute_attempt)
    tree = ast.parse(source)
    call_lines: dict[str, list[int]] = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Name):
            call_lines.setdefault(node.func.id, []).append(node.lineno)

    resolution = min(call_lines["resolve_inputs"])
    closure = min(call_lines["verify_download_source_closure"])
    reuse = min(call_lines["reuse_stage"])
    process = min(call_lines["execute_stage_process"])

    assert resolution < closure < reuse < process


def test_run_many_retains_one_result_per_plan(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Bound active runs and preserve success, failure, and skip positions."""
    (tmp_path / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
    )
    trusted = frozenset({"https://example.com/approved"})

    def admit(root, spec, *, stages, trusted_source_repositories):
        assert trusted_source_repositories == trusted
        assert stages == {}

    monkeypatch.setattr(_batch, "enroll_plan_inputs", admit)
    plan = PlanFile.model_construct(
        kind="run_spec",
    )
    monkeypatch.setattr(_batch, "_check_batch_plan", lambda *args: (plan, {}))
    paths = tuple(tmp_path / f"{name}.yaml" for name in ("first", "second", "third"))
    run_ids = (
        "01ARZ3NDEKTSV4RRFFQ69G5FAV",
        "01ARZ3NDEKTSV4RRFFQ69G5FAW",
        "01ARZ3NDEKTSV4RRFFQ69G5FAX",
    )
    specs = {
        path: RunPlan.model_construct(
            run_id=run_id,
            variant_id="baseline",
            replicate_id=f"replicate_{index}",
        )
        for index, (path, run_id) in enumerate(zip(paths, run_ids, strict=True), 1)
    }
    monkeypatch.setattr(
        _batch,
        "_load_run_spec",
        lambda root, path: (path, specs[path]),
    )
    lock = threading.Lock()
    active = 0
    maximum = 0

    def execute(root: Path, path: Path, **kwargs) -> RunExecutionResult:
        nonlocal active, maximum
        assert kwargs["plan"] is plan
        assert kwargs["trusted_source_repositories"] == trusted
        with lock:
            active += 1
            maximum = max(maximum, active)
        time.sleep(0.02 if path == paths[0] else 0.01)
        with lock:
            active -= 1
        if path == paths[1]:
            raise RunError("planned failure")
        return RunExecutionResult.model_construct(
            path=path.with_suffix(".resolved.yaml"),
            journal_path=path.with_suffix(".jsonl"),
        )

    monkeypatch.setattr(_batch, "execute_run", execute)

    continued = _batch.run_many(
        tmp_path, paths, max_concurrency=2, trusted_source_repositories=trusted
    )
    assert maximum == 2
    assert tuple(item.status for item in continued.runs) == (
        "succeeded",
        "failed",
        "succeeded",
    )
    assert tuple(item.run_spec_path for item in continued.runs) == paths

    stopped = _batch.run_many(
        tmp_path,
        paths,
        max_concurrency=1,
        stop_on_failure=True,
        trusted_source_repositories=trusted,
    )
    assert tuple(item.status for item in stopped.runs) == (
        "succeeded",
        "failed",
        "skipped",
    )

    # Hold the first run open until the scheduler has observed the second's failure.
    started = threading.Event()
    release = threading.Event()
    executed: list[Path] = []
    wait_for_completion = _batch.wait
    waits = 0

    def wait_with_release(futures, **kwargs):
        """Finish the active run only after the scheduler has handled failure."""
        nonlocal waits
        waits += 1
        if waits == 2:
            release.set()
        return wait_for_completion(futures, **kwargs)

    def execute_with_pending_run(
        root: Path, path: Path, **kwargs
    ) -> RunExecutionResult:
        """Keep one run active while its concurrent sibling fails."""
        executed.append(path)
        if path == paths[0]:
            started.set()
            assert release.wait(timeout=10)
        elif path == paths[1]:
            assert started.wait(timeout=10)
            raise RunError("planned concurrent failure")
        return RunExecutionResult.model_construct(
            path=path.with_suffix(".resolved.yaml")
        )

    monkeypatch.setattr(_batch, "wait", wait_with_release)
    monkeypatch.setattr(_batch, "execute_run", execute_with_pending_run)
    concurrent_stop = _batch.run_many(
        tmp_path,
        paths,
        max_concurrency=2,
        stop_on_failure=True,
        trusted_source_repositories=trusted,
    )
    assert tuple(item.status for item in concurrent_stop.runs) == (
        "succeeded",
        "failed",
        "skipped",
    )
    assert paths[2] not in executed


def _freeze_retry_plan(
    root: Path,
    *,
    download_rooted: bool = False,
    numeric_model: bool = False,
    cloud_native: bool = False,
    download_source: tuple[str, int] | None = None,
    unpinned_download: bool = False,
    stored_prior: Artifact | None = None,
) -> FrozenPlanFiles:
    """Freeze a retry graph with an optional HTTP Download root."""
    root.mkdir(exist_ok=True)
    run_git(root, "init", "--quiet")
    run_git(root, "config", "user.email", "viper@example.com")
    run_git(root, "config", "user.name", "VIPER Test")
    run_git(root, "remote", "add", "origin", REPOSITORY)
    source = root / "project/retry_pipeline.py"
    source.parent.mkdir()
    feature_bytes = b'{"weight": 2.0}' if numeric_model else b"features"
    loader = "json.loads(path.read_text())" if numeric_model else "path.read_bytes()"
    source.write_text(
        "import json\n"
        "from hashlib import sha256\n"
        "from pathlib import Path\n"
        "from viper import config\n"
        "from viper.stages import StageContext, build, embed\n\n"
        "def record_path(name, path):\n"
        "    Path(name).write_text(\n"
        "        path.resolve().relative_to(Path.cwd().resolve()).as_posix(),\n"
        "        encoding='utf-8',\n"
        "    )\n\n"
        "@build(config=config.BuildConfig)\n"
        "def prepare(context: StageContext[config.BuildConfig]):\n"
        "    print('prepare completed work', flush=True)\n"
        "    marker = Path('build_calls.txt')\n"
        "    prior = marker.read_text() if marker.exists() else ''\n"
        "    marker.write_text(prior + '1\\n')\n"
        "    target = context.outputs['features']\n"
        "    record_path('prepare_features_output_path.txt', target)\n"
        "    target.parent.mkdir(parents=True, exist_ok=True)\n"
        f"    target.write_bytes({feature_bytes!r})\n\n"
        "@embed(config=config.EmbedConfig)\n"
        "def encode(context: StageContext[config.EmbedConfig]):\n"
        "    marker = Path('embed_calls.txt')\n"
        "    prior = marker.read_text() if marker.exists() else ''\n"
        "    marker.write_text(prior + '1\\n')\n"
        "    budget = Path('embed_failures_remaining.txt')\n"
        "    remaining = int(budget.read_text()) if budget.exists() else 1\n"
        "    if remaining > 0:\n"
        "        budget.write_text(f'{remaining - 1}\\n')\n"
        "        raise RuntimeError('planned transient failure')\n"
        "    target = context.outputs['embedding']\n"
        "    value = context.inputs['features']\n"
        "    assert not hasattr(value, 'path')\n"
        "    assert not hasattr(value, 'identity')\n"
        "    Path('encode_features_input_sha256.txt').write_text(\n"
        "        sha256(value.read_bytes()).hexdigest(), encoding='utf-8'\n"
        "    )\n"
        "    record_path('encode_embedding_output_path.txt', target)\n"
        "    target.parent.mkdir(parents=True, exist_ok=True)\n"
        "    target.write_bytes(context.inputs['features'].read_bytes())\n\n"
        "def load(path):\n"
        f"    return {loader}\n\n"
        "def load_state(path):\n"
        f"    return {resume_state().model_dump(mode='python')!r}\n",
        encoding="utf-8",
    )
    (root / "environment.yml").write_text("name: viper-test\n", encoding="utf-8")
    storage = (
        '[storage]\ndestination = "viper://machina/models"\n'
        '[viper_cloud]\nprovider = "gcs"\nbucket = "test-bucket"\n'
        if cloud_native
        else '[storage]\ndestination = "local"\n'
    )
    (root / "viper.toml").write_text(
        f"[workspace]\nschema_version = 2\n{storage}",
        encoding="utf-8",
    )
    run_git(root, "add", ".")
    run_git(root, "commit", "--quiet", "-m", "source")
    source_commit = run_git(root, "rev-parse", "HEAD")

    module_spec = importlib.util.spec_from_file_location(
        f"retry_pipeline_{root.parent.name}", source
    )
    assert module_spec is not None and module_spec.loader is not None
    module = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(module)
    downloaded = None
    if download_source is not None:
        host, port = download_source
        request = http_request(url=f"http://{host}:{port}/prior", body=b"prior")
        if unpinned_download:
            request = request.model_copy(
                update={"expected_body_sha256": None, "expected_body_bytes": None}
            )
        downloaded = download(
            inputs={"prior": request},
            outputs={
                "prior": output(
                    relative_path="prior.bin",
                    loader=module.load,
                    data_role=DataRole.TRAIN,
                )
            },
            policy=http_policy(hosts=frozenset({host}), ports=frozenset({port})),
        )
    prepared = stage(
        module.prepare,
        inputs=(
            (input("prior", source=stored_prior, path="inputs/raw/prior.bin"),)
            if stored_prior is not None
            else {}
            if downloaded is None
            else {"prior": downloaded.outputs["prior"]}
        ),
        input_roots="any" if downloaded is None else "download",
        outputs={
            "features": output(
                relative_path="features.bin",
                loader=module.load,
                data_role=DataRole.TRAIN,
            )
        },
    )
    embedded = stage(
        module.encode,
        inputs={"features": prepared.outputs["features"]},
        outputs={
            "embedding": output(
                relative_path="embedding.bin",
                loader=module.load,
                data_role=DataRole.TRAIN,
            )
        },
        input_roots="download" if download_rooted or downloaded is not None else "any",
    )
    authored = experiment(
        experiment_id="retry",
        variants={
            "baseline": variant(
                levels={},
                stages={
                    **({} if downloaded is None else {"download": downloaded}),
                    "prepare": prepared,
                    "embed": embedded,
                },
                estimator=embedded.outputs["embedding"],
            )
        },
        replicates={"r1": replicate("r1", seed=7)},
    )
    source_ref = GitSource.model_validate(
        {"repository": REPOSITORY, "commit": source_commit}
    )
    environment = LocalEnvSpec(
        lockfile=GitFileRef(
            repository=source_ref.repository,
            commit=source_commit,
            path="environment.yml",
        ),
        python_env=python_environment(),
    )
    frozen = freeze_run_plan(
        plan(
            experiment=authored,
            variant="baseline",
            replicate="r1",
            source=source_ref,
            env=environment,
            runtime=reproducibility(),
        ),
        root=root,
    )
    run_git(root, "add", "experiments/retry")
    run_git(root, "commit", "--quiet", "-m", "plan")
    return frozen


@pytest.mark.parametrize(
    ("cloud_native", "provisional_terminal"),
    [(False, False), (False, True), (True, False)],
)
@pytest.mark.documentation(
    ("docs/how-to/retry-restore-compare.md", "python", (1,)),
    ("docs/how-to/retry-restore-compare.md", "bash", (0,)),
)
def test_finalize_persisted_success_without_reexecution(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    cloud_native: bool,
    provisional_terminal: bool,
) -> None:
    """Recover a lost coordinator after it persisted a successful attempt."""
    root = tmp_path / "project"
    provider: InMemoryViperCloudProvider | None = None
    if cloud_native:
        root.mkdir()
        provider = InMemoryViperCloudProvider(root)
        install_in_memory_cloud(monkeypatch, root, provider)
    frozen = _freeze_retry_plan(root, cloud_native=cloud_native)
    (root / "embed_failures_remaining.txt").write_text("0\n", encoding="utf-8")

    class CoordinatorLost(BaseException):
        """Simulate process loss outside ordinary exception handling."""

    provisional: bytes | None = None

    def lose_coordinator(
        root: Path,
        destination: object,
        terminal_path: Path,
        attempt_terminal: Path,
        raw: bytes,
        *,
        succeeded: bool,
        replace_existing: bool,
    ) -> None:
        """Interrupt before terminal publication, optionally after writing its bytes."""
        nonlocal provisional
        if provisional_terminal:
            terminal_path.write_bytes(raw)
            attempt_terminal.write_bytes(raw)
            provisional = raw
        raise CoordinatorLost

    with monkeypatch.context() as interrupted:
        interrupted.setattr(_attempt, "publish_terminal_result", lose_coordinator)
        with pytest.raises(CoordinatorLost):
            execute_run(frozen.files[-1], root=root)

    terminal = frozen.files[-1].with_name("resolved.yaml")
    assert terminal.exists() == provisional_terminal
    recovery_root = root
    if provider is not None:
        # Publish only the evidence left by the interrupted coordinator.
        _drain_native_publication(monkeypatch, root, provider, frozen.publication_path)
        recovery_root = tmp_path / "recover"
        run_git(tmp_path, "clone", "--quiet", str(root), str(recovery_root))
        run_git(recovery_root, "remote", "set-url", "origin", REPOSITORY)
        install_in_memory_cloud(monkeypatch, recovery_root, provider)

        def for_target(
            cls: type[ViperCloud], selected_root: Path, target: PublicationTarget
        ) -> ViperCloud:
            assert selected_root == recovery_root
            return ViperCloud(selected_root, target.repository, provider=provider)

        monkeypatch.setattr(ViperCloud, "for_target", classmethod(for_target))
        terminal = recovery_root / terminal.relative_to(root)

    attempt_path = terminal.parent / "attempts/1/resolved.yaml"
    stored = ArtifactStore(recovery_root).reference(attempt_path)
    reference = AttemptFile.at(
        sha256=stored.sha256, bytes=stored.bytes, stored_at=stored.stored_at
    )

    def forbidden_execution(*args: object, **kwargs: object) -> None:
        """Reject any attempted stage execution during finalization."""
        pytest.fail("terminal recovery invoked a scientific stage")

    monkeypatch.setattr(_attempt, "execute_stage_process", forbidden_execution)
    lock = RunWorkspaceLock.for_run(
        recovery_root / ".viper/workspaces", frozen.run.run_id
    )
    with lock, pytest.raises(WorkspaceError, match="active owner"):
        execution_module.finalize((reference,), root=recovery_root)
    assert terminal.exists() == provisional_terminal

    corrupt = reference.model_copy(update={"sha256": "0" * 64})
    with pytest.raises(VerificationError):
        execution_module.finalize((corrupt,), root=recovery_root)
    assert terminal.exists() == provisional_terminal

    guide = (ROOT / "docs/how-to/retry-restore-compare.md").read_text()
    command = shlex.split(code_blocks(guide, "bash")[0])
    assert command.pop() == "$(cat attempt-1.json)"
    # Exercise the public CLI against the original attempt evidence.
    capsys.readouterr()
    assert (
        cli_main(
            [
                "--json",
                *command[1:],
                reference.model_dump_json(),
                "--root",
                str(recovery_root),
            ]
        )
        == 0
    )
    receipt = json.loads(capsys.readouterr().out)
    assert receipt["operation"] == "finalize_run"
    assert receipt["run_id"] == frozen.run.run_id
    assert receipt["attempt_id"] == 1

    if not cloud_native:
        program = code_blocks(guide, "python")[1].replace(
            "experiments/example/runs/baseline/RUN_ID/attempts/1/resolved.yaml",
            attempt_path.relative_to(recovery_root).as_posix(),
        )
        with monkeypatch.context() as workspace:
            workspace.chdir(recovery_root)
            namespace: dict[str, Any] = {}
            exec(program, namespace)
            assert (
                namespace["recovered"].reference.model_dump(mode="json")
                == receipt["reference"]
            )
    result = execution_module.finalize((reference,), root=recovery_root)
    assert receipt["reference"] == result.reference.model_dump(mode="json")
    assert result.status == "succeeded"
    assert result.run_id == frozen.run.run_id
    assert result.record.attempts == (reference,)
    assert result.record.spec == frozen.reference
    if provisional is not None:
        assert terminal.read_bytes() == provisional
    assert result.output.read_bytes() == b"features"
    assert (root / "build_calls.txt").read_text() == "1\n"
    assert (root / "embed_calls.txt").read_text() == "1\n"

    if provider is not None:
        _drain_native_publication(
            monkeypatch,
            recovery_root,
            provider,
            result.publication_path,
            Path(receipt["publication_path"]),
        )
    assert runs.resolve(terminal, root=recovery_root) == result.reference


def test_cloud_native_run_returns_and_persists_one_terminal_reference(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Preserve identities and references while publishing declared artifact paths."""
    root = tmp_path / "project"
    root.mkdir()
    provider = InMemoryViperCloudProvider(root)
    install_in_memory_cloud(monkeypatch, root, provider)
    frozen = _freeze_retry_plan(root, cloud_native=True)
    run_id = frozen.run.run_id
    (root / "embed_failures_remaining.txt").write_text("0\n", encoding="utf-8")
    result = execute_run(frozen.files[-1], root=root)
    assert (root / "encode_features_input_sha256.txt").read_text(
        encoding="utf-8"
    ) == hashlib.sha256(b"features").hexdigest()
    assert is_local_file(result.reference.stored_at)
    original_reference = result.reference
    assert not provider.uploads
    for stage_id, name, filename in (
        ("prepare", "features", "features.bin"),
        ("embed", "embedding", "embedding.bin"),
    ):
        path = (
            root / f".viper/workspaces/{run_id}/attempt-1/stages/{stage_id}"
            f"/{name}/{filename}"
        )
        assert path.read_bytes() == b"features"
    _drain_native_publication(
        monkeypatch, root, provider, frozen.publication_path, result.publication_path
    )
    assert result.reference == original_reference
    uploaded_paths = {path for _owner, _workspace, _revision, path in provider.uploads}
    assert {
        f"experiments/retry/runs/baseline/{run_id}/artifacts/prepare/features/features.bin",
        f"experiments/retry/runs/baseline/{run_id}/artifacts/embed/embedding/embedding.bin",
    } <= uploaded_paths
    assert not any(
        path.startswith(".viper/workspaces/") and "/outputs/" in path
        for path in uploaded_paths
    )
    assert not result.path.with_name("resolved.ref.yaml").exists()
    assert runs.resolve(result.path, root=root) == result.reference


@pytest.mark.parametrize("interrupt_metric", [False, True])
def test_cloud_recomputed_metric_reads_immutable_artifact(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    interrupt_metric: bool,
) -> None:
    """Give independent metrics the immutable output value."""
    root = tmp_path / "project"
    root.mkdir()
    provider = InMemoryViperCloudProvider(root)
    install_in_memory_cloud(monkeypatch, root, provider)
    run_git(root, "init", "--quiet")
    run_git(root, "config", "user.email", "viper@example.com")
    run_git(root, "config", "user.name", "VIPER Test")
    run_git(root, "remote", "add", "origin", REPOSITORY)
    source = root / "project/metric_pipeline.py"
    source.parent.mkdir()
    source.write_text(
        "from pathlib import Path\n"
        "from viper import config\n"
        "from hashlib import sha256\n"
        "from viper.artifact_values import Readable\n"
        "from viper.metrics import metric\n"
        "from viper.stages import StageContext, train\n\n"
        "@metric\n"
        "def model_bytes(model: Readable):\n"
        "    value = model\n"
        "    assert not hasattr(value, 'identity')\n"
        "    assert not hasattr(value, 'path')\n"
        "    Path('metric_model_artifact_sha256.txt').write_text(\n"
        "        sha256(value.read_bytes()).hexdigest(),\n"
        "        encoding='utf-8',\n"
        "    )\n"
        "    return float(len(value.read_bytes()))\n\n"
        "@train(config=config.TrainConfig)\n"
        "def train_model(context: StageContext[config.TrainConfig]):\n"
        "    model = context.outputs['model']\n"
        "    model.parent.mkdir(parents=True, exist_ok=True)\n"
        "    model.write_bytes(context.inputs['dataset'].read_bytes())\n\n"
        "    context.outputs['resume_state'].parent.mkdir(\n"
        "        parents=True, exist_ok=True\n"
        "    )\n"
        "    context.outputs['resume_state'].write_bytes(b'state')\n\n"
        "def load(path):\n"
        "    return path.read_bytes()\n\n"
        "def load_state(path):\n"
        f"    return {resume_state().model_dump(mode='python')!r}\n",
        encoding="utf-8",
    )
    dataset = root / "inputs/raw/dataset.bin"
    dataset.parent.mkdir(parents=True)
    dataset.write_bytes(b"dataset")
    (root / "environment.yml").write_text("name: viper-test\n", encoding="utf-8")
    (root / "viper.toml").write_text(
        "[workspace]\nschema_version = 2\n"
        '[storage]\ndestination = "viper://machina/models"\n'
        '[viper_cloud]\nprovider = "gcs"\nbucket = "test-bucket"\n',
        encoding="utf-8",
    )
    run_git(root, "add", ".")
    run_git(root, "commit", "--quiet", "-m", "source")
    source_commit = run_git(root, "rev-parse", "HEAD")
    module_spec = importlib.util.spec_from_file_location(
        f"metric_pipeline_{root.parent.name}", source
    )
    assert module_spec is not None and module_spec.loader is not None
    module = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(module)
    model_bytes = measure(
        module.model_bytes,
        config=current_config.MetricConfig(),
        dependencies=(
            MetricDependency(source="artifact", name="model", data_role=DataRole.TRAIN),
        ),
        comparator=FloatComparator(),
    )
    trained = stage(
        module.train_model,
        config=current_config.TrainConfig(),
        inputs={
            "dataset": external_input(
                "dataset",
                path="inputs/raw/dataset.bin",
                data_role=DataRole.TRAIN,
            )
        },
        outputs={
            "model": output(
                relative_path="model.bin",
                loader=module.load,
                data_role=DataRole.TRAIN,
            ),
            "resume_state": output(
                relative_path="resume_state.bin",
                loader=module.load_state,
                data_role=DataRole.TRAIN,
            ),
        },
        computations=(model_bytes,),
        objective=minimize(model_bytes),
    )
    authored = experiment(
        experiment_id="metric_paths",
        variants={
            "baseline": variant(
                levels={},
                stages={"train": trained},
                estimator=trained.outputs["model"],
            )
        },
        replicates={"r1": replicate("r1", seed=7)},
    )
    source_ref = GitSource.model_validate(
        {"repository": REPOSITORY, "commit": source_commit}
    )
    environment = LocalEnvSpec(
        lockfile=GitFileRef(
            repository=source_ref.repository,
            commit=source_commit,
            path="environment.yml",
        ),
        python_env=python_environment(),
    )
    frozen = freeze_run_plan(
        plan(
            experiment=authored,
            variant="baseline",
            replicate="r1",
            source=source_ref,
            env=environment,
            runtime=reproducibility(),
        ),
        root=root,
    )
    run_git(root, "add", "experiments/metric_paths")
    run_git(root, "commit", "--quiet", "-m", "plan")

    if interrupt_metric:
        invoke = _metric.execute_metric_process

        def interrupted(*args, **kwargs):
            if kwargs["purpose"] == "verification":
                raise _metric.MetricExecutionError("injected verification interruption")
            return invoke(*args, **kwargs)

        with monkeypatch.context() as context:
            context.setattr(_metric, "execute_metric_process", interrupted)
            with pytest.raises(RunError) as caught:
                execute_run(frozen.files[-1], root=root)
        failed = caught.value.result
        assert failed is not None
        assert failed.latest_attempt.measurement_files
        assert not failed.latest_attempt.metric_verification_files
        policy = VerificationPolicy(trusted_source_repositories=frozenset({REPOSITORY}))
        verify_run_result(
            failed.record,
            policy=policy,
            fetcher=RunFetcher(root, ArtifactStore(root), REPOSITORY),
        )
        result = execute_retry(frozen.files[-1], root=root)
        verified = verify_run_result(
            result.record,
            policy=policy,
            fetcher=RunFetcher(root, ArtifactStore(root), REPOSITORY),
        )
        resolved = verified.resolved_stages["train"]
        assert isinstance(resolved, ComputationResult)
        assert resolved.completion.kind == "executed"
        assert result.latest_attempt.metric_verification_files
    else:
        execute_run(frozen.files[-1], root=root)

    assert (root / "metric_model_artifact_sha256.txt").read_text(
        encoding="utf-8"
    ) == hashlib.sha256(b"dataset").hexdigest()


def test_cloud_native_retry_replaces_the_verified_terminal_reference(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Keep both immutable terminal versions while retry updates the local head."""
    sequence = iter(range(1000, 0, -1))
    monkeypatch.setattr("viper._offload.uuid4", lambda: UUID(int=next(sequence)))
    root = tmp_path / "project"
    root.mkdir()
    provider = InMemoryViperCloudProvider(root)
    install_in_memory_cloud(monkeypatch, root, provider)
    frozen = _freeze_retry_plan(root, cloud_native=True)
    with pytest.raises(RunError, match="attempt 1 failed") as failure:
        execute_run(frozen.files[-1], root=root)
    failed = failure.value.result
    assert failed is not None
    failed_raw = ArtifactStore(root).read(failed.reference)
    result = execute_retry(frozen.files[-1], root=root)
    assert result.reference != failed.reference
    assert is_local_file(result.reference.stored_at)
    assert ArtifactStore(root).read(failed.reference) == failed_raw
    _drain_native_publication(
        monkeypatch,
        root,
        provider,
        frozen.publication_path,
        failed.publication_path,
        result.publication_path,
    )
    assert ArtifactStore(root).read(failed.reference) == failed_raw
    assert not result.path.with_name("resolved.ref.yaml").exists()
    assert runs.resolve(result.path, root=root) == result.reference


def test_promotion_inventory_preserves_supporting_root_types(tmp_path: Path) -> None:
    """Keep plain files and typed provenance roots distinct across the worker."""
    (reference,) = ArtifactStore(tmp_path).resolved_files({"data.bin": b"data"})
    run = RunFile.model_validate(reference.model_dump())
    benchmark = BenchmarkFile.model_validate(reference.model_dump())
    inventory = PromotionInventory(
        roots=(run,), supporting_roots=(reference, run, benchmark), required_files={}
    )
    decoded = PromotionInventory.model_validate_json(inventory.model_dump_json())
    assert tuple(map(type, decoded.supporting_roots)) == (
        ResolvedFileRef,
        RunFile,
        BenchmarkFile,
    )
    assert decoded.supporting_roots == (reference, run, benchmark)
    forged = inventory.model_dump(mode="json")
    forged["supporting_roots"][1]["kind"] = "stage_invocation"
    with pytest.raises(ValueError):
        PromotionInventory.model_validate(forged)


@pytest.mark.parametrize("missing", (False, True))
def test_graph_companion_requires_membership_and_checked_bytes(
    tmp_path: Path, missing: bool
) -> None:
    """Use the enumerated companion identity and reject missing or corrupted bytes."""
    store = ArtifactStore(tmp_path)
    snapshot = store.snapshot({"spec.yaml": b"original"})
    with RunFetcher(tmp_path, store, REPOSITORY) as fetcher:
        reader = RunGraphReader(fetcher=fetcher, error_type=RunPromotionError)
        reader.discover_snapshot(snapshot)
        if missing:
            with pytest.raises(RunPromotionError, match="missing from snapshot"):
                reader.discover_plan_document(
                    snapshot, "absent.yaml", RunPlan.model_validate
                )
        else:
            member = store.snapshot_files(snapshot)[0]
            path = store.resolve(resolve_snapshot_file_ref(snapshot, member).stored_at)
            path.write_bytes(b"CORRUPT!")
            with pytest.raises(
                RunPromotionError, match="source run graph is unavailable"
            ):
                reader.discover_plan_document(
                    snapshot, member.path, RunPlan.model_validate
                )


@pytest.mark.parametrize("download_rooted", (False, True))
def test_explicit_cloud_promotion_preserves_local_run_mode(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    http_source: tuple[str, int],
    download_rooted: bool,
) -> None:
    """Promote a completed graph and its source links without rerunning stages."""
    root = tmp_path / "project"
    frozen = _freeze_retry_plan(
        root,
        download_source=http_source if download_rooted else None,
        unpinned_download=True,
    )
    with pytest.raises(RunError, match="attempt 1 failed"):
        execute_run(frozen.files[-1], root=root)
    result = execute_retry(frozen.files[-1], root=root)
    calls_before = (
        (root / "build_calls.txt").read_text(encoding="utf-8"),
        (root / "embed_calls.txt").read_text(encoding="utf-8"),
    )
    (root / "viper.toml").write_text(
        (
            "[workspace]\nschema_version = 2\n"
            '[storage]\ndestination = "local"\n'
            '[viper_cloud]\nprovider = "gcs"\nbucket = "test-bucket"\n'
        ),
        encoding="utf-8",
    )
    settings = load_storage_settings(root)
    assert settings.destination == "local"

    provider = InMemoryViperCloudProvider(root)
    cloud = install_in_memory_cloud(monkeypatch, root, provider)
    monkeypatch.setattr(
        "viper.execution._promotion.ViperCloud",
        lambda selected_root, repository: cloud,
    )
    destination = ViperCloudDestination(owner="machina", workspace="models")

    with monkeypatch.context() as lookup:
        lookup.chdir(root / "project" if download_rooted else tmp_path)
        promoted = cloud_api.publish(
            result.run_id if download_rooted else str(result.path), destination
        )

    assert is_gcs_file(promoted.stored_at)
    assert promoted.stored_at.snapshot.owner == destination.owner
    assert promoted.stored_at.snapshot.workspace == destination.workspace
    assert runs.resolve(promoted, root=root) == promoted
    assert (promoted.sha256, promoted.bytes) == (
        result.reference.sha256,
        result.reference.bytes,
    )
    assert cloud.fetch(promoted.stored_at) == result.path.read_bytes()
    copies = discovered_copies(provider, destination)
    assert copies
    assert all(copy.source_files == copy.expected.files for copy in copies)
    assert all(copy.expected.workspace == destination.workspace for copy in copies)
    assert not result.path.with_name("resolved.ref.yaml").exists()
    assert (
        (root / "build_calls.txt").read_text(encoding="utf-8"),
        (root / "embed_calls.txt").read_text(encoding="utf-8"),
    ) == calls_before

    original_bytes = result.path.read_bytes()
    offline = root.with_name("original-offline")
    fresh = tmp_path / "restored"
    fresh.mkdir()
    root.rename(offline)
    shutil.copytree(offline / ".git", fresh / ".git")
    (fresh / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
    )
    try:
        import_publication_copies(copies, root=fresh)
        with RunFetcher(fresh, ArtifactStore(fresh), REPOSITORY) as fetcher:
            raw = fetcher.read(result.reference)
            assert raw == original_bytes
            restored = verify_run_result(
                RunResult.model_validate(parse_yaml_bytes(raw)),
                policy=VerificationPolicy(
                    trusted_source_repositories=frozenset({REPOSITORY})
                ),
                fetcher=fetcher,
            )
            assert len(restored.attempts) == 2
            assert restored.attempts[-1] == result.latest_attempt
            assert restored.reuse
    finally:
        offline.rename(root)


def test_cloud_promotion_rebinds_reuse_key_for_stored_pointer(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify that v5 bound identity survives a promoted pointer document."""
    producer_root = tmp_path / "producer"
    producer_plan = _freeze_retry_plan(producer_root)
    with pytest.raises(RunError):
        execute_attempt(
            producer_root, producer_plan.files[-1], plan=producer_plan.reference
        )
    producer = execute_retry(producer_plan.files[-1], root=producer_root)
    root = tmp_path / "consumer"
    frozen = _freeze_retry_plan(
        root,
        stored_prior=artifact(producer.path, "features", stage="prepare"),
    )
    run_git(root, "fetch", "--quiet", str(producer_root), "HEAD")
    with pytest.raises(RunError):
        execute_attempt(root, frozen.files[-1], plan=frozen.reference)
    result = execute_retry(frozen.files[-1], root=root)
    calls_before = (root / "build_calls.txt").read_bytes()
    local = verify_run_result(
        result.record,
        policy=VerificationPolicy(trusted_source_repositories=frozenset({REPOSITORY})),
        fetcher=RunFetcher(root, ArtifactStore(root), REPOSITORY),
    )
    assert "prepare" in local.reuse
    (root / "viper.toml").write_text(
        "[workspace]\nschema_version = 2\n"
        '[storage]\ndestination = "local"\n'
        '[viper_cloud]\nprovider = "gcs"\nbucket = "test-bucket"\n'
    )
    provider = InMemoryViperCloudProvider(root)
    cloud = install_in_memory_cloud(monkeypatch, root, provider)
    monkeypatch.setattr(
        "viper.execution._promotion.ViperCloud", lambda selected_root, repository: cloud
    )
    promoted = cloud_api.publish(
        result.reference,
        ViperCloudDestination(owner="machina", workspace="models"),
        root=root,
    )
    assert is_gcs_file(promoted.stored_at)
    record = RunResult.model_validate(parse_yaml_bytes(cloud.fetch(promoted.stored_at)))
    verified = verify_run_result(
        record,
        policy=VerificationPolicy(trusted_source_repositories=frozenset({REPOSITORY})),
        fetcher=RunFetcher(root, ArtifactStore(root), REPOSITORY),
    )
    old_key = local.reuse["prepare"].key
    new_key = verified.reuse["prepare"].key
    assert old_key.schema_version == 6
    assert old_key == new_key
    assert (root / "build_calls.txt").read_bytes() == calls_before == b"1\n"
    assert (
        local.resolved_stages["prepare"].artifacts
        == verified.resolved_stages["prepare"].artifacts
    )


def test_explicit_cloud_promotion_rejects_missing_source_bytes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reject a local graph whose immutable terminal bytes are unavailable."""
    root = tmp_path / "project"
    frozen = _freeze_retry_plan(root)
    with pytest.raises(RunError, match="attempt 1 failed"):
        execute_run(frozen.files[-1], root=root)
    result = execute_retry(frozen.files[-1], root=root)
    assert is_local_file(result.reference.stored_at)
    ArtifactStore(root).resolve(result.reference.stored_at).unlink()
    (root / "viper.toml").write_text(
        (
            "[workspace]\nschema_version = 2\n"
            '[storage]\ndestination = "local"\n'
            '[viper_cloud]\nprovider = "gcs"\nbucket = "test-bucket"\n'
        ),
        encoding="utf-8",
    )
    provider = InMemoryViperCloudProvider(root)
    cloud = install_in_memory_cloud(monkeypatch, root, provider)
    monkeypatch.setattr(
        "viper.execution._promotion.ViperCloud",
        lambda selected_root, repository: cloud,
    )

    with pytest.raises(RunPromotionError, match="source run graph is unavailable"):
        cloud_api.publish(
            result.reference,
            ViperCloudDestination(owner="machina", workspace="models"),
            root=root,
        )

    assert provider.upload_calls == []


@pytest.mark.parametrize("copy_required", (False, True))
def test_cloud_promotion_stages_verified_neighboring_store(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    copy_required: bool,
) -> None:
    """Publish neighboring immutable bytes through confined paths without reruns."""
    root = tmp_path / "consumer"
    root.mkdir()
    producer_root = tmp_path / "producer"
    producer_root.mkdir()
    store = ArtifactStore(producer_root)
    payload = b"retained measurement"
    snapshot = store.snapshot({"artifacts/measurement.bin": payload})
    provider = InMemoryViperCloudProvider(root)
    cloud = install_in_memory_cloud(monkeypatch, root, provider)
    original_publish = provider.publish_revision
    staged_paths: list[Path] = []

    def confined_publish(**kwargs):
        """Apply the real publisher's path boundary before the in-memory upload."""
        for source in kwargs["sources"].values():
            resolved = resolve_publication_source(root, source)
            if isinstance(resolved, Path):
                staged_paths.append(resolved)
        return original_publish(**kwargs)

    def cross_device_link(source, destination):
        """Exercise the streaming-copy fallback for distinct filesystems."""
        raise OSError("cross-device link")

    monkeypatch.setattr(provider, "publish_revision", confined_publish)
    if copy_required:
        monkeypatch.setattr("viper.execution._promotion.os.link", cross_device_link)
    members = store.snapshot_files(snapshot)
    member = members[0]
    destination = ViperCloudDestination(owner="machina", workspace="models")
    with PublicationJournal(
        root / ".viper/promotion/progress.json", "a" * 64, cloud, destination
    ) as journal:
        copy = _copy_snapshot(
            journal,
            ArtifactStore(root),
            SnapshotInventory(source=snapshot, source_files=members),
            {
                member.path: store.resolve(
                    resolve_snapshot_file_ref(snapshot, member).stored_at
                )
            },
        )
    assert copy.published is not None
    assert copy.expected.files == members
    assert (
        cloud.fetch(snapshot_location(copy.published, "artifacts/measurement.bin"))
        == payload
    )
    assert staged_paths and all(not path.exists() for path in staged_paths)
    assert store.list_snapshot_files(snapshot) == ("artifacts/measurement.bin",)

    def forbid_staging(*args, **kwargs):
        """Completed native resume must not stage foreign source bytes."""
        pytest.fail("completed copy staged its source again")

    monkeypatch.setattr("viper.execution._promotion.os.link", forbid_staging)
    monkeypatch.setattr("viper.execution._promotion.shutil.copyfile", forbid_staging)
    fetch = Mock(wraps=provider.fetch)
    monkeypatch.setattr(provider, "fetch", fetch)
    with PublicationJournal(
        root / ".viper/promotion/progress.json", "a" * 64, cloud, destination
    ) as journal:
        resumed = _copy_snapshot(
            journal,
            ArtifactStore(root),
            SnapshotInventory(source=snapshot, source_files=members),
            {
                member.path: store.resolve(
                    resolve_snapshot_file_ref(snapshot, member).stored_at
                )
            },
            verify_only=True,
        )
    assert resumed == copy
    # This provider has no immutable generation ID. Resume authenticates
    # the published member once without staging the source again.
    fetch.assert_called_once_with(
        snapshot_location(copy.published, "artifacts/measurement.bin")
    )


def test_download_source_failure_prevents_consumer_process_start(
    tmp_path: Path,
) -> None:
    """Reject an unrooted producer before starting the consuming worker."""
    root = tmp_path / "project"
    frozen = _freeze_retry_plan(root, download_rooted=True)

    with pytest.raises(RunError, match="attempt 1 failed"):
        execute_attempt(root, frozen.files[-1], plan=frozen.reference)

    assert (root / "build_calls.txt").read_text(encoding="utf-8") == "1\n"
    assert not (root / "embed_calls.txt").exists()


def test_run_error_exposes_partial_attempt_result(tmp_path: Path) -> None:
    """Expose completed and failed stages without converting failure to success."""
    root = tmp_path / "project"
    frozen = _freeze_retry_plan(root)

    with pytest.raises(RunError, match="attempt 1 failed") as caught:
        execute_attempt(root, frozen.files[-1], plan=frozen.reference)

    result = caught.value.result
    assert result is not None
    assert result.status == "failed"
    assert result.latest_attempt.status == "failed"
    assert result.completed_stage_ids == ("prepare",)
    assert result.failed_stage_id == "embed"


def test_post_stage_metric_failure_preserves_successful_process_logs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Retain actual child output if subsequent metric processing fails."""
    root = tmp_path / "project"
    frozen = _freeze_retry_plan(root)

    def fail_metrics(*args: object, **kwargs: object) -> None:
        """Fail after the successful stage has been published."""
        raise RuntimeError("injected post-stage metric failure")

    monkeypatch.setattr(
        "viper.execution._attempt.run_after_stage_metrics", fail_metrics
    )
    with pytest.raises(RunError, match="attempt 1 failed") as caught:
        execute_attempt(root, frozen.files[-1], plan=frozen.reference)
    result = caught.value.result
    assert result is not None
    assert result.completed_stage_ids == ("prepare",)
    assert result.failed_stage_id == "prepare"
    assert result._run_id is None
    journal = DurableJournal(result.journal_path).read()
    assert journal[0].details["plan"] == frozen.reference.model_dump(mode="json")
    assert journal[0].details["purpose"] == "run"
    assert journal[-1].details["phase"] == "post_stage_metrics"
    assert journal[-1].details["stage_id"] == "prepare"
    store = ArtifactStore(root)
    stdout = next(
        item
        for item in result.latest_attempt.log_files
        if item.stored_at.path.endswith("prepare.stdout.log")
    )
    assert store.read(stdout.stored_at) == b"prepare completed work\n"
    assert any(
        item.stored_at.path.endswith("prepare.stderr.log")
        for item in result.latest_attempt.log_files
    )


def test_transitive_source_admission_precedes_payload_access(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reject dirty and absent transitive source before touching stored payloads."""
    root = tmp_path / "workspace"
    root.mkdir()
    run_git(root, "init", "--quiet")
    run_git(root, "config", "user.email", "viper@example.com")
    run_git(root, "config", "user.name", "VIPER Test")
    run_git(root, "remote", "add", "origin", REPOSITORY)
    (root / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
    )
    (root / "environment.yml").write_text("name: test\n")
    (root / "producer.py").write_text(
        "from viper.config import BuildConfig\n"
        "from viper.stages import build\n"
        "@build(config=BuildConfig)\n"
        "def produce(context):\n"
        "    context.outputs['atlas'].write_bytes(b'atlas')\n"
        "    bundle = context.outputs['bundle']\n"
        "    (bundle / 'nested').mkdir(parents=True)\n"
        "    (bundle / 'a.bin').write_bytes(b'a' * 4096)\n"
        "    (bundle / 'nested/b.bin').write_bytes(b'b' * 8192)\n"
        "def load(path):\n"
        "    return path.read_bytes()\n"
        "def load_bundle(files):\n"
        "    assert tuple(files) == ('a.bin', 'nested/b.bin')\n"
        "    return tuple(f.read_bytes() for f in files.values())\n"
    )
    (root / "consumer.py").write_text(
        "from pathlib import Path\n"
        "from viper.config import BuildConfig\n"
        "from viper.stages import build\n"
        "from producer import load\n"
        "import bridge\n"
        "@build(config=BuildConfig)\n"
        "def consume(context):\n"
        "    Path('stage-called').touch()\n"
        "    files = context.inputs['bundle']\n"
        "    assert files['a.bin'].read_bytes() == b'a' * 4096\n"
        "    assert files['nested/b.bin'].read_bytes() == b'b' * 8192\n"
        "    context.outputs['qc'].write_bytes("
        "bridge.transform(context.inputs['atlas'].read_bytes()))\n"
    )
    (root / "bridge.py").write_text(
        "from leaf import suffix\ndef transform(data):\n    return data + suffix()\n"
    )
    leaf = root / "leaf.py"
    committed = "def suffix():\n    return b'1'\n"
    dirty = "def suffix():\n    return b'2'\n"
    leaf.write_text(committed)
    run_git(root, "add", ".")
    run_git(root, "commit", "--quiet", "-m", "source")
    commit = run_git(root, "rev-parse", "HEAD")
    source = GitSource(repository=REPOSITORY, commit=commit)
    environment = LocalEnvSpec(
        lockfile=GitFileRef(
            repository=source.repository, commit=commit, path="environment.yml"
        ),
        python_env=python_environment(),
    )
    with load_module(root / "producer.py", root=root) as (module, _):
        producer_plan = freeze_run_plan(
            plan(
                stage=stage(
                    module.produce,
                    outputs={
                        "atlas": output(
                            relative_path="atlas.bin",
                            loader=module.load,
                            data_role=DataRole.TRAIN,
                        ),
                        "bundle": output(
                            relative_path="bundle",
                            kind="bundle",
                            loader=module.load_bundle,
                            data_role=DataRole.TRAIN,
                        ),
                    },
                ),
                output="atlas",
                source=source,
                env=environment,
                framework="numpy",
            ),
            root=root,
        )
    producer = execute_attempt(
        root, producer_plan.files[-1], plan=producer_plan.reference
    )

    # Force the two bundle members to live at independent content-cache paths.
    store = ArtifactStore(root)
    snapshot = producer.latest_attempt.resolved_stages[0].snapshot
    for member in store.snapshot_files(snapshot):
        if "/artifacts/build/bundle/" in member.path:
            reference = resolve_snapshot_file_ref(snapshot, member)
            path = store.resolve(reference)
            store._objects.write(reference, path.read_bytes())
            path.unlink()

    @contextmanager
    def consumer_draft() -> Iterator[RunPlanDraft]:
        """Freeze the currently imported two-hop dependency closure."""
        with load_module(root / "consumer.py", root=root) as (module, _):
            yield plan(
                stage=stage(
                    module.consume,
                    inputs=(
                        input(
                            "atlas",
                            source=producer.outputs["atlas"],
                            path="inputs/atlas.bin",
                        ),
                        input(
                            "bundle",
                            source=producer.outputs["bundle"],
                            path="inputs/bundle",
                        ),
                    ),
                    outputs={
                        "qc": output(
                            relative_path="qc.bin",
                            loader=module.load,
                            data_role=DataRole.TRAIN,
                        )
                    },
                ),
                source=source,
                env=environment,
                framework="numpy",
            )

    payload_reads: list[str] = []
    hashes: list[int] = []
    original_path = RunFetcher.path
    original_hash = hashlib.file_digest

    def observe_payload(fetcher: RunFetcher, reference: ResolvedFileRef) -> Path:
        """Observe actual payload resolution, not metadata."""
        if reference.bytes in (5, 4096, 8192):
            payload_reads.append(reference.stored_at.path)
        return original_path(fetcher, reference)

    def observe_hash(stream, *args, **kwargs):
        """Count full verification passes over the selected artifact."""
        size = os.fstat(stream.fileno()).st_size
        if size in (5, 4096, 8192):
            hashes.append(size)
        return original_hash(stream, *args, **kwargs)

    monkeypatch.setattr(RunFetcher, "path", observe_payload)
    monkeypatch.setattr(hashlib, "file_digest", observe_hash)
    child_hashes = tmp_path / "child-hashes"
    instrumentation = tmp_path / "sitecustomize.py"
    instrumentation.write_text(
        "import hashlib, os\n"
        f"with open({str(child_hashes)!r}, 'a') as log:\n"
        "    log.write('start:' + os.environ.get('VIPER_CONTEXT_PATH', '') + '\\n')\n"
        "original = hashlib.file_digest\n"
        "def digest(stream, *args, **kwargs):\n"
        "    size = os.fstat(stream.fileno()).st_size\n"
        "    if size in (5, 4096, 8192):\n"
        f"        with open({str(child_hashes)!r}, 'a') as log:\n"
        "            log.write(str(size) + '\\n')\n"
        "    return original(stream, *args, **kwargs)\n"
        "hashlib.file_digest = digest\n"
    )
    monkeypatch.setenv(
        "PYTHONPATH", str(tmp_path) + os.pathsep + os.environ.get("PYTHONPATH", "")
    )
    invoke = Mock(wraps=_attempt.execute_stage_process)
    monkeypatch.setattr(_attempt, "execute_stage_process", invoke)

    leaf.write_text(dirty)
    # Preserve the import scope while compiling its live callable.
    with consumer_draft() as draft:
        compiled = _compile_plan(root, draft)
        spec = load_stage_document(
            parse_yaml_bytes(compiled[1][compiled[0].stages[0].spec])
        )
        assert isinstance(spec, ComputationApplication)
        dependencies = {dep.path: dep for dep in spec.implementation.dependencies}
        assert set(dependencies) == {"bridge.py", "leaf.py"}
        assert (
            dependencies["leaf.py"].sha256
            == hashlib.sha256(leaf.read_bytes()).hexdigest()
        )
        assert compiled[0].source.commit == commit
        with pytest.raises(VerificationError, match="leaf.py.*differs from frozen Git"):
            freeze_run_plan(draft, root=root)
        # A saved malformed plan from an older version must also be rejected.
        malformed = _save_compiled_plan(root, *compiled, None)
    report = preflight_plan(malformed.files[-1], root=root, plan=malformed.reference)
    assert not report.ready
    assert any("leaf.py" in check.message for check in report.checks)
    with pytest.raises(RunAdmissionError, match="leaf.py.*differs from frozen Git"):
        execute_attempt(root, malformed.files[-1], plan=malformed.reference)
    assert not payload_reads
    assert not hashes
    invoke.assert_not_called()
    assert not (root / "stage-called").exists()

    leaf.write_text(committed)
    with consumer_draft() as draft:
        matching = freeze_run_plan(draft, root=root)
    payload_reads.clear()
    hashes.clear()
    leaf.unlink()
    report = preflight_plan(matching.files[-1], root=root, plan=matching.reference)
    assert not report.ready
    assert any("leaf.py" in check.message for check in report.checks)
    with pytest.raises(RunAdmissionError, match="leaf.py"):
        execute_attempt(root, matching.files[-1], plan=matching.reference)
    assert not payload_reads and not hashes
    invoke.assert_not_called()
    leaf.write_text(committed)

    # A newly created source absent from the frozen commit is also rejected.
    run_git(root, "rm", "--quiet", "leaf.py")
    run_git(root, "commit", "--quiet", "-m", "remove leaf")
    missing_commit = run_git(root, "rev-parse", "HEAD")
    source = GitSource(repository=REPOSITORY, commit=missing_commit)
    environment = environment.model_copy(
        update={
            "lockfile": environment.lockfile.model_copy(
                update={"commit": missing_commit}
            )
        }
    )
    (root / ".git/info/exclude").write_text("leaf.py\n")
    leaf.write_text(committed)
    with consumer_draft() as draft:
        with pytest.raises(
            VerificationError, match="leaf.py.*unavailable in frozen Git"
        ):
            freeze_run_plan(draft, root=root)
    assert not payload_reads and not hashes
    invoke.assert_not_called()

    # The original committed dependency is available and executes normally.
    with workflow(root):
        result = execute_attempt(root, matching.files[-1], plan=matching.reference)
    assert result.status == "succeeded"
    assert payload_reads
    assert sorted(hashes) == [5, 4096, 8192], hashes
    child_events = child_hashes.read_text().splitlines()
    assert any(event.endswith(".build.context.json") for event in child_events)
    assert all(event.startswith("start:") for event in child_events), child_events
    assert invoke.call_count == 1
    assert not invoke.call_args.kwargs["input_paths"]
    assert (root / "stage-called").exists()


def test_preflight_failure_exposes_no_completed_stage(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Expose an allocated preflight failure without inventing stage progress."""
    root = tmp_path / "project"
    frozen = _freeze_retry_plan(root)
    report = SimpleNamespace(
        ready=False,
        checks=(SimpleNamespace(code="source_changed", status="failure"),),
    )
    monkeypatch.setattr(
        "viper.execution._attempt.preflight_plan", lambda *a, **k: report
    )

    with pytest.raises(RunError, match="attempt 1 failed") as caught:
        execute_attempt(root, frozen.files[-1], plan=frozen.reference)

    result = caught.value.result
    assert result is not None
    assert result.completed_stage_ids == ()
    assert result.failed_stage_id is None


def test_attempt_preflight_reuses_execution_fetcher(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Share the execution fetcher and explicit source trust with preflight."""
    root = tmp_path / "project"
    frozen = _freeze_retry_plan(root)
    report = SimpleNamespace(
        ready=False,
        checks=(SimpleNamespace(code="source_changed", status="failure"),),
    )
    captured: dict[str, object] = {}

    def record_preflight(*args: object, **kwargs: object) -> object:
        captured["fetcher"] = kwargs["fetcher"]
        captured["plan"] = kwargs["plan"]
        captured["trusted"] = kwargs["trusted_source_repositories"]
        return report

    monkeypatch.setattr("viper.execution._attempt.preflight_plan", record_preflight)

    with pytest.raises(RunError, match="attempt 1 failed"):
        execute_attempt(
            root,
            frozen.files[-1],
            plan=frozen.reference,
            trusted_source_repositories=frozenset({"https://example.com/trusted"}),
        )

    assert type(captured["fetcher"]) is RunFetcher
    assert captured["plan"] == frozen.reference
    assert captured["trusted"] == frozenset({"https://example.com/trusted"})


@pytest.mark.parametrize("alteration", ("hash", "count", "stage", "origin"))
def test_invalid_frozen_admission_never_enrolls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, alteration: str
) -> None:
    """Reject altered exact identities and foreign origin before enrollment."""
    root = tmp_path / "project"
    frozen = _freeze_retry_plan(root)
    reference = frozen.reference
    if alteration == "hash":
        reference = reference.model_copy(update={"sha256": "0" * 64})
    elif alteration == "count":
        reference = reference.model_copy(update={"bytes": reference.bytes + 1})
    elif alteration == "stage":
        stage_path = root / frozen.run.stages[0].spec
        stage_path.write_bytes(stage_path.read_bytes() + b"\n")
    else:
        run_git(root, "remote", "set-url", "origin", "https://example.com/foreign.git")

    def forbidden(*args, **kwargs):
        pytest.fail("invalid admission reached enrollment or execution")

    monkeypatch.setattr("viper.execution._attempt.enroll_plan_inputs", forbidden)
    monkeypatch.setattr("viper.execution._attempt.execute_stage_process", forbidden)
    with pytest.raises(RunAdmissionError) as rejected:
        execute_attempt(root, frozen.files[-1], plan=reference)
    assert rejected.value.reason == "invalid_plan"
    assert not tuple((root / ".viper/workspaces" / frozen.run.run_id).glob("attempt-*"))


@pytest.mark.parametrize("registered", (True, False))
def test_batch_pins_committed_plan_before_head_changes(
    tmp_path: Path, registered: bool
) -> None:
    """Preserve original frozen or Git identity despite proof-backed copies."""
    producer = tmp_path / "project"
    frozen = _freeze_retry_plan(producer)
    root = producer
    if not registered:
        root = tmp_path / "clone"
        run_git(tmp_path, "clone", "--quiet", str(producer), str(root))
        run_git(root, "remote", "set-url", "origin", REPOSITORY)
        run_git(root, "config", "user.email", "viper@example.com")
        run_git(root, "config", "user.name", "VIPER Test")
    path = root / frozen.files[-1].relative_to(producer)
    pinned, stages = _batch._check_batch_plan(root, path, frozen.run, None)
    if registered:
        assert pinned == frozen.reference
    else:
        assert isinstance(pinned.stored_at, GitFileRef)
        assert pinned.stored_at.commit == run_git(root, "rev-parse", "HEAD")
    assert set(stages) == {stage.stage_id for stage in frozen.run.stages}

    # Publish a genuine Git proof envelope containing all committed plan files.
    commit = run_git(root, "rev-parse", "HEAD")
    files: dict[str, bytes] = {}
    for original in frozen.files:
        relative = original.relative_to(producer).as_posix()
        raw = (root / relative).read_bytes()
        reference = ResolvedFileRef[GitFileRef](
            stored_at=GitFileRef(repository=REPOSITORY, commit=commit, path=relative),
            sha256=hashlib.sha256(raw).hexdigest(),
            bytes=len(raw),
        )
        proof = capture_git_file_proof(
            reference,
            lambda kind, oid: subprocess.check_output(
                ("git", "-C", str(root), "cat-file", kind, oid)
            ),
        )
        files[relative] = raw
        files[proof_member_path(reference)] = canonical_json_bytes(proof)
    ArtifactStore(root).capture(files, path_custody="cache")
    recovered, _ = _batch._check_batch_plan(root, path, frozen.run, None)
    assert recovered == pinned

    path.write_bytes(path.read_bytes() + b"\n")
    run_git(root, "add", str(path.relative_to(root)))
    run_git(root, "commit", "-m", "replacement plan bytes")
    with pytest.raises(RunAdmissionError) as rejected:
        execute_attempt(root, path, plan=pinned)
    assert rejected.value.reason == "invalid_plan"


def test_stage_selection_rejects_invalid_parent_records(tmp_path: Path) -> None:
    """Keep MCP admission inside the workspace and distinguish selection errors."""
    root = tmp_path / "project"
    frozen = _freeze_retry_plan(root)
    stages = {ref.stage_id: root / ref.spec for ref in frozen.run.stages}
    prepare, embed = stages["prepare"], stages["embed"]

    def request(path: Path) -> dict:
        """Submit the same saved-stage request through execute-mode MCP."""
        result = call_tool(
            root,
            "execute",
            "execute_stage",
            {"path": path.relative_to(root).as_posix()},
        )
        assert result.is_error
        return result.structured_content

    failure = request(embed)
    assert failure["code"] == "invalid_request"

    raw = prepare.read_bytes()
    prepare.write_bytes(raw + b"\n")
    assert request(prepare)["code"] == "verification_failed"
    prepare.write_bytes(raw)

    for linked in (embed, frozen.files[-1]):
        outside = tmp_path / "outside.yaml"
        raw = linked.read_bytes()
        outside.write_bytes(raw)
        linked.unlink()
        linked.symlink_to(outside)
        assert request(prepare)["code"] == "invalid_document"
        linked.unlink()
        linked.write_bytes(raw)


def test_retry_unstarted_plan_preserves_attempt_history(tmp_path: Path) -> None:
    """Reject retry of a new plan before allocating or executing an attempt."""
    root = tmp_path / "project"
    frozen = _freeze_retry_plan(root)
    with pytest.raises(RunError, match="retry requires a failed"):
        execute_attempt(root, frozen.files[-1], plan=frozen.reference, retry=True)
    assert not tuple((root / ".viper/workspaces" / frozen.run.run_id).glob("attempt-*"))
    assert not (root / "build_calls.txt").exists()
    assert not (root / "embed_calls.txt").exists()


def test_saved_run_api_resolves_keys_and_limits_implicit_source_trust(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Use one saved stage across all run APIs without trusting a submitted path."""
    root = tmp_path / "project"
    parent = _freeze_retry_plan(root)
    build = execution_module.stage(root / parent.run.stages[0].spec)
    manifest = build.path.relative_to(root)
    external_git = Mock(side_effect=AssertionError("unexpected Git fetch"))
    monkeypatch.setattr("viper._source.fetch_git_file_bytes", external_git)
    monkeypatch.setattr(
        "viper._verification.storage.fetch_git_file_bytes", external_git
    )
    monkeypatch.chdir(root / "project")
    assert run_api.verify_run(run=build.run_id).run_id == build.run_id
    assert run_api.lineage(run=str(manifest)).run_id == build.run_id
    assert run_api.compare_runs(left=build.reference, right=manifest).identical
    restored = run_api.restore_artifacts(run=build.run_id, output=Path("by-id.bin"))
    assert restored.run == build.reference
    assert (root / "by-id.bin").read_bytes() == b"features"
    exported = run_api.export_run(run=build.run_id, output=tmp_path / "bundle")
    assert (exported.bundle_path / "root/resolved.yaml").read_bytes() == (
        build.path.read_bytes()
    )
    with pytest.raises(run_api.ViperError) as denied:
        run_api.verify_run(run=build.path, trusted_source_repositories=frozenset())
    assert denied.value.failure.code == "verification_failed"

    monkeypatch.chdir(tmp_path)
    # A manifest locates data. Only the caller can authorize its source.
    with pytest.raises(run_api.ViperError) as outside:
        run_api.verify_run(run=build.path)
    assert outside.value.failure.code == "verification_failed"
    assert run_api.verify_run(run=build.reference, root=root).run_id == build.run_id
    with scoped_local_resolution(root):
        assert run_api.verify_run(run=build.run_id).run_id == build.run_id

    # A matching origin and warm registry cannot replace the pinned source commit.
    checkout = tmp_path / "other"
    checkout.mkdir()
    (checkout / "viper.toml").write_bytes((root / "viper.toml").read_bytes())
    run_git(checkout, "init", "--quiet")
    run_git(checkout, "config", "user.email", "viper@example.com")
    run_git(checkout, "config", "user.name", "VIPER Test")
    run_git(checkout, "remote", "add", "origin", REPOSITORY)
    run_git(checkout, "commit", "--allow-empty", "-m", "unrelated history")
    monkeypatch.chdir(checkout)
    with pytest.raises(run_api.ViperError) as unrelated:
        run_api.verify_run(run=build.path)
    assert unrelated.value.failure.code == "verification_failed"
    external_git.assert_not_called()


def test_stage_runs_are_complete_independent_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Execute a build and its bound embed independently, including ordinary retry."""
    root = tmp_path / "project"
    parent = _freeze_retry_plan(root)
    original = parent.files[-1].read_bytes()
    stage_paths = {stage.stage_id: root / stage.spec for stage in parent.run.stages}
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ValueError, match="author a standalone plan"):
        execution_module.stage(stage_paths["embed"])

    build = execution_module.stage(stage_paths["prepare"])
    assert build.status == "succeeded"
    assert build.path != parent.files[-1].with_name("resolved.yaml")
    with RunFetcher(root, ArtifactStore(root), REPOSITORY) as fetcher:
        verified = verify_run_result(
            build.record,
            policy=VerificationPolicy(
                trusted_source_repositories=frozenset({REPOSITORY})
            ),
            fetcher=fetcher,
        )
    assert tuple(verified.resolved_stages) == ("prepare",)
    selected = artifact(build.path)
    assert selected._input.run == build.reference
    assert selected.name == "features"
    assert selected.stage_id == "prepare"
    assert selected.run_id == build.run_id
    assert selected == build.output == build.outputs["features"]
    alias = input("renamed", source=selected, path="inputs/copy.bin")
    assert alias.source == selected._input.model_copy(
        update={"path": "inputs/copy.bin"}
    )
    assert selected._input.path != "inputs/copy.bin"
    # The same key selects the producer in lookup, consumption and authoring.
    run_id = build.run_id
    assert run_id == verified.plan.run.run_id
    assert runs.resolve(str(build.path)) == build.reference
    assert runs.resolve(run_id, root=root) == build.reference
    assert artifact(run_id, root=root) == selected
    reader = artifact(run_id, "features", stage="prepare", root=root)
    assert isinstance(reader, Artifact)
    assert reader == artifact(run_id, "features", root=root) == selected
    assert reader.read_bytes() == b"features"
    assert not hasattr(reader, "identity")
    relative_manifest = build.path.relative_to(root)
    # An absolute manifest or local reference also works outside the project.
    assert runs.resolve(build.reference) == build.reference
    assert artifact(build.reference) == selected
    restored = execution_module.restore(build.reference, output=Path("lookup.bin"))
    assert restored.run == build.reference
    assert (root / "lookup.bin").read_bytes() == b"features"
    with scoped_local_resolution(root):
        assert artifact(run_id) == selected
        assert artifact(relative_manifest) == selected
    with monkeypatch.context() as lookup:
        lookup.chdir(root / "project")
        assert runs.resolve(relative_manifest) == build.reference
        assert artifact(str(relative_manifest)) == selected
        restored = execution_module.restore(run_id, output=Path("by-id.bin"))
        assert restored.run == build.reference
        assert (root / "by-id.bin").read_bytes() == b"features"
        default = artifact(run_id)
        assert isinstance(default, Artifact)
        assert default.read_bytes() == b"features"
        assert runs.resolve(run_id) == build.reference
    selector = StageArtifactRef(stage_id="prepare", artifact_name="features")
    snapshot = build.record.attempts[-1]
    with RunFetcher(root, ArtifactStore(root), REPOSITORY) as fetcher:
        attempt = RunAttempt.model_validate(parse_yaml_bytes(fetcher.read(snapshot)))
    source = attempt.resolved_stages[0].snapshot
    registry = ArtifactStore(root).registry
    assert cli_main(["catalog", "retention", str(build.path), "features", "keep"]) == 0
    assert registry.retention(source, selector) == "keep"
    assert (
        cli_main(
            [
                "catalog",
                "retention",
                str(build.path),
                "prepare.features",
                "inherit",
            ]
        )
        == 0
    )
    assert registry.retention(source, selector) == "inherit"
    assert cli_main(["catalog", "retention", str(build.path), "missing", "keep"]) != 0
    assert registry.retention(source, selector) == "inherit"
    authored = call_tool(
        root,
        "execute",
        "freeze_stage_plan",
        {
            "stage_spec": stage_paths["embed"].relative_to(root).as_posix(),
            "inputs": [
                {
                    "name": "features",
                    "run_path": build.path.relative_to(root).as_posix(),
                }
            ],
        },
    )
    assert not authored.is_error, authored.structured_content
    run_spec = Path(authored.structured_content["run_spec"])
    stage_path = Path(authored.structured_content["stage_spec"])
    reference = PlanFile.model_validate(authored.structured_content["reference"])
    derived = RunPlan.model_validate(parse_yaml_bytes(run_spec.read_bytes()))
    assert derived.run_id != parent.run.run_id
    assert derived.source == parent.run.source
    assert len(derived.stages) == 1
    assert not run_spec.with_name("resolved.yaml").exists()
    with pytest.raises(RunError) as caught:
        execution_module.stage(stage_path)
    failed = caught.value.result
    assert failed is not None
    assert failed.record.spec == reference
    result = execution_module.retry(run_spec)
    assert result.status == "succeeded"
    assert result.record.spec == reference
    assert result.record.attempts[:-1] == failed.record.attempts
    with RunFetcher(root, ArtifactStore(root), REPOSITORY) as fetcher:
        verified = verify_run_result(
            result.record,
            policy=VerificationPolicy(
                trusted_source_repositories=frozenset({REPOSITORY})
            ),
            fetcher=fetcher,
        )
    assert tuple(verified.resolved_stages) == ("embed",)
    assert parent.files[-1].read_bytes() == original
    assert not parent.files[-1].with_name("resolved.yaml").exists()
    assert (root / "build_calls.txt").read_text() == "1\n"
    assert (root / "embed_calls.txt").read_text() == "1\n1\n"


def test_retry_reuses_completed_stage_from_failed_attempt(tmp_path: Path) -> None:
    """Republish a verified completed stage and execute only unfinished work."""
    root = tmp_path / "project"
    frozen = _freeze_retry_plan(root)
    with pytest.raises(RunError) as caught:
        execute_attempt(root, frozen.files[-1], plan=frozen.reference)
    failed = caught.value.result
    assert failed is not None

    with pytest.MonkeyPatch.context() as context:
        context.setattr(
            "viper.execution._reuse.verify_run_result",
            lambda *args, **kwargs: pytest.fail(
                "retry reverified the same source run while reusing a stage"
            ),
        )
        result = execute_retry(frozen.files[-1], root=root)
    store = ArtifactStore(root)
    verified = verify_run_result(
        result.record,
        policy=VerificationPolicy(trusted_source_repositories=frozenset({REPOSITORY})),
        fetcher=RunFetcher(root, store, REPOSITORY),
    )
    resolved_prepare = verified.resolved_stages["prepare"]
    assert isinstance(resolved_prepare, ComputationResult)
    assert resolved_prepare.kind == "build"
    completion = resolved_prepare.completion

    assert isinstance(completion, ReusedStageCompletion)
    assert verified.reuse["prepare"].source_attempt == failed.record.attempts[-1]
    assert result.record.attempts[:-1] == failed.record.attempts
    candidates = catalog_reuse_candidates(result.reference, verified)
    recovered_candidate = next(
        item for item in candidates if item.key.stage_id == "prepare"
    )
    assert Catalog(root).reuse_candidate(recovered_candidate.key) == recovered_candidate
    assert (root / "build_calls.txt").read_text(encoding="utf-8") == "1\n"
    assert (root / "embed_calls.txt").read_text(encoding="utf-8") == "1\n1\n"


def test_unpinned_retry_enforces_sealed_download(
    tmp_path: Path, http_source: tuple[str, int], http_bodies: dict[str, bytes]
) -> None:
    """A downstream failure cannot give a later attempt a new content identity."""
    root = tmp_path / "project"
    frozen = _freeze_retry_plan(
        root, download_source=http_source, unpinned_download=True
    )
    original_plan = frozen.files[-1].read_bytes()
    with pytest.raises(RunError) as failed:
        execute_run(frozen.files[-1], root=root)
    assert failed.value.result is not None
    assert failed.value.result.completed_stage_ids == ("download", "prepare")
    http_bodies["/prior"] = b"other"
    with pytest.raises(RunError) as changed:
        execute_retry(frozen.files[-1], root=root)
    assert changed.value.result is not None
    assert changed.value.result.failed_stage_id == "download"
    assert (root / "embed_calls.txt").read_text() == "1\n"
    http_bodies["/prior"] = b"prior"
    successful = execute_retry(frozen.files[-1], root=root)
    assert successful.status == "succeeded"
    assert len(successful.record.attempts) == 3
    assert frozen.files[-1].read_bytes() == original_plan


def test_retry_rejects_tampered_prior_attempt_evidence(tmp_path: Path) -> None:
    """Fail a retry whose retained history contains altered artifact bytes."""
    root = tmp_path / "project"
    frozen = _freeze_retry_plan(root)
    with pytest.raises(RunError) as caught:
        execute_attempt(root, frozen.files[-1], plan=frozen.reference)
    failed = caught.value.result
    assert failed is not None
    snapshot = failed.latest_attempt.resolved_stages[0].snapshot
    assert isinstance(snapshot, LocalStageResultSnapshotRef)
    store = ArtifactStore(root)
    member = next(
        file
        for file in store.snapshot_files(snapshot)
        if file.path.endswith("/artifacts/prepare/features/features.bin")
    )
    artifact = store.resolve(resolve_snapshot_file_ref(snapshot, member))
    artifact.write_bytes(b"tampered")

    head = failed.path.read_bytes()
    with pytest.raises(RunAdmissionError) as retried:
        execute_retry(frozen.files[-1], root=root)

    assert retried.value.reason == "corrupt_history"
    assert retried.value.result is None
    assert failed.path.read_bytes() == head
    assert (root / "build_calls.txt").read_text(encoding="utf-8") == "1\n"
    with pytest.raises(VerificationError, match="SHA-256 mismatch"):
        verify_run_result(
            failed.record,
            policy=VerificationPolicy(
                trusted_source_repositories=frozenset({REPOSITORY})
            ),
            fetcher=RunFetcher(root, ArtifactStore(root), REPOSITORY),
        )


def test_retry_setup_failure_releases_run_lock(tmp_path: Path) -> None:
    """Release the run lock when prior-attempt verification fails during setup."""
    root = tmp_path / "project"
    frozen = _freeze_retry_plan(root)
    with pytest.raises(RunError) as caught:
        execute_attempt(root, frozen.files[-1], plan=frozen.reference)
    failed = caught.value.result
    assert failed is not None
    stored_at = failed.record.attempts[-1].stored_at
    assert is_local_file(stored_at)
    stored_attempt = ArtifactStore(root).resolve(stored_at)
    stored_attempt.write_bytes(stored_attempt.read_bytes() + b"\n")

    for _ in range(2):
        with pytest.raises(RunAdmissionError, match="attempt.identity") as rejected:
            execute_attempt(
                root,
                frozen.files[-1],
                plan=frozen.reference,
                retry=True,
            )
        assert rejected.value.reason == "corrupt_history"


def test_retry_reuses_completed_stage_across_repeated_failures(tmp_path: Path) -> None:
    """Carry a verified reused stage through more than one failed retry."""
    root = tmp_path / "project"
    frozen = _freeze_retry_plan(root)
    (root / "embed_failures_remaining.txt").write_text("2\n", encoding="utf-8")

    with pytest.raises(RunError):
        execute_attempt(root, frozen.files[-1], plan=frozen.reference)
    with pytest.raises(RunError) as first_retry:
        execute_retry(frozen.files[-1], root=root)
    first_retry_result = first_retry.value.result
    assert first_retry_result is not None

    store = ArtifactStore(root)
    failed_verified = verify_run_result(
        first_retry_result.record,
        policy=VerificationPolicy(trusted_source_repositories=frozenset({REPOSITORY})),
        fetcher=RunFetcher(root, store, REPOSITORY),
    )
    assert "prepare" in failed_verified.attempt_reuse[2]

    result = execute_retry(frozen.files[-1], root=root)
    verified = verify_run_result(
        result.record,
        policy=VerificationPolicy(trusted_source_repositories=frozenset({REPOSITORY})),
        fetcher=RunFetcher(root, store, REPOSITORY),
    )
    assert (
        verified.reuse["prepare"].source_attempt
        == first_retry_result.record.attempts[-1]
    )
    assert (root / "build_calls.txt").read_text(encoding="utf-8") == "1\n"
    assert (root / "embed_calls.txt").read_text(encoding="utf-8") == "1\n1\n1\n"


def test_retry_finds_completed_stage_before_empty_failed_retry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reuse earlier work when an intervening retry completed no stages."""
    root = tmp_path / "project"
    frozen = _freeze_retry_plan(root)
    with pytest.raises(RunError):
        execute_attempt(root, frozen.files[-1], plan=frozen.reference)

    report = SimpleNamespace(
        ready=False,
        checks=(SimpleNamespace(code="source_changed", status="failure"),),
    )
    with monkeypatch.context() as context:
        context.setattr(
            "viper.execution._attempt.preflight_plan", lambda *a, **k: report
        )
        with pytest.raises(RunError):
            execute_retry(frozen.files[-1], root=root)

    result = execute_retry(frozen.files[-1], root=root)
    store = ArtifactStore(root)
    verified = verify_run_result(
        result.record,
        policy=VerificationPolicy(trusted_source_repositories=frozenset({REPOSITORY})),
        fetcher=RunFetcher(root, store, REPOSITORY),
    )
    assert verified.reuse["prepare"].source_attempt == result.record.attempts[0]
    assert (root / "build_calls.txt").read_text(encoding="utf-8") == "1\n"
    assert (root / "embed_calls.txt").read_text(encoding="utf-8") == "1\n1\n"


def test_workspace_config_helper_change_invalidates_reuse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Execute both revisions when config behavior changes outside its class body."""
    root = tmp_path / "project"
    root.mkdir()
    run_git(root, "init", "--quiet")
    run_git(root, "config", "user.email", "viper@example.com")
    run_git(root, "config", "user.name", "VIPER Test")
    run_git(root, "remote", "add", "origin", REPOSITORY)
    config_path = root / "config_values.py"
    source = root / "compute.py"
    loader_path = root / "config_test_loader.py"
    loader_path.write_text("def load(path):\n    return path.read_bytes()\n")
    source.write_text(
        "from config_values import Selected\n"
        "from viper.stages import build\n"
        "@build(config=Selected)\n"
        "def prepare(context):\n"
        "    target = context.outputs['model']\n"
        "    target.parent.mkdir(parents=True, exist_ok=True)\n"
        "    target.write_bytes(str(context.config.value()).encode())\n"
    )
    (root / "environment.yml").write_text("name: viper-test\n")
    (root / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
    )
    monkeypatch.syspath_prepend(str(root))
    policy = VerificationPolicy(trusted_source_repositories=frozenset({REPOSITORY}))
    fetcher = RunFetcher(root, ArtifactStore(root), REPOSITORY)
    applications = []
    keys = []
    for value in (2, 19):
        config_path.write_text(
            "from viper.config import BuildConfig\n"
            f"def helper(): return {value}\n"
            "class Selected(BuildConfig):\n"
            "    count: int = 3\n"
            "    def value(self): return helper() * self.count\n"
        )
        run_git(
            root,
            "add",
            "config_values.py",
            "compute.py",
            "config_test_loader.py",
            "environment.yml",
            "viper.toml",
        )
        run_git(root, "commit", "--quiet", "-m", f"helper {value}")
        commit = run_git(root, "rev-parse", "HEAD")
        for name, path in (
            ("config_values", config_path),
            ("compute", source),
            ("config_test_loader", loader_path),
        ):
            spec = importlib.util.spec_from_file_location(name, path)
            assert spec is not None and spec.loader is not None
            module = importlib.util.module_from_spec(spec)
            monkeypatch.setitem(sys.modules, name, module)
            spec.loader.exec_module(module)
        module = sys.modules["compute"]
        prepared = stage(
            module.prepare,
            outputs={
                "model": output(
                    relative_path="model.bin",
                    loader=sys.modules["config_test_loader"].load,
                    data_role=DataRole.TRAIN,
                )
            },
        )
        authored = experiment(
            experiment_id="config_behavior",
            variants={
                "baseline": variant(
                    levels={},
                    stages={"prepare": prepared},
                    estimator=prepared.outputs["model"],
                )
            },
            replicates={"r1": replicate("r1", seed=7)},
        )
        source_ref = GitSource.model_validate(
            {"repository": REPOSITORY, "commit": commit}
        )
        frozen = freeze_run_plan(
            plan(
                experiment=authored,
                variant="baseline",
                replicate="r1",
                source=source_ref,
                env=LocalEnvSpec(
                    lockfile=GitFileRef(
                        repository=source_ref.repository,
                        commit=commit,
                        path="environment.yml",
                    ),
                    python_env=python_environment(),
                ),
                runtime=reproducibility(),
            ),
            root=root,
        )
        result = execute_attempt(root, frozen.files[-1], plan=frozen.reference)
        assert isinstance(result, RunExecutionResult)
        verified = verify_run_result(result.record, policy=policy, fetcher=fetcher)
        assert verified.reuse == {}
        assert len(verified.attempts[-1].invocations) == 1
        application = verified.plan.stages["prepare"]
        assert isinstance(application, ComputationApplication)
        applications.append(application)
        resolved = verified.resolved_stages["prepare"].artifacts["model"]
        assert isinstance(resolved, ResolvedSingleFileArtifact)
        assert (
            resolved.file.sha256 == hashlib.sha256(str(value * 3).encode()).hexdigest()
        )
        keys.append(catalog_reuse_candidates(result.reference, verified)[0].key)
    first, second = applications
    assert first.implementation == second.implementation
    assert first.config_type.definition_sha256 == second.config_type.definition_sha256
    assert first.config_type.schema_sha256 == second.config_type.schema_sha256
    assert first.config_type.sha256 != second.config_type.sha256
    assert keys[0] != keys[1]


@pytest.mark.parametrize(
    "scenario",
    (
        "automatic",
        "manual",
        "never",
        "seed_mismatch",
        "index_failure",
        "index_interrupt",
    ),
)
def test_verified_reuse_skips_stage_process(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    scenario: str,
) -> None:
    """Reuse exact matches by default; preserve opt-out and failed-index behavior."""
    root = tmp_path / "project"
    root.mkdir()
    run_git(root, "init", "--quiet")
    run_git(root, "config", "user.email", "viper@example.com")
    run_git(root, "config", "user.name", "VIPER Test")
    run_git(root, "remote", "add", "origin", REPOSITORY)

    source = root / "project/plan.py"
    source.parent.mkdir()
    source.write_text(
        "from pathlib import Path\n"
        "from viper import config\n"
        "from viper.metrics import metric\n"
        "from viper.stages import StageContext, train\n\n"
        "@metric\n"
        "def loss(values):\n"
        "    return sum(values) / len(values)\n\n"
        "@train(config=config.TrainConfig)\n"
        "def train_model(context: StageContext[config.TrainConfig]):\n"
        "    marker = Path('worker_calls.txt')\n"
        "    marker.write_text(marker.read_text() + '1\\n' if marker.exists() "
        "else '1\\n')\n"
        "    model = context.outputs['model']\n"
        "    model.parent.mkdir(parents=True, exist_ok=True)\n"
        "    model.write_bytes(context.inputs['dataset'].read_bytes())\n"
        "    context.outputs['resume_state'].write_bytes(b'state')\n"
        "    context.metrics[loss].evaluate([1.0], epoch=0, step=1)\n\n"
        "def load(path):\n"
        "    return path.read_bytes()\n\n"
        "def load_state(path):\n"
        f"    return {resume_state().model_dump(mode='python')!r}\n",
        encoding="utf-8",
    )
    dataset = root / "inputs/raw/dataset.bin"
    dataset.parent.mkdir(parents=True)
    dataset.write_bytes(b"dataset")
    (root / "environment.yml").write_text("name: viper-test\n", encoding="utf-8")
    (root / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
    )
    run_git(root, "add", ".")
    run_git(root, "commit", "--quiet", "-m", "source")
    source_commit = run_git(root, "rev-parse", "HEAD")

    module_spec = importlib.util.spec_from_file_location("project.plan", source)
    assert module_spec is not None and module_spec.loader is not None
    module = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(module)
    loss = measure(module.loss, config=current_config.MetricConfig())
    trained = stage(
        module.train_model,
        config=current_config.TrainConfig(),
        inputs={
            "dataset": external_input(
                "dataset",
                path="inputs/raw/dataset.bin",
                data_role=DataRole.TRAIN,
            )
        },
        outputs={
            "model": output(
                relative_path="model.bin",
                loader=module.load,
                data_role=DataRole.TRAIN,
            ),
            "resume_state": output(
                relative_path="resume_state.bin",
                loader=module.load_state,
                data_role=DataRole.TRAIN,
            ),
        },
        computations=(loss,),
        objective=minimize(loss),
    )
    assert isinstance(trained.spec, ComputationDraft)
    assert trained.spec.reuse == "verified"
    if scenario == "never":
        trained = trained.model_copy(
            update={"spec": trained.spec.model_copy(update={"reuse": "never"})}
        )
    authored = experiment(
        experiment_id="reuse",
        variants={
            "baseline": variant(
                levels={},
                stages={"train": trained},
                estimator=trained.outputs["model"],
            )
        },
        replicates={"r1": replicate("r1", seed=7), "r2": replicate("r2", seed=8)},
    )
    source_ref = GitSource.model_validate(
        {"repository": REPOSITORY, "commit": source_commit}
    )
    environment = LocalEnvSpec(
        lockfile=GitFileRef(
            repository=source_ref.repository,
            commit=source_commit,
            path="environment.yml",
        ),
        python_env=python_environment(),
    )

    first_plan = plan(
        experiment=authored,
        variant="baseline",
        replicate="r1",
        source=source_ref,
        env=environment,
        runtime=reproducibility(),
    )
    first_frozen = freeze_run_plan(first_plan, root=root)
    assert not Catalog(root).path.exists()
    if scenario in ("index_failure", "index_interrupt"):

        def fail_registration(self: Catalog, source: CatalogRunSource) -> None:
            """Simulate an unavailable derived index after the result is saved."""
            if scenario == "index_interrupt":
                raise KeyboardInterrupt("indexing interrupted")
            raise sqlite3.OperationalError("catalog unavailable")

        monkeypatch.setattr(Catalog, "index_run", fail_registration)
    verifier_calls: list[RunResult] = []
    original_verifier = _attempt.verify_run_result

    def count_verification(
        value: RunResult, *, policy: VerificationPolicy, fetcher: RunFetcher
    ) -> VerifiedRunResult:
        """Count calls to the existing completion verifier."""
        verifier_calls.append(value)
        return original_verifier(value, policy=policy, fetcher=fetcher)

    monkeypatch.setattr(_attempt, "verify_run_result", count_verification)
    first = execute_attempt(
        root,
        first_frozen.files[-1],
        plan=first_frozen.reference,
    )
    assert isinstance(first, RunExecutionResult)
    store = ArtifactStore(root)
    fetcher = RunFetcher(root, store, REPOSITORY)
    policy = VerificationPolicy(trusted_source_repositories=frozenset({REPOSITORY}))
    first_verified = verify_run_result(
        first.record,
        policy=policy,
        fetcher=fetcher,
    )
    assert all(
        candidate.key.schema_version == 6
        for candidate in catalog_reuse_candidates(first.reference, first_verified)
    )
    if scenario == "manual":
        Catalog(root).rebuild(
            runs=(
                CatalogRunSource(
                    reference=first.reference,
                    verified=first_verified,
                    reuse_candidates=catalog_reuse_candidates(
                        first.reference,
                        first_verified,
                    ),
                ),
            )
        )
    elif scenario not in ("index_failure", "index_interrupt"):
        assert Catalog(root).runs().items[0].run == first.reference
        candidates = catalog_reuse_candidates(first.reference, first_verified)
        assert Catalog(root).reuse_candidate(candidates[0].key) == candidates[0]
    second_plan = plan(
        experiment=authored,
        variant="baseline",
        replicate="r2" if scenario == "seed_mismatch" else "r1",
        source=source_ref,
        env=environment,
        runtime=reproducibility(),
    )
    second_frozen = freeze_run_plan(second_plan, root=root)
    second = execute_attempt(
        root,
        second_frozen.files[-1],
        plan=second_frozen.reference,
    )
    assert isinstance(second, RunExecutionResult)
    second_verified = verify_run_result(
        second.record,
        policy=policy,
        fetcher=fetcher,
    )
    reused_train = second_verified.resolved_stages["train"]
    assert isinstance(reused_train, ComputationResult)
    assert reused_train.kind == "train"
    assert reused_train.artifacts[keys.MODEL].relative_path == "model.bin"
    assert reused_train.artifacts[keys.RESUME_STATE].relative_path == "resume_state.bin"
    completion = reused_train.completion

    assert len(verifier_calls) == 2
    if scenario in ("automatic", "manual"):
        assert isinstance(completion, ReusedStageCompletion)
        assert second_verified.attempts[-1].invocations == ()
        assert (root / "worker_calls.txt").read_text(encoding="utf-8") == "1\n"
        assert tuple(second_verified.reuse) == ("train",)
        assert second_verified.reuse["train"].source_run == first.reference
        assert second_verified.reuse["train"].key.schema_version == 6
        # Reuse points to the producer's occurrence and adds no consumer row.
        (row,) = Catalog(root).measurements().items
        assert row.run == first.reference
        assert row.measurement == second_verified.reuse["train"].metrics[0].measurement
        assert row.run_id == first_verified.plan.run.run_id
        assert row.attempt_id == first_verified.attempts[-1].attempt_id
        assert row.citation.selector == () and row.position == 0
        catalog = Catalog(root)
        assert row.citation and isinstance(catalog.resolve(row.citation), o.Result)
        citations = [
            a.citation for a in catalog.artifacts().items if a.stage_id == "train"
        ]
        models = [r for r in citations if r and r.selector == ("model",)]
        resumes = [r for r in citations if r and r.selector == ("resume_state",)]
        assert models and resumes and len(set(models)) == len(set(resumes)) == 1
        assert models[0].digest == resumes[0].digest
        assert models[0] != resumes[0]
        assert isinstance(catalog.resolve(models[0]), o.ArtifactRef)
    else:
        assert not isinstance(completion, ReusedStageCompletion)
        assert len(second_verified.attempts[-1].invocations) == 1
        assert (root / "worker_calls.txt").read_text(encoding="utf-8") == "1\n1\n"
        assert second_verified.reuse == {}
    if scenario in ("index_failure", "index_interrupt"):
        assert "Completed run" in caplog.text
        message = (
            "indexing interrupted"
            if scenario == "index_interrupt"
            else "catalog unavailable"
        )
        assert message in caplog.text
        assert "catalog_rebuild" in caplog.text
        assert not Catalog(root).path.exists()
    else:
        assert {item.run.sha256: item.run for item in Catalog(root).runs().items} == {
            first.reference.sha256: first.reference,
            second.reference.sha256: second.reference,
        }
    if scenario == "automatic":
        third_frozen = freeze_run_plan(
            plan(
                experiment=authored,
                variant="baseline",
                replicate="r1",
                source=source_ref,
                env=environment,
                runtime=reproducibility(),
            ),
            root=root,
        )
        third = execute_attempt(
            root, third_frozen.files[-1], plan=third_frozen.reference
        )
        assert isinstance(third, RunExecutionResult)
        third_verified = verify_run_result(third.record, policy=policy, fetcher=fetcher)
        assert third_verified.reuse["train"].source_run == first.reference
        assert third_verified.attempts[-1].invocations == ()
        assert (root / "worker_calls.txt").read_text(encoding="utf-8") == "1\n"
        assert len(Catalog(root).runs().items) == 3
        assert len(verifier_calls) == 3

        index = Catalog(root)
        index.path.unlink()
        assert index.scan().accepted == 3
        assert len(index.runs().items) == 3
        again = index.scan()
        assert again.accepted == 0
        assert again.journal_references == again.already_indexed == 3
        assert again.terminal_files == 3
        assert again.unregistered == again.unjournaled == ()

        receiving = tmp_path / "receiving"
        run_git(root, "worktree", "add", "--detach", str(receiving), source_commit)
        ledger = tmp_path / "ledger.csv"
        with ledger.open("w", newline="") as stream:
            fields = ("workspace", "source_key", "run_id", "terminal_path")
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            for item in index.runs().items:
                writer.writerow(
                    {
                        "workspace": str(root),
                        "source_key": document_digest(item.run),
                        "run_id": str(item.run_id),
                        "terminal_path": item.run.stored_at.path,
                    }
                )
        report = tmp_path / "repair.json"
        assert repair(receiving, ledger, report)["counts"] == {"indexed": 3}
        assert {item.run for item in Catalog(receiving).runs().items} == {
            first.reference,
            second.reference,
            third.reference,
        }
        assert repair(receiving, ledger, report)["counts"] == {"already_indexed": 3}
        receiving_index = Catalog(receiving)
        receiving_index.path.unlink()
        assert receiving_index.scan().accepted == 3
        assert len(receiving_index.runs().items) == 3


def _promotion_graph(root: Path, *, numeric_model: bool = False) -> SimpleNamespace:
    """Build a saved run whose HF attempt refers to GCS stage files."""
    frozen = _freeze_retry_plan(root, numeric_model=numeric_model)
    with pytest.raises(RunError):
        execute_attempt(root, frozen.files[-1], plan=frozen.reference)
    completed = execute_retry(frozen.files[-1], root=root)
    provider = InMemoryViperCloudProvider(root)
    cloud = ViperCloud(root, GcsRepository(bucket=provider.bucket), provider=provider)
    record = completed.record
    assert len(record.attempts) == 2
    store = ArtifactStore(root)
    first, attempt = record.attempts
    snapshot, (member,) = cloud.publish(
        ViperCloudDestination(owner="machina", workspace="models"),
        {first.stored_at.path: store.read(first)},
    )
    first_copy = resolve_snapshot_file_ref(snapshot, member)
    first = type(first).model_validate(
        {**first.model_dump(), **first_copy.model_dump()}
    )
    attempt_raw = store.read(attempt)
    hf_location = StoredFile(
        snapshot=HuggingFaceStageResultSnapshotRef(
            repository="owner/attempts", repo_type="dataset", commit="e" * 40
        ),
        path=attempt.stored_at.path,
    )
    changed = type(attempt).model_validate(
        {**attempt.model_dump(), "stored_at": hf_location}
    )
    record = record.model_copy(update={"attempts": (first, changed)})
    raw = serialize_document(record)
    (local,) = ArtifactStore(root).resolved_files({"selected/run.yaml": raw})
    selected = RunFile(**local.model_dump(exclude={"kind"}))
    hf = Mock(spec=ViperCloud)
    hf.provider = Mock(spec=ViperCloudProvider)
    hf.fetch.side_effect = lambda location: (
        attempt_raw if location == hf_location else b"missing"
    )

    def hf_file(reference: ResolvedFileRef, destination: Path) -> Path:
        """Restore the saved test document after a task clears its cache."""
        raw = hf.fetch(reference.stored_at)
        assert len(raw) == reference.bytes
        assert hashlib.sha256(raw).hexdigest() == reference.sha256
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(raw)
        return destination

    hf.fetch_to_path.side_effect = hf_file
    hf.list_files.return_value = (
        SnapshotFileRef(
            path=hf_location.path,
            bytes=len(attempt_raw),
            sha256=hashlib.sha256(attempt_raw).hexdigest(),
        ),
    )
    return SimpleNamespace(
        root=root,
        selected=selected,
        cloud=cloud,
        hf=hf,
        hf_location=hf_location,
        source=frozen.run.source,
    )


@pytest.fixture(scope="module")
def promotion_graph(tmp_path_factory: pytest.TempPathFactory) -> SimpleNamespace:
    """Share the saved three-backend graph between publication tests."""
    return _promotion_graph(tmp_path_factory.mktemp("promotion-source"))


@pytest.fixture(scope="module")
def promotion_model(tmp_path_factory: pytest.TempPathFactory) -> SimpleNamespace:
    """Save a small numerical model for a fresh-process recovery test."""
    return _promotion_graph(
        tmp_path_factory.mktemp("promotion-model"), numeric_model=True
    )


def test_promotion_discovers_mixed_cloud_ancestors(
    promotion_graph: SimpleNamespace,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """List a local run's HF and GCS files using document reads only."""
    case = promotion_graph

    def source_client(root, reference):
        """Choose the source client from each saved address."""
        if isinstance(reference, StoredFile):
            reference = reference.snapshot
        return case.hf if reference.kind == "huggingface" else case.cloud

    monkeypatch.setattr(ViperCloud, "for_reference", source_client)
    destination = Mock(spec=ViperCloud)
    fetcher = RunFetcher(tmp_path, ArtifactStore(tmp_path), REPOSITORY)
    original = case.cloud.fetch
    reads = []

    def metadata_only(location):
        """Reject artifact downloads during file discovery."""
        assert "/artifacts/" not in location.path
        reads.append(location)
        return original(location)

    monkeypatch.setattr(case.cloud, "fetch", metadata_only)
    promoter = RunGraphReader(fetcher=fetcher, error_type=RunPromotionError)
    inventory = PromotionInventory(roots=(case.selected,), required_files={})
    order = promoter.discover_inventory(inventory)
    assert {snapshot.kind for snapshot in order} >= {"local", "gcs", "huggingface"}
    assert any("/artifacts/" in file.path for file in promoter.source_files)
    assert case.hf_location in promoter.source_files
    assert len(order) == len(set(order))
    destination.publish.assert_not_called()
    assert len(reads) == len(set(reads))
    (supporting,) = ArtifactStore(tmp_path).resolved_files(
        {"source-records/prior.json": b'{"source": "saved prior"}'}
    )
    required = inventory.model_copy(update={"required_files": {"prior": supporting}})
    with pytest.raises(RunPromotionError, match="inventory item is unreachable"):
        promoter.discover_inventory(required)
    promoter.discover_inventory(
        required.model_copy(update={"supporting_roots": (supporting,)})
    )
    assert promoter.source_files[supporting.stored_at] == (
        supporting.bytes,
        supporting.sha256,
    )
    missing = ResolvedFileRef(
        stored_at=case.hf_location.model_copy(update={"path": "absent.bin"}),
        bytes=1,
        sha256="0" * 64,
    )
    with pytest.raises(RunPromotionError, match="inventory item is unreachable"):
        promoter.discover_inventory(
            inventory.model_copy(update={"required_files": {"missing": missing}})
        )
    wrong = case.selected.model_copy(update={"sha256": "0" * 64})
    with pytest.raises(RunPromotionError, match="conflicting source identity"):
        promoter.discover_reference(wrong)
    promoter._reading.append(case.selected.stored_at)
    with pytest.raises(RunPromotionError, match="storage cycle"):
        promoter.discover_reference(case.selected)
    promoter._reading.clear()
    destination.publish.assert_not_called()


def test_promotion_rejects_legacy_address_without_reading() -> None:
    """Reject the retired provider-neutral source at the protocol boundary."""
    with pytest.raises(ValidationError) as rejected:
        RunFile.model_validate(
            {
                "stored_at": {
                    "kind": "viper_cloud",
                    "owner": "machina",
                    "workspace": "models",
                    "revision": "a" * 64,
                    "path": "run.yaml",
                },
                "bytes": 1,
                "sha256": "b" * 64,
            }
        )
    assert any(
        error["loc"][0] == "stored_at"
        and error["loc"][-1] == "kind"
        and error["type"] == "extra_forbidden"
        and error["input"] == "viper_cloud"
        for error in rejected.value.errors()
    )


def test_republication_preserves_files_and_follows_new_references(
    promotion_graph: SimpleNamespace,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify unchanged HF copies with the original workspace and hosts blocked."""
    case = promotion_graph
    api = MemoryHub(tmp_path / "hub-cache")
    repository = HuggingFaceRepository(
        repository="owner/additional", repo_type="dataset"
    )
    provider = HuggingFaceProvider(
        tmp_path, repository.repository, "dataset", api=cast(Any, api)
    )
    downloads = Mock(wraps=api.download)
    responses = Mock(wraps=api.response)
    monkeypatch.setattr(provider, "_download", downloads)
    target = ViperCloud(tmp_path, repository, provider=provider)

    def choose_cloud(root, reference):
        """Read only the repository named by each original or copied reference."""
        if isinstance(reference, StoredFile):
            reference = reference.snapshot
        if reference.kind == "huggingface":
            return target if reference.repository == repository.repository else case.hf
        return case.cloud

    monkeypatch.setattr(ViperCloud, "for_reference", choose_cloud)
    inventory = PromotionInventory(roots=(case.selected,), required_files={})
    before = case.cloud.provider.uploads.copy()
    destination = ViperCloudDestination(owner="machina", workspace="models")
    with httpx.Client(transport=httpx.MockTransport(responses)) as client:
        monkeypatch.setattr("viper.huggingface.get_session", lambda: client)
        with (
            RunFetcher(tmp_path, ArtifactStore(tmp_path), REPOSITORY) as fetcher,
            PublicationJournal(
                tmp_path / "progress.json", "a" * 64, target, destination
            ) as journal,
        ):
            copies, (published,), _ = publish_exact_graph(
                inventory,
                fetcher=fetcher,
                journal=journal,
                trusted_source_repositories=frozenset({REPOSITORY}),
            )
        assert is_huggingface_file(published.stored_at)
        assert published.sha256 == case.selected.sha256
        assert published.bytes == case.selected.bytes
        assert all(copy.source_files == copy.expected.files for copy in copies)
        assert set(discovered_copies(provider, destination)) == set(copies)
        # Each new destination member is checked once. A cold restore is separate.
        expected = sorted(
            (copy.published.commit, f"files/{member.path}")
            for copy in copies
            if isinstance(copy.published, HuggingFaceStageResultSnapshotRef)
            for member in copy.source_files
        )
        observed = sorted(
            (call.args[0].snapshot.commit, call.args[0].path)
            for call in downloads.call_args_list
            if call.args[0].path.startswith("files/")
        )
        assert observed == expected
        assert not any(
            "/files/" in call.args[0].url.path for call in responses.call_args_list
        )

        def destination_only(root, reference):
            """Fail any attempt to read an original cloud repository."""
            if isinstance(reference, StoredFile):
                reference = reference.snapshot
            assert reference.kind == "huggingface"
            assert reference.repository == repository.repository
            return target

        monkeypatch.setattr(ViperCloud, "for_reference", destination_only)

        fresh = tmp_path / "restored"
        fresh.mkdir()
        offline = case.root.with_name(case.root.name + "-offline")
        case.root.rename(offline)
        shutil.copytree(offline / ".git", fresh / ".git")
        (fresh / "viper.toml").write_text(
            '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
        )
        try:
            import_publication_copies(copies, root=fresh)
            with RunFetcher(fresh, ArtifactStore(fresh), REPOSITORY) as fetcher:
                raw = fetcher.read(case.selected)
                assert hashlib.sha256(raw).hexdigest() == published.sha256
                verified = verify_run_result(
                    RunResult.model_validate(parse_yaml_bytes(raw)),
                    policy=VerificationPolicy(
                        trusted_source_repositories=frozenset({REPOSITORY})
                    ),
                    fetcher=fetcher,
                )
                assert len(verified.attempts) == 2
                assert verified.reuse
        finally:
            offline.rename(case.root)
    assert before == case.cloud.provider.uploads


@pytest.mark.parametrize("interrupted", (False, True))
def test_republication_obeys_resource_limits(
    promotion_graph: SimpleNamespace,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    interrupted: bool,
) -> None:
    """Copy a connected graph within its budget and retain interrupted progress."""
    case = promotion_graph
    limits = TransferLimits(
        staging_bytes=8_000_000, cache_bytes=4_000_000, connections=2
    )
    space = TransferSpace(tmp_path / "work", limits)
    api = MemoryHub(space.cache / "hub")
    api.fail_after_commit = interrupted
    provider = HuggingFaceProvider(
        tmp_path, "owner/additional", "dataset", api=cast(Any, api)
    )
    monkeypatch.setattr(provider, "_download", api.download)
    target = ViperCloud(
        tmp_path,
        HuggingFaceRepository(repository="owner/additional", repo_type="dataset"),
        provider=provider,
    )
    client = httpx.Client(transport=httpx.MockTransport(api.response))
    monkeypatch.setattr("viper.huggingface.get_session", lambda: client)
    monkeypatch.setattr(
        "viper.huggingface._configure_transfer_network", lambda connections: None
    )
    case.hf.provider = Mock()

    def choose_cloud(root, reference):
        """Keep the original graph's clients separate from the additional host."""
        if isinstance(reference, StoredFile):
            reference = reference.snapshot
        if reference.kind == "huggingface":
            return target if reference.repository == "owner/additional" else case.hf
        return case.cloud

    monkeypatch.setattr(ViperCloud, "for_reference", choose_cloud)
    fetcher = RunFetcher(
        tmp_path, ArtifactStore(tmp_path), REPOSITORY, cache_root=space.cache
    )
    destination = ViperCloudDestination(owner="machina", workspace="models")
    before = case.cloud.provider.uploads.copy()
    progress = tmp_path / "progress.json"
    with client, PublicationJournal(progress, "a" * 64, target, destination) as journal:
        journal.space = space
        inventory = PromotionInventory(roots=(case.selected,), required_files={})
        if interrupted:
            with pytest.raises(RunPromotionError, match="outcome is unresolved"):
                publish_exact_graph(
                    inventory,
                    fetcher=fetcher,
                    journal=journal,
                    trusted_source_repositories=frozenset({REPOSITORY}),
                )
            assert progress.is_file()
            assert any(
                copy.published is None for copy in journal.progress.copies.values()
            )
        else:
            copies, (published,), _ = publish_exact_graph(
                inventory,
                fetcher=fetcher,
                journal=journal,
                trusted_source_repositories=frozenset({REPOSITORY}),
            )
            assert is_huggingface_file(published.stored_at)
            assert published.sha256 == case.selected.sha256
            assert all(copy.published is not None for copy in copies)
            assert directory_bytes(fetcher.store.downloads.root) == 0
        space.check()
    assert 0 < space.peak_bytes <= limits.staging_bytes
    assert space.peak_cache_bytes <= limits.cache_bytes
    assert case.cloud.provider.uploads == before


@pytest.mark.parametrize("change", ("valid", "bytes", "missing", "extra"))
def test_republication_rejects_changed_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    """Require the original bytes and complete member set for every accepted copy."""
    root = tmp_path
    store = ArtifactStore(root)
    originals = {"run.yaml": b"seed: 7\n", "weights.bin": b"weights"}
    source = store.snapshot(originals)
    members = store.snapshot_files(source)
    inventory = SnapshotInventory(source=source, source_files=members)
    provider = InMemoryViperCloudProvider(root)
    cloud = install_in_memory_cloud(monkeypatch, root, provider)
    destination = ViperCloudDestination(owner="owner", workspace="copies")
    changed: dict[str, PublicationSource] = dict(originals)
    if change == "bytes":
        changed["run.yaml"] = b"seed: 8\n"
    elif change == "missing":
        del changed["weights.bin"]
    elif change == "extra":
        changed["extra.bin"] = b"extra"
    with PublicationJournal(
        root / "progress.json", "a" * 64, cloud, destination
    ) as journal:
        if change == "valid":
            copy = journal.publish(inventory, changed)
            fresh = root / "fresh"
            fresh.mkdir()
            import_publication_copies((copy,), root=fresh)
            for member in members:
                assert (
                    ArtifactStore(fresh).read(resolve_snapshot_file_ref(source, member))
                    == originals[member.path]
                )
        else:
            with pytest.raises(RunPromotionError, match="inventory differs"):
                journal.publish(inventory, changed)
            assert not provider.upload_calls
            assert not journal.progress.copies
            # Even a real, sealed remote snapshot cannot establish a forged binding.
            published, files = cloud.publish(destination, changed)
            original_copy = journal.publish(inventory, dict(originals))
            forged = original_copy.model_copy(
                update={
                    "published": published,
                    "expected": RevisionManifest(
                        owner=destination.owner,
                        workspace=destination.workspace,
                        revision=manifest_revision(files),
                        files=files,
                    ),
                }
            )
            fresh = root / "fresh"
            fresh.mkdir()
            with pytest.raises(ValueError, match="cloud copy contains different files"):
                import_publication_copies((forged,), root=fresh)
            assert ArtifactStore(fresh).registry.snapshot(source) is None


@pytest.mark.parametrize("change", ("none", "owner", "workspace", "revision", "files"))
def test_republication_rejects_changed_manifest_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    """Reject changed owner, workspace, revision, or membership at both boundaries."""
    api = MemoryHub(tmp_path / "hub")
    repository = HuggingFaceRepository(repository="owner/copies", repo_type="dataset")
    provider = HuggingFaceProvider(
        tmp_path, repository.repository, "dataset", api=cast(Any, api)
    )
    monkeypatch.setattr(provider, "_download", api.download)
    cloud = ViperCloud(tmp_path, repository, provider=provider)
    client = httpx.Client(transport=httpx.MockTransport(api.response))
    monkeypatch.setattr("viper.huggingface.get_session", lambda: client)
    monkeypatch.setattr(ViperCloud, "for_reference", lambda *args: cloud)
    store = ArtifactStore(tmp_path)
    source = store.snapshot({"file.bin": b"x"})
    files = (
        SnapshotFileRef(
            path="file.bin", bytes=1, sha256=hashlib.sha256(b"x").hexdigest()
        ),
    )
    with (
        client,
        PublicationJournal(
            tmp_path / "progress.json",
            "a" * 64,
            cloud,
            ViperCloudDestination(owner="owner", workspace="models"),
        ) as journal,
    ):
        copy = journal.publish(
            SnapshotInventory(source=source, source_files=files), {"file.bin": b"x"}
        )
        published = copy.published
        assert published is not None
        manifest = copy.expected
        if change != "none":
            value = (
                ()
                if change == "files"
                else "b" * 64
                if change == "revision"
                else "changed"
            )
            manifest = manifest.model_copy(update={change: value})
        fresh = tmp_path / "fresh"
        fresh.mkdir()
        for verify, error_type, message in (
            (
                lambda: cloud.verify_copy(copy),
                ViperCloudError,
                "snapshot copy manifest differs",
            ),
            (
                lambda: import_publication_copies((copy,), root=fresh),
                VerificationError,
                "cloud inventory differs",
            ),
        ):
            if change == "none":
                verify()
            else:
                with monkeypatch.context() as context:
                    context.setattr(provider, "read_manifest", lambda *_: manifest)
                    with pytest.raises(error_type, match=message):
                        verify()


@pytest.mark.parametrize("failure", ("missing_source", "signal"))
def test_copy_worker_preserves_failure_diagnostics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    """Retain chained storage errors and silent worker exits."""
    store = ArtifactStore(tmp_path)
    (reference,) = store.resolved_files({"run.yaml": b"status: succeeded\n"})
    source_path = store.resolve(reference.stored_at)
    source_path.unlink()
    roots = (RunFile(**reference.model_dump()),)
    if failure == "signal":
        monkeypatch.setattr(
            subprocess,
            "run",
            Mock(return_value=subprocess.CompletedProcess("copy-worker", -15, "", "")),
        )

    with pytest.raises(RunPromotionError) as raised:
        cloud_api.publish(
            roots,
            ViperCloudDestination(owner="owner", workspace="models"),
            root=tmp_path,
            hosts=(
                HuggingFaceRepository(repository="owner/models", repo_type="dataset"),
            ),
            limits=TransferLimits(staging_bytes=1024, cache_bytes=1024, connections=1),
        )

    cause = raised.value.__cause__
    assert isinstance(cause, subprocess.CalledProcessError)
    if failure == "signal":
        assert cause.returncode == -15
        assert "SIGTERM" in str(raised.value)
    else:
        assert cause.returncode == 1
        assert cause.stderr.strip() in str(raised.value)
        assert (
            "LocalStoreError: registered local payload is unavailable" in cause.stderr
        )
        assert "direct cause" in cause.stderr
        assert "source run graph is unavailable" in cause.stderr


def test_copy_worker_resumes_and_restores_a_model(
    promotion_model: SimpleNamespace,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Recover an interrupted graph copy and restore its numerical model."""
    case = promotion_model
    api = MemoryHub(tmp_path / "hub")
    repository = HuggingFaceRepository(
        repository="owner/additional", repo_type="dataset"
    )
    api.fail_after_commit = True

    def provider_for(cloud, selected):
        """Use the real Hub provider with the test's complete commit history."""
        assert selected == repository
        provider = HuggingFaceProvider(
            cloud.root, selected.repository, "dataset", api=cast(Any, api)
        )
        monkeypatch.setattr(provider, "_download", api.download)
        return provider

    monkeypatch.setattr(ViperCloud, "_create_provider", provider_for)

    def choose_cloud(root, reference):
        """Select source storage or the additional publication from the address."""
        if isinstance(reference, StoredFile):
            reference = reference.snapshot
        if (
            reference.kind == "huggingface"
            and reference.repository == repository.repository
        ):
            return ViperCloud(root, repository)
        return case.hf if reference.kind == "huggingface" else case.cloud

    monkeypatch.setattr(ViperCloud, "for_reference", choose_cloud)
    monkeypatch.setattr(
        "viper.huggingface._configure_transfer_network", lambda connections: None
    )
    client = httpx.Client(transport=httpx.MockTransport(api.response))
    monkeypatch.setattr("viper.huggingface.get_session", lambda: client)
    original_raw = ArtifactStore(case.root).read(case.selected.stored_at)
    (another,) = ArtifactStore(case.root).resolved_files(
        {"selected/another.yaml": original_raw}
    )
    roots = (case.selected, RunFile(**another.model_dump()))
    (supporting,) = ArtifactStore(case.root).resolved_files(
        {"source-records/prior.json": b'{"source": "saved prior"}'}
    )
    request = CopyRequest(
        repository_root=case.root,
        inventory=PromotionInventory(
            roots=roots,
            supporting_roots=(supporting,),
            required_files={"prior": supporting},
        ),
        hosts=(repository,),
        destination=ViperCloudDestination(owner="machina", workspace="models"),
        limits=TransferLimits(
            staging_bytes=64_000_000, cache_bytes=32_000_000, connections=2
        ),
    )
    request = CopyRequest.model_validate_json(request.model_dump_json())
    with client:
        empty_head = api.head
        with pytest.raises(RunPromotionError, match="publication is incomplete"):
            copy_graphs(request, verify_only=True)
        assert api.head == empty_head
        with pytest.raises(RunPromotionError, match="outcome is unresolved"):
            copy_graphs(request)
        first_commit = api.head
        with pytest.raises(RunPromotionError, match="publication is incomplete"):
            copy_graphs(request, verify_only=True)
        result = copy_graphs(request)
        completed_head = api.head
        with monkeypatch.context() as verification_patch:
            verification_patch.setattr(
                ViperCloud, "publish", Mock(side_effect=AssertionError("new upload"))
            )
            checked = copy_graphs(request, verify_only=True)
        assert api.head == completed_head
        assert (
            checked["publications"][0]["mapping_sha256"]
            == result["publications"][0]["mapping_sha256"]
        )
    assert first_commit in api.commits
    publication = result["publications"][0]
    assert publication["passed"]
    assert len(publication["destination_roots"]) == 2
    assert publication["required_files_checked"] == 1
    assert publication["supporting_roots"][0]["source"] == supporting.model_dump(
        mode="json"
    )
    assert publication["peak_staging_bytes"] <= request.limits.staging_bytes
    assert ArtifactStore(case.root).read(case.selected.stored_at) == original_raw
    progress = case.root / ".viper/promotion" / result["operation_sha256"]
    journals = tuple(progress.glob("*/progress.json"))
    assert journals
    saved = json.loads(journals[0].read_bytes())
    assert any(
        copy["published"]["commit"] == first_commit for copy in saved["copies"].values()
    )

    target = ViperCloud(case.root, repository)
    valid_root = RunFile.model_validate(publication["destination_roots"][0])
    assert is_huggingface_file(valid_root.stored_at)
    assert valid_root.sha256 == case.selected.sha256
    assert valid_root.bytes == case.selected.bytes
    copies = discovered_copies(target.provider, request.destination)
    assert copies
    assert all(copy.source_files == copy.expected.files for copy in copies)
    assert target.fetch(valid_root.stored_at) == original_raw
    missing_source = snapshot_for(case.hf_location)
    bad_copies = tuple(copy for copy in copies if copy.source != missing_source)
    assert len(bad_copies) == len(copies) - 1
    reads = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), hub_handler(api, reads))
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    program = tmp_path / "recover_model.py"
    program.write_text(RECOVERY_PROGRAM)
    port = server.server_address[1]
    package = Path(__file__).resolve().parents[1]
    sandbox = shutil.which("sandbox-exec")
    try:
        for failure in ("none", "source", "prediction"):
            recovery = tmp_path / failure
            recovery.mkdir()
            (recovery / "viper.toml").write_text(
                '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
            )
            settings = {
                "run": valid_root.model_dump(mode="json"),
                "copies": [
                    copy.model_dump(mode="json")
                    for copy in (bad_copies if failure == "source" else copies)
                ],
                "inputs": [3.0, -2.0, 0.0],
                "expected": [7.0, -4.0, 0.0]
                if failure == "prediction"
                else [6.0, -4.0, 0.0],
            }
            settings_path = recovery / "request.json"
            settings_path.write_text(json.dumps(settings))
            environment = {
                **os.environ,
                "HOME": str(recovery),
                "HF_HOME": str(recovery / "hf"),
                "HF_TOKEN": "",
                "HF_HUB_DISABLE_XET": "1",
                "HF_HUB_DISABLE_TELEMETRY": "1",
                "HF_ENDPOINT": f"http://127.0.0.1:{port}",
                "NO_PROXY": "127.0.0.1,localhost",
                "PYTHONPATH": str(package / "src"),
                "PYTHONDONTWRITEBYTECODE": "1",
            }
            command = [sys.executable, "-B", str(program), str(settings_path)]
            if sandbox:
                profile = (
                    "(version 1) (allow default) "
                    "(deny file-read* (subpath "
                    f"{json.dumps(str(case.root.resolve()))})) "
                    "(deny network*) "
                    f'(allow network-outbound (remote ip "localhost:{port}"))'
                )
                command = [sandbox, "-p", profile, *command]
            completed = subprocess.run(
                command,
                cwd=recovery,
                env=environment,
                capture_output=True,
                text=True,
                timeout=90,
            )
            if failure == "none":
                assert completed.returncode == 0, completed.stderr
                assert json.loads(completed.stdout)["prediction"] == [6.0, -4.0, 0.0]
            elif failure == "source":
                assert completed.returncode != 0
                assert "original storage is blocked" in completed.stderr
                assert (recovery / "blocked.json").is_file()
            else:
                assert completed.returncode != 0
                assert "prediction differs" in completed.stderr
                output = recovery / "prediction.json"
                before = output.read_bytes()
                settings["expected"] = [6.0, -4.0, 0.0]
                settings_path.write_text(json.dumps(settings))
                request_count = len(reads)
                repaired = subprocess.run(
                    command,
                    cwd=recovery,
                    env=environment,
                    capture_output=True,
                    text=True,
                    timeout=90,
                )
                assert repaired.returncode == 0, repaired.stderr
                assert output.read_bytes() == before
                assert len(reads) == request_count
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
    assert reads


def test_fresh_workspace_verifies_producer_without_original_git(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Restore unchanged producer and source refs through verified publication."""
    original = tmp_path / "original"
    frozen = _freeze_retry_plan(original)
    with pytest.raises(RunError):
        execute_attempt(original, frozen.files[-1], plan=frozen.reference)
    produced = execute_retry(frozen.files[-1], root=original)
    source_raw = (original / "project/retry_pipeline.py").read_bytes()
    source_reference = ResolvedFileRef[GitFileRef](
        stored_at=GitFileRef(
            repository=frozen.run.source.repository,
            commit=frozen.run.source.commit,
            path="project/retry_pipeline.py",
        ),
        sha256=hashlib.sha256(source_raw).hexdigest(),
        bytes=len(source_raw),
    )
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    provider = InMemoryViperCloudProvider(fresh)
    install_in_memory_cloud(monkeypatch, fresh, provider)
    target = PublicationTarget(
        repository=GcsRepository(bucket=provider.bucket, prefix=provider.prefix),
        destination=ViperCloudDestination(owner="owner", workspace="models"),
    )
    with workflow(original, targets=(target,)) as owner:
        registration = runs.register_for_publication(produced.run_id, root=original)
        assert registration.operation_path == owner.operation_path
        assert registration.sources
    _drain_native_publication(monkeypatch, original, provider, owner.operation_path)
    copies = discovered_copies(provider, target.destination)
    assert copies
    original_reference = produced.reference.model_dump(mode="json")
    terminal_bytes = produced.path.read_bytes()
    history = tmp_path / "source-history"
    shutil.copytree(original / ".git", history)
    shutil.rmtree(original)
    (fresh / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
    )
    run_git(fresh, "init", "--quiet")
    run_git(fresh, "remote", "add", "origin", REPOSITORY)
    run_git(fresh, "add", "viper.toml")
    run_git(
        fresh,
        "-c",
        "user.name=Viper tests",
        "-c",
        "user.email=viper@example.com",
        "commit",
        "--quiet",
        "-m",
        "fresh workspace",
    )
    absent = subprocess.run(
        ("git", "-C", str(fresh), "cat-file", "-e", frozen.run.source.commit),
        capture_output=True,
    )
    assert absent.returncode != 0
    forbidden = Mock(side_effect=AssertionError("Git remote must not be contacted"))
    monkeypatch.setattr("viper._source.fetch_git_file_bytes", forbidden)
    monkeypatch.setattr(
        ViperCloud,
        "for_target",
        classmethod(
            lambda cls, root, selected: ViperCloud(
                root, selected.repository, provider=provider
            )
        ),
    )
    request = {
        "run_reference": original_reference,
        "artifacts": [frozen.run.estimator.model_dump(mode="json")],
        "output": "restored-model.bin",
    }
    rejected = call_tool(fresh, "execute", "restore", request)
    assert rejected.is_error
    assert rejected.structured_content["origin"] == "request"
    assert not (fresh / "restored-model.bin").exists()
    (fresh / "viper.toml").write_text(
        "[workspace]\nschema_version = 2\n"
        '[storage]\ndestination = "viper://owner/models"\n'
        '[viper_cloud]\nprovider = "gcs"\nbucket = "test-bucket"\n'
    )
    assert not ArtifactStore(fresh).registry.path.exists()
    uploads = len(provider.upload_calls)
    relative = produced.reference.stored_at.path
    restored_mcp = call_tool(fresh, "execute", "restore", request)
    assert not restored_mcp.is_error, restored_mcp.structured_content
    assert (fresh / "restored-model.bin").read_bytes() == b"features"
    assert restored_mcp.structured_content["result"]["run"] == original_reference
    assert runs.resolve(Path(relative), root=fresh) == produced.reference
    for selected in (relative, produced.reference):
        opened = artifact(selected, root=fresh)
        assert isinstance(opened, Artifact)
        with opened.open() as stream:
            assert stream.read() == b"features"
    store = ArtifactStore(fresh)
    assert store.registry.git_file_proof(source_reference.stored_at) is not None
    assert len(provider.upload_calls) == uploads
    # Membership alone cannot authorize source execution for a named repository.
    with monkeypatch.context() as context:
        unavailable = Mock(side_effect=VerificationError("repository unavailable"))
        context.setattr("viper._source.fetch_git_file_bytes", unavailable)
        with pytest.raises(VerificationError, match="pinned commit in Git"):
            Catalog(fresh).pull(trusted_source_repositories=frozenset({REPOSITORY}))
        unavailable.assert_called()
    shutil.rmtree(fresh / ".git")
    shutil.copytree(history, fresh / ".git")
    synced = Catalog(fresh).pull(trusted_source_repositories=frozenset({REPOSITORY}))
    assert synced.accepted == 1
    assert Catalog(fresh).runs().items[0].run == produced.reference
    observed = call_tool(fresh, "execute", "catalog_pull", {})
    assert not observed.is_error, observed.structured_content
    assert observed.structured_content["result"]["accepted"] == 0
    assert not (fresh / relative).exists()
    # A second receiving workspace needs only configuration and explicit trust
    # for any source code that verification might execute.
    config_only = tmp_path / "config-only"
    config_only.mkdir()
    (config_only / "viper.toml").write_bytes((fresh / "viper.toml").read_bytes())
    opened = artifact(
        relative,
        root=config_only,
        trusted_source_repositories=frozenset({REPOSITORY}),
    )
    assert isinstance(opened, Artifact)
    with opened.open() as stream:
        assert stream.read() == b"features"
    # Commit the saved terminal and configuration, then perform a real clone.
    terminal = fresh / relative
    terminal.parent.mkdir(parents=True, exist_ok=True)
    terminal.write_bytes(terminal_bytes)
    run_git(fresh, "add", "--", "viper.toml", relative)
    run_git(
        fresh,
        "-c",
        "user.name=Viper tests",
        "-c",
        "user.email=viper@example.com",
        "commit",
        "--quiet",
        "-m",
        "publish run manifest and cloud configuration",
        "--",
        "viper.toml",
        relative,
    )
    cloned = tmp_path / "cloned"
    run_git(tmp_path, "clone", "--no-local", str(fresh), str(cloned))
    run_git(cloned, "remote", "set-url", "origin", REPOSITORY)
    terminal = cloned / relative
    assert terminal.read_bytes() == terminal_bytes
    assert not (cloned / ".viper").exists()
    assert not ArtifactStore(cloned).registry.path.exists()
    selected = artifact(relative, root=cloned)
    assert selected._input.run == produced.reference
    assert selected._input.artifact == frozen.run.estimator
    restored = execution_module.restore(
        terminal,
        root=cloned,
        artifacts=(
            StageArtifactRef(
                stage_id=frozen.run.estimator.stage_id,
                artifact_name=frozen.run.estimator.artifact_name,
            ),
        ),
        output=Path("restored-model.bin"),
    )
    assert restored.run == produced.reference
    assert (cloned / "restored-model.bin").read_bytes() == b"features"
    assert terminal.read_bytes() == terminal_bytes
    assert len(provider.upload_calls) == uploads
    forbidden.assert_not_called()
    assert not original.exists()
    assert produced.reference.model_dump(mode="json") == original_reference
