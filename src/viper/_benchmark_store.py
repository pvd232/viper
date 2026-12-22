"""Store immutable benchmark objects and serialize updates of named heads."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import tomllib
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from ._storage_locks import file_lock
from .repository import resolve_path


def encode(value: object) -> bytes:
    """Use a single byte representation for both writing and checking records."""
    return (
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n"
    ).encode()


def digest(data: bytes) -> str:
    """Identify an immutable record by the precise bytes that are stored."""
    return hashlib.sha256(data).hexdigest()


def valid_key(key: str) -> str:
    """Reject untrusted record addresses before forming paths."""
    if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{64}", key):
        raise ValueError("invalid benchmark digest")
    return key


def component(value: str) -> str:
    """Limit each persistent name to one unambiguous path component."""
    if not isinstance(value, str) or not re.fullmatch(
        r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,126}", value
    ):
        raise ValueError("invalid benchmark name or path component")
    return value


@dataclass(frozen=True)
class Settings:
    """Keep publication layout independent from the original run and spec layout."""

    directory: str = "benchmarks"
    results: str = "results"
    current: str = "current.json"
    name: str = "current"

    @classmethod
    def read(cls, root: Path) -> Settings:
        """Read only supported overrides and reject overlapping storage areas."""
        raw = tomllib.loads((root / "viper.toml").read_text(encoding="utf-8")).get(
            "benchmarks", {}
        )
        if not isinstance(raw, dict) or raw.keys() - {
            "directory",
            "results",
            "current",
            "name",
        }:
            raise ValueError("unsupported [benchmarks] setting")
        cfg = cls(**raw)
        if not isinstance(cfg.directory, str):
            raise TypeError("benchmark directory must be a relative path")
        for part in cfg.directory.split("/"):
            component(part)
        component(cfg.name)
        names = [
            component(cfg.results),
            component(cfg.current),
            "specifications",
            "history",
            "selections",
        ]
        if len({x.casefold() for x in names}) != len(names):
            raise ValueError("overlapping benchmark paths")
        return cfg


def _sync(directory: Path) -> None:
    """Persist changes to the directory's entries before publishing a reference."""
    fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _create_parents(path: Path) -> None:
    """Create missing directories and persist each parent entry."""
    missing = []
    target = path.parent
    while not target.exists():
        missing.append(target)
        target = target.parent
    for directory in reversed(missing):
        directory.mkdir(exist_ok=True)
        _sync(directory.parent)


def write(path: Path, raw: bytes, *, replace: bool = False) -> None:
    """Commit a complete object without clobbering a conflicting publication."""
    _create_parents(path)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            temp.unlink(missing_ok=True)
            raise
    try:
        if replace:
            os.replace(temp, path)
        else:
            try:
                os.link(temp, path)
            except FileExistsError:
                if path.is_symlink() or path.read_bytes() != raw:
                    raise ValueError(
                        f"conflicting immutable object at {path}"
                    ) from None
        _sync(path.parent)
    finally:
        temp.unlink(missing_ok=True)


class Store:
    """Resolve every file through VIPER's workspace boundary before access."""

    def __init__(self, root: Path) -> None:
        """Bind this operation to one workspace configuration."""
        self.root = root
        self.cfg = Settings.read(root)

    def path(self, *parts: str) -> Path:
        """Use write resolution for optional files so symlinks still fail."""
        return resolve_path(
            self.root, "/".join((self.cfg.directory, *parts)), operation="write"
        )

    def result(self, key: str) -> Path:
        """Locate a publication independently of the selected head."""
        return self.path(self.cfg.results, valid_key(key) + ".json")

    def spec(self, key: str) -> Path:
        """Locate the exact verified evaluation rules."""
        return self.path("specifications", valid_key(key) + ".yaml")

    def head(self, name: str) -> Path:
        """Keep the default pointer at its configured filename."""
        if component(name) == self.cfg.name:
            return self.path(self.cfg.current)
        return self.path("selections", name + ".json")

    def event(self, key: str) -> Path:
        """Follow a previous event by content identity, never by a supplied path."""
        return self.path("history", valid_key(key) + ".json")

    @contextmanager
    def locked(self) -> Iterator[None]:
        """Serialize conditional updates by cooperating local writers."""
        path = self.path(".promotion.lock")
        _create_parents(path)
        with file_lock(path):
            yield
