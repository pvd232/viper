"""Check the Python return-expression boundary through the pinned Lean compiler."""

import json
from dataclasses import replace
from fractions import Fraction
from pathlib import Path

import pytest

from viper import _portable_checker, metrics
from viper import _subprocess as subprocess

LEAN = Path(__file__).resolve().parents[1] / "lean"


@pytest.fixture(scope="module", autouse=True)
def checker() -> None:
    """Each integration shard can start with an empty Lake build directory."""
    subprocess.run(["lake", "build", "verifyPortableOutput"], cwd=LEAN, check=True)


def test_checked_rational_frontend(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exercise source, kernel proof, sealed IR and exact execution together."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "viper.toml").write_text("[workspace]\nschema_version = 2\n")
    root = tmp_path / "lean"
    root.mkdir()
    (root / "lean-toolchain").write_text((LEAN / "lean-toolchain").read_text())
    (root / "lakefile.toml").write_text(
        'name = "localSpec"\n[[lean_lib]]\nname = "Local"\n'
    )
    (root / "lake-manifest.json").write_text(
        '{"version":"1.1.0","packagesDir":".lake/packages","packages":[],'
        '"name":"localSpec","lakeDir":".lake"}'
    )
    (root / "Local.lean").write_text(
        "def Local.rate (x y : Rat) : Option Rat :=\n"
        "  if y - 1 = 0 then none else some (-(x + 3) * 2 / (y - 1))\n"
        "def Local.zero (_x : Rat) : Option Rat := some 0\n"
    )
    spec = metrics.RationalSpec(root, "Local", "Local.rate", ("x", "y"), "")
    spec = replace(spec, sha256=spec.fingerprint())

    @metrics.metric(specification=spec)
    def rate(x, y):
        """The seven Python constructors in one expression."""
        return -(x + 3) * 2 / (y - 1)

    @metrics.metric(specification=spec)
    def other(x, y):
        return -(x + 3) * 2 / (y + 1)

    @metrics.metric(specification=spec)
    def inexact(x, y):
        return x + (1 / (3 - 1)) * y

    zero = replace(spec, definition="Local.zero", inputs=("x",))

    @metrics.metric(specification=replace(zero, sha256=zero.fingerprint()))
    def smaller_domain(x):
        return 0 / x

    plan = metrics.compile(rate)
    assert isinstance(plan, metrics.RationalPlan)
    assert "PythonScalar.lower_correct" in plan.proof
    assert set(json.loads(plan.packet)) == {"inputs", "scalar"}
    assert plan.evaluate(2, 1) is None
    result = metrics.load(metrics.evaluate(plan, Fraction(1, 3), 3))
    assert result.exact("value") == Fraction(-10, 3)
    with pytest.raises(ValueError, match="could not prove equality"):
        metrics.compile(other)
    # Same values where both are defined, but the extra division excludes x = 0.
    with pytest.raises(ValueError, match="could not prove equality"):
        metrics.compile(smaller_domain)
    with pytest.raises(ValueError, match="literal division"):
        metrics.compile(inexact)


def test_rational_syntax_boundary() -> None:
    """Check promotion, strict failure, operand order and invalid wire forms."""
    x = ["Name", "x"]
    one = ["Constant", "1"]
    difference = ["BinOp", "Sub", x, x]

    def compile_tree(tree):
        reply, _ = _portable_checker.specification(
            {"inputs": ["x"], "python": tree}, rational=True
        )
        assert isinstance(reply, dict)
        return reply["scalar"]

    # A whole-valued Fraction still selects exact true division.
    half = ["BinOp", "Div", one, ["BinOp", "Add", difference, ["Constant", "2"]]]
    undefined = ["BinOp", "Mult", ["Constant", "0"], ["BinOp", "Div", one, difference]]
    for tree, expected in ((half, ["1", "2"]), (undefined, None)):
        packet = dict(inputs=["x"], scalar=compile_tree(tree), values=[["7", "3"]])
        value, _ = _portable_checker.specification(packet, rational=True)
        if expected is None:
            assert value is None
        else:
            assert isinstance(value, list) and value[:2] == expected

    for invalid in (
        ["Name", "other"],
        ["Constant", "01"],
        ["Constant", True],
        ["UnaryOp", "UAdd", x],
        ["BinOp", "Pow", x, one],
        ["BinOp", "Add", x, one, one],
        ["BinOp", "Div", one, ["UnaryOp", "USub", one]],
        ["Call", "abs", x],
    ):
        with pytest.raises(ValueError):
            compile_tree(invalid)

    deepest: list[object] = ["Name", "x"]
    for _ in range(63):
        deepest = ["UnaryOp", "USub", deepest]
    compile_tree(deepest)
    with pytest.raises(ValueError, match="depth limit"):
        compile_tree(["UnaryOp", "USub", deepest])
    with pytest.raises(ValueError, match="ambiguous"):
        _portable_checker.specification(
            dict(inputs=["x"], python=x, scalar=compile_tree(x)), rational=True
        )
