"""Check the generated Python boundary for the two portable Lean examples."""

import json
from pathlib import Path

import pytest
from pydantic import TypeAdapter, ValidationError

from tests import _compiler as portable
from tests._documentation import ROOT, python_blocks
from viper._portable_expression import (
    EXPRESSION_VERSION,
    Binary,
    Dot,
    Input,
    Mean,
    ScalarExpr,
    Scale,
    VectorExpr,
    VectorSub,
)
from viper._portable_types import Rational

AXIS = ("x", "y")
SCALAR = TypeAdapter(ScalarExpr)
VECTOR = TypeAdapter(VectorExpr)


def test_constructor_partition_and_schema() -> None:
    """Every constructor must decode through exactly its Lean result shape."""
    path = Path(__file__).parent / "golden" / "portable_expression_v1.json"
    schema = json.loads(path.read_bytes())
    assert schema["version"] == EXPRESSION_VERSION == 1
    for shape, adapter in (("vector", VECTOR), ("scalar", SCALAR)):
        document = adapter.json_schema()
        tags = document["discriminator"]["mapping"]
        assert set(tags) == {
            op["op"] for op in schema["operations"] if op["result"] == shape
        }
        for model in document["$defs"].values():
            assert model["additionalProperties"] is False
            for field in model["properties"].values():
                assert field["description"]


@pytest.mark.documentation(("docs/reference/lean-python.md", "python", (0,)))
def test_portable_vector_builders() -> None:
    """Build the documented formula and check each argument against the Lean model."""
    document = ROOT / "docs/reference/lean-python.md"
    program = python_blocks(document.read_text())[0]
    namespace: dict[str, object] = {}
    exec(compile(program, str(document), "exec"), namespace)

    formula = namespace["formula"]
    assert isinstance(formula, bytes)
    assert json.loads(formula) == {
        "version": 2,
        "expression": {
            "op": "squaredDistance",
            "left": {
                "op": "mean",
                "source": {"op": "select", "binding": "A", "positions": [4, 9, 12]},
            },
            "right": {"op": "vectorInput", "axis": list(AXIS), "binding": "b"},
        },
    }


def test_frozen_v1_builders() -> None:
    """Keep the same distance readable through the historical V1 adapter."""
    mean = Mean(collection_name="A", axis=AXIS, expected_positions=(4, 9, 12))
    delta = VectorSub(left=mean, right=Input(role="b", axis=AXIS))
    expected = Dot(left=delta, right=delta)
    difference = portable.vsub(
        portable.mean("A", AXIS, (4, 9, 12)), portable.input("b", AXIS)
    )
    actual = portable.dot(difference, difference)
    assert actual == expected
    assert SCALAR.validate_json(SCALAR.dump_json(actual)) == expected


def test_portable_vector_arguments() -> None:
    """Reject reversed columns and repeated rows before the metric can run."""
    a = portable.input("a", AXIS)
    b = portable.input("b", AXIS[::-1])
    with pytest.raises(ValidationError, match="vector axes differ"):
        portable.vsub(a, b)
    with pytest.raises(ValidationError, match="vector axes differ"):
        portable.dot(a, b)
    with pytest.raises(ValidationError, match="duplicate source position"):
        portable.mean("A", AXIS, (4, 4, 12))


def test_squared_distance() -> None:
    """Preserve both occurrences of the vector difference and its inferred axis."""
    a = Input(role="a", axis=AXIS)
    b = Input(role="b", axis=AXIS)
    diff = VectorSub(left=a, right=b)
    distance = Dot(left=diff, right=diff)
    encoded = SCALAR.dump_json(distance)
    assert SCALAR.validate_json(encoded) == distance
    assert diff.axis == AXIS
    assert json.loads(encoded)["left"] == {
        "op": "vsub",
        "left": {"op": "input", "role": "a", "axis": ["x", "y"]},
        "right": {"op": "input", "role": "b", "axis": ["x", "y"]},
    }
    with pytest.raises(TypeError, match="truth value"):
        bool(distance)


def restart_separation(
    a: VectorExpr,
    b: VectorExpr,
    c: VectorExpr,
    d: VectorExpr,
) -> ScalarExpr:
    """Compare the average score of matching pairs with that of crossed pairs."""
    # Pair a with c and b with d.
    matching = portable.add(portable.dot(a, c), portable.dot(b, d))

    # Swap c and d to score the alternative pairing.
    crossed = portable.add(portable.dot(a, d), portable.dot(b, c))

    # Each sum contains two scores, so halve their difference.
    half = portable.Rational(numerator=1, denominator=2)
    return portable.scale(half, portable.sub(matching, crossed))


def test_restart_separation() -> None:
    """Round-trip the expanded Lean expression with an exact half and ordered rows."""
    a = Mean(collection_name="A", axis=AXIS, expected_positions=(4, 9, 12))
    b = Input(role="B", axis=AXIS)
    c = Input(role="C", axis=AXIS)
    d = Input(role="D", axis=AXIS)
    corresponding = Binary(
        op="add", left=Dot(left=a, right=c), right=Dot(left=b, right=d)
    )
    crossed = Binary(op="add", left=Dot(left=a, right=d), right=Dot(left=b, right=c))
    score = Scale(
        factor=Rational(numerator=1, denominator=2),
        operand=Binary(op="sub", left=corresponding, right=crossed),
    )
    # Construct the same formula through the public Python API.
    actual = restart_separation(a, b, c, d)

    # Compare every operation, argument and constant.
    assert actual == score

    # Verify that serialization preserves the authored expression.
    encoded = SCALAR.dump_json(actual)

    assert SCALAR.validate_json(encoded) == score
    tree = json.loads(encoded)
    assert tree["factor"] == {"numerator": 1, "denominator": 2}
    assert tree["operand"]["left"]["left"]["left"]["expected_positions"] == [4, 9, 12]
    tree["factor"]["numerator"] = 3
    assert SCALAR.validate_json(json.dumps(tree)) != score


@pytest.mark.parametrize("op", ["vsub", "dot"])
def test_shared_axis(op: str) -> None:
    """Reject swapped coordinates and attempts to supply an implicit Lean index."""
    left = Input(role="x", axis=AXIS)
    right = Input(role="y", axis=AXIS[::-1])
    adapter = VECTOR if op == "vsub" else SCALAR
    with pytest.raises(ValidationError, match="vector axes differ"):
        adapter.validate_python({"op": op, "left": left, "right": right})
    with pytest.raises(ValidationError, match="extra_forbidden"):
        adapter.validate_python({"op": op, "left": left, "right": left, "axis": AXIS})


@pytest.mark.parametrize("positions", [(), (4, 4), (-1,), (True,), (1.5,)])
def test_invalid_mean(positions: tuple[object, ...]) -> None:
    """Require nonempty, distinct natural positions without coercion."""
    with pytest.raises(ValidationError):
        Mean.model_validate(
            {"collection_name": "A", "axis": AXIS, "expected_positions": positions}
        )


@pytest.mark.parametrize(
    "terms", [(1, 0), (1, -2), (2, 4), (0, 2), (True, 2), (0.5, 1)]
)
def test_invalid_rational(terms: tuple[object, object]) -> None:
    """Reject ambiguous or inexact spellings of a rational multiplier."""
    with pytest.raises(ValidationError):
        Rational.model_validate({"numerator": terms[0], "denominator": terms[1]})


def test_invalid_operations() -> None:
    """Reject unknown tags, mismatched operand shapes and missing roles."""
    a = Input(role="a", axis=AXIS)
    with pytest.raises(ValidationError, match="union_tag_invalid"):
        SCALAR.validate_python({"op": "sqrt", "operand": a})
    with pytest.raises(ValidationError):
        SCALAR.validate_python({"op": "add", "left": a, "right": a})
    with pytest.raises(ValidationError):
        Input(role="", axis=AXIS)
