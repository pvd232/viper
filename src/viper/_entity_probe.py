"""Run the pinned Lean checker on one immutable three-envelope frame."""

from __future__ import annotations

import json
import secrets
from pathlib import Path
from typing import Literal

import viper._subprocess as subprocess

from ._file_identity import file_observation, identify_path
from .references import FileIdentity


class ResolutionError(ValueError):
    """Stop a bound request before returning any arguments."""

    def __init__(self, reason: str) -> None:
        """Distinguish resolution failures from metric outcomes."""
        super().__init__(f"entity resolution: {reason}")


def envelope(scope: tuple[object, ...], value: object) -> bytes:
    """Encode positional JSON, retaining the original Unicode scalar sequence."""
    return json.dumps(
        (scope, value), ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode("utf-8")


class Probe:
    """Bind a worker to an independently pinned executable in its trusted runtime."""

    def __init__(self, path: Path, identity: FileIdentity) -> None:
        """Verify the binary once and retain VIPER's file observation."""
        self._path = path.absolute()
        try:
            _, self._observed = identify_path(self._path, expected=identity)
        except (OSError, ValueError) as exc:
            raise ResolutionError("invalid checker executable") from exc

    def check(
        self,
        source: bytes,
        request: bytes,
        observed: bytes,
        mode: Literal["batch", "full", "absent", "signature", "compare"] = "batch",
    ) -> None:
        """Accept only the exact reply from this fresh synchronous process."""
        nonce = secrets.token_hex(16).encode("ascii")
        frame = b"\n".join((nonce, source, request, observed, b""))
        flags = [] if mode == "batch" else [f"--{mode}"]
        try:
            if file_observation(self._path.lstat()) != self._observed:
                raise ResolutionError("checker changed")
            result = subprocess.run(
                [str(self._path), *flags],
                input=frame,
                capture_output=True,
                timeout=30,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise ResolutionError("checker unavailable") from exc
        if (
            result.returncode
            or result.stderr
            or result.stdout != b"ACCEPT " + nonce + b"\n"
        ):
            raise ResolutionError("checker rejected evidence")
