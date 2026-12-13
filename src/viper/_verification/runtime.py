"""Compare worker control readings with the saved run settings."""

import re
from collections import Counter
from typing import get_args

from .._schema import RNGSeed
from ..evidence import VerificationError
from ..ids import StageId
from ..runtime import (
    CUDA_NUMERICAL_OVERRIDES,
    ComputeSpec,
    JaxReproducibilitySpec,
    JaxRuntimeControlsReceipt,
    NumPyReproducibilitySpec,
    NumPyRuntimeControlsReceipt,
    ObservedRuntimeControls,
    ProcessStartupReceipt,
    PythonEnvSpec,
    ReproducibilitySpec,
    RuntimeControlsReceipt,
    RuntimeSpec,
    TorchNumericalSetting,
    process_environment,
    resolve_torch_precision,
)


def verify_runtime_controls(
    observed: ObservedRuntimeControls,
    reproducibility: RuntimeSpec,
    backend: str,
    *,
    python_env: PythonEnvSpec | None = None,
) -> None:
    """Compare independent worker readings with the selected framework's controls."""
    if isinstance(reproducibility, NumPyReproducibilitySpec):
        if backend != "cpu" or not isinstance(observed, NumPyRuntimeControlsReceipt):
            raise ValueError("startup.framework: expected CPU NumPy runtime evidence")
        return
    if isinstance(reproducibility, JaxReproducibilitySpec):
        if not isinstance(observed, JaxRuntimeControlsReceipt):
            raise ValueError("startup.framework: expected JAX runtime evidence")
        expected_jax = {
            "framework": "jax",
            "backend": backend,
            "matmul_precision": reproducibility.matmul_precision,
            "enable_x64": reproducibility.enable_x64,
            "threefry_partitionable": reproducibility.threefry_partitionable,
            "default_prng_impl": "threefry2x32",
            "random_seed_offset": 0,
            "disable_jit": False,
            "enable_compilation_cache": False,
        }
        if observed.model_dump() != expected_jax:
            raise ValueError(
                "startup.controls: JAX configuration differs from the plan"
            )
        return
    if not isinstance(observed, RuntimeControlsReceipt):
        raise ValueError("startup.framework: expected PyTorch runtime evidence")
    expected = {
        "backend": backend,
        **reproducibility.determinism.model_dump(),
        **reproducibility.precision.model_dump(),
        **reproducibility.parallelism.model_dump(),
    }
    overrides = reproducibility.precision.overrides
    modern_precision = any(name.endswith("fp32_precision") for name in overrides)
    for field, value in observed.model_dump().items():
        if field == "numerical_settings":
            continue
        # cuDNN settings affect CUDA workers; CPU readings remain informational.
        if backend != "cuda" and field.startswith("cudnn_"):
            continue
        if modern_precision and field in {
            "float32_matmul_precision",
            "cudnn_allow_tf32",
        }:
            continue
        if value != expected[field]:
            raise ValueError(f"startup.controls: {field} differs from the plan")
    if observed.numerical_settings is not None:
        _verify_torch_numerical_settings(observed, reproducibility, backend, python_env)
    elif overrides:
        raise ValueError(
            "startup.controls: explicit overrides require numerical settings"
        )


def _verify_torch_numerical_settings(
    observed: RuntimeControlsReceipt,
    reproducibility: ReproducibilitySpec,
    backend: str,
    python_env: PythonEnvSpec | None,
) -> None:
    """Validate complete supplementary evidence and every explicit precision choice."""
    settings = observed.numerical_settings
    if settings is None or set(settings) != set(get_args(TorchNumericalSetting)):
        raise ValueError("execution.controls: numerical settings fields are incomplete")
    precision_names = {name for name in settings if name.endswith("fp32_precision")}
    string_values = {
        "cuda_linalg_library": {"default", "cusolver", "magma"},
        "cuda_blas_library": {"default", "cublas", "cublaslt", "ck"},
        "opt_einsum_strategy": {"auto", "greedy", "optimal"},
        "quantized_engine": {"none", "fbgemm", "qnnpack", "onednn", "x86"},
        "default_dtype": {"float16", "bfloat16", "float32", "float64"},
        "default_device": {"cpu", "cpu:0", "cuda:0"},
        "cpu_autocast_dtype": {"float16", "bfloat16"},
        "cuda_autocast_dtype": {"float16", "bfloat16"},
        "cublas_workspace_config": {":16:8", ":4096:8", "unset"},
    }
    for name in precision_names:
        choices = {"none", "ieee", "tf32"}
        if name == "cuda_matmul_fp32_precision":
            choices.add("bfx9")
        elif name == "fp32_precision" or name.startswith("mkldnn_"):
            choices.add("bf16")
        string_values[name] = choices
    integers = {
        "cudnn_benchmark_limit",
        "cublas_workspace_size",
        "cublaslt_workspace_size",
        "cpu_seed",
        "cuda_seed",
    }
    cuda_only = {
        "cublas_workspace_size",
        "cublaslt_workspace_size",
        "cublas_workspace_config",
        "cuda_seed",
    }
    # 1. These APIs postdate Torch 2.6; every stable API requires a real reading.
    optional = precision_names | {
        "cuda_matmul_allow_fp16_accumulation",
        "cuda_matmul_allow_fp16_reduced_precision_reduction_split_k",
        "cuda_matmul_allow_bf16_reduced_precision_reduction_split_k",
        "cublas_workspace_size",
        "cublaslt_workspace_size",
    }
    # 2. Frozen distribution versions require APIs present in their public release.
    versions = (
        {item.name: item.version for item in python_env.distributions}
        if python_env is not None
        else None
    )
    if versions is not None:
        match = re.match(r"^(\d+)\.(\d+)(?:\.|$)", versions.get("torch", ""))
        if match is None:
            raise ValueError("execution.controls: recorded Torch version is required")
        release = (int(match[1]), int(match[2]))
        if release >= (2, 9):
            optional.difference_update(
                precision_names | {"cuda_matmul_allow_fp16_accumulation"}
            )
        if release >= (2, 15):
            optional.difference_update(
                {
                    "cuda_matmul_allow_fp16_reduced_precision_reduction_split_k",
                    "cuda_matmul_allow_bf16_reduced_precision_reduction_split_k",
                    "cublas_workspace_size",
                    "cublaslt_workspace_size",
                }
            )
    # 3. CPU-only Torch builds expose an absent cuDNN benchmark limit.
    if backend == "cpu":
        optional.add("cudnn_benchmark_limit")
    if settings["opt_einsum_enabled"] is False and (
        versions is None or "opt-einsum" not in versions
    ):
        optional.add("opt_einsum_strategy")
    if (
        versions is not None
        and "opt-einsum" not in versions
        and (
            settings["opt_einsum_enabled"] is not False
            or settings["opt_einsum_strategy"] != "unavailable"
        )
    ):
        raise ValueError(
            "execution.controls: opt_einsum evidence differs "
            "from installed distributions"
        )
    for name, value in settings.items():
        if backend == "cpu" and name in cuda_only:
            if value != "inactive":
                raise ValueError(
                    f"execution.controls: {name} requires inactive evidence"
                )
            continue
        if value == "unavailable":
            if name in optional:
                continue
            raise ValueError(f"execution.controls: {name} lacks an available reading")
        kind = str if name in string_values else int if name in integers else bool
        if type(value) is not kind:
            raise ValueError(f"execution.controls: {name} has an invalid value type")
        if isinstance(value, str) and value not in string_values[name]:
            raise ValueError(f"execution.controls: {name} has an unsupported value")
        if type(value) is int and (
            value < 0 or (name.endswith("_seed") and value >= 2**64)
        ):
            raise ValueError(f"execution.controls: {name} has an invalid numeric range")
    if backend == "cpu" and settings["default_device"] == "cuda:0":
        raise ValueError(
            "execution.controls: CPU execution requires a CPU default device"
        )
    enabled_key, dtype_key = (
        ("cpu_autocast_enabled", "cpu_autocast_dtype")
        if backend == "cpu"
        else ("cuda_autocast_enabled", "cuda_autocast_dtype")
    )
    if settings[enabled_key] != observed.autocast_enabled or (
        observed.autocast_enabled and settings[dtype_key] != observed.autocast_dtype
    ):
        raise ValueError("execution.controls: autocast readings disagree")
    if observed.autocast_enabled and settings["autocast_cache_enabled"] is not False:
        raise ValueError(
            "execution.controls: active autocast requires a disabled cache"
        )
    if backend == "cuda":
        expected_workspace = reproducibility.determinism.cublas_workspace_config
        if settings["cublas_workspace_config"] != (expected_workspace or "unset"):
            raise ValueError("startup.controls: CUBLAS workspace configuration differs")
    overrides = reproducibility.precision.overrides
    for name, value in overrides.items():
        if name in precision_names:
            if type(value) is not str or value not in string_values[name]:
                raise ValueError(f"startup.controls: override {name} is unsupported")
            continue
        if (
            value in ("unavailable", "inactive")
            or type(settings[name]) is not type(value)
            or settings[name] != value
        ):
            raise ValueError(f"startup.controls: override {name} differs from the plan")
    if precision_names.intersection(overrides):
        _verify_modern_torch_precision(settings, reproducibility)
        return
    matmul = reproducibility.precision.float32_matmul_precision
    baselines: list[tuple[tuple[TorchNumericalSetting, ...], str]] = [
        (
            ("cuda_matmul_fp32_precision", "fp32_precision"),
            "ieee" if matmul == "highest" else "tf32",
        ),
        (
            (
                "mkldnn_matmul_fp32_precision",
                "mkldnn_fp32_precision",
                "fp32_precision",
            ),
            {"highest": "ieee", "high": "tf32", "medium": "bf16"}[matmul],
        ),
    ]
    if backend == "cuda":
        for name in ("cudnn_conv_fp32_precision", "cudnn_rnn_fp32_precision"):
            baselines.append(
                (
                    (name, "cudnn_fp32_precision", "fp32_precision"),
                    "tf32" if reproducibility.precision.cudnn_allow_tf32 else "ieee",
                )
            )
    for ancestors, expected_precision in baselines:
        effective = _effective_precision(settings, *ancestors)
        if effective is not None and effective != expected_precision:
            raise ValueError(f"startup.controls: effective {ancestors[0]} differs")


def _verify_modern_torch_precision(
    settings: dict[TorchNumericalSetting, bool | int | str],
    reproducibility: ReproducibilitySpec,
) -> None:
    """Compare resolved readings with the initialized parent and child policy."""
    declared = resolve_torch_precision(reproducibility.precision)
    for name in declared:
        if settings[name] == "unavailable":
            raise ValueError(f"execution.controls: effective {name} requires a reading")
        parents: tuple[TorchNumericalSetting, ...]
        if name == "fp32_precision":
            parents = ()
        elif name == "cuda_matmul_fp32_precision" or name in {
            "cudnn_conv_fp32_precision",
            "cudnn_rnn_fp32_precision",
        }:
            # 4. cuDNN's parent selector exposes Torch's shared CUDA-wide scope.
            parents = ("cudnn_fp32_precision", "fp32_precision")
        elif name in {
            "mkldnn_matmul_fp32_precision",
            "mkldnn_conv_fp32_precision",
            "mkldnn_rnn_fp32_precision",
        }:
            parents = ("mkldnn_fp32_precision", "fp32_precision")
        else:
            parents = ("fp32_precision",)
        expected = _effective_precision(declared, name, *parents) or "none"
        if expected == "bf16" and name.startswith(("cuda_", "cudnn_")):
            # 5. Torch ignores generic BF16 precision for CUDA operations.
            expected = "none"
        if settings[name] != expected:
            raise ValueError(f"startup.controls: effective {name} differs")


def _effective_precision(
    settings: dict[TorchNumericalSetting, bool | int | str],
    *names: TorchNumericalSetting,
) -> str | None:
    """Resolve explicit precision ancestors while preserving legacy fallback."""
    for name in names:
        value = settings[name]
        if isinstance(value, str) and value not in {"none", "unavailable"}:
            return value
    return None


def verify_process_execution(
    startup: ProcessStartupReceipt,
    reproducibility: RuntimeSpec,
    backend: str,
    *,
    python_env: PythonEnvSpec,
) -> None:
    """Require completed enforcement and independently compare terminal controls."""
    if backend == "cuda" and any(
        name in startup.env for name in CUDA_NUMERICAL_OVERRIDES
    ):
        raise ValueError("execution.controls: external CUDA overrides are forbidden")
    execution = startup.execution
    if execution is None:
        raise ValueError(
            "execution.evidence: completed numerical enforcement is required"
        )
    framework = (
        "torch"
        if isinstance(reproducibility, ReproducibilitySpec)
        else reproducibility.framework
    )
    if execution.mechanism != "python-monitoring-v1":
        raise ValueError("execution.mechanism: unsupported enforcement evidence")
    if execution.framework != framework:
        raise ValueError("execution.framework: evidence differs from the plan")
    if execution.control_checks < 2:
        raise ValueError(
            "execution.evidence: entry and exit control checks are required"
        )
    verify_runtime_controls(
        execution.final_controls, reproducibility, backend, python_env=python_env
    )
    if isinstance(reproducibility, ReproducibilitySpec):
        for controls in (startup.observed_controls, execution.final_controls):
            if (
                not isinstance(controls, RuntimeControlsReceipt)
                or not controls.numerical_settings
            ):
                raise ValueError(
                    "execution.controls: structured PyTorch numerical settings "
                    "are required"
                )
        assert isinstance(execution.final_controls, RuntimeControlsReceipt)
        settings = execution.final_controls.numerical_settings
        assert settings is not None
        for family, name in (("torch_cpu", "cpu_seed"), ("torch_cuda", "cuda_seed")):
            if family == "torch_cuda" and backend != "cuda":
                continue
            seeds = tuple(
                item.seed for item in startup.generators if item.family == family
            )
            if seeds != (settings[name],):
                raise ValueError(
                    f"execution.controls: {name} differs from initialization"
                )
    if execution.final_controls != startup.observed_controls:
        raise ValueError("execution.controls: terminal readings differ from entry")


def verify_process_startup(
    stage_id: StageId,
    seed: RNGSeed,
    reproducibility: RuntimeSpec,
    compute: ComputeSpec,
    startup: ProcessStartupReceipt,
    *,
    python_env: PythonEnvSpec,
    metric: bool = False,
) -> None:
    """Verify all startup controls and generator multiplicities for one process."""
    subject = "metric worker" if metric else f"stage {stage_id!r}"
    if startup.reproducibility != reproducibility:
        raise VerificationError(f"{subject} startup controls differ from the run plan")
    try:
        verify_process_execution(
            startup, reproducibility, compute.kind, python_env=python_env
        )
    except ValueError as exc:
        raise VerificationError(str(exc)) from exc

    cuda_ordinal = None
    if compute.kind == "cuda":
        recorded_cuda = startup.env.get("CUDA_VISIBLE_DEVICES")
        if recorded_cuda is None or not recorded_cuda.isdigit():
            raise VerificationError(
                f"{subject} startup omitted its selected CUDA device"
            )
        cuda_ordinal = int(recorded_cuda)
    expected_environment = process_environment(
        seed, reproducibility, compute, cuda_ordinal=cuda_ordinal
    )
    if startup.env != expected_environment:
        raise VerificationError(f"{subject} startup env differs from the plan")

    generators = startup.generators
    if any(generator.seed != seed for generator in generators):
        raise VerificationError(f"{subject} generator receipt uses a different seed")
    configured_names = set(reproducibility.numpy_randomness.generators)
    expected_counts = Counter(
        {
            "python": 1,
            "torch_cpu": int(isinstance(reproducibility, ReproducibilitySpec)),
            "numpy_generator": len(configured_names),
            "numpy_legacy": int(reproducibility.numpy_randomness.capture_legacy_global),
            "jax_key": len(reproducibility.jax_keys),
            "torch_cuda": int(
                compute.kind == "cuda"
                and isinstance(reproducibility, ReproducibilitySpec)
            ),
        }
    )
    if Counter(generator.family for generator in generators) != expected_counts:
        raise VerificationError(
            f"{subject} generator receipt multiplicities differ from the plan"
        )
    received_names = {
        generator.name
        for generator in generators
        if generator.family == "numpy_generator"
    }
    if received_names != configured_names:
        raise VerificationError(f"{subject} named NumPy generator receipts differ")
    jax_receipts = tuple(
        generator for generator in generators if generator.family == "jax_key"
    )
    if {
        item.name: item.jax_implementation for item in jax_receipts
    } != reproducibility.jax_keys:
        raise VerificationError(f"{subject} JAX key receipts differ from the plan")
    if any(
        generator.family == "torch_cuda" and generator.device_index != 0
        for generator in generators
    ):
        raise VerificationError(
            f"{subject} CUDA startup requires one visible-device receipt"
        )
