"""Load workspace Python files without leaking their import state."""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from threading import RLock
from types import MappingProxyType, ModuleType

from .references import CallableRef, mismatch

_IMPORT_LOCK = RLock()


def verify_artifact_loader_bytes(reference: CallableRef, raw: bytes) -> None:
    """Compare loader bytes with their frozen byte count and SHA-256."""
    if difference := mismatch(raw, reference.bytes, reference.sha256):
        from .artifact_loaders import ArtifactLoaderError  # noqa: PLC0415

        raise ArtifactLoaderError(f"artifact.loader: loader {difference[0]} differs")


@contextmanager
def load_module(
    path: Path, *, root: Path | None = None
) -> Iterator[tuple[ModuleType, Mapping[str, ModuleType]]]:
    """Temporarily load one file and retain its isolated workspace dependencies."""
    with _IMPORT_LOCK:
        roots = () if root is None else (root.resolve(),)
        if roots and (roots[0] / "src").is_dir():
            roots = (roots[0] / "src", *roots)
        prefixes = {
            child.stem
            for directory in roots
            for child in directory.iterdir()
            if child.is_dir() or child.suffix == ".py"
        }
        # Workspace examples may run inside VIPER's own source tree.
        prefixes.discard(__name__.partition(".")[0])
        name = f"_viper_source_{path.stem}_{abs(hash(path.resolve()))}"
        saved = {
            key: module
            for key, module in tuple(sys.modules.items())
            if key == name or key.partition(".")[0] in prefixes
        }
        for key in saved:
            sys.modules.pop(key)
        inserted = tuple(str(directory) for directory in roots)
        sys.path[:0] = inserted
        try:
            spec = importlib.util.spec_from_file_location(name, path)
            if spec is None or spec.loader is None:
                raise ImportError("workspace module could not be loaded")
            module = importlib.util.module_from_spec(spec)
            sys.modules[name] = module
            spec.loader.exec_module(module)
            dependencies = MappingProxyType(
                {
                    key: module
                    for key, module in tuple(sys.modules.items())
                    if key.partition(".")[0] in prefixes
                }
            )
            yield module, dependencies
        finally:
            for key in tuple(sys.modules):
                if key == name or key.partition(".")[0] in prefixes:
                    sys.modules.pop(key)
            sys.modules.update(saved)
            for directory in inserted:
                sys.path.remove(directory)
