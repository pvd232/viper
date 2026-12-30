"""Share stable file identities within one workflow or publication attempt."""

from __future__ import annotations

import hashlib
import os
import stat
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import BinaryIO

from .references import _FileIdentity

FileObservation = tuple[int, int, int, int]
VerifiedFiles = dict[Path, tuple[FileObservation, _FileIdentity]]
_CHECKED_FILES: ContextVar[VerifiedFiles | None] = ContextVar(
    "viper_checked_files", default=None
)


@contextmanager
def verification_scope(checked: VerifiedFiles) -> Generator[None]:
    """Share checked observations only during an active reader lifetime."""
    if _CHECKED_FILES.get() is not None:
        yield
        return
    token = _CHECKED_FILES.set(checked)
    try:
        yield
    finally:
        _CHECKED_FILES.reset(token)


def file_observation(status: os.stat_result) -> FileObservation:
    """Bind a file to its device, inode and both change clocks."""
    return status.st_dev, status.st_ino, status.st_mtime_ns, status.st_ctime_ns


@contextmanager
def _reader(path: Path) -> Generator[tuple[BinaryIO, os.stat_result]]:
    """Reject links and special files before reading the opened descriptor."""
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        stream = os.fdopen(descriptor, "rb")
    except BaseException:
        os.close(descriptor)
        raise
    with stream:
        status = os.fstat(stream.fileno())
        if not stat.S_ISREG(status.st_mode):
            raise ValueError("artifact payload is not a regular file")
        yield stream, status


def _unchanged(path: Path, stream: BinaryIO, observed: FileObservation) -> bool:
    """Check both the open file and the directory entry naming it."""
    return (
        file_observation(os.fstat(stream.fileno())) == observed
        and file_observation(path.lstat()) == observed
    )


def _identify(
    path: Path, stream: BinaryIO, status: os.stat_result, expected: _FileIdentity | None
) -> tuple[_FileIdentity, FileObservation]:
    """Only reuse a digest for the exact unchanged file in the active scope."""
    observed = file_observation(status)
    checked = _CHECKED_FILES.get()
    entry = checked.get(path) if checked is not None else None
    if expected is not None and status.st_size != expected.bytes:
        raise ValueError("live output bytes differ: byte-count mismatch")
    if entry is not None and entry[0] == observed and entry[1].bytes == status.st_size:
        identity = entry[1]
    else:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()  # type: ignore[arg-type]
        stream.seek(0)
        identity = _FileIdentity(sha256=digest, bytes=status.st_size)
    if not _unchanged(path, stream, observed):
        raise ValueError("payload changed during verification")
    if expected is not None and identity.sha256 != expected.sha256:
        raise ValueError("live output bytes differ: SHA-256 mismatch")
    if checked is not None:
        checked[path] = observed, identity
    return identity, observed


def identify_path(
    path: Path, *, expected: _FileIdentity | None = None
) -> tuple[_FileIdentity, FileObservation]:
    """Obtain or check a digest against a stable, regular file."""
    with _reader(path) as (stream, status):
        return _identify(path, stream, status, expected)


@contextmanager
def open_file(
    path: Path,
    *,
    expected: _FileIdentity | None = None,
    observation: FileObservation | None = None,
) -> Generator[BinaryIO]:
    """Open checked bytes, binding a worker to its supplied observation."""
    with _reader(path) as (stream, status):
        observed = file_observation(status)
        if observation is not None:
            if expected is None or observed != observation:
                raise ValueError("verified payload changed before opening")
            if status.st_size != expected.bytes or not _unchanged(
                path, stream, observed
            ):
                raise ValueError("payload changed during verification")
        elif expected is not None:
            _identify(path, stream, status, expected)
        try:
            yield stream
        finally:
            if expected is not None and not _unchanged(path, stream, observed):
                raise ValueError("verified payload changed while open")
