"""Replay independent replies against an authenticated Lean executable."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from . import _subprocess as subprocess
from ._file_identity import file_observation, identify_path
from .evidence import VerificationError
from .references import FileIdentity


def _run(
    rule: Literal["VR-BATCH", "VR-MAP", "VR-SCALAR", "VR-V2", "VR-SOURCE"],
    checker: Path,
    expected: FileIdentity,
    request: object,
    reply: bytes | None,
) -> bytes:
    """Send separate request and wire text without accepting partial stdout."""
    if rule == "VR-SOURCE":
        mode = "--check-source"
    elif rule == "VR-V2":
        mode = "--evaluate-exact"
    elif rule == "VR-SCALAR":
        mode = "--evaluate-scalar"
    elif rule == "VR-MAP":
        mode = "--projection"
    else:
        mode = "--evaluate-batch" if reply is None else "--batch"
    binary = checker.absolute()
    try:
        _, before = identify_path(binary, expected=expected)
        payload = json.dumps(
            request if reply is None else [request, reply.decode("utf-8")],
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode()
        result = subprocess.run(
            [binary, mode], input=payload, capture_output=True, timeout=120
        )
        if file_observation(binary.lstat()) != before:
            raise VerificationError(f"{rule} checker changed during replay")
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        raise VerificationError(f"{rule} cannot replay request") from exc
    if (
        rule in ("VR-SCALAR", "VR-V2", "VR-SOURCE")
        and result.returncode == 2
        and not result.stdout
    ):
        reason = result.stderr.decode("utf-8", errors="replace").strip()
        raise VerificationError(f"{rule} {reason or 'invalid request'}")
    if result.returncode == 1 and result.stdout == b"false\n":
        raise VerificationError(f"{rule} rejected by Lean")
    if (
        result.returncode
        or result.stderr
        or (reply is not None and result.stdout != b"true\n")
    ):
        raise VerificationError(f"{rule} invalid checker response")

    return result.stdout


def replay(
    rule: Literal["VR-BATCH", "VR-MAP"],
    checker: Path,
    expected: FileIdentity,
    request: object,
    reply: bytes,
) -> None:
    """Verify only a supplied byte string, never fall through to evaluation."""
    if type(reply) is not bytes:
        raise VerificationError(f"{rule} missing wire reply")
    _run(rule, checker, expected, request, reply)


def evaluate(checker: Path, expected: FileIdentity, request: object) -> bytes:
    """Return the compiled Lean evaluator's whole ordered reply."""
    return _run("VR-BATCH", checker, expected, request, None)


def evaluate_scalar(checker: Path, expected: FileIdentity, request: object) -> bytes:
    """Run the scalar evaluator under the same executable identity checks."""
    return _run("VR-SCALAR", checker, expected, request, None)


def evaluate_exact(checker: Path, expected: FileIdentity, request: object) -> bytes:
    """Ask the original evaluator for the exact value as well as its encoding."""
    return _run("VR-V2", checker, expected, request, None)


def check_source(checker: Path, expected: FileIdentity, request: object) -> None:
    """Require an affirmative reconstruction of the complete ordered request."""
    if _run("VR-SOURCE", checker, expected, request, None) != b"true\n":
        raise VerificationError("VR-SOURCE invalid checker response")
