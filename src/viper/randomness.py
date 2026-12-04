"""Capture and restore Python, NumPy, PyTorch, and optional JAX randomness."""

from __future__ import annotations

import random
from collections.abc import Mapping, MutableMapping
from typing import TYPE_CHECKING, Annotated, Any, Literal, cast

import numpy as np
from pydantic import Field, model_validator

from ._framework import jax_module, torch_runtime
from ._schema import ProtocolModel, RNGSeed
from .ids import HumanId

if TYPE_CHECKING:
    from jax import Array as JaxKey
    from numpy.random._pcg64 import _PCG64State
else:
    JaxKey = Any

JaxPRNGImplementation = Literal["threefry2x32", "rbg", "unsafe_rbg"]


class PythonRNGState(ProtocolModel):
    """Serializable state returned by Python's global random generator."""

    version: int = Field(ge=0)
    internal_state: tuple[int, ...] = Field(min_length=1)
    gaussian_cache: float | None

    @model_validator(mode="after")
    def validate_restorable(self) -> PythonRNGState:
        """Require a Python random state accepted by the runtime."""
        try:
            random.Random(0).setstate(
                (self.version, self.internal_state, self.gaussian_cache)
            )
        except (ValueError, TypeError, OverflowError) as exc:
            raise ValueError("invalid Python RNG state") from exc
        return self


UInt32 = Annotated[int, Field(ge=0, lt=2**32)]


UInt128 = Annotated[int, Field(ge=0, lt=2**128)]


class PCG64InternalState(ProtocolModel):
    """The 128-bit state and stream increment of one PCG64 generator."""

    state: UInt128
    inc: UInt128


class PCG64GeneratorState(ProtocolModel):
    """Complete state required to restore one NumPy PCG64 generator."""

    bit_generator: Literal["PCG64"] = "PCG64"
    state: PCG64InternalState
    has_uint32: Literal[0, 1]
    uinteger: UInt32


class LegacyNumPyRNGState(ProtocolModel):
    """Complete state required to restore NumPy's global MT19937 generator."""

    bit_generator: Literal["MT19937"] = "MT19937"
    keys: tuple[UInt32, ...] = Field(min_length=624, max_length=624)
    position: int = Field(ge=0, le=624)
    has_gaussian: Literal[0, 1]
    cached_gaussian: float = Field(allow_inf_nan=False)


class NumPyRNGState(ProtocolModel):
    """Named PCG64 states and the optional legacy global NumPy state."""

    generators: dict[HumanId, PCG64GeneratorState]
    legacy_global: LegacyNumPyRNGState | None


class JaxKeyState(ProtocolModel):
    """Serialize one scalar typed JAX random key."""

    implementation: JaxPRNGImplementation
    words: tuple[UInt32, ...]

    @model_validator(mode="after")
    def validate_word_count(self) -> JaxKeyState:
        """Match the key word count to its selected implementation."""
        expected = 2 if self.implementation == "threefry2x32" else 4
        if len(self.words) != expected:
            raise ValueError("JAX key word count differs from its implementation")
        return self


def initialize_jax_keys(
    seed: RNGSeed, implementations: Mapping[str, JaxPRNGImplementation]
) -> dict[str, JaxKey]:
    """Initialize the named scalar keys declared by a run."""
    if not implementations:
        return {}
    jax = jax_module()
    return {
        name: jax.random.key(seed, impl=implementation)
        for name, implementation in sorted(implementations.items())
    }


def capture_jax_key(key: JaxKey) -> JaxKeyState:
    """Record a scalar typed key's implementation and unsigned words."""
    jax = jax_module()
    if key.shape != () or not jax.dtypes.issubdtype(key.dtype, jax.dtypes.prng_key):
        raise ValueError("JAX randomness requires a scalar typed key")
    implementation = str(jax.random.key_impl(key))
    implementation = {"fry": "threefry2x32", "urbg": "unsafe_rbg"}.get(
        implementation, implementation
    )
    return JaxKeyState.model_validate(
        {
            "implementation": implementation,
            "words": tuple(int(word) for word in jax.random.key_data(key).tolist()),
        }
    )


def restore_jax_key(state: JaxKeyState) -> JaxKey:
    """Reconstruct a typed key at its saved position in the random sequence."""
    return jax_module().random.wrap_key_data(
        np.asarray(state.words, dtype=np.uint32), impl=state.implementation
    )


class MainProcessRNGState(ProtocolModel):
    """Generator states owned by the main training process."""

    python: PythonRNGState
    numpy: NumPyRNGState
    torch_cpu: bytes | None = Field(
        default=None, min_length=1, exclude_if=lambda value: value is None
    )
    torch_cuda: tuple[bytes, ...]
    jax_keys: dict[HumanId, JaxKeyState] = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )

    @model_validator(mode="after")
    def validate_torch_state(self) -> MainProcessRNGState:
        """Reject CUDA RNG state without a CPU Torch generator."""
        if self.torch_cpu is None and self.torch_cuda:
            raise ValueError("Torch CUDA state requires Torch CPU state")
        return self


def capture_pcg64_generator(
    generator: np.random.Generator,
) -> PCG64GeneratorState:
    """Capture one named PCG64 generator."""
    if not isinstance(generator.bit_generator, np.random.PCG64):
        raise ValueError("named NumPy generators must use PCG64")

    return PCG64GeneratorState.model_validate(generator.bit_generator.state)


def restore_pcg64_generator(
    saved: PCG64GeneratorState,
    generator: np.random.Generator,
) -> None:
    """Restore one named PCG64 generator."""
    if not isinstance(generator.bit_generator, np.random.PCG64):
        raise ValueError("named NumPy generators must use PCG64")

    generator.bit_generator.state = cast("_PCG64State", saved.model_dump(mode="python"))


def capture_legacy_numpy_state() -> LegacyNumPyRNGState:
    """Capture NumPy's legacy global MT19937 state."""
    (
        bit_generator,
        keys,
        position,
        has_gaussian,
        cached_gaussian,
    ) = np.random.get_state(legacy=True)

    if bit_generator != "MT19937":
        raise ValueError("legacy NumPy global state must use MT19937")

    return LegacyNumPyRNGState(
        bit_generator="MT19937",
        keys=tuple(int(value) for value in keys),
        position=int(position),
        has_gaussian=1 if int(has_gaussian) == 1 else 0,
        cached_gaussian=float(cached_gaussian),
    )


def restore_legacy_numpy_state(state: LegacyNumPyRNGState) -> None:
    """Restore NumPy's legacy global MT19937 state."""
    np.random.set_state(
        (
            state.bit_generator,
            np.asarray(state.keys, dtype=np.uint32),
            state.position,
            state.has_gaussian,
            state.cached_gaussian,
        )
    )


def capture_main_process_rng(
    numpy_generators: Mapping[str, np.random.Generator],
    *,
    capture_legacy_global: bool,
    capture_torch: bool = True,
    jax_keys: Mapping[str, JaxKey] | None = None,
) -> MainProcessRNGState:
    """Capture the main process generator states."""
    python_version, python_internal, python_gaussian = random.getstate()

    torch_cpu, torch_cuda = (
        torch_runtime().capture_rng() if capture_torch else (None, ())
    )
    return MainProcessRNGState(
        python=PythonRNGState(
            version=python_version,
            internal_state=tuple(int(value) for value in python_internal),
            gaussian_cache=python_gaussian,
        ),
        numpy=NumPyRNGState(
            generators={
                generator_id: capture_pcg64_generator(generator)
                for generator_id, generator in numpy_generators.items()
            },
            legacy_global=(
                capture_legacy_numpy_state() if capture_legacy_global else None
            ),
        ),
        jax_keys={name: capture_jax_key(key) for name, key in (jax_keys or {}).items()},
        torch_cpu=torch_cpu,
        torch_cuda=torch_cuda,
    )


def restore_main_process_rng(
    state: MainProcessRNGState,
    numpy_generators: Mapping[str, np.random.Generator],
    *,
    jax_keys: MutableMapping[str, JaxKey] | None = None,
) -> None:
    """Restore generators and replace explicit JAX keys in the supplied mapping."""
    framework = torch_runtime() if state.torch_cpu is not None else None

    if set(state.jax_keys) != set(jax_keys or {}):
        raise ValueError("saved JAX key names do not match the supplied keys")
    restored_keys = {}
    if jax_keys is not None:
        for name, saved in state.jax_keys.items():
            if capture_jax_key(jax_keys[name]).implementation != saved.implementation:
                raise ValueError("saved JAX key implementation differs")
            restored_keys[name] = restore_jax_key(saved)

    saved_names = set(state.numpy.generators)
    supplied_names = set(numpy_generators)

    if saved_names != supplied_names:
        raise ValueError(
            "saved NumPy generator names do not match the supplied generators"
        )

    random.setstate(
        (
            state.python.version,
            state.python.internal_state,
            state.python.gaussian_cache,
        )
    )

    for generator_id, saved_generator in state.numpy.generators.items():
        restore_pcg64_generator(
            saved_generator,
            numpy_generators[generator_id],
        )

    if state.numpy.legacy_global is not None:
        restore_legacy_numpy_state(state.numpy.legacy_global)

    if framework is not None and state.torch_cpu is not None:
        framework.restore_rng(state.torch_cpu, state.torch_cuda)
    if jax_keys is not None:
        jax_keys.update(restored_keys)
