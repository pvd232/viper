"""Exercise compiled JAX updates and exact continuation in fresh processes."""

from __future__ import annotations

import importlib.util
import json
import random
import sys
from pathlib import Path

import numpy as np

from viper import _subprocess as subprocess
from viper._framework import jax_module
from viper._numerical_runtime import numerical_execution
from viper._verification.runtime import verify_process_startup
from viper.randomness import capture_main_process_rng, restore_main_process_rng
from viper.resume import ResumeState
from viper.runtime import (
    CPUComputeSpec,
    CUDAComputeSpec,
    JaxReproducibilitySpec,
    ProcessStartupReceipt,
    apply_reproducibility,
    child_process_environment,
    observe_local_execution,
    observe_process_startup,
    observe_python_env,
)

SPEC = JaxReproducibilitySpec.model_validate(
    {
        "jax_keys": {"training": "threefry2x32"},
        "numpy_randomness": {
            "generators": {"sampling": "PCG64"},
            "capture_legacy_global": True,
        },
    }
)


def compute_for(model: str) -> CPUComputeSpec | CUDAComputeSpec:
    """Require the requested platform without allowing a CPU fallback."""
    return CPUComputeSpec() if model == "cpu" else CUDAComputeSpec(model=model, count=1)


def worker(root: Path, name: str, model: str, count: int, prior: str) -> None:
    """Execute one independently initialized or restored compiled training segment."""
    jax = jax_module()
    jnp = jax.numpy
    compute = compute_for(model)
    rng = apply_reproducibility(7, SPEC)
    startup = observe_process_startup(rng, SPEC, compute.kind)
    with numerical_execution(startup, numpy_generators=rng.numpy_generators) as guard:
        execution = observe_local_execution(compute, SPEC)
        assert execution.backend.kind == compute.kind
        assert execution.numerical_runtime.framework == "jax"
        assert execution.numerical_runtime.pytorch_version is None
        assert jax.config.jax_default_matmul_precision == "highest"
        assert "torch" not in sys.modules
        keys = rng.jax_keys
        weights = jnp.zeros((32, 16), dtype=jnp.float32)
        momentum = jnp.zeros_like(weights)
        x = jnp.arange(64 * 32, dtype=jnp.float32).reshape(64, 32) / 2048 - 0.5
        y = x @ jnp.arange(32 * 16, dtype=jnp.float32).reshape(32, 16) / 512
        position = 0
        if prior:
            saved = ResumeState.model_validate_json(
                (root / f"{prior}.json").read_bytes()
            )
            weights = jnp.asarray(np.load(root / f"{prior}.npy", allow_pickle=False))
            momentum = jnp.asarray(saved.optimizer_state["momentum"], dtype=jnp.float32)
            assert saved.data_state is not None
            position = int(str(saved.data_state["position"]))
            restore_main_process_rng(
                saved.main_process_rng, rng.numpy_generators, jax_keys=keys
            )

        @jax.jit
        def update(w, v, key, rate):
            key, sample = jax.random.split(key)
            rows = jax.random.randint(sample, (24,), 0, x.shape[0])

            def loss(candidate):
                return jnp.mean(jnp.square(x[rows] @ candidate - y[rows]))

            value, gradient = jax.value_and_grad(loss)(w)
            v = 0.9 * v + gradient
            return w - rate * v, v, key, value

        lowered = update.lower(weights, momentum, keys["training"], jnp.float32(0.01))
        assert "dot_general" in str(lowered.compiler_ir(dialect="stablehlo"))
        compiled = lowered.compile()
        losses = []
        for _ in range(count):
            rate = jnp.float32(
                0.01
                + random.random() * 0.001
                + rng.numpy_generators["sampling"].random() * 0.001
                + np.random.random() * 0.001
            )
            weights, momentum, keys["training"], value = compiled(
                weights, momentum, keys["training"], rate
            )
            losses.append(float(value))
        assert weights.devices() == {jax.devices()[0]}
        saved = ResumeState(
            optimizer_state={"momentum": np.asarray(momentum).tolist()},
            data_state={"position": position + count},
            main_process_rng=capture_main_process_rng(
                rng.numpy_generators,
                capture_legacy_global=True,
                capture_torch=False,
                jax_keys=keys,
            ),
        )
        np.save(root / f"{name}.npy", np.asarray(weights), allow_pickle=False)
        (root / f"{name}.json").write_text(saved.model_dump_json())
        (root / f"{name}-losses.json").write_text(json.dumps(losses))
    startup = guard.receipt()
    verify_process_startup(
        "train", 7, SPEC, compute, startup, python_env=observe_python_env()
    )
    (root / f"{name}-startup.json").write_text(startup.model_dump_json())
    (root / f"{name}-execution.json").write_text(execution.model_dump_json())


def acceptance(root: Path, model: str, *, require_no_torch: bool = True) -> None:
    """Compare replay and continuation independently, retaining all receipts."""
    if require_no_torch:
        assert importlib.util.find_spec("torch") is None
    root.mkdir(parents=True, exist_ok=True)
    compute = compute_for(model)
    env = child_process_environment(7, SPEC, compute)
    for name, count, prior in (
        ("whole", 8, ""),
        ("replay", 8, ""),
        ("first", 3, ""),
        ("resumed", 5, "first"),
    ):
        subprocess.run(
            (
                sys.executable,
                str(Path(__file__).resolve()),
                str(root),
                name,
                model,
                str(count),
                prior,
            ),
            env=env,
            check=True,
            capture_output=True,
            text=True,
            timeout=180,
        )
        startup = ProcessStartupReceipt.model_validate_json(
            (root / f"{name}-startup.json").read_bytes()
        )
        verify_process_startup(
            "train", 7, SPEC, compute, startup, python_env=observe_python_env()
        )
    for name in ("replay", "resumed"):
        for suffix in (".npy", ".json"):
            assert (root / f"{name}{suffix}").read_bytes() == (
                root / f"whole{suffix}"
            ).read_bytes()

    def losses(name: str) -> list[float]:
        return json.loads((root / f"{name}-losses.json").read_text())

    assert losses("whole") == losses("replay") == losses("first") + losses("resumed")
    print(
        f"JAX {model}: compiled matrix training, replay, and exact continuation passed"
    )


if __name__ == "__main__":
    if len(sys.argv) == 3:
        acceptance(Path(sys.argv[1]), sys.argv[2])
    else:
        worker(
            Path(sys.argv[1]), sys.argv[2], sys.argv[3], int(sys.argv[4]), sys.argv[5]
        )
