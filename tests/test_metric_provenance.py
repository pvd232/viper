"""Acceptance checks for immutable metric execution and verification evidence."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
import yaml
from pydantic import Field

import viper._verification.metrics as metric_verification
import viper.artifacts as artifacts
import viper.execution._metric as metric_execution
import viper.metrics as metrics
import viper.references as references
from tests.test_verification_acceptance import (
    POLICY,
    build_complete_fixture,
    fetch_attempt,
    replace_run_attempts,
    sha256,
    yaml_bytes,
)
from viper import config
from viper.evidence import VerificationError
from viper.metrics import (
    MeasurementSink,
    MetricContext,
    MetricHandle,
    MetricVerificationReceipt,
    invoke_metric,
)
from viper.reuse import input_identity
from viper.stages import ComputationResult
from viper.verification import verify_run_result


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


def test_metric_receipt_same_byte_occurrence_policy() -> None:
    """Characterize current copy admission; fresh verification still reads the bytes."""
    resolved_run, store, _ = build_complete_fixture()
    attempt = fetch_attempt(store, resolved_run.attempts[0])
    reference = attempt.metric_verification_files[0]
    receipt = MetricVerificationReceipt.model_validate(
        yaml.safe_load(store.fetch(reference.stored_at))
    )
    dependency = receipt.production.dependencies[0]
    original = dependency.files[0]
    assert isinstance(original.stored_at, references.HuggingFaceFileRef)
    copied_location = original.stored_at.model_copy(
        update={"commit": "0" * 40, "path": "unrelated/metric-input.bin"}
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
    # The live proof currently admits any verified occurrence with identical bytes.
    verify_run_result(changed_run, policy=POLICY, fetcher=store.fetch)
    assert copied_bytes
    store.put(copied_location, bytes([copied_bytes[0] ^ 1]) + copied_bytes[1:])
    with pytest.raises(VerificationError):
        verify_run_result(changed_run, policy=POLICY, fetcher=store.fetch)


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


def test_metric_config_reaches_live_and_recomputed_execution(tmp_path: Path) -> None:
    """Pass one custom config instance through both metric invocation paths."""

    class Scale(config.MetricConfig):
        factor: float = Field(gt=0)

    received: list[Scale] = []

    def scaled(context: MetricContext[Scale], value: float) -> float:
        received.append(context.config)
        return value * context.config.factor

    selected_config = Scale(factor=2.0)
    context = MetricContext(config=selected_config)
    sink = MeasurementSink(
        tmp_path / "scaled.jsonl",
        run_id="01JABCDEFGHJKMNPQRSTVWXYZ0",
        attempt_id=1,
        stage_id="train",
        metric_id="scaled",
    )

    assert MetricHandle(scaled, sink, context).record(3.0).value == 6.0
    assert invoke_metric(scaled, context, 4.0) == 8.0
    assert received == [selected_config, selected_config]


def test_metric_dependencies_reuse_snapshot_references() -> None:
    """Derive a metric artifact reference from its enclosing stage snapshot."""
    file = references.SnapshotFileRef(
        path="artifacts/predictions.bin", sha256="a" * 64, bytes=4
    )
    stage_ref = references.StageResultRef(
        stage_id="eval",
        snapshot=references.LocalStageResultSnapshotRef(
            workspace=Path("/workspace"),
            commit="b" * 64,
        ),
        resolved_spec=references.SnapshotFileRef(
            path="stages/eval/resolved.yaml",
            sha256="c" * 64,
            bytes=10,
        ),
    )
    dependency = metrics.MetricDependency(
        source="artifact",
        name="predictions",
        data_role="eval",
    )
    resolved = metric_execution._resolve_metric_dependencies(
        ComputationResult.model_construct(
            inputs={},
            artifacts={
                "predictions": artifacts.ResolvedSingleFileArtifact(
                    relative_path="predictions.json",
                    file=file,
                )
            },
        ),
        stage_ref,
        metrics.MetricSpec.model_construct(dependencies=(dependency,)),
        {},
    )

    assert resolved[0].files[0].stored_at == references.LocalFileRef(
        workspace=Path("/workspace"),
        commit="b" * 64,
        path=file.path,
    )


def test_metric_dependency_rejects_republished_payload() -> None:
    """Treat equal bytes at another immutable revision as a different reference."""
    expected = references.ResolvedFileRef(
        sha256="a" * 64,
        bytes=4,
        stored_at=references.LocalFileRef(
            workspace=Path("/workspace"),
            commit="b" * 64,
            path="predictions.bin",
        ),
    )
    republished = expected.model_copy(
        update={
            "stored_at": references.LocalFileRef(
                workspace=Path("/workspace"),
                commit="c" * 64,
                path="predictions.bin",
            )
        }
    )

    dependency = metrics.MetricDependency(
        source="artifact",
        name="predictions",
        data_role="eval",
    )
    with pytest.raises(VerificationError, match="dependency references differ"):
        metric_verification.verify_metric_dependency_references(
            metrics.ResolvedMetricDependency(
                dependency=dependency,
                files=(republished,),
            ),
            metrics.ResolvedMetricDependency(
                dependency=dependency,
                files=(expected,),
            ),
            "accuracy",
        )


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
            for file in input_identity("data", "training", bundle).files
        )
        == expected
    )
    assert (
        tuple(
            (file.sha256, file.bytes)
            for file in input_identity("data", "training", bundle / "a.bin").files
        )
        == expected[:1]
    )
    (bundle / "a.bin").write_bytes(b"x" + payloads["a.bin"][1:])
    assert (
        tuple(
            (file.sha256, file.bytes)
            for file in input_identity("data", "training", bundle).files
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
        input_identity("data", "training", path)
