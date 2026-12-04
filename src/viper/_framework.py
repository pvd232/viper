"""Select a numerical framework only when an operation requires it."""

from __future__ import annotations

import importlib
from functools import cache
from types import ModuleType
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ._torch_runtime import TorchRuntime


@cache
def jax_module() -> ModuleType:
    """Load JAX only when its runtime or named keys are requested."""
    try:
        return importlib.import_module("jax")
    except ModuleNotFoundError as error:
        if error.name != "jax":
            raise
        raise ValueError("JAX execution requires viper-provenance[jax]") from error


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
