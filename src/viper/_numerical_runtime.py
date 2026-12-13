"""Observe supported numerical calls and runtime mutations during scientific work."""

from __future__ import annotations

import atexit
import functools
import hashlib
import importlib
import json
import operator
import os
import pickle
import random
import sys
import threading
from collections.abc import Callable, Mapping
from pathlib import Path
from types import (
    BuiltinFunctionType,
    CodeType,
    FrameType,
    FunctionType,
    MethodDescriptorType,
    MethodType,
    MethodWrapperType,
    WrapperDescriptorType,
)
from typing import Any, Literal

import numpy as np

from . import _jax_runtime
from .runtime import (
    CUDA_NUMERICAL_OVERRIDES,
    NumPyRuntimeControlsReceipt,
    ObservedRuntimeControls,
    ProcessStartupReceipt,
    RuntimeExecutionReceipt,
    observe_runtime_controls,
)

_SEED_METHODS = frozenset(
    (
        "seed",
        "manual_seed",
        "set_state",
        "set_rng_state",
        "setstate",
        "manual_seed_all",
        "seed_all",
        "set_rng_state_all",
        "advance",
        "jumped",
        "spawn",
        "__setstate__",
    )
)
_ADAPTERS = (map, filter, functools.partial, operator.methodcaller)
_NUMERICAL_SETTERS = frozenset(
    (
        "_set_deterministic_algorithms",
        "_set_deterministic_fill_uninitialized_memory",
        "_set_float32_matmul_precision",
        "_set_fp32_precision_setter",
        "_set_default_dtype",
        "_set_default_tensor_type",
        "set_default_device",
        "_set_qengine",
        "set_num_threads",
        "set_num_interop_threads",
        "set_autocast_enabled",
        "set_autocast_dtype",
        "set_autocast_cache_enabled",
        "set_flush_denormal",
        "_set_linalg_preferred_backend",
        "_set_blas_preferred_backend",
        "_cuda_setCublasWorkspaceSize",
        "_cuda_setCublasLtWorkspaceSize",
    )
)


_CALLABLE_TYPES = (
    FunctionType,
    MethodType,
    BuiltinFunctionType,
    MethodDescriptorType,
    WrapperDescriptorType,
    MethodWrapperType,
)


def _callable_metadata(function: object) -> tuple[str, str, object]:
    """Read real callable slots while leaving compiler proxy objects untouched."""
    kind = type(function)
    if not any(kind is supported for supported in _CALLABLE_TYPES) and not (
        kind.__module__.startswith("_cython_")
    ):
        return "", "", None
    name = getattr(function, "__name__", "")
    module = getattr(function, "__module__", "") or ""
    if not isinstance(name, str) or not isinstance(module, str):
        return "", "", None
    return name, module, getattr(function, "__self__", None)


def _torch_mutation(function: object) -> bool:
    """Identify captured numerical setters rather than compiler dispatch machinery."""
    name, module, owner = _callable_metadata(function)
    if name in _SEED_METHODS and type(owner).__module__ == "torch._C":
        return True
    return module.startswith("torch") and _numerical_setter_name(name)


def _seed_mutation(function: object, first: object = None) -> bool:
    """Identify explicit RNG reseeding and state replacement calls."""
    name, module, owner = _callable_metadata(function)
    if name not in _SEED_METHODS:
        return False
    if owner is None:
        owner = first
    if module == "random" or type(owner).__module__ == "random":
        return owner is getattr(random.seed, "__self__", None)
    return module.startswith(("numpy.random", "torch.random", "torch.cuda.random")) or (
        type(owner).__module__.startswith(("numpy.random", "torch._C"))
    )


def _numerical_setter_name(name: str) -> bool:
    """Recognize the supported native backend setters inside callable adapters."""
    return name in _NUMERICAL_SETTERS or name.startswith(
        (
            "_set_cudnn",
            "_set_mkldnn",
            "_set_cublas",
            "_set_sdp",
            "_set_math_sdp",
            "_set_nnpack",
            "set_autocast_",
        )
    )


def _methodcaller_arguments(function: Any) -> tuple[Any, ...]:
    """Recover method names and arguments from both native reduction forms."""
    factory, arguments = function.__reduce__()
    if isinstance(factory, functools.partial):
        return (*factory.args, *arguments)
    return arguments


def _adapter_mutation(function: object, first: object) -> bool:
    """Reject native iterators and method callers that conceal setter invocations."""
    if function is functools.partial:
        return False
    target = first if any(function is adapter for adapter in _ADAPTERS) else function
    owner = None
    while isinstance(target, functools.partial):
        if target.args:
            owner = target.args[0]
        target = target.func
    if type(target) is operator.methodcaller:
        arguments = _methodcaller_arguments(target)
        return bool(arguments) and (
            arguments[0] in _SEED_METHODS or _numerical_setter_name(arguments[0])
        )
    if isinstance(function, functools.partial):
        return _seed_mutation(target, owner)
    return target is not function and (
        _seed_mutation(target, owner)
        or (
            _torch_mutation(target)
            and _numerical_setter_name(_callable_metadata(target)[0])
        )
    )


def _environment_mutation(
    function: object, first: object, protected: frozenset[str]
) -> bool:
    """Identify protected startup environment mutations through native adapters."""
    target = first if function is map or function is filter else function
    key = first if target is function else None
    while isinstance(target, functools.partial):
        if target.args:
            key = target.args[0]
        target = target.func
    if type(target) is operator.methodcaller:
        arguments = _methodcaller_arguments(target)
        if arguments[0] not in ("putenv", "unsetenv"):
            return False
        key = arguments[1] if len(arguments) > 1 else None
    elif target is not os.putenv and target is not os.unsetenv:
        return False
    if type(key) is bytes:
        key = os.fsdecode(key)
    return type(key) is not str or key in protected


_NATIVE_INPUT_ITERATORS = (type(iter([])), type(iter(())), type(iter(range(1))))


def _plain_map_inputs(iterator: object) -> bool:
    """Require native scalar-input iterators that execute zero Python callbacks."""
    if not any(type(iterator) is kind for kind in _NATIVE_INPUT_ITERATORS):
        return False
    sequence = iterator.__reduce__()[1][0]
    if type(sequence) is range:
        return True

    def plain(value: object) -> bool:
        """Accept immutable scalar arguments and nested shape tuples."""
        return type(value) in (int, float, bool, type(None)) or (
            type(value) is tuple and all(plain(item) for item in value)
        )

    return type(sequence) in (list, tuple) and all(plain(item) for item in sequence)


def _runtime_rng_restore(frame: FrameType | None) -> bool:
    """Recognize the immediate owners of checkpoint and compiler RNG restoration."""
    # 1. Unwrap only the defining state-setter frames, including CUDA's callback.
    while frame is not None:
        code = frame.f_code
        path = code.co_filename.replace(os.sep, "/")
        state_wrapper = (
            (path.endswith("/torch/random.py") and code.co_name == "set_rng_state")
            or (
                path.endswith("/torch/cuda/random.py")
                and (
                    code.co_name in ("set_rng_state", "set_rng_state_all")
                    or code.co_qualname == "set_rng_state.<locals>.cb"
                )
            )
            or (
                path.endswith("/torch/cuda/__init__.py")
                and code.co_name == "_lazy_call"
            )
            or (
                path.endswith("/torch/utils/checkpoint.py")
                and code.co_name == "set_device_states"
            )
            or (
                frame.f_globals.get("__name__") == "random"
                and code.co_name == "setstate"
            )
        )
        if not state_wrapper:
            break
        frame = frame.f_back
    if frame is None:
        return False
    path = frame.f_code.co_filename.replace(os.sep, "/")
    name = frame.f_code.co_name
    # 2. Match the defining restoration function rather than an arbitrary ancestor.
    return (
        (path.endswith("/viper/_torch_runtime.py") and name == "restore_rng")
        or (
            path.endswith("/viper/randomness.py")
            and name in ("restore_main_process_rng", "restore_legacy_numpy_state")
        )
        or (path.endswith("/torch/random.py") and name == "fork_rng")
        or (
            path.endswith("/torch/utils/checkpoint.py")
            and name in ("backward", "recompute_fn")
        )
        or (path.endswith("/torch/_dynamo/convert_frame.py") and name == "_fn")
        or (path.endswith("/torch/_dynamo/utils.py") and name == "preserve_rng_state")
        or (path.endswith("/torch/_dynamo/eval_frame.py") and name == "compile_wrapper")
    )


class NumericalExecution:
    """Keep a sticky cooperative witness around one scientific invocation."""

    def __init__(
        self,
        startup: ProcessStartupReceipt,
        *,
        numpy_generators: Mapping[str, np.random.Generator] | None = None,
    ) -> None:
        """Bind the startup policy and prepare optional framework observers."""
        self.startup = startup
        self.environment_keys: frozenset[str] = frozenset(startup.env)
        if startup.observed_controls.backend == "cuda":
            self.environment_keys |= frozenset(
                (*CUDA_NUMERICAL_OVERRIDES, "CUBLAS_WORKSPACE_CONFIG")
            )
        self.framework: Literal["torch", "numpy", "jax"] = (
            startup.reproducibility.framework or "torch"
        )
        self.torch = sys.modules.get("torch")
        self.monitoring: Any = getattr(sys, "monitoring", None)
        self.tool_id: int | None = None
        self.owner_thread = threading.get_ident()
        self.project = str(Path.cwd().resolve()) + os.sep
        self.checks = 0
        self.failure: str | None = None
        self.final_controls: ObservedRuntimeControls | None = None
        self.completed = False
        self.entered = False
        self.dispatch: Any = None
        self.compile_supported = False
        self.compiler_cache_scopes: set[int] = set()
        self.observing_threads: set[int] = set()
        self.callbacks: dict[int, Any] = {}
        self.event_mask = 0
        self.numpy_states: dict[int, tuple[Any, bytes]] = {}
        self.numpy_owners: dict[int, int] = {}
        self.numpy_generators = dict(numpy_generators or {})
        declared = {
            item.name: item
            for item in startup.generators
            if item.family == "numpy_generator"
        }
        if set(declared) != set(self.numpy_generators):
            raise RuntimeError(
                "execution.runtime: named NumPy generators require their "
                "initialized object bindings"
            )
        for name, generator in self.numpy_generators.items():
            if not isinstance(generator, np.random.Generator):
                raise RuntimeError(
                    "execution.runtime: named NumPy binding requires a Generator"
                )
            state = self._numpy_state(generator)
            if hashlib.sha256(state).hexdigest() != declared[name].state_sha256:
                raise RuntimeError(
                    "execution.runtime: NumPy generator initialization changed"
                )
            if id(generator) in self.numpy_states:
                raise RuntimeError(
                    "execution.runtime: named NumPy generators require distinct objects"
                )
            self.numpy_states[id(generator)] = (generator, state)
            self.numpy_owners[id(generator)] = id(generator)
            self.numpy_owners[id(generator.bit_generator)] = id(generator)
        self.numpy_legacy = getattr(np.random.rand, "__self__")
        if startup.reproducibility.numpy_randomness.capture_legacy_global:
            self.numpy_states[id(self.numpy_legacy)] = (
                self.numpy_legacy,
                self._numpy_state(self.numpy_legacy),
            )
            self.numpy_owners[id(self.numpy_legacy)] = id(self.numpy_legacy)

    def _fail(self, message: str) -> None:
        """Retain the first failure even when scientific code catches an exception."""
        if self.failure is None:
            self.failure = message

    def _observe(self) -> ObservedRuntimeControls:
        """Read current controls through the same owner as the startup receipt."""
        if self.framework == "torch":
            return observe_runtime_controls(self.startup.observed_controls.backend)
        if self.framework == "jax":
            return _jax_runtime.observe_controls()
        return NumPyRuntimeControlsReceipt()

    def _check(self, *, dispatch: bool = False) -> None:
        """Compare mutable controls while retaining every prior violation."""
        thread = threading.get_ident()
        if thread in self.observing_threads:
            return
        self.checks += 1
        self.observing_threads.add(thread)
        try:
            observed = self._observe()
            actual = observed.model_dump()
            expected = self.startup.observed_controls.model_dump()
            if self.compiler_cache_scopes:
                expected["numerical_settings"]["autocast_cache_enabled"] = False
            if dispatch:
                # 3. ATen dispatch runs after autocast lowering; setters remain watched.
                for values in (actual, expected):
                    values.pop("autocast_enabled", None)
                    values.pop("autocast_dtype", None)
                    settings = values.get("numerical_settings", {})
                    for key in tuple(settings):
                        if "autocast" in key:
                            settings.pop(key)
            if actual != expected:
                changed = sorted(
                    key
                    for key in actual.keys() | expected.keys()
                    if actual.get(key) != expected.get(key)
                )
                self._fail("execution.runtime: controls changed: " + ", ".join(changed))
            # 4. CUDA overrides remain absent even when scientific code inserts a key.
            if self.startup.observed_controls.backend == "cuda":
                for name in CUDA_NUMERICAL_OVERRIDES:
                    if name in os.environ:
                        self._fail(f"execution.runtime: external CUDA override: {name}")
            for name, value in self.startup.env.items():
                if os.environ.get(name) != value:
                    self._fail(
                        f"execution.runtime: startup environment changed: {name}"
                    )
            self.final_controls = observed
        except Exception as exc:
            self._fail(f"execution.runtime: control observation failed: {exc}")
        finally:
            self.observing_threads.discard(thread)

    @staticmethod
    def _numpy_state(generator: Any) -> bytes:
        """Encode a NumPy stream without advancing its numerical state."""
        if isinstance(generator, np.random.Generator):
            return json.dumps(
                generator.bit_generator.state, sort_keys=True, separators=(",", ":")
            ).encode("utf-8")
        return pickle.dumps(generator.get_state(), protocol=5)

    def _numpy_call(self, function: object, first: object, *, completed: bool) -> None:
        """Track draws through the exact initialized Generator and BitGenerator."""
        map_inputs: tuple[object, ...] | None = None
        while True:
            if isinstance(function, functools.partial):
                if function.args:
                    first = function.args[0]
                function = function.func
            elif any(function is consumer for consumer in (list, tuple, next)) and (
                type(first) is map
            ):
                arguments: Any = first.__reduce__()[1]
                function = arguments[0]
                map_inputs = arguments[1:]
                first = None
            else:
                break
        name, module, owner = _callable_metadata(function)
        if not name or (module and not module.startswith("numpy.random")):
            return
        if owner is None:
            owner = first
        if not isinstance(
            owner, (np.random.Generator, np.random.RandomState, np.random.BitGenerator)
        ):
            return
        if map_inputs is not None and not all(
            _plain_map_inputs(iterator) for iterator in map_inputs
        ):
            self._fail(
                "execution.runtime: mapped NumPy draws require native scalar inputs"
            )
            return
        if not self._execution_thread():
            self._fail(
                "execution.runtime: numerical Python threads require their own worker"
            )
        if name in ("get_state", "set_state", "seed", "__getstate__"):
            return
        identity = self.numpy_owners.get(id(owner))
        if identity is None:
            self._fail(
                "execution.runtime: NumPy generator requires declared initialization"
            )
            return
        generator, expected = self.numpy_states[identity]
        state = self._numpy_state(generator)
        if completed:
            self.numpy_states[identity] = (generator, state)
        elif state != expected:
            self._fail(
                "execution.runtime: NumPy generator state changed "
                "outside an observed draw"
            )

    def _check_numpy_states(self) -> None:
        """Reject terminal RNG mutations while allowing each observed stream draw."""
        for generator, expected in self.numpy_states.values():
            if self._numpy_state(generator) != expected:
                self._fail(
                    "execution.runtime: NumPy generator state changed "
                    "outside an observed draw"
                )

    def _execution_thread(self) -> bool:
        """Allow engine work only while the invocation owner is executing backward."""
        if threading.get_ident() == self.owner_thread:
            return True
        if self.torch is None or self.torch._C._current_graph_task_id() < 0:
            return False
        defining_code = self.torch.autograd.graph._engine_run_backward.__code__
        frame = sys._current_frames().get(self.owner_thread)
        while frame is not None:
            if frame.f_code is defining_code:
                return True
            frame = frame.f_back
        return False

    def _scientific_thread(self, code: CodeType) -> None:
        """Reject project Python work outside the observed invocation thread."""
        if self._execution_thread():
            return
        if self._project_code(code):
            self._fail(
                "execution.runtime: scientific Python threads require their own worker"
            )

    def _project_code(self, code: CodeType) -> bool:
        """Identify frozen project code separately from installed framework imports."""
        filename = code.co_filename
        return filename.startswith(self.project) and "/.venv/" not in filename

    def _use(self, framework: Literal["torch", "jax"]) -> None:
        """Require the declared framework for an actual numerical operation."""
        if not self._execution_thread():
            self._fail(
                "execution.runtime: numerical Python threads require their own worker"
            )
        if self.framework != framework:
            self._fail(
                f"execution.framework: {framework} numerical work "
                "requires its declared runtime"
            )

    def _call(
        self, code: CodeType, offset: int, function: object, first: object
    ) -> None:
        """Inspect callable identities, adapters, and JAX native execution entry."""
        del offset
        if threading.get_ident() in self.observing_threads:
            return
        self._scientific_thread(code)
        self._numpy_call(function, first, completed=False)
        if _adapter_mutation(function, first):
            self._fail(
                "execution.runtime: native callable adapters conceal a runtime mutation"
            )
        if _seed_mutation(function, first) and not _runtime_rng_restore(
            sys._getframe(2)
        ):
            self._fail(
                "execution.runtime: RNG reseeding requires the declared startup policy"
            )
        while True:
            if isinstance(function, functools.partial):
                if function.args:
                    first = function.args[0]
                function = function.func
            elif any(function is consumer for consumer in (list, tuple, next)) and (
                type(first) is map
            ):
                function = first.__reduce__()[1][0]
                first = None
            else:
                break
        if self.environment_keys and _environment_mutation(
            function, first, self.environment_keys
        ):
            self._fail("execution.runtime: startup environment mutation is excluded")
        if (
            self.tool_id is not None
            and type(first) is int
            and first == self.tool_id
            and any(
                function is getattr(self.monitoring, name)
                for name in ("set_events", "register_callback", "free_tool_id")
            )
            and code.co_filename != __file__
        ):
            self._fail("execution.runtime: numerical observer was altered")
        if function is atexit.register:
            callback = first
            while isinstance(callback, functools.partial):
                callback = callback.func
            if not isinstance(callback, (FunctionType, MethodType)):
                callback = getattr(type(callback), "__call__", None)
            callback_code = getattr(callback, "__code__", None)
            if self._project_code(code) or (
                isinstance(callback_code, CodeType)
                and self._project_code(callback_code)
            ):
                self._fail(
                    "execution.runtime: deferred scientific callbacks "
                    "must execute before returning"
                )
        kind = type(function)
        if kind.__module__.startswith("jaxlib") and kind.__name__ in (
            "PjitFunction",
            "PmapFunction",
        ):
            frame = sys._getframe(2)
            if not self._runtime_jax_evidence(frame):
                self._use("jax")
                if self.framework == "jax":
                    self._check()
        name, module, bound_owner = _callable_metadata(function)
        if self.torch is not None:
            # 5. Check the canonical engine before a Python caller creates a task.
            engine = self.torch.autograd.Variable._execution_engine
            if (name == "run_backward" and bound_owner is engine) or (
                first is engine
                and (
                    function is type(engine).run_backward
                    or (
                        type(function) is operator.methodcaller
                        and _methodcaller_arguments(function)[0] == "run_backward"
                    )
                )
            ):
                self._use("torch")
            if module.startswith("torch") and (
                _numerical_setter_name(name)
                or (
                    module.startswith("torch.backends.")
                    and name.startswith(("set_", "_set_"))
                )
            ):
                self._use("torch")
            native = type(function).__name__ in (
                "builtin_function_or_method",
                "method_descriptor",
                "wrapper_descriptor",
            )
            tensor_argument = isinstance(first, self.torch.Tensor) or isinstance(
                bound_owner, self.torch.Tensor
            )
            tensor_descriptor = native and any(
                getattr(function, "__objclass__", None) is base
                for base in self.torch.Tensor.__mro__
                if base is not object
            )
            torch_operation = module in (
                "torch",
                "torch._C._nn",
                "torch._C._linalg",
                "torch._C._fft",
                "torch._C._special",
            ) and not name.startswith(("get_", "is_", "are_", "set_", "_get_", "_set_"))
            tensor_constructor = function is self.torch.Tensor
            if (
                (native and (torch_operation or tensor_argument or tensor_descriptor))
                or tensor_constructor
                or (type(function) is operator.methodcaller and tensor_argument)
            ):
                self._use("torch")
        if module.startswith("jax._src.api") and name == "device_put":
            if not self._runtime_jax_evidence(sys._getframe(2)):
                self._use("jax")
        if function is getattr(sys, "setprofile", None):
            self._check()

    @staticmethod
    def _runtime_jax_evidence(frame: FrameType | None) -> bool:
        """Permit VIPER's named-key serialization through its explicit owner."""
        while frame is not None:
            filename = frame.f_code.co_filename.replace(os.sep, "/")
            if filename.endswith("/viper/randomness.py"):
                return frame.f_code.co_name in (
                    "capture_jax_key",
                    "restore_jax_key",
                    "initialize_jax_keys",
                )
            if "/jax/" not in filename and "/jaxlib/" not in filename:
                return False
            frame = frame.f_back
        return False

    def _returned(
        self, code: CodeType, offset: int, function: object, first: object
    ) -> None:
        """Check controls immediately after each visible native Torch setter."""
        del code, offset
        if threading.get_ident() in self.observing_threads:
            return
        self._numpy_call(function, first, completed=True)
        while isinstance(function, functools.partial):
            function = function.func
        if _torch_mutation(function):
            name, _, _ = _callable_metadata(function)
            frame = sys._getframe(2)
            if (
                name == "set_autocast_cache_enabled"
                and frame.f_code.co_filename.replace(os.sep, "/").endswith(
                    "/torch/fx/experimental/proxy_tensor.py"
                )
                and frame.f_code.co_name == "disable_autocast_cache"
            ):
                if id(frame) in self.compiler_cache_scopes:
                    self.compiler_cache_scopes.remove(id(frame))
                else:
                    caller = frame.f_back
                    while caller is not None and caller.f_code.co_filename.endswith(
                        "/contextlib.py"
                    ):
                        caller = caller.f_back
                    if caller is not None and any(
                        part in caller.f_code.co_filename.replace(os.sep, "/")
                        for part in (
                            "/torch/_functorch/",
                            "/torch/_inductor/",
                            "/torch/fx/experimental/proxy_tensor.py",
                        )
                    ):
                        self.compiler_cache_scopes.add(id(frame))
            self._check()

    def _python_start(self, code: CodeType, offset: int) -> None:
        """Observe thread ownership and compiled graph invocation boundaries."""
        del offset
        if threading.get_ident() in self.observing_threads:
            return
        self._scientific_thread(code)
        filename = code.co_filename.replace(os.sep, "/")
        if (
            filename.endswith("/viper/randomness.py")
            and code.co_name == "restore_main_process_rng"
        ):
            self._check_numpy_states()
            generators = sys._getframe(2).f_locals.get("numpy_generators", {})
            for generator in generators.values():
                self._numpy_call(generator.random, generator, completed=False)
        if filename.endswith("/torch/_dynamo/eval_frame.py") and code.co_name in (
            "compile_wrapper",
            "_fn",
        ):
            self._use("torch")
            locals_ = sys._getframe(2).f_locals
            self._torch_devices(locals_.get("args", ()))
            self._torch_devices(locals_.get("kwargs", {}))
            context = locals_.get("self")
            if not self.compile_supported and (
                code.co_name == "compile_wrapper"
                or callable(getattr(context, "callback", None))
            ):
                self._fail(
                    "execution.runtime: Torch compilation requires the "
                    "supported dispatch compile hook"
                )
            if self.framework == "torch":
                self._check()

    def _python_return(self, code: CodeType, offset: int, value: object) -> None:
        """Observe Python backend setters and explicit checkpoint restoration."""
        del offset
        if threading.get_ident() in self.observing_threads:
            return
        filename = code.co_filename.replace(os.sep, "/")
        if filename.endswith("/torch/_dynamo/eval_frame.py") and code.co_name in (
            "compile_wrapper",
            "_fn",
        ):
            self._torch_devices(value)
        if (
            filename.endswith("/torch/__init__.py")
            and code.co_name == "set_default_device"
        ) or (
            "/torch/backends/" in filename
            and code.co_name.startswith(("set_", "_set_"))
        ):
            if self.framework == "torch":
                self._check()
        if (
            filename.endswith("/viper/randomness.py")
            and code.co_name == "restore_main_process_rng"
        ):
            frame = sys._getframe(2)
            for generator in frame.f_locals.get("numpy_generators", {}).values():
                self.numpy_states[id(generator)] = (
                    generator,
                    self._numpy_state(generator),
                )
            state = frame.f_locals.get("state")
            if state is not None and state.numpy.legacy_global is not None:
                self.numpy_states[id(self.numpy_legacy)] = (
                    self.numpy_legacy,
                    self._numpy_state(self.numpy_legacy),
                )
        if filename.endswith("/torch/__init__.py") and code.co_name == "<module>":
            self.torch = sys.modules.get("torch")
            if threading.get_ident() != self.owner_thread:
                self._fail(
                    "execution.runtime: framework imports require the worker thread"
                )
                return
            if self.dispatch is None:
                self.dispatch = self._torch_dispatch()
                if self.dispatch is not None:
                    self.dispatch.__enter__()
        if filename.endswith("/jax/_src/config.py") and code.co_name in (
            "update",
            "__enter__",
            "__exit__",
            "set_global",
            "set_local",
        ):
            if self.framework == "jax":
                self._check()

    def _torch_devices(self, value: Any) -> None:
        """Check device metadata without copying tensors or synchronizing a device."""
        if self.torch is None or self.startup.observed_controls.backend != "cpu":
            return
        if isinstance(value, self.torch.Tensor):
            device = value.device
        elif isinstance(value, self.torch.device):
            device = value
        elif type(value) in (tuple, list):
            for item in value:
                self._torch_devices(item)
            return
        elif type(value) is dict:
            for item in value.values():
                self._torch_devices(item)
            return
        else:
            return
        if device.type == "cuda":
            self._fail(
                "execution.backend: CUDA numerical work requires CUDA startup controls"
            )

    def _torch_dispatch(self) -> Any:
        """Create a scoped ATen observer without replacing framework functions."""
        if self.torch is None:
            return None
        module = importlib.import_module("torch.utils._python_dispatch")
        self.compile_supported = hasattr(
            module.TorchDispatchMode, "ignore_compile_internals"
        )
        guard = self

        class Operations(module.TorchDispatchMode):
            """Observe eager numerical work while preserving compiler boundaries."""

            @classmethod
            def ignore_compile_internals(cls) -> bool:
                """Let compiled graphs retain their normal lowering and batching."""
                return True

            def __torch_dispatch__(
                self, function: Any, types: Any, args: Any = (), kwargs: Any = None
            ) -> Any:
                """Validate each ATen boundary and keep rejection sticky."""
                del types
                if threading.get_ident() in guard.observing_threads:
                    return function(*args, **(kwargs or {}))
                guard._use("torch")
                guard._torch_devices(args)
                guard._torch_devices(kwargs)
                if guard.framework == "torch":
                    guard._check(dispatch=True)
                if guard.failure is not None:
                    raise RuntimeError(guard.failure)
                result = function(*args, **(kwargs or {}))
                guard._torch_devices(result)
                if guard.failure is not None:
                    raise RuntimeError(guard.failure)
                return result

        return Operations()

    def __enter__(self) -> NumericalExecution:
        """Install the observation scope after requiring a supported CPython API."""
        if self.entered:
            raise RuntimeError(
                "execution.runtime: numerical scope supports one invocation"
            )
        self.entered = True
        if self.torch is not None and getattr(
            getattr(self.torch, "__spec__", None), "_initializing", False
        ):
            raise RuntimeError(
                "execution.runtime: Torch import must complete before entry"
            )
        if self.monitoring is None:
            raise RuntimeError(
                "execution.runtime: numerical enforcement requires "
                "CPython 3.12 or newer"
            )
        self._check()
        if self.failure is not None:
            raise RuntimeError(self.failure)
        self.dispatch = self._torch_dispatch()
        if self.dispatch is not None:
            self.dispatch.__enter__()
        for candidate in range(5, -1, -1):
            if self.monitoring.get_tool(candidate) is None:
                self.tool_id = candidate
                break
        if self.tool_id is None:
            if self.dispatch is not None:
                self.dispatch.__exit__(None, None, None)
            raise RuntimeError(
                "execution.runtime: CPython monitoring slots are occupied"
            )
        events = self.monitoring.events
        self.callbacks = {
            events.CALL: self._callback(self._call),
            events.C_RETURN: self._callback(self._returned),
            events.C_RAISE: self._callback(self._returned),
            events.PY_START: self._callback(self._python_start),
            events.PY_RETURN: self._callback(self._python_return),
        }
        self.event_mask = events.CALL | events.PY_START | events.PY_RETURN
        try:
            self.monitoring.use_tool_id(self.tool_id, "viper-numerical-runtime")
            for event, callback in self.callbacks.items():
                self.monitoring.register_callback(self.tool_id, event, callback)
            self.monitoring.set_events(self.tool_id, self.event_mask)
        except BaseException:
            self._remove_monitor()
            if self.dispatch is not None:
                self.dispatch.__exit__(*sys.exc_info())
            raise
        return self

    def _callback(self, function: Callable[..., None]) -> Callable[..., None]:
        """Keep callback failures sticky even when scientific code catches errors."""

        def observe(*arguments: Any) -> None:
            """Translate an observer failure into failed execution evidence."""
            try:
                function(*arguments)
            except Exception as exc:
                self._fail(
                    "execution.runtime: numerical observer failed: "
                    f"{type(exc).__name__}: {exc}"
                )

        return observe

    def _remove_monitor(self) -> None:
        """Release only the monitoring slot acquired by this invocation."""
        if self.tool_id is None:
            return
        if self.monitoring.get_tool(self.tool_id) != "viper-numerical-runtime":
            self._fail("execution.runtime: numerical observer ownership changed")
            self.tool_id = None
            return
        self.monitoring.set_events(self.tool_id, 0)
        for event in self.callbacks:
            previous = self.monitoring.register_callback(self.tool_id, event, None)
            if previous != self.callbacks[event]:
                self._fail("execution.runtime: numerical observer callback changed")
        self.monitoring.free_tool_id(self.tool_id)
        self.tool_id = None

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        """Remove hooks and reject any violation before issuing a success receipt."""
        if self.tool_id is not None:
            if self.monitoring.get_events(self.tool_id) != self.event_mask:
                self._fail("execution.runtime: numerical observer event mask changed")
        self._remove_monitor()
        if self.dispatch is not None:
            self.dispatch.__exit__(exc_type, exc, traceback)
        if self.compiler_cache_scopes:
            self._fail(
                "execution.runtime: compiler autocast cache scope remained active"
            )
            self.compiler_cache_scopes.clear()
        self._check()
        self._check_numpy_states()
        if self.failure is not None:
            raise RuntimeError(self.failure)
        self.completed = exc_type is None

    def receipt(self) -> ProcessStartupReceipt:
        """Return execution evidence only after the scope completes successfully."""
        if (
            not self.completed
            or self.final_controls is None
            or self.failure is not None
        ):
            raise RuntimeError(
                "execution.runtime: successful enforcement evidence is required"
            )
        execution = RuntimeExecutionReceipt(
            mechanism="python-monitoring-v1",
            framework=self.framework,
            control_checks=self.checks,
            final_controls=self.final_controls,
        )
        return self.startup.model_copy(update={"execution": execution})


def numerical_execution(
    startup: ProcessStartupReceipt,
    *,
    numpy_generators: Mapping[str, np.random.Generator] | None = None,
) -> NumericalExecution:
    """Construct mandatory numerical observation for one scientific invocation."""
    return NumericalExecution(startup, numpy_generators=numpy_generators)
