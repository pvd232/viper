"""Define artifact declarations, identities, pointers, and resolved values."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator, Mapping
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, BinaryIO, Literal, TypeVar

from pydantic import (
    Field,
    model_validator,
)

from ._schema import (
    ArtifactName,
    ProtocolModel,
    RelPath,
    repo_file_paths_overlap,
)
from .ids import StageId
from .references import (
    FileIdentity,
    ResolvedBenchmarkResultRef,
    RunResultRef,
    SnapshotFileRef,
)


class StageArtifactRef(ProtocolModel):
    """Select one named artifact produced by one stage."""

    stage_id: StageId
    artifact_name: ArtifactName


class ArtifactPointer(ProtocolModel):
    """Select one artifact accepted as a reusable input."""

    schema_version: Literal[2] = 2
    run: RunResultRef
    artifact: StageArtifactRef
    benchmark_result: ResolvedBenchmarkResultRef | None = None


class ResolvedSingleFileArtifact(ProtocolModel):
    """Record the exact file representing one artifact."""

    kind: Literal["file"] = "file"
    relative_path: RelPath = Field(
        description="Workspace-relative path declared for artifact materialization."
    )
    file: SnapshotFileRef = Field(
        description="Immutable identity and storage path of the produced file."
    )


class ResolvedBundleMember(ProtocolModel):
    """Record one exact file beneath a bundle artifact's directory root."""

    relative_path: RelPath
    file: SnapshotFileRef


class ResolvedBundleArtifact(ProtocolModel):
    """Record every exact file representing one bundle artifact."""

    kind: Literal["bundle"] = "bundle"
    relative_path: RelPath = Field(
        description="Workspace-relative root declared for bundle materialization."
    )
    members: tuple[ResolvedBundleMember, ...] = Field(
        min_length=2,
        description="Ordered identities of the files beneath the output directory.",
    )

    @model_validator(mode="after")
    def validate_member_paths(self) -> ResolvedBundleArtifact:
        """Require unique, ordered, and nonoverlapping bundle member paths."""
        relative_paths = tuple(member.relative_path for member in self.members)
        if len(set(relative_paths)) != len(relative_paths):
            raise ValueError("bundle member paths must be unique")
        if relative_paths != tuple(sorted(relative_paths)):
            raise ValueError("bundle members must use canonical path order")

        for index, relative_path in enumerate(relative_paths):
            for prior_path in relative_paths[:index]:
                if repo_file_paths_overlap(relative_path, prior_path):
                    raise ValueError("bundle member paths must not overlap")

        return self


ResolvedArtifact = Annotated[
    ResolvedSingleFileArtifact | ResolvedBundleArtifact,
    Field(discriminator="kind"),
]


def artifact_members(
    artifact: ResolvedArtifact,
) -> dict[RelPath | None, SnapshotFileRef]:
    """Project the unnamed blob or exact relative members of an artifact."""
    if artifact.kind == "file":
        return {None: artifact.file}
    return {member.relative_path: member.file for member in artifact.members}


@dataclass(frozen=True, slots=True)
class FileObject:
    """Expose an immutable file value through a scoped, read-only stream.

    Its identity excludes the producing occurrence and storage address.
    The runtime supplies the opener; constructing a value does not read it.
    """

    identity: FileIdentity
    _opener: Callable[[], AbstractContextManager[BinaryIO]] = field(
        repr=False, compare=False
    )

    def open(self) -> AbstractContextManager[BinaryIO]:
        """Access the verified bytes without exposing their filesystem address."""
        return self._opener()

    def read_bytes(self) -> bytes:
        """Read the complete value through its managed access scope."""
        with self.open() as stream:
            return stream.read()

    def read_text(self, encoding: str = "utf-8") -> str:
        """Decode the complete value without exposing its original filename."""
        return self.read_bytes().decode(encoding)


@contextmanager
def open_file(path: Path) -> Iterator[BinaryIO]:
    """Open an already checked local file without exposing its pathname."""
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        stream = os.fdopen(descriptor, "rb")
    except BaseException:
        os.close(descriptor)
        raise
    with stream:
        yield stream


ArtifactObject = FileObject | Mapping[RelPath, FileObject]


_File = TypeVar("_File", bound=FileIdentity)


def artifact_value(
    members: Mapping[RelPath | None, _File],
    opener: Callable[[_File], AbstractContextManager[BinaryIO]],
) -> ArtifactObject:
    """Build one read-only scientific value without resolving its payload."""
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
    "ResolvedBundleMember",
    "ResolvedSingleFileArtifact",
    "StageArtifactRef",
]
