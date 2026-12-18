"""Recognize the exact vector MSE expression before dispatching to Lean."""

import ast
import hashlib
from types import FunctionType

from ._methods import mean_squared_error
from ._spec_compiler import source_of

# Compare syntax trees so comments and grouping are irrelevant. Integer 2,
# argument order and the parameterless reduction are part of the definition.
_MSE = ast.dump(ast.parse("((predictions - targets) ** 2).mean()", mode="eval").body)


def check(fn: object) -> str:
    """Authenticate a single supported expression and return its source digest.

    Lean evaluates the expression over exact inputs. This check makes no
    claims about Python operator overloads, broadcasting or native rounding.
    """
    if type(fn) is not FunctionType or (
        getattr(getattr(fn, "__viper_metric__", None), "specification", None)
        is not mean_squared_error
    ):
        raise ValueError("expected the registered mean_squared_error specification")
    syntax, source = source_of(fn)
    args = syntax.args
    if (
        tuple(a.arg for a in args.args) != mean_squared_error.inputs
        or args.posonlyargs
        or args.kwonlyargs
        or args.defaults
        or args.vararg
        or args.kwarg
    ):
        raise ValueError("expected mean_squared_error inputs (predictions, targets)")
    body = syntax.body[1:] if ast.get_docstring(syntax) is not None else syntax.body
    if (
        len(body) != 1
        or not isinstance(body[0], ast.Return)
        or body[0].value is None
        or ast.dump(body[0].value) != _MSE
    ):
        raise ValueError("expected return ((predictions - targets) ** 2).mean()")
    return hashlib.sha256(source.encode()).hexdigest()
