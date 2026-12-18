"""Select a numerical framework only when an operation requires it."""

from __future__ import annotations

import importlib
from functools import cache
from types import ModuleType

from ._deferred import _torch_runtime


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
def torch_module() -> ModuleType:
    """Load PyTorch for tensor operations without starting an execution runtime."""
    try:
        return importlib.import_module("torch")
    except ModuleNotFoundError as error:
        if error.name != "torch":
            raise
        raise RuntimeError(
            "PyTorch execution requires viper-provenance[torch]"
        ) from error


@cache
def torch_runtime() -> _torch_runtime.TorchRuntime:
    """Load the PyTorch implementation of the frozen runtime contract."""
    torch_module()
    return _torch_runtime.TorchRuntime()
