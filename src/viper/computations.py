"""Shared interfaces for registered methods, metrics and their results."""

from ._methods import Computation
from ._ontology import Result

__all__ = ["Computation", "Result"]
