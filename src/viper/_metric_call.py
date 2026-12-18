"""Plan ordinary metric calls without entering user code during inspection."""

from __future__ import annotations

import ast
import hashlib
import inspect
import json
import marshal
import math
import os
import re
import struct
import sys
import textwrap
import types
import uuid
import warnings
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, get_args

import numpy as np
from pydantic import Field, model_validator

from ._deferred import _metric_numpy, _portable_numpy, evidence, metrics
from ._framework import jax_module, torch_module
from ._portable_types import ExactFields, FieldBits
from ._schema import SHA256, ProtocolModel
from .artifact_values import _FileObject, _Reader
from .references import _FileIdentity

if TYPE_CHECKING:
    from ._project_lean import ProjectPlan


Reason = Literal[
    "unverified_lean",
    "unsupported_operation",
    "unsupported_option",
    "unsupported_dtype",
    "unsupported_shape",
    "unsupported_control_flow",
    "unsupported_effect",
    "mixed_frameworks",
    "unavailable_adapter",
    "unavailable_checker",
    "unavailable_source",
    "unbound_inputs",
]


class NativeObservation(ProtocolModel):
    """Distinguish observed scalars and native calls from certified evaluation."""

    route: Literal["native"]
    status: Literal["native"]
    framework: str = Field(min_length=1)
    reason: Reason | Literal["observed"]
    operation: str | None
    line: int | None
    owner: str = Field(min_length=1)
    plan: SHA256
    sources: tuple[str, ...]
    fields: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_output(self) -> NativeObservation:
        """Keep every field name unique and preserve mandatory reason detail."""
        if self.reason == "unverified_lean" and (
            self.framework != "Lean"
            or not self.operation
            or self.fields != ("value",)
            or len(self.sources) != 5
            or any(not re.fullmatch(r"[0-9a-f]{64}", s) for s in self.sources)
        ):
            raise ValueError("incomplete Lean observation")
        if (
            not all(self.fields)
            or (
                self.reason == "observed"
                and (
                    self.operation != "log"
                    or self.fields != ("value",)
                    or self.sources
                    or self.line is not None
                )
            )
            or len(set(self.fields)) != len(self.fields)
            or (
                self.reason in ("unsupported_operation", "unsupported_option")
                and not self.operation
            )
        ):
            raise ValueError("VR-NATIVE: incomplete observation")
        return self


class WorkerTrace(ProtocolModel):
    """Keep original operand positions and measured work for one CPU strategy."""

    job: SHA256
    mode: Literal["shared", "reference"]
    nodes: tuple[tuple[str, tuple[int, ...]], ...]
    occurrences: tuple[tuple[tuple[int, ...], int], ...]
    visits: tuple[int, ...]
    plans: tuple[tuple[str, ...], ...]
    costs: tuple[int, ...]
    winner: int

    @model_validator(mode="after")
    def validate_counts(self) -> WorkerTrace:
        """Each compiled slot needs a count, including unused map bodies."""
        if len(self.nodes) != len(self.visits) or any(x < 0 for x in self.visits):
            raise ValueError("invalid worker visit counts")
        if (
            not self.plans
            or any(len(plan) != len(self.nodes) for plan in self.plans)
            or len(self.costs) != len(self.plans)
            or any(c < 0 for c in self.costs)
            or self.winner != self.costs.index(min(self.costs))
        ):
            raise ValueError("invalid worker plan or cost decision")
        return self


class Arithmetic(ProtocolModel):
    """Retain the numerical scope of a checked expression and both executions."""

    route: Literal["portable"]
    status: Literal["certified"]
    framework: Literal["NumPy", "PyTorch", "JAX"]
    frontend_version: str | None = Field(default=None, exclude_if=lambda x: x is None)
    backend: Literal["exact-cpu"]
    guarantee: Literal["exact-expression-v2"]
    reason: None = None
    operation: None = None
    line: None = None
    owner: str = Field(min_length=1)
    plan: SHA256
    sources: tuple[str, ...] = Field(min_length=1)
    fields: tuple[str, ...] = Field(min_length=1)
    source_sha256: SHA256
    numpy_version: str
    checker_sha256: SHA256
    executions: tuple[str, str]
    traces: tuple[WorkerTrace, WorkerTrace] | None = Field(
        default=None, exclude_if=lambda x: x is None
    )
    exact: ExactFields
    words: FieldBits

    def checksum(self) -> str:
        """Bind the observation to all of its serialized numerical evidence."""
        payload = self.model_dump(mode="json", exclude={"receipt"})
        return hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()


class PortableObservation(Arithmetic):
    """Reject a detached field, source, order, worker or verification reference."""

    receipt: SHA256

    @model_validator(mode="after")
    def validate_output(self) -> PortableObservation:
        """Check field order, exact values and matching binary64 bits."""
        if (
            not all(self.executions)
            or len(set(self.executions)) != 2
            or (
                self.traces is not None
                and (
                    tuple(t.mode for t in self.traces) != ("shared", "reference")
                    or self.traces[0].job == self.traces[1].job
                )
            )
            or len(set(self.fields)) != len(self.fields)
            or tuple(k for k, _ in self.exact) != self.fields
            or tuple(
                (k, int.from_bytes(struct.pack(">d", float(q)), "big"))
                for k, q in self.exact
            )
            != self.words
            or self.checksum() != self.receipt
        ):
            raise ValueError("VR-STATUS inconsistent portable evidence")
        return self

    def check_scalar(self, value: float) -> None:
        """Bind the saved scalar to its checked output including the sign of zero."""
        if self.fields != ("value",) or value.hex() != float(self.exact[0][1]).hex():
            raise ValueError("VR-STATUS changed portable scalar")


class SpecificationObservation(ProtocolModel):
    """Bind a checked stage occurrence to its original proof and exact outputs."""

    route: Literal["specification"] = "specification"
    status: Literal["certified"] = "certified"
    kind: Literal["boolean-rates", "rational", "registered"]
    dependencies: tuple[tuple[str, str, str], ...] = ()
    definition: str = Field(min_length=1)
    specification_sha256: SHA256
    checker_sha256: SHA256
    owner: SHA256
    plan: SHA256
    receipt: SHA256
    fields: tuple[str, ...] = Field(min_length=1)
    exact: ExactFields
    words: FieldBits
    reason: None = None
    operation: None = None
    line: None = None

    @model_validator(mode="after")
    def validate_output(self) -> SpecificationObservation:
        """Require ordered fields with their unique binary64 encodings."""
        if (
            len(set(self.fields)) != len(self.fields)
            or tuple(k for k, _ in self.exact) != self.fields
            or self.words
            != tuple(
                (k, int.from_bytes(struct.pack(">d", float(q)), "big"))
                for k, q in self.exact
            )
        ):
            raise ValueError("inconsistent specification fields")
        return self

    def check_scalar(self, value: float) -> None:
        """Verify the indexed scalar against the original exact fraction."""
        if self.fields != ("value",) or value.hex() != float(self.exact[0][1]).hex():
            raise ValueError("changed specification scalar")


Observation = NativeObservation | PortableObservation | SpecificationObservation


@dataclass(frozen=True, slots=True)
class Group:
    """Bind unique rows in source order to a little-endian binary32 file."""

    file: _FileObject | tuple[bytes, ...]
    columns: tuple[str, ...]
    rows: tuple[int, ...]
    value: Any = field(repr=False, compare=False)

    origin: str | None = None

    def __post_init__(self):
        if isinstance(self.file, _Reader):
            object.__setattr__(self, "file", self.file._file)

    def check(self) -> str:
        """Reject a false identity, invalid selection or changed framework value."""
        return self.snapshot()[0]

    def snapshot(
        self, cache: dict[int, tuple[bytes | None, str]] | None = None
    ) -> tuple[str, np.ndarray]:
        """Read selected words from an immutable table or a verified source stream."""
        if type(self.columns) is not tuple or type(self.rows) is not tuple:
            raise _failure("VR-ENTRY: group labels and rows must be frozen")
        width = len(self.columns)
        if (
            not width
            or any(type(c) is not str or not c for c in self.columns)
            or len(set(self.columns)) != width
            or not self.rows
        ):
            raise _failure("VR-ENTRY: invalid group source or selection")

        # Revalidate each physical source once per phase. A table from a fit
        # retains the original row buffers. Only requested rows are copied.
        key = id(self.file)
        verified = cache.get(key) if cache is not None else None
        if verified is None:
            if isinstance(self.file, tuple):
                if type(self.file) is not tuple:
                    raise _failure("VR-ENTRY: group rows require a frozen tuple")
                digest = hashlib.sha256()
                for row in self.file:
                    if type(row) is not bytes or len(row) != 4 * width:
                        raise _failure("VR-ENTRY: invalid float32 row")
                    digest.update(row)
                verified = (None, digest.hexdigest())
            else:
                raw = self.file.read_bytes()
                if _FileIdentity._from_bytes(raw) != self.file.identity:
                    raise _failure("VR-ENTRY: invalid group source or selection")
                verified = (raw, self.file.identity.sha256)
            if cache is not None:
                cache[key] = verified
        raw, sha256 = verified
        if isinstance(self.file, tuple):
            length = len(self.file)
        else:
            if raw is None or len(raw) % (4 * width):
                raise _failure("VR-ENTRY: invalid group source or selection")
            length = len(raw) // (4 * width)
        if any(type(i) is not int or not 0 <= i < length for i in self.rows) or any(
            a >= b for a, b in zip(self.rows, self.rows[1:])
        ):
            raise _failure("VR-ENTRY: invalid group source or selection")
        if isinstance(self.file, tuple):
            selected = _row_values(self.file, self.rows, width)
        else:
            assert raw is not None
            selected = np.frombuffer(raw, dtype="<f4").reshape(-1, width)[
                list(self.rows)
            ]
        if not np.isfinite(selected).all():
            raise _failure("VR-ENTRY: nonfinite source coordinate")
        value = _array(self.value)
        if value is not None and value.ndim == 0 and selected.shape == (1, 1):
            selected = selected.reshape(())
        elif value is not None and value.ndim == 1 and len(self.rows) == 1:
            selected = selected[0]
        if (
            value is None
            or value.dtype != selected.dtype
            or value.shape != selected.shape
            or value.tobytes() != selected.tobytes()
        ):
            raise _failure("VR-ENTRY: group value differs from source")
        binding = (sha256, self.columns, self.rows)
        if self.origin is not None:
            return repr((self.origin, *binding)), selected
        return repr(binding), selected


@dataclass(frozen=True, slots=True, eq=False)
class _Rows:
    """Keep the authenticated file and its derived arrays inside the adapter."""

    _group: Group = field(repr=False)

    def __repr__(self) -> str:
        return f"Selected rows({len(self._group.rows)} × {len(self._group.columns)})"


@dataclass(frozen=True, slots=True, eq=False)
class _Preview:
    """Expose only the public capability decision for a bound invocation."""

    _plan: BoundPlan = field(repr=False)

    @property
    def fields(self) -> tuple[str, ...]:
        return self._plan.fields

    @property
    def eligible(self) -> bool:
        return self._plan.eligible

    @property
    def frontend(self) -> str:
        return self._plan.frontend

    @property
    def reason(self) -> Reason | None:
        return self._plan.reason

    @property
    def operation(self) -> str | None:
        return self._plan.operation

    @property
    def line(self) -> int | None:
        return self._plan.line

    def __repr__(self) -> str:
        return repr(self._plan)


@dataclass(frozen=True, slots=True, eq=False)
class BoundPlan:
    """Process-local inspection result, including the original argument identities."""

    route: Literal["native", "portable"]
    frontend: str
    reason: Reason | None
    operation: str | None
    line: int | None
    expression: _metric_numpy.Admission | None = field(repr=False)
    sources: tuple[str, ...] = field(repr=False)
    digest: str = field(repr=False)
    _fn: Callable[..., Any] = field(repr=False)
    _args: tuple[Any, ...] = field(repr=False)
    _kwargs: tuple[tuple[str, Any], ...] = field(repr=False)

    @property
    def fields(self) -> tuple[str, ...]:
        """Show only the statically available names."""
        return (
            tuple(name for name, _ in self.expression.request.fields)
            if self.expression
            else ()
        )

    @property
    def eligible(self) -> bool:
        """An eligible call still needs successful independent verification."""
        return self.expression is not None

    def __repr__(self) -> str:
        return (
            f"Metric preview({self.frontend}, fields={self.fields!r}, "
            f"eligible={self.eligible}, reason={self.reason!r})"
        )

    def __reduce__(self) -> Any:
        """Forbid treating a live preview as a durable authorization."""
        raise TypeError("VR-TOOLS: bound plans are process-local")


@dataclass(frozen=True, slots=True)
class Result:
    """Keep scalar order and native invocation evidence together."""

    fields: tuple[tuple[str, float], ...]
    evidence: Observation
    named: bool = False

    @property
    def value(self) -> float:
        """Return a scalar only for a scalar request."""
        if len(self.fields) != 1:
            raise ValueError("select one named metric field")
        return self.fields[0][1]

    @property
    def status(self) -> str:
        """Expose the guarantee of every field."""
        return self.evidence.status


def _framework(x: Any) -> str | None:
    """Identify installed array classes without importing optional libraries."""
    if issubclass(type(x), np.ndarray | np.generic):
        return "NumPy"
    for module, cls, name in (("torch", "Tensor", "PyTorch"), ("jax", "Array", "JAX")):
        lib = sys.modules.get(module)
        if lib is not None and issubclass(type(x), vars(lib).get(cls, ())):
            return name
    return None


def _array(x: Any) -> Any:
    """Read exact array bytes for guards without calling user conversion hooks."""
    if type(x) is np.ndarray or issubclass(type(x), np.generic):
        return np.asarray(x)
    torch = sys.modules.get("torch")
    if torch is not None and (type(x) is torch.Tensor or type(x) is torch.nn.Parameter):
        if x.layout == sys.modules["torch"].strided and x.device.type != "meta":
            tensor = x.detach().cpu().resolve_conj().resolve_neg()
            if tensor.is_quantized:
                return tensor.int_repr().numpy()
            if str(tensor.dtype) in ("torch.bfloat16", "torch.complex32") or str(
                tensor.dtype
            ).startswith("torch.float8"):
                return (
                    tensor.contiguous()
                    .reshape(-1)
                    .view(sys.modules["torch"].uint8)
                    .numpy()
                )
            return tensor.numpy()
    if _framework(x) == "JAX" and type(x).__module__.startswith(("jaxlib.", "jax.")):
        return np.asarray(x)
    return None


def _names(code: types.CodeType) -> tuple[str, ...]:
    """Include global and attribute reads from every nested lexical scope."""
    names = dict.fromkeys(code.co_names)
    for item in code.co_consts:
        if type(item) is types.CodeType:
            names.update(dict.fromkeys(_names(item)))
    return tuple(names)


def _cell_guard(cell: types.CellType, seen: set[int], reusable: bool) -> Any:
    """Leave empty closure cells for the original callable to diagnose."""
    try:
        value = cell.cell_contents
    except ValueError:
        return ("empty", id(cell))
    return _guard(value, seen, reusable=reusable)


def _builtin_class(x: Any) -> bool:
    """Recognize fixed built-in class identities without user equality hooks."""
    return type(x) is type and any(
        x is builtin
        for builtin in (
            int,
            bool,
            str,
            bytes,
            float,
            complex,
            list,
            tuple,
            dict,
            set,
            frozenset,
            bytearray,
            range,
            memoryview,
        )
    )


def _gradient(x: Any) -> Any:
    """Observe manually assigned nonleaf gradients even without retention."""
    if x.is_leaf or x.retains_grad:
        return x.grad
    # PyTorch warns on an absent nonleaf gradient. A manually populated
    # gradient is still readable and must participate in the snapshot.
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message="The .grad attribute of a Tensor that is not a leaf Tensor",
            category=UserWarning,
        )
        return x.grad


def _quantization(x: Any) -> Any:
    """Bind the real meaning of the integer payload independently of its bytes."""
    if not x.is_quantized:
        return None
    scheme = str(x.qscheme())
    if scheme.startswith("torch.per_channel_"):
        scales = x.q_per_channel_scales().cpu().numpy()
        offsets = x.q_per_channel_zero_points().cpu().numpy()
        return (
            scheme,
            x.q_per_channel_axis(),
            scales.dtype.str,
            scales.tobytes(),
            offsets.dtype.str,
            offsets.tobytes(),
        )
    return (scheme, x.q_scale(), x.q_zero_point())


def _guard_item(value: Any, seen: set[int], reusable: bool) -> Any:
    """A module in data has no static attribute path to revalidate."""
    if reusable and type(value) is types.ModuleType:
        raise _failure("VR-TOOLS: cannot revalidate module data")
    return _guard(value, seen, reusable=reusable)


def _guard(x: Any, seen: set[int] | None = None, *, reusable: bool = False) -> Any:
    """Snapshot each reachable mutable object once, retaining every identity edge."""
    if type(x) in (int, str, bool, float, complex, bytes, type(None)):
        return (type(x).__name__, marshal.dumps(x))
    if seen is None:
        seen = set()
    if id(x) in seen:
        return id(x)
    seen.add(id(x))
    if type(x) in (tuple, list):
        return (id(x), tuple(_guard_item(v, seen, reusable) for v in x))
    if type(x) is types.SimpleNamespace:
        return (id(x), _guard(vars(x), seen, reusable=reusable))
    if type(x) is dict:
        return (
            id(x),
            tuple(
                (_guard_item(k, seen, reusable), _guard_item(v, seen, reusable))
                for k, v in x.items()
            ),
        )
    if type(x) is types.FunctionType:
        return (
            id(x),
            marshal.dumps(x.__code__),
            _guard(x.__defaults__, seen, reusable=reusable),
            _guard(x.__kwdefaults__, seen, reusable=reusable),
            id(vars(x).get("__viper_metric__")),
            _module_members(x, seen, reusable=reusable),
            tuple(
                (name, _guard(x.__globals__[name], seen, reusable=reusable))
                for name in _names(x.__code__)
                if name in x.__globals__ and x.__globals__[name] is not x
            ),
            tuple(_cell_guard(c, seen, reusable=reusable) for c in x.__closure__ or ()),
        )
    if type(x) is types.ModuleType:
        version = vars(x).get("__version__")
        return (id(x), version if type(version) is str else id(version))
    a = _array(x)
    if a is not None:
        if reusable and a.dtype.hasobject:
            raise _failure("VR-TOOLS: cannot revalidate an object array binding")
        return (
            id(x),
            a.flags.num if type(x) is np.ndarray else None,
            str(a.dtype),
            a.shape,
            a.strides,
            (
                str(x.device),
                str(x.dtype),
                tuple(x.shape),
                x.requires_grad,
                tuple(x.stride()),
                x.storage_offset(),
                x.is_leaf,
                x.retains_grad,
                x.is_conj(),
                x.is_neg(),
                _quantization(x),
                _guard(_gradient(x), seen, reusable=reusable),
            )
            if _framework(x) == "PyTorch"
            else None,
            hashlib.sha256(a.tobytes()).digest(),
        )
    if reusable and _framework(x) is not None:
        raise _failure("VR-TOOLS: cannot revalidate an opaque array binding")
    if type(x) in (bytearray, memoryview):
        return (id(x), bytes(x))
    if type(x) in (set, frozenset):
        return (id(x), sorted(repr(_guard_item(v, seen, reusable)) for v in x))
    if type(x) is types.BuiltinFunctionType:
        receiver = x.__self__
        if reusable:
            # A module-level runtime function (math.log, for example) is
            # different from a method reading mutable module contents.
            owner = x.__module__
            if (
                type(receiver) is types.ModuleType
                and type(owner) is str
                and owner in sys.stdlib_module_names
                and sys.modules.get(owner) is receiver
                and vars(receiver).get(x.__name__) is x
            ):
                return (id(x), _guard(receiver, seen, reusable=True))
            _check_option(receiver)
        return (id(x), _guard_item(receiver, seen, reusable))
    # Keep opaque inputs usable for immediate native execution. Identity
    # alone cannot establish that a mutable option stayed unchanged.
    if reusable and type(x) not in (
        types.MethodDescriptorType,
        types.WrapperDescriptorType,
        types.CodeType,
        range,
        np.ufunc,
        type(np.dot),
        type(Ellipsis),
        type(NotImplemented),
    ):
        if _builtin_class(x):
            return id(x)
        # Modules reached from a library implementation can reference
        # their own classes (for example JAX's internal tracer). Preserve
        # the binding only when the loaded library owns that exact class.
        if type(x) is type:
            module = x.__module__
            if type(module) is str and module.partition(".")[0] in (
                "numpy",
                "jax",
                "jaxlib",
                "torch",
            ):
                package = sys.modules.get(module)
                if package is not None and vars(package).get(x.__name__) is x:
                    return id(x)
        torch = sys.modules.get("torch")
        jaxlib = sys.modules.get("jaxlib._jax")
        if jaxlib is not None and type(x) is vars(jaxlib).get("PjitFunction"):
            return id(x)
        if torch is None or type(x) not in (torch.dtype, torch.device, torch.layout):
            raise _failure("VR-TOOLS: cannot revalidate an opaque binding")
    return id(x)


def _source(fn: Callable[..., Any]) -> tuple[str, int]:
    """Recover source without executing decorators, defaults or annotations."""
    try:
        lines, line = inspect.getsourcelines(fn)
    except (OSError, TypeError):
        return "", 0
    return textwrap.dedent("".join(lines)), line


def _binding(fn: types.FunctionType, name: str) -> Any:
    """Read an enclosing value by its lexical name, without descriptor access."""
    if name in fn.__code__.co_freevars:
        pos = fn.__code__.co_freevars.index(name)
        try:
            return (fn.__closure__ or ())[pos].cell_contents
        except (ValueError, IndexError):
            return None
    if name in fn.__code__.co_varnames:
        return None
    return fn.__globals__.get(name)


def _module_members(
    fn: types.FunctionType, seen: set[int], reusable: bool
) -> tuple[Any, ...]:
    """Snapshot referenced module members, including closure and nested aliases."""
    names = _names(fn.__code__)
    pending = [_binding(fn, n) for n in names + fn.__code__.co_freevars]
    pending.extend(fn.__globals__[n] for n in names if n in fn.__globals__)
    pending.extend(fn.__defaults__ or ())
    pending.extend((fn.__kwdefaults__ or {}).values())
    visited: set[int] = set()
    members = []
    while pending:
        module = pending.pop()
        if type(module) is not types.ModuleType or id(module) in visited:
            continue
        visited.add(id(module))
        table = vars(module)
        for name in names:
            if name in table:
                value = table[name]
                if type(value) is types.ModuleType:
                    pending.append(value)
                members.append(
                    (
                        id(module),
                        name,
                        id(value),
                        _guard(value, seen, reusable=reusable),
                    )
                )
    return tuple(members)


def _foreign_operation(fn: types.FunctionType, receiver: ast.expr) -> bool:
    """Reject lookalike module functions while leaving array methods alone."""
    path = []
    while isinstance(receiver, ast.Attribute):
        path.append(receiver.attr)
        receiver = receiver.value
    if not isinstance(receiver, ast.Name):
        return False
    lib = _binding(fn, receiver.id)
    if type(lib) is not types.ModuleType:
        return False
    for part in reversed(path):
        lib = vars(lib).get(part)
        if type(lib) is not types.ModuleType:
            return True
    return all(
        lib is not m
        for m in (np, sys.modules.get("torch"), sys.modules.get("jax.numpy"))
    )


def _library_function(fn: types.FunctionType, name: str) -> bool:
    """Match direct imports by identity without invoking a helper or lazy adapter."""
    bound = _binding(fn, name)
    return bound is not None and any(
        type(module) is types.ModuleType and vars(module).get(name) is bound
        for module in (np, sys.modules.get("torch"), sys.modules.get("jax.numpy"))
    )


def _limit(
    fn: types.FunctionType, source: str, line: int
) -> tuple[Reason, str | None, int | None] | None:
    """Locate the first explicit capability limit before missing optional evidence."""
    if not source:
        return "unavailable_source", None, None
    try:
        tree = ast.parse(source)
    except SyntaxError:
        # A lambda embedded in a larger expression may lack a standalone fragment.
        return "unavailable_source", None, None
    body = tree.body[0]
    nodes = (
        [n for s in body.body for n in ast.walk(s)]
        if isinstance(body, ast.FunctionDef)
        else list(ast.walk(tree))
    )
    for n in sorted(
        nodes, key=lambda n: (getattr(n, "lineno", 0), getattr(n, "col_offset", 0))
    ):
        where = line + getattr(n, "lineno", 1) - 1
        if isinstance(
            n, (ast.If, ast.IfExp, ast.For, ast.While, ast.Match, ast.BoolOp, ast.Try)
        ):
            return "unsupported_control_flow", type(n).__name__, where
        if isinstance(
            n,
            (
                ast.AugAssign,
                ast.Global,
                ast.Nonlocal,
                ast.Delete,
                ast.NamedExpr,
                ast.Raise,
            ),
        ) or (
            isinstance(n, (ast.Attribute, ast.Subscript))
            and isinstance(n.ctx, ast.Store)
        ):
            return "unsupported_effect", type(n).__name__, where
        if isinstance(n, ast.Call):
            op = ast.unparse(n.func)
            name = op.split(".")[-1]
            if name in (
                "append",
                "extend",
                "write",
                "print",
                "update",
                "add_",
                "copy_",
                "random",
                "rand",
                "randn",
            ) or name.endswith("_"):
                return "unsupported_effect", op, where
            if isinstance(n.func, ast.Attribute) and _foreign_operation(
                fn, n.func.value
            ):
                return "unsupported_operation", op, where
            if isinstance(n.func, ast.Name) and not _library_function(fn, name):
                return "unsupported_operation", op, where
            if name not in _portable_numpy.OPERATION_NAMES:
                return "unsupported_operation", op, where
            for kw in n.keywords:
                if kw.arg in ("out", "where", "dtype", "mask") or (
                    kw.arg
                    in ("correction", "ddof", "dim", "axis", "keepdim", "keepdims")
                    and not (isinstance(kw.value, ast.Constant) and kw.value.value == 0)
                ):
                    return "unsupported_option", op, where
    return None


def _unwrap(x: Any) -> Any:
    """Pass the selected original framework value at native entry."""
    return x.value if type(x) is Group else x


def _check_option(x: Any, seen: frozenset[int] = frozenset()) -> None:
    """Restrict stored arguments to values covered by recursive data guards."""
    if id(x) in seen:
        return
    seen = seen | {id(x)}
    if _builtin_class(x) or type(x) in (
        int,
        float,
        bool,
        complex,
        str,
        bytes,
        bytearray,
        range,
        type(None),
    ):
        return
    if type(x) in (tuple, list, set, frozenset):
        for value in x:
            _check_option(value, seen)
        return
    if type(x) is dict:
        for key, value in x.items():
            _check_option(key, seen)
            _check_option(value, seen)
        return
    if type(x) is types.SimpleNamespace:
        _check_option(vars(x), seen)
        return
    if type(x) is types.BuiltinFunctionType:
        _check_option(x.__self__, seen)
        return
    # Array payload, metadata and opaque subclass checks are in _guard.
    if _framework(x) is not None:
        return
    torch = sys.modules.get("torch")
    if torch is not None and type(x) in (torch.dtype, torch.device, torch.layout):
        return
    raise _failure("VR-TOOLS: cannot revalidate an opaque option")


def _operands(bound: inspect.BoundArguments) -> tuple[tuple[str, Any], ...]:
    """Keep caller objects and their order, excluding temporary bind containers."""
    items = []
    for name, value in bound.arguments.items():
        kind = bound.signature.parameters[name].kind
        if kind is inspect.Parameter.VAR_POSITIONAL:
            items.extend((f"*{name}[{i}]", arg) for i, arg in enumerate(value))
        elif kind is inspect.Parameter.VAR_KEYWORD:
            items.extend((f"**{name}[{key!r}]", arg) for key, arg in value.items())
        else:
            items.append((name, value))
    return tuple(items)


def prepare(
    fn: Callable[..., Any],
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
    *,
    reusable: bool = False,
) -> BoundPlan:
    """Freeze one complete invocation. Never call the metric or trace Python here."""
    if (
        type(fn) is not types.FunctionType
        or hasattr(fn, "__wrapped__")
        or hasattr(fn, "__signature__")
        or fn.__code__.co_flags
        & (inspect.CO_COROUTINE | inspect.CO_GENERATOR | inspect.CO_ASYNC_GENERATOR)
    ):
        raise TypeError("VR-TOOLS: expected an ordinary stateless function")
    # A Python 3.14 function may compute arbitrary annotations on first access.
    # Bind its actual calling convention without accessing its annotation thunk.
    layout = types.FunctionType(
        fn.__code__, {}, fn.__name__, fn.__defaults__, fn.__closure__
    )
    layout.__kwdefaults__ = fn.__kwdefaults__
    signature = inspect.signature(layout, follow_wrapped=False)
    args = tuple(x._group if type(x) is _Rows else x for x in args)
    kwargs = {k: x._group if type(x) is _Rows else x for k, x in kwargs.items()}
    bound = signature.bind(*args, **kwargs)
    bindings = _operands(bound)
    groups = [(name, x) for name, x in bindings if type(x) is Group]
    reads: dict[int, tuple[bytes | None, str]] = {}
    snapshots = {name: x.snapshot(reads) for name, x in groups}
    sources = tuple(f"{name}={data[0]}" for name, data in snapshots.items())
    if groups and any(x.columns != groups[0][1].columns for _, x in groups):
        raise _failure("VR-ENTRY: group feature order differs")
    values = tuple(_unwrap(v) for _, v in bindings)
    if reusable:
        # Include omitted positional and keyword-only defaults. Keep the
        # original bindings for source, route and calling convention.
        bound.apply_defaults()
        for _, value in _operands(bound):
            _check_option(_unwrap(value))
    frameworks = tuple(dict.fromkeys(f for x in values if (f := _framework(x))))
    frontend = "+".join(frameworks) or "Python"
    source, line = _source(fn)
    limit = _limit(fn, source, line)
    if limit is None and len(frameworks) > 1:
        limit = ("mixed_frameworks", frontend, None)
    for x in values:
        if limit is None and _framework(x):
            if str(x.dtype) not in ("torch.float32", "float32"):
                limit = ("unsupported_dtype", str(x.dtype), None)
            elif len(x.shape) > 2:
                limit = ("unsupported_shape", str(tuple(x.shape)), None)
    expression = None
    if (
        limit is None
        and frontend in ("NumPy", "PyTorch", "JAX")
        and groups
        and len(groups) == len(bindings)
    ):
        try:
            decision = _metric_numpy.admit(
                fn, dict(groups), snapshots, sources, frontend
            )
        except _metric_numpy.CheckerUnavailable:
            if not reusable:
                raise
            decision = "unavailable_checker"
        if isinstance(decision, _metric_numpy.Admission):
            expression = decision
        elif type(decision) is str and decision in get_args(Reason):
            limit = (decision, fn.__name__, line)
        else:
            raise _failure("VR-STOP invalid compiler admission")
    if limit is None and groups and len(groups) < len(bindings):
        extras = [(name, x) for name, x in bindings if type(x) is not Group]
        if all(_framework(x) is None for _, x in extras):
            limit = ("unsupported_option", extras[0][0], line)
    if limit is None and expression is None:
        limit = (
            "unavailable_adapter"
            if sources and len(sources) == len(bindings)
            else "unbound_inputs",
            None,
            None,
        )
    filename = Path(fn.__code__.co_filename)
    file_digest = (
        hashlib.sha256(filename.read_bytes()).digest() if filename.is_file() else None
    )
    key = (
        os.getpid(),
        # Re-admission reconstructs the closed expression and checks library
        # member identities. Only a native plan can enter the original Python
        # body and therefore needs replayable internals of opaque helpers.
        _guard(fn, reusable=reusable)
        if expression is None
        else (id(fn), marshal.dumps(fn.__code__), id(vars(fn).get("__viper_metric__"))),
        source,
        file_digest,
        frontend,
        limit,
        expression.fingerprint if expression else None,
        sources,
        len(args),
        tuple(kwargs),
        tuple(
            (name, id(x), _guard(_unwrap(x), reusable=reusable)) for name, x in bindings
        ),
    )
    digest = hashlib.sha256(repr(key).encode()).hexdigest()
    return BoundPlan(
        "portable" if expression is not None else "native",
        frontend,
        *(limit if limit else (None, None, None)),
        expression,
        sources,
        digest,
        fn,
        args,
        tuple(kwargs.items()),
    )


def _scalar(x: Any) -> float:
    """Preserve finite scalar validation at the original measurement boundary."""
    if _framework(x) and len(x.shape) != 0:
        raise ValueError("VR-NATIVE: expected scalar metric result")
    value = float(x)
    if not math.isfinite(value):
        raise ValueError("VR-NATIVE: nonfinite metric result")
    return value


def execute_bound(
    plan: BoundPlan,
    *,
    scalar: bool = False,
    reusable: bool = False,
    publish: Callable[[BoundPlan, str], Any] | None = None,
    fallback: ProjectPlan | None = None,
) -> Any:
    """Recheck guards and enter the original callable once, without retry."""
    if plan.reason == "unavailable_checker":
        raise _failure("VR-STOP exact CPU checker missing at inspection")
    if len(dict(plan._kwargs)) != len(plan._kwargs):
        raise _failure("VR-TOOLS: duplicate bound arguments")
    try:
        current = prepare(plan._fn, plan._args, dict(plan._kwargs), reusable=reusable)
    except TypeError as exc:
        raise _failure("VR-TOOLS: changed callable or argument layout") from exc
    if (
        current.digest != plan.digest
        or current.route != plan.route
        or current.frontend != plan.frontend
        or current.reason != plan.reason
        or current.operation != plan.operation
        or current.line != plan.line
        or current.sources != plan.sources
        or current.expression != plan.expression
    ):
        raise _failure("VR-TOOLS: stale compilation or changed binding")
    owner = uuid.uuid4().hex
    if current.expression is not None:
        if publish is not None:
            return publish(current, owner)

        if scalar and current.expression.trace.named:
            raise ValueError("VR-ENTRY: expected a scalar metric")
        return _metric_numpy.execute(
            current.expression, current.digest, current.sources, owner
        )
    if plan.reason is None:
        raise _failure("VR-NATIVE missing capability decision")
    if fallback is not None:
        # Only an unsupported operation or input can select the fallback.
        # A failed checker, changed binding or Python error must propagate.
        if plan.reason not in (
            "unsupported_control_flow",
            "unsupported_operation",
            "unsupported_option",
            "unbound_inputs",
        ):
            raise metrics.MetricError(f"invalid Lean fallback route: {plan.reason}")
        return project_result(fallback, plan._args, dict(plan._kwargs), plan._fn)
    raw = plan._fn(
        *map(_unwrap, plan._args), **{k: _unwrap(v) for k, v in plan._kwargs}
    )
    return native_output(
        raw,
        plan.frontend,
        plan.reason,
        plan.operation,
        plan.line,
        owner,
        plan.digest,
        plan.sources,
        scalar,
    )


def project_result(
    project: ProjectPlan,
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
    implementation: Callable[..., Any] | None = None,
) -> Result:
    """Compare exact integers before conversion to a recorded binary64 scalar."""
    if (implementation is None) != (project.python_sha256 is None):
        raise metrics.MetricError("project Lean evaluation mode changed")
    raw, sources = project.evaluate(*args, **kwargs)
    if implementation is not None:
        actual = implementation(*args, **kwargs)
        if hashlib.sha256(project.argument(*args, **kwargs)).hexdigest() != sources[-2]:
            raise metrics.MetricError("Python changed project Lean inputs")
        if type(actual) is not int or actual != raw:
            raise metrics.MetricError("Python result disagrees with project Lean")
    return native_output(
        raw,
        "Lean",
        "unverified_lean",
        project.spec.definition,
        None,
        uuid.uuid4().hex,
        project.identity,
        sources,
    )


def native_output(
    raw: Any,
    framework: str,
    reason: Reason,
    operation: str | None,
    line: int | None,
    owner: str,
    digest: str,
    sources: tuple[str, ...],
    scalar: bool = False,
) -> Result:
    """Check finite scalar or named fields and retain the native evidence."""
    if isinstance(raw, dict):
        if scalar or not raw or any(type(k) is not str or not k for k in raw):
            raise ValueError("VR-NATIVE: invalid scalar or named output")
        fields = tuple((name, _scalar(v)) for name, v in raw.items())
    else:
        fields = (("value", _scalar(raw)),)
    evidence = NativeObservation(
        route="native",
        status="native",
        framework=framework,
        reason=reason,
        operation=operation,
        line=line,
        owner=owner,
        fields=tuple(name for name, _ in fields),
        plan=digest,
        sources=sources,
    )
    return Result(fields, evidence, named=isinstance(raw, dict))


def _failure(message: str) -> ValueError:
    """Load the verification exception after the metric schema is initialized."""
    return evidence.VerificationError(message)


def observed_scalar(value: Any) -> Result:
    """Capture one finite floating-point scalar without invoking a metric."""
    framework = _framework(value)
    if type(value) is float:
        scalar = value
    elif framework == "PyTorch":
        torch = sys.modules["torch"]
        if (
            type(value) not in (torch.Tensor, torch.nn.Parameter)
            or value.ndim != 0
            or not value.is_floating_point()
            or value.layout != torch.strided
            or value.device.type == "meta"
        ):
            raise TypeError("log expects a floating-point scalar")
        scalar = float(value.detach().item())
    elif framework in ("NumPy", "JAX"):
        array = _array(value)
        if (
            array is None
            or array.ndim != 0
            or (array.dtype.kind != "f" and str(array.dtype) != "bfloat16")
            or array.dtype.itemsize > 8
        ):
            raise TypeError("log expects a floating-point scalar through binary64")
        scalar = float(array.item())
    else:
        raise TypeError("log expects a floating-point scalar")
    if not math.isfinite(scalar):
        raise ValueError("log expects a finite scalar")
    observation = NativeObservation(
        route="native",
        status="native",
        framework=framework or "Python",
        reason="observed",
        operation="log",
        line=None,
        owner=uuid.uuid4().hex,
        plan=hashlib.sha256(b"viper/observed-scalar/1").hexdigest(),
        sources=(),
        fields=("value",),
    )
    return Result((("value", scalar),), observation)


def stateful_observation(
    fn: Callable[..., Any], args: tuple[Any, ...]
) -> NativeObservation:
    """Identify an accumulated-state invocation without inspecting state."""
    frameworks = tuple(dict.fromkeys(f for x in args if (f := _framework(x))))
    return NativeObservation(
        route="native",
        status="native",
        framework="+".join(frameworks) or "Python",
        reason="unsupported_effect",
        operation="stateful lifecycle",
        line=None,
        owner=uuid.uuid4().hex,
        plan=hashlib.sha256(marshal.dumps(fn.__code__)).hexdigest(),
        sources=(),
        fields=("value",),
    )


def inspect_metric(fn: Any) -> None:
    """Accept ordinary stateless callables and preserve entity-only restrictions."""
    if type(fn) is not types.FunctionType:
        raise TypeError("VR-TOOLS: expected an ordinary stateless function")
    definition = vars(fn).get("__viper_metric__")
    if definition is not None and (
        type(definition) is not metrics.MetricDefinition
        or definition.mode != "stateless"
        or definition.joint is not None
    ):
        raise TypeError("VR-TOOLS: entity roles require diagnostic bindings")


def _row_values(
    rows: tuple[bytes, ...], positions: tuple[int, ...], width: int
) -> np.ndarray:
    words = b"".join(rows[i] for i in positions)
    return np.frombuffer(words, dtype="<f4").reshape(len(positions), width).copy()


def _selected_value(value: np.ndarray, backend: str, shape: str) -> Any:
    """Materialize a requested rank with the original binary32 representation."""
    if shape != "matrix":
        if len(value) != 1 or (shape == "scalar" and value.shape[1] != 1):
            raise _failure("vectors need one row and scalars need one cell")
        value = value[0] if shape == "vector" else value.reshape(())
    if backend == "torch":
        torch = torch_module()

        return torch.from_numpy(value)
    if backend == "jax":
        jnp = jax_module().numpy

        return jnp.asarray(value)
    return value


def selected_rows(
    rows,
    columns,
    selections,
    source,
    *,
    backend: Literal["numpy", "torch", "jax"] = "numpy",
    shape: Literal["matrix", "vector", "scalar"] = "matrix",
):
    """Construct the private backing value once for all selected roles."""
    if type(backend) is not str or backend not in ("numpy", "torch", "jax"):
        raise _failure("expected backend numpy, torch or jax")
    if type(shape) is not str or shape not in ("matrix", "vector", "scalar"):
        raise _failure("expected shape matrix, vector or scalar")
    if (
        type(columns) is not tuple
        or not columns
        or any(type(name) is not str or not name for name in columns)
        or len(set(columns)) != len(columns)
        or type(source) is not str
        or not source
        or not selections
        or type(rows) is not tuple
    ):
        raise _failure("expected immutable source rows and named selections")
    if any(type(row) is not bytes or len(row) != 4 * len(columns) for row in rows):
        raise _failure("invalid float32 row")
    result = {}
    for role, positions in selections.items():
        positions = tuple(positions)
        if (
            type(role) is not str
            or not role
            or not positions
            or any(type(i) is not int or not 0 <= i < len(rows) for i in positions)
            or any(i >= j for i, j in zip(positions, positions[1:]))
        ):
            raise _failure("invalid row position")
        result[role] = _Rows(
            Group(
                rows,
                columns,
                positions,
                _selected_value(
                    _row_values(rows, positions, len(columns)), backend, shape
                ),
                origin=source,
            )
        )
    return result


def snapshot_inputs(
    args: tuple[Any, ...], kwargs: dict[str, Any]
) -> tuple[tuple[Any, ...], dict[str, Any]]:
    """Bind live vectors to immutable binary32 rows for a certified request.

    Retain the original arrays so admission and execution can both detect
    changes. Each distinct object occupies one row, even when passed twice.
    """
    values = (*args, *kwargs.values())
    if all(type(x) is _Rows or type(x) is Group for x in values):
        return args, kwargs
    unique = {id(x): x for x in values}
    framework = _framework(values[0])
    if framework is None or any(_framework(x) != framework for x in unique.values()):
        raise _failure("VR-ENTRY: expected live vectors from one array framework")
    arrays = tuple(_array(x) for x in unique.values())
    if any(a is None or a.dtype != np.dtype("<f4") for a in arrays):
        raise _failure("VR-ENTRY: certified vector inputs require float32")
    shape = arrays[0].shape
    if len(shape) != 1 or not shape[0] or any(a.shape != shape for a in arrays):
        raise _failure("VR-ENTRY: expected nonempty vectors of equal length")

    rows = tuple(a.tobytes() for a in arrays)
    columns = tuple(str(i) for i in range(shape[0]))
    groups = {
        key: Group(rows, columns, (i,), value, origin=f"{framework} snapshot")
        for i, (key, value) in enumerate(unique.items())
    }
    return tuple(groups[id(x)] for x in args), {
        name: groups[id(x)] for name, x in kwargs.items()
    }
