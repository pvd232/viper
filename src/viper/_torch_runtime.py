"""PyTorch-specific execution controls, evidence and checkpoint operations."""

from __future__ import annotations

import hashlib
import os
from contextlib import AbstractContextManager, nullcontext
from pathlib import Path
from typing import Any, BinaryIO, Literal

import numpy as np
import torch

import viper._subprocess as subprocess

from ._schema import RNGSeed
from .runtime import (
    CUDABackendContext,
    CUDADeviceContext,
    GeneratorInitializationReceipt,
    NativeThreadPoolContext,
    ReproducibilitySpec,
    RuntimeControlsReceipt,
    RuntimeSpec,
    TorchCUDAControls,
)


def _backend_name(selection: Any) -> str:
    """Read the name exposed by PyTorch's native backend enums."""
    return selection.name.lower()


def _rng_bytes(state: torch.Tensor) -> bytes:
    """Serialize a PyTorch RNG byte tensor."""
    return state.cpu().numpy().tobytes()


def _rng_tensor(state: bytes) -> torch.Tensor:
    """Restore a PyTorch RNG byte tensor."""
    return torch.tensor(tuple(state), dtype=torch.uint8)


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


class TorchRuntime:
    """Own the concrete PyTorch implementation of the current runtime contract."""

    @property
    def version(self) -> str:
        """Return the observed framework version."""
        return torch.__version__

    def thread_counts(self) -> tuple[int, int]:
        """Read the intra-operation and inter-operation thread counts."""
        return torch.get_num_threads(), torch.get_num_interop_threads()

    def thread_pools(self) -> tuple[NativeThreadPoolContext, ...]:
        """Record both active PyTorch CPU thread pools."""
        return tuple(
            NativeThreadPoolContext(
                implementation=name, version=self.version, threads=count
            )
            for name, count in zip(
                ("pytorch_intraop", "pytorch_interop"),
                self.thread_counts(),
                strict=True,
            )
        )

    def capture_rng(self) -> tuple[bytes, tuple[bytes, ...]]:
        """Capture CPU and CUDA generator states for exact resume."""
        return _rng_bytes(torch.get_rng_state()), tuple(
            _rng_bytes(state) for state in torch.cuda.get_rng_state_all()
        )

    def restore_rng(self, cpu: bytes, cuda: tuple[bytes, ...]) -> None:
        """Restore the captured CPU and CUDA generator states."""
        torch.set_rng_state(_rng_tensor(cpu))
        if len(cuda) != torch.cuda.device_count():
            raise ValueError(
                "saved CUDA generator count does not match the available CUDA devices"
            )
        if cuda:
            torch.cuda.set_rng_state_all(tuple(_rng_tensor(state) for state in cuda))

    def save_checkpoint(self, path: Path, state: dict[str, Any]) -> None:
        """Serialize one checkpoint with the framework's own format."""
        path.parent.mkdir(parents=True, exist_ok=True)
        torch.save(state, path)

    def load_checkpoint(self, path: Path | BinaryIO) -> object:
        """Deserialize one checkpoint using only the approved safe globals."""
        with self.checkpoint_load_context():
            return torch.load(path, map_location="cpu", weights_only=True)

    def observe_controls(
        self,
        backend: Literal["cpu", "cuda"],
    ) -> RuntimeControlsReceipt:
        """Read controls inside the autocast context used for the invocation."""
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
        cuda = None
        if backend == "cuda":
            cuda = TorchCUDAControls(
                linalg_library=_backend_name(
                    torch.backends.cuda.preferred_linalg_library()
                ),
                blas_library=_backend_name(
                    torch.backends.cuda.preferred_blas_library()
                ),
                nvidia_tf32_override=os.environ.get("NVIDIA_TF32_OVERRIDE"),
                torch_allow_tf32_cublas_override=os.environ.get(
                    "TORCH_ALLOW_TF32_CUBLAS_OVERRIDE"
                ),
            )
        return RuntimeControlsReceipt(
            backend=backend,
            cuda=cuda,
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

    def initialize(
        self, seed: RNGSeed, reproducibility: RuntimeSpec
    ) -> tuple[GeneratorInitializationReceipt, ...]:
        """Seed and configure PyTorch; return the observed generator identities."""
        if not isinstance(reproducibility, ReproducibilitySpec):
            raise ValueError("PyTorch runtime requires PyTorch settings")
        torch.manual_seed(seed)
        receipts = [
            GeneratorInitializationReceipt(
                family="torch_cpu",
                seed=seed,
                state_sha256=hashlib.sha256(
                    _rng_bytes(torch.get_rng_state())
                ).hexdigest(),
            )
        ]
        if torch.cuda.is_available():
            receipts.extend(
                GeneratorInitializationReceipt(
                    family="torch_cuda",
                    seed=seed,
                    device_index=index,
                    state_sha256=hashlib.sha256(_rng_bytes(state)).hexdigest(),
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
        return tuple(receipts)

    def observe_cuda(self) -> CUDABackendContext:
        """Observe the single CUDA device exposed to the active child."""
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

    def select_cuda_device(self, model: str) -> int:
        """Return the first host CUDA ordinal whose model matches the request."""
        if not torch.cuda.is_available():
            raise RuntimeError("requested CUDA is unavailable")
        for ordinal in range(torch.cuda.device_count()):
            if torch.cuda.get_device_properties(ordinal).name == model:
                return ordinal
        raise RuntimeError(f"requested CUDA device model is unavailable: {model}")

    def autocast(
        self,
        reproducibility: RuntimeSpec,
        *,
        backend: Literal["cpu", "cuda"] | None = None,
    ) -> Any:
        """Apply worker precision with the autocast weight cache disabled."""
        if not isinstance(reproducibility, ReproducibilitySpec):
            raise ValueError("PyTorch runtime requires PyTorch settings")
        precision = reproducibility.precision
        if precision.autocast_dtype is None:
            # A disabled outer autocast still extends the lifetime of nested caches.
            return nullcontext()
        device_type = backend or ("cuda" if torch.cuda.is_available() else "cpu")
        dtype = (
            torch.float16 if precision.autocast_dtype == "float16" else torch.bfloat16
        )
        return torch.autocast(device_type=device_type, dtype=dtype, cache_enabled=False)

    def checkpoint_load_context(self) -> AbstractContextManager[None]:
        """Permit NumPy numeric arrays in restricted resume-state deserialization.

        DataLoader state may contain NumPy counters. Object, structured and custom
        dtypes remain outside this context, as do arbitrary Python globals.
        """
        multiarray = getattr(getattr(np, "_core", None), "multiarray", None)
        if multiarray is None:
            multiarray = getattr(np, "core").multiarray
        return torch.serialization.safe_globals(
            [
                multiarray._reconstruct,
                multiarray.scalar,
                np.ndarray,
                np.dtype,
                *(
                    type(np.dtype(dtype))
                    for dtype in (
                        np.bool_,
                        np.int8,
                        np.int16,
                        np.int32,
                        np.int64,
                        np.uint8,
                        np.uint16,
                        np.uint32,
                        np.uint64,
                        np.float16,
                        np.float32,
                        np.float64,
                        np.complex64,
                        np.complex128,
                    )
                ),
            ]
        )
