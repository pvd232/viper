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
from typing import Annotated, Any, Literal, cast, overload

import numpy as np
from numpy.__config__ import show as numpy_config
from pydantic import Field, model_validator

from . import _jax_runtime
from ._framework import jax_module, torch_runtime
from ._ontology import ExecutionMode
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
from .references import GitFileRef, ResolvedFileRef
from .resume import DataLoaderConfiguration
from .worker import worker_python_path


class GCEProvisioningRef(ProtocolModel):
    """Select an immutable image in the indicated Compute Engine namespace."""

    kind: Literal["boot_image", "machine_image"]
    project: NonEmptyStr
    name: NonEmptyStr
    id: NonEmptyStr


class PythonDistributionObservation(ProtocolModel):
    """Locate one installed Python distribution version on disk."""

    name: NormalizedDistributionName
    version: NonEmptyStr
    root: Path


PythonEnvironmentViolation = Literal["no_distributions", "conflicting_versions"]


class PythonEnvironmentDiagnosis(ProtocolModel):
    """Describe the active interpreter and strict distribution conflicts."""

    interpreter: Path
    python_version: NonEmptyStr
    search_paths: tuple[str, ...]
    distributions: tuple[PythonDistributionObservation, ...]

    @property
    def conflicts(self) -> dict[str, tuple[PythonDistributionObservation, ...]]:
        """Group installations only where a name has several versions."""
        grouped: dict[str, list[PythonDistributionObservation]] = {}
        for item in self.distributions:
            grouped.setdefault(item.name, []).append(item)
        return {
            name: tuple(installations)
            for name, installations in grouped.items()
            if len({item.version for item in installations}) > 1
        }

    @property
    def violations(self) -> tuple[PythonEnvironmentViolation, ...]:
        """Diagnose the observed installations, including an empty search."""
        if not self.distributions:
            return ("no_distributions",)
        return ("conflicting_versions",) if self.conflicts else ()

    @property
    def healthy(self) -> bool:
        """Can these installations define an unambiguous environment?"""
        return not self.violations


class PythonEnvironmentError(RuntimeError):
    """Carry an actionable diagnosis for one rejected Python environment."""

    def __init__(self, diagnosis: PythonEnvironmentDiagnosis) -> None:
        """Format every conflict location into the exception message."""
        conflicts = "; ".join(
            f"{name}: "
            + ", ".join(f"{item.version} at {item.root}" for item in installations)
            for name, installations in diagnosis.conflicts.items()
        )
        search_paths = ", ".join(diagnosis.search_paths)
        detail = conflicts or "no installed distributions"
        super().__init__(
            "active Python environment is ambiguous: "
            f"interpreter={diagnosis.interpreter}; "
            f"sys.path=[{search_paths}]; violations=[{detail}]"
        )
        self.diagnosis = diagnosis


class CUDAComputeSpec(ProtocolModel):
    """Request a specific CUDA device model and count."""

    model: NonEmptyStr
    count: int = Field(ge=1)


ComputeSpec = Literal["cpu"] | CUDAComputeSpec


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


class TorchPrecisionSpec(ProtocolModel):
    """PyTorch numerical-precision controls that can affect output values."""

    float32_matmul_precision: Literal["highest", "high", "medium"]
    cudnn_allow_tf32: bool

    autocast_dtype: Literal["float16", "bfloat16"] | None


class ParallelismSpec(ProtocolModel):
    """Fix process, thread-pool, and DataLoader parallelism run-wide."""

    process_count: int = Field(ge=1)
    torch_intraop_threads: int = Field(ge=1)
    torch_interop_threads: int = Field(ge=1)

    dataloader: DataLoaderConfiguration


class ReproducibilitySpec(ProtocolModel):
    """Configure PyTorch determinism, precision, threads and random generators."""

    determinism: TorchDeterminismSpec
    precision: TorchPrecisionSpec
    parallelism: ParallelismSpec
    numpy_randomness: NumPyRandomnessSpec
    jax_keys: dict[HumanId, JaxPRNGImplementation] = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )
    framework: Literal["torch"] = "torch"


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


def _preset_settings(
    mode: Literal["reproducible", "relaxed"], parallelism: ParallelismSpec
) -> ReproducibilitySpec:
    """Build the PyTorch numerical preset with independent resource settings."""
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
) -> tuple[ExecutionMode, ReproducibilitySpec]: ...


@overload
def resolve_execution_policy(
    selection: NumPyReproducibilitySpec,
    *,
    parallelism: ParallelismSpec | None = None,
) -> tuple[ExecutionMode, NumPyReproducibilitySpec]: ...


@overload
def resolve_execution_policy(
    selection: JaxReproducibilitySpec,
    *,
    parallelism: ParallelismSpec | None = None,
) -> tuple[ExecutionMode, JaxReproducibilitySpec]: ...


def resolve_execution_policy(
    selection: Literal["reproducible", "relaxed"] | RuntimeSpec = "reproducible",
    *,
    parallelism: ParallelismSpec | None = None,
) -> tuple[ExecutionMode, RuntimeSpec]:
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
        return "custom", type(selection).model_validate(values)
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
    return selection, _preset_settings(selection, parallelism)


def resolve_plan_policy(
    *,
    framework: Literal["numpy", "jax", "torch"] | None = None,
    reproducibility: Literal["reproducible", "relaxed"] | None = None,
    runtime: RuntimeSpec | None = None,
    parallelism: ParallelismSpec | None = None,
) -> tuple[ExecutionMode, RuntimeSpec]:
    """Return the policy name and concrete runtime settings for a run plan.

    The defaults are PyTorch and reproducible execution. An explicit runtime
    selects the custom policy and supplies all settings, including parallelism.
    Any explicit framework must match the supplied runtime.
    """
    if framework is not None and framework not in ("numpy", "jax", "torch"):
        raise ValueError("framework must be 'numpy', 'jax' or 'torch'")
    if runtime is not None:
        if not isinstance(runtime, RuntimeSpec):
            raise ValueError("runtime must be a framework runtime specification")
        if framework is not None and framework != runtime.framework:
            raise ValueError("framework differs from runtime.framework")
        if reproducibility is not None:
            raise ValueError("runtime and reproducibility are mutually exclusive")
        if parallelism is not None:
            raise ValueError("runtime already defines parallelism")
        return resolve_execution_policy(runtime)

    mode = "reproducible" if reproducibility is None else reproducibility
    if mode not in ("reproducible", "relaxed"):
        raise ValueError(
            "reproducibility must be 'reproducible' or 'relaxed'. "
            "Use runtime= for custom settings."
        )
    if framework is None or framework == "torch":
        return resolve_execution_policy(mode, parallelism=parallelism)
    if parallelism is not None:
        raise ValueError(
            "parallelism requires framework='torch'. Set threads in runtime."
        )
    if framework == "numpy":
        if mode == "relaxed":
            raise ValueError("NumPy has no relaxed algorithm preset")
        return mode, NumPyReproducibilitySpec()
    return mode, JaxReproducibilitySpec(deterministic_algorithms=mode == "reproducible")


def validate_execution_policy(policy: ExecutionMode, settings: RuntimeSpec) -> None:
    """Validate frozen presets without observing the reader's thread defaults."""
    if policy == "custom":
        return
    _, expected = resolve_plan_policy(
        framework=settings.framework,
        reproducibility=policy,
        parallelism=settings.parallelism
        if isinstance(settings, ReproducibilitySpec)
        else None,
    )
    if settings != expected:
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
]


class PythonEnvSpec(ProtocolModel):
    """Fix the interpreter and installed distributions used by a stage."""

    python_version: NonEmptyStr
    distributions: tuple[tuple[NormalizedDistributionName, NonEmptyStr], ...] = Field(
        min_length=1
    )

    @model_validator(mode="after")
    def validate_distribution_order(self) -> PythonEnvSpec:
        """Require one canonically ordered entry for each distribution name."""
        names = tuple(name for name, _ in self.distributions)
        if names != tuple(sorted(names)):
            raise ValueError("Python distributions must be sorted by name")
        if len(set(names)) != len(names):
            raise ValueError("Python distribution names must be unique")
        return self


class GCEEnvironment[Lock: (GitFileRef, ResolvedFileRef[GitFileRef])](ProtocolModel):
    """Declare the requested Google Compute Engine env."""

    kind: Literal["gce"] = "gce"
    provisioning: GCEProvisioningRef
    machine_type: NonEmptyStr
    compute: ComputeSpec
    lockfile: Lock
    python_env: PythonEnvSpec


GCEEnvSpec = GCEEnvironment[GitFileRef]
ResolvedGCEEnv = GCEEnvironment[ResolvedFileRef[GitFileRef]]


class LocalEnvironment[Lock: (GitFileRef, ResolvedFileRef[GitFileRef])](ProtocolModel):
    """Declare a local development env fixed by one lockfile."""

    kind: Literal["local"] = "local"
    compute: ComputeSpec = "cpu"
    lockfile: Lock
    python_env: PythonEnvSpec


LocalEnvSpec = LocalEnvironment[GitFileRef]
ResolvedLocalEnv = LocalEnvironment[ResolvedFileRef[GitFileRef]]


EnvSpec = Annotated[
    GCEEnvSpec | LocalEnvSpec,
    Field(discriminator="kind"),
]

ResolvedEnv = Annotated[
    ResolvedGCEEnv | ResolvedLocalEnv,
    Field(discriminator="kind"),
]


class TorchCUDAControls(ProtocolModel):
    """Record PyTorch library preferences and TF32 overrides at invocation."""

    linalg_library: NonEmptyStr
    blas_library: NonEmptyStr
    nvidia_tf32_override: str | None
    torch_allow_tf32_cublas_override: str | None


class RuntimeControlsReceipt(ProtocolModel):
    """Record PyTorch controls read before a worker invokes user code."""

    backend: Literal["cpu", "cuda"] = Field(
        description="Device type used for autocast queries and backend-specific checks."
    )
    cuda: TorchCUDAControls | None = Field(
        default=None, exclude_if=lambda value: value is None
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
    cudnn_allow_tf32: bool = Field(
        description="Observed cuDNN TF32 permission, checked for CUDA workers."
    )
    float32_matmul_precision: Literal["highest", "high", "medium"] = Field(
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


def observe_runtime_controls(
    backend: Literal["cpu", "cuda"],
) -> RuntimeControlsReceipt:
    """Read the selected framework's observed controls."""
    return torch_runtime().observe_controls(backend)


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
    RuntimeControlsReceipt | Literal["numpy"] | JaxRuntimeControlsReceipt
)


class ProcessStartupReceipt(ProtocolModel):
    """Record the startup env, applied controls, and seeded generators."""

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


class CUDADeviceContext(ProtocolModel):
    """Record one CUDA device observed at execution."""

    ordinal: int = Field(ge=0)
    model: NonEmptyStr

    compute_capability_major: int = Field(ge=0)
    compute_capability_minor: int = Field(ge=0)

    memory_bytes: int = Field(gt=0)


class CUDABackendContext(ProtocolModel):
    """The CUDA backend and devices observed during execution."""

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


ComputeBackendContext = Literal["cpu"] | CUDABackendContext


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
    framework: Literal["torch", "numpy", "jax"] = "torch"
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


def backend_kind(value: ComputeSpec | ComputeBackendContext) -> Literal["cpu", "cuda"]:
    """Select the platform from a request or an independent reading."""
    return "cpu" if value == "cpu" else "cuda"


def validate_execution_backend(
    compute: ComputeSpec, backend: ComputeBackendContext
) -> None:
    """Match the observed backend kind, CUDA count and model to the request."""
    if backend_kind(compute) != backend_kind(backend):
        raise ValueError("startup.backend: observed another backend kind")
    if compute != "cpu" and backend != "cpu":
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
    observed = context.numerical_runtime.framework
    if reproducibility is not None and observed != reproducibility.framework:
        raise ValueError("startup.framework: observed another numerical framework")
    if observed == "numpy":
        if context.backend != "cpu":
            raise ValueError("NumPy runtime supports CPU execution only")
        versions = dict(env.python_env.distributions)
        if versions.get("numpy") != context.numerical_runtime.numpy_version:
            raise ValueError(
                "startup.framework: observed NumPy version differs from the plan"
            )
    if observed == "jax":
        versions = dict(env.python_env.distributions)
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
    if context.backend != "cpu" and (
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
        return GCEProvisioningRef(
            kind="boot_image",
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
    return GCEProvisioningRef(
        kind="machine_image", project=project, name=name, id=observed_id
    )


_NATIVE_THREAD_VARIABLES: tuple[StartupVariable, ...] = (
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
        if isinstance(reproducibility, NumPyReproducibilitySpec) and compute != "cpu":
            raise ValueError("NumPy runtime supports CPU execution only")
        threads = reproducibility.threads
        if isinstance(reproducibility, JaxReproducibilitySpec):
            values.update(_jax_runtime.process_environment(reproducibility, compute))
    else:
        threads = reproducibility.parallelism.torch_intraop_threads
        workspace = reproducibility.determinism.cublas_workspace_config
        if workspace is not None:
            values["CUBLAS_WORKSPACE_CONFIG"] = workspace
    for name in _NATIVE_THREAD_VARIABLES:
        values[name] = str(threads)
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
        select_cuda_device(compute.model, reproducibility) if compute != "cpu" else None
    )
    env = os.environ.copy()
    env.pop("CUBLAS_WORKSPACE_CONFIG", None)
    env.update(
        process_environment(
            seed,
            reproducibility,
            compute,
            cuda_ordinal=cuda_ordinal,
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


def _startup_environment(reproducibility: RuntimeSpec) -> dict[StartupVariable, str]:
    """Read the allowlisted startup variables from the active child process."""
    names: tuple[StartupVariable, ...] = (
        "CUBLAS_WORKSPACE_CONFIG",
        "CUDA_VISIBLE_DEVICES",
        "PYTHONHASHSEED",
        *_NATIVE_THREAD_VARIABLES,
    )
    if isinstance(reproducibility, JaxReproducibilitySpec):
        names += _jax_runtime.STARTUP_VARIABLES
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
    return PythonEnvironmentDiagnosis(
        interpreter=Path(os.path.abspath(sys.executable)),
        python_version=platform.python_version(),
        search_paths=tuple(sys.path),
        distributions=ordered,
    )


def observe_python_env() -> PythonEnvSpec:
    """Record one unambiguous interpreter and installed distribution set."""
    diagnosis = diagnose_python_env()
    if not diagnosis.healthy:
        raise PythonEnvironmentError(diagnosis)
    versions = {item.name: item.version for item in diagnosis.distributions}
    return PythonEnvSpec(
        python_version=diagnosis.python_version,
        distributions=tuple(sorted(versions.items())),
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
    """Record the active framework controls and seeded generators at startup."""
    controls: ObservedRuntimeControls
    if isinstance(reproducibility, JaxReproducibilitySpec):
        controls = _jax_runtime.observe_controls()
    elif isinstance(reproducibility, NumPyReproducibilitySpec):
        if backend == "cuda":
            raise ValueError("NumPy runtime supports CPU execution only")
        controls = "numpy"
    else:
        controls = torch_runtime().observe_controls(backend)
    return ProcessStartupReceipt(
        env=_startup_environment(reproducibility),
        reproducibility=reproducibility,
        generators=initialization.generators,
        observed_controls=controls,
    )


def _numpy_build_dependency(name: str) -> NativeLibraryContext:
    """Read one BLAS or LAPACK identity from NumPy's build configuration."""
    configuration = numpy_config(mode="dicts")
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
    configuration = numpy_config(mode="dicts")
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
    backend: ComputeBackendContext = "cpu"
    pytorch_version = jax_version = jaxlib_version = None
    native_thread_pools: tuple[NativeThreadPoolContext, ...] = ()
    if isinstance(reproducibility, JaxReproducibilitySpec):
        jax_version, jaxlib_version = _jax_runtime.observe_versions(compute)
        if compute != "cpu":
            backend = _jax_runtime.observe_cuda()
    elif isinstance(reproducibility, NumPyReproducibilitySpec):
        if compute != "cpu":
            raise ValueError("NumPy runtime supports CPU execution only")
    else:
        torch = torch_runtime()
        if compute != "cpu":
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
            else "torch",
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
