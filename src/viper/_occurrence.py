"""Generated from Diagnostic.Observation by lean/GenerateOccurrence.lean."""

from typing import Annotated, Generic, TypeVar

from pydantic import Field

from ._schema import ProtocolModel, Symbol
from .ids import HumanId

Natural = Annotated[int, Field(strict=True, ge=0)]
_Outcome = TypeVar("_Outcome")


class ObservationModel(ProtocolModel, Generic[_Outcome]):
    """An original worker observation with an exact outcome encoding."""

    ordinal: Natural
    field: HumanId
    binding: tuple[tuple[Symbol, Natural, Natural], ...] = Field(min_length=1)
    outcome: _Outcome
