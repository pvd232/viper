"""Measure the CPU cost of mandatory observation around fixed numerical work."""

from __future__ import annotations

import json
import platform
import statistics
import sys
import time
from collections.abc import Callable
from contextlib import nullcontext
from typing import Any

import numpy as np
import torch
import torch._inductor

from viper._numerical_runtime import numerical_execution
from viper.runtime import (
    ProcessStartupReceipt,
    apply_reproducibility,
    autocast_context,
    observe_process_startup,
    resolve_execution_policy,
)


def measure(
    name: str,
    operation: Callable[[], torch.Tensor],
    startup: ProcessStartupReceipt,
    *,
    iterations: int,
) -> dict[str, Any]:
    """Compare five alternating batches with equal inputs and exact output checks."""
    reference = operation()
    timings: dict[str, list[float]] = {"ordinary": [], "observed": []}
    control_checks = 0
    for repeat in range(5):
        order = (
            ("ordinary", "observed") if repeat % 2 == 0 else ("observed", "ordinary")
        )
        for mode in order:
            observer = numerical_execution(startup) if mode == "observed" else None
            scope = observer if observer is not None else nullcontext()
            result = reference
            began = time.perf_counter()
            with scope:
                for _ in range(iterations):
                    result = operation()
            elapsed = time.perf_counter() - began
            assert torch.equal(result, reference)
            timings[mode].append(elapsed / iterations)
            if observer is not None:
                execution = observer.receipt().execution
                assert execution is not None
                control_checks = execution.control_checks
    ordinary = statistics.median(timings["ordinary"])
    observed = statistics.median(timings["observed"])
    return {
        "name": name,
        "iterations_per_sample": iterations,
        "samples": 5,
        "ordinary_ms": ordinary * 1000,
        "observed_ms": observed * 1000,
        "overhead_ms": (observed - ordinary) * 1000,
        "ratio": observed / ordinary,
        "control_checks_per_observed_sample": control_checks,
        "equal_output": True,
        "sample_seconds_per_operation": timings,
    }


def benchmark(startup: ProcessStartupReceipt) -> None:
    """Benchmark eager batching and a genuinely lowered Inductor graph on CPU."""
    results = []
    for name, shape, iterations in (
        ("eager_16x16", (16, 16), 200),
        ("eager_batch_8x128x128", (8, 128, 128), 50),
        ("eager_1024x1024", (1024, 1024), 10),
    ):
        left = torch.randn(shape)
        right = torch.randn(shape)

        def multiply() -> torch.Tensor:
            """Keep the same tensors and mathematical operation in both modes."""
            return left @ right

        results.append(measure(name, multiply, startup, iterations=iterations))
        print(json.dumps(results[-1]), flush=True)

    graphs = 0

    def backend(graph: Any, inputs: Any) -> Any:
        """Count graphs while compiling each through the actual Inductor backend."""
        nonlocal graphs
        graphs += 1
        return torch._inductor.compile(graph, inputs)

    def scientific(left: torch.Tensor, right: torch.Tensor) -> torch.Tensor:
        """Combine matrix multiplication with elementwise work for fusion."""
        return ((left @ right).sin() + left.cos()).relu()

    left = torch.randn((256, 256))
    right = torch.randn((256, 256))
    compiled = torch.compile(scientific, backend=backend, fullgraph=True)
    began = time.perf_counter()
    with numerical_execution(startup) as initial_observation:
        compiled_result = compiled(left, right)
    warmup_seconds = time.perf_counter() - began
    assert torch.allclose(
        compiled_result, scientific(left, right), rtol=1e-4, atol=1e-5
    )
    assert initial_observation.receipt().execution is not None

    def launch() -> torch.Tensor:
        """Reuse the compiled graph across alternating observation scopes."""
        return compiled(left, right)

    compiled_measurement = measure("inductor_256x256", launch, startup, iterations=100)
    compiled_measurement["compiled_graphs"] = graphs
    compiled_measurement["observed_compilation_seconds"] = warmup_seconds
    results.append(compiled_measurement)
    print(json.dumps(compiled_measurement), flush=True)
    assert graphs == 1
    print(
        json.dumps(
            {
                "python": sys.version,
                "torch": torch.__version__,
                "numpy": np.__version__,
                "platform": platform.platform(),
                "device": "cpu",
                "dtype": "float32",
                "torch_intraop_threads": torch.get_num_threads(),
                "torch_interop_threads": torch.get_num_interop_threads(),
                "cuda_kernels_executed": False,
                "results": results,
            },
            indent=2,
        ),
        flush=True,
    )


def main() -> None:
    """Use the same precision scope and seeded initialization as a real worker."""
    _, settings = resolve_execution_policy()
    initialized = apply_reproducibility(7, settings)
    with autocast_context(settings, backend="cpu"):
        startup = observe_process_startup(initialized, settings, "cpu")
        benchmark(startup)


if __name__ == "__main__":
    main()
