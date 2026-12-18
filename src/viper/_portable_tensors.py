"""Compare source occurrences with PyTorch FX nodes or a closed, abstract JAX trace."""

from __future__ import annotations

import operator
import sys
from types import FunctionType, ModuleType
from typing import Any

import numpy as np

from ._portable_numpy import Call, Event, Observed, Ref, Unsupported, same
from .evidence import VerificationError

Shapes = tuple[tuple[str, tuple[int, ...]], ...]
Outputs = tuple[tuple[str, Ref], ...]
_OPS = {
    operator.add: "add",
    operator.sub: "subtract",
    operator.mul: "multiply",
    operator.truediv: "divide",
    operator.matmul: "matmul",
    operator.pow: "power",
    operator.getitem: "index",
}
_NAMES = (
    "sum",
    "prod",
    "mean",
    "var",
    "dot",
    "square",
    "add",
    "subtract",
    "multiply",
    "divide",
)
_PINNED: dict[str, dict[str, Any]] = {}


def preload() -> None:
    """Resolve only libraries the stage has already imported."""
    for framework, module in (("PyTorch", "torch"), ("JAX", "jax.numpy")):
        if module in sys.modules:
            profile(framework)
            if framework == "JAX":
                # Device discovery may read host metadata. Complete it during
                # worker startup, before the declared stage starts recording I/O.
                sys.modules["jax"].default_backend()


def profile(framework: str) -> tuple[ModuleType, dict[str, Any], str, str]:
    """Keep the numerical specialization and implementation identities in the plan."""
    if framework == "PyTorch":
        import torch  # noqa: PLC0415
        import torch.fx  # noqa: PLC0415
        from torch.utils import _python_dispatch  # noqa: PLC0415

        module: Any = torch
        version = str(torch.__version__)
        config = repr(
            (
                torch.get_default_dtype(),
                torch.is_grad_enabled(),
                _python_dispatch.TorchDispatchMode.__name__,
            )
        )
    elif framework == "JAX":
        import jax  # noqa: PLC0415
        import jax.numpy as jnp  # noqa: PLC0415

        module = jnp
        version = jax.__version__
        config = repr(
            (
                jax.config.x64_enabled,
                jax.config.jax_default_matmul_precision,
                jax.config.jax_numpy_dtype_promotion,
                jax.config.jax_disable_jit,
            )
        )
    else:
        raise Unsupported("unavailable_adapter")
    if framework not in _PINNED:
        _PINNED[framework] = {k: vars(module)[k] for k in _NAMES if k in vars(module)}
    return module, _PINNED[framework], version, config


def normalize(framework: str, call: Call) -> Call:
    """Translate only the options whose semantics agree across the three libraries."""
    op = call.op.lstrip("@.")
    options = dict(call.options)
    if framework == "PyTorch":
        if op == "var" and "correction" not in options:
            # torch.var defaults to sample variance, including the method spelling.
            raise Unsupported("unsupported_option")
        keys = {"dim": "axis", "keepdim": "keepdims", "correction": "ddof"}
        if any(k not in keys for k in options):
            raise Unsupported("unsupported_option")
        options = {keys[k]: v for k, v in options.items()}
    elif op == "var" and "correction" in options:
        if "ddof" in options:
            raise Unsupported("unsupported_option")
        options["ddof"] = options.pop("correction")
    return Call(op, call.args, tuple(options.items()))


def check_configuration(framework: str) -> None:
    """Decline unsupported specialization settings before tracing."""
    if framework != "JAX":
        return
    import jax  # noqa: PLC0415

    if jax.config.jax_disable_jit or jax.config.jax_default_matmul_precision not in (
        None,
        "highest",
        "float32",
    ):
        raise Unsupported("unsupported_option")


def check(
    framework: str,
    body: FunctionType,
    shapes: Shapes,
    expected: list[Call],
    outputs: Outputs,
    named: bool,
    functions: dict[str, Any],
) -> Observed:
    """Trace only after static admission. A contradiction must stop the invocation."""
    if framework == "PyTorch":
        return _fx(body, shapes, expected, outputs, named, functions)
    else:
        return _jax(body, shapes, expected, outputs, named)


def _fx(
    body: FunctionType,
    shapes: Shapes,
    expected: list[Call],
    outputs: Outputs,
    named: bool,
    functions: dict[str, Any],
) -> Observed:
    import torch  # noqa: PLC0415
    from torch.utils._python_dispatch import TorchDispatchMode  # noqa: PLC0415

    class SymbolicOnly(TorchDispatchMode):
        """An FX graph must never consume eager tensors during capture."""

        count = 0

        def __torch_dispatch__(
            self, func: Any, types: Any, args: Any = (), kwargs: Any = None
        ) -> Any:
            """Stop even if the result of a numerical probe would be discarded."""
            self.count += 1
            raise VerificationError("VR-TORCH eager tensor operation during capture")

    with SymbolicOnly() as observer:
        traced = torch.fx.symbolic_trace(body)
    if observer.count:
        raise VerificationError("VR-TORCH intercepted numerical probe")
    events: list[Event] = []
    refs: dict[Any, Ref] = {}
    calls: list[Call] = []
    inputs = []
    roots = None
    was_named = False
    targets: dict[Any, str] = {**_OPS, **{v: "@" + k for k, v in functions.items()}}
    for node in traced.graph.nodes:
        if roots is not None:
            raise VerificationError("VR-TORCH trailing operation")
        if node.op == "placeholder" and not calls and not node.args and not node.kwargs:
            inputs.append(node.target)
        elif node.op in ("call_method", "call_function"):
            if node.op == "call_method":
                op = "." + str(node.target)
            else:
                op = targets.get(node.target, "")
            args = tuple(refs.get(x, x) for x in node.args)
            calls.append(Call(op, args, tuple(node.kwargs.items())))
            events.append(Event(node.op, calls[-1]))
        elif node.op == "output" and len(node.args) == 1 and not node.kwargs:
            result = node.args[0]
            was_named = isinstance(result, dict)
            if was_named != named:
                raise VerificationError("VR-TORCH changed output structure")
            fields = result if named else {"value": result}
            if any(v not in refs for v in fields.values()):
                raise VerificationError("VR-TORCH unbound output")
            roots = tuple((k, refs[v]) for k, v in fields.items())
            continue
        else:
            raise VerificationError("VR-TORCH unsupported graph node")
        refs[node] = Ref(len(refs))
    if (
        roots is None
        or tuple(inputs) != tuple(k for k, _ in shapes)
        or not same(calls, expected)
        or not same(roots, outputs)
    ):
        raise VerificationError("VR-TORCH graph differs from source")
    return Observed(
        tuple((k, s) for k, (_, s) in zip(inputs, shapes, strict=True)),
        was_named,
        tuple(events),
        roots,
        profile("PyTorch")[3],
        observer.count,
    )


def _jax(
    body: FunctionType,
    shapes: Shapes,
    expected: list[Call],
    outputs: Outputs,
    named: bool,
) -> Observed:
    import jax  # noqa: PLC0415

    args = tuple(
        jax.ShapeDtypeStruct(shape, np.float32, weak_type=False) for _, shape in shapes
    )
    closed, result = jax.make_jaxpr(body, return_shape=True)(*args)
    return _check_jaxpr(closed, result, shapes, expected, outputs, named)


def _precision() -> Any:
    import jax  # noqa: PLC0415

    if jax.config.jax_default_matmul_precision is None:
        return None
    return (jax.lax.Precision.HIGHEST,) * 2


def _require(test: Any) -> None:
    if not test:
        raise VerificationError("VR-JAX closed graph differs from source")


def _check_jaxpr(
    closed: Any,
    result: Any,
    shapes: Shapes,
    expected: list[Call],
    outputs: Outputs,
    named: bool,
) -> Observed:
    """Consume every primitive and operand, with exact group sizes and literal bits."""
    g = closed.jaxpr
    _require(
        not closed.consts
        and not g.constvars
        and not g.effects
        and len(g.invars) == len(shapes)
    )
    refs = list(g.invars)
    for arg, (_, shape) in zip(refs, shapes, strict=True):
        _require(
            arg.aval.shape == shape
            and arg.aval.dtype == np.float32
            and not arg.aval.weak_type
        )
    stream = iter(g.eqns)

    def consume(op: str, *operands: Any) -> tuple[Any, Any]:
        eq = next(stream, None)
        if eq is None:
            raise VerificationError("VR-JAX missing primitive")
        _require(
            eq is not None
            and eq.primitive.name == op
            and not eq.effects
            and len(eq.outvars) == 1
            and len(eq.invars) == len(operands)
        )
        for arg, x in zip(eq.invars, operands, strict=True):
            if type(x) in (int, float):
                _require(
                    hasattr(arg, "val")
                    and arg.aval.dtype == np.float32
                    and np.float32(arg.val).tobytes() == np.float32(x).tobytes()
                )
            else:
                _require(arg is x)
        out = eq.outvars[0]
        _require(out.aval.dtype == np.float32 and not out.aval.weak_type)
        return out, eq.params

    for call in expected:
        op = call.op.lstrip("@.")
        args: list[Any] = [refs[x.slot] if isinstance(x, Ref) else x for x in call.args]
        a = args[0]
        if op in ("sum", "mean", "prod"):
            out, p = consume("reduce_prod" if op == "prod" else "reduce_sum", a)
            _require(
                p.get("axes") == (0,)
                and p.get("out_sharding") is None
                and out.aval.shape == a.aval.shape[1:]
            )
            if op == "mean":
                out, p = consume("div", out, a.aval.shape[0])
                _require(not p and out.aval.shape == a.aval.shape[1:])
        elif op in ("dot", "matmul"):
            out, p = consume("dot_general", *args)
            _require(
                p.get("dimension_numbers") == (((0,), (0,)), ((), ()))
                and p.get("preferred_element_type") == np.float32
                and p.get("precision") == _precision()
                and p.get("out_sharding") is None
                and out.aval.shape == ()
            )
        elif op == "index":
            i = args[1]
            item, p = consume("slice", a)
            _require(
                p == dict(start_indices=(i,), limit_indices=(i + 1,), strides=None)
                and item.aval.shape == (1,)
            )
            out, p = consume("squeeze", item)
            _require(p == dict(dimensions=(0,)) and out.aval.shape == ())
        elif op in ("square", "power"):
            out, p = consume("square" if op == "square" else "integer_pow", a)
            _require(
                p == ({} if op == "square" else {"y": args[1]})
                and out.aval.shape == a.aval.shape
            )
        elif op == "var":
            eq = next(stream, None)
            if eq is None:
                raise VerificationError("VR-JAX missing primitive")
            _variance(eq, a)
            out = eq.outvars[0]
        else:
            out, p = consume(
                {"add": "add", "subtract": "sub", "multiply": "mul", "divide": "div"}[
                    op
                ],
                *args,
            )
            _require(
                (not p or (op == "multiply" and p == {"out_dtype": None}))
                and out.aval.shape
                == next(x.aval.shape for x in args if hasattr(x, "aval"))
            )
        refs.append(out)
    _require(next(stream, None) is None)
    # JAX flattens dict outputs by key. Preserve source order in the returned tree.
    ordered = sorted(outputs) if named else list(outputs)
    _require(isinstance(result, dict) == named)
    leaves = result if named else {"value": result}
    _require(
        tuple(leaves) == tuple(k for k, _ in ordered) and len(g.outvars) == len(ordered)
    )
    for (k, ref), var in zip(ordered, g.outvars, strict=True):
        leaf = leaves[k]
        _require(
            var is refs[ref.slot]
            and leaf.shape == ()
            and leaf.dtype == np.float32
            and not leaf.weak_type
        )
    return _physical(g, shapes, tuple(leaves), isinstance(result, dict))


def _physical(
    graph: Any, shapes: Shapes, keys: tuple[str, ...], named: bool
) -> Observed:
    """Number physical variables directly, including intermediate means and slices."""
    slots = {x: Ref(i) for i, x in enumerate(graph.invars)}
    _require(len(slots) == len(graph.invars))
    events: list[Event] = []

    def argument(x: Any) -> Ref | int:
        if hasattr(x, "val"):
            _require(
                x.aval.shape == ()
                and x.aval.dtype == np.float32
                and not x.aval.weak_type
            )
            return int(np.float32(x.val).view(np.uint32))
        _require(x in slots)
        return slots[x]

    for eq in graph.eqns:
        name = eq.primitive.name
        params = eq.params
        opts: dict[str, int] = {}
        args = eq.invars
        if name in ("reduce_sum", "reduce_prod"):
            opts = {"axis": params["axes"][0]}
        elif name == "dot_general":
            (left, right), (a, b) = params["dimension_numbers"]
            opts = {"left": left[0], "right": right[0], "batch": len(a) + len(b)}
        elif name == "slice":
            opts = {
                "start": params["start_indices"][0],
                "limit": params["limit_indices"][0],
            }
        elif name == "squeeze":
            opts = {"axis": params["dimensions"][0]}
        elif name == "integer_pow":
            opts = {"y": params["y"]}
        elif name == "jit":
            # _variance has already checked every nested edge and literal.
            name = params["name"]
            opts = {"correction": int(args[1].val)}
            args = args[:1]
        (out,) = eq.outvars
        _require(out not in slots)
        call = Call(name, tuple(argument(a) for a in args), tuple(opts.items()))
        events.append(Event("primitive", call, out.aval.shape))
        slots[out] = Ref(len(slots))
    inputs = tuple(
        (k, x.aval.shape) for (k, _), x in zip(shapes, graph.invars, strict=True)
    )
    outputs = tuple((k, slots[x]) for k, x in zip(keys, graph.outvars, strict=True))
    return Observed(inputs, named, tuple(events), outputs, profile("JAX")[3])


def _abstract(v: Any) -> tuple[Any, ...]:
    """Compare literal bits and variable types, including weak scalar promotion."""
    spec = v.aval
    key = (spec.shape, spec.dtype, spec.weak_type)
    if hasattr(v, "val"):
        return (*key, np.asarray(v.val, dtype=spec.dtype).tobytes())
    return key


def _match_expansion(actual: Any, expected: Any) -> None:
    """Compare variable use, literal bits and primitive options."""
    _require(not actual.consts and not expected.consts)
    left, right = actual.jaxpr, expected.jaxpr
    _require(
        not left.effects and not left.constvars and len(left.eqns) == len(right.eqns)
    )
    slots: dict[Any, Any] = {}

    def match(xs: Any, ys: Any, *, define: bool = False) -> None:
        _require(len(xs) == len(ys))
        for x, y in zip(xs, ys, strict=True):
            _require(_abstract(x) == _abstract(y))
            if define:
                _require(not hasattr(x, "val") and x not in slots)
                slots[x] = y
            elif not hasattr(x, "val"):
                _require(x in slots and slots[x] is y)

    match(left.invars, right.invars, define=True)
    for x, y in zip(left.eqns, right.eqns, strict=True):
        _require(x.primitive is y.primitive and not x.effects)
        match(x.invars, y.invars)
        _compare_params(x.params, y.params)
        match(x.outvars, y.outvars, define=True)
    match(left.outvars, right.outvars)


def _compare_params(left: dict[str, Any], right: dict[str, Any]) -> None:
    _require(left.keys() == right.keys())
    for name, expected in right.items():
        actual = left[name]
        if name == "jaxpr":
            _match_expansion(actual, expected)
        else:
            _require(type(actual) is type(expected) and actual == expected)


def _variance(eq: Any, a: Any) -> None:
    """Allow the single library-owned variance expansion with correction zero."""
    import jax  # noqa: PLC0415
    import jax.numpy as jnp  # noqa: PLC0415

    _require(
        eq is not None
        and not eq.effects
        and eq.primitive.name == "jit"
        and eq.params.get("name") == "_var"
        and len(eq.invars) == 2
        and eq.invars[0] is a
        and len(eq.outvars) == 1
    )
    correction = eq.invars[1]
    _require(
        hasattr(correction, "val")
        and int(correction.val) == 0
        and correction.aval.dtype in (np.int32, np.int64)
    )
    reference = jax.make_jaxpr(lambda x: jnp.var(x, ddof=0))(
        jax.ShapeDtypeStruct(a.aval.shape, np.float32)
    )
    standard = reference.jaxpr.eqns[0]
    _require(eq.primitive is standard.primitive)
    _require(_abstract(correction) == _abstract(standard.invars[1]))
    _compare_params(eq.params, standard.params)
    _require(
        eq.outvars[0].aval.shape == ()
        and eq.outvars[0].aval.dtype == np.float32
        and not eq.outvars[0].aval.weak_type
    )
