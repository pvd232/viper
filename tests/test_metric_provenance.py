"""Test recording and verifying metric calculations."""

from __future__ import annotations

import hashlib
from pathlib import Path
from unittest.mock import Mock

import pytest
import yaml
from pydantic import Field

import viper.artifact_values as artifacts
import viper.execution._metric as metric_execution
import viper.references as references
from tests.test_offload_recovery import _copy, _services
from tests.test_verification_acceptance import (
    POLICY,
    DocumentStore,
    build_complete_fixture,
    fetch_attempt,
    replace_run_attempts,
    sha256,
    snapshot,
    yaml_bytes,
)
from viper import config
from viper._measurement import citations
from viper.evidence import MetricVerificationReceipt, VerificationError
from viper.inputs import ResolvedExternalInputRef
from viper.journal import JournalEntry
from viper.metrics import (
    MeasurementSink,
    MetricDependency,
    MetricHandle,
    _MetricInputs,
    invoke_metric,
)
from viper.references import (
    StoredFile,
    is_huggingface_file,
)
from viper.reuse import input_identity
from viper.roles import DataRole
from viper.runs import AttemptFailure
from viper.storage import ArtifactStore, import_publication_copies, snapshot_file
from viper.verification import executed_reuse_metric_evidence, verify_run_result


def test_recomputed_metric_requires_one_verification_receipt() -> None:
    """Reject a successful attempt that omits recomputation evidence."""
    resolved_run, store, _ = build_complete_fixture()
    attempt = fetch_attempt(store, resolved_run.attempts[0]).model_copy(
        update={"metric_verification_files": ()}
    )
    invalid_run = replace_run_attempts(store, resolved_run, (attempt,))

    with pytest.raises(VerificationError, match="one immutable verification receipt"):
        verify_run_result(invalid_run, policy=POLICY, fetcher=store.fetch)


def test_metric_receipt_rejects_a_different_recomputed_value() -> None:
    """Reject recomputation evidence whose value fails the frozen comparator."""
    resolved_run, store, _ = build_complete_fixture()
    attempt = fetch_attempt(store, resolved_run.attempts[0])
    reference = attempt.metric_verification_files[0]
    receipt = MetricVerificationReceipt.model_validate(
        yaml.safe_load(store.fetch(reference.stored_at))
    )
    tampered_receipt = receipt.model_copy(
        update={
            "recomputation": receipt.recomputation.model_copy(update={"value": 0.5})
        }
    )
    raw = yaml_bytes(tampered_receipt)
    store.put(reference.stored_at, raw)
    tampered_reference = reference.model_copy(
        update={"sha256": sha256(raw), "bytes": len(raw)}
    )
    invalid_attempt = attempt.model_copy(
        update={"metric_verification_files": (tampered_reference,)}
    )
    invalid_run = replace_run_attempts(store, resolved_run, (invalid_attempt,))

    with pytest.raises(VerificationError, match="does not match its measurement"):
        verify_run_result(invalid_run, policy=POLICY, fetcher=store.fetch)


def test_metric_receipt_rejects_wrong_frozen_config_type() -> None:
    """Reject two matching worker bindings that disagree with the frozen metric."""
    resolved_run, store, _ = build_complete_fixture()
    attempt = fetch_attempt(store, resolved_run.attempts[0])
    reference = attempt.metric_verification_files[0]
    receipt = MetricVerificationReceipt.model_validate(
        yaml.safe_load(store.fetch(reference.stored_at))
    )
    changed_type = receipt.production.config_type.model_copy(
        update={"sha256": "9" * 64}
    )
    tampered = receipt.model_copy(
        update={
            "production": receipt.production.model_copy(
                update={"config_type": changed_type}
            ),
            "recomputation": receipt.recomputation.model_copy(
                update={"config_type": changed_type}
            ),
        }
    )
    raw = yaml_bytes(tampered)
    store.put(reference.stored_at, raw)
    invalid_attempt = attempt.model_copy(
        update={
            "metric_verification_files": (
                reference.model_copy(update={"sha256": sha256(raw), "bytes": len(raw)}),
            ),
        }
    )
    invalid_run = replace_run_attempts(store, resolved_run, (invalid_attempt,))
    with pytest.raises(VerificationError, match="production config type differs"):
        verify_run_result(invalid_run, policy=POLICY, fetcher=store.fetch)


@pytest.mark.parametrize("path", ["unrelated/metric-input.bin", None])
def test_metric_receipt_rejects_same_byte_occurrence(path: str | None) -> None:
    """Reject unrelated occurrences even when the immutable payload bytes agree."""
    resolved_run, store, _ = build_complete_fixture()
    attempt = fetch_attempt(store, resolved_run.attempts[0])
    reference = attempt.metric_verification_files[0]
    receipt = MetricVerificationReceipt.model_validate(
        yaml.safe_load(store.fetch(reference.stored_at))
    )
    dependency = receipt.production.dependencies[0]
    original = dependency.files[0]
    assert is_huggingface_file(original.stored_at)
    copied_location = original.stored_at.model_copy(
        update={
            "snapshot": original.stored_at.snapshot.model_copy(
                update={"commit": "0" * 40}
            ),
            "path": path or original.stored_at.path,
        }
    )
    copied_bytes = store.fetch(original.stored_at)
    store.put(copied_location, copied_bytes)
    copied = original.model_copy(update={"stored_at": copied_location})
    dependencies = (
        dependency.model_copy(update={"files": (copied, *dependency.files[1:])}),
        *receipt.production.dependencies[1:],
    )
    changed = receipt.model_copy(
        update={
            "production": receipt.production.model_copy(
                update={"dependencies": dependencies}
            ),
            "recomputation": receipt.recomputation.model_copy(
                update={"dependencies": dependencies}
            ),
        }
    )
    raw = yaml_bytes(changed)
    store.put(reference.stored_at, raw)
    changed_attempt = attempt.model_copy(
        update={
            "metric_verification_files": (
                reference.model_copy(update={"sha256": sha256(raw), "bytes": len(raw)}),
            )
        }
    )
    changed_run = replace_run_attempts(store, resolved_run, (changed_attempt,))
    with pytest.raises(VerificationError, match="dependency references differ"):
        verify_run_result(changed_run, policy=POLICY, fetcher=store.fetch)


def test_metric_receipt_uses_verified_backing_without_rebinding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify a metric from an imported snapshot with its original receipt intact."""
    resolved_run, documents, _ = build_complete_fixture()
    attempt = fetch_attempt(documents, resolved_run.attempts[0])
    reference = attempt.metric_verification_files[0]
    receipt_raw = documents.fetch(reference.stored_at)
    receipt = MetricVerificationReceipt.model_validate(yaml.safe_load(receipt_raw))
    original = receipt.production.dependencies[0].files[0]
    location = original.stored_at
    assert is_huggingface_file(location)
    snapshot = references.HuggingFaceStageResultSnapshotRef(
        repository=location.snapshot.repository,
        repo_type=location.snapshot.repo_type,
        commit=location.snapshot.commit,
    )
    members = {
        path: documents.fetch(location.model_copy(update={"path": path}))
        for path in documents.list_snapshot_files(snapshot)
    }
    copy, cloud = _copy(tmp_path, members)
    copy = copy.model_copy(update={"source": snapshot})
    _services(monkeypatch, cloud)
    import_publication_copies((copy,), root=tmp_path)
    local = ArtifactStore(tmp_path)

    class BackedDocuments(DocumentStore):
        """Use the ordinary store for the now-unavailable original snapshot."""

        def __call__(self, location: references.StorageRef) -> bytes:
            """Read the original coordinate through verified backing storage."""
            if (
                is_huggingface_file(location)
                and location.snapshot.repository == snapshot.repository
                and location.snapshot.repo_type == snapshot.repo_type
                and location.snapshot.commit == snapshot.commit
            ):
                return local.read(location)
            return super().__call__(location)

        def list_snapshot_files(
            self,
            snapshot: references.HuggingFaceStageResultSnapshotRef
            | references.LocalStageResultSnapshotRef,
        ) -> tuple[str, ...]:
            """Keep the original membership after removing its simulated backend."""
            if snapshot == copy.source:
                return local.list_snapshot_files(snapshot)
            return super().list_snapshot_files(snapshot)

    restored = BackedDocuments()
    restored.documents = dict(documents.documents)
    for path in members:
        del restored.documents[
            documents.key(location.model_copy(update={"path": path}))
        ]
    downloads = cloud.downloads
    verified = verify_run_result(resolved_run, policy=POLICY, fetcher=restored.fetch)
    assert verified.result == resolved_run
    assert restored.fetch(reference.stored_at) == receipt_raw
    assert cloud.downloads == downloads
    # A fresh audit cannot accept changed backing bytes under the original identity.
    payload = local.resolve(original)
    raw = payload.read_bytes()
    assert raw
    payload.chmod(0o600)
    payload.write_bytes(bytes([raw[0] ^ 1]) + raw[1:])
    # A corrupt cache can be repaired online, so make the backing unavailable.
    monkeypatch.setattr(
        cloud,
        "fetch_to_path",
        Mock(side_effect=VerificationError("backing is unavailable")),
    )
    with pytest.raises(VerificationError):
        verify_run_result(resolved_run, policy=POLICY, fetcher=restored.fetch)


def test_metric_receipt_rejects_worker_ownership_tampering() -> None:
    """Reject a recomputation receipt assigned to another run attempt."""
    resolved_run, store, _ = build_complete_fixture()
    attempt = fetch_attempt(store, resolved_run.attempts[0])
    reference = attempt.metric_verification_files[0]
    receipt = MetricVerificationReceipt.model_validate(
        yaml.safe_load(store.fetch(reference.stored_at))
    )
    tampered_receipt = receipt.model_copy(
        update={
            "recomputation": receipt.recomputation.model_copy(update={"attempt_id": 2})
        }
    )
    raw = yaml_bytes(tampered_receipt)
    store.put(reference.stored_at, raw)
    tampered_reference = reference.model_copy(
        update={"sha256": sha256(raw), "bytes": len(raw)}
    )
    invalid_attempt = attempt.model_copy(
        update={"metric_verification_files": (tampered_reference,)}
    )
    invalid_run = replace_run_attempts(store, resolved_run, (invalid_attempt,))

    with pytest.raises(VerificationError, match="receipt is invalid"):
        verify_run_result(invalid_run, policy=POLICY, fetcher=store.fetch)


@pytest.mark.usefixtures("metric_workspace")
def test_metric_config_reaches_live_and_recomputed_execution(tmp_path: Path) -> None:
    """Pass one custom config instance through both metric invocation paths."""

    class Scale(config.MetricConfig):
        factor: float = Field(gt=0)

    received: list[Scale] = []

    def scaled(value: float, *, config: Scale) -> float:
        received.append(config)
        return value * config.factor

    selected_config = Scale(factor=2.0)
    context = _MetricInputs(config=selected_config)
    sink = MeasurementSink(
        tmp_path / "scaled.jsonl",
        run_id="01JABCDEFGHJKMNPQRSTVWXYZ0",
        attempt_id=1,
        stage_id="train",
        metric_id="scaled",
    )

    assert MetricHandle(scaled, sink, context).evaluate(3.0).value == 6.0
    assert invoke_metric(scaled, context, 4.0) == 8.0
    assert received == [selected_config, selected_config]


def test_metric_dependencies_reuse_snapshot_references() -> None:
    """Bind captured inputs and artifacts to the same snapshot in declared order."""
    stage_snapshot = snapshot("7" * 40)
    labels = snapshot_file("inputs/labels.bin", b"labels")
    predictions = snapshot_file("artifacts/predictions/predictions.bin", b"predictions")
    dependencies = (
        MetricDependency(source="input", name="labels", data_role=DataRole.TEST),
        MetricDependency(
            source="artifact", name="predictions", data_role=DataRole.TEST
        ),
    )
    resolved = metric_execution._resolve_metric_dependencies(
        dependencies,
        snapshot=stage_snapshot,
        artifacts={
            "predictions": artifacts.ResolvedSingleFileArtifact(
                relative_path="predictions.bin", file=predictions
            )
        },
        inputs={
            "labels": ResolvedExternalInputRef(
                source="labels.bin", file=labels, data_role=DataRole.TEST
            )
        },
        producer_inputs={},
    )

    assert tuple(item.dependency for item in resolved) == dependencies
    for item, member in zip(resolved, (labels, predictions), strict=True):
        (reference,) = item.files
        assert reference.stored_at == StoredFile(
            snapshot=stage_snapshot, path=member.path
        )
        assert reference.sha256 == member.sha256
        assert reference.bytes == member.bytes


def test_metric_dependency_hashing_streams_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Hash multichunk inputs without whole-file reads and detect altered bytes."""
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    payloads = {"b.bin": b"b" * 1_000_000, "a.bin": b"a" * 600_000}
    for name, raw in payloads.items():
        (bundle / name).write_bytes(raw)
    expected = tuple(
        (hashlib.sha256(raw).hexdigest(), len(raw))
        for _, raw in sorted(payloads.items())
    )

    def whole_file_read(path: Path) -> bytes:
        """Fail if hashing allocates a complete payload."""
        raise AssertionError(f"whole-file read: {path}")

    monkeypatch.setattr(Path, "read_bytes", whole_file_read)
    assert (
        tuple(
            (file.sha256, file.bytes)
            for file in input_identity("data", DataRole.TRAIN, bundle).files
        )
        == expected
    )
    assert (
        tuple(
            (file.sha256, file.bytes)
            for file in input_identity("data", DataRole.TRAIN, bundle / "a.bin").files
        )
        == expected[:1]
    )
    (bundle / "a.bin").write_bytes(b"x" + payloads["a.bin"][1:])
    assert (
        tuple(
            (file.sha256, file.bytes)
            for file in input_identity("data", DataRole.TRAIN, bundle).files
        )
        != expected
    )


@pytest.mark.parametrize("kind", ("missing", "empty", "symlink"))
def test_metric_dependency_hashing_rejects_invalid_paths(
    tmp_path: Path, kind: str
) -> None:
    """Preserve missing, empty-bundle, and symbolic-link rejection."""
    path = tmp_path / "dependency"
    if kind == "empty":
        path.mkdir()
    elif kind == "symlink":
        original = tmp_path / "original"
        original.write_bytes(b"data")
        path.symlink_to(original)
    with pytest.raises(ValueError, match="absent|no regular files|symbolic link"):
        input_identity("data", DataRole.TRAIN, path)


@pytest.mark.parametrize("mode", ["before", "between", "corrupt", "wrong_stage"])
def test_interrupted_metric_phase_verifies_available_evidence(mode: str) -> None:
    """Distinguish an interrupted metric phase from missing or corrupt evidence."""
    run, store, _ = build_complete_fixture()
    attempt = fetch_attempt(store, run.attempts[0])
    active = "train" if mode == "wrong_stage" else "evaluate"
    states = (
        "allocated",
        "preflighting",
        "running_stage",
        "publishing_stage",
        "terminal",
    )
    raw = b"".join(
        JournalEntry.model_validate(
            {
                "sequence": index + 1,
                "state": state,
                "recorded_at": attempt.completed_at
                if state == "terminal"
                else attempt.started_at,
                "event": state,
                "details": {"stage_id": active},
            }
        )
        .model_dump_json()
        .encode()
        + b"\n"
        for index, state in enumerate(states)
    )
    store.put(attempt.journal.stored_at, raw)
    journal = attempt.journal.model_copy(
        update={"sha256": sha256(raw), "bytes": len(raw)}
    )
    if mode == "corrupt":
        store.put(attempt.metric_verification_files[0].stored_at, b"corrupt")
    failed = attempt.model_copy(
        update={
            "status": "failed",
            "journal": journal,
            "failure": AttemptFailure(
                code="execution_failed",
                stage_id=active,
                message="metric worker interrupted",
                occurred_at=attempt.completed_at,
            ),
            "metric_verification_files": attempt.metric_verification_files
            if mode == "corrupt"
            else (),
            # Training finished before the interrupted evaluation.
            "measurement_files": attempt.measurement_files[1:]
            if mode == "before"
            else attempt.measurement_files,
        }
    )
    failed_run = replace_run_attempts(store, run, (failed,)).model_copy(
        update={"status": "failed", "successful_attempt_id": None}
    )
    if mode in {"corrupt", "wrong_stage"}:
        with pytest.raises(VerificationError):
            verify_run_result(failed_run, policy=POLICY, fetcher=store.fetch)
        return
    verified = verify_run_result(failed_run, policy=POLICY, fetcher=store.fetch)
    with pytest.raises(VerificationError, match="interrupted metric stage"):
        executed_reuse_metric_evidence(
            verified, failed, "evaluate", ("pearson_correlation",)
        )


def test_metric_receipt_rejects_equal_value_with_another_producer() -> None:
    """Reject a genuine selection from a second call, even when its bits agree."""
    run, store, _ = build_complete_fixture()
    verified = verify_run_result(run, policy=POLICY, fetcher=store.fetch)
    attempt = fetch_attempt(store, run.attempts[0])
    ref = attempt.metric_verification_files[0]
    receipt = MetricVerificationReceipt.model_validate(
        yaml.safe_load(store.fetch(ref.stored_at))
    )
    spec = next(
        m
        for m in verified.plan.experiment.metrics
        if m.metric_id == receipt.production.metric_id
    )
    row = verified.measurements[0]
    other = row.model_copy(
        update={
            "producer": row.producer.model_copy(
                update={"attempt_id": row.producer.attempt_id + 1}
            )
        }
    )
    first = citations((row,), spec)[0]
    changed = citations((other,), spec)[0]
    assert not first.selector and first.digest != changed.digest
    raw = yaml_bytes(receipt.model_copy(update={"citation": changed}))
    store.put(ref.stored_at, raw)
    forged = ref.model_copy(update={"sha256": sha256(raw), "bytes": len(raw)})
    updated = attempt.model_copy(update={"metric_verification_files": (forged,)})
    tampered = replace_run_attempts(store, run, (updated,))
    with pytest.raises(VerificationError, match="different occurrence"):
        verify_run_result(tampered, policy=POLICY, fetcher=store.fetch)
