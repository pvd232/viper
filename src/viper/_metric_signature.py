"""Freeze entity, ordinary array and stateful calling conventions."""

from __future__ import annotations

import ast
import inspect
import json
from pathlib import Path
from typing import Any, Literal, get_type_hints

from pydantic import Field, model_validator

from . import _methods
from ._entity_probe import Probe
from ._schema import SHA256, ProtocolModel, Symbol
from .references import CallableRef, _FileIdentity

JointRule = Literal["allow_aliases", "distinct_keys", "increasing_keys"]


class MetricSignature(ProtocolModel):
    """Required roles in call order, with one pinned entity class for all slots."""

    names: tuple[Symbol, ...] = Field(min_length=1)
    positional_only: int = Field(strict=True, ge=0)
    value_type: CallableRef
    result: Literal["float64"]
    joint: JointRule

    @model_validator(mode="after")
    def validate_roles(self) -> MetricSignature:
        """Require unique names and a possible positional-only prefix."""
        if len(set(self.names)) != len(self.names) or self.positional_only > len(
            self.names
        ):
            raise ValueError("invalid signature roles")
        return self

    def wire(self) -> bytes:
        """Encode the Lean shape in the fixed float64 profile."""
        ref = self.value_type
        return json.dumps(
            (
                "metric/float64/v1",
                self.names,
                self.positional_only,
                json.dumps((ref.path, ref.symbol, ref.sha256, ref.bytes)),
                self.joint,
            ),
            ensure_ascii=False,
        ).encode()


class SpecificationBinding(ProtocolModel):
    """Freeze the checked mathematical declaration and its compiled Python identity."""

    kind: Literal["boolean-rates", "rational", "registered", "project-lean"]
    definition: str = Field(
        pattern=r"^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)+$"
    )
    specification_sha256: SHA256
    plan: SHA256


class ArraySignature(ProtocolModel):
    """Preserve parameter order, calling conventions and defaults for array metrics."""

    version: Literal["metric/array/v1"]
    names: tuple[Symbol, ...] = Field(min_length=1)
    positional_only: int = Field(strict=True, ge=0)
    keyword_only: tuple[Symbol, ...]
    optional: tuple[Symbol, ...]
    annotated: bool = Field(strict=True)
    specification: SpecificationBinding | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def check_layout(self) -> ArraySignature:
        """Require the parameter partition and defaults in declaration order."""
        if (
            (
                self.specification is not None
                and (
                    self.positional_only
                    or (self.keyword_only and self.specification.kind != "registered")
                    or self.optional
                )
            )
            or len(set(self.names)) != len(self.names)
            or self.positional_only + len(self.keyword_only) > len(self.names)
            or (
                self.keyword_only
                and self.names[-len(self.keyword_only) :] != self.keyword_only
            )
            or tuple(n for n in self.names if n in self.optional) != self.optional
            or set(self.names).intersection(("epoch", "step", "require_certified"))
        ):
            raise ValueError("VR-ENTRY: invalid signature layout")
        return self


Signature = Literal["stateful"] | MetricSignature | ArraySignature
_REGISTERED_PATH = "__viper__/registered.py"


def registered_reference(fn: object) -> CallableRef | None:
    """Pin a registry entry, including its input order and Lean source identity."""
    if not _methods.registered(fn):
        return None
    payload = json.dumps(
        (
            "viper/registered/1",
            fn.name,
            fn.version,
            fn.specification,
            fn.sha256,
            fn.inputs,
        ),
        separators=(",", ":"),
    ).encode()
    identity = _FileIdentity._from_bytes(payload)
    return CallableRef(
        path=_REGISTERED_PATH,
        symbol=fn.name,
        sha256=identity.sha256,
        bytes=identity.bytes,
    )


def registered_implementation(ref: CallableRef) -> _methods.Computation | None:
    """Resolve reserved references exclusively against the installed registry."""
    if ref.path != _REGISTERED_PATH:
        return None
    fn = _methods.lookup(ref.symbol)
    if registered_reference(fn) != ref:
        raise ValueError("registered computation differs from the frozen definition")
    return fn


def registered_signature(
    fn: _methods.Computation, binding: SpecificationBinding
) -> ArraySignature:
    """Expose the official argument names under the exact frozen proof binding."""
    if (
        not _methods.registered(fn)
        or binding.kind != "registered"
        or binding.definition != fn.specification
        or binding.specification_sha256 != fn.sha256
    ):
        raise ValueError("registered computation differs from its specification")
    return ArraySignature(
        version="metric/array/v1",
        names=fn.inputs,
        positional_only=0,
        keyword_only=tuple(
            name
            for name, param in fn.__signature__.parameters.items()
            if param.kind == inspect.Parameter.KEYWORD_ONLY
        ),
        optional=(),
        annotated=True,
        specification=binding,
    )


def _array_annotation(node: ast.expr | None) -> bool:
    """Read generic array annotations without running annotation code."""
    if node is None:
        return True
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        try:
            node = ast.parse(node.value, mode="eval").body
        except SyntaxError:
            return False
    if isinstance(node, ast.Subscript):
        node = node.value
    name = (
        node.id
        if isinstance(node, ast.Name)
        else node.attr
        if isinstance(node, ast.Attribute)
        else None
    )
    return name in (
        "Tensor",
        "ndarray",
        "NDArray",
        "Array",
        "Readable",
        "InputValue",
        "float",
        "list",
        "tuple",
        "Sequence",
    )


def project_parameters(fn: ast.FunctionDef) -> tuple[tuple[str, str], ...]:
    """Read the integer ABI without evaluating any project annotations."""
    args = fn.args
    if (
        args.posonlyargs
        or args.kwonlyargs
        or args.vararg
        or args.kwarg
        or args.defaults
        or not 1 <= len(args.args) <= 16
        or _annotation(fn.returns) != "int"
    ):
        raise ValueError(
            "expected 1 to 16 required integer inputs and an integer result"
        )
    params = []
    for arg in args.args:
        node = arg.annotation
        if isinstance(node, ast.Constant) and type(node.value) is str:
            try:
                node = ast.parse(node.value, mode="eval").body
            except SyntaxError as exc:
                raise ValueError("invalid integer annotation") from exc
        spelling = ast.unparse(node) if node is not None else ""
        if spelling not in ("int", "list[int]", "tuple[int, ...]"):
            raise ValueError("expected int, list[int] or tuple[int, ...]")
        params.append((arg.arg, spelling))
    return tuple(params)


def _direct_parameters(
    fn: ast.FunctionDef, specification: SpecificationBinding | None = None
) -> bool:
    """Use the same integer signatures with and without a Lean binding."""
    args = fn.args
    if specification is not None and specification.kind == "project-lean":
        project_parameters(fn)
        return True
    if specification is None:
        try:
            project_parameters(fn)
        except ValueError:
            pass
        else:
            return True
    if specification is not None and specification.kind == "rational":
        return all(
            p.annotation is None or _annotation(p.annotation) in ("Fraction", "int")
            for p in (*args.posonlyargs, *args.args, *args.kwonlyargs)
        )
    return all(
        _array_annotation(p.annotation) for p in (*args.posonlyargs, *args.args)
    ) and all(
        p.arg == "config" or _array_annotation(p.annotation) for p in args.kwonlyargs
    )


def project_is_stub(fn: ast.FunctionDef) -> bool:
    """Distinguish direct Lean execution from a Python implementation."""
    body = fn.body[1:] if ast.get_docstring(fn) is not None else fn.body
    if (
        len(body) == 1
        and isinstance(body[0], ast.Expr)
        and isinstance(body[0].value, ast.Constant)
        and body[0].value.value is Ellipsis
    ):
        return True
    if not any(isinstance(n, ast.Return) for n in ast.walk(fn)):
        raise ValueError("expected a Python return or an ellipsis body")
    return False


def _array_shape(
    fn: ast.FunctionDef, specification: SpecificationBinding | None = None
) -> ArraySignature:
    """Keep entity declarations and context annotations out of array inference."""
    args = fn.args
    if specification is not None and specification.kind == "project-lean":
        project_is_stub(fn)
    params = [*args.posonlyargs, *args.args, *args.kwonlyargs]
    if (
        not params
        or args.vararg
        or args.kwarg
        or any(p.arg in ("epoch", "step", "require_certified") for p in params)
        or not _direct_parameters(fn, specification)
        or any(isinstance(n, (ast.Yield, ast.YieldFrom)) for n in ast.walk(fn))
    ):
        raise ValueError("invalid array signature")
    positional = [*args.posonlyargs, *args.args]
    optional = positional[len(positional) - len(args.defaults) :]
    optional.extend(
        p
        for p, d in zip(args.kwonlyargs, args.kw_defaults, strict=True)
        if d is not None
    )
    return ArraySignature(
        version="metric/array/v1",
        names=tuple(p.arg for p in params),
        positional_only=len(args.posonlyargs),
        keyword_only=tuple(p.arg for p in args.kwonlyargs),
        optional=tuple(p.arg for p in optional),
        annotated=params[0].annotation is not None,
        specification=specification,
    )


def _annotation(node: ast.expr | None) -> str:
    """Accept direct type names and their postponed string spelling."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        if node.value.isidentifier():
            return node.value
    raise ValueError("signature needs an unambiguous named type")


def _function(tree: ast.Module, symbol: str) -> ast.FunctionDef:
    """Select one top-level function, rejecting async and duplicate definitions."""
    found = [
        n
        for n in tree.body
        if isinstance(n, (ast.AsyncFunctionDef, ast.FunctionDef, ast.ClassDef))
        and n.name == symbol
    ]
    if len(found) != 1 or not isinstance(found[0], ast.FunctionDef):
        raise ValueError("signature needs one ordinary top-level function")
    return found[0]


def _context_role(param: ast.arg) -> bool:
    """Detect reserved context annotations so the signature check can reject them."""
    annotation = param.annotation
    if annotation is None:
        return False
    if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
        annotation = ast.parse(annotation.value, mode="eval").body
    if isinstance(annotation, ast.Subscript):
        annotation = annotation.value
    return isinstance(annotation, (ast.Name, ast.Attribute)) and ast.unparse(
        annotation
    ).split(".")[-1] in ("MetricContext", "_MetricInputs")


def _metric_decorator(
    fn: ast.FunctionDef | ast.ClassDef,
    specification: SpecificationBinding | None = None,
) -> bool:
    """Recognize a single bare or configured metric declaration."""
    if len(fn.decorator_list) != 1:
        return False
    declaration = fn.decorator_list[0]
    call = declaration if isinstance(declaration, ast.Call) else None
    target = call.func if call else declaration
    name = (
        target.id
        if isinstance(target, ast.Name)
        else target.attr
        if isinstance(target, ast.Attribute)
        else None
    )
    if name not in ("metric", "observation"):
        return False
    if call is None:
        return specification is None
    keys = {kw.arg: kw.value for kw in call.keywords}
    if call.args or len(keys) != len(call.keywords):
        return False
    if specification is None:
        # Omission and literal None are unambiguous. A named binding must
        # never disappear from a saved signature, even if it resolves to None.
        if "specification" in keys:
            value = keys.pop("specification")
            if not isinstance(value, ast.Constant) or value.value is not None:
                return False
        return keys.keys() <= {"metric_id", "joint"}
    if "specification" not in keys:
        return False
    allowed = {"specification", "metric_id"}
    if specification.kind == "rational":
        allowed.update(("requires", "same_result"))
    binding = keys["specification"]
    while isinstance(binding, ast.Attribute):
        binding = binding.value
    return keys.keys() <= allowed and isinstance(binding, ast.Name)


def check_source(raw: bytes, implementation: CallableRef, signature: Signature) -> None:
    """Compare the stored declaration to pinned source without importing it."""
    tree = ast.parse(raw, filename=implementation.path)
    if signature == "stateful":
        matches = [
            node
            for node in tree.body
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name == implementation.symbol
        ]
        if (
            len(matches) != 1
            or not isinstance(matches[0], ast.ClassDef)
            or not _metric_decorator(matches[0])
        ):
            raise ValueError("stateful signature requires one decorated class")
        return
    fn = _function(tree, implementation.symbol)
    args = fn.args
    params = [*args.posonlyargs, *args.args]
    policies = [
        kw.value
        for d in fn.decorator_list
        if isinstance(d, ast.Call)
        for kw in d.keywords
        if kw.arg == "joint"
    ]
    if isinstance(signature, ArraySignature):
        if (
            policies
            or (params and _context_role(params[0]))
            or not _metric_decorator(fn, signature.specification)
            or _array_shape(fn, signature.specification) != signature
        ):
            raise ValueError("VR-ENTRY: signature differs from array declaration")
        return
    if not isinstance(signature, MetricSignature):
        raise ValueError("VR-ENTRY: unsupported metric signature")
    if not _metric_decorator(fn):
        raise ValueError("signature requires the metric decorator")
    declared = "allow_aliases"
    if policies:
        if len(policies) != 1 or not isinstance(policies[0], ast.Constant):
            raise ValueError("signature requires a literal joint rule")
        declared = policies[0].value
    if (
        declared != signature.joint
        or not params
        or args.defaults
        or args.kwonlyargs
        or args.vararg
        or args.kwarg
        or len(args.posonlyargs) != signature.positional_only
        or tuple(x.arg for x in params) != signature.names
        or _annotation(fn.returns) != "float"
        or any(_annotation(x.annotation) != signature.value_type.symbol for x in params)
        or any(isinstance(n, (ast.Yield, ast.YieldFrom)) for n in ast.walk(fn))
    ):
        raise ValueError("signature differs from the pinned function")
    # Resolve a direct class definition or an unaliased import in the workspace.
    ref = signature.value_type
    definitions = [
        n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == ref.symbol
    ]
    imports = [
        n
        for n in tree.body
        if isinstance(n, ast.ImportFrom)
        and any(a.name == ref.symbol and a.asname is None for a in n.names)
    ]
    if definitions:
        if len(definitions) != 1 or imports or ref.path != implementation.path:
            raise ValueError("signature role type differs from its definition")
    else:
        if len(imports) != 1 or imports[0].level or not imports[0].module:
            raise ValueError("signature needs one direct workspace type import")
        module = imports[0].module.replace(".", "/")
        if ref.path not in {
            f"{base}{module}{ending}"
            for base in ("", "src/")
            for ending in (".py", "/__init__.py")
        }:
            raise ValueError("signature role type differs from its import")


def derive(
    root: Path,
    fn: Any,
    implementation: CallableRef,
    joint: JointRule | None,
    specification: SpecificationBinding | None = None,
) -> Signature:
    """Resolve actual code parameters and class identity during trusted authoring."""
    if (
        not inspect.isfunction(fn)
        or hasattr(fn, "__signature__")
        or hasattr(fn, "__wrapped__")
    ):
        raise ValueError("signature requires an ordinary unwrapped function")
    code = fn.__code__
    names = code.co_varnames[: code.co_argcount]
    raw = (root / implementation.path).read_bytes()
    if joint is None and (names or code.co_kwonlyargcount):
        declaration = _function(ast.parse(raw), implementation.symbol)
        params = [*declaration.args.posonlyargs, *declaration.args.args]
        if params and _context_role(params[0]):
            raise ValueError("metric signature requires direct inputs")
        if _direct_parameters(declaration, specification):
            shape = _array_shape(declaration, specification)
            if (
                code.co_name != implementation.symbol
                or Path(code.co_filename).resolve()
                != (root / implementation.path).resolve()
                or code.co_flags
                & (
                    inspect.CO_GENERATOR
                    | inspect.CO_COROUTINE
                    | inspect.CO_ASYNC_GENERATOR
                    | inspect.CO_VARARGS
                    | inspect.CO_VARKEYWORDS
                )
                or tuple(inspect.signature(fn).parameters) != shape.names
                or code.co_posonlyargcount != shape.positional_only
                or code.co_kwonlyargcount != len(shape.keyword_only)
                or tuple(
                    n
                    for n, p in inspect.signature(fn).parameters.items()
                    if p.default is not inspect.Parameter.empty
                )
                != shape.optional
            ):
                raise ValueError("VR-ENTRY: array signature differs from callable")
            check_source(raw, implementation, shape)
            return shape
    if specification is not None:
        raise ValueError("proof-bound operands differ from the supported signature")
    if (
        not names
        or fn.__defaults__
        or fn.__kwdefaults__
        or code.co_kwonlyargcount
        or code.co_flags
        & (
            inspect.CO_VARARGS
            | inspect.CO_VARKEYWORDS
            | inspect.CO_GENERATOR
            | inspect.CO_COROUTINE
            | inspect.CO_ASYNC_GENERATOR
        )
        or fn.__qualname__ != fn.__name__
        or fn.__name__ != code.co_name
        or Path(code.co_filename).resolve() != (root / implementation.path).resolve()
    ):
        raise ValueError("signature requires synchronous required positional roles")
    try:
        hints = get_type_hints(fn, include_extras=True)
        cls = hints[names[0]]
        if (
            not isinstance(cls, type)
            or cls is Any
            or cls.__name__ != cls.__qualname__
            or hints.get("return") is not float
            or any(hints.get(n) is not cls for n in names)
        ):
            raise ValueError(
                "signature requires one concrete input type and float result"
            )
        path = Path(inspect.getfile(cls)).resolve()
        rel = path.relative_to(root.resolve()).as_posix()
        identity = _FileIdentity._from_bytes(path.read_bytes())
    except (
        NameError,
        KeyError,
        TypeError,
        AttributeError,
        OSError,
        SyntaxError,
        ValueError,
    ) as exc:
        raise ValueError(
            "signature requires resolved homogeneous workspace types and float result"
        ) from exc
    ref = CallableRef(
        path=rel, symbol=cls.__name__, sha256=identity.sha256, bytes=identity.bytes
    )
    shape = MetricSignature(
        names=names,
        positional_only=code.co_posonlyargcount,
        value_type=ref,
        result="float64",
        joint=joint if joint is not None else "allow_aliases",
    )
    check_source(raw, implementation, shape)
    return shape


def check_assignments(
    probe: Probe,
    frozen: MetricSignature,
    actual: MetricSignature,
    requests: tuple[tuple[tuple[str, int], ...], ...],
) -> None:
    """Delegate ordered binding and the joint predicate to the compiled checker."""
    if any(
        type(key) is not int or key < 0 or type(name) is not str
        for roles in requests
        for name, key in roles
    ):
        raise ValueError("signature requires natural keys and string names")
    probe.check(
        frozen.wire(),
        actual.wire(),
        json.dumps(requests, ensure_ascii=False, separators=(",", ":")).encode(),
        "signature",
    )
