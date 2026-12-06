"""Freeze the workspace modules reached by one stage callable."""

from __future__ import annotations

import hashlib
import inspect
import sys
from collections import deque
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

from .stages import StageDependencyRef


def _source_file(value: object) -> Path | None:
    if not (
        inspect.ismodule(value)
        or inspect.isclass(value)
        or inspect.ismethod(value)
        or inspect.isfunction(value)
    ):
        return None
    try:
        source = inspect.getsourcefile(value)
    except TypeError:
        return None
    return None if source is None or source.startswith("<") else Path(source).resolve()


def workspace_dependency_refs(
    root: Path,
    implementation: Callable[..., Any],
    *,
    exclude: tuple[Path, ...] = (),
) -> tuple[StageDependencyRef, ...]:
    """Identify workspace source files referenced by a callable's global closure."""
    repository = root.resolve()
    environment = Path(sys.prefix).resolve()
    if environment == repository:
        environment = repository / ".venv"
    library = Path(__file__).resolve().parent
    excluded = {path.resolve() for path in exclude}
    pending: deque[object] = deque([implementation])
    visited_objects: set[int] = set()
    files: dict[Path, StageDependencyRef] = {}

    while pending:
        value = pending.popleft()
        identity = id(value)
        if identity in visited_objects:
            continue
        visited_objects.add(identity)
        path = _source_file(value)
        if (
            path is None
            or not path.is_relative_to(repository)
            or path.is_relative_to(environment)
            or path.is_relative_to(library)
        ):
            continue
        if path not in excluded and path not in files:
            raw = path.read_bytes()
            files[path] = StageDependencyRef(
                path=path.relative_to(repository).as_posix(),
                sha256=hashlib.sha256(raw).hexdigest(),
                bytes=len(raw),
            )
        if inspect.isfunction(value):
            try:
                closure = inspect.getclosurevars(value)
            except TypeError:
                continue
            pending.extend(closure.globals.values())
            pending.extend(closure.nonlocals.values())
        elif isinstance(value, ModuleType):
            pending.extend(vars(value).values())
        elif inspect.isclass(value):
            pending.extend(value.__bases__)
            pending.extend(
                item.__func__ if isinstance(item, (classmethod, staticmethod)) else item
                for item in vars(value).values()
            )

    return tuple(files[path] for path in sorted(files))
