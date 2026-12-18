"""Validate the Python representations of exact portable expression fields."""

from __future__ import annotations

from fractions import Fraction
from math import gcd
from typing import Annotated, Self

from pydantic import AfterValidator, ConfigDict, Field, model_validator

from ._schema import NonEmptyStr, ProtocolModel

# Keep every bit in transit, including the sign of a rounded zero.
Binary64 = Annotated[int, Field(strict=True, ge=0, lt=2**64)]
ExactFields = tuple[tuple[NonEmptyStr, Fraction], ...]
FieldBits = tuple[tuple[NonEmptyStr, Binary64], ...]


def _unique(positions: tuple[int, ...]) -> tuple[int, ...]:
    """Count equal vectors separately only when their source positions differ."""
    if len(set(positions)) != len(positions):
        raise ValueError("duplicate source position")
    return positions


def _distinct(names: tuple[str, ...]) -> tuple[str, ...]:
    """Reject ambiguous axes before a v2 vector leaves Python."""
    if len(set(names)) != len(names):
        raise ValueError("duplicate coordinate")
    return names


Axis = tuple[str, ...]
NamedAxis = Annotated[Axis, AfterValidator(_distinct)]
Positions = Annotated[
    tuple[Annotated[int, Field(ge=0)], ...],
    Field(min_length=1),
    AfterValidator(_unique),
]


class Rational(ProtocolModel):
    """Represent a Lean Rat exactly, with one reduced spelling for each value."""

    model_config = ConfigDict(strict=True)
    numerator: int = Field(description="Signed numerator of the exact rational.")
    denominator: int = Field(gt=0, description="Positive denominator in lowest terms.")

    @model_validator(mode="after")
    def _reduced(self) -> Self:
        """Require coprime terms, including a denominator of one for zero."""
        if gcd(self.numerator, self.denominator) != 1:
            raise ValueError("rational factor must be in lowest terms")
        return self


class Expression(ProtocolModel):
    """A frozen symbolic node whose fields must retain their declared types."""

    model_config = ConfigDict(strict=True)

    def __bool__(self) -> bool:
        """Reject Python branches that depend on an unevaluated expression."""
        raise TypeError("a portable expression has no truth value")
