"""Editable workspace run labels, independent of verified catalog projections."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, TypeAdapter

from ._storage_locks import file_lock
from .ids import RunId
from .repository import resolve_path
from .serialization import replace_synchronized, unique_json_object

Tag = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}$")]
Tags = dict[str, tuple[str, ...]]
TagAction = Literal["create", "add", "remove", "rename", "delete"]
_TAGS = TypeAdapter(dict[Tag, tuple[RunId, ...]])
_TAG = TypeAdapter(Tag)
_RUNS = TypeAdapter(tuple[RunId, ...])


def read_tags(root: Path) -> Tags:
    """Read user labels without creating or modifying workspace files."""
    path = resolve_path(root, ".viper/tags.json", operation="write")
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return {}
    return _TAGS.validate_python(json.loads(raw, object_pairs_hook=unique_json_object))


def matching_ids(root: Path, tags: tuple[Tag, ...]) -> set[RunId] | None:
    """Intersect requested labels; an unknown label matches no runs."""
    if not tags:
        return None
    registry = read_tags(root)
    return set.intersection(*(set(registry.get(tag, ())) for tag in tags))


def edit_tags(
    root: Path,
    action: TagAction,
    name: Tag,
    *,
    run_ids: tuple[RunId, ...] = (),
    new_name: Tag | None = None,
) -> Tags:
    """Atomically edit labels without changing any run, result, or catalog row."""
    name = _TAG.validate_python(name)
    run_ids = _RUNS.validate_python(run_ids)
    if new_name is not None:
        new_name = _TAG.validate_python(new_name)
    if (action == "rename") != (new_name is not None):
        raise ValueError("rename requires a new name; other actions do not accept one")
    if action in {"add", "remove"} and not run_ids:
        raise ValueError(f"{action} requires at least one run ID")
    if action in {"rename", "delete"} and run_ids:
        raise ValueError(f"{action} does not accept run IDs")
    if action == "rename" and new_name == name:
        raise ValueError("new tag name must differ from the existing name")
    lock = resolve_path(root, ".viper/tags.lock", operation="write")
    lock.parent.mkdir(parents=True, exist_ok=True)
    with file_lock(lock):
        registry = read_tags(root)
        if action == "create":
            if name in registry:
                raise ValueError(f"tag already exists: {name}")
            registry[name] = tuple(sorted(set(run_ids)))
        else:
            if name not in registry:
                raise ValueError(f"unknown tag: {name}")
            if action == "add":
                registry[name] = tuple(sorted(set(registry[name]) | set(run_ids)))
            elif action == "remove":
                registry[name] = tuple(sorted(set(registry[name]) - set(run_ids)))
            elif action == "rename" and new_name is not None:
                if new_name in registry:
                    raise ValueError(f"tag already exists: {new_name}")
                registry[new_name] = registry.pop(name)
            elif action == "delete":
                del registry[name]
            else:
                raise ValueError(f"invalid tag action: {action}")
        registry = dict(sorted(registry.items()))
        path = resolve_path(root, ".viper/tags.json", operation="write")
        replace_synchronized(path, _TAGS.dump_json(registry, indent=2) + b"\n")
    return registry
