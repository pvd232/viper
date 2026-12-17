"""Check exact reductions, mapping and statistics against Python fractions."""

import json
from fractions import Fraction
from math import prod
from typing import Any

import pytest

from tests import test_portable_rational as examples
from viper import _portable_scalar as scalar
from viper import _subprocess as subprocess


@pytest.fixture(scope="module", autouse=True)
def _build() -> None:
    """Build both the literal decoder and the collection operations."""
    subprocess.run(
        [
            "lake",
            "-q",
            "build",
            "Portable.RationalDecoder",
            "Portable.Mapping",
            "Portable.Statistics",
            "Portable.GeometryDecoder",
            "Portable.SeriesDecoder",
        ],
        cwd=examples.legacy.LEAN,
        check=True,
    )


def _run(*fixtures: dict[str, Any], driver: str = "CheckReductions.lean") -> list[Any]:
    """Require one Lean verdict per fixture, including deliberate failures."""
    run = subprocess.run(
        ["lake", "env", "lean", "--run", driver],
        cwd=examples.legacy.LEAN,
        input=json.dumps(fixtures),
        text=True,
        capture_output=True,
        check=True,
        timeout=30,
    )
    answers = json.loads(run.stdout)
    assert len(answers) == len(fixtures)
    return answers


def _literal(value: Fraction) -> dict[str, Any]:
    """Pass through the generated Python model before Lean sees each scalar."""
    return examples._formula(examples._constant(value.numerator, value.denominator))


def _ratio(value: Fraction) -> list[int]:
    """Compare reduced integers directly, without rounding."""
    return [value.numerator, value.denominator]


def test_agreement_with_expansions() -> None:
    """Preserve signs and repeated values across empty, singleton and longer lists."""
    values = [Fraction(2, 3), Fraction(-5, 7), Fraction(2, 3), Fraction(0)]
    prefixes = [values[:n] for n in range(len(values) + 1)]
    fixtures = [dict(axis=None, items=list(map(_literal, xs))) for xs in prefixes]
    assert _run(*fixtures) == [
        [
            _ratio(sum(xs, Fraction(0))),
            _ratio(prod(xs, start=Fraction(1))),
            [len(xs), 1],
        ]
        for xs in prefixes
    ]


def test_coordinate_reductions() -> None:
    """Two sensor readings keep their declared order even with zero observations."""
    axis = ["west", "east"]
    rows = [
        dict(names=axis, cells=[_literal(Fraction(x)), _literal(Fraction(y))])
        for x, y in [(2, -3), (5, 4)]
    ]
    empty, full = _run(dict(axis=axis, items=[]), dict(axis=axis, items=rows))
    assert empty == [
        [["west", [0, 1]], ["east", [0, 1]]],
        [["west", [1, 1]], ["east", [1, 1]]],
        [0, 1],
    ]
    assert full == [
        [["west", [7, 1]], ["east", [1, 1]]],
        [["west", [10, 1]], ["east", [-12, 1]]],
        [2, 1],
    ]


def test_bad_member() -> None:
    """Reject swapped labels and short rows even when all values are identical."""
    axis = ["west", "east"]
    one = _literal(Fraction(1))
    swapped = dict(names=axis[::-1], cells=[one, one])
    short = dict(names=axis, cells=[one])
    assert _run(dict(axis=axis, items=[swapped]), dict(axis=axis, items=[short])) == [
        [None, None, None],
        [None, None, None],
    ]


def test_ambiguous_literal_coordinate() -> None:
    """Repeated names invalidate the declared axis before any arithmetic."""
    one = _literal(Fraction(1))
    names = ["x", "x"]
    row = dict(names=names, cells=[one, one])
    assert _run(dict(axis=names, items=[]), dict(axis=names, items=[row])) == [
        "duplicate coordinate",
        "duplicate coordinate",
    ]


def test_unsafe_simplification() -> None:
    """Neither a zero product nor a known length may hide division by zero."""
    zero = examples._constant(0)
    bad = scalar.Div(left=examples._constant(1), right=zero)
    items = [examples._formula(zero), examples._formula(bad)]
    assert _run(dict(axis=None, items=items), dict(axis=None, items=items[::-1])) == [
        [None, None, None],
        [None, None, None],
    ]


def _series(*values: Fraction, names: list[str] | None = None) -> dict[str, Any]:
    """Keep ordinary sequences distinct from named coordinate sequences."""
    return dict(names=names, items=list(map(_literal, values)))


def _mapping(
    body: scalar.ScalarExpr,
    left: dict[str, Any],
    right: dict[str, Any] | None = None,
    *,
    arg: scalar.ScalarExpr | None = None,
    **inputs: int,
) -> dict[str, Any]:
    """Supply the strict argument separately from the deferred expression."""
    return dict(
        body=examples._formula(body),
        left=left,
        right=right,
        arg=examples._formula(examples._constant(0) if arg is None else arg),
        inputs=inputs,
    )


def test_empty_map_invented_failure() -> None:
    """A division inside the body has zero applications on empty inputs."""
    bad = scalar.Div(left=examples._constant(1), right=examples._constant(0))
    empty = _series()
    zero = dict(names=None, items=[], count=[0, 1])
    assert _run(
        _mapping(bad, empty),
        _mapping(bad, empty, empty),
        _mapping(examples._constant(1), empty, arg=bad),
        driver="CheckMapping.lean",
    ) == [zero, zero, None]


def test_empty_map_unbound_capture() -> None:
    """Check missing and nonfinite captures, arity and malformed syntax early."""
    empty = _series()
    missing = scalar.ScalarInput(binding="scale")
    hidden = scalar.Mul(left=examples._constant(0), right=missing)
    malformed = _mapping(examples._constant(1), empty)
    malformed["body"]["expression"]["op"] = "unknown"
    cases = [
        _mapping(hidden, empty),
        _mapping(hidden, empty, empty),
        _mapping(hidden, empty, scale=0x7F800000),
        _mapping(scalar.ScalarInput(binding="y"), empty),
        malformed,
    ]
    assert _run(*cases, driver="CheckMapping.lean") == [None] * len(cases)


def test_ignored_applied_failure() -> None:
    """A bad singleton, later divisor or ignored source invalidates count."""
    one = examples._constant(1)
    bad = scalar.Div(left=one, right=examples._constant(0))
    first = _series(Fraction(1))
    both = _series(Fraction(1), Fraction(0))
    ignored = dict(names=None, items=[examples._formula(bad)])
    assert (
        _run(
            _mapping(bad, first),
            _mapping(scalar.Div(left=one, right=scalar.ScalarInput(binding="x")), both),
            _mapping(
                scalar.Div(left=one, right=scalar.ScalarInput(binding="y")), both, both
            ),
            _mapping(one, first, ignored),
            driver="CheckMapping.lean",
        )
        == [None] * 4
    )


def test_mapping_expansions() -> None:
    """Compare repeated uses, local order, strict k and binary32 scale with Fraction."""
    a, b = Fraction(2, 3), Fraction(-5, 7)
    names = ["west", "east"]
    xs, ys = _series(a, b, names=names), _series(b, a, names=names)
    x, y = scalar.ScalarInput(binding="x"), scalar.ScalarInput(binding="y")
    square = scalar.Mul(left=x, right=x)
    shift = scalar.Add(left=scalar.ScalarInput(binding="k"), right=square)
    scaled = scalar.Mul(left=scalar.ScalarInput(binding="scale"), right=shift)
    assert _run(
        _mapping(scaled, xs, arg=examples._constant(1, 3), scale=0x3FC00000),
        _mapping(scalar.Sub(left=x, right=y), xs, ys),
        driver="CheckMapping.lean",
    ) == [
        dict(
            names=names,
            items=[_ratio(Fraction(3, 2) * (Fraction(1, 3) + q * q)) for q in (a, b)],
            count=[2, 1],
        ),
        dict(names=names, items=[_ratio(a - b), _ratio(b - a)], count=[2, 1]),
    ]


def test_zip_alignment() -> None:
    """Even a constant body must reject truncation, relabeling and bad widths."""
    one = examples._constant(1)
    a = Fraction(1)
    names = ["west", "east"]
    xs = _series(a, a, names=names)
    cases = [
        _mapping(one, _series(a), _series()),
        _mapping(one, _series(), _series(a)),
        _mapping(one, xs, _series(a, a, names=names[::-1])),
        _mapping(one, xs, _series(a, a)),
        _mapping(one, _series(names=[]), _series()),
        _mapping(one, _series(a, names=names)),
        _mapping(one, _series(a, a, names=["x", "x"])),
    ]
    assert _run(*cases, driver="CheckMapping.lean") == [None] * len(cases)


def _sample(*values: Fraction) -> dict[str, Any]:
    """Request independent mean and variance verdicts for exact observations."""
    return dict(statistics=True, axis=None, items=list(map(_literal, values)))


def test_exact_statistics() -> None:
    """Compare both means with an independent exact population calculation."""
    huge = Fraction(2**80)
    samples = [
        [Fraction(-5, 7)],
        [Fraction(1), Fraction(2), Fraction(3)],
        [Fraction(-2, 3), Fraction(4, 5), Fraction(-2, 3), Fraction(0)],
        [huge, huge + 1],
    ]
    expected = []
    for xs in samples:
        center = sum(xs, Fraction(0)) / len(xs)
        variance = sum(((x - center) ** 2 for x in xs), Fraction(0)) / len(xs)
        expected.append([_ratio(center), _ratio(variance)])
    assert _run(*(_sample(*xs) for xs in samples)) == expected


def test_integer_powers() -> None:
    """Check reciprocals, signs, zero to zero and positive powers."""
    bases = [Fraction(-2, 3), Fraction(0), Fraction(5, 7)]
    cases = [(x, k) for x in bases for k in range(-4, 5)]
    fixtures = [dict(base=_literal(x), exponent=k) for x, k in cases]
    assert _run(*fixtures) == [
        None if x == 0 and k < 0 else _ratio(x**k) for x, k in cases
    ]


def test_coordinate_mean() -> None:
    """Divide by three observations across two coordinates and preserve labels."""
    names = ["west", "east"]
    rows = [
        dict(names=names, cells=[_literal(Fraction(x)), _literal(Fraction(y))])
        for x, y in [(2, -3), (5, 4), (0, -2)]
    ]
    swapped = dict(rows[0], names=names[::-1])
    assert _run(
        dict(statistics=True, axis=names, items=rows),
        dict(statistics=True, axis=names, items=[swapped]),
        dict(statistics=True, axis=names, items=[]),
        dict(statistics=True, axis=[], items=[]),
        dict(statistics=True, axis=[], items=[dict(names=[], cells=[])]),
    ) == [[["west", [7, 3]], ["east", [-1, 3]]], None, None, None, []]


def test_bad_domain() -> None:
    """Reject empty samples, undefined members and invalid power domains."""
    one, zero = examples._constant(1), examples._constant(0)
    bad = examples._formula(scalar.Div(left=one, right=zero))
    sample = _sample(Fraction(1))
    sample["items"].append(bad)
    assert _run(
        _sample(),
        sample,
        dict(base=bad, exponent=0),
        dict(base=examples._formula(zero), exponent=-1),
    ) == [[None, None], [None, None], None, None]


def test_exact_geometry() -> None:
    """Compare every prefix, including width zero, with exact rational sums."""
    names = ["west", "east", "north"]
    left = [Fraction(2), Fraction(-3), Fraction(1, 3)]
    right = [Fraction(5), Fraction(4), Fraction(-2, 7)]
    fixtures, expected = [], []
    for width in range(len(names) + 1):
        axis = names[:width]
        rows = [
            dict(names=axis, cells=list(map(_literal, xs[:width])))
            for xs in (left, right)
        ]
        fixtures.append(dict(geometry=True, axis=axis, items=rows))
        pairs = list(zip(left[:width], right[:width], strict=True))
        dot = sum((u * v for u, v in pairs), Fraction(0))
        squared = sum(((u - v) ** 2 for u, v in pairs), Fraction(0))
        expected.append([_ratio(dot), _ratio(squared)])
    assert _run(*fixtures) == expected


def test_geometry_domain() -> None:
    """Reject reordered labels, missing cells and failures on either side of zero."""
    axis = ["west", "east"]
    zero = examples._constant(0)
    z = examples._formula(zero)
    bad = examples._formula(scalar.Div(left=examples._constant(1), right=zero))
    valid = dict(names=axis, cells=[z, z])
    invalid = [
        dict(names=axis[::-1], cells=[z, z]),
        dict(names=["west", "west"], cells=[z, z]),
        dict(names=axis, cells=[z]),
        dict(names=axis, cells=[z, bad]),
    ]
    trials = [
        dict(geometry=True, axis=axis, items=pair)
        for row in invalid
        for pair in ([valid, row], [row, valid])
    ]
    assert _run(*trials) == [[None, None]] * len(trials)


def test_decoded_geometry() -> None:
    """Read one nested v2 formula and compare both results with exact fractions."""
    axis = ["west", "east"]
    left = dict(
        op="tabulate",
        axis=axis,
        cells=[_literal(Fraction(x))["expression"] for x in (2, -3)],
    )
    right = dict(
        op="tabulate",
        axis=axis,
        cells=[_literal(Fraction(x))["expression"] for x in (5, 4)],
    )
    empty = dict(op="tabulate", axis=[], cells=[])
    half = _literal(Fraction(1, 2))["expression"]
    nested = dict(left, cells=[dict(op="add", left=half, right=half), half])
    docs = [
        dict(version=2, expression=dict(op=op, left=u, right=v))
        for u, v in [(left, right), (empty, empty), (nested, right)]
        for op in ["dot", "squaredDistance"]
    ]
    assert _run(*docs, driver="CheckGeometry.lean") == [
        [-2, 1],
        [58, 1],
        [0, 1],
        [0, 1],
        [7, 1],
        [113, 4],
    ]


def test_geometry_wire_domain() -> None:
    """Reject ambiguous or malformed trees before evaluating either operand."""
    zero = _literal(Fraction(0))["expression"]
    row = dict(op="tabulate", axis=["west", "east"], cells=[zero, zero])
    pair = dict(op="dot", left=row, right=row)
    doc = dict(version=2, expression=pair)
    invalid: list[dict[str, Any]] = [
        dict(doc, version=1),
        dict(doc, version=2.0),
        dict(doc, version=2.5),
        dict(doc, extra=True),
        dict(doc, expression=dict(pair, op="unknown")),
        dict(doc, expression=dict(pair, extra=True)),
    ]
    for bad in [
        dict(row, axis=["east", "west"]),
        dict(row, axis=["west", "west"]),
        dict(row, cells=[zero]),
        dict(row, extra=True),
        dict(row, cells=[zero, dict(zero, extra=True)]),
        dict(row, cells=[zero, _literal(Fraction(0))]),
    ]:
        invalid.extend(
            dict(doc, expression=dict(pair, **{side: bad}))
            for side in ("left", "right")
        )
    failed = dict(row, cells=[zero, dict(op="div", left=zero, right=zero)])
    undefined = [
        dict(doc, expression=dict(pair, **{side: failed})) for side in ("left", "right")
    ]
    assert (
        _run(*invalid, *undefined, driver="CheckGeometry.lean")
        == ["invalid"] * len(invalid) + ["undefined"] * 2
    )


def test_geometry_depth() -> None:
    """Charge one level each for the dot, tabulation and initial scalar."""
    zero = _literal(Fraction(0))["expression"]
    cell = zero
    for _ in range(61):
        cell = dict(op="add", left=cell, right=zero)
    row = dict(op="tabulate", axis=["x"], cells=[cell])
    deeper = dict(row, cells=[dict(op="add", left=zero, right=cell)])
    duplicate = dict(row, axis=["x", "x"], cells=[zero, zero])
    docs = [
        dict(version=2, expression=dict(op="dot", left=u, right=v))
        for u, v in [(row, row), (row, deeper), (deeper, row), (duplicate, duplicate)]
    ]
    assert _run(*docs, driver="CheckGeometry.lean") == [
        [0, 1],
        "invalid",
        "invalid",
        "invalid",
    ]


def _coordinates(*values: int, names: tuple[str, ...] = ()) -> dict[str, Any]:
    """Build a sequence that retains the ordered names of its vector."""
    cells = [_literal(Fraction(v))["expression"] for v in values]
    return dict(op="coordinates", vector=dict(op="tabulate", axis=names, cells=cells))


def _reduce_docs(*sources: dict[str, Any], op: str = "count") -> list[Any]:
    """Send one complete v2 document per source to the Lean reader."""
    docs = [dict(version=2, expression=dict(op=op, source=s)) for s in sources]
    return _run(*docs, driver="CheckSeries.lean")


def test_nested_series() -> None:
    """Compare the expanded squared distance with the named geometry operation."""
    axis = ("west", "east")
    u = _coordinates(2, -3, names=axis)
    v = _coordinates(5, 4, names=axis)
    x = dict(op="scalarInput", binding="x")
    y = dict(op="scalarInput", binding="y")
    delta = dict(op="zipWith", left=u, right=v, body=dict(op="sub", left=x, right=y))
    squares = dict(op="map", source=delta, body=dict(op="mul", left=x, right=x))
    direct = dict(op="squaredDistance", left=u["vector"], right=v["vector"])
    named = _run(dict(version=2, expression=direct), driver="CheckGeometry.lean")
    ops = ["sum", "product", "count", "mean", "populationVariance"]
    docs = [dict(version=2, expression=dict(op=op, source=squares)) for op in ops]
    answers = _run(*docs, driver="CheckSeries.lean")
    assert answers[:1] == named == [[58, 1]]
    assert answers[1:] == [[441, 1], [2, 1], [29, 1], [400, 1]]
    assert _reduce_docs(delta, op="sum") == [[-10, 1]]


def test_series_strictness() -> None:
    """Check names on empty inputs and apply arithmetic only to actual members."""
    empty = _coordinates()
    zero = _literal(Fraction(0))["expression"]
    bad = dict(op="div", left=zero, right=zero)
    mapped = dict(op="map", source=empty, body=bad)
    missing = dict(op="scalarInput", binding="missing")
    cases = [
        mapped,
        dict(mapped, source=_coordinates(1, names=("x",))),
        dict(mapped, body=missing),
        dict(mapped, body=dict(bad, extra=True)),
        dict(
            op="map",
            source=dict(mapped, source=_coordinates(0, names=("x",))),
            body=zero,
        ),
    ]
    assert _reduce_docs(*cases) == [
        [0, 1],
        "undefined",
        "undefined",
        "invalid",
        "undefined",
    ]
    docs = [
        dict(version=2, expression=dict(op=op, source=mapped))
        for op in ["sum", "product", "mean", "populationVariance"]
    ]
    assert _run(*docs, driver="CheckSeries.lean") == [
        [0, 1],
        [1, 1],
        "undefined",
        "undefined",
    ]


def test_series_alignment() -> None:
    """Reject conflicting labels through a map even when all values are zero."""
    row = _coordinates(0, 0, names=("west", "east"))
    zero = _literal(Fraction(0))["expression"]
    left = dict(op="map", source=row, body=zero)
    pair = dict(op="zipWith", left=left, right=row, body=zero)
    assert (
        _reduce_docs(
            pair,
            dict(pair, right=_coordinates(0, 0, names=("east", "west"))),
            dict(pair, right=_coordinates(0, names=("west",))),
            dict(pair, right=_coordinates(0, 0, names=("west", "west"))),
            dict(pair, extra=True),
            dict(left, source=dict(row, extra=True)),
            dict(left, body=row),
        )
        == [[2, 1]] + ["invalid"] * 6
    )


def test_series_depth() -> None:
    """Budget one level per map in addition to count, coordinates and tabulate."""
    source = _coordinates()
    zero = _literal(Fraction(0))["expression"]
    for _ in range(61):
        source = dict(op="map", source=source, body=zero)
    deeper = dict(op="map", source=source, body=zero)
    assert _reduce_docs(source, deeper) == [[0, 1], "invalid"]


def test_series_document() -> None:
    """Check the shared v2 envelope, exact division and empty zip bodies."""
    xs = _coordinates(1, 2, names=("west", "east"))
    mean = dict(op="mean", source=xs)
    doc = dict(version=2, expression=mean)
    assert (
        _run(
            doc,
            dict(doc, version=1),
            dict(doc, version=2.0),
            dict(doc, extra=True),
            dict(doc, expression=dict(mean, extra=True)),
            dict(doc, expression=dict(mean, op="unknown")),
            driver="CheckSeries.lean",
        )
        == [[3, 2]] + ["invalid"] * 5
    )
    empty = _coordinates()
    zero = _literal(Fraction(0))["expression"]
    body = dict(op="div", left=zero, right=zero)
    pair = dict(op="zipWith", left=empty, right=empty, body=body)
    missing = dict(op="scalarInput", binding="absent")
    assert _reduce_docs(pair, dict(pair, body=missing)) == [[0, 1], "undefined"]
