"""Exact arithmetic shared by formula builders and all three array frontends.

An aligned row is either a vector or a series preserving its ordered named
coordinates. Scalar operators lift through strict map and zipWith. Their bodies
only refer to local elements, so an external input named x or y remains distinct.
"""

from __future__ import annotations

from typing import Literal

from . import _portable_tree as tree

Op = Literal["add", "sub", "mul", "div"]
Reduction = Literal["sum", "product", "mean", "populationVariance", "count"]
_X = tree.ScalarInput(binding="x")
_Y = tree.ScalarInput(binding="y")


def elements(value: tree.Node) -> tree.Node:
    """Keep each vector's axis until a coordinate reduction or selection."""
    if isinstance(value, (tree.Map, tree.ZipWith)):
        return value
    return tree.Coordinates(vector=value)


def pair(op: Op, left: tree.Node, right: tree.Node) -> tree.ZipWith:
    """Apply a scalar operation to every aligned coordinate in operand order."""
    return tree.ZipWith(
        left=elements(left),
        right=elements(right),
        body=tree.Binary(op=op, left=_X, right=_Y),
    )


def power(base: tree.Node, exponent: int) -> tree.Map:
    """Preserve strict evaluation of every powered operand."""
    return tree.Map(source=elements(base), body=tree.Power(base=_X, exponent=exponent))


def project(row: tree.Node, index: int, name: str) -> tree.Node:
    """Read the same original position from a raw or computed vector."""
    if isinstance(row, (tree.Map, tree.ZipWith)):
        return tree.Index(source=row, index=index)
    return tree.Coordinate(vector=row, name=name)


def dot(left: tree.Node, right: tree.Node) -> tree.Node:
    """Retain the direct geometry kernel when both operands are vectors."""
    if isinstance(left, (tree.Map, tree.ZipWith)) or isinstance(
        right, (tree.Map, tree.ZipWith)
    ):
        return tree.Reduce(op="sum", source=pair("mul", left, right))
    return tree.Binary(op="dot", left=left, right=right)


def reduce(op: Reduction, value: tree.Node) -> tree.Node:
    """Fuse only a sum of squares of the exact original vector difference."""
    if (
        op == "sum"
        and isinstance(value, tree.Map)
        and isinstance(value.source, tree.ZipWith)
        and isinstance(value.source.left, tree.Coordinates)
        and isinstance(value.source.right, tree.Coordinates)
        and value.body == tree.Power(base=_X, exponent=2)
        and value.source.body == tree.Binary(op="sub", left=_X, right=_Y)
    ):
        return tree.Binary(
            op="squaredDistance",
            left=value.source.left.vector,
            right=value.source.right.vector,
        )
    return tree.Reduce(op=op, source=elements(value))
