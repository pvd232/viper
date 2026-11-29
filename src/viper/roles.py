"""Define the scientific data-use roles."""

from enum import StrEnum


class DataRole(StrEnum):
    """Classify data by its permitted scientific use."""

    TRAIN = "train"
    VALIDATION = "validation"
    TEST = "test"
    BENCHMARK = "benchmark"


__all__ = ["DataRole"]
