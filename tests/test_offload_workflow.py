"""Check native workflow ownership, queued authoring and physical artifact access."""

from __future__ import annotations

import csv
import hashlib
from dataclasses import replace
from io import BytesIO
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest
import torch

import viper._offload as offload
import viper._workspace_save as workspace_save
import viper.artifacts as artifact_access
import viper.execution as execution
import viper.execution._batch as batch
import viper.execution._materialization as materialization
import viper.execution._metric as metric_execution
from tests.test_authoring import _compiled_plan
from tests.test_storage import InMemoryViperCloudProvider, install_in_memory_cloud
from tests.test_verification_acceptance import build_complete_fixture, fetch_attempt
from viper import Artifact, artifact, metrics, ontology
from viper._cloud import (
    GcsRepository,
    HuggingFaceRepository,
    SnapshotInventory,
    SnapshotSources,
    ViperCloudError,
    manifest_revision,
    restore_path,
)
from viper._offload import PublicationError, current_session, load_operation
from viper._ontology_cloud import local_state
from viper._ontology_pack import DISCOVERY
from viper._source import RunFetcher, run_git
from viper._storage_locks import PayloadLocks
from viper._verification.paths import run_root
from viper._verification.plan import verify_run_plan
from viper._workspace_save import save_workspace
from viper.artifact_values import (
    ArtifactPointer,
    Readable,
    ResolvedBundleArtifact,
    ResolvedSingleFileArtifact,
    StageArtifactRef,
    _FileObject,
)
from viper.authoring import freeze_run_plan
from viper.cloud import PublicationTarget, ViperCloud
from viper.evidence import (
    MetricExecutionReceipt,
    MetricVerificationReceipt,
    VerificationError,
    VerificationPolicy,
    VerifiedProducerRun,
    VerifiedRunPlan,
    verified_input_identity,
)
from viper.execution._offload_worker import drain_once
from viper.execution.errors import RunError
from viper.execution.results import RunExecutionResult
from viper.experiments import ExperimentSpec, VariantSpec
from viper.outputs import OutputSpec
from viper.references import (
    GitFileRef,
    LocalStageResultSnapshotRef,
    PlanFile,
    ResolvedFileRef,
    RunFile,
    SnapshotFileRef,
    StageResultRef,
    StoredFile,
    _FileIdentity,
    is_gcs_file,
    is_local_file,
    resolve_snapshot_file_ref,
    snapshot_location,
    storage_file,
)
from viper.roles import DataRole
from viper.runs import RunAttempt, RunPlan, RunResult
from viper.serialization import parse_yaml_bytes, serialize_document
from viper.stages import ComputationApplication, ComputationResult, TrainApplication
from viper.storage import (
    ArtifactStore,
    LocalStoreError,
    ViperCloudDestination,
    import_publication_copies,
    load_storage_settings,
    publication_status,
    snapshot_file,
    workflow,
)
from viper.verification import verify_run_result


@pytest.fixture(autouse=True)
def no_detached_workers(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep all publication work inside the isolated test process."""
    monkeypatch.setattr(
        "viper._offload.start_publication_worker", lambda *args, **kwargs: None
    )


_GCS_TARGET = PublicationTarget(
    repository=GcsRepository(bucket="test-bucket"),
    destination=ViperCloudDestination(owner="owner", workspace="models"),
)


def _workspace(root: Path) -> None:
    """Create the local settings needed by a workflow."""
    (root / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\n'
    )


def _result(root: Path, operation: Path) -> RunExecutionResult:
    """Supply a terminal result to tests of runner ownership."""
    return RunExecutionResult.model_construct(
        record=RunResult.model_construct(status="succeeded"),
        reference=RunFile.model_construct(
            kind="resolved_run",
        ),
        path=root / "resolved.yaml",
        journal_path=root / "journal.jsonl",
        latest_attempt=RunAttempt.model_construct(),
        publication_path=operation,
    )


def test_native_freeze_admits_plan_without_constructing_cloud_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Queue the original plan while its cloud destination is unavailable."""
    _, draft = _compiled_plan(tmp_path)
    forbidden = Mock(
        side_effect=AssertionError("foreground constructed a cloud client")
    )
    monkeypatch.setattr(ViperCloud, "for_target", forbidden)
    with workflow(tmp_path, targets=(_GCS_TARGET,)) as owner:
        frozen = freeze_run_plan(draft, root=tmp_path)
        assert is_local_file(frozen.reference.stored_at)
        assert frozen.publication_path == owner.operation_path
        assert current_session() is owner
        assert load_operation(owner.operation_path).status == "running"
        assert publication_status(owner.operation_path).status == "pending"
    assert load_operation(owner.operation_path).status != "running"
    assert publication_status(owner.operation_path).status == "pending"
    forbidden.assert_not_called()


def test_child_completion_does_not_close_parent_workflow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep the outer owner across several native calls."""
    _workspace(tmp_path)
    run_git(tmp_path, "init", "--quiet")
    for name in ("first.yaml", "second.yaml"):
        (tmp_path / name).write_text("plan")
    observed = []

    def run(root: Path, path: Path, **kwargs: Any) -> RunExecutionResult:
        owner = kwargs["_session"]
        assert current_session() is owner
        observed.append(owner.operation_path)
        return _result(root, owner.operation_path)

    monkeypatch.setattr(execution, "_run", run)
    with workflow(tmp_path) as owner:
        first = execution.run(Path("first.yaml"), root=tmp_path)
        second = execution.run(Path("second.yaml"), root=tmp_path)
        assert first.publication_path == second.publication_path == owner.operation_path
        assert load_operation(owner.operation_path).status == "running"
    assert observed == [owner.operation_path, owner.operation_path]
    assert load_operation(owner.operation_path).status != "running"


def test_failed_batch_does_not_authorize_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Record returned batch failures even though the batch itself returns normally."""
    _workspace(tmp_path)
    spec = RunPlan.model_construct(
        run_id="01ARZ3NDEKTSV4RRFFQ69G5FAV", variant_id="baseline", replicate_id="r1"
    )
    monkeypatch.setattr(batch, "_load_run_spec", lambda root, path: (root / path, spec))
    monkeypatch.setattr(
        batch,
        "_check_batch_plan",
        lambda *args: (
            PlanFile.model_construct(
                kind="run_spec",
            ),
            {},
        ),
    )
    monkeypatch.setattr(batch, "enroll_plan_inputs", lambda *args, **kwargs: None)

    def fail(*args: Any, **kwargs: Any) -> RunExecutionResult:
        raise RunError("scientific run failed")

    monkeypatch.setattr(batch, "execute_run", fail)
    with workflow(tmp_path) as owner:
        result = batch.run_many(tmp_path, (Path("failed.yaml"),), _session=owner)
        assert result.runs[0].status == "failed"
        assert result.publication_path == owner.operation_path
        assert load_operation(owner.operation_path).status == "running"
    assert load_operation(owner.operation_path).status == "failed"


def test_queued_input_is_held_before_its_consumer_starts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Protect all admitted inputs before submitting any worker thread."""
    _workspace(tmp_path)
    specs = tuple(
        RunPlan.model_construct(run_id=run_id, variant_id="baseline", replicate_id="r1")
        for run_id in ("01ARZ3NDEKTSV4RRFFQ69G5FAV", "01ARZ3NDEKTSV4RRFFQ69G5FAW")
    )
    identities = tuple(
        _FileIdentity(sha256=hashlib.sha256(bytes([index])).hexdigest(), bytes=1)
        for index in range(2)
    )
    admitted = []
    trusted = frozenset({"https://example.com/approved"})
    plans = tuple(
        PlanFile.model_construct(kind="run_spec", sha256=identity.sha256)
        for identity in identities
    )
    monkeypatch.setattr(
        batch,
        "_check_batch_plan",
        lambda root, path, spec, plan: (plans[specs.index(spec)], {}),
    )
    monkeypatch.setattr(
        batch, "_load_run_spec", lambda root, path: (root / path, specs[int(path.stem)])
    )

    with workflow(tmp_path) as owner:

        def admit(
            root: Path, spec: RunPlan, *, stages, trusted_source_repositories
        ) -> None:
            assert stages == {}
            assert trusted_source_repositories == trusted
            index = specs.index(spec)
            owner.hold(identities[index])
            admitted.append(spec.run_id)

        def consume(root: Path, path: Path, **kwargs: Any) -> RunExecutionResult:
            assert kwargs["_session"] is owner
            assert kwargs["plan"] is plans[int(path.stem)]
            assert kwargs["trusted_source_repositories"] == trusted
            assert len(admitted) == 2
            with workflow(root, session=kwargs["_session"]):
                assert current_session() is owner
                for identity in identities:
                    with PayloadLocks(root).exclusive(identity) as acquired:
                        assert not acquired
            return _result(root, owner.operation_path)

        monkeypatch.setattr(batch, "enroll_plan_inputs", admit)
        monkeypatch.setattr(batch, "execute_run", consume)
        result = batch.run_many(
            tmp_path,
            (Path("0.yaml"), Path("1.yaml")),
            max_concurrency=2,
            trusted_source_repositories=trusted,
            _session=owner,
        )
        assert all(entry.status == "succeeded" for entry in result.runs)
        assert load_operation(owner.operation_path).status == "running"


def test_post_stage_metrics_receive_exact_immutable_dependencies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Use the exact saved artifact members in both independent metric invocations."""
    record, documents, _ = build_complete_fixture()
    attempt = fetch_attempt(documents, record.attempts[0])
    template = MetricVerificationReceipt.model_validate(
        parse_yaml_bytes(
            documents.fetch(attempt.metric_verification_files[0].stored_at)
        )
    )
    run = RunPlan.model_validate(
        parse_yaml_bytes(documents.fetch(record.spec.stored_at))
    )
    experiment = ExperimentSpec.model_validate(
        parse_yaml_bytes(
            documents.fetch(
                storage_file(
                    record.spec.stored_at, f"experiments/{run.experiment_id}/spec.yaml"
                )
            )
        )
    )
    verified = verify_run_result(
        record,
        policy=VerificationPolicy(
            trusted_source_repositories=frozenset({str(run.source.repository)})
        ),
        fetcher=documents.fetch,
    )
    stage = verified.plan.stages[template.production.stage_id]
    resolved = verified.resolved_stages[template.production.stage_id]
    assert isinstance(stage, ComputationApplication) and isinstance(
        resolved, ComputationResult
    )
    current_stage = next(
        ref
        for ref in attempt.resolved_stages
        if ref.stage_id == template.production.stage_id
    )
    inputs = verified.inputs.get(template.production.stage_id, {})
    calls = []

    def execute(*args: Any, **kwargs: Any) -> MetricExecutionReceipt:
        calls.append(kwargs)
        assert kwargs["dependencies"] == template.production.dependencies
        assert len(kwargs["member_names"]) == len(template.production.dependencies)
        assert "artifact_paths" not in kwargs and "input_paths" not in kwargs
        receipt = (
            template.production
            if kwargs["purpose"] == "measurement"
            else template.recomputation
        )
        return receipt

    monkeypatch.setattr(metric_execution, "execute_metric_process", execute)
    measurement_paths = []
    verification_paths = []
    metric_execution.run_after_stage_metrics(
        tmp_path,
        run,
        template.production.stage_id,
        stage,
        resolved,
        current_stage,
        {name: value.references for name, value in inputs.items()},
        experiment,
        tuple(verified_input_identity(name, value) for name, value in inputs.items()),
        measurement_paths,
        verification_paths,
        None,
        attempt.attempt_id,
    )
    assert [call["purpose"] for call in calls] == ["measurement", "verification"]
    assert len(measurement_paths) == len(verification_paths) == 1


def _reference_selection(
    root: Path,
    *,
    benchmarked: bool = False,
    bundle: bool = False,
    payload: bytes = b"weights",
) -> tuple[RunFetcher, ArtifactPointer, VerifiedProducerRun, SnapshotFileRef]:
    """Provide verified producer metadata whose selected payload is absent."""
    member = snapshot_file("artifacts/model/weights.bin", payload)
    resolved = snapshot_file("stages/train/resolved.yaml", b"stage metadata")
    other = snapshot_file("artifacts/model/z/config.json", b"{}")
    members = tuple(
        sorted(
            (member, resolved, other) if bundle else (member, resolved),
            key=lambda file: file.path,
        )
    )
    snapshot = LocalStageResultSnapshotRef(
        workspace=root, commit=manifest_revision(members)
    )
    store = ArtifactStore(root)
    store.registry.register_snapshot(
        SnapshotSources(
            inventory=SnapshotInventory(source=snapshot, source_files=members)
        )
    )
    selected = StageArtifactRef(stage_id="train", artifact_name="model")
    run = RunPlan.model_construct(
        run_id="01ARZ3NDEKTSV4RRFFQ69G5FAV",
        experiment_id="example",
        variant_id="baseline",
        benchmark_id="holdout" if benchmarked else None,
        estimator=selected,
    )
    spec = TrainApplication.model_construct(
        outputs={
            "model": OutputSpec.model_construct(
                kind="bundle" if bundle else "file",
                relative_path="model" if bundle else "weights.bin",
                data_role=DataRole.TRAIN,
            )
        }
    )
    artifact = (
        ResolvedBundleArtifact(
            relative_path="model",
            members=(
                ResolvedSingleFileArtifact(relative_path="weights.bin", file=member),
                ResolvedSingleFileArtifact(relative_path="z/config.json", file=other),
            ),
        )
        if bundle
        else ResolvedSingleFileArtifact(relative_path="weights.bin", file=member)
    )
    stage = StageResultRef(stage_id="train", snapshot=snapshot, resolved_spec=resolved)
    attempt = RunAttempt.model_construct(attempt_id=1, resolved_stages=(stage,))
    producer = VerifiedProducerRun(
        result=RunResult.model_construct(successful_attempt_id=1),
        plan=VerifiedRunPlan(
            run=run,
            reference=PlanFile.model_construct(
                kind="run_spec",
            ),
            experiment=ExperimentSpec.model_construct(),
            variant=VariantSpec.model_construct(),
            benchmark=None,
            stages={"train": spec},
        ),
        attempts=(attempt,),
        resolved_stages={
            "train": ComputationResult.model_construct(artifacts={"model": artifact})
        },
    )
    run_reference = RunFile.at(
        sha256="c" * 64,
        bytes=20,
        stored_at=StoredFile(
            snapshot=LocalStageResultSnapshotRef(workspace=root, commit="d" * 64),
            path=f"experiments/example/runs/baseline/{run.run_id}/resolved.yaml",
        ),
    )
    pointer = ArtifactPointer(run=run_reference, artifact=selected)
    return (
        RunFetcher(root, store, "https://example.com/project.git"),
        pointer,
        producer,
        member,
    )


def test_artifact_reference_returns_expected_identity_without_restoring_payload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Select the exact immutable member while its local payload remains absent."""
    _workspace(tmp_path)
    fetcher, pointer, producer, member = _reference_selection(tmp_path)
    policy = VerificationPolicy(trusted_source_repositories=frozenset())
    monkeypatch.setattr(
        materialization,
        "artifact_producer",
        lambda *args: (fetcher, policy, pointer, producer),
    )
    forbidden = Mock(
        side_effect=AssertionError("reference selection materialized a payload")
    )
    monkeypatch.setattr(fetcher, "path", forbidden)
    reference = artifact_access.artifact_reference(
        pointer.run, pointer.artifact, root=tmp_path, member="old-filename-hint.bin"
    )
    assert reference.sha256 == member.sha256
    assert reference.bytes == member.bytes
    assert reference.stored_at.path == member.path
    forbidden.assert_not_called()
    assert not (tmp_path / ".viper/store/objects").exists()


@pytest.mark.parametrize("bundle", (False, True))
def test_artifact_object_binds_before_opening_selected_payload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bundle: bool
) -> None:
    """Keep binding, byte access, and workflow reader lifetime separate."""
    _workspace(tmp_path)
    fetcher, pointer, producer, member = _reference_selection(tmp_path, bundle=bundle)
    policy = VerificationPolicy(trusted_source_repositories=frozenset())
    monkeypatch.setattr(
        materialization,
        "artifact_producer",
        lambda *args: (fetcher, policy, pointer, producer),
    )
    forbidden = Mock(side_effect=AssertionError("binding materialized the payload"))
    monkeypatch.setattr(fetcher, "path", forbidden)
    value = artifact(pointer.run, "model", stage="train", root=tmp_path)
    forbidden.assert_not_called()
    assert not (tmp_path / ".viper/store/objects").exists()
    assert isinstance(value, Artifact)
    assert value.data_role == DataRole.TRAIN
    assert value.name == "model" and value.stage_id == "train"
    assert value.run_id == producer.plan.run.run_id
    if bundle:
        assert tuple(value.members) == ("weights.bin", "z/config.json")
        selected = value.members["weights.bin"]
        assert isinstance(selected, Readable)
    else:
        with pytest.raises(TypeError):
            _ = value.members
        selected = value
    assert not hasattr(selected, "identity")
    assert not hasattr(selected, "path")
    with pytest.raises(LocalStoreError, match="unavailable"), selected.open():
        pytest.fail("absent bytes must not be served")

    # Populate the existing cache through a distinct immutable occurrence.
    store = ArtifactStore(tmp_path)
    resident = store.resolved_files({"independent/other.bin": b"weights"})[0]
    identity = _FileIdentity(sha256=member.sha256, bytes=member.bytes)
    with workflow(tmp_path):
        with selected.open() as stream:
            assert stream.seekable() and not stream.writable()
            assert isinstance(stream.name, int)
            assert stream.read(3) == b"wei"
            stream.seek(0)
            assert stream.read() == b"weights"
            with PayloadLocks(tmp_path).exclusive(identity) as acquired:
                assert not acquired
        assert stream.closed
        with PayloadLocks(tmp_path).exclusive(identity) as acquired:
            assert not acquired
        assert store.resolve(resident).read_bytes() == b"weights"
    with PayloadLocks(tmp_path).exclusive(identity) as acquired:
        assert acquired
    if bundle:
        with (
            pytest.raises(LocalStoreError, match="unavailable"),
            value.members["z/config.json"].open(),
        ):
            pytest.fail("unopened bundle members must remain absent")

    # The original producer reference still selects the same immutable member.
    reference = resolve_snapshot_file_ref(
        producer.attempts[0].resolved_stages[0].snapshot, member
    )
    assert store.resolve(reference) == store.resolve(resident)


@pytest.mark.parametrize("offload", (True, False))
def test_cloud_checkpoint_inference_manages_local_lifetime(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, offload: bool
) -> None:
    """Load a PyTorch checkpoint through managed cloud restoration."""
    (tmp_path / "viper.toml").write_text(
        '[workspace]\nschema_version = 2\n[storage]\ndestination = "local"\noffload = '
        + str(offload).lower()
        + "\n"
    )
    run_git(tmp_path, "init", "--quiet")
    batch = torch.tensor([[1.0, 2.0]])
    serialized = BytesIO()
    torch.save({"weight": torch.eye(2)}, serialized)
    payload = serialized.getvalue()
    fetcher, pointer, producer, member = _reference_selection(tmp_path, payload=payload)
    stage = producer.attempts[0].resolved_stages[0]
    provider = InMemoryViperCloudProvider(tmp_path)
    cloud = ViperCloud(tmp_path, GcsRepository(bucket="test-bucket"), provider=provider)
    snapshot, _ = cloud.publish(
        ViperCloudDestination(owner="owner", workspace="models"),
        {member.path: payload, stage.resolved_spec.path: b"stage metadata"},
    )
    producer = replace(
        producer,
        attempts=(
            producer.attempts[0].model_copy(
                update={
                    "resolved_stages": (
                        stage.model_copy(update={"snapshot": snapshot}),
                    )
                }
            ),
        ),
    )
    reference = resolve_snapshot_file_ref(snapshot, member)
    monkeypatch.setattr(ViperCloud, "for_reference", lambda *_: cloud)
    monkeypatch.setattr(
        materialization,
        "artifact_producer",
        lambda *args: (
            fetcher,
            VerificationPolicy(trusted_source_repositories=frozenset()),
            pointer,
            producer,
        ),
    )
    monkeypatch.chdir(tmp_path)
    model = torch.nn.Linear(2, 2, bias=False)
    assert not provider.fetch_to_path_calls
    weights = artifact(pointer.run)
    assert isinstance(weights, Artifact)
    with weights.open() as stream:
        model.load_state_dict(torch.load(stream, map_location="cpu", weights_only=True))
        with torch.inference_mode():
            predictions = model.eval()(batch)
    assert torch.equal(predictions, batch)
    assert stream.closed
    # The single-file read owns its workflow; no manual release is required.
    assert current_session() is None
    store = ArtifactStore(tmp_path)
    cached = store.resolve(reference)
    assert cached.read_bytes() == payload
    assert len(provider.fetch_to_path_calls) == 1
    drain_once(tmp_path)
    assert cached.exists() is (not offload)
    assert cloud.fetch(snapshot_location(snapshot, member.path)) == payload
    assert len(provider.upload_calls) == 2


def test_object_open_rejects_corrupt_payload(tmp_path: Path) -> None:
    """A bound identity must not serve changed cache bytes."""
    _workspace(tmp_path)
    store = ArtifactStore(tmp_path)
    reference = store.resolved_files({"weights.bin": b"weights"})[0]
    store.resolve(reference).write_bytes(b"corrupt")
    with RunFetcher(tmp_path, store, "local") as fetcher:
        value = _FileObject(
            _FileIdentity(sha256=reference.sha256, bytes=reference.bytes),
            lambda: fetcher.open(reference),
        )
        with pytest.raises((VerificationError, LocalStoreError)):
            value.read_bytes()


def test_reference_selection_keeps_the_benchmark_estimator_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Require benchmark evidence before selecting a benchmarked estimator."""
    _workspace(tmp_path)
    fetcher, pointer, producer, _ = _reference_selection(tmp_path, benchmarked=True)
    monkeypatch.setattr(
        materialization,
        "artifact_producer",
        lambda *args: (
            fetcher,
            VerificationPolicy(trusted_source_repositories=frozenset()),
            pointer,
            producer,
        ),
    )
    with pytest.raises(VerificationError, match="requires a benchmark result"):
        artifact_access.artifact_reference(pointer.run, pointer.artifact, root=tmp_path)


def test_artifact_path_requires_a_tracked_workflow(tmp_path: Path) -> None:
    """Prevent an owning helper from evicting a path before its caller uses it."""
    _workspace(tmp_path)
    _, pointer, _, _ = _reference_selection(tmp_path)
    with pytest.raises(ValueError, match="active storage.workflow"):
        artifact_access.artifact_path(pointer.run, pointer.artifact, root=tmp_path)


def test_native_reuse_keeps_the_existing_original_without_another_payload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reuse an owned checkpoint path while storing only the new stage record."""
    _workspace(tmp_path)
    original = tmp_path / "checkpoint.pt"
    raw = b"checkpoint" * 104_858
    original.write_bytes(raw)
    store = ArtifactStore(tmp_path)
    with workflow(tmp_path):
        source, members = store._publish(
            {"old/model.pt": original}, path_custody="output"
        )
        write = type(store._objects).write

        def store_metadata(cache, reference: ResolvedFileRef, content: bytes) -> None:
            assert content != raw, "reuse wrote another checkpoint payload"
            write(cache, reference, content)

        monkeypatch.setattr(type(store._objects), "write", store_metadata)
        reused, _ = store.capture(
            {"new/resolved.yaml": b"stage metadata", "new/model.pt": original},
            path_custody="cache",
        )
        record = store.registry.snapshot(reused)
        assert record is not None
        assert record.locations["new/model.pt"][0].path == "checkpoint.pt"
        assert (
            store.resolve(StoredFile(snapshot=reused, path="new/model.pt")) == original
        )
        assert original.read_bytes() == raw


@pytest.mark.parametrize("adopt_first", [False, True])
@pytest.mark.parametrize(
    "producer_repository,repository",
    [
        ("https://github.com/example/project", "https://github.com/example/project"),
        ("https://github.com/example/other", "https://github.com/example/project"),
        ("https://github.com/example/other", "https://github.com/example/other"),
    ],
)
def test_local_producer_keeps_its_original_git_source_available(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    adopt_first: bool,
    producer_repository: str,
    repository: str,
) -> None:
    """Read an unpublished producer commit without importing it into consumer Git."""
    consumer_repository = "https://github.com/example/project"
    forbidden = Mock(side_effect=AssertionError("Git remote must not be contacted"))
    monkeypatch.setattr("viper._source.fetch_git_file_bytes", forbidden)
    roots = (tmp_path / "producer", tmp_path / "consumer")
    for index, (root, remote) in enumerate(
        zip(roots, (producer_repository, consumer_repository), strict=True)
    ):
        root.mkdir()
        _workspace(root)
        (root / "source.py").write_bytes(f"value = {index}\n".encode())
        run_git(root, "init", "--quiet")
        run_git(root, "remote", "add", "origin", remote)
        run_git(root, "add", ".")
        run_git(
            root,
            "-c",
            "user.name=Viper tests",
            "-c",
            "user.email=viper@example.com",
            "commit",
            "--quiet",
            "-m",
            "source",
        )
    producer, consumer = roots
    commit = run_git(producer, "rev-parse", "HEAD").decode().strip()
    location = GitFileRef(repository=repository, commit=commit, path="source.py")
    with pytest.raises(VerificationError):
        run_git(consumer, "show", f"{commit}:source.py")
    original = ArtifactStore(producer)
    record = original.resolved_files({"producer.yaml": b"producer record"})[0]
    store = ArtifactStore(consumer)
    if adopt_first:
        store.adopt_verified_reference(record, original.resolve(record))
    with RunFetcher(consumer, store, consumer_repository) as fetcher:
        assert fetcher.read(record) == b"producer record"
        if producer_repository != repository:
            with pytest.raises(VerificationError, match="local Git evidence"):
                fetcher(location)
            forbidden.assert_not_called()
            return
        assert fetcher(location) == b"value = 0\n"
        expected = ResolvedFileRef(
            stored_at=location,
            sha256=hashlib.sha256(b"value = 0\n").hexdigest(),
            bytes=len(b"value = 0\n"),
        )
        assert fetcher.read(expected) == b"value = 0\n"
        with pytest.raises(VerificationError, match="SHA-256 mismatch"):
            fetcher.read(expected.model_copy(update={"sha256": "0" * 64}))
        forbidden.assert_not_called()


def test_storage_defaults_follow_the_owning_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Discover the nearest marker, then retain the selected workspace and targets."""
    project = tmp_path / "project"
    other = tmp_path / "other"
    nested = project / "scripts"
    nested.mkdir(parents=True)
    other.mkdir()
    # Storage-only workspaces need no Git checkout or experiment declaration.
    (project / "viper.toml").write_text(
        '[storage]\ndestination = "viper://owner/models"\n'
        '[viper_cloud]\nprovider = "gcs"\nbucket = "test-bucket"\nprefix = "viper"\n'
    )
    _workspace(other)
    provider = InMemoryViperCloudProvider(project)
    cloud = install_in_memory_cloud(monkeypatch, project, provider)
    monkeypatch.setattr(
        ViperCloud, "for_target", classmethod(lambda cls, root, target: cloud)
    )
    monkeypatch.chdir(nested)
    settings = load_storage_settings()
    assert settings.destination == ViperCloudDestination(
        owner="owner", workspace="models"
    )
    assert ArtifactStore().repository_root == project
    assert ArtifactStore(root=other).repository_root == other
    assert load_storage_settings(root=other).destination == "local"

    # An unowned publication uses the configured destination synchronously.
    direct = ArtifactStore().write({"direct.bin": b"direct"})["direct.bin"]
    assert is_gcs_file(direct.stored_at)
    assert direct.stored_at.snapshot.owner == "owner"
    assert direct.stored_at.snapshot.workspace == "models"
    assert ArtifactStore().read(direct) == b"direct"

    with workflow() as publication:
        assert publication.root == project
        assert publication.targets[0].destination == settings.destination
        monkeypatch.chdir(other)
        assert ArtifactStore().repository_root == project
        assert load_storage_settings() == settings
        with workflow() as nested_work:
            assert nested_work is publication
            reference = ArtifactStore().write({"embedding.bin": b"embedding"})[
                "embedding.bin"
            ]
            assert is_local_file(reference.stored_at)
            assert reference.stored_at.snapshot.workspace == project
            assert ArtifactStore().read(reference) == b"embedding"
        assert load_operation(publication.operation_path).jobs
        with pytest.raises(PublicationError, match="another workspace"):
            with workflow(root=other):
                pytest.fail("workflow switched workspace")
        with pytest.raises(PublicationError, match="another workspace"):
            ArtifactStore(other).write({"wrong.bin": b"wrong"})
        with pytest.raises(PublicationError, match="changes publication destinations"):
            ArtifactStore().write({"wrong.bin": b"wrong"}, destination="local")

    drain_once(project)
    assert publication_status(publication.operation_path).status == "complete"
    assert any(
        key[:2] == ("owner", "models") and key[-1] == "embedding.bin"
        for key in provider.uploads
    )
    assert ArtifactStore().repository_root == other
    (other / "viper.toml").write_bytes((project / "viper.toml").read_bytes())
    consumer = ArtifactStore()
    assert consumer.reference("direct.bin") == direct
    assert consumer.read("direct.bin") == b"direct"
    assert consumer.reference("embedding.bin") == reference
    assert consumer.read("embedding.bin") == b"embedding"

    # Explicit destination overrides are selected once at the workflow boundary.
    override = ViperCloudDestination(owner="owner", workspace="alternate")
    with workflow(root=project, destination=override) as selected:
        assert selected.targets[0].destination == override
        reference = ArtifactStore().write(
            {"alternative.bin": b"alternative"}, destination=override
        )["alternative.bin"]
        assert ArtifactStore().read(reference) == b"alternative"
    drain_once(project)
    assert publication_status(selected.operation_path).status == "complete"
    assert any(
        key[:2] == ("owner", "alternate") and key[-1] == "alternative.bin"
        for key in provider.uploads
    )

    with workflow(root=project, destination="local") as local:
        reference = ArtifactStore().write({"local.bin": b"local"})["local.bin"]
        assert not local.targets
        assert not load_operation(local.operation_path).jobs
        assert ArtifactStore().read(reference) == b"local"


def test_nested_workflow_inherits_targets_and_rejects_explicit_changes(
    tmp_path: Path,
) -> None:
    """An inner call inherits its owner unless it explicitly requests a mismatch."""
    _workspace(tmp_path)
    with workflow(tmp_path, targets=(_GCS_TARGET,)) as owner:
        with workflow(tmp_path) as inherited:
            assert inherited is owner
        with workflow(tmp_path, targets=(_GCS_TARGET,)) as same:
            assert same is owner
        with pytest.raises(PublicationError, match="changes publication destinations"):
            with workflow(tmp_path, targets=()):
                pytest.fail("an explicit target mismatch was accepted")


@pytest.mark.parametrize("cache_unrelated_bytes", [False, True])
def test_plan_rejects_cached_source_from_a_different_git_file(
    tmp_path: Path, cache_unrelated_bytes: bool
) -> None:
    """A matching cached SHA cannot override the committed source at its address."""
    compiled, _ = _compiled_plan(tmp_path)
    store = ArtifactStore(tmp_path)

    original = compiled[0].stages[0]
    spec = TrainApplication.model_validate(parse_yaml_bytes(compiled[1][original.spec]))
    other = b"def fit(context):\n    return None\n"
    changed_spec = spec.model_copy(
        update={
            "implementation": spec.implementation.model_copy(
                update={
                    "sha256": hashlib.sha256(other).hexdigest(),
                    "bytes": len(other),
                }
            )
        }
    )
    changed_raw = serialize_document(changed_spec)
    changed_run = compiled[0].model_copy(
        update={
            "stages": (
                original.model_copy(
                    update={
                        "sha256": hashlib.sha256(changed_raw).hexdigest(),
                        "bytes": len(changed_raw),
                    }
                ),
            )
        }
    )
    files = dict(compiled[1])
    files[original.spec] = changed_raw
    files[f"{run_root(compiled[0])}/spec.yaml"] = serialize_document(changed_run)
    references = {ref.stored_at.path: ref for ref in store.resolved_files(files)}
    terminal = RunResult.model_construct(
        spec=PlanFile.model_validate(
            references[f"{run_root(compiled[0])}/spec.yaml"].model_dump()
        )
    )
    if cache_unrelated_bytes:
        store.resolved_files({"unrelated/source.py": other})
    with RunFetcher(tmp_path, store, str(changed_run.source.repository)) as fetcher:
        with pytest.raises(VerificationError, match="source verification"):
            verify_run_plan(terminal.spec, fetcher=fetcher)


def test_save_pause_matches_lean_deadline_witness(monkeypatch, tmp_path):
    """Replay the two Lean observations against the host backoff policy."""
    table = Path(__file__).resolve().parents[1] / "docs/reference/counterexamples.csv"
    with table.open(newline="") as stream:
        (row,) = (
            entry
            for entry in csv.DictReader(stream)
            if entry["name"] == "_offload._PublicationWait" and entry["role"] == "pause"
        )
    assert row["case"] == "9 / 10"
    clock = Mock()
    wake = Mock()
    monkeypatch.setattr(offload, "time", clock)
    monkeypatch.setattr(offload, "_wake_if_idle", wake)
    operation = Mock(root=tmp_path)
    for now, answer in zip((9, 10), ("answer A", "answer B"), strict=True):
        clock.monotonic.return_value = now
        clock.sleep.reset_mock()
        wake.reset_mock()
        waiter = offload._PublicationWait(deadline=10)
        try:
            waiter.pause(operation, "deadline")
        except TimeoutError:
            pass
        assert str(clock.sleep.called) == row[answer]
        assert str(wake.called) == row[answer]


def test_publication_wait_respects_deadline_and_changes(monkeypatch, tmp_path, capsys):
    """Slow down repeated polls and keep bounded waits accurate."""
    _, draft = _compiled_plan(tmp_path)
    with workflow(tmp_path, targets=(_GCS_TARGET,)) as owner:
        freeze_run_plan(draft, root=tmp_path)
    path = owner.operation_path
    operation = load_operation(path)
    job_path = path.parent / "jobs" / f"{operation.jobs[0]}.json"
    job = offload.load_job(job_path).model_copy(update={"attempts": 1})
    offload.save_job(job_path, job)
    summary = offload._publication_detail(publication_status(path), (job,))
    assert "0 B verified" in summary and "Pending spec.yaml" in summary
    sleeps = []
    clock = Mock()
    clock.monotonic.side_effect = lambda: sum(sleeps)
    clock.sleep.side_effect = sleeps.append
    monkeypatch.setattr(offload, "time", clock)
    monkeypatch.setenv("VIPER_PROGRESS", "1")
    monkeypatch.setattr(workspace_save, "time", clock)
    assert publication_status(path).status == "pending"
    assert sleeps == []
    assert not workspace_save._wait(path, deadline=6)
    assert sleeps == pytest.approx([0.1, 0.2, 0.4, 0.8, 1.6, 2.0, 0.9])
    assert "Checking publication" in capsys.readouterr().err
    sleeps.clear()
    pauses = offload._PublicationWait(None)
    for completed in (0, 0, 1):
        pauses.pause(operation, "timeout", completed)
    assert sleeps == pytest.approx([0.1, 0.2, 0.1])


def test_restore_preserves_concurrent_destination(tmp_path: Path) -> None:
    """An in-flight restore cannot replace a file that arrived first."""
    target = tmp_path / "result"
    with pytest.raises(ViperCloudError, match="already exists"):
        with restore_path(tmp_path, Path("result")) as (_, temporary):
            temporary.write_bytes(b"download")
            target.write_bytes(b"other writer")
    assert target.read_bytes() == b"other writer"
    assert list(tmp_path.iterdir()) == [target]
    with restore_path(tmp_path, Path("restored")) as (other, temporary):
        temporary.write_bytes(b"complete")
    assert other.read_bytes() == b"complete" and not temporary.exists()


def test_publication_identity_requires_a_complete_gcs_target() -> None:
    """Keep quota project and attached identity together at construction."""
    dest = ViperCloudDestination(owner="owner", workspace="models")
    for repository in (
        GcsRepository(bucket="saved"),
        HuggingFaceRepository(repository="owner/data", repo_type="dataset"),
    ):
        with pytest.raises(ValueError, match="service account"):
            PublicationTarget(
                repository=repository, destination=dest, google_project_id="project"
            )


def test_workspace_save_only_uploads_missing_snapshots(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reuse completed cloud journals and upload unqueued local artifacts once."""
    _workspace(tmp_path)
    (tmp_path / "viper.toml").write_text(
        "[workspace]\nschema_version = 2\n"
        '[storage]\ndestination = "viper://owner/models"\n'
        '[viper_cloud]\nprovider = "gcs"\nbucket = "test-bucket"\n'
    )
    provider = InMemoryViperCloudProvider(tmp_path)
    cloud = install_in_memory_cloud(monkeypatch, tmp_path, provider)
    monkeypatch.setattr(
        ViperCloud, "for_target", classmethod(lambda cls, root, target: cloud)
    )
    monkeypatch.setattr(
        "viper._workspace_save.start_publication_worker",
        lambda root: drain_once(root),
    )
    store = ArtifactStore(tmp_path)
    with workflow(tmp_path) as existing:
        store.write({"already.bin": b"already resident"})
    drain_once(tmp_path)
    assert publication_status(existing.operation_path).status == "complete"
    assert len(provider.upload_calls) == 1

    store.write({"new.bin": b"unsaved bytes"}, destination="local")
    with workflow(tmp_path) as pending:
        store.write({"queued.bin": b"pending bytes"})
    previous = tuple(provider.upload_calls)
    preview = save_workspace(tmp_path, plan=True)
    assert (preview.resident, preview.unsaved, preview.queued) == (1, 2, 1)
    assert preview.pending_operations == 1
    assert tuple(provider.upload_calls) == previous

    saved = save_workspace(tmp_path, timeout_seconds=3)
    assert saved.status == "complete"
    assert publication_status(pending.operation_path).status == "complete"
    assert len(provider.upload_calls) == 3
    again = save_workspace(tmp_path, timeout_seconds=3)
    assert again.status == "complete"
    assert (again.resident, again.unsaved, again.queued) == (3, 0, 0)
    assert len(provider.upload_calls) == 3


def test_save_rejects_changed_target_before_initializing_store(tmp_path):
    """Reject an edited destination before any publication side effect."""
    (tmp_path / "viper.toml").write_text(
        "[workspace]\nschema_version = 2\n"
        '[storage]\ndestination = "viper://owner/models"\n'
        '[viper_cloud]\nprovider = "gcs"\nbucket = "test-bucket"\n'
    )
    target = PublicationTarget(
        repository=_GCS_TARGET.repository,
        destination=ViperCloudDestination(owner="owner", workspace="other"),
    )
    with pytest.raises(PublicationError, match="expected save target"):
        save_workspace(tmp_path, expected_target=target)
    assert not (tmp_path / ".viper").exists()


def test_ontology_save_incremental_restore_and_remote_dedup(tmp_path, monkeypatch):
    """Restore metric evidence and binding-only deltas across workspaces."""
    settings = (
        "[workspace]\nschema_version = 2\n"
        '[storage]\ndestination = "viper://owner/models"\noffload = true\n'
        '[viper_cloud]\nprovider = "gcs"\nbucket = "test-bucket"\n'
    )
    producer = tmp_path / "producer"
    consumer = tmp_path / "consumer"
    duplicate = tmp_path / "duplicate"
    for root in (producer, consumer, duplicate):
        root.mkdir()
        (root / "viper.toml").write_text(settings)
    provider = InMemoryViperCloudProvider(producer)
    cloud = install_in_memory_cloud(monkeypatch, producer, provider)
    monkeypatch.setattr(
        ViperCloud, "for_target", classmethod(lambda cls, root, target: cloud)
    )
    monkeypatch.setattr("viper._workspace_save.start_publication_worker", drain_once)

    @metrics.metric
    def score(x: float) -> float:
        return x + 1

    monkeypatch.chdir(producer)
    metric = metrics.evaluate(score, 4.0)
    store = ArtifactStore(producer)
    data = ontology.Data(format="test/data", content=b"payload")
    data_ref = store.publish(data)
    initial = local_state(store)
    preview = save_workspace(producer, plan=True)
    assert preview.ontology_records == len(initial.records)
    assert preview.ontology_bindings == len(initial.bindings)
    assert not provider.upload_calls

    first = save_workspace(producer, timeout_seconds=5)
    assert first.status == "complete" and first.ontology_records == len(initial.records)
    assert len(provider.upload_calls) == 2
    previous = tuple(provider.upload_calls)
    again = save_workspace(producer, timeout_seconds=5)
    assert again.ontology_records == again.ontology_bindings == again.queued == 0
    assert tuple(provider.upload_calls) == previous

    with store.transaction(write=True) as records:
        # This attachment targets a document already in the first pack.
        assert records.attach("diagnostic", metric.ref, data) == data_ref
    delta = save_workspace(producer, timeout_seconds=5)
    assert (delta.ontology_records, delta.ontology_bindings) == (0, 1)
    assert len(provider.upload_calls) == 4
    assert len(tuple(provider.iter_discovery(_GCS_TARGET.destination, DISCOVERY))) == 2

    monkeypatch.chdir(consumer)
    recovered = metrics.load(metric.ref)
    assert recovered.ref == metric.ref and recovered.value == 5
    reader = ArtifactStore(consumer)
    assert reader.read_record(data_ref, ontology.Data) == data
    with reader.transaction() as records:
        assert records.lookup("diagnostic", metric.ref.digest) == data_ref
    assert local_state(reader) == local_state(store)
    transfers = len(provider.fetch_to_path_calls)
    assert reader.restore_ontology() == 0
    assert len(provider.fetch_to_path_calls) == transfers

    # An independently produced identical record is resident in the same cloud.
    second = ArtifactStore(duplicate)
    assert second.publish(data) == data_ref
    unchanged = save_workspace(duplicate, timeout_seconds=5)
    assert unchanged.status == "complete" and unchanged.ontology_records == 0
    assert len(provider.upload_calls) == 4
    assert save_workspace(duplicate, timeout_seconds=5).queued == 0

    # Provisioning merges the exact inventory already hydrated in its first pass.
    # No new discovery scan or payload fetch is permitted during the merge.
    hydrated = tmp_path / "hydrated"
    hydrated.mkdir()
    (hydrated / "viper.toml").write_text(settings)
    copies = store.discover_ontology_copies()
    restored = ArtifactStore(hydrated, targets=(_GCS_TARGET,))
    import_publication_copies(
        copies, root=hydrated, targets=(_GCS_TARGET,), hydrate=True
    )
    previous = tuple(provider.fetch_to_path_calls)
    monkeypatch.setattr(
        provider, "iter_discovery", lambda *args: pytest.fail("duplicate discovery")
    )
    assert restored.restore_ontology(copies=copies) == len(initial.records)
    assert local_state(restored) == local_state(store)
    assert tuple(provider.fetch_to_path_calls) == previous
    assert restored.restore_ontology(copies=copies) == 0


def test_ontology_restore_rejects_conflicting_history_atomically(tmp_path, monkeypatch):
    """A divergent issuance cannot overwrite a local binding or import partial rows."""
    settings = (
        "[workspace]\nschema_version = 2\n"
        '[storage]\ndestination = "viper://owner/models"\n'
        '[viper_cloud]\nprovider = "gcs"\nbucket = "test-bucket"\n'
    )
    producer = tmp_path / "producer"
    consumer = tmp_path / "consumer"
    for root in (producer, consumer):
        root.mkdir()
        (root / "viper.toml").write_text(settings)
    provider = InMemoryViperCloudProvider(producer)
    cloud = install_in_memory_cloud(monkeypatch, producer, provider)
    monkeypatch.setattr(
        ViperCloud, "for_target", classmethod(lambda cls, root, target: cloud)
    )
    monkeypatch.setattr("viper._workspace_save.start_publication_worker", drain_once)
    source = ArtifactStore(producer)
    target = ArtifactStore(consumer)

    def issue(store, content):
        with store.transaction(write=True) as records:
            data = records.publish(ontology.Data(format="example", content=content))
            return records.begin_call(
                "metric", "a" * 64, (("data", data),), ("value",), owner="shared"
            )

    original = issue(source, b"original")
    other = issue(target, b"substitute")
    assert original != other
    assert save_workspace(producer, timeout_seconds=5).status == "complete"
    unchanged = local_state(target)
    with pytest.raises(VerificationError, match="binding conflicts"):
        target.restore_ontology()
    assert local_state(target) == unchanged
    with pytest.raises(VerificationError, match="binding conflicts"):
        save_workspace(consumer, timeout_seconds=5)
    assert len(provider.upload_calls) == 2


def test_ontology_pack_detects_corrupt_remote_payload(tmp_path, monkeypatch):
    """Reject corrupt payload bytes before importing any scientific records."""
    settings = (
        "[workspace]\nschema_version = 2\n"
        '[storage]\ndestination = "viper://owner/models"\n'
        '[viper_cloud]\nprovider = "gcs"\nbucket = "test-bucket"\n'
    )
    for root in (tmp_path / "producer", tmp_path / "consumer"):
        root.mkdir()
        (root / "viper.toml").write_text(settings)
    source = ArtifactStore(tmp_path / "producer")
    target = ArtifactStore(tmp_path / "consumer")
    provider = InMemoryViperCloudProvider(source.repository_root)
    cloud = install_in_memory_cloud(monkeypatch, source.repository_root, provider)
    monkeypatch.setattr(
        ViperCloud, "for_target", classmethod(lambda cls, root, target: cloud)
    )
    monkeypatch.setattr("viper._workspace_save.start_publication_worker", drain_once)
    source.publish(ontology.Data(format="example", content=b"original"))
    assert (
        save_workspace(source.repository_root, timeout_seconds=5).status == "complete"
    )
    key = next(key for key in provider.uploads if key[-1].endswith(".jsonl"))
    provider.uploads[key] = b"damaged"
    with pytest.raises((VerificationError, ViperCloudError, AssertionError)):
        target.restore_ontology()
    assert not local_state(target).records
