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


def runtime_backend(
    reproducibility: RuntimeSpec | None = None,
    *,
    backend: Literal["cpu", "cuda"] | None = None,
) -> RuntimeBackend | None:
    """Select an optional framework integration."""
    if reproducibility is not None and reproducibility.framework == "numpy":
        if backend == "cuda":
            raise ValueError("NumPy runtime supports CPU execution only")
        return None
    return torch_runtime()
