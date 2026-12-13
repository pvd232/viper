"""Tests for active Python-environment observation and diagnosis."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import TypeAdapter, ValidationError

import viper.runtime as runtime
from viper._verification.runtime import verify_process_execution
from viper.serialization import document_digest


def test_numpy_framework_defaults_without_changing_serialized_identity() -> None:
    """Default construction retains the explicit canonical framework discriminator."""
    implicit = runtime.NumPyReproducibilitySpec()
    explicit = runtime.NumPyReproducibilitySpec(framework="numpy")
    assert implicit == explicit
    assert implicit.model_dump_json() == explicit.model_dump_json()
    assert implicit.model_dump()["framework"] == "numpy"
    adapter = TypeAdapter(runtime.RuntimeSpec)
    assert isinstance(
        adapter.validate_json(implicit.model_dump_json()),
        runtime.NumPyReproducibilitySpec,
    )
    assert isinstance(
        adapter.validate_json(runtime.JaxReproducibilitySpec().model_dump_json()),
        runtime.JaxReproducibilitySpec,
    )
    with pytest.raises(ValidationError):
        runtime.NumPyReproducibilitySpec.model_validate({"framework": "jax"})


class _Distribution:
    """Supply the metadata interface used by importlib.metadata distributions."""

    def __init__(self, name: str, version: str, root: Path) -> None:
        self.metadata = {"Name": name}
        self.version = version
        self.root = root

    def locate_file(self, path: str) -> Path:
        """Resolve a package-relative path below the test installation root."""
        return self.root / path


def _install_conflict(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> tuple[Path, ...]:
    """Install two synthetic cffi versions at distinct search roots."""
    roots = (tmp_path / "first-site", tmp_path / "second-site")
    distributions = (
        _Distribution("cffi", "1.16.0", roots[0]),
        _Distribution("CFFI", "1.17.0", roots[1]),
    )
    monkeypatch.setattr(
        runtime.importlib.metadata,
        "distributions",
        lambda: distributions,
    )
    monkeypatch.setattr(runtime.sys, "executable", str(tmp_path / "bin/python"))
    monkeypatch.setattr(runtime.sys, "path", [str(root) for root in roots])
    return roots


def test_python_env_conflict_reports_actionable_locations(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Name every conflicting version, root, interpreter, and search path."""
    roots = _install_conflict(monkeypatch, tmp_path)

    with pytest.raises(runtime.PythonEnvironmentError) as caught:
        runtime.observe_python_env()

    message = str(caught.value)
    assert "1.16.0" in message
    assert "1.17.0" in message
    assert all(str(root) in message for root in roots)
    assert str(tmp_path / "bin/python") in message
    assert "sys.path" in message
    diagnosis = caught.value.diagnosis
    assert diagnosis.interpreter == tmp_path / "bin/python"
    assert diagnosis.search_paths == tuple(str(root) for root in roots)
    assert diagnosis.conflicts[0].name == "cffi"
    assert diagnosis.violations == ("conflicting_versions",)


def test_python_env_rejects_an_empty_distribution_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Report the existing no-distributions rule through the shared diagnosis."""
    monkeypatch.setattr(runtime.importlib.metadata, "distributions", lambda: ())

    diagnosis = runtime.diagnose_python_env()

    assert diagnosis.healthy is False
    assert diagnosis.violations == ("no_distributions",)
    with pytest.raises(runtime.PythonEnvironmentError) as caught:
        runtime.observe_python_env()
    assert caught.value.diagnosis == diagnosis


def test_python_env_preserves_the_active_interpreter_symlink(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Report the active venv entrypoint rather than its base-runtime target."""
    target = tmp_path / "base/python"
    target.parent.mkdir()
    target.touch()
    executable = tmp_path / "venv/bin/python"
    executable.parent.mkdir(parents=True)
    executable.symlink_to(target)
    monkeypatch.setattr(runtime.sys, "executable", str(executable))
    monkeypatch.setattr(
        runtime.importlib.metadata,
        "distributions",
        lambda: (_Distribution("example", "1.0", tmp_path / "site-packages"),),
    )

    diagnosis = runtime.diagnose_python_env()

    assert diagnosis.interpreter == executable


def _execution_startup() -> runtime.ProcessStartupReceipt:
    """Build synthetic complete NumPy evidence for independent receipt checks."""
    settings = runtime.NumPyReproducibilitySpec()
    controls = runtime.NumPyRuntimeControlsReceipt()
    return runtime.ProcessStartupReceipt(
        env={},
        reproducibility=settings,
        observed_controls=controls,
        generators=(),
        execution=runtime.RuntimeExecutionReceipt(
            mechanism="python-monitoring-v1",
            framework="numpy",
            control_checks=2,
            final_controls=controls,
        ),
    )


def test_execution_evidence_preserves_legacy_serialization() -> None:
    """Parse historical bytes faithfully and reject their missing enforcement."""
    complete = _execution_startup()
    verify_process_execution(
        complete,
        complete.reproducibility,
        "cpu",
        python_env=runtime.observe_python_env(),
    )
    payload = complete.model_dump(mode="json")
    payload.pop("execution")
    historical = runtime.ProcessStartupReceipt.model_validate(payload)
    assert historical.model_dump(mode="json") == payload
    assert document_digest(historical) == document_digest(
        complete.model_copy(update={"execution": None})
    )
    with pytest.raises(ValueError, match="execution.evidence"):
        verify_process_execution(
            historical,
            complete.reproducibility,
            "cpu",
            python_env=runtime.observe_python_env(),
        )


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("mechanism", "entry-only", "execution.mechanism"),
        ("mechanism", "python-profile-v1", "execution.mechanism"),
        ("framework", "torch", "execution.framework"),
        ("control_checks", 1, "entry and exit control checks"),
    ],
)
def test_execution_receipt_rejects_changed_claims(
    field: str, value: str | int, message: str
) -> None:
    """Reject altered enforcement claims even on an unchecked model copy."""
    startup = _execution_startup()
    assert startup.execution is not None
    changed = startup.model_copy(
        update={"execution": startup.execution.model_copy(update={field: value})}
    )
    with pytest.raises(ValueError, match=message):
        verify_process_execution(
            changed,
            startup.reproducibility,
            "cpu",
            python_env=runtime.observe_python_env(),
        )


@pytest.mark.parametrize(
    "field", ["mechanism", "framework", "control_checks", "final_controls"]
)
def test_execution_receipt_requires_each_observed_field(field: str) -> None:
    """Reject incomplete structured evidence during protocol parsing."""
    startup = _execution_startup()
    assert startup.execution is not None
    payload = startup.execution.model_dump(mode="json")
    payload.pop(field)
    with pytest.raises(ValidationError, match=field):
        runtime.RuntimeExecutionReceipt.model_validate(payload)


def test_execution_receipt_rejects_terminal_framework_mismatch() -> None:
    """Require terminal control readings from the requested framework."""
    startup = _execution_startup()
    assert startup.execution is not None
    controls = runtime.JaxRuntimeControlsReceipt(
        backend="cpu",
        matmul_precision="highest",
        enable_x64=False,
        threefry_partitionable=True,
        default_prng_impl="threefry2x32",
        random_seed_offset=0,
        disable_jit=False,
        enable_compilation_cache=False,
    )
    changed = startup.model_copy(
        update={
            "execution": startup.execution.model_copy(
                update={"final_controls": controls}
            )
        }
    )
    with pytest.raises(ValueError, match="expected CPU NumPy runtime evidence"):
        verify_process_execution(
            changed,
            startup.reproducibility,
            "cpu",
            python_env=runtime.observe_python_env(),
        )


@pytest.mark.parametrize("cuda", (False, True))
def test_fresh_child_normalizes_external_cuda_overrides(
    monkeypatch: pytest.MonkeyPatch, cuda: bool
) -> None:
    """Keep declared CUDA controls authoritative while preserving CPU-only use."""
    for name in runtime.CUDA_NUMERICAL_OVERRIDES:
        monkeypatch.setenv(name, "0")
    monkeypatch.setattr(runtime, "select_cuda_device", lambda *args: 0)
    _, settings = runtime.resolve_execution_policy()
    compute = (
        runtime.CUDAComputeSpec(model="NVIDIA L4", count=1)
        if cuda
        else runtime.CPUComputeSpec()
    )
    environment = runtime.child_process_environment(7, settings, compute)
    for name in runtime.CUDA_NUMERICAL_OVERRIDES:
        assert environment.get(name) == (None if cuda else "0")
        assert runtime.os.environ[name] == "0"
    assert environment["CUBLAS_WORKSPACE_CONFIG"] == ":4096:8"
    assert environment["CUDA_VISIBLE_DEVICES"] == ("0" if cuda else "")
