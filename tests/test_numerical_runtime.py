"""Exercise numerical enforcement at actual framework and mutation boundaries."""

from __future__ import annotations

import atexit
import functools
import importlib
import operator
import os
import random
import sys
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from dataclasses import dataclass
from typing import Any

import numpy as np
import pytest
import torch

from viper._numerical_runtime import numerical_execution
from viper.randomness import capture_main_process_rng, restore_main_process_rng
from viper.runtime import (
    CUDA_NUMERICAL_OVERRIDES,
    NumPyRandomnessSpec,
    NumPyReproducibilitySpec,
    NumPyRuntimeControlsReceipt,
    ProcessStartupReceipt,
    apply_reproducibility,
    observe_process_startup,
    observe_runtime_controls,
    resolve_execution_policy,
)


def _startup(*, numpy: bool = False) -> ProcessStartupReceipt:
    """Build an actual control snapshot for a focused invocation-level observer."""
    settings = (
        NumPyReproducibilitySpec() if numpy else resolve_execution_policy("relaxed")[1]
    )
    controls = (
        NumPyRuntimeControlsReceipt() if numpy else observe_runtime_controls("cpu")
    )
    return ProcessStartupReceipt(
        env={}, observed_controls=controls, reproducibility=settings, generators=()
    )


def test_seeded_draws_keep_advancing_and_return_complete_evidence() -> None:
    """Allow ordinary stream consumption and issue execution evidence afterward."""
    torch.manual_seed(7)
    with numerical_execution(_startup()) as observation:
        first = torch.rand(8)
        second = torch.rand(8)
        assert not torch.equal(first, second)
    receipt = observation.receipt().execution
    assert receipt is not None
    assert receipt.mechanism == "python-monitoring-v1"
    assert receipt.framework == "torch"
    assert receipt.control_checks >= 4


def test_numpy_policy_allows_torch_imports_and_numpy_work() -> None:
    """Separate library imports from numerical operations in another framework."""
    with numerical_execution(_startup(numpy=True)) as observation:
        importlib.import_module("torch")
        importlib.import_module("torch.nn")
        assert float(np.arange(4).sum()) == 6.0
    assert observation.receipt().execution is not None


def test_numpy_policy_rejects_torch_cpu_work() -> None:
    """Require Torch controls for a CPU operation using an existing tensor."""
    values = torch.ones(4)
    with pytest.raises(RuntimeError, match="execution.framework: torch numerical"):
        with numerical_execution(_startup(numpy=True)):
            values.sum()


def _change_dtype() -> None:
    """Use and restore a changed default dtype."""
    original = torch.get_default_dtype()
    try:
        torch.set_default_dtype(torch.float64)
        torch.ones(4)
    finally:
        torch.set_default_dtype(original)


def _change_precision() -> None:
    """Use and restore the installed modern CUDA matmul precision setting."""
    if not hasattr(torch.backends.cuda.matmul, "fp32_precision"):
        pytest.skip("installed Torch lacks the modern precision API")
    original = torch.backends.cuda.matmul.fp32_precision
    try:
        torch.backends.cuda.matmul.fp32_precision = "tf32"
        torch.ones(4)
    finally:
        torch.backends.cuda.matmul.fp32_precision = original


def _change_linalg() -> None:
    """Use and restore the CUDA linear-algebra library preference."""
    original = torch.backends.cuda.preferred_linalg_library()
    try:
        torch.backends.cuda.preferred_linalg_library("cusolver")
        torch.ones(4)
    finally:
        torch.backends.cuda.preferred_linalg_library(original)


def _change_reduction() -> None:
    """Use and restore the reduced-precision accumulation setting."""
    original = torch.backends.cuda.matmul.allow_fp16_reduced_precision_reduction
    try:
        torch.backends.cuda.matmul.allow_fp16_reduced_precision_reduction = not original
        torch.ones(4)
    finally:
        torch.backends.cuda.matmul.allow_fp16_reduced_precision_reduction = original


def _change_autocast() -> None:
    """Use a nested CPU autocast context and restore its outer settings."""
    values = torch.eye(2)
    with torch.autocast("cpu", dtype=torch.bfloat16):
        values @ values


@pytest.mark.parametrize(
    "mutate",
    (
        _change_dtype,
        _change_precision,
        _change_linalg,
        _change_reduction,
        _change_autocast,
    ),
)
def test_temporary_policy_changes_remain_rejected(mutate: Callable[[], None]) -> None:
    """Keep a violation after the caller restores entry values and catches errors."""
    with pytest.raises(RuntimeError, match="execution.runtime: controls changed"):
        with numerical_execution(_startup()):
            try:
                mutate()
            except RuntimeError:
                pass


@pytest.mark.parametrize(
    "adapter", ("direct", "partial", "unbound_partial", "map", "methodcaller")
)
def test_same_seed_reset_requires_the_declared_policy(adapter: str) -> None:
    """Reject reseeding through Python calls and common native callable adapters."""
    torch.manual_seed(7)
    with pytest.raises(RuntimeError, match="execution.runtime:"):
        with numerical_execution(_startup()):
            torch.rand(4)
            if adapter == "direct":
                torch.manual_seed(7)
            elif adapter == "partial":
                functools.partial(torch.default_generator.manual_seed, 7)()
            elif adapter == "unbound_partial":
                functools.partial(
                    torch.Generator.manual_seed, torch.default_generator, 7
                )()
            elif adapter == "map":
                list(map(torch.default_generator.manual_seed, [7]))
            else:
                operator.methodcaller("manual_seed", 7)(torch.default_generator)


@pytest.mark.parametrize("seed", (np.random.seed, random.seed))
def test_numpy_and_python_seed_replacement_is_observed(
    seed: Callable[[int], Any],
) -> None:
    """Observe the Cython NumPy seed API and Python's bound default generator."""
    with pytest.raises(RuntimeError, match="execution.runtime: RNG reseeding"):
        with numerical_execution(_startup(numpy=True)):
            seed(7)


def test_existing_python_worker_thread_requires_its_own_execution() -> None:
    """Reject numerical work submitted to a pool that predates observation."""
    with ThreadPoolExecutor(max_workers=1) as executor:
        executor.submit(lambda: None).result()
        with pytest.raises(RuntimeError, match="Python threads"):
            with numerical_execution(_startup()):
                executor.submit(lambda: torch.ones(4).sum()).result()


def test_failed_scope_cannot_supply_success_evidence() -> None:
    """Require completed observation before publishing its receipt."""
    observation = numerical_execution(_startup())
    with pytest.raises(ValueError, match="scientific failure"):
        with observation:
            raise ValueError("scientific failure")
    with pytest.raises(RuntimeError, match="successful enforcement evidence"):
        observation.receipt()


def test_fullgraph_compilation_preserves_one_compiled_graph() -> None:
    """Keep a supported compiled graph reusable while monitoring its policy."""
    dispatch_module = importlib.import_module("torch.utils._python_dispatch")
    if not hasattr(dispatch_module.TorchDispatchMode, "ignore_compile_internals"):
        pytest.skip("installed Torch lacks the supported dispatch compile hook")
    graphs: list[Any] = []

    def backend(graph: Any, inputs: Any) -> Any:
        """Count compilation independently of the observer's control checks."""
        del inputs
        graphs.append(graph)
        return graph.forward

    def scientific(values: torch.Tensor) -> torch.Tensor:
        """Run a fixed elementwise graph for compilation acceptance."""
        return values.sin().cos()

    compiled = torch.compile(scientific, backend=backend, fullgraph=True)
    values = torch.ones(8)
    with numerical_execution(_startup()) as observation:
        for _ in range(3):
            compiled(values)
    assert len(graphs) == 1
    assert observation.receipt().execution is not None


def test_unavailable_monitoring_fails_before_invocation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fail clearly when the interpreter lacks the required observation API."""
    observation = numerical_execution(_startup())
    monkeypatch.setattr(observation, "monitoring", None)
    with pytest.raises(RuntimeError, match="CPython 3.12"):
        with observation:
            raise AssertionError("scientific code ran before enforcement")
    assert sys.getprofile() is None


def _numpy_startup() -> tuple[ProcessStartupReceipt, dict[str, np.random.Generator]]:
    """Initialize two independently named streams with equal startup hashes."""
    settings = NumPyReproducibilitySpec(
        numpy_randomness=NumPyRandomnessSpec(
            generators={"first": "PCG64", "second": "PCG64"},
            capture_legacy_global=True,
        )
    )
    initialized = apply_reproducibility(7, settings)
    return observe_process_startup(
        initialized, settings, "cpu"
    ), initialized.numpy_generators


def test_named_numpy_streams_advance_independently() -> None:
    """Retain two generator identities even when their initial state hashes agree."""
    startup, generators = _numpy_startup()
    with numerical_execution(startup, numpy_generators=generators) as observation:
        left = generators["first"].random(4)
        right = generators["second"].random(4)
        assert np.array_equal(left, right)
        generators["first"].normal(size=4)
        np.random.random(4)
        try:
            generators["first"].choice(0)
        except ValueError:
            pass
    assert observation.receipt().execution is not None


@pytest.mark.parametrize("after_draw", (False, True))
def test_numpy_state_assignment_before_a_draw_is_rejected(after_draw: bool) -> None:
    """Detect raw BitGenerator.state replacement before the first or a later draw."""
    startup, generators = _numpy_startup()
    generator = generators["first"]
    alternative = np.random.PCG64(99).state
    with pytest.raises(RuntimeError, match="execution.runtime: NumPy generator"):
        with numerical_execution(startup, numpy_generators=generators):
            if after_draw:
                generator.random(4)
            original = generator.bit_generator.state
            generator.bit_generator.state = alternative
            generator.random(4)
            generator.bit_generator.state = original


def test_numpy_terminal_state_assignment_is_rejected() -> None:
    """Reject a direct state replacement after the stream's final observed draw."""
    startup, generators = _numpy_startup()
    generator = generators["first"]
    with pytest.raises(RuntimeError, match="outside an observed draw"):
        with numerical_execution(startup, numpy_generators=generators):
            generator.random(4)
            generator.bit_generator.state = np.random.PCG64(99).state


def test_numerical_monitor_changes_remain_sticky() -> None:
    """Reject a disabled and restored observation slot before issuing evidence."""
    observation = numerical_execution(_startup())
    with pytest.raises(RuntimeError, match="observer was altered"):
        with observation:
            assert observation.tool_id is not None
            sys.monitoring.set_events(observation.tool_id, 0)
            sys.monitoring.set_events(observation.tool_id, observation.event_mask)


def test_existing_monitoring_tool_keeps_its_ownership() -> None:
    """Use another free monitoring slot while preserving an existing tool."""
    tool_id = next(
        index for index in range(6) if sys.monitoring.get_tool(index) is None
    )
    sys.monitoring.use_tool_id(tool_id, "numerical-test-existing-tool")
    try:
        with numerical_execution(_startup()) as observation:
            torch.ones(2)
        assert observation.receipt().execution is not None
        assert sys.monitoring.get_tool(tool_id) == "numerical-test-existing-tool"
    finally:
        sys.monitoring.free_tool_id(tool_id)


def test_native_torch_pool_target_requires_its_own_execution() -> None:
    """Observe a native Torch target called directly by an existing thread pool."""
    with ThreadPoolExecutor(max_workers=1) as executor:
        executor.submit(lambda: None).result()
        with pytest.raises(RuntimeError, match="Python threads"):
            with numerical_execution(_startup(numpy=True)):
                executor.submit(torch.ones, 4).result()


def test_entry_failure_releases_monitoring_and_dispatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Release acquired state when callback registration fails during entry."""
    observation = numerical_execution(_startup())
    previous = tuple(sys.monitoring.get_tool(index) for index in range(6))
    register = sys.monitoring.register_callback
    calls = 0

    def reject_second(tool_id: int, event: int, callback: Any) -> Any:
        """Inject one registration error while allowing cleanup registrations."""
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("injected callback registration failure")
        return register(tool_id, event, callback)

    monkeypatch.setattr(sys.monitoring, "register_callback", reject_second)
    with pytest.raises(RuntimeError, match="injected callback"):
        with observation:
            raise AssertionError("scientific code ran during failed entry")
    assert tuple(sys.monitoring.get_tool(index) for index in range(6)) == previous
    assert torch.ones(1).item() == 1


def test_numpy_checkpoint_restoration_preserves_the_observed_stream_contract() -> None:
    """Allow the existing checkpoint owner to restore named and legacy streams."""
    startup, generators = _numpy_startup()
    with numerical_execution(startup, numpy_generators=generators) as observation:
        generators["first"].random(3)
        checkpoint = capture_main_process_rng(
            generators, capture_legacy_global=True, capture_torch=False
        )
        expected = generators["first"].random(3)
        expected_legacy = np.random.random(3)
        restore_main_process_rng(checkpoint, generators)
        assert np.array_equal(expected, generators["first"].random(3))
        assert np.array_equal(expected_legacy, np.random.random(3))
    assert observation.receipt().execution is not None


def test_undeclared_numpy_generator_requires_initialization_evidence() -> None:
    """Reject a new entropy-backed generator before accepting its output."""
    with pytest.raises(RuntimeError, match="NumPy generator requires"):
        with numerical_execution(_startup(numpy=True)):
            np.random.default_rng().random(3)


def test_completed_observer_supports_exactly_one_invocation() -> None:
    """Keep an earlier successful receipt separate from another execution scope."""
    observation = numerical_execution(_startup())
    with observation:
        torch.ones(2)
    with pytest.raises(RuntimeError, match="one invocation"):
        with observation:
            torch.ones(2)


def test_named_numpy_binding_requires_the_initialized_objects() -> None:
    """Require the initializer's named mapping before entering scientific code."""
    startup, _ = _numpy_startup()
    with pytest.raises(RuntimeError, match="initialized object bindings"):
        numerical_execution(startup)


def test_numpy_clone_cannot_borrow_a_declared_initial_state() -> None:
    """Reject another object whose initial state equals a declared stream."""
    startup, generators = _numpy_startup()
    clone = np.random.default_rng(7)
    with pytest.raises(RuntimeError, match="declared initialization"):
        with numerical_execution(startup, numpy_generators=generators):
            clone.random(2)


def test_named_numpy_raw_draws_advance_the_registered_stream() -> None:
    """Observe ordinary BitGenerator draws through the initialized stream owner."""
    startup, generators = _numpy_startup()
    with numerical_execution(startup, numpy_generators=generators) as observation:
        generators["first"].bit_generator.random_raw(2)
        generators["first"].random(2)
    assert observation.receipt().execution is not None


def test_numpy_raw_draw_cannot_hide_a_changed_and_restored_seed() -> None:
    """Reject alternate-state raw draws even when the original state is restored."""
    startup, generators = _numpy_startup()
    bit_generator = generators["first"].bit_generator
    alternate = np.random.PCG64(99).state
    with pytest.raises(RuntimeError, match="outside an observed draw"):
        with numerical_execution(startup, numpy_generators=generators):
            original = bit_generator.state
            bit_generator.state = alternate
            bit_generator.random_raw(2)
            bit_generator.state = original


def test_numpy_bit_generator_advance_requires_a_declared_policy() -> None:
    """Reject explicit stream-position mutation through the BitGenerator API."""
    startup, generators = _numpy_startup()
    with pytest.raises(RuntimeError, match="RNG reseeding"):
        with numerical_execution(startup, numpy_generators=generators):
            bit_generator = generators["first"].bit_generator
            assert isinstance(bit_generator, np.random.PCG64)
            bit_generator.advance(2)


def test_legacy_dispatch_compile_hook_requires_clear_rejection() -> None:
    """Reject compilation when the installed dispatch adapter lacks its hook."""
    compiled = torch.compile(
        lambda values: values.cos(), backend="eager", fullgraph=True
    )
    values = torch.ones(2)
    with pytest.raises(RuntimeError, match="supported dispatch compile hook"):
        with numerical_execution(_startup()) as observation:
            observation.compile_supported = False
            compiled(values)


def test_methodcaller_cannot_hide_backend_flag_changes() -> None:
    """Reject a native backend setter concealed in a methodcaller adapter."""
    original = torch.backends.cuda.math_sdp_enabled()
    with pytest.raises(RuntimeError, match="native callable adapters"):
        with numerical_execution(_startup()):
            try:
                operator.methodcaller("_set_sdp_use_math", not original)(torch._C)
            finally:
                torch.backends.cuda.enable_math_sdp(original)


@pytest.mark.parametrize("binding", ("alias", "changed_state"))
def test_named_numpy_bindings_preserve_initial_identity_and_state(binding: str) -> None:
    """Reject reused named objects and advanced startup states before entry."""
    startup, generators = _numpy_startup()
    if binding == "alias":
        generators["second"] = generators["first"]
        message = "distinct objects"
    else:
        generators["first"].random(2)
        message = "initialization changed"
    with pytest.raises(RuntimeError, match=message):
        numerical_execution(startup, numpy_generators=generators)


def test_numpy_policy_requires_torch_for_shared_numerical_controls() -> None:
    """Reject Torch flush-denormal changes that alter NumPy arithmetic."""
    normal = sys.float_info.min
    original = normal * 0.5 == 0.0
    torch.set_flush_denormal(False)
    try:
        assert np.multiply(normal, 0.5) > 0.0
        with pytest.raises(RuntimeError, match="execution.framework: torch numerical"):
            with numerical_execution(_startup(numpy=True)):
                try:
                    torch.set_flush_denormal(True)
                    assert np.multiply(normal, 0.5) == 0.0
                finally:
                    torch.set_flush_denormal(False)
    finally:
        torch.set_flush_denormal(original)


def test_native_numpy_rng_pool_target_requires_its_own_execution() -> None:
    """Reject global RNG draws called directly by an existing thread pool."""
    with ThreadPoolExecutor(max_workers=1) as executor:
        executor.submit(lambda: None).result()
        with pytest.raises(RuntimeError, match="Python threads"):
            with numerical_execution(_startup(numpy=True)):
                executor.submit(np.random.random, 4).result()


def test_default_device_change_and_restore_requires_its_policy() -> None:
    """Observe the Python-owned default-device setter before restoration."""
    original = torch.get_default_device()
    with pytest.raises(RuntimeError, match="execution.runtime: controls changed"):
        with numerical_execution(_startup()):
            try:
                torch.set_default_device("meta")
            finally:
                torch.set_default_device(original)


@pytest.mark.parametrize("adapter", ("partial", "unbound_partial", "map"))
def test_registered_numpy_draw_adapters_preserve_stream_continuity(
    adapter: str,
) -> None:
    """Allow identified partial and consumed-map draws on the declared stream."""
    startup, generators = _numpy_startup()
    generator = generators["first"]
    with numerical_execution(startup, numpy_generators=generators) as observation:
        if adapter == "partial":
            functools.partial(generator.normal, size=3)()
        elif adapter == "unbound_partial":
            functools.partial(np.random.Generator.normal, generator, size=3)()
        else:
            assert len(list(map(generator.standard_normal, [3, 3]))) == 2
        generator.random(2)
    assert observation.receipt().execution is not None


def test_compiler_proxy_metadata_preserves_the_original_graph() -> None:
    """Observe a proxy call while avoiding synthetic graph nodes from introspection."""
    graph = torch.fx.Graph()
    values = torch.fx.Proxy(graph.placeholder("values"))
    with numerical_execution(_startup()) as observation:
        values.sin()
    assert [node.target for node in graph.nodes] == ["values", "sin"]
    assert observation.receipt().execution is not None


@pytest.mark.parametrize("use_reentrant", (False, True))
def test_activation_checkpoint_replay_preserves_seeded_training(
    use_reentrant: bool,
) -> None:
    """Allow each documented checkpoint implementation to restore its saved RNG."""
    checkpoint = importlib.import_module("torch.utils.checkpoint").checkpoint
    values = torch.ones(8, requires_grad=True)
    torch.manual_seed(7)

    def scientific(inputs: torch.Tensor) -> torch.Tensor:
        """Consume the declared Torch stream during forward and recomputation."""
        return torch.nn.functional.dropout(inputs, p=0.25).sin()

    with numerical_execution(_startup()) as observation:
        checkpoint(scientific, values, use_reentrant=use_reentrant).sum().backward()
    assert values.grad is not None
    assert observation.receipt().execution is not None


@pytest.mark.parametrize("use_reentrant", (False, True))
def test_checkpoint_scientific_callback_keeps_reseeding_forbidden(
    use_reentrant: bool,
) -> None:
    """Keep user reseeding visible during an automatic checkpoint recomputation."""
    checkpoint = importlib.import_module("torch.utils.checkpoint").checkpoint
    values = torch.ones(8, requires_grad=True)
    calls = 0

    def scientific(inputs: torch.Tensor) -> torch.Tensor:
        """Change the seed only when checkpoint backward replays scientific code."""
        nonlocal calls
        calls += 1
        if calls > 1:
            torch.manual_seed(99)
        return torch.nn.functional.dropout(inputs, p=0.25).sin()

    try:
        with pytest.raises(RuntimeError, match="RNG reseeding"):
            with numerical_execution(_startup()):
                checkpoint(
                    scientific, values, use_reentrant=use_reentrant
                ).sum().backward()
    finally:
        torch.manual_seed(7)


def test_python_backend_setter_change_and_restore_is_observed() -> None:
    """Require declared opt_einsum controls at the actual numerical boundary."""
    backend: Any = importlib.import_module("torch.backends.opt_einsum")
    if not backend.is_available():
        pytest.skip("installed Torch lacks the optional einsum optimizer")
    original = backend.enabled
    values = torch.ones((3, 3))
    with pytest.raises(RuntimeError, match="execution.runtime: controls changed"):
        with numerical_execution(_startup()):
            try:
                backend.enabled = not original
                torch.einsum("ab,bc,cd->ad", values, values, values)
            finally:
                backend.enabled = original


def test_mapped_numpy_draws_reject_executable_input_iterators() -> None:
    """Reject an iterator that can change RNG state around hidden native draws."""
    startup, generators = _numpy_startup()
    generator = generators["first"]

    def sizes() -> Any:
        """Reproduce a hidden changed-seed draw and restoration in one consumer."""
        original = generator.bit_generator.state
        generator.bit_generator.state = np.random.PCG64(99).state
        yield 3
        generator.bit_generator.state = original

    with pytest.raises(RuntimeError, match="native scalar inputs"):
        with numerical_execution(startup, numpy_generators=generators):
            list(map(generator.standard_normal, sizes()))


def test_cpu_policy_rejects_simulated_cuda_factory() -> None:
    """Exercise CUDA device kwargs using FakeTensor without a physical CUDA kernel."""
    module = importlib.import_module("torch._subclasses.fake_tensor")
    with module.FakeTensorMode():
        with pytest.raises(
            RuntimeError, match="execution.backend: CUDA numerical work"
        ):
            with numerical_execution(_startup()):
                torch.empty(2, device="cuda")


def test_cpu_policy_rejects_simulated_cuda_tensor_inputs() -> None:
    """Use a FakeTensor to exercise device metadata without a physical CUDA kernel."""
    module = importlib.import_module("torch._subclasses.fake_tensor")
    mode = module.FakeTensorMode()
    with mode:
        values = torch.empty(2, device="cuda")
    with pytest.raises(RuntimeError, match="execution.backend: CUDA numerical work"):
        with numerical_execution(_startup()):
            values + values


def test_direct_compiler_cache_helper_keeps_scientific_changes_visible() -> None:
    """Reserve the temporary cache override for its actual compiler-owned caller."""
    helper = importlib.import_module("torch.fx.experimental.proxy_tensor")
    if not hasattr(helper, "disable_autocast_cache"):
        pytest.skip("installed Torch lacks the compiler cache helper")
    with pytest.raises(RuntimeError, match="execution.runtime: controls changed"):
        with numerical_execution(_startup()):
            with helper.disable_autocast_cache():
                pass


def test_monitor_reservation_failure_releases_entered_dispatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Release dispatch when acquiring a monitoring slot raises before registration."""
    observation = numerical_execution(_startup())
    previous = tuple(sys.monitoring.get_tool(index) for index in range(6))

    def reject_reservation(tool_id: int, name: str) -> None:
        """Inject a slot reservation failure with untouched prior ownership."""
        del tool_id, name
        raise RuntimeError("injected monitoring reservation failure")

    monkeypatch.setattr(sys.monitoring, "use_tool_id", reject_reservation)
    with pytest.raises(RuntimeError, match="injected monitoring reservation"):
        with observation:
            raise AssertionError("scientific code ran during failed reservation")
    assert tuple(sys.monitoring.get_tool(index) for index in range(6)) == previous
    assert torch.ones(1).item() == 1


def test_foreign_numerical_thread_remains_observed_during_control_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reject a native thread target while the owner holds its observation flag."""
    observation = numerical_execution(_startup(numpy=True))
    original = observation._observe
    with ThreadPoolExecutor(max_workers=1) as executor:
        executor.submit(lambda: None).result()

        def observe_with_foreign_work() -> Any:
            """Run the foreign target inside the exact control-read window."""
            executor.submit(torch.ones, 2).result()
            return original()

        with pytest.raises(RuntimeError, match="Python threads"):
            with observation:
                with monkeypatch.context() as local:
                    local.setattr(observation, "_observe", observe_with_foreign_work)
                    observation._check()


@pytest.mark.parametrize(
    "adapter", ("partial", "bound", "partial_bound", "method", "map")
)
def test_native_thread_adapters_require_their_framework_and_worker(
    adapter: str,
) -> None:
    """Observe the actual native target hidden by standard callable adapters."""
    values = torch.ones(3)
    if adapter == "partial":
        target = functools.partial(torch.ones, 3)
    elif adapter == "bound":
        target = values.sum
    elif adapter == "partial_bound":
        target = functools.partial(values.sum)
    elif adapter == "method":
        target = functools.partial(operator.methodcaller("sum"), values)
    else:
        target = functools.partial(list, map(torch.ones, [3, 3]))
    with ThreadPoolExecutor(max_workers=1) as executor:
        executor.submit(lambda: None).result()
        with pytest.raises(RuntimeError, match="Python threads"):
            with numerical_execution(_startup(numpy=True)):
                executor.submit(target).result()


def test_deferred_scientific_registration_cannot_outlive_observation() -> None:
    """Reject project exit callbacks that could change consumed stage outputs."""

    def deferred() -> None:
        """Represent numerical work scheduled beyond the scientific invocation."""
        torch.ones(2)

    try:
        with pytest.raises(RuntimeError, match="deferred scientific callbacks"):
            with numerical_execution(_startup(numpy=True)):
                atexit.register(deferred)
    finally:
        atexit.unregister(deferred)


def test_deterministic_memory_fill_change_and_restore_is_rejected() -> None:
    """Reject changed uninitialized-memory behavior before accepting tensor work."""
    backend: Any = importlib.import_module("torch.utils.deterministic")
    original = backend.fill_uninitialized_memory
    with pytest.raises(RuntimeError, match="execution.runtime: controls changed"):
        with numerical_execution(_startup()):
            try:
                backend.fill_uninitialized_memory = not original
                torch.empty(16)
            finally:
                backend.fill_uninitialized_memory = original


@pytest.mark.parametrize(
    "action",
    (
        "compiler_restore",
        "checkpoint_reentrant",
        "checkpoint_nonreentrant",
        "checkpoint_reset",
        "state_reset",
        "manual_seed",
    ),
)
def test_simulated_cuda_setter_chain_preserves_restoration_ownership(
    action: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercise the real CUDA wrapper chain with CPU generator storage."""
    cuda_random = importlib.import_module("torch.cuda.random")
    utils = importlib.import_module("torch._dynamo.utils")
    checkpoint = importlib.import_module("torch.utils.checkpoint")
    state = torch.get_rng_state()
    monkeypatch.setattr(torch.cuda, "_initialized", True)
    monkeypatch.setattr(torch.cuda, "is_available", lambda: True)
    monkeypatch.setattr(torch.cuda, "default_generators", (torch.default_generator,))
    monkeypatch.setattr(cuda_random, "current_device", lambda: 0)
    monkeypatch.setattr(torch.cuda, "device", lambda index: nullcontext())
    monkeypatch.setattr(
        checkpoint, "get_device_states", lambda *args: ([0], [torch.get_rng_state()])
    )

    if action == "compiler_restore":
        with numerical_execution(_startup()) as observation:
            with utils.preserve_rng_state():
                torch.rand(3)
        assert torch.equal(torch.get_rng_state(), state)
        assert observation.receipt().execution is not None
    elif action in ("checkpoint_reentrant", "checkpoint_nonreentrant"):
        values = torch.ones(8, requires_grad=True)

        def scientific(inputs: torch.Tensor) -> torch.Tensor:
            """Require the checkpoint's real device-state restoration wrapper."""
            return torch.nn.functional.dropout(inputs, p=0.25).sin()

        with numerical_execution(_startup()) as observation:
            checkpoint.checkpoint(
                scientific, values, use_reentrant=action == "checkpoint_reentrant"
            ).sum().backward()
        assert values.grad is not None
        assert bool(torch.isfinite(values.grad).all())
        assert observation.receipt().execution is not None
    else:
        with pytest.raises(RuntimeError, match="RNG reseeding"):
            with numerical_execution(_startup()):
                if action == "checkpoint_reset":
                    checkpoint.set_device_states([0], [state], device_type="cuda")
                elif action == "state_reset":
                    torch.cuda.set_rng_state(state, 0)
                else:
                    torch.cuda.manual_seed(7)


def _simulated_cuda_startup(monkeypatch: pytest.MonkeyPatch) -> ProcessStartupReceipt:
    """Supply CUDA policy metadata while observing CPU-backed test controls."""
    startup = _startup()
    controls = startup.observed_controls.model_copy(update={"backend": "cuda"})
    monkeypatch.setattr(
        "viper._numerical_runtime.observe_runtime_controls", lambda backend: controls
    )
    return startup.model_copy(update={"observed_controls": controls})


@pytest.mark.parametrize("name", CUDA_NUMERICAL_OVERRIDES)
def test_simulated_cuda_policy_rejects_existing_external_override(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Require absence at scope entry using simulated CUDA policy metadata."""
    startup = _simulated_cuda_startup(monkeypatch)
    monkeypatch.setenv(name, "0")
    with pytest.raises(RuntimeError, match="external CUDA override"):
        with numerical_execution(startup):
            raise AssertionError("scientific code ran with an excluded override")


@pytest.mark.parametrize("name", CUDA_NUMERICAL_OVERRIDES)
@pytest.mark.parametrize("writer", ("mapping", "native"))
def test_simulated_cuda_policy_rejects_external_override_change_and_restore(
    name: str, writer: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep override violations sticky across mapping and native-only restoration."""
    monkeypatch.delenv(name, raising=False)
    startup = _simulated_cuda_startup(monkeypatch)
    with pytest.raises(RuntimeError, match="startup environment mutation"):
        with numerical_execution(startup):
            try:
                if writer == "mapping":
                    os.environ[name] = "0"
                else:
                    os.putenv(name, "0")
                    assert name not in os.environ
            finally:
                os.environ.pop(name, None)
                os.unsetenv(name)


@pytest.mark.parametrize("adapter", ("partial", "map", "methodcaller"))
def test_simulated_cuda_policy_rejects_native_override_adapters(
    adapter: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Observe protected keys hidden by the supported standard native adapters."""
    name = CUDA_NUMERICAL_OVERRIDES[0]
    monkeypatch.delenv(name, raising=False)
    startup = _simulated_cuda_startup(monkeypatch)
    with pytest.raises(RuntimeError, match="startup environment mutation"):
        with numerical_execution(startup):
            try:
                if adapter == "partial":
                    functools.partial(os.putenv, name.encode(), b"0")()
                elif adapter == "map":
                    list(map(os.putenv, [name], ["0"]))
                else:
                    operator.methodcaller("putenv", name, "0")(os)
            finally:
                os.unsetenv(name)


def test_cpu_policy_allows_cuda_only_environment_keys(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Preserve harmless CPU environment usage while CUDA work stays excluded."""
    name = CUDA_NUMERICAL_OVERRIDES[0]
    monkeypatch.delenv(name, raising=False)
    with numerical_execution(_startup()) as observation:
        try:
            os.putenv(name, "0")
            torch.ones(2)
        finally:
            os.unsetenv(name)
    assert observation.receipt().execution is not None


def test_native_environment_writes_preserve_existing_startup_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reject a native-only write that bypasses the recorded environment mapping."""
    name = "OMP_NUM_THREADS"
    monkeypatch.setenv(name, "1")
    startup = _startup().model_copy(update={"env": {name: "1"}})
    with pytest.raises(RuntimeError, match="startup environment mutation"):
        with numerical_execution(startup):
            try:
                os.putenv(name, "2")
                assert os.environ[name] == "1"
            finally:
                os.putenv(name, "1")


@pytest.mark.parametrize("reseed", (False, True))
def test_owned_autograd_engine_threads_preserve_policy(reseed: bool) -> None:
    """Exercise genuine engine workers and retain scientific callback enforcement."""
    owner = threading.get_ident()
    threads: set[int] = set()
    previous = torch.get_rng_state()

    class Reentrant(torch.autograd.Function):
        """Cross Torch's sixty-level threshold into a native reentrant worker."""

        @staticmethod
        def forward(ctx: Any, values: torch.Tensor, depth: int) -> torch.Tensor:
            """Retain the recursion count while preserving the unit derivative."""
            ctx.depth = depth
            return values.clone()

        @staticmethod
        def backward(ctx: Any, *gradients: Any) -> tuple[torch.Tensor, None]:
            """Run numerical work inside actual engine-owned callback threads."""
            (gradient,) = gradients
            current = threading.get_ident()
            threads.add(current)
            if current != owner and reseed:
                torch.manual_seed(99)
            if ctx.depth:
                with torch.enable_grad():
                    nested = torch.ones(1, requires_grad=True)
                    Reentrant.apply(nested, ctx.depth - 1).backward()
            return gradient, None

    values = torch.ones(1, requires_grad=True)
    observation = numerical_execution(_startup())
    try:
        if reseed:
            with pytest.raises(RuntimeError, match="RNG reseeding"):
                with observation:
                    Reentrant.apply(values, 62).backward()
        else:
            with observation:
                Reentrant.apply(values, 62).backward()
            assert values.grad is not None
            assert values.grad.tolist() == [1.0]
            assert observation.receipt().execution is not None
        assert len(threads) > 1
    finally:
        torch.set_rng_state(previous)


@pytest.mark.parametrize("entry", ("public", "native", "descriptor", "methodcaller"))
def test_user_thread_cannot_acquire_ownership_through_backward(entry: str) -> None:
    """Reject a separate public backward target while the owner is already active."""
    foreign = torch.ones(1, requires_grad=True).square()

    class Spawn(torch.autograd.Function):
        """Enter a user-created backward thread during an owned backward callback."""

        @staticmethod
        def forward(ctx: Any, values: torch.Tensor) -> torch.Tensor:
            """Keep a unit derivative without additional callback state."""
            del ctx
            return values.clone()

        @staticmethod
        def backward(ctx: Any, *gradients: Any) -> torch.Tensor:
            """Attempt to inherit a different graph's active owner frame."""
            (gradient,) = gradients
            del ctx
            engine = torch.autograd.Variable._execution_engine
            args = ((foreign,), (torch.ones_like(foreign),), False, False, ())
            kwargs = {"allow_unreachable": True, "accumulate_grad": True}
            if entry == "public":
                thread = threading.Thread(
                    target=torch.autograd.backward, args=(foreign,)
                )
            elif entry == "native":
                thread = threading.Thread(
                    target=engine.run_backward, args=args, kwargs=kwargs
                )
            elif entry == "descriptor":
                thread = threading.Thread(
                    target=type(engine).run_backward,
                    args=(engine, *args),
                    kwargs=kwargs,
                )
            else:
                thread = threading.Thread(
                    target=functools.partial(
                        operator.methodcaller("run_backward", *args, **kwargs), engine
                    )
                )
            thread.start()
            thread.join()
            return gradient

    values = torch.ones(1, requires_grad=True)
    with pytest.raises(RuntimeError, match="numerical Python threads"):
        with numerical_execution(_startup()):
            Spawn.apply(values).backward()


def test_owned_methodcaller_with_keywords_preserves_numerical_work() -> None:
    """Read the native adapter's keyword-bearing reduction without changing its call."""
    values = torch.ones((2, 3))
    with numerical_execution(_startup()) as observation:
        result = operator.methodcaller("sum", dim=0)(values)
    assert result.tolist() == [2.0, 2.0, 2.0]
    assert observation.receipt().execution is not None


def test_simulated_cuda_policy_protects_absent_native_workspace_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reject native insertion while both startup and Python mappings omit the key."""
    name = "CUBLAS_WORKSPACE_CONFIG"
    monkeypatch.delenv(name, raising=False)
    startup = _simulated_cuda_startup(monkeypatch)
    assert name not in startup.env
    with pytest.raises(RuntimeError, match="startup environment mutation"):
        with numerical_execution(startup):
            try:
                os.putenv(name, ":4096:8")
                assert name not in os.environ
            finally:
                os.unsetenv(name)


def test_numpy_policy_allows_plain_frozen_dataclass_after_torch_import() -> None:
    """Separate plain object descriptors from Tensor numerical methods."""

    @dataclass(frozen=True)
    class Parameters:
        """Represent ordinary frozen scientific configuration."""

        count: int

    with numerical_execution(_startup(numpy=True)) as observation:
        importlib.import_module("torch")
        parameters = Parameters(3)
        assert object.__getattribute__(parameters, "count") == 3
    assert observation.receipt().execution is not None
