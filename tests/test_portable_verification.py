"""Check Python formulas with VIPER's compiled Lean verifier."""

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from tests import _compiler as portable
from tests.test_portable_expression import restart_separation
from viper import _subprocess as subprocess
from viper._portable_expression import EXPRESSION_VERSION

LEAN = Path(__file__).resolve().parents[1] / "lean"
COLUMNS = ("x",)
ONE = 0x3F800000  # 1.0 as binary32
THIRD = 0x3FD5555555555555  # 1/3 rounded once to binary64


def run_lean_reader(driver: str, fixtures: Sequence[object]) -> list[Any]:
    """Run one batch and require one Lean verdict per fixture."""
    result = subprocess.run(
        ["lake", "env", "lean", "--run", driver],
        cwd=LEAN,
        input=json.dumps(fixtures),
        text=True,
        capture_output=True,
        check=True,
        # The timeout includes loading Lean and its imports before main runs.
        timeout=120,
    )
    answers = json.loads(result.stdout)
    assert isinstance(answers, list) and len(answers) == len(fixtures)
    return answers


@pytest.fixture(scope="module")
def checker() -> Path:
    """Build once and use the same executable for every formula."""
    subprocess.run(["lake", "build", "verifyPortableOutput"], cwd=LEAN, check=True)
    return LEAN / ".lake/build/bin/verifyPortableOutput"


def _check(
    checker: Path, tmp_path: Path, request: dict[str, Any], report: object, code: int
) -> None:
    """Require an explicit verdict. A crash must fail even a rejection test."""
    source = tmp_path / "request.json"
    result = tmp_path / "report.json"
    source.write_text(json.dumps(request))
    result.write_text(json.dumps(report))
    verdict = subprocess.run(
        [checker, "--verify", source, result],
        text=True,
        capture_output=True,
        timeout=15,
    )
    assert verdict.returncode == code, verdict
    assert verdict.stdout == {0: "true\n", 1: "false\n", 2: ""}[code], verdict
    assert bool(verdict.stderr) == (code == 2)


def _row(name: str, bits: int, position: int | None = None) -> dict[str, Any]:
    """Supply one weight from the restart example, preserving the original row."""
    return dict(role=name, position=position, axis=COLUMNS, words=[bits])


@pytest.fixture
def request_data() -> dict[str, Any]:
    """Recreate the five Lean outputs with the Python authoring functions."""
    a = portable.mean("A", COLUMNS, (4, 9, 12))
    b = portable.input("B", COLUMNS)
    c = portable.input("C", COLUMNS)
    d = portable.input("D", COLUMNS)
    formulas = [
        ("separation", restart_separation(a, b, c, d)),
        ("ac", portable.dot(a, c)),
        ("bd", portable.dot(b, d)),
        ("ad", portable.dot(a, d)),
        ("bc", portable.dot(b, c)),
    ]
    return {
        "version": EXPRESSION_VERSION,
        "fields": [
            {"name": name, "expression": expr.model_dump(mode="json")}
            for name, expr in formulas
        ],
        "inputs": [
            _row("A", ONE, 4),
            _row("A", ONE, 9),
            _row("A", 0, 12),
            _row("B", 0),
            _row("C", ONE),
            _row("D", 0),
        ],
    }


def test_restart_report(
    checker: Path, tmp_path: Path, request_data: dict[str, Any]
) -> None:
    """Use Lean's fixed example as an independent check on the Python formulas."""
    example = json.loads(
        subprocess.run([checker], capture_output=True, check=True).stdout
    )
    report = example["results"]
    assert report[0] == ["separation", THIRD]
    _check(checker, tmp_path, request_data, report, 0)
    _check(checker, tmp_path, request_data, report[::-1], 1)
    _check(checker, tmp_path, request_data, report[:-1], 1)
    _check(checker, tmp_path, request_data, report + report[:1], 1)
    for index, (name, bits) in enumerate(report):
        changed = report.copy()
        changed[index] = [name, bits ^ 1]
        _check(checker, tmp_path, request_data, changed, 1)


def test_squared_distance(checker: Path, tmp_path: Path) -> None:
    """Check the squared length of (4, 6) minus (1, 2), which is 25."""
    columns = ("x", "y")
    delta = portable.vsub(portable.input("a", columns), portable.input("b", columns))
    formula = portable.dot(delta, delta)
    request = {
        "version": EXPRESSION_VERSION,
        "fields": [{"name": "distance", "expression": formula.model_dump(mode="json")}],
        "inputs": [
            dict(role="a", position=None, axis=columns, words=[0x40800000, 0x40C00000]),
            dict(role="b", position=None, axis=columns, words=[ONE, 0x40000000]),
        ],
    }
    bits = 0x4039000000000000  # 25.0 as binary64
    _check(checker, tmp_path, request, [["distance", bits]], 0)
    _check(checker, tmp_path, request, [["distance", bits + 1]], 1)
    _check(checker, tmp_path, request, [["other", bits]], 1)


@pytest.mark.parametrize(
    "change",
    [
        "version",
        "extra",
        "unknown",
        "reversed",
        "rows",
        "fraction",
        "duplicate",
        "empty",
    ],
)
def test_invalid_formula(
    checker: Path, tmp_path: Path, request_data: dict[str, Any], change: str
) -> None:
    """Reject malformed requests during decoding, before comparing any numbers."""
    fields = request_data["fields"]
    formula = fields[0]["expression"]
    if change == "version":
        request_data["version"] += 1
    elif change == "extra":
        formula["unused"] = True
    elif change == "unknown":
        formula["op"] = "sqrt"
    elif change == "reversed":
        fields[1]["expression"]["left"]["axis"] = ["x", "y"]
        fields[1]["expression"]["right"]["axis"] = ["y", "x"]
    elif change == "rows":
        fields[1]["expression"]["left"]["expected_positions"] = [4, 4, 12]
    elif change == "fraction":
        formula["factor"] = {"numerator": 2, "denominator": 4}
    elif change == "duplicate":
        fields.append(fields[0])
    else:
        fields.clear()
    _check(checker, tmp_path, request_data, [], 2)


def test_changed_formula_and_inputs(
    checker: Path, tmp_path: Path, request_data: dict[str, Any]
) -> None:
    """A valid score for one formula or row order can fail for another."""
    request_data["fields"] = request_data["fields"][:1]
    formula = request_data["fields"][0]["expression"]
    report = [["separation", THIRD]]
    _check(checker, tmp_path, request_data, report, 0)
    formula["factor"]["numerator"] = 3
    _check(checker, tmp_path, request_data, report, 1)
    _check(checker, tmp_path, request_data, [["separation", 0x3FF0000000000000]], 0)
    formula["factor"]["numerator"] = 1
    matching = formula["operand"]["left"]["left"]
    matching["right"]["role"] = "D"
    _check(checker, tmp_path, request_data, report, 1)
    matching["right"]["role"] = "C"
    rows = request_data["inputs"]
    rows[0], rows[1] = rows[1], rows[0]
    _check(checker, tmp_path, request_data, report, 1)
    rows[0], rows[1] = rows[1], rows[0]
    rows[0]["words"] = [0x7F800000]  # positive infinity
    _check(checker, tmp_path, request_data, report, 1)


@pytest.mark.parametrize("value", [-1, True, 0.5, 1 << 64, "0", None])
def test_invalid_bits(
    checker: Path, tmp_path: Path, request_data: dict[str, Any], value: object
) -> None:
    """Require an unsigned 64-bit integer for each proposed answer."""
    _check(checker, tmp_path, request_data, [["separation", value]], 2)


def test_equal_scores_can_come_from_different_formulas(
    checker: Path, tmp_path: Path, request_data: dict[str, Any]
) -> None:
    """Compare all six expression trees even when two reports have identical bits."""
    b = portable.input("B", COLUMNS)
    c = portable.input("C", COLUMNS)
    delta = portable.vsub(b, c)
    distance = portable.dot(delta, delta)
    request_data["fields"].append(
        {"name": "distance", "expression": distance.model_dump(mode="json")}
    )
    report = json.loads(
        subprocess.run([checker], capture_output=True, check=True).stdout
    )["results"]
    report.append(["distance", 0x3FF0000000000000])  # (0 - 1) squared

    original = tmp_path / "original.json"
    original.write_text(json.dumps(request_data))
    _check(checker, tmp_path, request_data, report, 0)

    # The dot product a·c equals c·a. The two formulas still have different operands.
    ac = request_data["fields"][1]["expression"]
    ac["left"], ac["right"] = ac["right"], ac["left"]
    _check(checker, tmp_path, request_data, report, 0)
    swapped = tmp_path / "request.json"
    subprocess.run(
        [
            "lake",
            "env",
            "lean",
            "--run",
            Path(__file__).with_name("PortableExamples.lean"),
            original,
            swapped,
        ],
        cwd=LEAN,
        check=True,
        timeout=90,
    )
