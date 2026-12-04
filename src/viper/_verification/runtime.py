"""Compare worker control readings with the saved run settings."""

from collections import Counter

from .._schema import RNGSeed
from ..evidence import VerificationError
from ..ids import StageId
from ..runtime import (
    ComputeSpec,
    NumPyReproducibilitySpec,
    NumPyRuntimeControlsReceipt,
    ObservedRuntimeControls,
    ProcessStartupReceipt,
    RuntimeControlsReceipt,
    RuntimeSpec,
    process_environment,
)


def verify_runtime_controls(
    observed: ObservedRuntimeControls, reproducibility: RuntimeSpec, backend: str
) -> None:
    """Compare independent worker readings with the selected framework's controls."""
    if isinstance(reproducibility, NumPyReproducibilitySpec):
        if backend != "cpu" or not isinstance(observed, NumPyRuntimeControlsReceipt):
            raise ValueError("startup.framework: expected CPU NumPy runtime evidence")
        return
    if not isinstance(observed, RuntimeControlsReceipt):
        raise ValueError("startup.framework: expected PyTorch runtime evidence")
    expected = {
        "backend": backend,
        **reproducibility.determinism.model_dump(),
        **reproducibility.precision.model_dump(),
        **reproducibility.parallelism.model_dump(),
    }
    for field, value in observed.model_dump().items():
        # cuDNN settings affect CUDA workers; CPU readings remain informational.
        if backend != "cuda" and field.startswith("cudnn_"):
            continue
        if value != expected[field]:
            raise ValueError(f"startup.controls: {field} differs from the plan")


def verify_process_startup(
    stage_id: StageId,
    seed: RNGSeed,
    reproducibility: RuntimeSpec,
    compute: ComputeSpec,
    startup: ProcessStartupReceipt,
    *,
    metric: bool = False,
) -> None:
    """Verify all startup controls and generator multiplicities for one process."""
    subject = "metric worker" if metric else f"stage {stage_id!r}"
    if startup.reproducibility != reproducibility:
        raise VerificationError(f"{subject} startup controls differ from the run plan")
    try:
        verify_runtime_controls(
            observed=startup.observed_controls,
            reproducibility=reproducibility,
            backend=compute.kind,
        )

    except ValueError as exc:
        raise VerificationError(str(exc)) from exc

    cuda_ordinal = None
    if compute.kind == "cuda":
        recorded_cuda = startup.env.get("CUDA_VISIBLE_DEVICES")
        if recorded_cuda is None or not recorded_cuda.isdigit():
            raise VerificationError(
                f"{subject} startup omitted its selected CUDA device"
            )
        cuda_ordinal = int(recorded_cuda)
    expected_environment = process_environment(
        seed, reproducibility, compute, cuda_ordinal=cuda_ordinal
    )
    if startup.env != expected_environment:
        raise VerificationError(f"{subject} startup env differs from the plan")

    generators = startup.generators
    if any(generator.seed != seed for generator in generators):
        raise VerificationError(f"{subject} generator receipt uses a different seed")
    configured_names = set(reproducibility.numpy_randomness.generators)
    expected_counts = Counter(
        {
            "python": 1,
            "torch_cpu": int(not isinstance(reproducibility, NumPyReproducibilitySpec)),
            "numpy_generator": len(configured_names),
            "numpy_legacy": int(reproducibility.numpy_randomness.capture_legacy_global),
            "jax_key": len(reproducibility.jax_keys),
            "torch_cuda": int(
                compute.kind == "cuda"
                and not isinstance(reproducibility, NumPyReproducibilitySpec)
            ),
        }
    )
    if Counter(generator.family for generator in generators) != expected_counts:
        raise VerificationError(
            f"{subject} generator receipt multiplicities differ from the plan"
        )
    received_names = {
        generator.name
        for generator in generators
        if generator.family == "numpy_generator"
    }
    if received_names != configured_names:
        raise VerificationError(f"{subject} named NumPy generator receipts differ")
    jax_receipts = tuple(
        generator for generator in generators if generator.family == "jax_key"
    )
    if {
        item.name: item.jax_implementation for item in jax_receipts
    } != reproducibility.jax_keys:
        raise VerificationError(f"{subject} JAX key receipts differ from the plan")
    if any(
        generator.family == "torch_cuda" and generator.device_index != 0
        for generator in generators
    ):
        raise VerificationError(
            f"{subject} CUDA startup requires one visible-device receipt"
        )
