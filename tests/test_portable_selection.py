"""Compare ordered selection and local reads with exact Python observations."""

import json
from fractions import Fraction
from itertools import product
from typing import Any

import pytest

from tests import test_portable_reductions as reductions
from tests.test_portable_verification import LEAN
from viper import _subprocess as subprocess


@pytest.fixture(scope="module", autouse=True)
def _build() -> None:
    """Compile the source decoder and selection primitive."""
    subprocess.run(
        ["lake", "-q", "build", "Portable.RationalDecoder", "Portable.Selection"],
        cwd=LEAN,
        check=True,
    )


def _run(
    source: list[Fraction | None], uses: list[list[Any]], indices: list[Any]
) -> list[Any]:
    """Send every use of the same sparse source through one Lean invocation."""
    slots = [None if x is None else reductions._literal(x) for x in source]
    fixture = dict(source=slots, uses=uses, indices=indices)
    run = subprocess.run(
        ["lake", "env", "lean", "--run", "CheckSelection.lean"],
        cwd=LEAN,
        input=json.dumps([fixture]),
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    (answers,) = json.loads(run.stdout)
    assert len(answers) == len(uses)
    return answers


def test_order_and_reuse() -> None:
    """Read 9 before 4, then reverse the request and repeat the first use."""
    source: list[Fraction | None] = [None] * 10
    source[9], source[4] = Fraction(-2, 3), Fraction(5, 7)
    a, b = [9, -2, 3], [4, 5, 7]
    assert _run(source, [[9, 4], [4, 9], [9, 4]], [0, 1, 0, 2, 9]) == [
        [[a, b], [a, b, a, None, None]],
        [[b, a], [b, a, b, None, None]],
        [[a, b], [a, b, a, None, None]],
    ]


def test_equal_values() -> None:
    """Two equal readings survive. A repeated position fails the entire use."""
    source: list[Fraction | None] = [None] * 10
    source[9] = source[4] = Fraction(1)
    a, b = [9, 1, 1], [4, 1, 1]
    assert _run(source, [[9, 4], [9, 4, 9]], [0, 1]) == [
        [[a, b], [a, b]],
        [None, [None, None]],
    ]


def test_empty_and_singleton() -> None:
    """Distinguish an empty result from failure and check the upper bound."""
    assert _run([], [[], [0]], [0]) == [[[], [None]], [None, [None]]]
    zero = [0, 0, 1]
    assert _run([Fraction(0)], [[0]], [0, 1]) == [[[zero], [zero, None]]]


def test_invalid_numbers() -> None:
    """Reject negative, Boolean and fractional indices before lookup."""
    bad = [-1, True, 0.5]
    assert _run([Fraction(1)], [[x] for x in bad] + [[0]], bad) == [
        "invalid positions",
        "invalid positions",
        "invalid positions",
        [[[0, 1, 1]], ["invalid index"] * 3],
    ]


def test_all_short_requests() -> None:
    """Check every length through four with a hole and an out-of-range slot."""
    source = [Fraction(3), None, Fraction(3), Fraction(-1, 2)]
    uses = [list(ps) for n in range(5) for ps in product(range(5), repeat=n)]
    indices = list(range(5))
    available = {0: [0, 3, 1], 2: [2, 3, 1], 3: [3, -1, 2]}
    expected: list[object] = []
    for ps in uses:
        if len(set(ps)) != len(ps) or any(p not in available for p in ps):
            expected.append([None, [None] * len(indices)])
        else:
            rows = [available[p] for p in ps]
            expected.append(
                [rows, [rows[i] if i < len(rows) else None for i in indices]]
            )
    assert _run(source, uses, indices) == expected
