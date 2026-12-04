"""Select a numerical framework only when an operation requires it."""

from __future__ import annotations

from functools import cache
from typing import TYPE_CHECKING, Any, Literal, Protocol

if TYPE_CHECKING:
    from ._schema import RNGSeed
    from ._torch_runtime import TorchRuntime
    from .runtime import (
        ComputeBackendContext,
        ComputeSpec,
        GeneratorInitializationReceipt,
        NativeThreadPoolContext,
        ObservedRuntimeControls,
        RuntimeSpec,
    )


class RuntimeBackend(Protocol):
    """Concrete execution operations selected from a frozen runtime specification."""

    @property
    def name(self) -> Literal["torch", "numpy"]:
        """Identify the selected framework."""

    @property
    def version(self) -> str:
        """Return its installed version."""

    def initialize(
        self, seed: RNGSeed, reproducibility: RuntimeSpec
    ) -> tuple[GeneratorInitializationReceipt, ...]:
        """Apply additional framework controls and record their seeded generators."""

    def observe_controls(
        self, backend: Literal["cpu", "cuda"]
    ) -> ObservedRuntimeControls:
        """Read the framework evidence at invocation."""

    def observe_backend(self, compute: ComputeSpec) -> ComputeBackendContext:
        """Observe the selected hardware backend."""

    def thread_pools(self) -> tuple[NativeThreadPoolContext, ...]:
        """Return independently observed framework-owned thread pools."""

    def select_cuda_device(self, model: str) -> int:
        """Resolve an explicitly requested CUDA device or reject it."""

    def autocast(
        self,
        reproducibility: RuntimeSpec,
        *,
        backend: Literal["cpu", "cuda"] | None = None,
    ) -> Any:
        """Enter the selected framework's numerical precision context."""


@cache
def torch_runtime() -> TorchRuntime:
    """Load the PyTorch implementation of the frozen runtime contract."""
    try:
        from ._torch_runtime import TorchRuntime  # noqa: PLC0415
    except ModuleNotFoundError as error:
        if error.name != "torch":
            raise
        raise RuntimeError(
            "PyTorch execution requires viper-provenance[torch]"
        ) from error
    return TorchRuntime()


def runtime_backend(reproducibility: RuntimeSpec | None = None) -> RuntimeBackend:
    """Select the explicit backend; legacy Torch records retain their meaning."""
    if reproducibility is not None and reproducibility.framework == "numpy":
        from ._numpy_runtime import NumPyRuntime  # noqa: PLC0415

        return NumPyRuntime()
    return torch_runtime()
