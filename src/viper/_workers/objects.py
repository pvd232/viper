"""Expose already verified local payloads as read-only scientific values."""

from collections.abc import Iterator, Mapping
from functools import partial
from pathlib import Path
from types import MappingProxyType

from ..artifacts import ArtifactObject, FileObject, open_file
from ..references import FileIdentity
from ..reuse import ReuseFileIdentity, input_identity


def local_object(path: Path, files: tuple[ReuseFileIdentity, ...]) -> ArtifactObject:
    """Bind verified files to internal local access without exposing their paths."""
    if len(files) == 1 and files[0].relative_path is None:
        file = files[0]
        return FileObject(
            FileIdentity(sha256=file.sha256, bytes=file.bytes), partial(open_file, path)
        )
    members = {}
    for file in files:
        if file.relative_path is None:
            raise ValueError("bundle identity requires named members")
        members[file.relative_path] = FileObject(
            FileIdentity(sha256=file.sha256, bytes=file.bytes),
            partial(open_file, path / file.relative_path),
        )
    return MappingProxyType(members)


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
