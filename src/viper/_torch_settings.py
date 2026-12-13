"""Read and apply the supported mutable PyTorch numerical settings."""

from __future__ import annotations

import os
import sys
from typing import Any, Literal, cast

import torch
import torch.backends.nnpack
import torch.backends.opt_einsum
import torch.backends.quantized
import torch.utils.deterministic

from .runtime import TorchNumericalSetting, TorchPrecisionSpec, resolve_torch_precision

# 1. Property paths keep the captured names independent of Torch wrapper classes.
_PROPERTIES: dict[str, str] = {
    "fp32_precision": "backends.fp32_precision",
    "cuda_matmul_fp32_precision": "backends.cuda.matmul.fp32_precision",
    "cudnn_fp32_precision": "backends.cudnn.fp32_precision",
    "cudnn_conv_fp32_precision": "backends.cudnn.conv.fp32_precision",
    "cudnn_rnn_fp32_precision": "backends.cudnn.rnn.fp32_precision",
    "mkldnn_fp32_precision": "backends.mkldnn.fp32_precision",
    "mkldnn_matmul_fp32_precision": "backends.mkldnn.matmul.fp32_precision",
    "mkldnn_conv_fp32_precision": "backends.mkldnn.conv.fp32_precision",
    "mkldnn_rnn_fp32_precision": "backends.mkldnn.rnn.fp32_precision",
    "cuda_matmul_allow_fp16_reduced_precision_reduction": (
        "backends.cuda.matmul.allow_fp16_reduced_precision_reduction"
    ),
    "cuda_matmul_allow_bf16_reduced_precision_reduction": (
        "backends.cuda.matmul.allow_bf16_reduced_precision_reduction"
    ),
    "cuda_matmul_allow_fp16_accumulation": (
        "backends.cuda.matmul.allow_fp16_accumulation"
    ),
    "cuda_matmul_allow_fp16_reduced_precision_reduction_split_k": (
        "backends.cuda.matmul.allow_fp16_reduced_precision_reduction_split_k"
    ),
    "cuda_matmul_allow_bf16_reduced_precision_reduction_split_k": (
        "backends.cuda.matmul.allow_bf16_reduced_precision_reduction_split_k"
    ),
    "cudnn_enabled": "backends.cudnn.enabled",
    "cudnn_benchmark_limit": "backends.cudnn.benchmark_limit",
    "mkldnn_enabled": "backends.mkldnn.enabled",
    "mkldnn_deterministic": "backends.mkldnn.deterministic",
    "opt_einsum_enabled": "backends.opt_einsum.enabled",
    "opt_einsum_strategy": "backends.opt_einsum.strategy",
    "quantized_engine": "backends.quantized.engine",
    "fill_uninitialized_memory": "utils.deterministic.fill_uninitialized_memory",
}
_FUNCTIONS: dict[str, tuple[str, str]] = {
    "cuda_linalg_library": ("preferred_linalg_library", "preferred_linalg_library"),
    "cuda_blas_library": ("preferred_blas_library", "preferred_blas_library"),
    "sdp_flash": ("flash_sdp_enabled", "enable_flash_sdp"),
    "sdp_math": ("math_sdp_enabled", "enable_math_sdp"),
    "sdp_mem_efficient": ("mem_efficient_sdp_enabled", "enable_mem_efficient_sdp"),
    "sdp_cudnn": ("cudnn_sdp_enabled", "enable_cudnn_sdp"),
    "sdp_allow_fp16_bf16_reduction_math": (
        "fp16_bf16_reduction_math_sdp_allowed",
        "allow_fp16_bf16_reduction_math_sdp",
    ),
    "cublas_workspace_size": ("cublas_workspace_size", "cublas_workspace_size"),
    "cublaslt_workspace_size": ("cublaslt_workspace_size", "cublaslt_workspace_size"),
}


def _property_owner(path: str) -> tuple[Any, str]:
    """Resolve the owner of one supported public backend property."""
    pieces = path.split(".")
    owner: Any = torch
    for piece in pieces[:-1]:
        owner = getattr(owner, piece)
    return owner, pieces[-1]


def _value(value: object) -> bool | int | str:
    """Keep enum choices, scalar flags and sizes in canonical JSON values."""
    if isinstance(value, (bool, int, str)):
        return value
    name = getattr(value, "name", None)
    if isinstance(name, str):
        return name.lower()
    raise ValueError("execution.controls: unsupported Torch numerical setting value")


def observe_settings(
    backend: Literal["cpu", "cuda"],
) -> dict[TorchNumericalSetting, bool | int | str]:
    """Read both CPU and CUDA settings without creating a CUDA context on CPU."""
    values: dict[str, bool | int | str] = {}
    for name, path in _PROPERTIES.items():
        try:
            owner, attribute = _property_owner(path)
            value = getattr(owner, attribute)
        except AttributeError:
            values[name] = "unavailable"
        else:
            values[name] = (
                "unavailable"
                if name in {"cudnn_benchmark_limit", "opt_einsum_strategy"}
                and value is None
                else _value(value)
            )
    for name, (getter, _) in _FUNCTIONS.items():
        if backend == "cpu" and name in {
            "cublas_workspace_size",
            "cublaslt_workspace_size",
        }:
            values[name] = "inactive"
            continue
        function = getattr(torch.backends.cuda, getter, None)
        values[name] = "unavailable" if function is None else _value(function())
    # 2. NNPACK exposes its state reader through the native backend API.
    values["nnpack_enabled"] = torch._C._get_nnpack_enabled()
    for device in ("cpu", "cuda"):
        values[f"{device}_autocast_enabled"] = torch.is_autocast_enabled(device)
        values[f"{device}_autocast_dtype"] = str(
            torch.get_autocast_dtype(device)
        ).removeprefix("torch.")
    values["autocast_cache_enabled"] = torch.is_autocast_cache_enabled()
    values["default_dtype"] = str(torch.get_default_dtype()).removeprefix("torch.")
    values["default_device"] = str(torch.get_default_device())
    # 3. Normal inputs produce a subnormal result, exposing the current CPU FTZ flag.
    normal = sys.float_info.min
    values["flush_denormal"] = normal * 0.5 == 0.0
    values["cpu_seed"] = torch.default_generator.initial_seed()
    values["cuda_seed"] = torch.cuda.initial_seed() if backend == "cuda" else "inactive"
    values["cublas_workspace_config"] = (
        os.environ.get("CUBLAS_WORKSPACE_CONFIG", "unset")
        if backend == "cuda"
        else "inactive"
    )
    return cast(dict[TorchNumericalSetting, bool | int | str], values)


def apply_overrides(
    overrides: dict[TorchNumericalSetting, bool | int | str],
) -> None:
    """Apply explicit choices through the same supported APIs captured in evidence."""
    # 4. Apply broad precision scopes before their more specific overrides.
    order = (
        *_PROPERTIES,
        *_FUNCTIONS,
        "nnpack_enabled",
        "default_dtype",
        "default_device",
        "flush_denormal",
    )
    for name in sorted(
        overrides, key=lambda key: order.index(key) if key in order else len(order)
    ):
        value = overrides[name]
        if name in _PROPERTIES:
            owner, attribute = _property_owner(_PROPERTIES[name])
            if not hasattr(owner, attribute):
                raise ValueError(f"startup.controls: {name} is unavailable")
            if name == "mkldnn_fp32_precision":
                # 5. The property wrapper targets generic scope in Torch 2.9–2.15.
                torch.backends.mkldnn.set_flags(_fp32_precision=value)
            else:
                setattr(owner, attribute, value)
        elif name in _FUNCTIONS:
            setter = getattr(torch.backends.cuda, _FUNCTIONS[name][1], None)
            if setter is None:
                raise ValueError(f"startup.controls: {name} is unavailable")
            setter(value)
        elif name == "nnpack_enabled":
            torch.backends.nnpack.set_flags(value)
        elif name == "default_dtype":
            if value not in ("float16", "bfloat16", "float32", "float64"):
                raise ValueError("startup.controls: unsupported default_dtype")
            torch.set_default_dtype(getattr(torch, str(value)))
        elif name == "default_device":
            if value not in ("cpu", "cpu:0", "cuda:0"):
                raise ValueError(
                    "startup.controls: default_device requires cpu, cpu:0, or cuda:0"
                )
            torch.set_default_device(value)
        elif name == "flush_denormal":
            if type(value) is not bool:
                raise ValueError("startup.controls: flush_denormal requires a boolean")
            if not torch.set_flush_denormal(value) and value:
                raise ValueError("startup.controls: flush_denormal is unavailable")
        else:
            raise ValueError(
                f"startup.controls: {name} belongs to its dedicated run policy"
            )


def apply_precision(precision: TorchPrecisionSpec) -> None:
    """Select one coherent precision API before applying explicit overrides."""
    overrides = precision.overrides
    modern = any(name.endswith("fp32_precision") for name in overrides)
    if modern:
        # 6. Every selector receives a choice, clearing inherited child settings.
        apply_overrides({**resolve_torch_precision(precision), **overrides})
    else:
        torch.set_float32_matmul_precision(precision.float32_matmul_precision)
        torch.backends.cudnn.allow_tf32 = precision.cudnn_allow_tf32
        apply_overrides(overrides)
