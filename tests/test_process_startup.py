"""Test process startup settings and the recorded random generator state."""

import ast
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import viper.runtime as runtime
from tests.jax_acceptance import acceptance
from viper import _subprocess
from viper._numerical_runtime import numerical_execution
from viper._verification.runtime import verify_process_startup
from viper.evidence import VerificationError
from viper.references import GitFileRef
from viper.repository import read_local_git_source, read_source
from viper.resume import DataLoaderConfiguration
from viper.runtime import (
    CPUBackendContext,
    CPUComputeSpec,
    CUDABackendContext,
    CUDAComputeSpec,
    CUDADeviceContext,
    NumPyRandomnessSpec,
    ParallelismSpec,
    ReproducibilitySpec,
    TorchDeterminismSpec,
    TorchPrecisionSpec,
    apply_reproducibility,
    process_environment,
    validate_execution_backend,
)


def _run_git(root: Path, *arguments: str) -> None:
    """Create the committed Git fixture through the spawn-safe facade."""
    _subprocess.run(
        ("git", "-C", str(root), *arguments),
        check=True,
        capture_output=True,
    )


def test_run_uses_spawn_bridge_without_fork(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Execute the target with cwd, environment, and input while fork is disabled."""
    monkeypatch.setattr(_subprocess, "_use_spawn_bridge", lambda: True)

    def reject_fork(*args: object, **kwargs: object) -> None:
        raise AssertionError("spawn-safe execution called fork")

    monkeypatch.setattr(subprocess, "_fork_exec", reject_fork)
    environment = {**os.environ, "VIPER_SPAWN_VALUE": "observed"}
    completed = _subprocess.run(
        (
            sys.executable,
            "-c",
            "import os,sys; print(os.getcwd()); "
            "print(os.environ['VIPER_SPAWN_VALUE']); print(sys.stdin.read())",
        ),
        cwd=tmp_path,
        env=environment,
        input="payload",
        capture_output=True,
        text=True,
        check=True,
    )

    assert completed.returncode == 0
    assert completed.stdout.splitlines() == [
        str(tmp_path),
        "observed",
        "payload",
    ]


def test_popen_preserves_new_process_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Apply ``start_new_session`` inside the bridge before target execution."""
    monkeypatch.setattr(_subprocess, "_use_spawn_bridge", lambda: True)
    process = _subprocess.Popen(
        (
            sys.executable,
            "-c",
            "import os; print(os.getsid(0) == os.getpid())",
        ),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )

    stdout, stderr = process.communicate(timeout=10)

    assert process.returncode == 0, stderr.decode(errors="replace")
    assert stdout == b"True\n"


def test_run_rejects_nonzero_target_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Require successful target execution when ``check`` is enabled."""
    monkeypatch.setattr(_subprocess, "_use_spawn_bridge", lambda: True)

    with pytest.raises(subprocess.CalledProcessError) as failure:
        _subprocess.run(
            (sys.executable, "-c", "raise SystemExit(7)"),
            capture_output=True,
            check=True,
        )

    assert failure.value.returncode == 7


def test_preflight_git_read_executes_without_fork(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Read committed bytes through the migrated preflight process boundary."""
    _run_git(tmp_path, "init", "--quiet")
    _run_git(tmp_path, "config", "user.name", "VIPER test")
    _run_git(tmp_path, "config", "user.email", "test@example.com")
    _run_git(tmp_path, "remote", "add", "origin", "https://github.com/example/source")
    (tmp_path / "viper.toml").write_text("[workspace]\nschema_version = 2\n")
    (tmp_path / "value.txt").write_text("committed\n", encoding="utf-8")
    _run_git(tmp_path, "add", "value.txt")
    _run_git(tmp_path, "commit", "--quiet", "-m", "fixture")
    monkeypatch.setattr(_subprocess, "_use_spawn_bridge", lambda: True)

    def reject_fork(*args: object, **kwargs: object) -> None:
        raise AssertionError("preflight Git read called fork")

    monkeypatch.setattr(subprocess, "_fork_exec", reject_fork)

    source = read_source(tmp_path)
    reference = GitFileRef(
        repository=source.repository, commit=source.commit, path="value.txt"
    )
    assert read_local_git_source(tmp_path, reference) == b"committed\n"


def test_runtime_observation_does_not_invoke_platform_processor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Avoid the hidden subprocess used by ``platform.processor()``."""

    def reject_processor_probe() -> str:
        raise AssertionError("runtime observation launched the processor probe")

    # 1. Load native binaries under the real host before simulating its metadata.
    runtime.torch_runtime()
    monkeypatch.setattr(runtime.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(runtime.platform, "processor", reject_processor_probe)

    observed = runtime.observe_local_execution(CPUComputeSpec())

    assert observed.cpu.model == observed.cpu.architecture


def test_repository_launch_sites_use_spawn_safe_subprocess() -> None:
    """Keep repository-owned subprocess calls behind the spawn-safe facade."""
    repository_root = Path(__file__).parents[1]
    search_roots = (repository_root / "src/viper", repository_root / "tests")
    direct_imports: list[str] = []
    for search_root in search_roots:
        for path in sorted(search_root.rglob("*.py")):
            relative_path = path.relative_to(repository_root).as_posix()
            if relative_path in {
                "src/viper/_subprocess.py",
                "tests/test_process_startup.py",
            }:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import) and any(
                    alias.name == "subprocess" for alias in node.names
                ):
                    direct_imports.append(relative_path)
                if isinstance(node, ast.ImportFrom) and node.module == "subprocess":
                    direct_imports.append(relative_path)

    assert direct_imports == []


def _controls() -> ReproducibilitySpec:
    """Build the run controls used by startup tests."""
    return ReproducibilitySpec(
        determinism=TorchDeterminismSpec(
            deterministic_algorithms=True,
            deterministic_warn_only=False,
            cudnn_deterministic=True,
            cudnn_benchmark=False,
            cublas_workspace_config=":4096:8",
        ),
        precision=TorchPrecisionSpec(
            float32_matmul_precision="highest",
            cudnn_allow_tf32=False,
            autocast_enabled=False,
            autocast_dtype=None,
        ),
        parallelism=ParallelismSpec(
            process_count=1,
            torch_intraop_threads=1,
            torch_interop_threads=1,
            dataloader=DataLoaderConfiguration(workers=0),
        ),
        numpy_randomness=NumPyRandomnessSpec(
            generators={"augmentation": "PCG64"},
            capture_legacy_global=True,
        ),
    )


def test_process_environment_hides_cuda_from_a_cpu_stage() -> None:
    """Derive the complete allowlisted startup mapping for CPU execution."""
    values = process_environment(7, _controls(), CPUComputeSpec())

    assert values == {
        "PYTHONHASHSEED": "7",
        "OMP_NUM_THREADS": "1",
        "MKL_NUM_THREADS": "1",
        "CUBLAS_WORKSPACE_CONFIG": ":4096:8",
        "CUDA_VISIBLE_DEVICES": "",
    }


def test_process_environment_rejects_multi_gpu_startup() -> None:
    """Route a multi-device request to the deferred distributed contract."""
    with pytest.raises(ValueError, match="startup.distributed"):
        process_environment(
            7,
            _controls(),
            CUDAComputeSpec(model="NVIDIA L4", count=2),
            cuda_ordinal=0,
        )


def test_explicit_numpy_runtime_records_and_verifies_only_its_own_controls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify genuine CPU NumPy evidence without using the Torch implementation."""
    settings = runtime.NumPyReproducibilitySpec(
        numpy_randomness=NumPyRandomnessSpec(
            generators={"sampling": "PCG64"}, capture_legacy_global=True
        ),
    )
    monkeypatch.setattr(
        runtime, "torch_runtime", lambda: pytest.fail("selected NumPy loaded Torch")
    )
    monkeypatch.delenv("CUBLAS_WORKSPACE_CONFIG", raising=False)
    compute = CPUComputeSpec()
    for key, value in process_environment(7, settings, compute).items():
        monkeypatch.setenv(key, value)
    initialized = apply_reproducibility(7, settings)
    receipt = runtime.observe_process_startup(initialized, settings, "cpu")
    with numerical_execution(
        receipt, numpy_generators=initialized.numpy_generators
    ) as guard:
        initialized.numpy_generators["sampling"].random()
    receipt = guard.receipt()
    verify_process_startup(
        "build", 7, settings, compute, receipt, python_env=runtime.observe_python_env()
    )
    assert {generator.family for generator in receipt.generators} == {
        "python",
        "numpy_generator",
        "numpy_legacy",
    }
    assert isinstance(receipt.observed_controls, runtime.NumPyRuntimeControlsReceipt)
    assert (
        runtime.ProcessStartupReceipt.model_validate_json(receipt.model_dump_json())
        == receipt
    )
    changed = receipt.model_copy(update={"generators": receipt.generators[:-1]})
    with pytest.raises(VerificationError, match="generator"):
        verify_process_startup(
            "build",
            7,
            settings,
            compute,
            changed,
            python_env=runtime.observe_python_env(),
        )
    with pytest.raises(ValueError, match="CPU execution only"):
        process_environment(
            7, settings, CUDAComputeSpec(model="NVIDIA L4", count=1), cuda_ordinal=0
        )


def test_named_numpy_receipt_identifies_the_delivered_generator() -> None:
    """Hash the same initialized generator object delivered to StageContext."""
    initialized = apply_reproducibility(7, _controls())
    generator = initialized.numpy_generators["augmentation"]
    receipt = next(
        value for value in initialized.generators if value.family == "numpy_generator"
    )
    initial_raw = json.dumps(
        generator.bit_generator.state,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")

    assert receipt.name == "augmentation"
    assert receipt.state_sha256 == hashlib.sha256(initial_raw).hexdigest()
    generator.random()
    advanced_raw = json.dumps(
        generator.bit_generator.state,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    assert hashlib.sha256(advanced_raw).hexdigest() != receipt.state_sha256


def _cuda_backend(*models: str) -> CUDABackendContext:
    """Build observed CUDA evidence for named backend-rule tests."""
    return CUDABackendContext(
        gpu_devices=tuple(
            CUDADeviceContext(
                ordinal=ordinal,
                model=model,
                compute_capability_major=8,
                compute_capability_minor=9,
                memory_bytes=24_000_000_000,
            )
            for ordinal, model in enumerate(models)
        ),
        nvidia_driver_version="560.35",
        pytorch_cuda_version="12.6",
        cudnn_version="9.5",
    )


def test_startup_backend_accepts_matching_cpu_and_cuda_evidence() -> None:
    """Accept the backend kind, device count, and model fixed by each request."""
    validate_execution_backend(CPUComputeSpec(), CPUBackendContext())
    validate_execution_backend(
        CUDAComputeSpec(model="NVIDIA L4", count=1),
        _cuda_backend("NVIDIA L4"),
    )


@pytest.mark.parametrize(
    ("compute", "backend", "message"),
    (
        (
            CPUComputeSpec(),
            _cuda_backend("NVIDIA L4"),
            "another backend kind",
        ),
        (
            CUDAComputeSpec(model="NVIDIA L4", count=1),
            _cuda_backend("NVIDIA L4", "NVIDIA L4"),
            "another CUDA device count",
        ),
        (
            CUDAComputeSpec(model="NVIDIA L4", count=1),
            _cuda_backend("NVIDIA H100"),
            "another CUDA model",
        ),
    ),
    ids=("kind", "count", "model"),
)
def test_startup_backend_rejects_changed_observed_evidence(
    compute: CPUComputeSpec | CUDAComputeSpec,
    backend: CPUBackendContext | CUDABackendContext,
    message: str,
) -> None:
    """Reject each observed backend fact that differs from the frozen request."""
    with pytest.raises(ValueError, match=message):
        validate_execution_backend(compute, backend)


def test_named_jax_startup_receipts_and_verification(tmp_path: Path) -> None:
    """Bind observed JAX key states and reject severed plan relationships."""
    controls = _controls().model_copy(
        update={"jax_keys": {"training": "threefry2x32", "evaluation": "rbg"}}
    )
    environment = runtime.child_process_environment(7, controls, CPUComputeSpec())
    program = """
import hashlib
from viper._numerical_runtime import numerical_execution
from viper.randomness import capture_jax_key
from viper.runtime import (
    ReproducibilitySpec, apply_reproducibility, observe_process_startup,
)
import sys
controls = ReproducibilitySpec.model_validate_json(sys.argv[1])
initialization = apply_reproducibility(7, controls)
startup = observe_process_startup(initialization, controls, "cpu")
with numerical_execution(
    startup, numpy_generators=initialization.numpy_generators
) as guard:
    for item in startup.generators:
        if item.family == "jax_key":
            state = capture_jax_key(initialization.jax_keys[item.name])
            assert state.implementation == item.jax_implementation
            digest = hashlib.sha256(state.model_dump_json().encode()).hexdigest()
            assert digest == item.state_sha256
startup = guard.receipt()
print(startup.model_dump_json())
"""
    completed = _subprocess.run(
        (sys.executable, "-c", program, controls.model_dump_json()),
        cwd=tmp_path,
        env=environment,
        check=True,
        capture_output=True,
        text=True,
    )
    receipt = runtime.ProcessStartupReceipt.model_validate_json(completed.stdout)
    verify_process_startup(
        "train",
        7,
        controls,
        CPUComputeSpec(),
        receipt,
        python_env=runtime.observe_python_env(),
    )
    selected = next(item for item in receipt.generators if item.family == "jax_key")
    for changed, message in (
        (
            tuple(item for item in receipt.generators if item != selected),
            "generator receipt multiplicities differ",
        ),
        (receipt.generators + (selected,), "generator receipt multiplicities differ"),
        (
            tuple(
                item.model_copy(update={"jax_implementation": "unsafe_rbg"})
                if item == selected
                else item
                for item in receipt.generators
            ),
            "JAX key receipts differ",
        ),
    ):
        with pytest.raises(VerificationError, match=message):
            verify_process_startup(
                "train",
                7,
                controls,
                CPUComputeSpec(),
                receipt.model_copy(update={"generators": changed}),
                python_env=runtime.observe_python_env(),
            )


def test_unconfigured_jax_keys_do_not_load_optional_dependency() -> None:
    """Keep ordinary startup and its serialized controls independent of JAX."""
    controls = _controls()
    assert "jax_keys" not in controls.model_dump(mode="json")
    program = """
import sys
from viper.runtime import resolve_execution_policy, apply_reproducibility
assert "jax" not in sys.modules
_, controls = resolve_execution_policy()
initialization = apply_reproducibility(7, controls)
assert not initialization.jax_keys
assert "jax" not in sys.modules
"""
    completed = _subprocess.run(
        (sys.executable, "-c", program),
        env=runtime.child_process_environment(7, controls, CPUComputeSpec()),
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr


def test_independent_jax_compiled_replay_and_resume(tmp_path: Path) -> None:
    """Exercise the JAX-only runtime contract even with Torch installed in CI."""
    acceptance(tmp_path, "cpu", require_no_torch=False)


@pytest.mark.parametrize(
    ("declared", "actual", "accepted"),
    (
        ("2.15.0", "2.15.0+cu132", True),
        ("2.15.0+cu132", "2.15.0+cu132", True),
        ("2.15.0+cpu", "2.15.0+cu132", False),
        ("2.15.0", "2.6.0", False),
    ),
)
def test_observed_torch_version_matches_the_frozen_distribution(
    declared: str, actual: str, accepted: bool
) -> None:
    """Bind version-gated evidence to its package while preserving PyPI suffixes."""
    python_env = runtime.observe_python_env()
    python_env = python_env.model_copy(
        update={
            "distributions": tuple(
                item.model_copy(update={"version": declared})
                if item.name == "torch"
                else item
                for item in python_env.distributions
            )
        }
    )
    environment = runtime.LocalEnvSpec(
        lockfile=GitFileRef(
            repository="https://github.com/example/source",
            commit="a" * 40,
            path="uv.lock",
        ),
        python_env=python_env,
    )
    context = runtime.observe_local_execution(CPUComputeSpec())
    context = context.model_copy(
        update={
            "numerical_runtime": context.numerical_runtime.model_copy(
                update={"pytorch_version": actual}
            )
        }
    )
    if accepted:
        runtime.validate_execution_environment(environment, context)
    else:
        with pytest.raises(ValueError, match="observed PyTorch version differs"):
            runtime.validate_execution_environment(environment, context)
