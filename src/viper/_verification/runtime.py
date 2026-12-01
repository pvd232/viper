"""Compare worker control readings with the saved run settings."""

from collections import Counter

from .._schema import RNGSeed
from ..evidence import VerificationError
from ..ids import StageId
from ..runtime import (
    ComputeBackendContext,
    ComputeSpec,
    CPUBackendContext,
    CUDABackendContext,
    ProcessStartupReceipt,
    ReproducibilitySpec,
    RuntimeControlsReceipt,
    process_environment,
)


def verify_runtime_controls(
    observed: RuntimeControlsReceipt, reproducibility: ReproducibilitySpec, backend: str
) -> None:
    """Reject the first observed control that differs from the plan."""
    if observed.backend != backend:
        raise ValueError("startup.controls: backend differs from the plan")

    # Compare the worker readings with the saved run, including relaxed values.
    expected: dict[str, object] = {
        "deterministic_algorithms": (
            reproducibility.determinism.deterministic_algorithms
        ),
        "deterministic_warn_only": reproducibility.determinism.deterministic_warn_only,
        "float32_matmul_precision": reproducibility.precision.float32_matmul_precision,
        "torch_intraop_threads": reproducibility.parallelism.torch_intraop_threads,
        "torch_interop_threads": reproducibility.parallelism.torch_interop_threads,
        "autocast_enabled": reproducibility.precision.autocast_enabled,
        "autocast_dtype": (
            reproducibility.precision.autocast_dtype
            if reproducibility.precision.autocast_enabled
            else None
        ),
    }

    # cuDNN controls GPU operations. Include these expected values only for
    # CUDA verification; this dictionary update leaves PyTorch state unchanged.
    if backend == "cuda":
        expected.update(
            cudnn_deterministic=reproducibility.determinism.cudnn_deterministic,
            cudnn_benchmark=reproducibility.determinism.cudnn_benchmark,
            cudnn_allow_tf32=reproducibility.precision.cudnn_allow_tf32,
        )
    readings = observed.model_dump()
    for field, value in expected.items():
        if readings[field] != value:
            raise ValueError(f"startup.controls: {field} differs from the plan")


def verify_startup_backend(
    stage_id: StageId,
    compute: ComputeSpec,
    backend: ComputeBackendContext,
    *,
    metric: bool = False,
) -> None:
    """Apply the named startup.backend rule to observed stage evidence."""
    subject = "metric worker" if metric else f"stage {stage_id!r}"
    if compute.kind != backend.kind:
        raise VerificationError(
            f"startup.backend: {subject} observed another backend kind"
        )
    if compute.kind == "cpu":
        if not isinstance(backend, CPUBackendContext):
            raise VerificationError(
                f"startup.backend: {subject} omitted its CPU context"
            )
        return
    if not isinstance(backend, CUDABackendContext):
        raise VerificationError(f"startup.backend: {subject} omitted its CUDA context")
    if len(backend.gpu_devices) != compute.count:
        raise VerificationError(
            f"startup.backend: {subject} observed another CUDA device count"
        )
    if any(device.model != compute.model for device in backend.gpu_devices):
        raise VerificationError(
            f"startup.backend: {subject} observed another CUDA model"
        )


def verify_process_startup(
    stage_id: StageId,
    seed: RNGSeed,
    reproducibility: ReproducibilitySpec,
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
            "torch_cpu": 1,
            "numpy_generator": len(configured_names),
            "numpy_legacy": int(reproducibility.numpy_randomness.capture_legacy_global),
            "jax_key": len(reproducibility.jax_keys),
            "torch_cuda": int(compute.kind == "cuda"),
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
