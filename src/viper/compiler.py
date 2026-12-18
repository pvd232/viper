"""Build exact formulas or evaluate groups of aligned rows."""

from __future__ import annotations

import numpy as np

from ._array_formula import input, literal, rows, scalar

__all__ = [
    "batch_evidence",
    "evaluate_groups",
    "exact_batch",
    "input",
    "literal",
    "mean_products",
    "rows",
    "scalar",
]


def mean_products(matrix, pairs):
    """Return a common denominator and ordered exact products of group means.

    Each pair contains two tuples of member positions. Equal groups and
    symmetric products share arithmetic while every requested use is retained.
    The application owns validation of study membership and independent replay.
    """
    from ._portable_radix import prepare32  # noqa: PLC0415

    groups = {}
    edges = {}
    uses = []
    for left, right in pairs:
        for group in (left, right):
            if (
                type(group) is not tuple
                or not group
                or any(type(i) is not int for i in group)
                or any(a >= b for a, b in zip(group, group[1:]))
            ):
                raise ValueError(
                    "expected strictly increasing integer member positions"
                )
        a = groups.setdefault(left, len(groups))
        b = groups.setdefault(right, len(groups))
        uses.append(edges.setdefault((min(a, b), max(a, b)), len(edges)))
    if not edges:
        raise ValueError("expected group pairs")
    bank = prepare32(
        matrix,
        [(group, None) for group in groups],
        np.array(list(edges), np.int64),
        uses=64,
    )
    products = tuple(bank.numerators())
    return bank.denominator, tuple(products[i] for i in uses)


def evaluate_groups(metric, matrix, *, axis, roles, selections):
    """Evaluate a metric's rational combinations of products of group means.

    Return field names, the common positive denominator and ordered integer
    numerators. Use this kernel inside a verified workload. The caller provides
    authorized row selections and independently validates the entire result.
    """
    from ._metric_bank import evaluate  # noqa: PLC0415

    return evaluate(metric, matrix, axis, roles, selections)


def batch_evidence(records, execution, rows):
    """Retain exact field sets for one execution before linking its verdict."""
    from ._metric_batch import evidence  # noqa: PLC0415

    return evidence(records, execution, rows)


def exact_batch(records, execution, proof):
    """Recover all exact fields from a registered, independently checked batch."""
    from ._metric_batch import exact  # noqa: PLC0415

    return exact(records, execution, proof)
