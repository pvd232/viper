"""Declare the outputs a stage promises to write."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from ._schema import ProtocolModel, RelPath, Symbol
from .artifact_values import FileObject
from .ids import OutputName, StageId
from .references import CallableRef, SnapshotFileRef
from .roles import DataRole

REPO_REL_PATH = TypeAdapter(RelPath)
_Loader = Callable[[FileObject], Any] | Callable[[Mapping[RelPath, FileObject]], Any]


class EntitySpec(ProtocolModel):
    """Freeze the NPZ columns and the loader module's two concrete types."""

    profile: Literal["control-fit/v1"] = "control-fit/v1"
    bank_type: Symbol
    value_type: Symbol
    key_field: Symbol
    shared_field: Symbol
    row_field: Symbol
    dependencies: tuple[SnapshotFileRef, ...] = ()

    @model_validator(mode="after")
    def validate_fields(self) -> Self:
        """Select three independent columns and unambiguous dependency paths."""
        if len({self.key_field, self.shared_field, self.row_field}) != 3:
            raise ValueError("entity columns must be distinct")
        paths = tuple(ref.path for ref in self.dependencies)
        if paths != tuple(sorted(set(paths))):
            raise ValueError("entity dependencies require unique ordered paths")
        return self


class OutputDraft(BaseModel):
    """Hold a declared output before protocol freezing."""

    model_config = ConfigDict(
        arbitrary_types_allowed=True,
        extra="forbid",
        frozen=True,
    )

    kind: Literal["file", "bundle"] = "file"
    path: RelPath
    loader: _Loader | None = None
    data_role: DataRole
    entity: EntitySpec | None = Field(default=None, exclude_if=lambda x: x is None)

    @model_validator(mode="after")
    def validate_loader(self) -> Self:
        """Require a workspace loader for structured bundles."""
        if self.entity and (self.kind != "file" or self.loader is None):
            raise ValueError("entity selection requires a single file with a loader")
        if self.kind == "bundle" and self.loader is None:
            raise ValueError("bundle outputs require an explicit loader")
        return self


class OutputSpec(ProtocolModel):
    """Pin a workspace loader or record the built-in file check as null."""

    kind: Literal["file", "bundle"] = "file"
    path: RelPath = Field(
        description="Declared output path; StageContext supplies its local write path."
    )
    relative_path: RelPath = Field(
        description="Output path chosen by the stage author before run namespacing."
    )
    loader: CallableRef | None
    data_role: DataRole
    entity: EntitySpec | None = Field(default=None, exclude_if=lambda x: x is None)

    @model_validator(mode="after")
    def validate_storage_path(self) -> Self:
        """Require the run-owned path to end at the declared output path."""
        if self.entity and (self.kind != "file" or self.loader is None):
            raise ValueError("entity selection requires a single file with a loader")
        if self.kind == "bundle" and self.loader is None:
            raise ValueError("bundle outputs require an explicit loader")
        if not self.path.endswith(f"/{self.relative_path}"):
            raise ValueError("output storage path differs from its declared path")
        return self


def output(
    *,
    relative_path: RelPath,
    loader: _Loader | None = None,
    data_role: DataRole,
    kind: Literal["file", "bundle"] = "file",
    entity: EntitySpec | None = None,
) -> OutputDraft:
    """Declare an output. VIPER verifies ordinary files by content.

    The relative path is scoped to this output within the run.
    Supply a loader to validate a file format or reconstruct a value.
    Bundles and resume_state require an explicit loader.
    """
    return OutputDraft(
        kind=kind,
        path=relative_path,
        loader=loader,
        entity=entity,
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
    "EntitySpec",
    "OutputDraft",
    "OutputSpec",
    "output",
    "run_output_path",
]
