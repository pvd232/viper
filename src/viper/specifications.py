"""Load typed, project-owned Lean specifications for pairs of Boolean rates."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

_PROJECT_FILES = ("lean-toolchain", "lakefile.toml", "lake-manifest.json")


def _module_path(name: str) -> str:
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)*", name):
        raise ValueError("invalid Lean module")
    return name.replace(".", "/") + ".lean"


@lru_cache(maxsize=32)
def _verify_imports(root: Path, sources: tuple[str, ...], digest: str) -> None:
    """Use Lean's header parser on the pinned files, starting at the entry point."""

    # The digest keys this cache by the bytes of every allowed source and config.
    def lean(*args: str) -> str:
        run = subprocess.run(
            ["lean", *args],
            cwd=root,
            text=True,
            capture_output=True,
            timeout=30,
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


def _fingerprint(
    root: Path, sources: tuple[str, ...], definition: str, inputs: tuple[str, ...] = ()
) -> str:
    root = root.resolve()
    if (root / "lakefile.lean").exists():
        raise ValueError("expected a single lakefile.toml project")
    files = []
    for name in (*_PROJECT_FILES, *sources):
        path = root / name
        if path.resolve() != path:
            raise ValueError("expected project-local Lean sources")
        files.append((name, hashlib.sha256(path.read_bytes()).hexdigest()))
    if json.loads((root / "lake-manifest.json").read_bytes())["packages"]:
        raise ValueError("external Lean dependencies require explicit verification")
    binding = ["viper/lean-specification/1", definition, inputs, files]
    digest = hashlib.sha256(
        json.dumps(binding, separators=(",", ":")).encode()
    ).hexdigest()
    _verify_imports(root, sources, digest)
    return digest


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
    if spec.fingerprint() != spec.sha256:
        raise ValueError("Lean source changed, regenerate the specification")
    return _check(spec)


@lru_cache(maxsize=32)
def _check(spec: BooleanRates) -> _Contract:
    def run(*args: str) -> str:
        try:
            return subprocess.run(
                ["lake", *args],
                cwd=spec.root,
                timeout=90,
                capture_output=True,
                text=True,
                check=True,
            ).stdout
        except subprocess.CalledProcessError as exc:
            raise ValueError((exc.stdout + exc.stderr)[-1600:]) from exc

    run("build", spec.module)
    raw = json.loads(run("env", "lean", "--run", spec.exporter))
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
