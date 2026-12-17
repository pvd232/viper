"""Describe expected outputs, saved output files, and references to those files."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, BinaryIO, Literal, TypeVar

from pydantic import (
    Field,
    model_validator,
)

from ._file_identity import FileObservation, open_file  # noqa: F401
from ._ontology import ArtifactRef
from ._schema import (
    ArtifactName,
    ProtocolModel,
    RelPath,
    repo_file_paths_overlap,
)
from .ids import StageId
from .references import (
    BenchmarkFile,
    FileIdentity,
    RunFile,
    SnapshotFileRef,
)


class StageArtifactRef(ProtocolModel):
    """Select one named artifact produced by one stage."""

    stage_id: StageId = Field(description="Stage that produced the artifact.")
    artifact_name: ArtifactName = Field(description="Name declared by that stage.")


class ArtifactPointer(ProtocolModel):
    """Identify one artifact in a completed run and its benchmark evidence."""

    schema_version: Literal[2] = 2
    run: RunFile
    artifact: StageArtifactRef
    benchmark_result: BenchmarkFile | None = None

    def occurrence(self) -> ArtifactRef:
        """Project a pin and its original output. Authenticate the run before use.

        The pin names a specific immutable run document across exact copies.
        A separately encoded document needs its own authentication.
        """
        return ArtifactRef(
            digest=self.run.sha256,
            selector=(self.artifact.stage_id, self.artifact.artifact_name),
        )


class ResolvedSingleFileArtifact(ProtocolModel):
    """Record a single file relative to its workspace or enclosing bundle."""

    kind: Literal["file"] = "file"
    relative_path: RelPath = Field(
        description="Workspace-relative path declared for artifact materialization."
    )
    file: SnapshotFileRef = Field(
        description="Immutable identity and storage path of the produced file."
    )


def validate_member_paths(paths: tuple[RelPath, ...]) -> None:
    """Require unique, canonically ordered, disjoint file paths."""
    if len(set(paths)) != len(paths):
        raise ValueError("bundle member paths must be unique")
    if paths != tuple(sorted(paths)):
        raise ValueError("bundle members must use canonical path order")
    if any(
        repo_file_paths_overlap(left, right)
        for index, left in enumerate(paths)
        for right in paths[index + 1 :]
    ):
        raise ValueError("bundle member paths must not overlap")


class ResolvedBundleArtifact(ProtocolModel):
    """Record every exact file representing one bundle artifact."""

    kind: Literal["bundle"] = "bundle"
    relative_path: RelPath = Field(
        description="Workspace-relative root declared for bundle materialization."
    )
    members: tuple[ResolvedSingleFileArtifact, ...] = Field(
        min_length=2,
        description="Ordered identities of the files beneath the output directory.",
    )

    @model_validator(mode="after")
    def validate_member_paths(self) -> ResolvedBundleArtifact:
        """Require unique, ordered, and nonoverlapping bundle member paths."""
        validate_member_paths(tuple(member.relative_path for member in self.members))
        return self


ResolvedArtifact = Annotated[
    ResolvedSingleFileArtifact | ResolvedBundleArtifact,
    Field(discriminator="kind"),
]


def artifact_members(
    artifact: ResolvedArtifact,
) -> dict[RelPath | None, SnapshotFileRef]:
    """Derive the unnamed blob or exact relative members of an artifact."""
    if artifact.kind == "file":
        return {None: artifact.file}
    return {member.relative_path: member.file for member in artifact.members}


@dataclass(frozen=True, slots=True)
class FileObject:
    """Expose an immutable file value through a scoped, read-only stream.

    Its identity excludes the producing occurrence and storage address.
    The runtime supplies an opener that resolves the payload on access.
    """

    identity: FileIdentity
    _opener: Callable[[], AbstractContextManager[BinaryIO]] = field(
        repr=False, compare=False
    )

    def open(self) -> AbstractContextManager[BinaryIO]:
        """Access verified bytes through a scoped read-only stream."""
        return self._opener()

    def read_bytes(self) -> bytes:
        """Read the complete value through its managed access scope."""
        with self.open() as stream:
            return stream.read()

    def read_text(self, encoding: str = "utf-8") -> str:
        """Decode the entire verified file value as text."""
        return self.read_bytes().decode(encoding)


ObservedPath = tuple[Path, FileObservation]


ArtifactObject = FileObject | Mapping[RelPath, FileObject]


_File = TypeVar("_File", bound=FileIdentity)


def artifact_value(
    members: Mapping[RelPath | None, _File],
    opener: Callable[[_File], AbstractContextManager[BinaryIO]],
) -> ArtifactObject:
    """Build a read-only value whose opener resolves its payload on demand."""
    values = {
        name: FileObject(
            FileIdentity(sha256=file.sha256, bytes=file.bytes), partial(opener, file)
        )
        for name, file in members.items()
    }
    if None in values:
        if len(values) != 1:
            raise ValueError("bundle identity requires named members")
        return values[None]
    return MappingProxyType(
        {name: value for name, value in values.items() if name is not None}
    )


__all__ = [
    "ArtifactObject",
    "ArtifactPointer",
    "FileObject",
    "ResolvedArtifact",
    "ResolvedBundleArtifact",
    "ResolvedSingleFileArtifact",
    "StageArtifactRef",
]
