"""Check strict named tabulation and exact coordinate reads."""

import json
from fractions import Fraction
from typing import Any

from tests import test_portable_rational as examples
from tests.test_portable_reductions import _literal
from tests.test_portable_verification import LEAN
from viper import _portable_scalar as scalar
from viper import _subprocess as subprocess


def test_named_coordinates() -> None:
    """Check name order, equal values, missing names and strict row validation."""
    subprocess.run(
        ["lake", "-q", "build", "Portable.Coordinates", "Portable.RationalDecoder"],
        cwd=LEAN,
        check=True,
    )
    west, east = _literal(Fraction(2, 3)), _literal(Fraction(-5, 7))
    bad = scalar.Div(left=examples._constant(1), right=examples._constant(0))
    axis = ["west", "east"]

    def row(names: list[str], *cells: dict[str, Any]) -> dict[str, Any]:
        """Read east first, repeat the read and ask for an absent name."""
        return dict(names=names, cells=cells, queries=["east", "west", "east", "x"])

    fixtures = [
        row(axis, west, east),
        row(axis[::-1], west, east),
        row(axis, west, west),
        row(["x", "x"], west, west),
        row([]),
        row(["east"], east),
        row(axis, west),
        row(axis, west, east, east),
        dict(names=axis, cells=[west, examples._formula(bad)], queries=["west"]),
    ]
    run = subprocess.run(
        ["lake", "env", "lean", "--run", "CheckCoordinates.lean"],
        cwd=LEAN,
        input=json.dumps(fixtures),
        text=True,
        capture_output=True,
        timeout=30,
        check=True,
    )
    a, b = [2, 3], [-5, 7]
    assert json.loads(run.stdout) == [
        [b, a, b, None],
        [a, b, a, None],
        [a, a, a, None],
        "duplicate coordinate",
        [None, None, None, None],
        [b, None, b, None],
        None,
        None,
        None,
    ]
