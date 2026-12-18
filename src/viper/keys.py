"""Define the standard input and output names used by built-in stages."""

from typing import Final

from .ids import InputName, OutputName

MODEL: Final[OutputName] = "model"
RESUME_STATE: Final[OutputName] = "resume_state"
TEST: Final[InputName] = "test"
PREDICTIONS: Final[OutputName] = "predictions"

__all__ = ["MODEL", "PREDICTIONS", "RESUME_STATE", "TEST"]
