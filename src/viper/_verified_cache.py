"""Check file bytes and save checked files in the local cache."""

from __future__ import annotations

import errno
import os
import shutil
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path

from ._file_identity import FileObservation, identify_path
from .evidence import VerificationError
from .references import ResolvedFileRef, _FileIdentity, mismatch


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


def install_readonly(
    reference: _FileIdentity,
    source: Path,
    target: Path,
) -> None:
    """Share read-only files or install an independent verified copy."""
    if not source.stat().st_mode & 0o222:
        try:
            os.link(source, target)
            return
        except OSError as exc:
            if exc.errno not in (
                errno.EXDEV,
                errno.EMLINK,
                errno.EPERM,
                errno.EACCES,
            ):
                raise

    with tempfile.TemporaryDirectory(dir=target.parent) as directory:
        copy = Path(directory) / "payload"
        shutil.copyfile(source, copy)
        VerifiedObjectCache.observe_path(reference, copy)
        copy.chmod(0o400)
        os.link(copy, target)


def protect_cached_file(reference: _FileIdentity, path: Path) -> bool:
    """Replace a writable cache entry without changing permissions on its aliases."""
    if not path.lstat().st_mode & 0o222:
        return False

    # Older caches could share an inode with a writable output. Publish only
    # after verifying the private copy, so a failed repair leaves the old file.
    with tempfile.TemporaryDirectory(dir=path.parent) as directory:
        replacement = Path(directory) / "replacement"
        install_readonly(reference, path, replacement)
        replacement.replace(path)
    return True


@dataclass(frozen=True)
class VerifiedObjectCache:
    """Store files by SHA-256 and check their bytes before reuse."""

    root: Path

    @staticmethod
    def read_path(reference: ResolvedFileRef, path: Path) -> bytes:
        """Read the file once and check its byte count and SHA-256."""
        return verify_resolved_file_bytes(reference, path.read_bytes())

    @staticmethod
    def observe_path(reference: _FileIdentity, path: Path) -> FileObservation:
        """Bind verification to an unchanged opened descriptor."""
        try:
            _, observed = identify_path(path, expected=reference)
        except ValueError as exc:
            raise VerificationError(str(exc)) from exc
        return observed

    @staticmethod
    def verify_path(reference: ResolvedFileRef, path: Path) -> Path:
        """Verify the selected payload under its live workflow observation."""
        VerifiedObjectCache.observe_path(reference, path)
        return path

    def read(self, reference: ResolvedFileRef) -> bytes | None:
        """Return cached bytes if their byte count and SHA-256 match the reference."""
        try:
            path = self._path(reference.sha256)
            raw = self.read_path(reference, path)
            protect_cached_file(reference, path)
            return raw
        except (FileNotFoundError, VerificationError):
            return None

    def lookup(self, reference: ResolvedFileRef) -> Path | None:
        """Return the cached path if its file matches the reference."""
        try:
            path = self.verify_path(reference, self._path(reference.sha256))
            protect_cached_file(reference, path)
            return path
        except (OSError, VerificationError):
            return None

    def adopt_verified_path(self, reference: ResolvedFileRef, source: Path) -> Path:
        """Reuse a valid shared file or install checked bytes."""
        status = source.lstat()
        if status.st_size != reference.bytes:
            raise VerificationError(
                "retrieved file size differs from its resolved reference"
            )

        path = self._path(reference.sha256)

        if not stat.S_ISREG(status.st_mode):
            raise VerificationError("cache source must be a regular file")

        if status.st_mode & 0o222:
            if status.st_nlink != 1 or source.parent != path.parent:
                raise VerificationError("expected a private cache temporary file")
            source.chmod(0o400)

        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.link(source, path)
        except FileExistsError:
            if self.lookup(reference) is None:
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
