"""Typed scientific payloads, transported independently of the scalar summary."""

from __future__ import annotations

import json
import struct
from dataclasses import dataclass, replace
from fractions import Fraction
from typing import Any, TypeVar

from ._deferred import _ontology as o


@dataclass(frozen=True, slots=True)
class Clustering:
    """One Lloyd fit. Assignments refer to the final ordered centers."""

    assignments: tuple[int, ...]
    centers: tuple[tuple[Fraction, ...], ...]
    inertia: Fraction
    iterations: int
    converged: bool


@dataclass(frozen=True, slots=True)
class Bounded:
    """A certified interval and its displayed binary64 approximation."""

    lower: Fraction
    upper: Fraction
    bits: int


Scientific = Clustering | Bounded | Fraction
_T = TypeVar("_T", bound=Scientific)
CLUSTER_ARRAYS = ("assignments", "centers")
CLUSTER_SCALARS = ("converged", "iterations", "inertia")
INTERVAL_ENDPOINTS = ("lower", "upper")
# Capture the in-memory evidence used by MetricAccess at issuance. A shallow
# copy may reuse it, but replacing any of it invalidates the original citation.
ISSUED_ATTRIBUTES = (
    "_status",
    "_exact",
    "_metric_id",
    "_epoch",
    "_step",
    "_reason",
    "_operation",
    "_line",
)


class Selected(tuple):
    """A field carrying its original citation until explicitly copied."""

    def __new__(cls, values: tuple, ref: o.ArtifactRef):
        value = super().__new__(cls, values)
        object.__setattr__(value, "_ref", ref)
        return value

    def __setattr__(self, name, value):
        raise AttributeError("immutable selection")

    def __delattr__(self, name):
        raise AttributeError("immutable selection")

    @property
    def ref(self) -> o.ArtifactRef:
        return object.__getattribute__(self, "_ref")

    def __copy__(self):
        return tuple(self)

    def __deepcopy__(self, memo):
        return tuple(self)

    def __reduce__(self):
        return (tuple, (tuple(self),))


def _fraction(value: Fraction) -> tuple[int, int]:
    if type(value) is not Fraction:
        raise ValueError("expected an exact fraction")
    return value.numerator, value.denominator


def encode(value: Scientific) -> bytes:
    """Preserve integer labels, ordered axes, exact coordinates, and bounds."""
    data: tuple[Any, ...]
    if type(value) is Clustering:
        centers = value.centers
        if (
            not value.assignments
            or not centers
            or not centers[0]
            or type(value.iterations) is not int
            or value.iterations < 0
            or type(value.converged) is not bool
            or value.inertia < 0
            or any(
                type(k) is not int or not 0 <= k < len(centers)
                for k in value.assignments
            )
            or any(len(row) != len(centers[0]) for row in centers)
        ):
            raise ValueError("invalid clustering")
        data = (
            "clustering",
            value.assignments,
            [[_fraction(x) for x in row] for row in centers],
            _fraction(value.inertia),
            value.iterations,
            value.converged,
        )
    elif type(value) is Bounded:
        if (
            value.lower > value.upper
            or type(value.bits) is not int
            or not 0 <= value.bits < 2**64
            or (value.bits >> 52) & 2047 == 2047
        ):
            raise ValueError("invalid bounded value")
        data = ("bounded", _fraction(value.lower), _fraction(value.upper), value.bits)
    elif isinstance(value, Fraction):
        data = ("exact", _fraction(value))
    else:
        raise ValueError("unknown scientific value")
    return json.dumps(data, separators=(",", ":"), allow_nan=False).encode()


def decode(raw: bytes) -> Scientific:
    """Accept only the canonical spelling of a complete typed payload."""
    try:
        value: Scientific
        match json.loads(raw):
            case ["clustering", labels, matrix, inertia, iterations, converged]:
                value = Clustering(
                    tuple(labels),
                    tuple(tuple(Fraction(*q) for q in row) for row in matrix),
                    Fraction(*inertia),
                    iterations,
                    converged,
                )
            case ["bounded", a, b, bits]:
                value = Bounded(Fraction(*a), Fraction(*b), bits)
            case ["exact", q]:
                value = Fraction(*q)
            case _:
                raise ValueError("unknown scientific payload")
        if encode(value) != raw:
            raise ValueError("noncanonical scientific payload")
        return value
    except (ValueError, TypeError, ZeroDivisionError, OverflowError) as exc:
        raise ValueError("invalid scientific payload") from exc


def words(value: Scientific) -> o.MetricFields:
    """Keep the scalar summary as a projection of the complete output."""
    if isinstance(value, Bounded):
        return (("value", value.bits),)
    if isinstance(value, Clustering):
        name, q = "inertia", value.inertia
    else:
        name, q = "value", value
    return ((name, int.from_bytes(struct.pack(">d", float(q)), "big")),)


def select(value: Scientific, field: str, ref: o.ArtifactRef) -> Any:
    """Select one field from a payload recovered from a checked occurrence."""
    if isinstance(value, Clustering):
        if field in CLUSTER_ARRAYS:
            return Selected(getattr(value, field), ref)
        if field in CLUSTER_SCALARS:
            return getattr(value, field)
    if isinstance(value, Bounded) and field in INTERVAL_ENDPOINTS:
        return getattr(value, field)
    raise KeyError(field)


def attach(result: o.Result, value: _T) -> o.Result[_T]:
    """Bind a recovered payload to its authenticated occurrence and summary."""
    if result.status != "certified" or words(value) != result.fields:
        raise ValueError("scientific payload differs from the verified result")
    ref = result.ref
    # Build the selected arrays once. Reading inertia or convergence is O(1).
    bound = (
        replace(
            value,
            assignments=Selected(value.assignments, ref.select("assignments")),
            centers=Selected(value.centers, ref.select("centers")),
        )
        if isinstance(value, Clustering)
        else value
    )
    binding = (ref, bound)
    return result.model_copy(
        update={
            "_science": binding,
            "_payload": (*getattr(result, "_payload")[:4], binding),
        }
    )


def direct(value: _T) -> o.Result[_T]:
    """Give a direct calculation the same accessors without an issued reference."""
    row = o.Result.model_construct(producer=None, fields=words(value))
    return row.model_copy(update={"_science": (None, value)})


def payload(result: o.Result) -> Any:
    """Preserve provenance on the structured fields of an unchanged occurrence."""
    entry = getattr(result, "_science", None)
    if entry is None:
        raise ValueError("expected a typed scientific result")
    ref, value = entry
    if ref is None:
        if result.producer is not None:
            raise ValueError("changed standalone result")
    elif result.ref != ref:
        raise ValueError("changed scientific result")
    return value


def scalar_ref(result: o.Result) -> o.ArtifactRef:
    """Select an unambiguous exact scalar, never a structured result's index."""
    if len(result.fields) != 1 or (
        hasattr(result, "_science") and not isinstance(result.payload, Fraction)
    ):
        raise ValueError("expected one exact scalar result, select a field explicitly")
    name, _ = result.fields[0]
    ref = result.field(name)
    if not isinstance(result.exact(name), Fraction):
        raise ValueError("expected an exact scalar result")
    return ref
