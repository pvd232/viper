"""CPU NumPy runtime; common Python and NumPy RNG initialization lives in runtime."""

from __future__ import annotations

from contextlib import nullcontext
from typing import Literal

import numpy as np

from ._schema import RNGSeed
from .runtime import (
    ComputeSpec,
    CPUBackendContext,
    GeneratorInitializationReceipt,
    NativeThreadPoolContext,
    NumPyReproducibilitySpec,
    NumPyRuntimeControlsReceipt,
    RuntimeSpec,
)


class NumPyRuntime:
    """Run CPU NumPy workloads under explicit generator and startup controls."""

    @property
    def name(self) -> Literal["numpy"]:
        """Identify the NumPy runtime."""
        return "numpy"

    @property
    def version(self) -> str:
        """Observe the installed NumPy version."""
        return np.__version__

    def initialize(
        self, seed: RNGSeed, reproducibility: RuntimeSpec
    ) -> tuple[GeneratorInitializationReceipt, ...]:
        """Require NumPy settings; common initialization seeds its generators."""
        if not isinstance(reproducibility, NumPyReproducibilitySpec):
            raise ValueError("NumPy runtime requires NumPy settings")
        return ()

    def observe_controls(
        self, backend: Literal["cpu", "cuda"]
    ) -> NumPyRuntimeControlsReceipt:
        """Identify CPU execution without inventing deterministic-kernel controls."""
        if backend != "cpu":
            raise ValueError("NumPy runtime supports CPU execution only")
        return NumPyRuntimeControlsReceipt(framework="numpy")

    def observe_backend(self, compute: ComputeSpec) -> CPUBackendContext:
        """Reject a requested accelerator unsupported by the CPU implementation."""
        self.observe_controls(compute.kind)
        return CPUBackendContext()

    def thread_pools(self) -> tuple[NativeThreadPoolContext, ...]:
        """Do not claim actual native thread counts from environment variables."""
        return ()

    def select_cuda_device(self, model: str) -> int:
        """Reject CUDA selection for the CPU implementation."""
        raise ValueError("NumPy runtime supports CPU execution only")

    def autocast(
        self,
        reproducibility: RuntimeSpec,
        *,
        backend: Literal["cpu", "cuda"] | None = None,
    ) -> nullcontext[None]:
        """NumPy has no framework autocast scope."""
        if not isinstance(reproducibility, NumPyReproducibilitySpec):
            raise ValueError("NumPy runtime requires NumPy settings")
        self.observe_controls(backend or "cpu")
        return nullcontext()
