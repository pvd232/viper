"""Resolve trusted runtime binaries within the installed distribution."""

from pathlib import Path

_PACKAGE = Path(__file__).resolve().parent
_ROOT = _PACKAGE.parents[1]


def packaged(name: str) -> Path | None:
    """Only source checkouts may use Lake and developer build directories."""
    if _PACKAGE.parent.name == "src" and (_ROOT / "lean/lean-toolchain").is_file():
        return None
    return _PACKAGE / "_native" / name


def checker(name: str) -> Path:
    """Never search PATH or a project's working directory for a verifier."""
    return packaged(name) or _ROOT / "lean/.lake/build/bin" / name
