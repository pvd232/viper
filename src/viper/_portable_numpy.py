"""Admit straight-line array metrics and check the original operation order.

Capture returns a private expression tree. The plan adapter binds the bilinear
subset to existing producer rows. Only the worker workflow verifies results.
"""

from __future__ import annotations

import ast
import hashlib
import inspect
import math
import sys
import textwrap
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from types import CodeType, FunctionType, ModuleType
from typing import Any, Literal, NamedTuple

import numpy as np
from numpy.lib.mixins import NDArrayOperatorsMixin

from . import _array_algebra as algebra
from . import _plan_formulas as formulas
from . import _portable_expression as expr
from . import _portable_plan as plans
from . import _portable_tree as tree
from ._deferred import _portable_tensors as tensors
from ._entity_resolution import EntitySource, selected_rows
from ._file_identity import open_file
from ._portable_types import Axis, Rational
from .evidence import VerificationError
from .references import _FileIdentity


class Unsupported(Exception):
    """Signal a capability miss during admission, before executing a metric."""


class Ref(NamedTuple):
    """Identify a parameter or the result of one operation by occurrence."""

    slot: int


_Literal = int | float | bool
_Operand = Ref | _Literal


class Call(NamedTuple):
    """Preserve argument positions and explicit options even when redundant."""

    op: str
    args: tuple[_Operand, ...]
    options: tuple[tuple[str, _Literal], ...]


class Event(NamedTuple):
    """Record an actual dispatch site or a single physical JAX equation."""

    kind: str
    call: Call
    shape: tuple[int, ...] = ()


class Observed(NamedTuple):
    """Retain library observations separately from source calls and V2 nodes."""

    inputs: tuple[tuple[str, tuple[int, ...]], ...]
    named: bool
    events: tuple[Event, ...]
    outputs: tuple[tuple[str, Ref], ...]
    specialization: str = ""
    eager: int = 0


@dataclass(frozen=True)
class Capture:
    """Hold the checked source interpretation for one specialization in memory."""

    source_sha256: str
    named: bool
    numpy_version: str
    framework: Literal["NumPy", "PyTorch", "JAX"]
    frontend_version: str
    specialization: str
    inputs: tuple[tuple[str, tuple[int, ...]], ...]
    axis: Axis
    operations: tuple[Call, ...]
    outputs: tuple[tuple[str, Ref], ...]
    fields: tuple[tuple[str, tree.Node], ...]
    observed: Observed


_REDUCTIONS = ("mean", "sum", "prod", "var")
_BINARY: dict[type[ast.operator], str] = {
    ast.Add: "add",
    ast.Sub: "subtract",
    ast.Mult: "multiply",
    ast.Div: "divide",
    ast.MatMult: "matmul",
    ast.Pow: "power",
}
# Resolve each spelling by actual library identity before canonicalizing its
# semantics. Frontend admission and user-facing preview use the same vocabulary.
_ALIASES = {"pow": "power", "true_divide": "divide"}
OPERATION_NAMES = (*_REDUCTIONS, "dot", "square", *_BINARY.values(), *_ALIASES)
_FUNCTIONS = {name: vars(np)[name] for name in OPERATION_NAMES if name in vars(np)}


def operation_name(name: str) -> str:
    """Use a shared wire name for equivalent framework entry points."""
    return _ALIASES.get(name, name)


def _loaded_dependency(name: str, *args: Any, **kwargs: Any) -> ModuleType:
    """Allow C dispatch to resolve an already loaded numerical dependency only."""
    if name not in ("torch", "numpy", "ml_dtypes") or name not in sys.modules:
        raise VerificationError("VR-TOOLS unexpected dependency during capture")
    return sys.modules[name]


def _literal(node: ast.expr) -> _Literal:
    """Admit only literal options and finite real constants, preserving signs."""
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        if type(node.value) is float and not math.isfinite(node.value):
            raise Unsupported("unsupported_dtype")
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        value = _literal(node.operand)
        if type(value) is not bool:
            return -value
    raise Unsupported("unsupported_option")


def same(a: object, b: object) -> bool:
    """Compare traces and code constants with exact literal types and zero signs."""
    if type(a) is not type(b):
        return False
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b, strict=True))
    if isinstance(a, float) and isinstance(b, float):
        return a.hex() == b.hex()
    return type(a) in (int, str, bool, bytes, type(None)) and a == b


def _source(
    fn: Callable[..., Any],
    names: tuple[str, ...],
    module: ModuleType,
    functions: dict[str, Any],
) -> tuple[str, FunctionType, list[Call], tuple[tuple[str, Ref], ...], bool]:
    """Read a closed subset of the original function without running Python helpers."""
    if (
        type(fn) is not FunctionType
        or fn.__closure__
        or fn.__defaults__
        or fn.__kwdefaults__
    ):
        raise Unsupported("unavailable_source")
    try:
        source = textwrap.dedent(inspect.getsource(fn))
        parsed = ast.parse(source)
    except (OSError, TypeError, SyntaxError) as exc:
        raise Unsupported("unavailable_source") from exc
    if len(parsed.body) != 1 or not isinstance(parsed.body[0], ast.FunctionDef):
        raise Unsupported("unavailable_source")
    definition = parsed.body[0]
    args = definition.args
    if (
        args.posonlyargs
        or args.kwonlyargs
        or args.vararg
        or args.kwarg
        or args.defaults
        or tuple(a.arg for a in args.args) != names
    ):
        raise Unsupported("unbound_inputs")
    if not isinstance(definition.body[-1], ast.Return):
        raise Unsupported("unsupported_control_flow")
    scope: dict[str, _Operand] = {name: Ref(i) for i, name in enumerate(names)}
    calls: list[Call] = []
    libraries: dict[str, Any] = {}

    def visit(node: ast.expr) -> _Operand:
        """Record the source operands and the expected NumPy entry point in order."""
        options: tuple[tuple[str, _Literal], ...] = ()
        if isinstance(node, ast.Name) and node.id in scope:
            return scope[node.id]
        if isinstance(node, (ast.Constant, ast.UnaryOp)):
            return _literal(node)
        if isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
            op = _BINARY[type(node.op)]
            operands = (visit(node.left), visit(node.right))
        elif isinstance(node, ast.Subscript):
            op = "index"
            operands = (visit(node.value), _literal(node.slice))
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            receiver, member = node.func.value, node.func.attr
            if any(k.arg is None for k in node.keywords):
                raise Unsupported("unsupported_option")
            options = tuple(
                (k.arg, _literal(k.value)) for k in node.keywords if k.arg is not None
            )
            if isinstance(receiver, ast.Name) and receiver.id not in scope:
                if (
                    fn.__globals__.get(receiver.id) is not module
                    or member not in functions
                    or vars(module).get(member) is not functions[member]
                ):
                    raise Unsupported("unsupported_operation")
                libraries[receiver.id] = module
                op = ("" if module is np else "@") + operation_name(member)
                operands = tuple(visit(a) for a in node.args)
            elif member in _REDUCTIONS:
                op = "." + member
                operands = (visit(receiver), *(visit(a) for a in node.args))
            else:
                raise Unsupported("unsupported_operation")
        else:
            raise Unsupported("unsupported_operation")
        if not any(isinstance(a, Ref) for a in operands):
            # Host-only arithmetic can round before a symbolic argument exists.
            raise Unsupported("unsupported_operation")
        calls.append(Call(op, operands, options))
        return Ref(len(names) + len(calls) - 1)

    body = definition.body
    for i, statement in enumerate(body[:-1]):
        if (
            i == 0
            and isinstance(statement, ast.Expr)
            and isinstance(statement.value, ast.Constant)
            and isinstance(statement.value.value, str)
        ):
            continue
        if not isinstance(statement, ast.Assign) or len(statement.targets) != 1:
            raise Unsupported("unsupported_control_flow")
        target = statement.targets[0]
        if isinstance(target, ast.Tuple) and isinstance(statement.value, ast.Tuple):
            targets, values = target.elts, statement.value.elts
            if len(targets) != len(values):
                raise Unsupported("unsupported_shape")
        else:
            targets, values = [target], [statement.value]
        results = [visit(v) for v in values]
        for item, value in zip(targets, results, strict=True):
            if not isinstance(item, ast.Name) or item.id in libraries:
                raise Unsupported("unsupported_effect")
            scope[item.id] = value
    last = body[-1]
    assert isinstance(last, ast.Return)
    result = last.value
    if isinstance(result, ast.Dict):
        if not result.keys or any(
            not isinstance(k, ast.Constant) or type(k.value) is not str or not k.value
            for k in result.keys
        ):
            raise Unsupported("unsupported_option")
        keys = tuple(
            k.value
            for k in result.keys
            if isinstance(k, ast.Constant) and isinstance(k.value, str)
        )
        if len(set(keys)) != len(keys):
            raise Unsupported("unsupported_option")
        fields = tuple(zip(keys, map(visit, result.values), strict=True))
    elif result is not None:
        fields = (("value", visit(result)),)
    else:
        raise Unsupported("unsupported_operation")
    outputs = tuple((k, v) for k, v in fields if isinstance(v, Ref))
    if len(outputs) != len(fields):
        raise Unsupported("unsupported_operation")

    # A discarded quotient can still fail. Decline all dead arithmetic and
    # unused arguments instead of silently changing the defined domain.
    live = {ref.slot for _, ref in outputs}
    for pos in reversed(range(len(calls))):
        if len(names) + pos not in live:
            raise Unsupported("unsupported_operation")
        live.update(x.slot for x in calls[pos].args if isinstance(x, Ref))
    if not set(range(len(names))) <= live:
        raise Unsupported("unbound_inputs")

    # Compile, but never execute the module, decorators, or type annotations.
    # Only the admitted function body runs, with fixed NumPy globals and proxies.
    definition.decorator_list = []
    definition.returns = None
    for arg in args.args:
        arg.annotation = None
    # CPython can specialize module attribute calls when it sees the imports.
    # Compile these declarations only. Capture uses the resolved module objects.
    if libraries:
        parsed.body[:0] = [
            ast.Import(names=[ast.alias(name=module.__name__, asname=name)])
            for name in libraries
        ]
        ast.fix_missing_locations(parsed)
    codes = [
        c
        for c in compile(parsed, "<array capture>", "exec", dont_inherit=True).co_consts
        if isinstance(c, CodeType)
    ]
    original = fn.__code__
    if (
        len(codes) != 1
        or any(
            getattr(codes[0], k) != getattr(original, k)
            for k in (
                "co_code",
                "co_names",
                "co_varnames",
                "co_argcount",
                "co_freevars",
                "co_cellvars",
                "co_kwonlyargcount",
                "co_posonlyargcount",
            )
        )
        or not same(codes[0].co_consts, original.co_consts)
    ):
        raise VerificationError("VR-TOOLS callable differs from source")
    return (
        source,
        FunctionType(
            codes[0],
            {
                "__builtins__": {"__import__": _loaded_dependency},
                "__name__": fn.__module__,
                **libraries,
            },
        ),
        calls,
        outputs,
        isinstance(result, ast.Dict),
    )


class _Array(NDArrayOperatorsMixin):
    """Report real NumPy dispatch without materializing an array."""

    def __init__(
        self, ref: Ref, calls: list[Call], offset: int, events: list[Event]
    ) -> None:
        """Share the ordered event log across all proxy arguments."""
        self.ref = ref
        self.calls = calls
        self.events = events
        self.offset = offset

    def _emit(
        self, name: str, args: tuple[Any, ...], options: dict[str, Any]
    ) -> _Array:
        """Keep ordered uses separate even when their arguments coincide."""
        values = tuple(x.ref if isinstance(x, _Array) else x for x in args)
        self.calls.append(Call(name, values, tuple(options.items())))
        return _Array(
            Ref(self.offset + len(self.calls) - 1), self.calls, self.offset, self.events
        )

    def _dispatch(
        self, kind: str, name: str, args: tuple[Any, ...], options: dict[str, Any]
    ) -> _Array:
        result = self._emit(name, args, options)
        self.events.append(Event(kind, self.calls[-1]))
        return result

    def __array_ufunc__(
        self, ufunc: Any, method: str, *args: Any, **options: Any
    ) -> _Array:
        """Observe elementwise operators and vector matmul by resolved identity."""
        if method != "__call__" or _FUNCTIONS.get(ufunc.__name__) is not ufunc:
            raise VerificationError("VR-NUMPY unexpected ufunc")
        return self._dispatch("ufunc", ufunc.__name__, args, options)

    def __array_function__(
        self, func: Any, types: Any, args: Any, kwargs: Any
    ) -> _Array:
        """Observe high-level reductions and dot dispatch."""
        if types != (_Array,) or _FUNCTIONS.get(func.__name__) is not func:
            raise VerificationError("VR-NUMPY conflicting array dispatch")
        return self._dispatch("function", func.__name__, args, kwargs)

    def __array__(self, *args: Any, **kwargs: Any) -> Any:
        """Reject any coercion missed by source inspection."""
        raise VerificationError("VR-NUMPY unexpected array coercion")

    def __getitem__(self, index: int) -> _Array:
        """Retain the exact requested coordinate index."""
        return self._dispatch("index", "index", (self, index), {})

    def mean(self, *args: Any, **options: Any) -> _Array:
        """Retain ndarray.mean arguments without filling in defaults."""
        return self._dispatch("method", ".mean", (self, *args), options)

    def sum(self, *args: Any, **options: Any) -> _Array:
        """Retain ndarray.sum arguments without filling in defaults."""
        return self._dispatch("method", ".sum", (self, *args), options)

    def prod(self, *args: Any, **options: Any) -> _Array:
        """Retain an explicit product along its original axis."""
        return self._dispatch("method", ".prod", (self, *args), options)

    def var(self, *args: Any, **options: Any) -> _Array:
        """Retain ndarray.var arguments without filling in defaults."""
        return self._dispatch("method", ".var", (self, *args), options)


def _constant(value: _Literal) -> tree.Constant:
    """Interpret an admitted floating literal at its stored binary value."""
    if type(value) not in (float, int):
        raise Unsupported("unsupported_dtype")
    q = Fraction(value)
    return tree.Constant(
        value=Rational(numerator=q.numerator, denominator=q.denominator)
    )


def _lower(
    call: Call, values: list[tuple[int, tree.Node]], axis: Axis
) -> tuple[int, tree.Node]:
    """Type one occurrence and lower its exact mathematical interpretation."""
    name = call.op.removeprefix(".")
    args = call.args
    options = dict(call.options)
    if name in _REDUCTIONS:
        if len(args) not in (1, 2) or not isinstance(args[0], Ref):
            raise Unsupported("unsupported_option")
        rank, x = values[args[0].slot]
        if len(args) == 2:
            if "axis" in options or isinstance(args[1], Ref):
                raise Unsupported("unsupported_option")
            options["axis"] = args[1]
        if options.pop("keepdims", False) is not False:
            raise Unsupported("unsupported_option")
        if name == "var":
            ddof = options.pop("ddof", 0)
            if type(ddof) is not int or ddof != 0:
                raise Unsupported("unsupported_option")
        dim = options.pop("axis", None)
        if options or (dim is not None and (type(dim) is not int or dim != 0)):
            raise Unsupported("unsupported_option")
        operation: algebra.Reduction = (
            "populationVariance"
            if name == "var"
            else "product"
            if name == "prod"
            else "mean"
            if name == "mean"
            else "sum"
        )
        if rank == 2 and dim == 0 and name != "var" and isinstance(x, tree.Select):
            return 1, tree.Reduce(op=operation, source=x)
        if rank != 1:
            raise Unsupported("unsupported_shape")
        return 0, algebra.reduce(operation, x)
    if options or len(args) != (1 if name == "square" else 2):
        raise Unsupported("unsupported_option")
    left, right = args[0], (2 if name == "square" else args[1])
    a_rank, a = values[left.slot] if isinstance(left, Ref) else (0, _constant(left))
    if name == "index":
        if a_rank != 1 or type(right) is not int or not 0 <= right < len(axis):
            raise Unsupported("unsupported_shape")
        return 0, algebra.project(a, right, axis[right])
    if name in ("power", "square"):
        if type(right) is not int or a_rank not in (0, 1):
            raise Unsupported("unsupported_operation")
        if a_rank == 1:
            return 1, algebra.power(a, right)
        return 0, tree.Power(base=a, exponent=right)
    b_rank, b = values[right.slot] if isinstance(right, Ref) else (0, _constant(right))
    if a_rank != b_rank or a_rank not in (0, 1):
        raise Unsupported("unsupported_shape")
    if a_rank == 1 and name in ("dot", "matmul"):
        return 0, algebra.dot(a, b)
    ops: dict[str, Literal["add", "sub", "mul", "div"]] = {
        "add": "add",
        "subtract": "sub",
        "multiply": "mul",
        "divide": "div",
    }
    if name not in ops:
        raise Unsupported("unsupported_operation")
    if a_rank == 1:
        return 1, algebra.pair(ops[name], a, b)
    return 0, tree.Binary(op=ops[name], left=a, right=b)


def capture(
    fn: Callable[..., Any],
    arrays: Mapping[str, np.ndarray],
    *,
    axis: Axis,
    positions: Mapping[str, tuple[int, ...]] | None = None,
    framework: Literal["NumPy", "PyTorch", "JAX"] = "NumPy",
) -> Capture:
    """Extract ordered scalar expressions for finite float32 inputs sharing one axis.

    Positions are indices in each authorized selection. This inspection alone
    provides no authority to issue measurements from the example arrays.
    """
    names = tuple(arrays)
    if not names or any(type(n) is not str or not n for n in names):
        raise Unsupported("unbound_inputs")
    if (
        type(axis) is not tuple
        or any(type(k) is not str for k in axis)
        or len(set(axis)) != len(axis)
    ):
        raise VerificationError("VR-NUMPY invalid coordinate axis")
    module: ModuleType = np
    functions = _FUNCTIONS
    version = np.__version__
    specialization = ""

    if framework != "NumPy":
        module, functions, version, specialization = tensors.profile(framework)
    source, body, expected, outputs, named = _source(fn, names, module, functions)
    values: list[tuple[int, tree.Node]] = []
    shapes = []
    selections = dict(positions or {})
    for name, a in arrays.items():
        if type(a) is not np.ndarray or a.dtype != np.dtype("<f4"):
            raise Unsupported("unsupported_dtype")
        if a.ndim > 2 or (a.ndim and a.shape[-1] != len(axis)):
            raise Unsupported("unsupported_shape")
        if not np.isfinite(a).all():
            raise VerificationError("VR-NUMPY nonfinite operand")
        shapes.append((name, a.shape))
        if a.ndim == 2:
            rows = selections.pop(name, tuple(range(len(a))))
            if (
                len(rows) != len(a)
                or not rows
                or len(set(rows)) != len(rows)
                or any(type(p) is not int or p < 0 for p in rows)
            ):
                raise VerificationError("VR-NUMPY invalid source rows")
            values.append((2, tree.Select(binding=name, positions=rows)))
        elif a.ndim == 1:
            values.append((1, tree.VectorInput(binding=name, axis=axis)))
        else:
            values.append((0, tree.ScalarInput(binding=name)))
    if selections:
        raise VerificationError("VR-NUMPY unused source rows")
    for call in expected:
        normalized = (
            call if framework == "NumPy" else tensors.normalize(framework, call)
        )
        values.append(_lower(normalized, values, axis))
    fields: list[tuple[str, tree.Node]] = []
    for label, ref in outputs:
        rank, node = values[ref.slot]
        if rank != 0:
            raise Unsupported("unsupported_shape")
        fields.append((label, node))

    tensors.check_configuration(framework)
    try:
        if framework != "NumPy":
            observed = tensors.check(
                framework, body, tuple(shapes), expected, outputs, named, functions
            )
        else:
            observed = _check_numpy(body, tuple(shapes), expected, outputs, named)
    except Unsupported as exc:
        raise VerificationError("VR-STOP capability change during trace") from exc
    return Capture(
        hashlib.sha256(source.encode()).hexdigest(),
        named,
        np.__version__,
        framework,
        version,
        specialization,
        tuple(shapes),
        axis,
        tuple(expected),
        outputs,
        tuple(fields),
        observed,
    )


def _check_numpy(
    body: FunctionType,
    shapes: tuple[tuple[str, tuple[int, ...]], ...],
    expected: list[Call],
    outputs: tuple[tuple[str, Ref], ...],
    named: bool,
) -> Observed:
    events: list[Event] = []
    names = tuple(k for k, _ in shapes)
    actual: list[Call] = []
    proxies = [_Array(Ref(i), actual, len(names), events) for i in range(len(names))]
    result = body(*proxies)
    observed = result if type(result) is dict else {"value": result}
    # Compare typed literals too. Python equality alone equates False, 0 and 0.0.
    if (
        (type(result) is dict) != named
        or not same(actual, expected)
        or not all(isinstance(x, _Array) for x in observed.values())
        or tuple((k, x.ref) for k, x in observed.items()) != outputs
    ):
        raise VerificationError("VR-NUMPY dispatch differs from source")
    return Observed(
        shapes,
        type(result) is dict,
        tuple(events),
        tuple((k, x.ref) for k, x in observed.items()),
    )


def _vector(node: tree.Node, axis: Axis) -> expr.VectorExpr:
    """Project a vector leaf or a row mean into the existing dot optimizer."""
    if isinstance(node, tree.VectorInput):
        return formulas.input(node.binding, node.axis)
    if (
        isinstance(node, tree.Reduce)
        and node.op == "mean"
        and isinstance(node.source, tree.Select)
    ):
        return formulas.mean(node.source.binding, axis, node.source.positions)
    raise ValueError("requires the general v2 evaluator")


def _formula(node: tree.Node, axis: Axis) -> expr.ScalarExpr:
    """Translate the exact bilinear subset, retaining all arithmetic uses."""
    if isinstance(node, tree.Binary):
        a, b = node.left, node.right
        if node.op in ("dot", "squaredDistance"):
            x, y = _vector(a, axis), _vector(b, axis)
            if node.op == "dot":
                return formulas.dot(x, y)
            delta = formulas.vsub(x, y)
            return formulas.dot(delta, delta)
        if node.op in ("add", "sub"):
            combine = formulas.add if node.op == "add" else formulas.sub
            return combine(_formula(a, axis), _formula(b, axis))
        if node.op == "mul" and isinstance(a, tree.Constant):
            return formulas.scale(a.value, _formula(b, axis))
        if node.op in ("mul", "div") and isinstance(b, tree.Constant):
            factor = b.value
            if node.op == "div":
                if factor.numerator == 0:
                    raise VerificationError("VR-NUMPY division by zero")
                q = Fraction(factor.denominator, factor.numerator)
                factor = Rational(numerator=q.numerator, denominator=q.denominator)
            return formulas.scale(factor, _formula(a, axis))
    raise ValueError("requires the general v2 evaluator")


def plan(
    fn: Callable[..., Any],
    *,
    source: EntitySource,
    artifact: Path,
    inventory: _FileIdentity,
    checker: _FileIdentity,
    keys: Mapping[str, int | tuple[int, ...]],
) -> tuple[Capture, plans.Plan]:
    """Resolve authorized rows in call order and use the existing multi-root planner."""
    groups = {k: (v,) if isinstance(v, int) else v for k, v in keys.items()}
    if any(
        type(g) is not tuple or not g or any(type(i) is not int or i < 0 for i in g)
        for g in groups.values()
    ):
        raise VerificationError("VR-NUMPY invalid source keys")
    with open_file(artifact, expected=source._identity()) as stream:
        axis, rows = selected_rows(
            source, stream.read(), tuple(i for g in groups.values() for i in g)
        )
    # A single key binds a vector. A group binds a matrix.
    arrays: dict[str, np.ndarray] = {}
    positions = {}
    start = 0
    for name, group in groups.items():
        batch = rows[start : start + len(group)]
        start += len(group)
        array = np.asarray([words for _, words in batch], dtype="<u4").view("<f4")
        if isinstance(keys[name], tuple):
            positions[name] = tuple(i for i, _ in batch)
            arrays[name] = array
        else:
            arrays[name] = array[0]
    trace = capture(fn, arrays, axis=axis, positions=positions)
    fields = {k: _formula(node, axis) for k, node in trace.fields}
    return trace, plans.plan(
        source=source, inventory=inventory, checker=checker, fields=fields, keys=keys
    )
