"""Load workspace Python files without leaking their import state."""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Generator, Mapping, Sequence
from contextlib import contextmanager
from importlib.machinery import ModuleSpec, PathFinder, SourceFileLoader
from pathlib import Path
from threading import RLock
from types import CodeType, MappingProxyType, ModuleType

from ._deferred import artifact_loaders
from .references import CallableRef, mismatch

_IMPORT_LOCK = RLock()


def verify_artifact_loader_bytes(reference: CallableRef, raw: bytes) -> None:
    """Compare loader bytes with their frozen byte count and SHA-256."""
    if difference := mismatch(raw, reference.bytes, reference.sha256):
        raise artifact_loaders.ArtifactLoaderError(
            f"artifact.loader: loader {difference[0]} differs"
        )


def execute_source(module: ModuleType, raw: bytes) -> None:
    """Run the supplied Python source, bypassing timestamp-based bytecode caches."""
    code = compile(raw, module.__file__ or module.__name__, "exec", dont_inherit=True)
    exec(code, vars(module))


class _SourceLoader(SourceFileLoader):
    """Bypass cached bytecode for imports from the isolated workspace."""

    def get_code(self, fullname: str) -> CodeType:
        path = self.get_filename(fullname)
        return self.source_to_code(self.get_data(path), path)


class _WorkspaceImports:
    """Use fresh Python source for local dependencies during stage import."""

    def __init__(self, roots: tuple[Path, ...], prefixes: set[str]) -> None:
        self.roots = roots
        self.prefixes = prefixes

    def find_spec(
        self,
        fullname: str,
        path: Sequence[str] | None = None,
        target: ModuleType | None = None,
    ) -> ModuleSpec | None:
        """Keep the normal path resolution and replace only local source loaders."""
        if fullname.partition(".")[0] not in self.prefixes:
            return None
        spec = PathFinder.find_spec(fullname, path, target)
        if (
            spec is not None
            and isinstance(spec.loader, SourceFileLoader)
            and spec.origin
            and any(Path(spec.origin).resolve().is_relative_to(r) for r in self.roots)
        ):
            spec.loader = _SourceLoader(fullname, spec.origin)
            return spec
        return None


@contextmanager
def load_module(
    path: Path, *, root: Path | None = None
) -> Generator[tuple[ModuleType, Mapping[str, ModuleType]]]:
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
            finder = _WorkspaceImports(roots, prefixes)
            sys.meta_path.insert(0, finder)
            try:
                execute_source(module, path.read_bytes())
            finally:
                sys.meta_path.remove(finder)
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
