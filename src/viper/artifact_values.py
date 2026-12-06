"""Describe expected outputs, saved output files, and references to those files."""

from __future__ import annotations

import hashlib
import os
import stat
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

from ._cloud import LocalSource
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
    """Identify one artifact in a completed run and its benchmark evidence."""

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
    members: tuple[ResolvedBundleMember, ...] = Field(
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


def stream_file_identity(stream: BinaryIO) -> FileIdentity:
    """Hash an open file in bounded chunks and rewind it for reading."""
    digest = hashlib.sha256()
    size = 0
    stream.seek(0)
    while chunk := stream.read(1024 * 1024):
        digest.update(chunk)
        size += len(chunk)
    stream.seek(0)
    return FileIdentity(sha256=digest.hexdigest(), bytes=size)


FileObservation = tuple[int, int, int, int]
ObservedPath = tuple[Path, FileObservation]


@contextmanager
def open_file(
    path: Path,
    *,
    expected: FileIdentity | None = None,
    observation: FileObservation | None = None,
) -> Iterator[BinaryIO]:
    """Open read-only bytes and check mutable content when an identity is supplied."""
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        stream = os.fdopen(descriptor, "rb")
    except BaseException:
        os.close(descriptor)
        raise
    with stream:
        status = os.fstat(stream.fileno())
        observed = LocalSource.observation(status)
        if not stat.S_ISREG(status.st_mode):
            raise ValueError("artifact payload is not a regular file")
        if observation is not None and (expected is None or observed != observation):
            raise ValueError("verified payload changed before opening")
        if expected is not None:
            if status.st_size != expected.bytes:
                raise ValueError("live output bytes differ: byte-count mismatch")
            if observation is None:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()  # type: ignore[arg-type]
                stream.seek(0)
                if digest != expected.sha256:
                    raise ValueError("live output bytes differ: SHA-256 mismatch")
            if (
                LocalSource.observation(os.fstat(stream.fileno())) != observed
                or LocalSource.observation(path.lstat()) != observed
            ):
                raise ValueError("payload changed during verification")
        try:
            yield stream
        finally:
            if expected is not None and (
                LocalSource.observation(os.fstat(stream.fileno())) != observed
                or LocalSource.observation(path.lstat()) != observed
            ):
                raise ValueError("verified payload changed while open")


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
    "ResolvedBundleMember",
    "ResolvedSingleFileArtifact",
    "StageArtifactRef",
]
