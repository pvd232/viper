"""Exchange bounded, nonce-bound requests with a worker's pinned Lean checker."""

from __future__ import annotations

import json
import os
import secrets
import struct
from contextlib import nullcontext
from pathlib import Path
from select import select
from threading import get_ident
from time import monotonic
from typing import Literal, Self

import viper._subprocess as subprocess

from ._file_identity import FileObservation, file_observation, identify_path
from .references import _FileIdentity

_TIMEOUT = 30.0
_LIMIT = 8 * 1024 * 1024
_MODES = {"signature": 2, "compare": 3, "absent": 4}


class ResolutionError(ValueError):
    """Stop a bound request before returning any arguments."""

    def __init__(self, reason: str) -> None:
        """Distinguish resolution failures from metric outcomes."""
        super().__init__(f"entity resolution: {reason}")


def u32(x: int) -> bytes:
    """Encode a wire integer without truncation or implicit coercion."""
    if type(x) is not int or not 0 <= x < 2**32:
        raise ResolutionError("checker rejected integer")
    return struct.pack("<I", x)


def label(s: str) -> bytes:
    """Prefix a nonempty scalar string with its UTF-8 byte count."""
    if type(s) is not str or not s:
        raise ResolutionError("checker rejected label")
    try:
        data = s.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ResolutionError("checker rejected label") from exc
    return u32(len(data)) + data


def envelope(scope: tuple[object, ...], value: object) -> bytes:
    """Encode positional JSON, retaining the original Unicode scalar sequence."""
    return json.dumps(
        (scope, value), ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode("utf-8")


_VERSION = label("VIPER-PACK-1")


class Probe:
    """Share one checker process within a single worker's initialization."""

    def __init__(self, path: Path, identity: _FileIdentity) -> None:
        """Verify the binary once and retain VIPER's file observation."""
        self._path = path.absolute()
        self._owner = os.getpid(), get_ident()
        self._process: subprocess.Popen[bytes] | None = None
        self._pending = False
        try:
            self._identity, self._observed = identify_path(
                self._path, expected=identity
            )
        except (OSError, ValueError) as exc:
            raise ResolutionError("invalid checker executable") from exc

    @property
    def checked_file(self) -> tuple[FileObservation, _FileIdentity]:
        """Share the pinned executable observation only with private child jobs."""
        self._guard()
        return self._observed, self._identity

    def _require_owner(self) -> None:
        if self._owner != (os.getpid(), get_ident()):
            raise ResolutionError("foreign checker session")

    def _guard(self) -> None:
        self._require_owner()
        if self._pending:
            raise ResolutionError("unfinished checker request")
        try:
            if file_observation(self._path.lstat()) != self._observed:
                raise ResolutionError("checker changed")
        except OSError as exc:
            raise ResolutionError("checker unavailable") from exc

    def __enter__(self) -> Self:
        """Start a private binary session with a fixed readiness handshake."""
        self._guard()
        if self._process is not None:
            raise ResolutionError("checker already active")
        try:
            self._process = subprocess.Popen(
                [self._path, "--serve"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=0,
            )
        except OSError as exc:
            raise ResolutionError("checker unavailable") from exc
        try:
            self._exchange(b"", b"READY\n")
        except BaseException:
            self.__exit__(BaseException)
            raise
        return self

    def __exit__(self, error: type[BaseException] | None, *_: object) -> None:
        """Require clean EOF before delivery and always reap a failed session."""
        self._require_owner()
        process = self._process
        assert process and process.stdin and process.stdout and process.stderr
        self._process = None
        with process:
            try:
                if error is not None:
                    return
                if self._pending or process.poll() is not None:
                    raise ResolutionError("checker rejected incomplete session")
                process.stdin.close()
                if (
                    process.wait(timeout=_TIMEOUT)
                    or process.stdout.read(1) != b""
                    or process.stderr.read(1) != b""
                ):
                    raise ResolutionError("checker rejected evidence at shutdown")
            except (OSError, subprocess.SubprocessError) as exc:
                raise ResolutionError("checker shutdown failed") from exc
            finally:
                self._pending = False
                if process.poll() is None:
                    process.kill()

    def _exchange(self, frame: bytes, expected: bytes) -> None:
        """Bound writes and partial replies by one deadline, with no read-ahead."""
        self._guard()
        self._pending = True
        process = self._process
        assert process and process.stdin and process.stdout and process.stderr
        stdin, stdout, stderr = (
            process.stdin.fileno(),
            process.stdout.fileno(),
            process.stderr.fileno(),
        )
        deadline = monotonic() + _TIMEOUT
        unsent = memoryview(frame)
        reply = b""
        try:
            if not frame:
                for fd in (stdin, stdout, stderr):
                    os.set_blocking(fd, False)
            while reply != expected:
                left = deadline - monotonic()
                if left <= 0:
                    raise ResolutionError("checker timed out")
                reads, writes, _ = select(
                    [stdout, stderr], [stdin] if unsent else [], [], left
                )
                if stderr in reads or (reads and unsent):
                    raise ResolutionError("checker rejected evidence")
                if writes:
                    unsent = unsent[os.write(stdin, unsent) :]
                if reads:
                    part = os.read(stdout, len(expected) + 1)
                    reply += part
                    if not part or not expected.startswith(reply):
                        raise ResolutionError("checker rejected evidence")
            if process.poll() is not None or select([stdout, stderr], [], [], 0)[0]:
                raise ResolutionError("checker rejected unexpected output")
        except ResolutionError:
            raise
        except (OSError, ValueError) as exc:
            raise ResolutionError("checker rejected evidence") from exc
        self._pending = False

    def _send(self, mode: int, nonce: bytes, *parts: bytes) -> None:
        size = sum(map(len, parts))
        if size > _LIMIT:
            raise ResolutionError("checker rejected oversized frame")
        frame = b"".join((struct.pack("<IB", size, mode), *parts))
        with self if self._process is None else nullcontext():
            self._exchange(frame, b"ACCEPT " + nonce + b"\n")

    def portable(self, source: bytes, claims: bytes, count: int) -> None:
        """Ask the pinned executable to certify the score words from source bits."""
        nonce = secrets.token_hex(16)
        self._send(
            5,
            nonce.encode("ascii"),
            label(nonce) + label("VIPER-COS-1"),
            source,
            u32(count),
            claims,
        )

    def packed(
        self, source: bytes, request: bytes, observed: bytes, *, full: bool = False
    ) -> None:
        """Check exact packed observations in batch or all-keys mode."""
        if type(full) is not bool:
            raise ResolutionError("checker rejected coverage mode")
        nonce = secrets.token_hex(16).encode("ascii")
        prefix = u32(len(nonce)) + nonce + _VERSION
        self._send(int(full), nonce, prefix, source, request, observed)

    def check(
        self,
        source: bytes,
        request: bytes,
        observed: bytes,
        mode: Literal["absent", "signature", "compare"],
    ) -> None:
        """Send the original positional envelopes to the selected Lean verifier."""
        nonce = secrets.token_hex(16).encode("ascii")
        body = nonce, b"\n", source, b"\n", request, b"\n", observed, b"\n"
        self._send(_MODES[mode], nonce, *body)
