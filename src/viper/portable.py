"""Construct symbolic expressions for portable metric evaluation.

Each operation constructs an immutable expression node whose structure
is derived from the corresponding Lean constructor.

Numerical evaluation occurs separately, after VIPER binds the expression
to its authenticated inputs.
"""

from __future__ import annotations

from . import _portable_expression as _expr
from ._portable_types import Axis, Positions


def input(
    role: str,
    axis: Axis,
) -> _expr.VectorExpr:
    """Reference a named vector on an ordered coordinate axis.

    The role identifies the input that VIPER must supply at execution.
    The axis establishes the identity and ordering of its coordinates.
    """
    return _expr.Input(role=role, axis=axis)


def mean(
    collection_name: str,
    axis: Axis,
    expected_positions: Positions,
) -> _expr.VectorExpr:
    """Construct the componentwise arithmetic mean of a collection.

    Source positions identify individual occurrences. Two vectors with
    identical numerical values can contribute independently to the mean
    when they occupy distinct positions.
    """
    return _expr.Mean(
        collection_name=collection_name,
        axis=axis,
        expected_positions=expected_positions,
    )


def vsub(
    left: _expr.VectorExpr,
    right: _expr.VectorExpr,
) -> _expr.VectorExpr:
    """Subtract two vectors with identical ordered coordinate axes.

    The resulting vector inherits their shared axis.
    """
    return _expr.VectorSub(left=left, right=right)


def dot(
    left: _expr.VectorExpr,
    right: _expr.VectorExpr,
) -> _expr.ScalarExpr:
    """Construct the dot product of two aligned vectors.

    The expression produces a scalar regardless of the number of
    coordinates in the shared axis.
    """
    return _expr.Dot(left=left, right=right)
