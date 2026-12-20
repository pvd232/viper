"""Describe expected outputs, saved output files, and references to those files."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from types import MappingProxyType
from typing import (
    Annotated,
    BinaryIO,
    Literal,
    Protocol,
    TypeVar,
    runtime_checkable,
)

from pydantic import (
    Field,
    model_validator,
)

from ._deferred import benchmark
from ._file_identity import FileObservation, open_file  # noqa: F401
from ._ontology import ArtifactRef
from ._schema import (
    ArtifactName,
    ProtocolModel,
    RelPath,
    repo_file_paths_overlap,
)
from .ids import RunId, StageId
from .references import (
    BenchmarkFile,
    RunFile,
    SnapshotFileRef,
    _FileIdentity,
)
from .roles import DataRole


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


@runtime_checkable
class Readable(Protocol):
    """A declared file supports scoped streaming and convenient whole-file reads."""

    def open(self) -> AbstractContextManager[BinaryIO]:
        """Open a scoped stream for reading."""
        ...

    def read_bytes(self) -> bytes:
        """Read the verified contents."""
        ...

    def read_text(self, encoding: str = "utf-8") -> str:
        """Read the verified contents as text."""
        ...


@dataclass(frozen=True, slots=True)
class _FileObject:
    """Expose an immutable file value through a scoped, read-only stream.

    Its identity excludes the producing occurrence and storage address.
    The runtime supplies an opener that resolves the payload on access.
    """

    identity: _FileIdentity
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


_ArtifactObject = _FileObject | Mapping[RelPath, _FileObject]
InputValue = Readable | Mapping[RelPath, Readable]


@dataclass(frozen=True, slots=True)
class Artifact:
    """A verified saved output, ready for reading or reuse as a stage input.

    Use artifact(run) for the estimator or artifact(run, name, stage=stage_id)
    for a specific output. A completed run also exposes .output and .outputs.
    Open a single file with .open() or a bundle member with .members[path].open().
    Both retrieve verified bytes on demand.
    """

    _input: benchmark._SavedInput = field(repr=False)
    _run_id: RunId = field(repr=False)
    _value: InputValue = field(repr=False, compare=False)

    @property
    def pointer(self) -> ArtifactPointer:
        """Return the verified selection for serialization and later retrieval."""
        return ArtifactPointer(
            run=self._input.run,
            artifact=self._input.artifact,
            benchmark_result=self._input.benchmark_result,
        )

    @property
    def name(self) -> ArtifactName:
        """Output name declared by the producer."""
        return self._input.artifact.artifact_name

    @property
    def stage_id(self) -> StageId:
        """Stage that produced this output."""
        return self._input.artifact.stage_id

    @property
    def run_id(self) -> RunId:
        """Run ID authenticated by the producer plan."""
        return self._run_id

    @property
    def data_role(self) -> DataRole:
        """Scientific role inherited by downstream stages."""
        return self._input.data_role

    @property
    def members(self) -> Mapping[RelPath, Readable]:
        """Read-only bundle members keyed by their exact relative paths."""
        if not isinstance(self._value, Mapping):
            raise TypeError(f"{self.name!r} is a single file. Use .open()")
        return self._value

    def open(self) -> AbstractContextManager[BinaryIO]:
        """Open the verified single file for the lifetime of a with block."""
        if isinstance(self._value, Mapping):
            raise TypeError(f"{self.name!r} is a bundle. Select a file with .members")
        return self._value.open()

    def read_bytes(self) -> bytes:
        """Read the entire single file."""
        with self.open() as stream:
            return stream.read()

    def read_text(self, encoding: str = "utf-8") -> str:
        """Decode the entire single file."""
        return self.read_bytes().decode(encoding)

    def __repr__(self) -> str:
        """Identify the selection without reading any bytes."""
        return (
            f"Artifact(name={self.name!r}, stage_id={self.stage_id!r}, "
            f"run_id={self.run_id!r})"
        )


@dataclass(frozen=True, slots=True)
class _Reader:
    """Restrict stage and loader access to the managed read operations."""

    _file: _FileObject = field(repr=False)

    def open(self) -> AbstractContextManager[BinaryIO]:
        return self._file.open()

    def read_bytes(self) -> bytes:
        return self._file.read_bytes()

    def read_text(self, encoding: str = "utf-8") -> str:
        return self._file.read_text(encoding)


def _reader(value: Readable) -> Readable:
    """Hide the managed file identity while preserving existing readers."""
    return _Reader(value) if isinstance(value, _FileObject) else value


def readable(value: InputValue) -> InputValue:
    """Expose the same read-only interface for single files and bundle members."""
    if isinstance(value, Mapping):
        return MappingProxyType({k: _reader(x) for k, x in value.items()})
    return _reader(value)


class ReadInputs(Mapping):
    """Preserve lazy access to live outputs, including incomplete stages."""

    def __init__(self, inputs):
        self._values = inputs

    def __getitem__(self, name):
        return readable(self._values[name])

    def __iter__(self):
        return iter(self._values)

    def __len__(self):
        return len(self._values)


_File = TypeVar("_File", bound=_FileIdentity)


def _artifact_value(
    members: Mapping[RelPath | None, _File],
    opener: Callable[[_File], AbstractContextManager[BinaryIO]],
) -> _ArtifactObject:
    """Build a read-only value whose opener resolves its payload on demand."""
    values = {
        name: _FileObject(
            _FileIdentity(sha256=file.sha256, bytes=file.bytes), partial(opener, file)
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
    "Artifact",
    "Readable",
    "InputValue",
    "ArtifactPointer",
    "ResolvedArtifact",
    "ResolvedBundleArtifact",
    "ResolvedSingleFileArtifact",
    "StageArtifactRef",
]
