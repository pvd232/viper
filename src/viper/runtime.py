"""Apply run-wide reproducibility controls and observe the active Python runtime."""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import pickle
import platform
import random
import re
import sys
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal, cast, get_args, overload

import numpy as np
from pydantic import Field, model_validator

from . import _jax_runtime
from ._framework import jax_module, torch_runtime
from ._schema import (
    SHA256,
    NonEmptyStr,
    NormalizedDistributionName,
    ProtocolModel,
    RNGSeed,
)
from .ids import HumanId
from .randomness import (
    JaxKey,
    JaxPRNGImplementation,
    capture_jax_key,
    initialize_jax_keys,
)
from .references import GitFileRef, ResolvedGitFileRef
from .resume import DataLoaderConfiguration
from .worker import worker_python_path


class GCEBootImageRef(ProtocolModel):
    """Select one immutable Google Compute Engine boot image."""

    kind: Literal["boot_image"] = "boot_image"
    project: NonEmptyStr
    name: NonEmptyStr
    id: NonEmptyStr


class GCEMachineImageRef(ProtocolModel):
    """Select one immutable Google Compute Engine machine image."""

    kind: Literal["machine_image"] = "machine_image"
    project: NonEmptyStr
    name: NonEmptyStr
    id: NonEmptyStr


GCEProvisioningRef = Annotated[
    GCEBootImageRef | GCEMachineImageRef,
    Field(discriminator="kind"),
]


class PythonDistributionSpec(ProtocolModel):
    """Fix one normalized installed Python distribution and version."""

    name: NormalizedDistributionName
    version: NonEmptyStr


class PythonDistributionObservation(ProtocolModel):
    """Locate one installed Python distribution version on disk."""

    name: NormalizedDistributionName
    version: NonEmptyStr
    root: Path


class PythonDistributionConflict(ProtocolModel):
    """Record every installation for one name with conflicting versions."""

    name: NormalizedDistributionName
    installations: tuple[PythonDistributionObservation, ...] = Field(min_length=2)


PythonEnvironmentViolation = Literal["no_distributions", "conflicting_versions"]


class PythonEnvironmentDiagnosis(ProtocolModel):
    """Describe the active interpreter and strict distribution conflicts."""

    interpreter: Path
    python_version: NonEmptyStr
    search_paths: tuple[str, ...]
    distributions: tuple[PythonDistributionObservation, ...]
    conflicts: tuple[PythonDistributionConflict, ...]
    violations: tuple[PythonEnvironmentViolation, ...]
    healthy: bool

    @model_validator(mode="after")
    def validate_health(self) -> PythonEnvironmentDiagnosis:
        """Bind health and violation kinds to the observed distribution set."""
        expected: list[PythonEnvironmentViolation] = []
        if not self.distributions:
            expected.append("no_distributions")
        if self.conflicts:
            expected.append("conflicting_versions")
        if self.violations != tuple(expected):
            raise ValueError("violations do not match the observed distribution set")
        if self.healthy != (not self.violations):
            raise ValueError("healthy must be true exactly when violations are absent")
        return self


class PythonEnvironmentError(RuntimeError):
    """Carry an actionable diagnosis for one rejected Python environment."""

    def __init__(self, diagnosis: PythonEnvironmentDiagnosis) -> None:
        """Format every conflict location into the exception message."""
        conflicts = "; ".join(
            f"{conflict.name}: "
            + ", ".join(
                f"{item.version} at {item.root}" for item in conflict.installations
            )
            for conflict in diagnosis.conflicts
        )
        search_paths = ", ".join(diagnosis.search_paths)
        detail = conflicts or "no installed distributions"
        super().__init__(
            "active Python environment is ambiguous: "
            f"interpreter={diagnosis.interpreter}; "
            f"sys.path=[{search_paths}]; violations=[{detail}]"
        )
        self.diagnosis = diagnosis


class CPUComputeSpec(ProtocolModel):
    """Request CPU execution for a stage."""

    kind: Literal["cpu"] = "cpu"


class CUDAComputeSpec(ProtocolModel):
    """Request a specific CUDA device model and count."""

    kind: Literal["cuda"] = "cuda"
    model: NonEmptyStr
    count: int = Field(ge=1)


ComputeSpec = Annotated[
    CPUComputeSpec | CUDAComputeSpec,
    Field(discriminator="kind"),
]


class NumPyRandomnessSpec(ProtocolModel):
    """Named NumPy generators and legacy-global capture applied run-wide."""

    generators: dict[HumanId, Literal["PCG64"]] = Field(default_factory=dict)
    capture_legacy_global: bool = False


class TorchDeterminismSpec(ProtocolModel):
    """PyTorch, cuDNN, and cuBLAS determinism controls."""

    deterministic_algorithms: bool
    deterministic_warn_only: bool
    cudnn_deterministic: bool
    cudnn_benchmark: bool
    cublas_workspace_config: Literal[":16:8", ":4096:8"] | None


TorchNumericalSetting = Literal[
    "fp32_precision",
    "cuda_matmul_fp32_precision",
    "cudnn_fp32_precision",
    "cudnn_conv_fp32_precision",
    "cudnn_rnn_fp32_precision",
    "mkldnn_fp32_precision",
    "mkldnn_matmul_fp32_precision",
    "mkldnn_conv_fp32_precision",
    "mkldnn_rnn_fp32_precision",
    "cuda_linalg_library",
    "cuda_blas_library",
    "cuda_matmul_allow_fp16_reduced_precision_reduction",
    "cuda_matmul_allow_bf16_reduced_precision_reduction",
    "cuda_matmul_allow_fp16_accumulation",
    "cuda_matmul_allow_fp16_reduced_precision_reduction_split_k",
    "cuda_matmul_allow_bf16_reduced_precision_reduction_split_k",
    "sdp_flash",
    "sdp_math",
    "sdp_mem_efficient",
    "sdp_cudnn",
    "sdp_allow_fp16_bf16_reduction_math",
    "cudnn_enabled",
    "cudnn_benchmark_limit",
    "mkldnn_enabled",
    "mkldnn_deterministic",
    "opt_einsum_enabled",
    "opt_einsum_strategy",
    "nnpack_enabled",
    "quantized_engine",
    "fill_uninitialized_memory",
    "default_dtype",
    "default_device",
    "flush_denormal",
    "cpu_autocast_enabled",
    "cpu_autocast_dtype",
    "cuda_autocast_enabled",
    "cuda_autocast_dtype",
    "autocast_cache_enabled",
    "cublas_workspace_size",
    "cublaslt_workspace_size",
    "cublas_workspace_config",
    "cpu_seed",
    "cuda_seed",
]


class TorchPrecisionSpec(ProtocolModel):
    """PyTorch numerical-precision controls that can affect output values."""

    float32_matmul_precision: Literal["highest", "high", "medium"]
    cudnn_allow_tf32: bool

    autocast_enabled: bool
    autocast_dtype: Literal["float16", "bfloat16"] | None
    overrides: dict[TorchNumericalSetting, bool | int | str] = Field(
        default_factory=dict,
        exclude_if=lambda value: not value,
        description=(
            "Explicit supported backend and precision choices applied at startup."
        ),
    )

    @model_validator(mode="after")
    def validate_autocast(self) -> TorchPrecisionSpec:
        """Require an autocast dtype exactly when autocast is enabled."""
        if self.autocast_enabled and self.autocast_dtype is None:
            raise ValueError("autocast_dtype is required when autocast_enabled is true")

        if not self.autocast_enabled and self.autocast_dtype is not None:
            raise ValueError(
                "autocast_dtype must be null when autocast_enabled is false"
            )

        return self


def resolve_torch_precision(
    precision: TorchPrecisionSpec,
) -> dict[TorchNumericalSetting, bool | int | str]:
    """Expand modern FP32 policy into explicit parent and child settings."""
    overrides = precision.overrides
    values: dict[TorchNumericalSetting, bool | int | str] = {
        name: "none"
        for name in get_args(TorchNumericalSetting)
        if name.endswith("fp32_precision")
    }
    values["fp32_precision"] = overrides.get("fp32_precision", "ieee")
    if "fp32_precision" not in overrides:
        values["cuda_matmul_fp32_precision"] = (
            "ieee" if precision.float32_matmul_precision == "highest" else "tf32"
        )
        if "mkldnn_fp32_precision" not in overrides:
            values["mkldnn_matmul_fp32_precision"] = {
                "highest": "ieee",
                "high": "tf32",
                "medium": "bf16",
            }[precision.float32_matmul_precision]
        if "cudnn_fp32_precision" not in overrides:
            values["cudnn_fp32_precision"] = (
                "tf32" if precision.cudnn_allow_tf32 else "ieee"
            )
    values.update((name, value) for name, value in overrides.items() if name in values)
    return values


class ParallelismSpec(ProtocolModel):
    """Fix process, thread-pool, and DataLoader parallelism run-wide."""

    process_count: int = Field(ge=1)
    torch_intraop_threads: int = Field(ge=1)
    torch_interop_threads: int = Field(ge=1)

    dataloader: DataLoaderConfiguration


class ReproducibilitySpec(ProtocolModel):
    """Numerical controls applied to every stage in a run."""

    determinism: TorchDeterminismSpec
    precision: TorchPrecisionSpec
    parallelism: ParallelismSpec
    numpy_randomness: NumPyRandomnessSpec
    jax_keys: dict[HumanId, JaxPRNGImplementation] = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )
    framework: Literal["torch"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class NumPyReproducibilitySpec(ProtocolModel):
    """CPU execution with explicit Python and NumPy startup controls."""

    framework: Literal["numpy"] = "numpy"
    threads: int = Field(default=1, ge=1)
    numpy_randomness: NumPyRandomnessSpec = Field(
        default_factory=lambda: NumPyRandomnessSpec(capture_legacy_global=True)
    )
    jax_keys: dict[HumanId, JaxPRNGImplementation] = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )


class JaxReproducibilitySpec(ProtocolModel):
    """CPU or single-CUDA JAX controls, independent of PyTorch."""

    framework: Literal["jax"] = "jax"
    deterministic_algorithms: bool = True
    matmul_precision: Literal["default", "high", "highest"] = "highest"
    enable_x64: bool = False
    threefry_partitionable: bool = True
    threads: int = Field(default=1, ge=1)
    numpy_randomness: NumPyRandomnessSpec = Field(
        default_factory=lambda: NumPyRandomnessSpec(capture_legacy_global=True)
    )
    jax_keys: dict[HumanId, JaxPRNGImplementation] = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )


RuntimeSpec = ReproducibilitySpec | NumPyReproducibilitySpec | JaxReproducibilitySpec


class ExecutionPolicyRef(ProtocolModel):
    """Identify the mode and version used to select execution settings."""

    mode: Literal["reproducible", "relaxed", "custom"] = Field(
        description="Preset used to select settings, or custom for caller settings."
    )
    version: Literal[1] = Field(
        default=1,
        description="Version of the preset definitions and custom selection rules.",
    )


def _preset_settings(
    mode: Literal["reproducible", "relaxed"], parallelism: ParallelismSpec
) -> ReproducibilitySpec:
    """Build default numerical settings ."""
    deterministic = mode == "reproducible"
    return ReproducibilitySpec(
        framework="torch",
        determinism=TorchDeterminismSpec(
            deterministic_algorithms=deterministic,
            deterministic_warn_only=False,
            cudnn_deterministic=deterministic,
            cudnn_benchmark=not deterministic,
            cublas_workspace_config=":4096:8" if deterministic else None,
        ),
        precision=TorchPrecisionSpec(
            float32_matmul_precision="highest",
            cudnn_allow_tf32=False,
            autocast_enabled=False,
            autocast_dtype=None,
        ),
        parallelism=parallelism,
        numpy_randomness=NumPyRandomnessSpec(
            generators={},
            capture_legacy_global=True,
        ),
    )


@overload
def resolve_execution_policy(
    selection: Literal["reproducible", "relaxed"]
    | ReproducibilitySpec = "reproducible",
    *,
    parallelism: ParallelismSpec | None = None,
) -> tuple[ExecutionPolicyRef, ReproducibilitySpec]: ...


@overload
def resolve_execution_policy(
    selection: NumPyReproducibilitySpec,
    *,
    parallelism: ParallelismSpec | None = None,
) -> tuple[ExecutionPolicyRef, NumPyReproducibilitySpec]: ...


@overload
def resolve_execution_policy(
    selection: JaxReproducibilitySpec,
    *,
    parallelism: ParallelismSpec | None = None,
) -> tuple[ExecutionPolicyRef, JaxReproducibilitySpec]: ...


def resolve_execution_policy(
    selection: Literal["reproducible", "relaxed"] | RuntimeSpec = "reproducible",
    *,
    parallelism: ParallelismSpec | None = None,
) -> tuple[ExecutionPolicyRef, RuntimeSpec]:
    """Return policy identity and validated settings for later runtime application.

    Explicit settings select custom, even when their values equal a preset.
    Revalidate and copy those settings so caller-owned mappings remain separate.
    Presets accept parallelism independently of numerical controls. Relaxed
    defaults retain the authoring process's configured Torch thread counts;
    callers supply DataLoader worker settings for their workload.
    """
    if isinstance(
        selection,
        (ReproducibilitySpec, NumPyReproducibilitySpec, JaxReproducibilitySpec),
    ):
        if parallelism is not None:
            raise ValueError(
                "custom settings already include parallelism"
                if isinstance(selection, ReproducibilitySpec)
                else "NumPy settings already specify CPU threads"
                if isinstance(selection, NumPyReproducibilitySpec)
                else "JAX settings already specify native library threads"
            )
        values = selection.model_dump()
        if isinstance(selection, ReproducibilitySpec):
            values["framework"] = "torch"
        return ExecutionPolicyRef(mode="custom"), type(selection).model_validate(values)
    if selection not in {"reproducible", "relaxed"}:
        raise ValueError("execution policy must be reproducible, relaxed, or a spec")

    deterministic = selection == "reproducible"
    if parallelism is None:
        intraop = interop = 1
        if not deterministic:
            intraop, interop = torch_runtime().thread_counts()
        parallelism = ParallelismSpec(
            process_count=1,
            torch_intraop_threads=intraop,
            torch_interop_threads=interop,
            dataloader=DataLoaderConfiguration(workers=0),
        )
    parallelism = ParallelismSpec.model_validate(parallelism.model_dump())
    return ExecutionPolicyRef(mode=selection), _preset_settings(selection, parallelism)


def validate_execution_policy(
    policy: ExecutionPolicyRef, settings: RuntimeSpec
) -> None:
    """Reject a preset label whose saved numerical settings differ from that preset."""
    if policy.mode == "custom":
        return
    if not isinstance(settings, ReproducibilitySpec):
        raise ValueError(
            f"{settings.framework} execution requires explicit custom settings"
        )
    expected = _preset_settings(policy.mode, settings.parallelism)
    if settings.model_dump(exclude={"parallelism", "framework"}) != expected.model_dump(
        exclude={"parallelism", "framework"}
    ):
        raise ValueError("execution policy differs from saved numerical settings")


GeneratorFamily = Literal[
    "python",
    "numpy_generator",
    "numpy_legacy",
    "jax_key",
    "torch_cpu",
    "torch_cuda",
]


class GeneratorInitializationReceipt(ProtocolModel):
    """Identify one generator state immediately after seeded initialization."""

    family: GeneratorFamily
    seed: RNGSeed
    name: HumanId | None = None
    device_index: int | None = Field(default=None, ge=0)
    state_sha256: SHA256
    jax_implementation: JaxPRNGImplementation | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def validate_identity_fields(self) -> GeneratorInitializationReceipt:
        """Match optional identity fields to their generator family."""
        if (self.family in ("numpy_generator", "jax_key")) != (self.name is not None):
            raise ValueError("name is required exactly for a named generator or key")
        if (self.family == "jax_key") != (self.jax_implementation is not None):
            raise ValueError("JAX key receipts require their PRNG implementation")
        if (self.family == "torch_cuda") != (self.device_index is not None):
            raise ValueError("device_index is required exactly for a CUDA generator")
        return self


StartupVariable = Literal[
    "CUBLAS_WORKSPACE_CONFIG",
    "CUDA_VISIBLE_DEVICES",
    "MKL_NUM_THREADS",
    "OMP_NUM_THREADS",
    "PYTHONHASHSEED",
    "OPENBLAS_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS",
    "BLIS_NUM_THREADS",
    "JAX_PLATFORMS",
    "JAX_DEFAULT_MATMUL_PRECISION",
    "JAX_ENABLE_X64",
    "JAX_THREEFRY_PARTITIONABLE",
    "JAX_DEFAULT_PRNG_IMPL",
    "JAX_RANDOM_SEED_OFFSET",
    "JAX_DISABLE_JIT",
    "JAX_ENABLE_COMPILATION_CACHE",
    "XLA_FLAGS",
    "CUDA_DEVICE_ORDER",
    "NVIDIA_TF32_OVERRIDE",
    "TORCH_ALLOW_TF32_CUBLAS_OVERRIDE",
    "TORCH_CUDNN_V8_API_DISABLED",
    "CUDNN_CONV_WSCAP_DBG",
    "CUDNN_ERRATA_JSON_FILE",
    "CUBLASLT_WORKSPACE_SIZE",
]

# 1. These external CUDA choices bypass the declared framework precision controls.
CUDA_NUMERICAL_OVERRIDES: tuple[StartupVariable, ...] = (
    "NVIDIA_TF32_OVERRIDE",
    "TORCH_ALLOW_TF32_CUBLAS_OVERRIDE",
    "TORCH_CUDNN_V8_API_DISABLED",
    "CUDNN_CONV_WSCAP_DBG",
    "CUDNN_ERRATA_JSON_FILE",
    "CUBLASLT_WORKSPACE_SIZE",
)


class PythonEnvSpec(ProtocolModel):
    """Fix the interpreter and installed distributions used by a stage."""

    python_version: NonEmptyStr
    distributions: tuple[PythonDistributionSpec, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_distribution_order(self) -> PythonEnvSpec:
        """Require one canonically ordered entry for each distribution name."""
        names = tuple(distribution.name for distribution in self.distributions)
        if names != tuple(sorted(names)):
            raise ValueError("Python distributions must be sorted by name")
        if len(set(names)) != len(names):
            raise ValueError("Python distribution names must be unique")
        return self


class GCEEnvSpec(ProtocolModel):
    """Declare the requested Google Compute Engine env."""

    kind: Literal["gce"] = "gce"
    provisioning: GCEProvisioningRef
    machine_type: NonEmptyStr
    compute: ComputeSpec
    lockfile: GitFileRef
    python_env: PythonEnvSpec


class ResolvedGCEEnv(ProtocolModel):
    """Record the env realized for one stage execution."""

    kind: Literal["gce"] = "gce"
    provisioning: GCEProvisioningRef
    machine_type: NonEmptyStr
    compute: ComputeSpec
    lockfile: ResolvedGitFileRef
    python_env: PythonEnvSpec


class LocalEnvSpec(ProtocolModel):
    """Declare a local development env fixed by one lockfile."""

    kind: Literal["local"] = "local"
    compute: ComputeSpec = Field(default_factory=CPUComputeSpec)
    lockfile: GitFileRef
    python_env: PythonEnvSpec


class ResolvedLocalEnv(ProtocolModel):
    """Record the local development env used by one stage."""

    kind: Literal["local"] = "local"
    compute: ComputeSpec = Field(default_factory=CPUComputeSpec)
    lockfile: ResolvedGitFileRef
    python_env: PythonEnvSpec


EnvSpec = Annotated[
    GCEEnvSpec | LocalEnvSpec,
    Field(discriminator="kind"),
]

ResolvedEnv = Annotated[
    ResolvedGCEEnv | ResolvedLocalEnv,
    Field(discriminator="kind"),
]


class RuntimeControlsReceipt(ProtocolModel):
    """Record PyTorch controls read before a worker invokes user code."""

    backend: Literal["cpu", "cuda"] = Field(
        description="Device type used for autocast queries and backend-specific checks."
    )
    deterministic_algorithms: bool = Field(
        description="Whether PyTorch required deterministic algorithms at invocation."
    )
    deterministic_warn_only: bool = Field(
        description="Whether unsupported deterministic operations warn at invocation."
    )
    cudnn_deterministic: bool = Field(
        description="Observed cuDNN determinism setting, checked for CUDA workers."
    )
    cudnn_benchmark: bool = Field(
        description="Observed cuDNN benchmarking setting, checked for CUDA workers."
    )
    cudnn_allow_tf32: bool | None = Field(
        description="Observed cuDNN TF32 permission, checked for CUDA workers."
    )
    float32_matmul_precision: Literal["highest", "high", "medium"] | None = Field(
        description="Observed internal precision for float32 matrix multiplication."
    )
    torch_intraop_threads: int = Field(
        ge=1, description="Observed CPU thread count used within a PyTorch operation."
    )
    torch_interop_threads: int = Field(
        ge=1, description="Observed CPU thread count used across PyTorch operations."
    )
    autocast_enabled: bool = Field(
        description="Whether autocast was enabled in the user call context."
    )
    autocast_dtype: Literal["float16", "bfloat16"] | None = Field(
        description="Autocast dtype at invocation; None when autocast was disabled."
    )

    numerical_settings: dict[TorchNumericalSetting, bool | int | str] | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description=(
            "Independent mutable numerical settings and explicit API availability."
        ),
    )


def observe_runtime_controls(
    backend: Literal["cpu", "cuda"],
) -> RuntimeControlsReceipt:
    """Read the selected framework's observed controls."""
    return torch_runtime().observe_controls(backend)


class NumPyRuntimeControlsReceipt(ProtocolModel):
    """Identify CPU NumPy execution without claiming Torch or unsupported controls."""

    framework: Literal["numpy"] = "numpy"
    backend: Literal["cpu"] = "cpu"


class JaxRuntimeControlsReceipt(ProtocolModel):
    """Read JAX's active configuration and selected platform."""

    framework: Literal["jax"] = "jax"
    backend: Literal["cpu", "cuda"]
    matmul_precision: Literal["default", "high", "highest"]
    enable_x64: bool
    threefry_partitionable: bool
    default_prng_impl: JaxPRNGImplementation
    random_seed_offset: int
    disable_jit: bool
    enable_compilation_cache: bool


ObservedRuntimeControls = (
    RuntimeControlsReceipt | NumPyRuntimeControlsReceipt | JaxRuntimeControlsReceipt
)


class RuntimeExecutionReceipt(ProtocolModel):
    """Record completed numerical-control enforcement around scientific work."""

    mechanism: Literal["python-monitoring-v1"]
    framework: Literal["torch", "numpy", "jax"]
    control_checks: int = Field(
        ge=2, description="Completed control validations, including entry and exit."
    )
    final_controls: ObservedRuntimeControls


class ProcessStartupReceipt(ProtocolModel):
    """Record startup controls, seeded generators, and completed enforcement."""

    env: dict[StartupVariable, str] = Field(
        description="Allowlisted process environment read before the user call."
    )
    observed_controls: ObservedRuntimeControls = Field(
        description="Framework-specific evidence read at the user call."
    )
    reproducibility: RuntimeSpec = Field(
        description="Requested run settings, retained alongside independent readings."
    )
    generators: tuple[GeneratorInitializationReceipt, ...] = Field(
        description="Seeds and initial-state identities recorded at initialization."
    )
    execution: RuntimeExecutionReceipt | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="Completed enforcement evidence required for run acceptance.",
    )


class GCEHostContext(ProtocolModel):
    """Record the Google Compute Engine host observed at execution."""

    provider: Literal["gce"] = "gce"

    project_id: NonEmptyStr
    provisioning: GCEProvisioningRef
    machine_type: NonEmptyStr
    zone: NonEmptyStr

    guest_os_name: NonEmptyStr
    guest_os_version: NonEmptyStr
    kernel_release: NonEmptyStr


class LocalHostContext(ProtocolModel):
    """Record the operating system observed by a local development worker."""

    provider: Literal["local"] = "local"
    operating_system: NonEmptyStr
    release: NonEmptyStr
    architecture: NonEmptyStr


HostContext = Annotated[
    GCEHostContext | LocalHostContext,
    Field(discriminator="provider"),
]


class CPUContext(ProtocolModel):
    """Record the CPU available to the execution.

    Instruction-set features can change numerical-library implementation
    choices.
    """

    architecture: NonEmptyStr
    model: NonEmptyStr
    instruction_features: tuple[NonEmptyStr, ...] = Field(min_length=1)


class CPUBackendContext(ProtocolModel):
    """Record CPU-only PyTorch execution."""

    kind: Literal["cpu"] = "cpu"
    device: Literal["cpu"] = "cpu"


class CUDADeviceContext(ProtocolModel):
    """Record one CUDA device observed at execution."""

    ordinal: int = Field(ge=0)
    model: NonEmptyStr

    compute_capability_major: int = Field(ge=0)
    compute_capability_minor: int = Field(ge=0)

    memory_bytes: int = Field(gt=0)


class CUDABackendContext(ProtocolModel):
    """The CUDA backend and devices observed during execution."""

    kind: Literal["cuda"] = "cuda"

    gpu_devices: tuple[CUDADeviceContext, ...] = Field(min_length=1)

    nvidia_driver_version: NonEmptyStr
    pytorch_cuda_version: NonEmptyStr | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    cudnn_version: NonEmptyStr | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    jax_platform_version: NonEmptyStr | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def validate_unique_device_ordinals(self) -> CUDABackendContext:
        """Require one record per CUDA device ordinal."""
        ordinals = tuple(device.ordinal for device in self.gpu_devices)
        if len(set(ordinals)) != len(ordinals):
            raise ValueError("CUDA device ordinals must be unique")
        torch_versions = (
            self.pytorch_cuda_version is not None and self.cudnn_version is not None
        )
        if self.jax_platform_version is None:
            if not torch_versions:
                raise ValueError(
                    "PyTorch CUDA evidence requires CUDA and cuDNN versions"
                )
        elif self.pytorch_cuda_version is not None or self.cudnn_version is not None:
            raise ValueError("JAX CUDA evidence cannot claim PyTorch versions")
        return self


ComputeBackendContext = Annotated[
    CPUBackendContext | CUDABackendContext,
    Field(discriminator="kind"),
]


class NativeLibraryContext(ProtocolModel):
    """Record one native numerical library implementation and version."""

    implementation: NonEmptyStr
    version: NonEmptyStr


class NativeThreadPoolContext(NativeLibraryContext):
    """Record one native library and its active thread count."""

    threads: int = Field(ge=1)


class NumericalRuntimeContext(ProtocolModel):
    """Record language, framework, and numerical-library versions."""

    python_version: NonEmptyStr
    pytorch_version: NonEmptyStr | None
    numpy_version: NonEmptyStr

    blas: NativeLibraryContext
    lapack: NativeLibraryContext
    native_thread_pools: tuple[NativeThreadPoolContext, ...]
    framework: Literal["torch", "numpy", "jax"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    jax_version: NonEmptyStr | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    jaxlib_version: NonEmptyStr | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def validate_framework(self) -> NumericalRuntimeContext:
        """Require real Torch evidence only for the Torch runtime."""
        if self.framework in ("numpy", "jax"):
            if self.pytorch_version is not None or any(
                pool.implementation.startswith("pytorch")
                for pool in self.native_thread_pools
            ):
                raise ValueError(
                    f"{self.framework} execution cannot claim PyTorch evidence"
                )
        elif self.pytorch_version is None:
            raise ValueError("PyTorch execution requires its observed version")
        if self.framework == "jax":
            if self.jax_version is None or self.jaxlib_version is None:
                raise ValueError("JAX execution requires JAX and jaxlib versions")
        elif self.jax_version is not None or self.jaxlib_version is not None:
            raise ValueError("JAX versions require the JAX runtime")
        return self


class ExecutionContext(ProtocolModel):
    """Facts observed from the host and running process.

    The GCE environment records the machine image and dependency lockfile
    supplied to the execution. This class records the host and runtime
    conditions under which it ran.
    """

    host: HostContext
    cpu: CPUContext
    backend: ComputeBackendContext
    numerical_runtime: NumericalRuntimeContext


def validate_execution_backend(
    compute: ComputeSpec, backend: ComputeBackendContext
) -> None:
    """Match the observed backend kind, CUDA count and model to the request."""
    if compute.kind != backend.kind:
        raise ValueError("startup.backend: observed another backend kind")
    if compute.kind == "cuda" and backend.kind == "cuda":
        if len(backend.gpu_devices) != compute.count:
            raise ValueError("startup.backend: observed another CUDA device count")
        if any(device.model != compute.model for device in backend.gpu_devices):
            raise ValueError("startup.backend: observed another CUDA model")


def validate_execution_environment(
    env: EnvSpec | ResolvedEnv,
    context: ExecutionContext,
    reproducibility: RuntimeSpec | None = None,
) -> None:
    """Match observed host, framework and backend to the frozen execution request."""
    observed = context.numerical_runtime.framework or "torch"
    if reproducibility is not None and observed != (
        reproducibility.framework or "torch"
    ):
        raise ValueError("startup.framework: observed another numerical framework")
    if observed == "torch":
        versions = {item.name: item.version for item in env.python_env.distributions}
        declared = versions.get("torch", "")
        actual = context.numerical_runtime.pytorch_version or ""
        # 1. PyPI metadata can omit the local CUDA suffix retained by Torch itself.
        if (
            not declared
            or declared.partition("+")[0] != actual.partition("+")[0]
            or ("+" in declared and declared != actual)
        ):
            raise ValueError(
                "startup.framework: observed PyTorch version differs from the plan"
            )
    if observed == "numpy":
        if context.backend.kind != "cpu":
            raise ValueError("NumPy runtime supports CPU execution only")
        versions = {item.name: item.version for item in env.python_env.distributions}
        if versions.get("numpy") != context.numerical_runtime.numpy_version:
            raise ValueError(
                "startup.framework: observed NumPy version differs from the plan"
            )
    if observed == "jax":
        versions = {item.name: item.version for item in env.python_env.distributions}
        numerical = context.numerical_runtime
        if any(
            versions.get(name) != actual
            for name, actual in (
                ("jax", numerical.jax_version),
                ("jaxlib", numerical.jaxlib_version),
                ("numpy", numerical.numpy_version),
            )
        ):
            raise ValueError(
                "startup.framework: observed JAX versions differ from the plan"
            )
    if context.backend.kind == "cuda" and (
        (context.backend.jax_platform_version is not None) != (observed == "jax")
    ):
        raise ValueError("startup.framework: CUDA evidence differs from the runtime")
    host = context.host
    if env.kind != host.provider:
        raise ValueError("env.host: observed another host kind")
    if isinstance(env, (GCEEnvSpec, ResolvedGCEEnv)):
        if not isinstance(host, GCEHostContext):
            raise ValueError("gce.host: omitted its GCE host evidence")
        for field in ("provisioning", "machine_type"):
            if getattr(env, field) != getattr(host, field):
                raise ValueError(f"gce.{field}: observed another {field}")
    validate_execution_backend(env.compute, context.backend)


_GCE_METADATA_ROOT = "http://metadata.google.internal/computeMetadata/v1"
MetadataGetter = Callable[[str], str]
ProvisioningIdGetter = Callable[[str, str, str], str]


@dataclass(frozen=True)
class RuntimeInitialization:
    """Return the live named generators and the startup evidence for one child."""

    numpy_generators: dict[str, np.random.Generator]
    jax_keys: dict[str, JaxKey]
    generators: tuple[GeneratorInitializationReceipt, ...]


def _gce_metadata(path: str) -> str:
    """Read one predefined value from the GCE metadata server."""
    request = urllib.request.Request(
        f"{_GCE_METADATA_ROOT}/{path}",
        headers={"Metadata-Flavor": "Google"},
    )
    with urllib.request.urlopen(request, timeout=5) as response:
        return response.read().decode("utf-8")


def _gce_provisioning_id(kind: str, project: str, name: str) -> str:
    """Return the server-defined ID for one GCE provisioning resource."""
    token = json.loads(_gce_metadata("instance/service-accounts/default/token"))
    access_token = cast(str, token["access_token"])
    project_value = urllib.parse.quote(project, safe="")
    resource_value = urllib.parse.quote(name, safe="")
    collection = "images" if kind == "boot_image" else "machineImages"
    request = urllib.request.Request(
        "https://compute.googleapis.com/compute/v1/projects/"
        f"{project_value}/global/{collection}/{resource_value}",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        resource = json.loads(response.read())
    return cast(str, resource["id"])


def _gce_resource_name(value: str, resource: str) -> str:
    """Extract one terminal resource name from a metadata resource path."""
    parts = value.strip("/").split("/")
    try:
        index = parts.index(resource)
        name = parts[index + 1]
    except (ValueError, IndexError) as exc:
        raise RuntimeError(f"invalid GCE {resource} metadata path: {value}") from exc
    if not name:
        raise RuntimeError(f"empty GCE {resource} metadata name")
    return name


def observe_gce_provisioning(
    metadata_get: MetadataGetter = _gce_metadata,
    provisioning_id_get: ProvisioningIdGetter = _gce_provisioning_id,
) -> GCEProvisioningRef:
    """Resolve the active VM provisioning source and server-defined ID."""
    value = metadata_get("instance/image")
    if value:
        parts = value.strip("/").split("/")
        if (
            len(parts) != 5
            or parts[0] != "projects"
            or parts[2:4] != ["global", "images"]
        ):
            raise RuntimeError(f"invalid GCE image metadata path: {value}")
        project, name = parts[1], parts[4]
        return GCEBootImageRef(
            project=project,
            name=name,
            id=provisioning_id_get("boot_image", project, name),
        )

    kind = metadata_get("instance/attributes/viper-provisioning-kind")
    if kind != "machine_image":
        raise RuntimeError("GCE provisioning metadata is absent")
    project = metadata_get("instance/attributes/viper-provisioning-project")
    name = metadata_get("instance/attributes/viper-provisioning-name")
    declared_id = metadata_get("instance/attributes/viper-provisioning-id")
    observed_id = provisioning_id_get(kind, project, name)
    if declared_id != observed_id:
        raise RuntimeError("GCE machine-image metadata ID differs from the API")
    return GCEMachineImageRef(project=project, name=name, id=observed_id)


_NUMPY_THREAD_VARIABLES: tuple[StartupVariable, ...] = (
    "OMP_NUM_THREADS",
    "MKL_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "VECLIB_MAXIMUM_THREADS",
    "BLIS_NUM_THREADS",
)


def process_environment(
    seed: RNGSeed,
    reproducibility: RuntimeSpec,
    compute: ComputeSpec,
    *,
    cuda_ordinal: int | None = None,
) -> dict[StartupVariable, str]:
    """Return environment variables that must exist when Python starts."""
    values: dict[StartupVariable, str] = {"PYTHONHASHSEED": str(seed)}
    if isinstance(reproducibility, (NumPyReproducibilitySpec, JaxReproducibilitySpec)):
        if (
            isinstance(reproducibility, NumPyReproducibilitySpec)
            and compute.kind != "cpu"
        ):
            raise ValueError("NumPy runtime supports CPU execution only")
        for name in _NUMPY_THREAD_VARIABLES:
            values[name] = str(reproducibility.threads)
        if isinstance(reproducibility, JaxReproducibilitySpec):
            values.update(_jax_runtime.process_environment(reproducibility, compute))
    else:
        threads = str(reproducibility.parallelism.torch_intraop_threads)
        values.update({"OMP_NUM_THREADS": threads, "MKL_NUM_THREADS": threads})
        workspace = reproducibility.determinism.cublas_workspace_config
        if workspace is not None:
            values["CUBLAS_WORKSPACE_CONFIG"] = workspace
    if isinstance(compute, CUDAComputeSpec):
        if compute.count != 1:
            raise ValueError("startup.distributed: CUDA count must equal one")
        if cuda_ordinal is None:
            raise ValueError("a CUDA stage requires one selected device ordinal")
        values["CUDA_VISIBLE_DEVICES"] = str(cuda_ordinal)
    else:
        values["CUDA_VISIBLE_DEVICES"] = ""
    return values


def child_process_environment(
    seed: RNGSeed,
    reproducibility: RuntimeSpec,
    compute: ComputeSpec,
) -> dict[str, str]:
    """Prepare fresh startup controls and package precedence for a scientific child."""
    cuda_ordinal = (
        select_cuda_device(compute.model, reproducibility)
        if compute.kind == "cuda"
        else None
    )
    env = os.environ.copy()
    env.pop("CUBLAS_WORKSPACE_CONFIG", None)
    if compute.kind == "cuda":
        for name in CUDA_NUMERICAL_OVERRIDES:
            env.pop(name, None)
    env.update(
        process_environment(
            seed, reproducibility, compute, cuda_ordinal=cuda_ordinal
        ).items()
    )
    env["PYTHONPATH"] = worker_python_path(env.get("PYTHONPATH"))
    return env


def _sha256(value: bytes) -> str:
    """Return the lowercase SHA-256 digest of one runtime-state encoding."""
    return hashlib.sha256(value).hexdigest()


def _numpy_state_bytes(generator: np.random.Generator) -> bytes:
    """Encode one NumPy bit-generator state in canonical JSON form."""
    return json.dumps(
        generator.bit_generator.state,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _startup_environment(
    reproducibility: RuntimeSpec, backend: Literal["cpu", "cuda"]
) -> dict[StartupVariable, str]:
    """Read the allowlisted startup variables from the active child process."""
    names: tuple[StartupVariable, ...] = (
        "CUBLAS_WORKSPACE_CONFIG",
        "CUDA_VISIBLE_DEVICES",
        "MKL_NUM_THREADS",
        "OMP_NUM_THREADS",
        "PYTHONHASHSEED",
    )
    if isinstance(reproducibility, (NumPyReproducibilitySpec, JaxReproducibilitySpec)):
        names = tuple(dict.fromkeys((*names, *_NUMPY_THREAD_VARIABLES)))
    if isinstance(reproducibility, JaxReproducibilitySpec):
        names += _jax_runtime.STARTUP_VARIABLES
    if backend == "cuda":
        names += CUDA_NUMERICAL_OVERRIDES
    return {
        name: os_value
        for name in names
        if (os_value := os.environ.get(name)) is not None
    }


def diagnose_python_env() -> PythonEnvironmentDiagnosis:
    """Report the active interpreter and any conflicting package versions."""
    installations: list[PythonDistributionObservation] = []
    for distribution in importlib.metadata.distributions():
        try:
            raw_name = distribution.metadata["Name"]
        except KeyError:
            continue
        if not raw_name:
            continue
        name = re.sub(r"[-_.]+", "-", raw_name).lower()
        installations.append(
            PythonDistributionObservation(
                name=name,
                version=distribution.version,
                root=Path(os.path.abspath(str(distribution.locate_file("")))),
            )
        )
    ordered = tuple(
        sorted(
            installations,
            key=lambda item: (item.name, item.version, item.root.as_posix()),
        )
    )
    grouped: dict[str, list[PythonDistributionObservation]] = {}
    for installation in ordered:
        grouped.setdefault(installation.name, []).append(installation)
    conflicts = tuple(
        PythonDistributionConflict(name=name, installations=tuple(grouped[name]))
        for name in sorted(grouped)
        if len({item.version for item in grouped[name]}) > 1
    )
    violations: list[PythonEnvironmentViolation] = []
    if not ordered:
        violations.append("no_distributions")
    if conflicts:
        violations.append("conflicting_versions")
    return PythonEnvironmentDiagnosis(
        interpreter=Path(os.path.abspath(sys.executable)),
        python_version=platform.python_version(),
        search_paths=tuple(sys.path),
        distributions=ordered,
        conflicts=conflicts,
        violations=tuple(violations),
        healthy=not violations,
    )


def observe_python_env() -> PythonEnvSpec:
    """Record one unambiguous interpreter and installed distribution set."""
    diagnosis = diagnose_python_env()
    if not diagnosis.healthy:
        raise PythonEnvironmentError(diagnosis)
    versions = {item.name: item.version for item in diagnosis.distributions}
    return PythonEnvSpec(
        python_version=diagnosis.python_version,
        distributions=tuple(
            PythonDistributionSpec(name=name, version=versions[name])
            for name in sorted(versions)
        ),
    )


def apply_reproducibility(
    seed: RNGSeed,
    reproducibility: RuntimeSpec,
) -> RuntimeInitialization:
    """Apply run controls and return the exact initialized generator objects."""
    torch = (
        torch_runtime() if isinstance(reproducibility, ReproducibilitySpec) else None
    )
    if isinstance(reproducibility, JaxReproducibilitySpec):
        _jax_runtime.apply_controls(reproducibility)

    jax_keys = initialize_jax_keys(seed, reproducibility.jax_keys)
    random.seed(seed)
    receipts = [
        GeneratorInitializationReceipt(
            family="python",
            seed=seed,
            state_sha256=_sha256(pickle.dumps(random.getstate(), protocol=5)),
        )
    ]

    named_generators = {
        name: np.random.Generator(np.random.PCG64(seed))
        for name in sorted(reproducibility.numpy_randomness.generators)
    }
    receipts.extend(
        GeneratorInitializationReceipt(
            family="numpy_generator",
            name=name,
            seed=seed,
            state_sha256=_sha256(_numpy_state_bytes(generator)),
        )
        for name, generator in named_generators.items()
    )
    if reproducibility.numpy_randomness.capture_legacy_global:
        np.random.seed(seed)
        receipts.append(
            GeneratorInitializationReceipt(
                family="numpy_legacy",
                seed=seed,
                state_sha256=_sha256(pickle.dumps(np.random.get_state(), protocol=5)),
            )
        )

    for name, key in jax_keys.items():
        state = capture_jax_key(key)
        receipts.append(
            GeneratorInitializationReceipt(
                family="jax_key",
                name=name,
                seed=seed,
                jax_implementation=state.implementation,
                state_sha256=_sha256(state.model_dump_json().encode("utf-8")),
            )
        )
    if torch is not None:
        receipts.extend(torch.initialize(seed, reproducibility))
    return RuntimeInitialization(
        numpy_generators=named_generators, jax_keys=jax_keys, generators=tuple(receipts)
    )


def observe_process_startup(
    initialization: RuntimeInitialization,
    reproducibility: RuntimeSpec,
    backend: Literal["cpu", "cuda"],
) -> ProcessStartupReceipt:
    """Construct startup evidence inside the context used to invoke user code ."""
    controls: ObservedRuntimeControls
    if isinstance(reproducibility, JaxReproducibilitySpec):
        controls = _jax_runtime.observe_controls()
    elif isinstance(reproducibility, NumPyReproducibilitySpec):
        if backend == "cuda":
            raise ValueError("NumPy runtime supports CPU execution only")
        controls = NumPyRuntimeControlsReceipt()
    else:
        controls = torch_runtime().observe_controls(backend)
    return ProcessStartupReceipt(
        env=_startup_environment(reproducibility, backend),
        reproducibility=reproducibility,
        generators=initialization.generators,
        observed_controls=controls,
    )


def _numpy_build_dependency(name: str) -> NativeLibraryContext:
    """Read one BLAS or LAPACK identity from NumPy's build configuration."""
    configuration = np.show_config(mode="dicts")
    assert isinstance(configuration, Mapping)
    dependencies = configuration.get("Build Dependencies", {})
    dependency: Mapping[str, Any] = {}
    if isinstance(dependencies, Mapping):
        candidate = dependencies.get(name, {})
        if isinstance(candidate, Mapping):
            dependency = candidate
    return NativeLibraryContext(
        implementation=str(dependency.get("name", "unreported")),
        version=str(dependency.get("version", "unreported")),
    )


def _instruction_features() -> tuple[str, ...]:
    """Read the enabled SIMD extensions reported by NumPy."""
    configuration = np.show_config(mode="dicts")
    assert isinstance(configuration, Mapping)
    simd = configuration.get("SIMD Extensions", {})
    features: list[str] = []
    if isinstance(simd, Mapping):
        for group in ("baseline", "found"):
            values = simd.get(group, ())
            if isinstance(values, list):
                features.extend(str(value) for value in values)
    return tuple(dict.fromkeys(features)) or ("unreported",)


def select_cuda_device(
    model: str,
    reproducibility: RuntimeSpec | None = None,
) -> int:
    """Select a CUDA device supported by the requested runtime."""
    if isinstance(reproducibility, NumPyReproducibilitySpec):
        raise ValueError("NumPy runtime supports CPU execution only")
    if isinstance(reproducibility, JaxReproducibilitySpec):
        return _jax_runtime.select_cuda_device(model)
    return torch_runtime().select_cuda_device(model)


def _observe_execution(
    host: HostContext,
    compute: ComputeSpec,
    reproducibility: RuntimeSpec | None = None,
) -> ExecutionContext:
    """Capture CPU, backend, and numerical runtime facts for one observed host."""
    backend: ComputeBackendContext = CPUBackendContext()
    pytorch_version = jax_version = jaxlib_version = None
    native_thread_pools: tuple[NativeThreadPoolContext, ...] = ()
    if isinstance(reproducibility, JaxReproducibilitySpec):
        jax_version, jaxlib_version = _jax_runtime.observe_versions(compute)
        if compute.kind == "cuda":
            backend = _jax_runtime.observe_cuda()
    elif isinstance(reproducibility, NumPyReproducibilitySpec):
        if compute.kind == "cuda":
            raise ValueError("NumPy runtime supports CPU execution only")
    else:
        torch = torch_runtime()
        if compute.kind == "cuda":
            backend = torch.observe_cuda()
        pytorch_version = torch.version
        native_thread_pools = torch.thread_pools()

    architecture = platform.machine() or "unreported"
    processor = (
        architecture
        if platform.system() == "Darwin"
        else platform.processor() or architecture
    )
    return ExecutionContext(
        host=host,
        cpu=CPUContext(
            architecture=architecture,
            model=processor,
            instruction_features=_instruction_features(),
        ),
        backend=backend,
        numerical_runtime=NumericalRuntimeContext(
            python_version=platform.python_version(),
            pytorch_version=pytorch_version,
            framework=reproducibility.framework
            if reproducibility is not None
            else None,
            numpy_version=np.__version__,
            jax_version=jax_version,
            jaxlib_version=jaxlib_version,
            blas=_numpy_build_dependency("blas"),
            lapack=_numpy_build_dependency("lapack"),
            native_thread_pools=native_thread_pools,
        ),
    )


def observe_local_execution(
    compute: ComputeSpec,
    reproducibility: RuntimeSpec | None = None,
) -> ExecutionContext:
    """Capture local host, CPU, backend, and numerical runtime facts."""
    architecture = platform.machine() or "unreported"
    return _observe_execution(
        LocalHostContext(
            operating_system=platform.system() or "unreported",
            release=platform.release() or "unreported",
            architecture=architecture,
        ),
        compute,
        reproducibility,
    )


def observe_gce_execution(
    compute: ComputeSpec,
    reproducibility: RuntimeSpec | None = None,
    *,
    metadata_get: MetadataGetter = _gce_metadata,
    provisioning_id_get: ProvisioningIdGetter = _gce_provisioning_id,
) -> ExecutionContext:
    """Capture GCE host, CPU, backend, and numerical runtime facts."""
    try:
        os_release = platform.freedesktop_os_release()
    except OSError:
        os_release = {}
    return _observe_execution(
        GCEHostContext(
            project_id=metadata_get("project/project-id"),
            provisioning=observe_gce_provisioning(
                metadata_get,
                provisioning_id_get,
            ),
            machine_type=_gce_resource_name(
                metadata_get("instance/machine-type"), "machineTypes"
            ),
            zone=_gce_resource_name(metadata_get("instance/zone"), "zones"),
            guest_os_name=os_release.get("ID", platform.system() or "unreported"),
            guest_os_version=os_release.get(
                "VERSION_ID", platform.release() or "unreported"
            ),
            kernel_release=platform.release() or "unreported",
        ),
        compute,
        reproducibility,
    )


def observe_execution(
    env: EnvSpec,
    reproducibility: RuntimeSpec | None = None,
) -> ExecutionContext:
    """Observe the host and backend selected by one effective env."""
    if isinstance(env, GCEEnvSpec):
        return observe_gce_execution(env.compute, reproducibility)
    return observe_local_execution(env.compute, reproducibility)


def autocast_context(
    reproducibility: RuntimeSpec,
    *,
    backend: Literal["cpu", "cuda"] | None = None,
) -> Any:
    """Apply worker precision with the autocast weight cache disabled."""
    if isinstance(reproducibility, ReproducibilitySpec):
        return torch_runtime().autocast(reproducibility, backend=backend)
    if isinstance(reproducibility, JaxReproducibilitySpec):
        jax_module()
    elif backend == "cuda":
        raise ValueError("NumPy runtime supports CPU execution only")
    return nullcontext()
