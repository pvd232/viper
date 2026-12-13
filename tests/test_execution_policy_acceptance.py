"""Exercise execution policies in fresh CPU and optional CUDA processes."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Literal

import pytest

from viper import _subprocess as subprocess
from viper.runtime import (
    CPUComputeSpec,
    CUDAComputeSpec,
    child_process_environment,
    resolve_execution_policy,
)

_PROGRAM = """
import hashlib
import json
import sys

import torch

from viper._numerical_runtime import numerical_execution
from viper._verification.runtime import verify_process_startup
from viper.runtime import (
    CPUComputeSpec, CUDAComputeSpec, apply_reproducibility, autocast_context,
    observe_process_startup, observe_python_env,
    resolve_execution_policy,
)

backend, mode = sys.argv[1:]
selection = resolve_execution_policy("relaxed")[1] if mode == "custom" else mode
policy, settings = resolve_execution_policy(selection)
compute = CPUComputeSpec() if backend == "cpu" else CUDAComputeSpec(
    model="NVIDIA L4", count=1
)
initialization = apply_reproducibility(7, settings)
with autocast_context(settings, backend=backend):
    startup = observe_process_startup(initialization, settings, backend)
    with numerical_execution(
        startup, numpy_generators=initialization.numpy_generators
    ) as guard:
        values = torch.randn((64, 64), device=backend)
        result = values @ values.T
        # put_ without accumulation has no supported deterministic implementation.
        rejected = False
        try:
            torch.zeros(2, device=backend).put_(
                torch.tensor([0, 1], device=backend),
                torch.tensor([1.0, 2.0], device=backend),
                accumulate=False,
            )
        except RuntimeError as error:
            if "deterministic" not in str(error):
                raise
            rejected = True
    startup = guard.receipt()
verify_process_startup(
    "train", 7, settings, compute, startup, python_env=observe_python_env()
)
print(json.dumps({
    "policy": policy.model_dump(mode="json"),
    "startup": startup.model_dump(mode="json"),
    "sha256": hashlib.sha256(result.cpu().numpy().tobytes()).hexdigest(),
    "unsupported_operation_rejected": rejected,
    "torch": torch.__version__,
    "cuda": torch.version.cuda,
    "cudnn": torch.backends.cudnn.version(),
    "device": torch.cuda.get_device_name(0) if backend == "cuda" else "cpu",
}))
"""


@pytest.mark.parametrize("mode", ["reproducible", "relaxed", "custom"])
@pytest.mark.parametrize(
    "backend",
    [
        "cpu",
        pytest.param(
            "cuda",
            marks=[
                pytest.mark.live_cuda,
                pytest.mark.skipif(
                    os.environ.get("VIPER_LIVE_CUDA") != "1",
                    reason="set VIPER_LIVE_CUDA=1 on the single-L4 acceptance host",
                ),
            ],
        ),
    ],
)
def test_policy_execution_and_repetition(
    tmp_path: Path, backend: str, mode: Literal["reproducible", "relaxed", "custom"]
) -> None:
    """Check active controls, operation eligibility, and repeated output bytes."""
    selection = resolve_execution_policy("relaxed")[1] if mode == "custom" else mode
    _, settings = resolve_execution_policy(selection)
    compute = (
        CPUComputeSpec()
        if backend == "cpu"
        else CUDAComputeSpec(model="NVIDIA L4", count=1)
    )
    env = child_process_environment(7, settings, compute)
    reports = []
    for _ in range(2):
        completed = subprocess.run(
            (sys.executable, "-c", _PROGRAM, backend, mode),
            env=env,
            check=False,
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert completed.returncode == 0, completed.stderr
        report = json.loads(completed.stdout)
        assert report["policy"]["mode"] == mode
        assert report["unsupported_operation_rejected"] == (mode == "reproducible")
        controls = report["startup"]["observed_controls"]
        assert controls["backend"] == backend
        assert controls["deterministic_algorithms"] == (mode == "reproducible")
        if backend == "cuda":
            assert report["device"] == "NVIDIA L4"
            assert controls["cudnn_benchmark"] == (mode != "reproducible")
        reports.append(report)
    equal_bytes = reports[0]["sha256"] == reports[1]["sha256"]
    if mode == "reproducible":
        assert equal_bytes
    # Keep relaxed comparisons separate from acceptance of the saved controls.
    evidence_root = Path(os.environ.get("VIPER_POLICY_EVIDENCE_DIR", str(tmp_path)))
    evidence_root.mkdir(parents=True, exist_ok=True)
    (evidence_root / f"{backend}-{mode}.json").write_text(
        json.dumps({"runs": reports, "equal_bytes": equal_bytes}, indent=2),
        encoding="utf-8",
    )
