"""Confine framework local-storage access during an MCP request."""

import os
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

LOCAL_SCOPE_ENV = "_VIPER_LOCAL_SCOPE"
_SCOPE: ContextVar[Path | None] = ContextVar("viper_local_scope", default=None)


def local_scope_root() -> Path | None:
    """Return the active workspace scope or its inherited worker scope."""
    root = _SCOPE.get()
    inherited = os.environ.get(LOCAL_SCOPE_ENV)
    return root if root is not None else Path(inherited) if inherited else None


@contextmanager
def scoped_local_resolution(root: Path) -> Generator[None]:
    """Keep the same local workspace throughout a framework operation."""
    previous = local_scope_root()
    if previous is not None and previous != root:
        raise ValueError("local resolution scope differs from the workspace")
    token = _SCOPE.set(root)
    try:
        yield
    finally:
        _SCOPE.reset(token)
