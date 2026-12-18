"""Prevent Viper from deleting files while workflows still need them."""

from __future__ import annotations

import fcntl
import os
from collections.abc import Generator
from contextlib import AbstractContextManager, ExitStack, contextmanager
from pathlib import Path
from threading import Lock
from types import TracebackType
from typing import Self

from ._schema import RelPath, validate_repo_rel_path
from .references import _FileIdentity
from .repository import resolve_path


@contextmanager
def file_lock(
    path: Path, *, shared: bool = False, blocking: bool = True
) -> Generator[bool, None, None]:
    """Hold a file lock, reporting an immediate conflict when nonblocking."""
    descriptor = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    flags = fcntl.LOCK_SH if shared else fcntl.LOCK_EX
    if not blocking:
        flags |= fcntl.LOCK_NB
    try:
        try:
            fcntl.flock(descriptor, flags)
        except BlockingIOError:
            if blocking:
                raise
            yield False
        else:
            yield True
    finally:
        os.close(descriptor)


class PayloadLocks:
    """Share read locks between workflows and give cleanup exclusive access."""

    def __init__(self, repository_root: Path, store: RelPath = ".viper/store") -> None:
        """Keep lock files separate from the files cleanup may delete."""
        self.repository_root = repository_root.resolve(strict=True)
        self.store = validate_repo_rel_path(store)

    def _path(self, identity: _FileIdentity) -> Path:
        """Resolve the lock file for this file hash."""
        path = resolve_path(
            self.repository_root,
            f"{self.store}/.locks/{identity.sha256[:2]}/{identity.sha256}.lock",
            operation="write",
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def reader(self, identity: _FileIdentity) -> AbstractContextManager[bool]:
        """Keep a read lock until the caller exits this block."""
        return file_lock(self._path(identity), shared=True)

    def exclusive(self, identity: _FileIdentity) -> AbstractContextManager[bool]:
        """Try an exclusive lock immediately and report whether it succeeded."""
        return file_lock(self._path(identity), blocking=False)


class WorkflowReaders:
    """Keep files protected until all work in the workflow has finished.

    Share the reader scope across managed stages. Close it after all managed
    work ends.
    """

    def __init__(self, locks: PayloadLocks) -> None:
        """Use the same file locks as cleanup."""
        self._locks = locks
        self._held: set[tuple[str, int]] = set()
        self._stack = ExitStack()
        self._mutex = Lock()
        self._closed = False

    def __enter__(self) -> Self:
        """Return this workflow lock holder."""
        return self

    def hold(self, identity: _FileIdentity) -> None:
        """Lock this file until the workflow closes, reusing an existing lock."""
        key = (identity.sha256, identity.bytes)
        with self._mutex:
            if self._closed:
                raise RuntimeError("workflow readers are already closed")
            if key not in self._held:
                self._stack.enter_context(self._locks.reader(identity))
                self._held.add(key)

    def close(self) -> None:
        """Release all locks after every managed user has finished."""
        with self._mutex:
            if self._closed:
                return
            self._closed = True
            self._stack.close()
            self._held.clear()

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        """Release locks when the block ends, including on exceptions.

        Cleanup must still check workflow success and current retention settings.
        """
        self.close()
