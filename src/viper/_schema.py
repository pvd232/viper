"""Define shared protocol scalars, validators, and the frozen model base."""

from __future__ import annotations

import re
from collections.abc import Mapping
from itertools import combinations
from pathlib import Path
from typing import Annotated, Generic, TypeVar

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from .ids import HumanId


def validate_repo_rel_path(value: str) -> str:
    """Validate a normalized, POSIX, repository-relative path."""
    if not value:
        raise ValueError("expected nonempty repository-relative path")
    if "\\" in value:
        raise ValueError("expected POSIX repository-relative path")
    if any(ord(character) < 32 or ord(character) == 127 for character in value):
        raise ValueError("repository-relative path contains a control character")
    if value.startswith("/") or re.match(r"^[A-Za-z]:", value):
        raise ValueError("expected repository-relative path")
    if any(part in {"", ".", ".."} for part in value.split("/")):
        raise ValueError("repository-relative path contains an invalid component")
    return value


def validate_python_file_path(value: str) -> str:
    """Require a path that identifies a Python source file."""
    if not value.endswith(".py"):
        raise ValueError("expected repository-relative Python file path")
    return value


def validate_absolute_path(value: Path) -> Path:
    """Require an absolute filesystem path for a machine-local resource."""
    if not value.is_absolute():
        raise ValueError("expected absolute filesystem path")
    return value


def repo_file_paths_overlap(left: str, right: str) -> bool:
    """Return whether either file path equals or sits below the other."""
    return left == right or left.startswith(f"{right}/") or right.startswith(f"{left}/")


def validate_disjoint_paths(paths: Mapping[str, str]) -> None:
    """Require separately named materializations to occupy disjoint paths."""
    for (left_name, left), (right_name, right) in combinations(paths.items(), 2):
        if repo_file_paths_overlap(left, right):
            raise ValueError(
                f"paths collide: {left_name} ({left}) and {right_name} ({right})"
            )


RelPath = Annotated[str, AfterValidator(validate_repo_rel_path)]
AbsolutePath = Annotated[Path, AfterValidator(validate_absolute_path)]
PythonPath = Annotated[
    str,
    AfterValidator(validate_repo_rel_path),
    AfterValidator(validate_python_file_path),
]
Symbol = Annotated[str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")]
SHA256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
NonEmptyStr = Annotated[str, Field(min_length=1)]
NormalizedDistributionName = Annotated[
    str,
    Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$"),
]
GitCommit = Annotated[
    str,
    Field(pattern=r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$"),
]
ArtifactName = HumanId
BenchmarkId = HumanId

SelectionName = HumanId
RNGSeed = Annotated[int, Field(ge=0, le=2**32 - 1)]


class ProtocolModel(BaseModel):
    """Closed, frozen protocol object."""

    model_config = ConfigDict(extra="forbid", frozen=True)


Item = TypeVar("Item", bound=BaseModel)


class Page(ProtocolModel, Generic[Item]):
    """Return ordered records with an optional cursor for the following page."""

    items: tuple[Item, ...]
    next_cursor: str | None = None
