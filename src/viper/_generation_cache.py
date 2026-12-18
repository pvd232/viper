"""Reuse completed GCS byte checks across local publication processes."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from contextlib import suppress
from pathlib import Path

from .serialization import replace_synchronized


def private_cache(root: Path) -> Path | None:
    """Keep evidence outside the checkout, in a private per-user directory."""
    try:
        path = Path.home() / ".viper-gcs-v1"
        if path.is_relative_to(root):
            return None
        path.mkdir(mode=0o700, exist_ok=True)
        info = path.lstat()
        if (
            stat.S_ISDIR(info.st_mode)
            and info.st_uid == os.getuid()
            and info.st_mode & 0o077 == 0
        ):
            return path
    except (OSError, RuntimeError):
        pass
    return None


class GenerationProof:
    """Keep one replaceable verification record per physical object."""

    def __init__(
        self,
        directory: Path,
        endpoint: str,
        bucket: str,
        name: str,
        generation: int,
        digest: str,
        size: int,
    ) -> None:
        """Bind the observed generation to the expected digest and length."""
        address = json.dumps([endpoint, bucket, name]).encode()
        self.path = directory / hashlib.sha256(address).hexdigest()
        self.expected = hashlib.sha256(
            address + json.dumps([generation, digest, size]).encode()
        ).digest()

    def matches(self) -> bool:
        """Treat missing, damaged and inaccessible records as cache misses."""
        try:
            if not stat.S_ISREG(self.path.lstat().st_mode):
                return False
            with self.path.open("rb") as stream:
                return stream.read(33) == self.expected
        except OSError:
            return False

    def save(self) -> None:
        """Cache only a generation that passed a full SHA-256 byte check."""
        with suppress(OSError):
            replace_synchronized(self.path, self.expected)
