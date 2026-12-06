"""Check file bytes and save checked files in the local cache."""

from __future__ import annotations

import hashlib
import os
import stat
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path

from ._cloud import LocalSource
from .artifact_values import open_file
from .evidence import VerificationError
from .references import FileIdentity, ResolvedFileRef, mismatch

VerifiedFiles = dict[tuple[Path, str, int], tuple[int, int, int, int]]
_CHECKED_FILES: ContextVar[VerifiedFiles | None] = ContextVar(
    "viper_checked_files", default=None
)


@contextmanager
def verification_scope(checked: VerifiedFiles) -> Iterator[None]:
    """Share checked observations only during an active reader lifetime."""
    if _CHECKED_FILES.get() is not None:
        yield
        return
    token = _CHECKED_FILES.set(checked)
    try:
        yield
    finally:
        _CHECKED_FILES.reset(token)


def verify_resolved_file_bytes(
    reference: ResolvedFileRef,
    raw: bytes,
) -> bytes:
    """Verify retrieved bytes against a resolved file reference."""
    if not isinstance(raw, bytes):
        raise TypeError("retrieved file content must be bytes")

    if difference := mismatch(raw, reference.bytes, reference.sha256):
        field, actual = difference
        if field == "byte count":
            raise VerificationError(
                f"byte-count mismatch: expected {reference.bytes}, received {actual}"
            )
        raise VerificationError(
            f"SHA-256 mismatch: expected {reference.sha256}, received {actual}"
        )

    return raw


@dataclass(frozen=True)
class VerifiedObjectCache:
    """Store files by SHA-256 and check their bytes before reuse."""

    root: Path

    @staticmethod
    def read_path(reference: ResolvedFileRef, path: Path) -> bytes:
        """Read the file once and check its byte count and SHA-256."""
        return verify_resolved_file_bytes(reference, path.read_bytes())

    @staticmethod
    def observe_path(reference: FileIdentity, path: Path) -> tuple[int, int, int, int]:
        """Bind one full hash to the exact, stable opened file observation."""
        checked = _CHECKED_FILES.get()
        key = (path, reference.sha256, reference.bytes)
        with open_file(path) as stream:
            status = os.fstat(stream.fileno())
            observed = LocalSource.observation(status)
            if not stat.S_ISREG(status.st_mode) or status.st_size != reference.bytes:
                raise VerificationError("byte-count mismatch or nonregular payload")
            if checked is None or checked.get(key) != observed:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()  # type: ignore[arg-type]
                if digest != reference.sha256:
                    raise VerificationError(
                        f"SHA-256 mismatch: expected {reference.sha256}, "
                        f"received {digest}"
                    )
            if (
                LocalSource.observation(os.fstat(stream.fileno())) != observed
                or LocalSource.observation(path.lstat()) != observed
            ):
                raise VerificationError("payload changed during verification")
        if checked is not None:
            checked[key] = observed
        return observed

    @staticmethod
    def verify_path(reference: ResolvedFileRef, path: Path) -> Path:
        """Verify the selected payload under its live workflow observation."""
        VerifiedObjectCache.observe_path(reference, path)
        return path

    def read(self, reference: ResolvedFileRef) -> bytes | None:
        """Return cached bytes if their byte count and SHA-256 match the reference."""
        try:
            return self.read_path(reference, self._path(reference.sha256))
        except (FileNotFoundError, VerificationError):
            return None

    def verified_path(self, reference: ResolvedFileRef) -> Path | None:
        """Return the cached path if its file matches the reference."""
        try:
            return self.verify_path(reference, self._path(reference.sha256))
        except (OSError, VerificationError):
            return None

    def adopt_verified_path(self, reference: ResolvedFileRef, source: Path) -> Path:
        """Reuse a valid shared file or install checked bytes."""
        if source.stat().st_size != reference.bytes:
            raise VerificationError(
                "retrieved file size differs from its resolved reference"
            )
        path = self._path(reference.sha256)
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.link(source, path)
        except FileExistsError:
            if self.verified_path(reference) is None:
                os.replace(source, path)
        return path

    def temporary_path(self, reference: ResolvedFileRef) -> Path:
        """Choose a temporary download path on the same filesystem as the cache."""
        parent = self._path(reference.sha256).parent
        parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(dir=parent)
        os.close(descriptor)
        temporary = Path(temporary_name)
        temporary.unlink()
        return temporary

    def path(self, reference: ResolvedFileRef) -> Path:
        """Build the cache path from the recorded SHA-256."""
        return self._path(reference.sha256)

    def write(self, reference: ResolvedFileRef, raw: bytes) -> None:
        """Save checked bytes, reusing matching content already in the cache."""
        path = self._path(reference.sha256)
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(dir=path.parent)
        try:
            with os.fdopen(descriptor, "wb") as temporary_file:
                temporary_file.write(raw)
                temporary_file.flush()
                os.fsync(temporary_file.fileno())
            self.adopt_verified_path(reference, Path(temporary_name))
        finally:
            Path(temporary_name).unlink(missing_ok=True)

    def _path(self, sha256: str) -> Path:
        """Build the cache filename from the SHA-256 hash."""
        path = self.root / sha256[:2] / sha256
        if any(part.is_symlink() for part in (self.root, path.parent, path)):
            raise VerificationError("verified payload path contains a symlink")
        return path
