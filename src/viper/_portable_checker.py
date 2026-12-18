"""Replay independent replies against an authenticated Lean executable."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from . import _subprocess as subprocess
from ._file_identity import file_observation, identify_path
from .evidence import VerificationError
from .references import _FileIdentity


def _run(
    rule: Literal[
        "VR-BATCH",
        "VR-MAP",
        "VR-SCALAR",
        "VR-V2",
        "VR-SOURCE",
        "VR-SPEC",
        "VR-RATIONAL-SPEC",
        "VR-PLAN-INVENTORY",
        "VR-V2-REPLAY",
        "VR-PLAN",
        "VR-OUTPUT",
        "VR-ORIGINAL",
        "VR-WORDS",
    ],
    checker: Path,
    expected: _FileIdentity,
    request: object,
    reply: bytes | None,
) -> bytes:
    """Send separate request and wire text without accepting partial stdout."""
    if rule == "VR-SPEC":
        mode = "--check-specification"
    elif rule == "VR-RATIONAL-SPEC":
        mode = "--compile-rational-spec"
    elif rule == "VR-PLAN-INVENTORY":
        mode = "--verify-plan-inventory"
    elif rule == "VR-V2-REPLAY":
        mode = "--verify-v2-replay"
    elif rule == "VR-ORIGINAL":
        mode = "--verify-original"
    elif rule == "VR-WORDS":
        mode = "--verify-words"
    elif rule == "VR-OUTPUT":
        mode = "--verify-outputs"
    elif rule == "VR-PLAN":
        mode = "--verify-selection"
    elif rule == "VR-SOURCE":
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
    except (ValueError, OSError) as exc:
        # The v1 audit exposes source and executable identity errors directly.
        if rule in ("VR-ORIGINAL", "VR-PLAN-INVENTORY"):
            raise
        raise VerificationError(f"{rule} cannot replay request") from exc
    try:
        payload = json.dumps(
            request if reply is None else [request, reply.decode("utf-8")],
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode()
        result = subprocess.run(
            [binary, mode],
            input=payload,
            capture_output=True,
            timeout=None if rule in ("VR-SPEC", "VR-RATIONAL-SPEC") else 120,
        )
        if file_observation(binary.lstat()) != before:
            raise VerificationError(f"{rule} checker changed during replay")
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        raise VerificationError(f"{rule} cannot replay request") from exc
    if (
        rule in ("VR-SCALAR", "VR-V2", "VR-SOURCE", "VR-SPEC", "VR-RATIONAL-SPEC")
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
    expected: _FileIdentity,
    request: object,
    reply: bytes,
) -> None:
    """Verify only a supplied byte string, never fall through to evaluation."""
    if type(reply) is not bytes:
        raise VerificationError(f"{rule} missing wire reply")
    _run(rule, checker, expected, request, reply)


def evaluate(checker: Path, expected: _FileIdentity, request: object) -> bytes:
    """Return the compiled Lean evaluator's whole ordered reply."""
    return _run("VR-BATCH", checker, expected, request, None)


def evaluate_scalar(checker: Path, expected: _FileIdentity, request: object) -> bytes:
    """Run the scalar evaluator under the same executable identity checks."""
    return _run("VR-SCALAR", checker, expected, request, None)


def evaluate_exact(
    checker: Path, expected: _FileIdentity, request: object, *, source: bool = False
) -> bytes:
    """Evaluate one V2 root or check all roots against the original source."""
    return _run("VR-SOURCE" if source else "VR-V2", checker, expected, request, None)


def confirm(
    rule: Literal[
        "VR-PLAN-INVENTORY",
        "VR-V2-REPLAY",
        "VR-PLAN",
        "VR-OUTPUT",
        "VR-ORIGINAL",
        "VR-WORDS",
    ],
    binary: Path,
    expected: _FileIdentity,
    packet: object,
) -> None:
    """Only a literal affirmative response from the pinned checker can release."""
    if _run(rule, binary, expected, packet, None) != b"true\n":
        raise VerificationError(f"{rule} invalid decision")


def specification(packet: object, *, rational: bool = False) -> tuple[object, str]:
    """Compile the supplied program with the trusted VIPER Lean binary."""
    from ._metric_numpy import _checker_pin  # noqa: PLC0415
    from ._portable_run import installed_checker  # noqa: PLC0415

    pin = _checker_pin()
    if pin is None:
        raise VerificationError("missing VIPER Lean compiler")
    reply = _run(
        "VR-RATIONAL-SPEC" if rational else "VR-SPEC",
        installed_checker(),
        pin,
        packet,
        None,
    )
    return json.loads(reply), pin.sha256
