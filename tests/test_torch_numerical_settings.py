"""Exercise independent precision and backend observations on real Torch APIs."""

from __future__ import annotations

import json
import os
import sys
from typing import get_args

import pytest
import torch

from viper import _subprocess
from viper._torch_settings import apply_overrides, observe_settings
from viper._verification.runtime import (
    verify_process_execution,
    verify_runtime_controls,
)
from viper.runtime import (
    GeneratorInitializationReceipt,
    ProcessStartupReceipt,
    PythonEnvSpec,
    ReproducibilitySpec,
    RuntimeControlsReceipt,
    RuntimeExecutionReceipt,
    TorchNumericalSetting,
    observe_python_env,
    observe_runtime_controls,
    resolve_execution_policy,
)


def test_numerical_settings_record_every_supported_control() -> None:
    """Retain explicit evidence for each setting and each unavailable API."""
    settings = observe_settings("cpu")
    assert set(settings) == set(get_args(TorchNumericalSetting))
    assert all(type(value) in (bool, int, str) for value in settings.values())
    assert settings["cublas_workspace_size"] == "inactive"
    assert settings["cublaslt_workspace_size"] == "inactive"
    assert settings["cuda_seed"] == "inactive"
    assert settings["cpu_seed"] == torch.initial_seed()
    assert settings["default_dtype"] == str(torch.get_default_dtype())[6:]


@pytest.mark.parametrize(
    ("name", "value"),
    (
        ("default_dtype", "float64"),
        ("cuda_linalg_library", "cusolver"),
        ("cuda_blas_library", "cublaslt"),
        ("cuda_matmul_allow_fp16_reduced_precision_reduction", False),
        ("cuda_matmul_allow_bf16_reduced_precision_reduction", False),
        ("sdp_math", False),
        ("mkldnn_enabled", False),
        ("opt_einsum_enabled", False),
        ("opt_einsum_strategy", "greedy"),
        ("nnpack_enabled", False),
        ("quantized_engine", "qnnpack"),
        ("fill_uninitialized_memory", False),
    ),
)
def test_explicit_numerical_overrides_are_observed(
    name: TorchNumericalSetting, value: bool | int | str
) -> None:
    """Read each applied choice back through its defining framework API."""
    before = observe_settings("cpu")
    if before[name] == "unavailable":
        pytest.skip(f"{name} requires its public Torch API")
    if name in {"cuda_linalg_library", "cuda_blas_library"} and not (
        torch.backends.cuda.is_built()
    ):
        pytest.skip(f"{name} preference requires a CUDA-enabled Torch build")
    try:
        apply_overrides({name: value})
        assert observe_settings("cpu")[name] == value
    finally:
        apply_overrides({name: before[name]})


def test_modern_precision_records_legacy_getter_disagreement() -> None:
    """Expose effective IEEE matmul when the legacy aggregate still says high."""
    if observe_settings("cpu")["cuda_matmul_fp32_precision"] == "unavailable":
        pytest.skip("modern fp32_precision API required")
    before = torch.get_float32_matmul_precision()
    try:
        torch.set_float32_matmul_precision("high")
        apply_overrides({"cuda_matmul_fp32_precision": "ieee"})
        observed = observe_runtime_controls("cpu")
        assert observed.numerical_settings is not None
        assert observed.numerical_settings["cuda_matmul_fp32_precision"] == "ieee"
        assert observed.float32_matmul_precision == "high"
        _, settings = resolve_execution_policy()
        settings = settings.model_copy(
            update={
                "precision": settings.precision.model_copy(
                    update={"float32_matmul_precision": "high"}
                ),
                "parallelism": settings.parallelism.model_copy(
                    update={
                        "torch_intraop_threads": observed.torch_intraop_threads,
                        "torch_interop_threads": observed.torch_interop_threads,
                    }
                ),
                "determinism": settings.determinism.model_copy(
                    update={
                        "deterministic_algorithms": observed.deterministic_algorithms,
                        "deterministic_warn_only": observed.deterministic_warn_only,
                    }
                ),
            }
        )
        with pytest.raises(ValueError, match="precision"):
            verify_runtime_controls(observed, settings, "cpu")
    finally:
        torch.set_float32_matmul_precision(before)


def test_explicit_bfx9_preserves_modern_precision() -> None:
    """Record the explicit modern choice when its legacy getter is undefined."""
    if observe_settings("cpu")["cuda_matmul_fp32_precision"] == "unavailable":
        pytest.skip("modern fp32_precision API required")
    before = torch.get_float32_matmul_precision()
    try:
        try:
            apply_overrides({"cuda_matmul_fp32_precision": "bfx9"})
        except RuntimeError:
            pytest.skip("this Torch build lacks BF16x9 support")
        observed = observe_runtime_controls("cpu")
        assert observed.numerical_settings is not None
        assert observed.numerical_settings["cuda_matmul_fp32_precision"] == "bfx9"
        verify_runtime_controls(observed, _settings_for(observed), "cpu")
    finally:
        torch.set_float32_matmul_precision(before)


@pytest.mark.parametrize("name", ("cpu_seed", "cuda_seed", "cublas_workspace_config"))
def test_precision_override_preserves_dedicated_seed_and_environment_policy(
    name: TorchNumericalSetting,
) -> None:
    """Require seed and startup environment choices through their owning contracts."""
    with pytest.raises(ValueError, match="dedicated run policy"):
        apply_overrides({name: 7})


def test_historical_controls_preserve_their_serialized_fields() -> None:
    """Parse old evidence while leaving the absent supplemental field omitted."""
    current = observe_runtime_controls("cpu").model_dump()
    current.pop("numerical_settings")
    historical = RuntimeControlsReceipt.model_validate(current)
    assert historical.model_dump() == current


def _settings_for(observed: RuntimeControlsReceipt) -> ReproducibilitySpec:
    """Match verifier inputs to independently observed framework controls."""
    _, settings = resolve_execution_policy()
    assert observed.numerical_settings is not None
    modern = {
        name: value
        for name, value in observed.numerical_settings.items()
        if name.endswith("fp32_precision") and value != "unavailable"
    }
    return settings.model_copy(
        update={
            "determinism": settings.determinism.model_copy(
                update={
                    "deterministic_algorithms": observed.deterministic_algorithms,
                    "deterministic_warn_only": observed.deterministic_warn_only,
                    "cudnn_deterministic": observed.cudnn_deterministic,
                    "cudnn_benchmark": observed.cudnn_benchmark,
                }
            ),
            "precision": settings.precision.model_copy(
                update={
                    "float32_matmul_precision": observed.float32_matmul_precision
                    or "highest",
                    "cudnn_allow_tf32": observed.cudnn_allow_tf32 or False,
                    "autocast_enabled": observed.autocast_enabled,
                    "autocast_dtype": observed.autocast_dtype,
                    "overrides": modern,
                }
            ),
            "parallelism": settings.parallelism.model_copy(
                update={
                    "torch_intraop_threads": observed.torch_intraop_threads,
                    "torch_interop_threads": observed.torch_interop_threads,
                }
            ),
        }
    )


@pytest.mark.parametrize(
    "name",
    (
        "cuda_linalg_library",
        "cuda_matmul_fp32_precision",
        "cpu_seed",
        "fill_uninitialized_memory",
    ),
)
def test_numerical_settings_reject_each_missing_field(
    name: TorchNumericalSetting,
) -> None:
    """Reject incomplete entry and terminal maps even when retained values agree."""
    startup, settings, observed = _execution_startup()
    assert observed.numerical_settings is not None
    values = dict(observed.numerical_settings)
    values.pop(name)
    changed = observed.model_copy(update={"numerical_settings": values})
    assert startup.execution is not None
    startup = startup.model_copy(
        update={
            "observed_controls": changed,
            "execution": startup.execution.model_copy(
                update={"final_controls": changed}
            ),
        }
    )
    with pytest.raises(ValueError, match="numerical settings fields are incomplete"):
        verify_process_execution(
            startup, settings, "cpu", python_env=observe_python_env()
        )


@pytest.mark.parametrize(
    ("name", "value", "message"),
    (
        ("sdp_math", 1, "invalid value type"),
        ("cudnn_benchmark_limit", True, "invalid value type"),
        ("default_dtype", "unavailable", "lacks an available reading"),
        ("cuda_seed", 7, "requires inactive evidence"),
    ),
)
def test_numerical_settings_reject_invalid_reading_types(
    name: TorchNumericalSetting, value: bool | int | str, message: str
) -> None:
    """Keep boolean, integer, availability and inactive readings distinct."""
    observed = observe_runtime_controls("cpu")
    settings = _settings_for(observed)
    assert observed.numerical_settings is not None
    changed = {**observed.numerical_settings, name: value}
    with pytest.raises(ValueError, match=message):
        verify_runtime_controls(
            observed.model_copy(update={"numerical_settings": changed}), settings, "cpu"
        )


def test_numerical_settings_require_declared_override_values_and_types() -> None:
    """Reject a different library choice and integer coercion of a boolean choice."""
    observed = observe_runtime_controls("cpu")
    settings = _settings_for(observed)
    assert observed.numerical_settings is not None
    library = observed.numerical_settings["cuda_linalg_library"]
    different = "default" if library == "cusolver" else "cusolver"
    for name, value in (("cuda_linalg_library", different), ("sdp_math", 1)):
        precision = settings.precision.model_copy(
            update={"overrides": {**settings.precision.overrides, name: value}}
        )
        with pytest.raises(ValueError, match="override"):
            verify_runtime_controls(
                observed, settings.model_copy(update={"precision": precision}), "cpu"
            )


def _execution_startup() -> tuple[
    ProcessStartupReceipt, ReproducibilitySpec, RuntimeControlsReceipt
]:
    """Bind a complete synthetic execution receipt to observed Torch controls."""
    observed = observe_runtime_controls("cpu")
    assert observed.numerical_settings is not None
    observed = observed.model_copy(
        update={"numerical_settings": {**observed.numerical_settings, "cpu_seed": 7}}
    )
    settings = _settings_for(observed)
    startup = ProcessStartupReceipt(
        env={},
        reproducibility=settings,
        observed_controls=observed,
        generators=(
            GeneratorInitializationReceipt(
                family="torch_cpu", seed=7, state_sha256="a" * 64
            ),
        ),
        execution=RuntimeExecutionReceipt(
            mechanism="python-monitoring-v1",
            framework="torch",
            control_checks=2,
            final_controls=observed,
        ),
    )
    verify_process_execution(startup, settings, "cpu", python_env=observe_python_env())
    return startup, settings, observed


@pytest.mark.parametrize("defect", ("omitted", "changed", "seed"))
def test_execution_settings_bind_entry_exit_and_seed_evidence(defect: str) -> None:
    """Reject partial maps, terminal changes and mismatched initial seeds."""
    startup, settings, observed = _execution_startup()
    assert observed.numerical_settings is not None
    values = observed.numerical_settings
    changed_values = dict(values)
    message = "terminal readings differ"
    if defect == "omitted":
        changed_values.pop("cuda_linalg_library")
        message = "numerical settings fields are incomplete"
    elif defect == "seed":
        changed_values["cpu_seed"] = 8
        message = "cpu_seed differs from initialization"
    else:
        changed_values["cuda_linalg_library"] = (
            "default" if values["cuda_linalg_library"] == "cusolver" else "cusolver"
        )
    changed = observed.model_copy(update={"numerical_settings": changed_values})
    assert startup.execution is not None
    terminal = startup.execution.model_copy(update={"final_controls": changed})
    update: dict[str, object] = {"execution": terminal}
    if defect in {"omitted", "seed"}:
        update["observed_controls"] = changed
    with pytest.raises(ValueError, match=message):
        verify_process_execution(
            startup.model_copy(update=update),
            settings,
            "cpu",
            python_env=observe_python_env(),
        )


@pytest.mark.parametrize("global_precision", ("none", "ieee", "tf32"))
def test_simulated_cuda_precision_resolves_raw_none(global_precision: str) -> None:
    """Resolve cuDNN inheritance in simulated evidence with matching legacy flags."""
    observed = observe_runtime_controls("cpu")
    assert observed.numerical_settings is not None
    values = {
        **observed.numerical_settings,
        "fp32_precision": global_precision,
        "cuda_matmul_fp32_precision": "ieee",
        "mkldnn_matmul_fp32_precision": "ieee",
        "cudnn_fp32_precision": "none",
        "cudnn_conv_fp32_precision": "none",
        "cudnn_rnn_fp32_precision": "none",
        "cublas_workspace_config": ":4096:8",
        "cudnn_benchmark_limit": 10,
        "cublas_workspace_size": 32768,
        "cublaslt_workspace_size": 32768,
        "cuda_seed": 7,
    }
    observed = observed.model_copy(
        update={
            "backend": "cuda",
            "float32_matmul_precision": "highest",
            "cudnn_allow_tf32": False,
            "numerical_settings": values,
        }
    )
    settings = _settings_for(observed)
    settings = settings.model_copy(
        update={"precision": settings.precision.model_copy(update={"overrides": {}})}
    )
    if global_precision == "tf32":
        with pytest.raises(ValueError, match="effective cudnn_conv_fp32_precision"):
            verify_runtime_controls(observed, settings, "cuda")
    else:
        verify_runtime_controls(observed, settings, "cuda")


def test_unavailable_legacy_getter_keeps_modern_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Retain observed precision when a simulated legacy aggregate getter raises."""

    def unavailable() -> str:
        """Model the legacy getter's undefined modern-policy combination."""
        raise RuntimeError("legacy aggregate precision is unavailable")

    monkeypatch.setattr(torch, "get_float32_matmul_precision", unavailable)
    observed = observe_runtime_controls("cpu")
    assert observed.float32_matmul_precision is None
    assert observed.numerical_settings is not None
    assert "cuda_matmul_fp32_precision" in observed.numerical_settings


@pytest.mark.parametrize(
    ("name", "value", "message"),
    (
        *(
            (name, "unavailable", "lacks an available reading")
            for name in (
                "cuda_linalg_library",
                "cuda_blas_library",
                "cuda_matmul_allow_fp16_reduced_precision_reduction",
                "cuda_matmul_allow_bf16_reduced_precision_reduction",
                "sdp_flash",
                "sdp_math",
                "sdp_mem_efficient",
                "sdp_cudnn",
                "sdp_allow_fp16_bf16_reduction_math",
                "cudnn_enabled",
                "mkldnn_enabled",
                "mkldnn_deterministic",
                "opt_einsum_enabled",
                "nnpack_enabled",
                "quantized_engine",
                "fill_uninitialized_memory",
            )
        ),
        ("cuda_linalg_library", "invented", "unsupported value"),
        ("cuda_blas_library", "invented", "unsupported value"),
        ("opt_einsum_strategy", "invented", "unsupported value"),
        ("quantized_engine", "invented", "unsupported value"),
        ("fill_uninitialized_memory", 1, "invalid value type"),
        ("cuda_matmul_fp32_precision", "invented", "unsupported value"),
        ("cuda_matmul_fp32_precision", "bf16", "unsupported value"),
        ("cudnn_conv_fp32_precision", "bfx9", "unsupported value"),
        ("mkldnn_matmul_fp32_precision", "bfx9", "unsupported value"),
        ("default_dtype", "complex64", "unsupported value"),
        ("default_device", "invented", "unsupported value"),
        ("cpu_autocast_dtype", "invented", "unsupported value"),
        ("cuda_autocast_dtype", "invented", "unsupported value"),
        ("cudnn_benchmark_limit", -1, "invalid numeric range"),
        ("cpu_seed", -1, "invalid numeric range"),
        ("cpu_seed", 2**64, "invalid numeric range"),
    ),
)
def test_execution_rejects_jointly_invalid_supplemental_evidence(
    name: TorchNumericalSetting, value: bool | int | str, message: str
) -> None:
    """Reject invalid evidence even when entry and terminal maps agree exactly."""
    startup, settings, observed = _execution_startup()
    assert observed.numerical_settings is not None
    changed = observed.model_copy(
        update={"numerical_settings": {**observed.numerical_settings, name: value}}
    )
    assert startup.execution is not None
    startup = startup.model_copy(
        update={
            "observed_controls": changed,
            "execution": startup.execution.model_copy(
                update={"final_controls": changed}
            ),
        }
    )
    with pytest.raises(ValueError, match=message):
        verify_process_execution(
            startup, settings, "cpu", python_env=observe_python_env()
        )


def test_simulated_torch_26_cpu_evidence_preserves_explicit_unavailability() -> None:
    """Accept absent version-dependent APIs while retaining stable control values."""
    observed = observe_runtime_controls("cpu")
    assert observed.numerical_settings is not None
    values = dict(observed.numerical_settings)
    optional: set[TorchNumericalSetting] = {
        name for name in values if name.endswith("fp32_precision")
    }
    optional.update(
        {
            "cuda_matmul_allow_fp16_accumulation",
            "cuda_matmul_allow_fp16_reduced_precision_reduction_split_k",
            "cuda_matmul_allow_bf16_reduced_precision_reduction_split_k",
            "cudnn_benchmark_limit",
        }
    )
    for name in optional:
        values[name] = "unavailable"
    observed = observed.model_copy(
        update={"float32_matmul_precision": "highest", "numerical_settings": values}
    )
    settings = _settings_for(observed)
    verify_runtime_controls(
        observed, settings, "cpu", python_env=_environment_at_torch_version("2.6.0")
    )


def test_effective_mkldnn_precision_remains_bound_to_legacy_policy() -> None:
    """Reject a CPU matmul precision change hidden by a matching CUDA selector."""
    observed = observe_runtime_controls("cpu")
    settings = _settings_for(observed)
    assert observed.numerical_settings is not None
    wanted = settings.precision.float32_matmul_precision
    different = "tf32" if wanted == "highest" else "ieee"
    changed = observed.model_copy(
        update={
            "numerical_settings": {
                **observed.numerical_settings,
                "mkldnn_matmul_fp32_precision": different,
            }
        }
    )
    with pytest.raises(ValueError, match="effective mkldnn_matmul_fp32_precision"):
        verify_runtime_controls(changed, settings, "cpu")


@pytest.mark.parametrize(
    ("name", "value", "message"),
    (
        ("cublas_workspace_size", -1, "invalid numeric range"),
        ("cublaslt_workspace_size", -1, "invalid numeric range"),
        ("cublas_workspace_size", "unavailable", "lacks an available reading"),
        ("cublaslt_workspace_size", "unavailable", "lacks an available reading"),
        ("cuda_seed", -1, "invalid numeric range"),
        ("cuda_seed", 2**64, "invalid numeric range"),
        ("cudnn_benchmark_limit", "unavailable", "lacks an available reading"),
    ),
)
def test_simulated_cuda_rejects_invalid_numeric_evidence(
    name: TorchNumericalSetting, value: bool | int | str, message: str
) -> None:
    """Validate CUDA numeric boundaries independently of local GPU availability."""
    if name in {"cublas_workspace_size", "cublaslt_workspace_size"} and (
        value == "unavailable"
        and tuple(int(part) for part in torch.__version__.split(".", 2)[:2]) < (2, 15)
    ):
        pytest.skip("workspace availability regression requires Torch 2.15")
    observed = observe_runtime_controls("cpu")
    assert observed.numerical_settings is not None
    values = {
        **observed.numerical_settings,
        "cublas_workspace_config": ":4096:8",
        "cudnn_benchmark_limit": 10,
        "cublas_workspace_size": 32768,
        "cublaslt_workspace_size": 32768,
        "cuda_seed": 7,
    }
    observed = observed.model_copy(
        update={"backend": "cuda", "numerical_settings": values}
    )
    settings = _settings_for(observed)
    environment = observe_python_env()
    verify_runtime_controls(observed, settings, "cuda", python_env=environment)
    changed = observed.model_copy(
        update={"numerical_settings": {**values, name: value}}
    )
    with pytest.raises(ValueError, match=message):
        verify_runtime_controls(changed, settings, "cuda", python_env=environment)


def test_modern_policy_requires_matmul_evidence_with_undefined_legacy_getter() -> None:
    """Require effective matmul readings when modern initialization owns precision."""
    startup, settings, observed = _execution_startup()
    assert observed.numerical_settings is not None
    values = {
        name: "unavailable" if name.endswith("fp32_precision") else value
        for name, value in observed.numerical_settings.items()
    }
    values["mkldnn_conv_fp32_precision"] = "ieee"
    settings = settings.model_copy(
        update={
            "precision": settings.precision.model_copy(
                update={"overrides": {"mkldnn_conv_fp32_precision": "ieee"}}
            )
        }
    )
    changed = observed.model_copy(
        update={"float32_matmul_precision": None, "numerical_settings": values}
    )
    assert startup.execution is not None
    startup = startup.model_copy(
        update={
            "reproducibility": settings,
            "observed_controls": changed,
            "execution": startup.execution.model_copy(
                update={"final_controls": changed}
            ),
        }
    )
    with pytest.raises(
        ValueError, match="lacks an available reading|requires a reading"
    ):
        verify_process_execution(
            startup, settings, "cpu", python_env=observe_python_env()
        )


def test_numerical_settings_accept_the_explicit_cpu_zero_device_alias() -> None:
    """Preserve the equivalent CPU device spelling in structured evidence."""
    observed = observe_runtime_controls("cpu")
    settings = _settings_for(observed)
    assert observed.numerical_settings is not None
    changed = observed.model_copy(
        update={
            "numerical_settings": {
                **observed.numerical_settings,
                "default_device": "cpu:0",
            }
        }
    )
    verify_runtime_controls(changed, settings, "cpu")


def _environment_at_torch_version(version: str) -> PythonEnvSpec:
    """Keep installed dependencies while simulating one recorded Torch release."""
    environment = observe_python_env()
    return environment.model_copy(
        update={
            "distributions": tuple(
                item.model_copy(update={"version": version})
                if item.name == "torch"
                else item
                for item in environment.distributions
            )
        }
    )


@pytest.mark.parametrize(
    "name",
    (
        *(
            name
            for name in get_args(TorchNumericalSetting)
            if name.endswith("fp32_precision")
        ),
        "cuda_matmul_allow_fp16_accumulation",
        "cuda_matmul_allow_fp16_reduced_precision_reduction_split_k",
        "cuda_matmul_allow_bf16_reduced_precision_reduction_split_k",
    ),
)
def test_frozen_modern_torch_rejects_joint_unavailable_api_evidence(
    name: TorchNumericalSetting,
) -> None:
    """Require APIs present in the recorded release even when both maps omit them."""
    startup, settings, observed = _execution_startup()
    assert observed.numerical_settings is not None
    if observed.numerical_settings[name] == "unavailable":
        pytest.skip("this regression requires the installed modern Torch API")
    changed = observed.model_copy(
        update={
            "numerical_settings": {**observed.numerical_settings, name: "unavailable"}
        }
    )
    assert startup.execution is not None
    startup = startup.model_copy(
        update={
            "observed_controls": changed,
            "execution": startup.execution.model_copy(
                update={"final_controls": changed}
            ),
        }
    )
    with pytest.raises(ValueError, match=f"{name} lacks an available reading"):
        verify_process_execution(
            startup,
            settings,
            "cpu",
            python_env=_environment_at_torch_version("2.15.0"),
        )


@pytest.mark.parametrize("version", ("2.8.0", "2.9.0"))
def test_fp32_api_availability_begins_with_the_recorded_torch_29_release(
    version: str,
) -> None:
    """Apply the documented API introduction boundary without importing that release."""
    observed = observe_runtime_controls("cpu")
    assert observed.numerical_settings is not None
    values = dict(observed.numerical_settings)
    for name in values:
        if name.endswith("fp32_precision"):
            values[name] = "unavailable"
    values["cuda_matmul_allow_fp16_accumulation"] = "unavailable"
    observed = observed.model_copy(
        update={"float32_matmul_precision": "highest", "numerical_settings": values}
    )
    settings = _settings_for(observed)
    environment = _environment_at_torch_version(version)
    if version == "2.8.0":
        verify_runtime_controls(observed, settings, "cpu", python_env=environment)
    else:
        with pytest.raises(ValueError, match="lacks an available reading"):
            verify_runtime_controls(observed, settings, "cpu", python_env=environment)


@pytest.mark.parametrize("defect", ("enabled", "dtype", "cache"))
def test_execution_rejects_inconsistent_selected_autocast_evidence(defect: str) -> None:
    """Bind duplicate autocast readings and its required live weight-cache policy."""
    startup, settings, observed = _execution_startup()
    assert observed.numerical_settings is not None
    values = dict(observed.numerical_settings)
    primary: dict[str, object] = {}
    if defect == "enabled":
        values["cpu_autocast_enabled"] = not observed.autocast_enabled
        message = "autocast readings disagree"
    else:
        primary = {"autocast_enabled": True, "autocast_dtype": "bfloat16"}
        settings = settings.model_copy(
            update={"precision": settings.precision.model_copy(update=primary)}
        )
        values["cpu_autocast_enabled"] = True
        values["cpu_autocast_dtype"] = "float16" if defect == "dtype" else "bfloat16"
        values["autocast_cache_enabled"] = defect == "cache"
        message = (
            "autocast readings disagree" if defect == "dtype" else "disabled cache"
        )
    changed = observed.model_copy(update={**primary, "numerical_settings": values})
    assert startup.execution is not None
    startup = startup.model_copy(
        update={
            "reproducibility": settings,
            "observed_controls": changed,
            "execution": startup.execution.model_copy(
                update={"final_controls": changed}
            ),
        }
    )
    with pytest.raises(ValueError, match=message):
        verify_process_execution(
            startup, settings, "cpu", python_env=observe_python_env()
        )


@pytest.mark.parametrize("defect", (None, "enabled", "strategy"))
def test_opt_einsum_absence_binds_to_recorded_distributions(defect: str | None) -> None:
    """Require the disabled fallback and explicit absent strategy without opt-einsum."""
    startup, settings, observed = _execution_startup()
    environment = observe_python_env()
    environment = environment.model_copy(
        update={
            "distributions": tuple(
                item for item in environment.distributions if item.name != "opt-einsum"
            )
        }
    )
    assert observed.numerical_settings is not None
    values = {
        **observed.numerical_settings,
        "opt_einsum_enabled": defect == "enabled",
        "opt_einsum_strategy": "auto" if defect == "strategy" else "unavailable",
    }
    changed = observed.model_copy(update={"numerical_settings": values})
    assert startup.execution is not None
    startup = startup.model_copy(
        update={
            "observed_controls": changed,
            "execution": startup.execution.model_copy(
                update={"final_controls": changed}
            ),
        }
    )
    if defect is None:
        verify_process_execution(startup, settings, "cpu", python_env=environment)
    else:
        with pytest.raises(ValueError, match="differs from installed distributions"):
            verify_process_execution(startup, settings, "cpu", python_env=environment)


def test_cpu_execution_rejects_a_declared_cuda_default_device() -> None:
    """Bind the device to its compute policy even when a matching override exists."""
    startup, settings, observed = _execution_startup()
    assert observed.numerical_settings is not None
    settings = settings.model_copy(
        update={
            "precision": settings.precision.model_copy(
                update={
                    "overrides": {
                        **settings.precision.overrides,
                        "default_device": "cuda:0",
                    }
                }
            )
        }
    )
    changed = observed.model_copy(
        update={
            "numerical_settings": {
                **observed.numerical_settings,
                "default_device": "cuda:0",
            }
        }
    )
    assert startup.execution is not None
    startup = startup.model_copy(
        update={
            "reproducibility": settings,
            "observed_controls": changed,
            "execution": startup.execution.model_copy(
                update={"final_controls": changed}
            ),
        }
    )
    with pytest.raises(ValueError, match="CPU execution requires a CPU default device"):
        verify_process_execution(
            startup, settings, "cpu", python_env=observe_python_env()
        )


@pytest.mark.parametrize(
    ("overrides", "expected"),
    (
        (
            {"fp32_precision": "ieee"},
            {
                "cuda_matmul_fp32_precision": "ieee",
                "mkldnn_matmul_fp32_precision": "ieee",
            },
        ),
        (
            {"fp32_precision": "tf32", "cuda_matmul_fp32_precision": "none"},
            {
                "cuda_matmul_fp32_precision": "tf32",
                "mkldnn_matmul_fp32_precision": "tf32",
            },
        ),
        (
            {"fp32_precision": "ieee", "mkldnn_fp32_precision": "bf16"},
            {
                "fp32_precision": "ieee",
                "cuda_matmul_fp32_precision": "ieee",
                "mkldnn_fp32_precision": "bf16",
                "mkldnn_matmul_fp32_precision": "bf16",
            },
        ),
        (
            {
                "fp32_precision": "ieee",
                "cudnn_fp32_precision": "tf32",
                "cuda_matmul_fp32_precision": "ieee",
                "cudnn_rnn_fp32_precision": "ieee",
            },
            {
                "cuda_matmul_fp32_precision": "ieee",
                "cudnn_conv_fp32_precision": "tf32",
                "cudnn_rnn_fp32_precision": "ieee",
            },
        ),
        (
            {"fp32_precision": "bf16"},
            {
                "cuda_matmul_fp32_precision": "none",
                "cudnn_conv_fp32_precision": "none",
                "mkldnn_matmul_fp32_precision": "bf16",
            },
        ),
        (
            {"cuda_matmul_fp32_precision": "none"},
            {"cuda_matmul_fp32_precision": "ieee"},
        ),
        (
            {"mkldnn_fp32_precision": "none"},
            {"fp32_precision": "ieee", "mkldnn_matmul_fp32_precision": "ieee"},
        ),
        ({}, {}),
    ),
)
def test_fresh_precision_hierarchy_clears_inherited_environment_choices(
    overrides: dict[TorchNumericalSetting, str], expected: dict[str, str]
) -> None:
    """Resolve explicit parent/child choices after clearing inherited TF32 state."""
    if overrides and observe_settings("cpu")["fp32_precision"] == "unavailable":
        pytest.skip("modern precision hierarchy requires the installed public API")
    program = """
import json
import sys
import torch
from viper._torch_settings import observe_settings
from viper._verification.runtime import verify_runtime_controls
from viper.runtime import (
    apply_reproducibility, observe_python_env, observe_runtime_controls,
    resolve_execution_policy,
)
before = observe_settings("cpu")
calls = []
legacy = torch.set_float32_matmul_precision
def record_legacy(value):
    calls.append(value)
    return legacy(value)
torch.set_float32_matmul_precision = record_legacy
_, settings = resolve_execution_policy()
settings = settings.model_copy(update={
    "precision": settings.precision.model_copy(update={
        "overrides": json.loads(sys.argv[1]),
    }),
})
apply_reproducibility(7, settings)
observed = observe_runtime_controls("cpu")
verify_runtime_controls(observed, settings, "cpu", python_env=observe_python_env())
print(json.dumps({
    "before": before["cuda_matmul_fp32_precision"],
    "controls": observed.numerical_settings,
    "legacy_calls": calls,
    "legacy_precision": observed.float32_matmul_precision,
}))
"""
    completed = _subprocess.run(
        (sys.executable, "-c", program, json.dumps(overrides)),
        env={**os.environ, "TORCH_ALLOW_TF32_CUBLAS_OVERRIDE": "1"},
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    )
    result = json.loads(completed.stdout)
    if overrides:
        assert result["before"] == "tf32"
        assert result["legacy_calls"] == []
    else:
        assert result["legacy_calls"] == ["highest"]
        assert result["legacy_precision"] == "highest"
    for name, value in expected.items():
        assert result["controls"][name] == value


def test_declared_global_precision_rejects_a_shadowing_child_reading() -> None:
    """Reject the inherited TF32 child even when both complete receipts agree."""
    startup, settings, observed = _execution_startup()
    assert observed.numerical_settings is not None
    values = {
        name: "ieee" if name.endswith("fp32_precision") else value
        for name, value in observed.numerical_settings.items()
    }
    values["cuda_matmul_fp32_precision"] = "tf32"
    settings = settings.model_copy(
        update={
            "precision": settings.precision.model_copy(
                update={"overrides": {"fp32_precision": "ieee"}}
            )
        }
    )
    changed = observed.model_copy(update={"numerical_settings": values})
    assert startup.execution is not None
    startup = startup.model_copy(
        update={
            "reproducibility": settings,
            "observed_controls": changed,
            "execution": startup.execution.model_copy(
                update={"final_controls": changed}
            ),
        }
    )
    with pytest.raises(
        ValueError, match="effective cuda_matmul_fp32_precision differs"
    ):
        verify_process_execution(
            startup, settings, "cpu", python_env=observe_python_env()
        )
