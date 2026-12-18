"""Load typed, project-owned Boolean and rational Lean specifications."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from . import _lean_replay
from ._file_identity import FileObservation, file_observation
from ._storage_locks import file_lock

_PROJECT_FILES = ("lean-toolchain", "lakefile.toml", "lake-manifest.json")
_Sources = tuple[tuple[str, str], ...]


def _module_path(name: str) -> str:
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)*", name):
        raise ValueError("invalid Lean module")
    return name.replace(".", "/") + ".lean"


def _source_hashes(root: Path, sources: tuple[str, ...]) -> _Sources:
    if (root / "lakefile.lean").exists():
        raise ValueError("expected a single lakefile.toml project")
    files = []
    for name in (*_PROJECT_FILES, *sources):
        path = root / name
        if path.resolve() != path:
            raise ValueError("expected project-local Lean sources")
        raw = path.read_bytes()
        if name == "lake-manifest.json" and json.loads(raw)["packages"]:
            raise ValueError("external Lean dependencies require explicit verification")
        files.append((name, hashlib.sha256(raw).hexdigest()))
    return tuple(files)


@lru_cache(maxsize=32)
def _verify_imports(root: Path, sources: tuple[str, ...], files: _Sources) -> None:
    """Use Lean's header parser on the pinned files, starting at the entry point."""

    def lean(*args: str) -> str:
        run = subprocess.run(
            ["lean", *args],
            cwd=root,
            text=True,
            capture_output=True,
            env={**os.environ, "LEAN_SRC_PATH": str(root)},
        )
        if run.returncode:
            raise ValueError(f"cannot resolve Lean imports: {run.stderr[:400]}")
        return run.stdout.strip()

    library = (Path(lean("--print-prefix")) / "src/lean").resolve()
    allowed = {root / name for name in sources}
    pending = [root / sources[0]]
    visited: set[Path] = set()
    while pending:
        path = pending.pop()
        if path in visited:
            continue
        if path not in allowed:
            raise ValueError(f"undeclared Lean import: {path.name}")
        visited.add(path)
        for line in lean("--src-deps", str(path)).splitlines():
            dep = Path(line).resolve()
            if not dep.is_relative_to(library):
                pending.append(dep)
    if visited != allowed:
        raise ValueError("declared Lean imports differ from the reachable sources")
    if _source_hashes(root, sources) != files:
        raise ValueError("Lean source changed during import verification")


def _fingerprint(
    root: Path, sources: tuple[str, ...], definition: str, inputs: tuple[str, ...] = ()
) -> str:
    root = root.resolve()
    files = _source_hashes(root, sources)
    # Declarations in the same files share one verified import graph.
    _verify_imports(root, sources, files)
    binding = ["viper/lean-specification/1", definition, inputs, files]
    digest = hashlib.sha256(
        json.dumps(binding, separators=(",", ":")).encode()
    ).hexdigest()
    return digest


@dataclass(frozen=True)
class LeanDefinition:
    """Declare a pinned integer-valued Lean definition and its proof obligations.

    The root contains Challenge.lean and Solution.lean. Only VIPER's managed
    stage evaluator can execute this binding. Use an ellipsis for direct Lean
    evaluation or a Python body to compare results on unsupported calls.
    """

    root: Path
    definition: str
    theorems: tuple[str, ...]
    sha256: str

    def snapshot(self) -> tuple[bytes, bytes]:
        """Capture a bounded pair of regular files without invoking Lean."""
        if (
            type(self.theorems) is not tuple
            or not 1 <= len(self.theorems) <= 32
            or len(set(self.theorems)) != len(self.theorems)
            or self.definition in self.theorems
        ):
            raise ValueError("expected distinct named Lean obligations")
        for name in (self.definition, *self.theorems):
            if len(name) > 200 or not re.fullmatch(
                r"[a-zA-Z][a-zA-Z0-9_]*(?:\.[a-zA-Z][a-zA-Z0-9_]*)+", name
            ):
                raise ValueError("expected a qualified Lean name")

        def read(name: str) -> bytes:
            path = self.root.resolve() / name
            if path.is_symlink() or not path.is_file():
                raise ValueError("expected regular Lean source files")
            with path.open("rb") as stream:
                data = stream.read(1048577)
            if not 0 < len(data) <= 1048576:
                raise ValueError("invalid Lean source size")
            return data

        return read("Challenge.lean"), read("Solution.lean")

    def fingerprint(self) -> str:
        """Compute a review pin over both sources and the selected declarations."""
        return self.digest(self.snapshot())

    def digest(self, sources: tuple[bytes, bytes]) -> str:
        """Keep the original source pin stable. The plan binds the argument types."""
        material = [
            "viper/lean-nat/1",
            self.definition,
            self.theorems,
            *(hashlib.sha256(s).hexdigest() for s in sources),
        ]
        return hashlib.sha256(json.dumps(material).encode()).hexdigest()


@dataclass(frozen=True)
class BooleanRates:
    """A generated reference to a project's kernel-checked rate definition."""

    root: Path
    module: str
    exporter: str
    definition: str
    sha256: str

    def fingerprint(self) -> str:
        """Pin both the mathematical source and the reviewed export adapter."""
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*\.lean", self.exporter):
            raise ValueError("expected a project-local Lean exporter")
        return _fingerprint(
            self.root, (self.exporter, _module_path(self.module)), self.definition
        )


@dataclass(frozen=True)
class _Contract:
    inputs: tuple[str, str]
    fields: tuple[str, str]
    tables: tuple[tuple[bool, ...], tuple[bool, ...]]
    theorem: str


def checked_contract(spec: BooleanRates) -> _Contract:
    """Recheck source identity at every use, including cache hits."""
    verify_projects(spec)
    return _check(spec)


@lru_cache(maxsize=32)
def _check(spec: BooleanRates) -> _Contract:
    export = subprocess.run(
        ["lake", "env", "lean", "--run", spec.exporter],
        cwd=spec.root,
        capture_output=True,
        text=True,
    )
    if export.returncode:
        raise ValueError((export.stdout + export.stderr)[-1600:])
    raw = json.loads(export.stdout)
    if spec.fingerprint() != spec.sha256 or raw["definition"] != spec.definition:
        raise ValueError("changed Lean definition")
    for names in (raw["inputs"], raw["fields"]):
        if (
            len(names) != 2
            or len(set(names)) != 2
            or not all(type(name) is str and name.isidentifier() for name in names)
        ):
            raise ValueError("expected two distinct names")
    tables = tuple(
        tuple(table[k] for k in ("ff", "ft", "tf", "tt")) for table in raw["tables"]
    )
    if len(tables) != 2 or any(type(b) is not bool for row in tables for b in row):
        raise ValueError("expected two Boolean predicates")
    return _Contract(
        tuple(raw["inputs"]),
        tuple(raw["fields"]),
        (tables[0], tables[1]),
        raw["theorem"],
    )


@dataclass(frozen=True)
class RationalSpec:
    """A Lean function from named rational arguments to an optional rational."""

    root: Path
    module: str
    definition: str
    inputs: tuple[str, ...]
    sha256: str
    imports: tuple[str, ...] = ()

    def fingerprint(self) -> str:
        """Pin the project's source dependencies along with its Lean version."""
        sources = tuple(_module_path(m) for m in (self.module, *self.imports))
        return _fingerprint(self.root, sources, self.definition, self.inputs)


@lru_cache(maxsize=16)
def _verified(root: Path) -> dict[str, tuple[FileObservation, ...]]:
    """One cache per Lake build directory, accessed under its build lock."""
    return {}


def _observations(root: Path, modules: tuple[str, ...]) -> tuple[FileObservation, ...]:
    base = root / ".lake/build/lib/lean"
    try:
        return tuple(
            file_observation((base / _module_path(module)).with_suffix(".olean").stat())
            for module in modules
        )
    except FileNotFoundError:
        return ()


def verify_projects(*specs: BooleanRates | RationalSpec) -> None:
    """Replay all new declarations of each project in one Lean invocation."""
    projects: dict[Path, dict[BooleanRates | RationalSpec, tuple[str, ...]]] = {}
    for spec in specs:
        deps = spec.imports if isinstance(spec, RationalSpec) else ()
        projects.setdefault(spec.root.resolve(), {})[spec] = (*deps, spec.module)

    for root, entries in projects.items():
        lake = root / ".lake"
        lake.mkdir(exist_ok=True)
        with file_lock(lake / "viper-build.lock"):
            cache = _verified(root)
            pending = {}
            for spec, modules in entries.items():
                if spec.fingerprint() != spec.sha256:
                    raise ValueError(
                        "Lean source changed, regenerate the specification"
                    )
                if cache.get(spec.sha256) != _observations(root, modules):
                    pending[spec] = modules
            if not pending:
                continue
            targets = dict.fromkeys(m for modules in pending.values() for m in modules)
            _lean_replay.verify(root, list(targets))
            checked = {}
            for spec, modules in entries.items():
                observed = _observations(root, modules)
                if not observed or spec.fingerprint() != spec.sha256:
                    raise ValueError("Lean project changed during verification")
                if spec not in pending and observed != cache[spec.sha256]:
                    raise ValueError("cached Lean module changed during verification")
                checked[spec.sha256] = observed
            cache.update(checked)
