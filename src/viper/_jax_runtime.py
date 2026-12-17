"""JAX-specific startup controls and hardware observations."""

from __future__ import annotations

import csv
import importlib.metadata
import os
from typing import TYPE_CHECKING

from . import _subprocess as subprocess
from ._framework import jax_module

if TYPE_CHECKING:
    from .runtime import (
        ComputeSpec,
        CUDABackendContext,
        JaxReproducibilitySpec,
        JaxRuntimeControlsReceipt,
        StartupVariable,
    )


STARTUP_VARIABLES: tuple[StartupVariable, ...] = (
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
)


def process_environment(
    reproducibility: JaxReproducibilitySpec, compute: ComputeSpec
) -> dict[StartupVariable, str]:
    """Select the compiler and JAX configuration before worker import."""
    flags = [
        "--xla_cpu_enable_fast_math=false",
        "--xla_cpu_multi_thread_eigen=false",
    ]
    if compute != "cpu" and reproducibility.deterministic_algorithms:
        flags += [
            "--xla_gpu_exclude_nondeterministic_ops=true",
            "--xla_gpu_autotune_level=0",
        ]
    return {
        "JAX_PLATFORMS": "cpu" if compute == "cpu" else "cuda",
        "JAX_DEFAULT_MATMUL_PRECISION": reproducibility.matmul_precision,
        "JAX_ENABLE_X64": str(reproducibility.enable_x64).lower(),
        "JAX_THREEFRY_PARTITIONABLE": str(
            reproducibility.threefry_partitionable
        ).lower(),
        "JAX_DEFAULT_PRNG_IMPL": "threefry2x32",
        "JAX_RANDOM_SEED_OFFSET": "0",
        "JAX_DISABLE_JIT": "false",
        "JAX_ENABLE_COMPILATION_CACHE": "false",
        "XLA_FLAGS": " ".join(flags),
        "CUDA_DEVICE_ORDER": "PCI_BUS_ID",
    }


def apply_controls(reproducibility: JaxReproducibilitySpec) -> None:
    """Apply the JAX controls before initializing named keys."""
    jax = jax_module()
    # Compiler flags must be fixed by the launcher, not changed after import.
    for name, value in (
        ("jax_default_matmul_precision", reproducibility.matmul_precision),
        ("jax_enable_x64", reproducibility.enable_x64),
        ("jax_threefry_partitionable", reproducibility.threefry_partitionable),
        ("jax_default_prng_impl", "threefry2x32"),
        ("jax_random_seed_offset", 0),
        ("jax_disable_jit", False),
        ("jax_enable_compilation_cache", False),
    ):
        jax.config.update(name, value)


def observe_controls() -> JaxRuntimeControlsReceipt:
    """Read the actual configured JAX runtime at invocation."""
    from .runtime import JaxRuntimeControlsReceipt  # noqa: PLC0415

    jax = jax_module()
    config = jax.config
    platform = jax.default_backend()
    if platform not in ("cpu", "gpu", "cuda"):
        raise ValueError("startup.backend: unsupported JAX platform")
    return JaxRuntimeControlsReceipt(
        backend="cpu" if platform == "cpu" else "cuda",
        matmul_precision=config.jax_default_matmul_precision,
        enable_x64=config.jax_enable_x64,
        threefry_partitionable=config.jax_threefry_partitionable,
        default_prng_impl=config.jax_default_prng_impl,
        random_seed_offset=config.jax_random_seed_offset,
        disable_jit=config.jax_disable_jit,
        enable_compilation_cache=config.jax_enable_compilation_cache,
    )


def observe_versions(compute: ComputeSpec) -> tuple[str, str]:
    """Read the JAX versions and require its CPU platform when requested."""
    jax = jax_module()
    if compute == "cpu" and not jax.devices("cpu"):
        raise RuntimeError("JAX CPU backend is unavailable")
    return jax.__version__, importlib.metadata.version("jaxlib")


def select_cuda_device(model: str) -> int:
    """Select a matching visible NVIDIA device without initializing JAX."""
    visible = os.environ.get("CUDA_VISIBLE_DEVICES")
    allowed = None if visible is None else visible.split(",")
    for index, device_model, *_ in _nvidia_devices():
        if device_model == model and (allowed is None or index in allowed):
            return int(index)
    raise RuntimeError(f"requested CUDA device model is unavailable: {model}")


def _nvidia_devices() -> list[list[str]]:
    """Read hardware facts without initializing a numerical backend in the parent."""
    raw = subprocess.run(
        (
            "nvidia-smi",
            "--query-gpu=index,name,compute_cap,memory.total,driver_version",
            "--format=csv,noheader,nounits",
        ),
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return list(csv.reader(raw.splitlines(), skipinitialspace=True))


def observe_cuda() -> CUDABackendContext:
    """Observe one actual JAX CUDA device and its matching hardware record."""
    from .runtime import CUDABackendContext, CUDADeviceContext  # noqa: PLC0415

    devices = jax_module().devices("cuda")
    if len(devices) != 1:
        raise RuntimeError("the JAX CUDA child must expose exactly one device")
    device = devices[0]
    index = os.environ.get("CUDA_VISIBLE_DEVICES")
    matches = [
        row
        for row in _nvidia_devices()
        if row[1] == device.device_kind and (index is None or row[0] == index)
    ]
    if len(matches) != 1:
        raise RuntimeError("cannot identify the observed JAX CUDA device")
    _, model, capability, memory, driver = matches[0]
    major, minor = capability.split(".")
    return CUDABackendContext(
        gpu_devices=(
            CUDADeviceContext(
                ordinal=0,
                model=model,
                compute_capability_major=int(major),
                compute_capability_minor=int(minor),
                memory_bytes=int(memory) * 1024**2,
            ),
        ),
        nvidia_driver_version=driver,
        jax_platform_version=device.client.platform_version,
    )
