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
from typing import Annotated, Any, Literal, cast

import numpy as np
from pydantic import Field, model_validator

import viper._subprocess as subprocess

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


class TorchPrecisionSpec(ProtocolModel):
    """PyTorch numerical-precision controls that can affect output values."""

    float32_matmul_precision: Literal["highest", "high", "medium"]
    cudnn_allow_tf32: bool

    autocast_enabled: bool
    autocast_dtype: Literal["float16", "bfloat16"] | None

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


def resolve_execution_policy(
    selection: Literal["reproducible", "relaxed"] | ReproducibilitySpec = (
        "reproducible"
    ),
    *,
    parallelism: ParallelismSpec | None = None,
) -> tuple[ExecutionPolicyRef, ReproducibilitySpec]:
    """Return policy identity and validated settings for later runtime application.

    Explicit settings select custom, even when their values equal a preset.
    Revalidate and copy those settings so caller-owned mappings remain separate.
    Presets accept parallelism independently of numerical controls. Relaxed
    defaults retain the authoring process's configured Torch thread counts;
    callers supply DataLoader worker settings for their workload.
    """
    if isinstance(selection, ReproducibilitySpec):
        if parallelism is not None:
            raise ValueError("custom settings already include parallelism")
        settings = ReproducibilitySpec.model_validate(selection.model_dump())
        return ExecutionPolicyRef(mode="custom"), settings
    if selection not in {"reproducible", "relaxed"}:
        raise ValueError("execution policy must be reproducible, relaxed, or a spec")

    deterministic = selection == "reproducible"
    if parallelism is None:
        intraop = interop = 1
        if not deterministic:
            import torch  # noqa: PLC0415

            intraop = torch.get_num_threads()
            interop = torch.get_num_interop_threads()
        parallelism = ParallelismSpec(
            process_count=1,
            torch_intraop_threads=intraop,
            torch_interop_threads=interop,
            dataloader=DataLoaderConfiguration(workers=0),
        )
    parallelism = ParallelismSpec.model_validate(parallelism.model_dump())
    return ExecutionPolicyRef(mode=selection), _preset_settings(selection, parallelism)


def validate_execution_policy(
    policy: ExecutionPolicyRef, settings: ReproducibilitySpec
) -> None:
    """Reject a preset label whose saved numerical settings differ from that preset."""
    if policy.mode == "custom":
        return
    expected = _preset_settings(policy.mode, settings.parallelism)
    if settings.model_dump(exclude={"parallelism"}) != expected.model_dump(
        exclude={"parallelism"}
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
]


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
    """Read controls inside the autocast context used for the invocation."""
    import torch  # noqa: PLC0415

    enabled = torch.is_autocast_enabled(backend)
    dtype: Literal["float16", "bfloat16"] | None = None
    if enabled:
        active_dtype = torch.get_autocast_dtype(backend)
        if active_dtype == torch.float16:
            dtype = "float16"
        elif active_dtype == torch.bfloat16:
            dtype = "bfloat16"
        else:
            raise ValueError("startup.controls: unsupported autocast dtype")
    precision = torch.get_float32_matmul_precision()
    if precision not in ("highest", "high", "medium"):
        raise ValueError("startup.controls: unsupported matmul precision")
    return RuntimeControlsReceipt(
        backend=backend,
        deterministic_algorithms=torch.are_deterministic_algorithms_enabled(),
        deterministic_warn_only=torch.is_deterministic_algorithms_warn_only_enabled(),
        cudnn_deterministic=torch.backends.cudnn.deterministic,
        cudnn_benchmark=torch.backends.cudnn.benchmark,
        cudnn_allow_tf32=torch.backends.cudnn.allow_tf32,
        float32_matmul_precision=precision,
        torch_intraop_threads=torch.get_num_threads(),
        torch_interop_threads=torch.get_num_interop_threads(),
        autocast_enabled=enabled,
        autocast_dtype=dtype,
    )


class ProcessStartupReceipt(ProtocolModel):
    """Record the startup env, applied controls, and seeded generators."""

    env: dict[StartupVariable, str] = Field(
        description="Allowlisted process environment read before the user call."
    )
    observed_controls: RuntimeControlsReceipt = Field(
        description="PyTorch settings read inside the context used for the user call."
    )
    reproducibility: ReproducibilitySpec = Field(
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
    pytorch_cuda_version: NonEmptyStr
    cudnn_version: NonEmptyStr

    @model_validator(mode="after")
    def validate_unique_device_ordinals(self) -> CUDABackendContext:
        """Require one record per CUDA device ordinal."""
        ordinals = tuple(device.ordinal for device in self.gpu_devices)
        if len(set(ordinals)) != len(ordinals):
            raise ValueError("CUDA device ordinals must be unique")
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
    pytorch_version: NonEmptyStr
    numpy_version: NonEmptyStr

    blas: NativeLibraryContext
    lapack: NativeLibraryContext
    native_thread_pools: tuple[NativeThreadPoolContext, ...]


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
    env: EnvSpec | ResolvedEnv, context: ExecutionContext
) -> None:
    """Match observed host and backend facts to a requested or resolved env."""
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


def process_environment(
    seed: RNGSeed,
    reproducibility: ReproducibilitySpec,
    compute: ComputeSpec,
    *,
    cuda_ordinal: int | None = None,
) -> dict[StartupVariable, str]:
    """Return environment variables that must exist when Python starts."""
    values: dict[StartupVariable, str] = {
        "PYTHONHASHSEED": str(seed),
        "OMP_NUM_THREADS": str(reproducibility.parallelism.torch_intraop_threads),
        "MKL_NUM_THREADS": str(reproducibility.parallelism.torch_intraop_threads),
    }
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
    reproducibility: ReproducibilitySpec,
    compute: ComputeSpec,
) -> dict[str, str]:
    """Prepare fresh startup controls and package precedence for a scientific child."""
    cuda_ordinal = select_cuda_device(compute.model) if compute.kind == "cuda" else None
    env = os.environ.copy()
    env.pop("CUBLAS_WORKSPACE_CONFIG", None)
    env.update(
        {
            str(key): value
            for key, value in process_environment(
                seed, reproducibility, compute, cuda_ordinal=cuda_ordinal
            ).items()
        }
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


def _startup_environment() -> dict[StartupVariable, str]:
    """Read the allowlisted startup variables from the active child process."""
    names: tuple[StartupVariable, ...] = (
        "CUBLAS_WORKSPACE_CONFIG",
        "CUDA_VISIBLE_DEVICES",
        "MKL_NUM_THREADS",
        "OMP_NUM_THREADS",
        "PYTHONHASHSEED",
    )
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
    reproducibility: ReproducibilitySpec,
) -> RuntimeInitialization:
    """Apply run controls and return the exact initialized generator objects."""
    import torch  # noqa: PLC0415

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

    torch.manual_seed(seed)
    receipts.append(
        GeneratorInitializationReceipt(
            family="torch_cpu",
            seed=seed,
            state_sha256=_sha256(torch.get_rng_state().numpy().tobytes()),
        )
    )
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)
        receipts.extend(
            GeneratorInitializationReceipt(
                family="torch_cuda",
                seed=seed,
                device_index=index,
                state_sha256=_sha256(state.cpu().numpy().tobytes()),
            )
            for index, state in enumerate(torch.cuda.get_rng_state_all())
        )

    determinism = reproducibility.determinism
    torch.use_deterministic_algorithms(
        determinism.deterministic_algorithms,
        warn_only=determinism.deterministic_warn_only,
    )
    torch.backends.cudnn.deterministic = determinism.cudnn_deterministic
    torch.backends.cudnn.benchmark = determinism.cudnn_benchmark

    precision = reproducibility.precision
    torch.set_float32_matmul_precision(precision.float32_matmul_precision)
    torch.backends.cudnn.allow_tf32 = precision.cudnn_allow_tf32

    parallelism = reproducibility.parallelism
    torch.set_num_threads(parallelism.torch_intraop_threads)
    torch.set_num_interop_threads(parallelism.torch_interop_threads)
    return RuntimeInitialization(
        numpy_generators=named_generators, jax_keys=jax_keys, generators=tuple(receipts)
    )


def observe_process_startup(
    initialization: RuntimeInitialization,
    reproducibility: ReproducibilitySpec,
    backend: Literal["cpu", "cuda"],
) -> ProcessStartupReceipt:
    """Construct startup evidence inside the context used to invoke user code ."""
    return ProcessStartupReceipt(
        env=_startup_environment(),
        reproducibility=reproducibility,
        generators=initialization.generators,
        observed_controls=observe_runtime_controls(backend),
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


def _nvidia_driver_version() -> str:
    """Read the NVIDIA driver version visible to the active child."""
    try:
        output = subprocess.run(
            (
                "nvidia-smi",
                "--query-gpu=driver_version",
                "--format=csv,noheader",
            ),
            check=True,
            capture_output=True,
            text=True,
        ).stdout
    except (FileNotFoundError, subprocess.CalledProcessError) as exc:
        raise RuntimeError("CUDA backend driver identity is unavailable") from exc
    version = output.splitlines()[0].strip() if output.splitlines() else ""
    if not version:
        raise RuntimeError("CUDA backend driver identity is empty")
    return version


def _cuda_backend() -> CUDABackendContext:
    """Observe the single CUDA device exposed to the active child."""
    import torch  # noqa: PLC0415

    if not torch.cuda.is_available() or torch.cuda.device_count() != 1:
        raise RuntimeError("the CUDA child must expose exactly one device")
    properties = torch.cuda.get_device_properties(0)
    cudnn_version = torch.backends.cudnn.version()
    return CUDABackendContext(
        gpu_devices=(
            CUDADeviceContext(
                ordinal=0,
                model=properties.name,
                compute_capability_major=properties.major,
                compute_capability_minor=properties.minor,
                memory_bytes=properties.total_memory,
            ),
        ),
        nvidia_driver_version=_nvidia_driver_version(),
        pytorch_cuda_version=torch.version.cuda or "unreported",
        cudnn_version=str(cudnn_version or "unreported"),
    )


def select_cuda_device(model: str) -> int:
    """Return the first host CUDA ordinal whose model matches the request."""
    import torch  # noqa: PLC0415

    if not torch.cuda.is_available():
        raise RuntimeError("requested CUDA is unavailable")
    for ordinal in range(torch.cuda.device_count()):
        if torch.cuda.get_device_properties(ordinal).name == model:
            return ordinal
    raise RuntimeError(f"requested CUDA device model is unavailable: {model}")


def _observe_execution(host: HostContext, compute: ComputeSpec) -> ExecutionContext:
    """Capture CPU, backend, and numerical runtime facts for one observed host."""
    import torch  # noqa: PLC0415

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
        backend=(
            _cuda_backend()
            if isinstance(compute, CUDAComputeSpec)
            else CPUBackendContext()
        ),
        numerical_runtime=NumericalRuntimeContext(
            python_version=platform.python_version(),
            pytorch_version=torch.__version__,
            numpy_version=np.__version__,
            blas=_numpy_build_dependency("blas"),
            lapack=_numpy_build_dependency("lapack"),
            native_thread_pools=(
                NativeThreadPoolContext(
                    implementation="pytorch_intraop",
                    version=torch.__version__,
                    threads=torch.get_num_threads(),
                ),
                NativeThreadPoolContext(
                    implementation="pytorch_interop",
                    version=torch.__version__,
                    threads=torch.get_num_interop_threads(),
                ),
            ),
        ),
    )


def observe_local_execution(compute: ComputeSpec) -> ExecutionContext:
    """Capture local host, CPU, backend, and numerical runtime facts."""
    architecture = platform.machine() or "unreported"
    return _observe_execution(
        LocalHostContext(
            operating_system=platform.system() or "unreported",
            release=platform.release() or "unreported",
            architecture=architecture,
        ),
        compute,
    )


def observe_gce_execution(
    compute: ComputeSpec,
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
    )


def observe_execution(env: EnvSpec) -> ExecutionContext:
    """Observe the host and backend selected by one effective env."""
    if isinstance(env, GCEEnvSpec):
        return observe_gce_execution(env.compute)
    return observe_local_execution(env.compute)


def autocast_context(
    reproducibility: ReproducibilitySpec,
    *,
    backend: Literal["cpu", "cuda"] | None = None,
) -> Any:
    """Apply worker precision with the autocast weight cache disabled."""
    precision = reproducibility.precision
    if not precision.autocast_enabled:
        # A disabled outer autocast still extends the lifetime of nested caches.
        return nullcontext()
    import torch  # noqa: PLC0415

    device_type = backend or ("cuda" if torch.cuda.is_available() else "cpu")
    dtype = torch.float16 if precision.autocast_dtype == "float16" else torch.bfloat16
    return torch.autocast(device_type=device_type, dtype=dtype, cache_enabled=False)
