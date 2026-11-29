"""Expose already verified local payloads as read-only scientific values."""

from collections.abc import Callable, Iterator, Mapping
from contextlib import AbstractContextManager
from pathlib import Path
from typing import BinaryIO

from ..artifacts import ArtifactObject, artifact_value, open_file
from ..references import ResolvedFileRef
from ..reuse import ReuseFileIdentity, input_identity


def local_object(path: Path, files: tuple[ReuseFileIdentity, ...]) -> ArtifactObject:
    """Bind verified local files to read-only values with private openers."""
    return artifact_value(
        {file.relative_path: file for file in files},
        lambda file: open_file(
            path if file.relative_path is None else path / file.relative_path
        ),
    )


def reference_object(
    files: tuple[ReuseFileIdentity, ...],
    references: tuple[ResolvedFileRef, ...],
    opener: Callable[[ResolvedFileRef], AbstractContextManager[BinaryIO]],
) -> ArtifactObject:
    """Bind exact references and defer payload resolution until opening."""
    members = {}
    for file, reference in zip(files, references, strict=True):
        if (file.sha256, file.bytes) != (reference.sha256, reference.bytes):
            raise ValueError("input reference differs from its bound identity")
        if file.relative_path is not None and not reference.stored_at.path.endswith(
            f"/{file.relative_path}"
        ):
            raise ValueError("input reference differs from its bound member")
        members[file.relative_path] = reference
    if len(members) != len(files):
        raise ValueError("input reference has duplicate members")
    return artifact_value(members, opener)


class LiveOutputObjects(Mapping[str, ArtifactObject]):
    """Expose a read-only view of the current bytes of live stage output sinks."""

    def __init__(self, paths: Mapping[str, Path]) -> None:
        """Keep physical output paths private until a metric selects one."""
        self._paths = dict(paths)

    def __getitem__(self, name: str) -> ArtifactObject:
        """Identify the output's current value only when a metric needs it."""
        path = self._paths[name]
        return local_object(path, input_identity(name, "training", path).files)

    def __iter__(self) -> Iterator[str]:
        """Enumerate declared output names."""
        return iter(self._paths)

    def __len__(self) -> int:
        """Count the declared output names."""
        return len(self._paths)
