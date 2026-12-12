"""Serialize VIPER records and parse YAML and JSON with unique field names."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, BinaryIO

import yaml
from pydantic import BaseModel, TypeAdapter
from yaml.nodes import MappingNode
from yaml.resolver import BaseResolver

from .stages import (
    StageApplicationUnion,
    StageResultUnion,
)


class UniqueKeySafeLoader(yaml.SafeLoader):
    """Safe YAML loader that rejects duplicate mapping keys."""


def _construct_unique_mapping(
    loader: yaml.SafeLoader | yaml.CSafeLoader,
    node: MappingNode,
    deep: bool = False,
) -> dict[Any, Any]:
    loader.flatten_mapping(node)
    mapping: dict[Any, Any] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        try:
            hash(key)
        except TypeError as exc:
            raise ValueError("YAML mapping keys must be scalar values") from exc
        if key in mapping:
            raise ValueError(f"duplicate YAML key: {key!r}")
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


UniqueKeySafeLoader.add_constructor(
    BaseResolver.DEFAULT_MAPPING_TAG,
    _construct_unique_mapping,
)

_YAML_LOADER: type[yaml.SafeLoader] | type[yaml.CSafeLoader] = UniqueKeySafeLoader
if yaml.__with_libyaml__:

    class _UniqueKeyCSafeLoader(yaml.CSafeLoader):
        """Parse safe YAML with LibYAML while retaining duplicate-key rejection."""

    _UniqueKeyCSafeLoader.add_constructor(
        BaseResolver.DEFAULT_MAPPING_TAG,
        _construct_unique_mapping,
    )
    _YAML_LOADER = _UniqueKeyCSafeLoader

_APPLICATION_ADAPTER = TypeAdapter(StageApplicationUnion)
_RESULT_ADAPTER = TypeAdapter(StageResultUnion)


def load_stage_document(value: object) -> StageApplicationUnion:
    """Validate one current stage application mapping."""
    return _APPLICATION_ADAPTER.validate_python(value)


def synchronize_directory(path: Path) -> None:
    """Synchronize a directory's saved entries."""
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def ensure_directory_synchronized(path: Path) -> None:
    """Create a directory and synchronize its entries through the parent chain."""
    path.mkdir(parents=True, exist_ok=True)
    directory = path.resolve()
    while True:
        synchronize_directory(directory)
        if directory.parent == directory:
            return
        directory = directory.parent


@contextmanager
def synchronized_writer(
    path: Path, *, replace_existing: bool = False
) -> Iterator[BinaryIO]:
    """Publish a synchronized stream after its writer completes successfully."""
    if not path.parent.is_dir():
        ensure_directory_synchronized(path.parent)
    descriptor, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            yield stream
            stream.flush()
            os.fsync(stream.fileno())
        if replace_existing:
            os.replace(temporary, path)
        else:
            try:
                os.link(temporary, path)
            except FileExistsError:
                with path.open("rb") as current, temporary.open("rb") as written:
                    while True:
                        chunk = written.read(1024 * 1024)
                        if current.read(len(chunk) or 1) != chunk:
                            raise FileExistsError(
                                f"refusing to replace different bytes at {path}"
                            ) from None
                        if not chunk:
                            break
                    os.fsync(current.fileno())
    finally:
        temporary.unlink(missing_ok=True)
    synchronize_directory(path.parent)


def write_synchronized(
    path: Path, raw: bytes, *, replace_existing: bool = False
) -> None:
    """Save and synchronize bytes, refusing different existing bytes by default."""
    with synchronized_writer(path, replace_existing=replace_existing) as stream:
        stream.write(raw)


def replace_synchronized(path: Path, raw: bytes) -> None:
    """Atomically replace a file and synchronize its bytes and directory entry."""
    write_synchronized(path, raw, replace_existing=True)


def serialize_document(document: BaseModel) -> bytes:
    """Serialize one validated protocol document as deterministic YAML bytes."""
    value = document.model_dump(mode="json")
    rendered = yaml.safe_dump(
        value,
        allow_unicode=True,
        sort_keys=False,
    )
    assert isinstance(rendered, str)
    return rendered.encode("utf-8")


def document_digest(document: BaseModel) -> str:
    """Hash one model through a key-order-independent canonical JSON mapping."""
    return _mapping_digest(document.model_dump(mode="json"))


def semantic_document_digest(document: BaseModel) -> str:
    """Hash present semantic fields while ignoring absent optional extensions."""
    return _mapping_digest(document.model_dump(mode="json", exclude_none=True))


def _mapping_digest(value: dict[str, Any]) -> str:
    """Render a canonical JSON mapping and hash its UTF-8 bytes."""
    raw = json.dumps(
        value,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def unique_json_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Construct one JSON object while rejecting duplicate field names."""
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key!r}")
        result[key] = value
    return result


def parse_yaml_bytes(raw: bytes) -> Any:
    """Parse YAML bytes while rejecting duplicate mapping keys."""
    if not isinstance(raw, bytes):
        raise TypeError("YAML content must be bytes")
    return yaml.load(raw, Loader=_YAML_LOADER)


def _load_yaml(path: Path) -> Any:
    """Read and parse one YAML file."""
    return parse_yaml_bytes(path.read_bytes())


def load_stage_spec(path: str | Path) -> StageApplicationUnion:
    """Load and validate a VIPER stage spec."""
    return load_stage_document(_load_yaml(Path(path)))


def load_stage_result_document(value: object) -> StageResultUnion:
    """Validate one stage result mapping at the schema boundary."""
    return _RESULT_ADAPTER.validate_python(value)


def load_resolved_stage(path: str | Path) -> StageResultUnion:
    """Validate the stage result record independently of its application."""
    return load_stage_result_document(_load_yaml(Path(path)))
