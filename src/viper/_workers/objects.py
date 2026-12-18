"""Expose already verified local payloads as read-only scientific values."""

from collections.abc import Callable, Iterator, Mapping
from contextlib import AbstractContextManager
from pathlib import Path
from typing import BinaryIO

from ..artifact_values import ObservedPath, _artifact_value, _ArtifactObject, open_file
from ..references import ResolvedFileRef
from ..reuse import ReuseFileIdentity, input_identity
from ..roles import DataRole


def local_object(
    path: Path,
    files: tuple[ReuseFileIdentity, ...],
    *,
    live: bool = False,
) -> _ArtifactObject:
    """Bind local values; recheck mutable output bytes on each live access."""

    def opener(file: ReuseFileIdentity) -> AbstractContextManager[BinaryIO]:
        """Open a member, checking its live identity on the opened descriptor."""
        member = path if file.relative_path is None else path / file.relative_path
        if not live:
            return open_file(member)
        for part in (member, *member.parents):
            if part.is_symlink():
                raise ValueError("live output path contains a symbolic link")
            if part == path:
                break
        return open_file(member, expected=file)

    return _artifact_value({file.relative_path: file for file in files}, opener)


def reference_object(
    files: tuple[ReuseFileIdentity, ...],
    references: tuple[tuple[ResolvedFileRef, ObservedPath | None], ...],
    opener: Callable[[ResolvedFileRef], AbstractContextManager[BinaryIO]],
) -> _ArtifactObject:
    """Bind exact references and defer payload resolution until opening."""
    members = {}
    for file, (reference, _) in zip(files, references, strict=True):
        if (file.sha256, file.bytes) != (reference.sha256, reference.bytes):
            raise ValueError("input reference differs from its bound identity")
        if file.relative_path is not None and not reference.stored_at.path.endswith(
            f"/{file.relative_path}"
        ):
            raise ValueError("input reference differs from its bound member")
        members[file.relative_path] = reference
    if len(members) != len(files):
        raise ValueError("input reference has duplicate members")
    observed = dict(references)

    def open_member(reference: ResolvedFileRef) -> AbstractContextManager[BinaryIO]:
        selected = observed.get(reference)
        if selected is None:
            return opener(reference)
        path, observation = selected
        return open_file(path, expected=reference, observation=observation)

    return _artifact_value(members, open_member)


class LiveOutputObjects(Mapping[str, _ArtifactObject]):
    """Select current output bytes and check selected members again on open."""

    def __init__(self, paths: Mapping[str, Path]) -> None:
        """Keep physical output paths private until a metric selects one."""
        self._paths = dict(paths)

    def __getitem__(self, name: str) -> _ArtifactObject:
        """Identify the output's current value only when a metric needs it."""
        path = self._paths[name]
        return local_object(
            path, input_identity(name, DataRole.TRAIN, path).files, live=True
        )

    def __iter__(self) -> Iterator[str]:
        """Enumerate declared output names."""
        return iter(self._paths)

    def __len__(self) -> int:
        """Count the declared output names."""
        return len(self._paths)
