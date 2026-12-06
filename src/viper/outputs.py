"""Declare the outputs a stage promises to write."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from ._schema import ProtocolModel, RelPath
from .artifact_values import FileObject
from .ids import OutputName, StageId
from .references import CallableRef
from .roles import DataRole

REPO_REL_PATH = TypeAdapter(RelPath)


class OutputDraft(BaseModel):
    """Hold one callable-backed output before protocol freezing."""

    model_config = ConfigDict(
        arbitrary_types_allowed=True,
        extra="forbid",
        frozen=True,
    )

    kind: Literal["file", "bundle"] = "file"
    path: RelPath
    loader: Callable[[FileObject], Any] | Callable[[Mapping[RelPath, FileObject]], Any]
    data_role: DataRole


class OutputSpec(ProtocolModel):
    """Declare one output using an exact loader reference."""

    kind: Literal["file", "bundle"] = "file"
    path: RelPath = Field(
        description="Declared output path; StageContext supplies its local write path."
    )
    relative_path: RelPath = Field(
        description="Output path chosen by the stage author before run namespacing."
    )
    loader: CallableRef
    data_role: DataRole

    @model_validator(mode="after")
    def validate_storage_path(self) -> Self:
        """Require the run-owned path to end at the declared output path."""
        if not self.path.endswith(f"/{self.relative_path}"):
            raise ValueError("output storage path differs from its declared path")
        return self


def output(
    *,
    path: RelPath,
    loader: Callable[[FileObject], Any] | Callable[[Mapping[RelPath, FileObject]], Any],
    data_role: DataRole,
    kind: Literal["file", "bundle"] = "file",
) -> OutputDraft:
    """Declare one file or directory a stage promises to write."""
    return OutputDraft(
        kind=kind,
        path=path,
        loader=loader,
        data_role=data_role,
    )


def run_output_path(
    *,
    stage_id: StageId,
    output_name: OutputName,
    relative_path: RelPath,
) -> RelPath:
    """Generate the run-relative path owned by one named stage output."""
    return REPO_REL_PATH.validate_python(
        f"artifacts/{stage_id}/{output_name}/{relative_path}"
    )


__all__ = [
    "OutputDraft",
    "OutputSpec",
    "output",
    "run_output_path",
]
