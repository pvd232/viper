"""Read scientific values without changing the serialized result fields."""

from __future__ import annotations

import struct
from fractions import Fraction
from typing import TYPE_CHECKING, Any

from . import _result
from ._deferred import _ontology as o


class MetricAccess:
    """Select ordered values and expose evidence only on an authenticated read."""

    if TYPE_CHECKING:
        fields: o.MetricFields
        producer: Any

        @property
        def payload(self) -> Any: ...

    def __getitem__(self, field: str) -> float | None:
        word = dict(self.fields)[field]
        return None if word is None else struct.unpack(">d", word.to_bytes(8, "big"))[0]

    @property
    def value(self) -> Any:
        """Return the scientific value, decoding approximations as binary64."""
        if hasattr(self, "_science"):
            value = self.payload
            if not isinstance(value, _result.Bounded):
                return value
        bits = self.bits
        return None if bits is None else struct.unpack(">d", bits.to_bytes(8, "big"))[0]

    @property
    def bits(self) -> int | None:
        """Read the original unsigned binary64 encoding of a scalar."""
        if len(self.fields) != 1:
            raise ValueError("select one named metric field")
        return self.fields[0][1]

    @property
    def assignments(self) -> tuple[int, ...]:
        return self.payload.assignments

    @property
    def centers(self) -> tuple[tuple[Fraction, ...], ...]:
        return self.payload.centers

    @property
    def inertia(self) -> Fraction:
        return self.payload.inertia

    @property
    def iterations(self) -> int:
        return self.payload.iterations

    @property
    def converged(self) -> bool:
        return self.payload.converged

    @property
    def lower(self) -> Fraction:
        return self.payload.lower

    @property
    def upper(self) -> Fraction:
        return self.payload.upper

    @property
    def bounds(self) -> tuple[Fraction, Fraction]:
        return self.lower, self.upper

    def _issued_ref(self) -> o.ArtifactRef[Any, Any] | None:
        # Copies with updates bypass validation and True == 1 == 1.0. Only
        # expose the original reference while the issued evidence is unchanged.
        payload = getattr(self, "_payload", None)
        if (
            type(payload) is not tuple
            or len(payload) != 5
            or payload[0] is not self.producer
            or payload[1] is not self.fields
            or payload[4] is not getattr(self, "_science", None)
            or type(payload[3]) is not tuple
            or len(payload[3]) != len(_result.ISSUED_ATTRIBUTES)
        ):
            return None
        for key, value in zip(_result.ISSUED_ATTRIBUTES, payload[3], strict=True):
            if self.__dict__.get(key) is not value:
                return None
        return payload[2]

    @property
    def ref(self) -> o.ArtifactRef[Any, Any]:
        """Return the reference issued for this exact published occurrence."""
        ref = self._issued_ref()
        if ref is None:
            raise ValueError("expected an unchanged published metric result")
        return ref

    @property
    def status(self) -> str:
        if self._issued_ref() is None:
            return "unverified"
        return getattr(self, "_status", "unverified")

    @property
    def metric_id(self) -> str | None:
        """Return the stage declaration ID when this occurrence has a recording."""
        return (
            getattr(self, "_metric_id", None) if self.status != "unverified" else None
        )

    @property
    def epoch(self) -> int | None:
        """Return the epoch supplied at the recording boundary."""
        return getattr(self, "_epoch", None) if self.status != "unverified" else None

    @property
    def step(self) -> int | None:
        """Return the step supplied at the recording boundary."""
        return getattr(self, "_step", None) if self.status != "unverified" else None

    @property
    def reason(self) -> str | None:
        return getattr(self, "_reason", None) if self.status == "native" else None

    @property
    def operation(self) -> str | None:
        """Identify the first operation that required native evaluation."""
        return getattr(self, "_operation", None) if self.status == "native" else None

    @property
    def line(self) -> int | None:
        """Locate the native operation when the function source is available."""
        return getattr(self, "_line", None) if self.status == "native" else None

    def exact(self, field: str) -> Fraction | None:
        if hasattr(self, "_science"):
            value = self.payload
            if isinstance(value, _result.Bounded):
                raise ValueError("bounded result has no exact scalar value")
            if isinstance(value, _result.Clustering):
                if field != "inertia":
                    raise KeyError(field)
                return value.inertia
            if field != "value":
                raise KeyError(field)
            return value
        if self.status != "certified":
            raise ValueError("exact values require verified numerical evidence")
        return dict(getattr(self, "_exact"))[field]

    def field(self, name: str) -> o.ArtifactRef[Any, Any]:
        """Cite one scientific field for a downstream stage computation.

        This selects the original occurrence in memory. The receiving plan
        authenticates its evidence and checks the expected kind of value.
        """
        if self.status != "certified" or self.metric_id is None:
            raise ValueError("field selection requires a certified stage result")
        if type(name) is not str or not name:
            raise TypeError("expected a nonempty field name")
        names = tuple(key for key, _ in self.fields)
        if hasattr(self, "_science"):
            value = self.payload
            if isinstance(value, _result.Clustering):
                names = _result.CLUSTER_ARRAYS + _result.CLUSTER_SCALARS
            elif isinstance(value, _result.Bounded):
                names = ("value", *_result.INTERVAL_ENDPOINTS)
        if names.count(name) != 1:
            raise KeyError(name)
        return self.ref.select(name)


class VerificationAccess:
    """Resolve the subject of the new verification independently of the metric."""

    if TYPE_CHECKING:
        fields: Any
        producer: Any

        @property
        def payload(self) -> Any: ...

    @property
    def subject(self) -> o.ArtifactRef[Any, Any]:
        if not hasattr(self, "_subject") or getattr(self, "_payload", None) != (
            self.producer,
            self.fields,
        ):
            raise ValueError("load the verification with its producing call")
        return getattr(self, "_subject")
