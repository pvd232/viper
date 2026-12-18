"""Lower one checked, shape-independent mean-product graph over ordered selections."""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable
from typing import Any

import numpy as np
from numpy.typing import NDArray

from . import _portable_numpy as frontend
from . import _portable_tree as tree
from ._metric_call import inspect_metric
from ._portable_types import Axis
from .evidence import VerificationError

_Group = tuple[int, ...]
_Columns = tuple[NDArray[np.object_], int]


def evaluate(
    metric: Callable[..., Any],
    matrix: NDArray[np.float32],
    axis: Axis,
    roles: tuple[str, ...],
    selections: Iterable[tuple[_Group, ...]],
) -> tuple[tuple[str, ...], int, list[list[int]]]:
    """Fuse exact roots across a workload whose only vector leaves are row means."""
    from .compiler import mean_products  # noqa: PLC0415

    inspect_metric(metric)
    rows = tuple(selections)
    if (
        not rows
        or not roles
        or len(set(roles)) != len(roles)
        or not axis
        or type(matrix) is not np.ndarray
        or matrix.ndim != 2
        or matrix.shape[1] != len(axis)
        or matrix.dtype != np.dtype("<f4")
        or not np.isfinite(matrix).all()
    ):
        raise VerificationError("expected finite binary32 rows on one named axis")
    for row in rows:
        if type(row) is not tuple or len(row) != len(roles):
            raise VerificationError("invalid role count")
        for group in row:
            if (
                type(group) is not tuple
                or not group
                or any(type(i) is not int or not 0 <= i < len(matrix) for i in group)
                or any(i >= j for i, j in zip(group, group[1:]))
            ):
                raise VerificationError("invalid ordered group membership")

    # Capture actual calls and output order with the same checked NumPy frontend
    # as a single evaluation. Only complete, nonempty axis-zero means can reach
    # a product. The selected row count never enters a scalar expression.
    first = dict(zip(roles, rows[0], strict=True))
    trace = frontend.capture(
        metric,
        {k: matrix[list(indices)] for k, indices in first.items()},
        axis=axis,
        positions=first,
    )
    indices = {name: i for i, name in enumerate(roles)}
    products: dict[tree.Binary, int] = {}
    pairs: list[tuple[int, int]] = []

    def role(node: tree.Node) -> int:
        if (
            isinstance(node, tree.Reduce)
            and node.op == "mean"
            and isinstance(node.source, tree.Select)
            and node.source.positions == first[node.source.binding]
        ):
            return indices[node.source.binding]
        raise VerificationError("batch products require whole-group means")

    def collect(node: tree.Node) -> None:
        if isinstance(node, tree.Constant):
            return
        if isinstance(node, tree.Binary):
            if node.op == "dot":
                if node not in products:
                    products[node] = len(pairs)
                    pairs.append((role(node.left), role(node.right)))
                return
            if node.op in ("add", "sub", "mul", "div"):
                if node.op == "div" and (
                    not isinstance(node.right, tree.Constant)
                    or not node.right.value.numerator
                ):
                    raise VerificationError("expected nonzero constant divisor")
                collect(node.left)
                collect(node.right)
                return
        raise VerificationError("unsupported mean-product expression")

    for _, root in trace.fields:
        collect(root)
    if not pairs:
        raise VerificationError("expected a mean product")
    denominator, raw = mean_products(
        matrix, ((row[i], row[j]) for i, j in pairs for row in rows)
    )
    # Integer object arrays preserve arbitrarily wide results. No column is
    # converted to a floating-point value before its final declared rounding.
    bank = np.array(raw, dtype=object).reshape(len(pairs), len(rows))
    columns: dict[tree.Node, _Columns] = {}

    def lower(node: tree.Node) -> _Columns:
        if node not in columns:
            columns[node] = emit(node)
        return columns[node]

    def emit(node: tree.Node) -> _Columns:
        if isinstance(node, tree.Constant):
            return np.full(
                len(rows), node.value.numerator, dtype=object
            ), node.value.denominator
        if not isinstance(node, tree.Binary):
            raise VerificationError("unexpected operation")
        if node.op == "dot":
            return bank[products[node]], denominator
        left, p = lower(node.left)
        if node.op == "div" and isinstance(node.right, tree.Constant):
            n = node.right.value.numerator
            sign = -1 if n < 0 else 1
            return left * (sign * node.right.value.denominator), p * abs(n)
        right, q = lower(node.right)
        if node.op == "mul":
            return left * right, p * q
        scale = math.lcm(p, q)
        a, b = left * (scale // p), right * (scale // q)
        if node.op not in ("add", "sub"):
            raise VerificationError("unsupported scalar operation")
        return (a + b if node.op == "add" else a - b), scale

    outputs = [lower(root) for _, root in trace.fields]
    common = math.lcm(*(d for _, d in outputs))
    values = np.stack([c * (common // d) for c, d in outputs], axis=1)
    return tuple(k for k, _ in trace.fields), common, values.tolist()
