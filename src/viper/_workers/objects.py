"""Expose already verified local payloads as read-only scientific values."""

from collections.abc import Callable, Iterator, Mapping
from contextlib import AbstractContextManager
from functools import partial
from pathlib import Path
from types import MappingProxyType
from typing import BinaryIO

from ..artifacts import ArtifactObject, FileObject, open_file
from ..references import FileIdentity, ResolvedFileRef
from ..reuse import ReuseFileIdentity, input_identity


def _object_members(
    files: tuple[ReuseFileIdentity, ...],
    openers: tuple[Callable[[], AbstractContextManager[BinaryIO]], ...],
) -> ArtifactObject:
    """Expose one unnamed file or the exact immutable bundle members."""
    values = {
        file.relative_path: FileObject(
            FileIdentity(sha256=file.sha256, bytes=file.bytes), opener
        )
        for file, opener in zip(files, openers, strict=True)
    }
    if None in values:
        if len(values) != 1 or len(files) != 1:
            raise ValueError("bundle identity requires named members")
        return values[None]
    return MappingProxyType(
        {name: value for name, value in values.items() if name is not None}
    )


def local_object(path: Path, files: tuple[ReuseFileIdentity, ...]) -> ArtifactObject:
    """Bind verified local files without exposing their paths."""
    return _object_members(
        files,
        tuple(
            partial(
                open_file,
                path if file.relative_path is None else path / file.relative_path,
            )
            for file in files
        ),
    )


def reference_object(
    files: tuple[ReuseFileIdentity, ...],
    references: tuple[ResolvedFileRef, ...],
    opener: Callable[[ResolvedFileRef], AbstractContextManager[BinaryIO]],
) -> ArtifactObject:
    """Bind exact references without resolving any payload until open."""
    for file, reference in zip(files, references, strict=True):
        if (file.sha256, file.bytes) != (reference.sha256, reference.bytes):
            raise ValueError("input reference differs from its bound identity")
        if file.relative_path is not None and not reference.stored_at.path.endswith(
            f"/{file.relative_path}"
        ):
            raise ValueError("input reference differs from its bound member")
    return _object_members(files, tuple(partial(opener, ref) for ref in references))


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
