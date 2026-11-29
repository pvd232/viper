"""Focused rejection and durability observers for PB-10 runtime consolidation."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal, cast

import pytest

import viper.runtime as runtime
from tests.test_verification_acceptance import (
    POLICY,
    build_complete_fixture,
    fetch_attempt,
    replace_run_attempts,
    sha256,
    yaml_bytes,
)
from viper._verification.attempt import _verify_unresolved_stage_invocation
from viper._verification.storage import read_resolved_file
from viper.evidence import VerificationError
from viper.metrics import MetricVerificationReceipt
from viper.runs import RunPlan
from viper.serialization import parse_yaml_bytes
from viper.stages import ComputationApplication, ComputationApplicationUnion
from viper.verification import verify_run_result
from viper.worker import worker_python_path
from viper.workspace import AttemptWorkspace, RunWorkspaceLock, WorkspaceError


@pytest.mark.parametrize("operation", ["ftruncate", "write", "fsync"])
@pytest.mark.parametrize("attempt_owner", [False, True])
def test_post_flock_failure_releases_descriptor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, operation: str, attempt_owner: bool
) -> None:
    """Every post-acquisition PID write failure relinquishes the shared lock."""
    run_id = "01JABCDEFGHJKMNPQRSTVWXYZ"
    run_lock = RunWorkspaceLock.for_run(tmp_path, run_id)
    attempt_lock = AttemptWorkspace.create(tmp_path, run_id, 1)
    owner = attempt_lock if attempt_owner else run_lock
    competitor = run_lock if attempt_owner else attempt_lock

    def fail(*args: object) -> None:
        """Inject the original I/O failure after acquiring the descriptor."""
        raise OSError("PID write failure")

    with monkeypatch.context() as patch:
        patch.setattr(os, operation, fail)
        with pytest.raises(OSError, match="PID write failure"):
            owner.acquire()
    competitor.acquire()
    try:
        with pytest.raises(WorkspaceError, match="active owner"):
            owner.acquire()
    finally:
        competitor.release()
    owner.acquire()
    owner.release()


@pytest.mark.parametrize("existing", [None, "", "one", f"one{os.pathsep}two"])
def test_worker_environment_preserves_pythonpath(
    monkeypatch: pytest.MonkeyPatch, existing: str | None
) -> None:
    """Unset and empty paths retain their distinct historical launch semantics."""
    monkeypatch.setenv("VIPER_TEST_INHERITED", "keep")
    monkeypatch.setenv("CUBLAS_WORKSPACE_CONFIG", "stale")
    if existing is None:
        monkeypatch.delenv("PYTHONPATH", raising=False)
    else:
        monkeypatch.setenv("PYTHONPATH", existing)
    package_root = str(Path(runtime.__file__).resolve().parents[1])
    expected = (
        package_root if existing is None else f"{package_root}{os.pathsep}{existing}"
    )
    assert worker_python_path(existing) == expected
    _, controls = runtime.resolve_execution_policy("relaxed")
    env = runtime.child_process_environment(7, controls, runtime.CPUComputeSpec())
    assert env["PYTHONPATH"] == expected
    assert env["VIPER_TEST_INHERITED"] == "keep"
    assert env["CUDA_VISIBLE_DEVICES"] == ""
    assert env["PYTHONHASHSEED"] == "7"
    assert (
        env.get("CUBLAS_WORKSPACE_CONFIG")
        == controls.determinism.cublas_workspace_config
    )
    assert os.environ["CUBLAS_WORKSPACE_CONFIG"] == "stale"


@pytest.mark.parametrize("purpose", ["production", "recomputation"])
@pytest.mark.parametrize(
    "defect,pattern",
    [
        ("duplicate_named", "NumPy generator receipts are duplicated"),
        ("legacy", "legacy NumPy generator receipt differs"),
        ("cuda", "CPU startup includes a CUDA generator receipt"),
        ("provisioning", "provisioning source differs"),
    ],
)
def test_metric_runtime_rejects_stage_grade_tampering(
    purpose: Literal["production", "recomputation"], defect: str, pattern: str
) -> None:
    """Both independently executed metric receipts obey the full runtime contract."""
    resolved, store, _ = build_complete_fixture()
    attempt = fetch_attempt(store, resolved.attempts[0])
    reference = attempt.metric_verification_files[0]
    receipt = MetricVerificationReceipt.model_validate(
        parse_yaml_bytes(store.fetch(reference.stored_at))
    )
    worker = getattr(receipt, purpose)
    startup = worker.startup
    generators = startup.generators
    if defect == "duplicate_named":
        named = next(item for item in generators if item.family == "numpy_generator")
        generators += (named,)
    elif defect == "legacy":
        generators = tuple(item for item in generators if item.family != "numpy_legacy")
    elif defect == "cuda":
        generators += (
            runtime.GeneratorInitializationReceipt(
                family="torch_cuda",
                seed=generators[0].seed,
                device_index=0,
                state_sha256="a" * 64,
            ),
        )
    else:
        host = worker.execution_context.host
        assert isinstance(host, runtime.GCEHostContext)
        worker = worker.model_copy(
            update={
                "execution_context": worker.execution_context.model_copy(
                    update={
                        "host": host.model_copy(
                            update={
                                "provisioning": host.provisioning.model_copy(
                                    update={"id": "different"}
                                )
                            }
                        )
                    }
                )
            }
        )
    worker = worker.model_copy(
        update={"startup": startup.model_copy(update={"generators": generators})}
    )
    changed = receipt.model_copy(update={purpose: worker})
    raw = yaml_bytes(changed)
    store.put(reference.stored_at, raw)
    reference = reference.model_copy(update={"sha256": sha256(raw), "bytes": len(raw)})
    attempt = attempt.model_copy(
        update={
            "metric_verification_files": (
                reference,
                *attempt.metric_verification_files[1:],
            )
        }
    )
    changed_run = replace_run_attempts(store, resolved, (attempt,))
    with pytest.raises(VerificationError, match=pattern):
        verify_run_result(changed_run, policy=POLICY, fetcher=store.fetch)


def test_unresolved_invocation_requires_canonical_address() -> None:
    """A byte-identical active receipt cannot move to an arbitrary storage path."""
    resolved, store, _ = build_complete_fixture()
    verified = verify_run_result(resolved, policy=POLICY, fetcher=store.fetch)
    attempt = fetch_attempt(store, resolved.attempts[0])
    run = RunPlan.model_validate(parse_yaml_bytes(store.fetch(resolved.spec.stored_at)))
    stage_id = run.stages[0].stage_id
    stage = verified.plan.stages[stage_id]
    assert isinstance(stage, ComputationApplication)
    reference = attempt.invocations[0]
    raw = read_resolved_file(reference, fetcher=store.fetch)
    moved = reference.model_copy(
        update={
            "stored_at": reference.stored_at.model_copy(
                update={"path": "other/invocation.yaml"}
            )
        }
    )
    store.put(moved.stored_at, raw)
    with pytest.raises(VerificationError, match="outside its canonical path"):
        _verify_unresolved_stage_invocation(
            moved,
            attempt=attempt,
            run=run,
            stage_id=stage_id,
            stage=cast(ComputationApplicationUnion, stage),
            stage_specs=verified.plan.stages,
            fetcher=store.fetch,
        )
