"""Read scientific values without changing the serialized result fields."""

from __future__ import annotations

import struct
from fractions import Fraction
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ._ontology import ArtifactRef, MetricFields


class MetricAccess:
    """Select ordered values and expose evidence only on an authenticated read."""

    if TYPE_CHECKING:
        fields: MetricFields
        producer: Any

    def __getitem__(self, field: str) -> float | None:
        word = dict(self.fields)[field]
        return None if word is None else struct.unpack(">d", word.to_bytes(8, "big"))[0]

    @property
    def value(self) -> float | None:
        bits = self.bits
        return None if bits is None else struct.unpack(">d", bits.to_bytes(8, "big"))[0]

    @property
    def bits(self) -> int | None:
        """Read the original unsigned binary64 encoding of a scalar."""
        if len(self.fields) != 1:
            raise ValueError("select one named metric field")
        return self.fields[0][1]

    def _issued_ref(self) -> ArtifactRef[Any, Any] | None:
        # Copies with updates bypass validation and True == 1 == 1.0. Only
        # expose the original reference while both immutable objects match.
        payload = getattr(self, "_payload", None)
        if (
            payload is None
            or payload[0] is not self.producer
            or payload[1] is not self.fields
        ):
            return None
        return payload[2]

    @property
    def ref(self) -> ArtifactRef[Any, Any]:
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
        if self.status != "certified":
            raise ValueError("exact values require verified numerical evidence")
        return dict(getattr(self, "_exact"))[field]


class VerificationAccess:
    """Resolve the subject of the new verification independently of the metric."""

    if TYPE_CHECKING:
        fields: Any
        producer: Any

    @property
    def subject(self) -> ArtifactRef[Any, Any]:
        if not hasattr(self, "_subject") or getattr(self, "_payload", None) != (
            self.producer,
            self.fields,
        ):
            raise ValueError("load the verification with its producing call")
        return getattr(self, "_subject")
