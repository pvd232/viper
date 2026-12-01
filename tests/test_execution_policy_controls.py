"""Check observed policy controls and reject altered worker readings."""

import pytest
import torch

from viper._verification.runtime import verify_runtime_controls
from viper.runtime import (
    RuntimeControlsReceipt,
    observe_runtime_controls,
    resolve_execution_policy,
)


def test_policy_controls_observe_autocast_scope() -> None:
    """Read the enabled dtype while the caller's autocast context is active."""
    with torch.autocast("cpu", dtype=torch.bfloat16):
        observed = observe_runtime_controls("cpu")
    assert observed.autocast_enabled is True
    assert observed.autocast_dtype == "bfloat16"
    with torch.autocast("cpu", enabled=False):
        disabled = observe_runtime_controls("cpu")
    assert disabled.autocast_enabled is False
    assert disabled.autocast_dtype is None


@pytest.mark.parametrize(
    "field",
    [
        "deterministic_algorithms",
        "deterministic_warn_only",
        "cudnn_deterministic",
        "cudnn_benchmark",
        "cudnn_allow_tf32",
        "float32_matmul_precision",
        "torch_intraop_threads",
        "torch_interop_threads",
        "autocast_enabled",
        "autocast_dtype",
        "backend",
    ],
)
def test_policy_controls_reject_altered_reading(field: str) -> None:
    """Reject each altered CUDA receipt field while preserving requested settings."""
    _, settings = resolve_execution_policy()
    values = {
        "backend": "cuda",
        "deterministic_algorithms": True,
        "deterministic_warn_only": False,
        "cudnn_deterministic": True,
        "cudnn_benchmark": False,
        "cudnn_allow_tf32": False,
        "float32_matmul_precision": "highest",
        "torch_intraop_threads": 1,
        "torch_interop_threads": 1,
        "autocast_enabled": False,
        "autocast_dtype": None,
    }
    verify_runtime_controls(
        RuntimeControlsReceipt.model_validate(values), settings, "cuda"
    )
    altered = {
        "backend": "cpu",
        "deterministic_algorithms": False,
        "deterministic_warn_only": True,
        "cudnn_deterministic": False,
        "cudnn_benchmark": True,
        "cudnn_allow_tf32": True,
        "float32_matmul_precision": "high",
        "torch_intraop_threads": 2,
        "torch_interop_threads": 2,
        "autocast_enabled": True,
        "autocast_dtype": "bfloat16",
    }
    values[field] = altered[field]
    with pytest.raises(ValueError, match=field):
        verify_runtime_controls(
            RuntimeControlsReceipt.model_validate(values), settings, "cuda"
        )
