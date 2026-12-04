"""Select a numerical framework only when an operation requires it."""

from __future__ import annotations

from functools import cache
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from ._torch_runtime import TorchRuntime
    from .runtime import RuntimeSpec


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
) -> TorchRuntime | None:
    """Select an optional framework integration."""
    if reproducibility is not None and reproducibility.framework == "numpy":
        if backend == "cuda":
            raise ValueError("NumPy runtime supports CPU execution only")
        return None
    return torch_runtime()
