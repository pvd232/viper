"""Exercise ordered batch replay against separately authenticated v1 plans."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from tests import _compiler as portable
from tests.test_entity_resolution import ROOT, _fit, _source
from viper import _subprocess as subprocess
from viper._file_identity import identify_path
from viper._portable_batch import Call, evaluate_batch, verify_batch
from viper._portable_plan import _request, _run_checker
from viper.evidence import VerificationError
from viper.references import _FileIdentity


@pytest.fixture(scope="module")
def checker() -> Path:
    """Build the real evaluator and batch replay executable."""
    subprocess.run(
        ["lake", "build", "verifyPortableOutput"], cwd=ROOT / "lean", check=True
    )
    return ROOT / "lean/.lake/build/bin/verifyPortableOutput"


def _call(
    path: Path,
    checker: Path,
    ordinal: int,
    *,
    factor: int = 1,
    axis: tuple[str, ...] = ("x", "y"),
    position: int = 0,
    name: str = "score",
    changed: bool = False,
    word: int = 0x3F800000,
) -> Call:
    """Use two distinct keys with equal rows and two non-interchangeable fields."""
    file = _fit(
        keys=(9, 4), genes=axis, words=np.array([[word, 0], [word, 0]], dtype="<u4")
    )
    path.write_bytes(file.read_bytes())
    x = portable.mean("x", axis, (position,))
    dot = portable.dot(x, x)
    value = portable.add(dot, dot) if changed else dot
    plan = portable.plan(
        source=_source(file),
        inventory=_FileIdentity._from_bytes(b"inventory"),
        checker=identify_path(checker)[0],
        fields={
            "dot": dot,
            name: portable.scale(
                portable.Rational(numerator=factor, denominator=3), value
            ),
        },
        keys={"x": ((9, 4)[position],)},
    )
    return Call(ordinal, plan, path)


@pytest.fixture
def calls(tmp_path: Path, checker: Path) -> tuple[Call, ...]:
    """Select the higher ordinal first."""
    return tuple(_call(tmp_path / str(i), checker, i) for i in (9, 4))


def _reject(
    calls: tuple[Call, ...], wire: bytes, checker: Path, reason: str = "VR-BATCH"
) -> None:
    """Observe the rejection rule and absence of even a partial return value."""
    published = []
    with pytest.raises(VerificationError, match=reason):
        published.append(verify_batch(calls, wire, checker=checker))
    assert not published


def test_preserve_selection_9_4(calls: tuple[Call, ...], checker: Path) -> None:
    """Compare each report to the v1 evaluator on that call alone."""
    wire = evaluate_batch(calls, checker=checker)
    assert json.loads(wire) == [
        [i, [["dot", 0x3FF0000000000000], ["score", 0x3FD5555555555555]]]
        for i in (9, 4)
    ]
    reports = verify_batch(calls, wire, checker=checker)
    for call, (ordinal, report) in zip(calls, reports, strict=True):
        raw, _ = _request(call.plan, call.artifact)
        assert ordinal == call.ordinal
        assert json.loads(_run_checker(call.plan, checker, raw)) == json.loads(
            json.dumps(report)
        )


def test_invalid_batch(calls: tuple[Call, ...], checker: Path, tmp_path: Path) -> None:
    """Reject broken requests, incomplete lists and invalid last results atomically."""
    wire = evaluate_batch(calls, checker=checker)
    a, b = json.loads(wire)
    _reject((), b"[]", checker)
    _reject(
        (calls[0], calls[0]), json.dumps([a, a]).encode(), checker, "VR-BATCH rejected"
    )
    for bad in (
        [a],
        [a, b, b],
        [a, [4, b[1][:-1]]],
        [a, [4, b[1][::-1]]],
        [a, [4, b[1] + [["extra", 0]]]],
        [a, [4, []]],
        [a, [True, b[1]]],
    ):
        _reject(calls, json.dumps(bad).encode(), checker)
    for raw in (b"[", b"null", b"{}", b'[[9,[["x",-1]]]]', b"[] []"):
        _reject(calls, raw, checker)
    # Keep both trees identical. Multiplication by the large constant is
    # representable for the first zero input and overflows for the final one.
    zero = _call(tmp_path / "zero", checker, 9, factor=2**1100, word=0)
    assert json.loads(evaluate_batch((zero,), checker=checker)) == [
        [9, [["dot", 0], ["score", 0]]]
    ]
    for first, last in (
        (calls[0], _call(tmp_path / "nan", checker, 4, word=0x7FC00000)),
        (zero, _call(tmp_path / "overflow", checker, 4, factor=2**1100)),
    ):
        assert first.plan.fields == last.plan.fields
        valid_prefix = json.loads(evaluate_batch((first,), checker=checker))
        proposed = json.dumps([*valid_prefix, b]).encode()
        _reject((first, last), proposed, checker, "VR-BATCH rejected by Lean")
        published = []
        with pytest.raises(VerificationError, match="VR-BATCH rejected by Lean"):
            published.append(evaluate_batch((first, last), checker=checker))
        assert not published
    calls[1].artifact.write_bytes(b"changed")
    _reject(calls, wire, checker)


def test_swapped_equal_replies(calls: tuple[Call, ...], checker: Path) -> None:
    """Equal results cannot conceal a permutation of ordinals."""
    a, b = json.loads(evaluate_batch(calls, checker=checker))
    assert a[1] == b[1]
    _reject(calls, json.dumps([b, a]).encode(), checker, "VR-BATCH rejected by Lean")


def test_changed_bit(calls: tuple[Call, ...], checker: Path) -> None:
    """A single changed low bit in the final field rejects the entire list."""
    data = json.loads(evaluate_batch(calls, checker=checker))
    data[-1][1][-1][1] ^= 1
    _reject(calls, json.dumps(data).encode(), checker, "VR-BATCH rejected by Lean")


def test_incompatible_valid_calls(
    calls: tuple[Call, ...], checker: Path, tmp_path: Path
) -> None:
    """Every singleton succeeds. No forced incompatible pair succeeds."""
    a = calls[0]
    left = json.loads(evaluate_batch((a,), checker=checker))
    for b in (
        _call(tmp_path / "constant", checker, 4, factor=2),
        _call(tmp_path / "formula", checker, 4, changed=True),
        _call(tmp_path / "columns", checker, 4, axis=("y", "x")),
        _call(tmp_path / "positions", checker, 4, position=1),
        _call(tmp_path / "fields", checker, 4, name="other"),
    ):
        right = json.loads(evaluate_batch((b,), checker=checker))
        _reject(
            (a, b),
            json.dumps(left + right).encode(),
            checker,
            "VR-BATCH rejected by Lean",
        )
    _reject((replace(a, ordinal=-1),), b"[]", checker)


def test_malformed_wire_in_compiled_checker(
    calls: tuple[Call, ...], checker: Path
) -> None:
    """Bypass Python's first decoder to exercise Lean's malformed wire branches."""
    trusted = [
        [call.ordinal, json.loads(_request(call.plan, call.artifact)[0])]
        for call in calls
    ]
    for wire in ("{", "[[9]]", '[[9,[["dot",18446744073709551616]]]]'):
        result = subprocess.run(
            [checker, "--batch"],
            input=json.dumps([trusted, wire]).encode(),
            capture_output=True,
            timeout=15,
        )
        assert (result.returncode, result.stdout, result.stderr) == (1, b"false\n", b"")


@pytest.mark.parametrize("axis", [("x", "x"), ("", "y")])
def test_preserve_v1_axis(axis: tuple[str, ...], tmp_path: Path, checker: Path) -> None:
    """Compare singleton batches with independent v1 positional semantics."""
    call = _call(tmp_path / "legacy", checker, 9, axis=axis)
    raw, _ = _request(call.plan, call.artifact)
    expected = json.loads(_run_checker(call.plan, checker, raw))
    assert expected == [["dot", 0x3FF0000000000000], ["score", 0x3FD5555555555555]]
    wire = evaluate_batch((call,), checker=checker)
    assert json.loads(wire) == [[9, expected]]
    assert verify_batch((call,), wire, checker=checker)[0][0] == 9
