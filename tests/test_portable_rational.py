"""Compare the generated scalar model with Lean and an independent Fraction oracle."""

import json
import struct
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest
from pydantic import TypeAdapter, ValidationError

from tests import test_portable_verification as legacy
from viper import _portable_tree as tree
from viper import _subprocess as subprocess
from viper._portable_types import Rational

checker = legacy.checker
request_data = legacy.request_data
MODEL = TypeAdapter(tree.Node)


def _constant(numerator: int, denominator: int = 1) -> tree.Constant:
    """Build a canonical literal through the generated Python model."""
    return tree.Constant(value=Rational(numerator=numerator, denominator=denominator))


def _formula(expr: tree.Node) -> dict[str, Any]:
    """Round-trip the generated model before passing its fields to Lean."""
    wire = MODEL.dump_json(expr)
    assert MODEL.validate_json(wire) == expr
    return {"version": tree.EXPRESSION_VERSION, "expression": json.loads(wire)}


@pytest.fixture(scope="module", autouse=True)
def _build() -> None:
    """Compile the same v2 decoder used by the fixture interpreter."""
    subprocess.run(
        ["lake", "-q", "build", "Portable.RationalDecoder"], cwd=legacy.LEAN, check=True
    )


def _run(formulas: list[dict[str, Any]], **inputs: int) -> list[Any]:
    """Keep test bindings outside the formula and require a verdict per case."""
    fixtures = [{"formula": f, "inputs": inputs} for f in formulas]
    return legacy.run_lean_reader("CheckRational.lean", fixtures)


def _answer(value: Fraction) -> dict[str, Any]:
    """Compare the rational, strict sign and single binary64 rounding separately."""
    return {
        "numerator": value.numerator,
        "denominator": value.denominator,
        "bits": int.from_bytes(struct.pack(">d", float(value)), "big"),
        "negative": value < 0,
    }


def test_read_v1_and_v2(checker: Path, tmp_path: Path, request_data) -> None:
    """Preserve the existing five-field fixture and evaluate a literal-only formula."""
    expected = json.loads(
        subprocess.run([checker], capture_output=True, check=True).stdout
    )
    legacy._check(checker, tmp_path, request_data, expected["results"], 0)
    total = tree.Binary(op="add", left=_constant(1, 3), right=_constant(1, 6))
    formula = tree.Binary(op="mul", left=total, right=_constant(2))
    assert _run([_formula(formula)]) == [_answer(Fraction(1))]


def test_wrong_version() -> None:
    """Reject a v2 constant sent as v1, an unknown version, a vector or extra keys."""
    valid = _formula(_constant(1))
    vector = dict(op="input", role="x", axis=["a"])
    invalid = [
        dict(valid, version=1),
        dict(valid, version=3),
        dict(valid, extra=0),
        dict(valid, expression=vector),
        dict(valid, expression={"op": "new"}),
        dict(valid, expression={"op": "scalarInput", "binding": ""}),
        dict(valid, expression=dict(valid["expression"], axis=[])),
    ]
    assert _run(invalid) == ["invalid"] * len(invalid)


def test_invalid_fraction() -> None:
    """Both languages reject unreduced, nonpositive and malformed fractions."""
    invalid = []
    for n, d in [(2, 4), (0, 2), (1, 0), (1, -2), (True, 1), (0.5, 1)]:
        node = {"op": "literal", "value": {"numerator": n, "denominator": d}}
        with pytest.raises(ValidationError):
            MODEL.validate_json(json.dumps(node))
        invalid.append({"version": 2, "expression": node})
    assert _run(invalid) == ["invalid"] * len(invalid)


def test_zero_divisor() -> None:
    """A zero multiplier cannot erase a quotient outside its domain."""
    zero = _constant(0)
    bad = tree.Binary(op="div", left=_constant(1), right=zero)
    formulas = [
        bad,
        tree.Binary(op="div", left=zero, right=zero),
        tree.Binary(op="mul", left=zero, right=bad),
        tree.Binary(op="mul", left=bad, right=zero),
    ]
    assert _run([_formula(f) for f in formulas]) == ["undefined"] * len(formulas)


def test_signed_scalar_inputs() -> None:
    """Check subtraction and nonconstant division at the supplied binary32 value."""
    x = tree.ScalarInput(binding="x")
    formula = tree.Binary(
        op="div", left=tree.Binary(op="sub", left=x, right=_constant(1, 2)), right=x
    )
    assert _run([_formula(formula)], x=0xBF800000) == [_answer(Fraction(3, 2))]
    assert _run([_formula(formula)], x=0x80000000) == ["undefined"]
    assert _run([_formula(x)], x=1) == [_answer(Fraction(1, 2**149))]


def test_missing_or_invalid_input() -> None:
    """Missing names, infinities, NaNs and oversized words cannot produce values."""
    x = _formula(tree.ScalarInput(binding="x"))
    assert _run([x]) == ["undefined"]
    for bits in (0x7F800000, 0x7FC00001, 2**32):
        assert _run([x], x=bits) == ["undefined"]


def test_exact_sign_survives_underflow() -> None:
    """Distinguish a tiny negative value from a tie after both round to zero."""
    values = [Fraction(n, 2**1076) for n in (-1, 0, 1)]
    formulas = [_formula(_constant(q.numerator, q.denominator)) for q in values]
    observed = _run(formulas)
    assert observed == [_answer(q) for q in values]
    assert [item["bits"] for item in observed] == [2**63, 0, 0]
    assert [item["negative"] for item in observed] == [True, False, False]


def test_scalar_schema() -> None:
    """Require every reflected scalar constructor and its documented fields."""
    path = Path(__file__).parent / "golden/portable_scalar_v2.json"
    described = json.loads(path.read_bytes())
    generated = MODEL.json_schema()
    assert described["version"] == tree.EXPRESSION_VERSION == 2
    mapping = generated["discriminator"]["mapping"]
    for operation in described["operations"]:
        tag = operation["op"]
        model = generated["$defs"][mapping[tag].split("/")[-1]]
        assert list(model["properties"]) == [
            "op",
            *(name for name, _ in operation["fields"]),
        ]
    for model in generated["$defs"].values():
        assert not model["additionalProperties"]
        assert all(f["description"] for f in model["properties"].values())


def test_original_tree_roundtrip() -> None:
    """Use unequal operands so a reversed subtraction or division changes the value."""
    x = tree.ScalarInput(binding="x")
    difference = tree.Binary(op="sub", left=x, right=_constant(1, 3))
    total = tree.Binary(op="add", left=x, right=_constant(1, 2))
    product = tree.Binary(op="mul", left=difference, right=total)
    quotient = tree.Binary(op="div", left=product, right=_constant(-3, 4))
    # x = 2. The exact result is (5/3 * 5/2) / (-3/4).
    assert _run([_formula(quotient)], x=0x40000000) == [_answer(Fraction(-50, 9))]


def test_formula_depth() -> None:
    """Depth 64 is admissible on either side. A 65th level must be rejected."""
    one = _constant(1)
    left: tree.Node = one
    right: tree.Node = one
    for _ in range(63):
        left = tree.Binary(op="add", left=left, right=one)
        right = tree.Binary(op="add", left=one, right=right)
    too_deep = tree.Binary(op="add", left=left, right=one)
    result = _answer(Fraction(64))
    assert _run([_formula(t) for t in (left, right, too_deep)]) == [
        result,
        result,
        "invalid",
    ]


def test_nested_malformed_expression() -> None:
    """A zero factor cannot hide extra fields, a missing child or a bad fraction."""
    valid = _formula(_constant(1))["expression"]
    invalid = [
        dict(valid, value={"numerator": 0, "denominator": 3}),
        dict(valid, ignored="extra field"),
        {"op": "div", "left": valid},
        {"op": "power", "left": valid, "right": valid},
    ]
    zero = _formula(_constant(0))["expression"]
    documents = [
        {"version": 2, "expression": {"op": "mul", "left": zero, "right": node}}
        for node in invalid
    ]
    assert _run(documents) == ["invalid"] * len(documents)
