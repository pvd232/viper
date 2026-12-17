"""Exercise recursive v2 formulas against the compiled artifact checker."""

import json
import struct
from fractions import Fraction
from pathlib import Path

import pytest
from pydantic import TypeAdapter, ValidationError

from tests import test_portable_projection as sources
from viper import _portable_scalar_inputs as inputs
from viper import _portable_tree as tree
from viper import _subprocess as subprocess
from viper._cloud import canonical_json_bytes
from viper._file_identity import identify_path
from viper._portable_projection import Selection
from viper._portable_scalar import Constant, ScalarInput
from viper._portable_types import Rational
from viper.evidence import VerificationError
from viper.references import FileIdentity

checker = sources.checker


def _q(n: int) -> Constant:
    """Build a reduced integer literal."""
    return Constant(value=Rational(numerator=n, denominator=1))


def _run(binary: Path, root: tree.Node, *names: str) -> tuple[int, bool]:
    """Authorize one matrix independently of the requested positions."""
    pin, data = sources._fixture(binary, tensor=False) if names else (None, None)
    selection = Selection(restart=0, keys=(4, 9, 12))
    plan = inputs.ExpressionPlan(
        version=2,
        expression=root,
        source=pin,
        checker=identify_path(binary)[0],
        bindings=tuple(
            inputs.SourceBinding(name=n, selection=selection) for n in names
        ),
    )
    wire = canonical_json_bytes(plan)
    return inputs.evaluate(
        wire,
        expected=FileIdentity.from_bytes(wire),
        binary=binary,
        artifact=data,
        inventory=sources.INVENTORY if names else None,
    )


def test_nested_geometry(checker: Path) -> None:
    """Recover the second squared coordinate after two overlapping means."""
    a = tree.Select(binding="bank", positions=(2, 0))
    b = tree.Select(binding="bank", positions=(2, 1, 0))
    gap = tree.Binary(
        op="squaredDistance",
        left=tree.Reduce(op="mean", source=a),
        right=tree.Reduce(op="mean", source=b),
    )
    scaled = tree.Binary(op="mul", left=_q(36), right=gap)
    residual = tree.Binary(op="sub", left=scaled, right=_q(1))
    assert _run(checker, residual, "bank") == (0x2D50000000000000, False)


def test_vector_body(checker: Path) -> None:
    """Use a local vector in a nested dot product, then average the scalar results."""
    xs = tree.Select(binding="A", positions=(2, 0))
    row = tree.VectorInput(binding="x", axis=("a", "b"))
    first = tree.Index(source=xs, index=0)
    dots = tree.Map(source=xs, body=tree.Binary(op="dot", left=row, right=first))
    assert _run(checker, tree.Reduce(op="mean", source=dots), "A") == (
        0x3FE0000000000000,
        False,
    )
    value = tree.Coordinate(vector=tree.Reduce(op="sum", source=xs), name="b")
    assert _run(checker, value, "A") == (0x36A0000000000000, False)


def test_nested_series(checker: Path) -> None:
    """Compose a literal vector, zip, power and population variance."""
    row = tree.Tabulate(axis=("a", "b"), cells=(_q(1), _q(3)))
    xs = tree.Coordinates(vector=row)
    x, y = ScalarInput(binding="x"), ScalarInput(binding="y")
    total = tree.ZipWith(left=xs, right=xs, body=tree.Binary(op="add", left=x, right=y))
    squares = tree.Map(source=total, body=tree.Power(base=x, exponent=2))
    # The variance of 4 and 36 is 256. Its reciprocal is 2^-8.
    variance = tree.Reduce(op="populationVariance", source=squares)
    assert _run(checker, tree.Power(base=variance, exponent=-1)) == (
        0x3F70000000000000,
        False,
    )


def test_body_domain(checker: Path) -> None:
    """Validate a body for an empty sequence and run it only on real members."""
    empty = tree.Coordinates(vector=tree.Tabulate(axis=(), cells=()))
    one = tree.Coordinates(vector=tree.Tabulate(axis=("a",), cells=(_q(1),)))
    bad = tree.Binary(op="div", left=_q(1), right=_q(0))
    count = tree.Reduce(op="count", source=tree.Map(source=empty, body=bad))
    assert _run(checker, count) == (0, False)
    with pytest.raises(VerificationError):
        _run(checker, tree.Reduce(op="count", source=tree.Map(source=one, body=bad)))
    for body in [
        ScalarInput(binding="missing"),
        tree.Coordinate(vector=_q(0), name="a"),
    ]:
        with pytest.raises(VerificationError):
            _run(
                checker,
                tree.Reduce(op="count", source=tree.Map(source=empty, body=body)),
            )


def test_tree_rejections(checker: Path) -> None:
    """Reject wrong axes, nonscalar roots, excess bindings and invalid selections."""
    left = tree.Tabulate(axis=("a", "b"), cells=(_q(1), _q(2)))
    right = tree.Tabulate(axis=("b", "a"), cells=left.cells)
    with pytest.raises(ValueError, match="duplicate coordinate"):
        tree.Tabulate(axis=("a", "a"), cells=left.cells)
    with pytest.raises(VerificationError, match="different coordinate order"):
        _run(checker, tree.Binary(op="dot", left=left, right=right))
    with pytest.raises(VerificationError, match="expected scalar"):
        _run(checker, left)
    with pytest.raises(VerificationError, match="invalid scalar bindings"):
        _run(checker, _q(1), "unused")
    for ps in [(2, 2), (2, 99)]:
        selected = tree.Select(binding="A", positions=ps)
        with pytest.raises(VerificationError, match="invalid selection"):
            _run(checker, tree.Reduce(op="count", source=selected), "A")


def test_tree_depth(checker: Path) -> None:
    """All nested operations share the same 64-level budget."""
    term: tree.Node = _q(1)
    for _ in range(63):
        term = tree.Power(base=term, exponent=1)
    assert _run(checker, term) == (0x3FF0000000000000, False)
    with pytest.raises(VerificationError, match="depth limit"):
        _run(checker, tree.Power(base=term, exponent=1))


def test_tree_schema(checker: Path) -> None:
    """Round-trip every wire tag and reject malformed records in both languages."""
    schema = json.loads(
        (Path(__file__).parent / "golden/portable_tree_v2.json").read_bytes()
    )
    model = TypeAdapter(tree.Node)
    document = model.json_schema()
    mapping = document["discriminator"]["mapping"]
    assert tree.EXPRESSION_VERSION == schema["version"] == 2
    assert set(mapping) == {op["op"] for op in schema["operations"]}
    # These are shallow syntax fixtures. Distinct operands expose a swap.
    one = _q(1).model_dump(mode="json")
    two = _q(2).model_dump(mode="json")
    sample: dict[str, object] = {
        "Rat": one["value"],
        "String": "a",
        "Node": one,
        "Int": -2,
        "Nat": 0,
        "List String": ["a", "b"],
        "List Nat": [2, 0],
        "List Node": [one, two],
    }
    good = []
    bad: list[dict[str, object]] = [{"op": "unknown"}]
    for op in schema["operations"]:
        tag = op["op"]
        fields = {
            key: two if key == "right" else sample[kind] for key, kind in op["fields"]
        }
        node = {"op": tag, **fields}
        definition = document["$defs"][mapping[tag].split("/")[-1]]
        assert not definition["additionalProperties"]
        assert definition["properties"].keys() == node.keys()
        assert all(f["description"] for f in definition["properties"].values())
        decoded = model.validate_json(json.dumps(node))
        assert json.loads(model.dump_json(decoded)) == node
        good.append(node)
        bad.append(dict(node, extra=0))
        for key in node:
            smaller = {k: v for k, v in node.items() if k != key}
            bad.extend([smaller, dict(smaller, wrong=node[key])])

    bad.extend(
        [
            dict(op="power", base=one, exponent=True),
            dict(op="index", source=one, index=-1),
            dict(op="select", binding="a", positions=[0, -1]),
        ]
    )
    for record in bad:
        with pytest.raises(ValidationError):
            model.validate_json(json.dumps(record))
    # Bypass Python validation so Lean must independently reject every mutation.
    reply = subprocess.run(
        ["lake", "env", "lean", "--run", "CheckTreeSchema.lean"],
        cwd=sources.ROOT / "lean",
        input=json.dumps(good + bad),
        text=True,
        capture_output=True,
        check=True,
        timeout=30,
    )
    assert json.loads(reply.stdout) == good + [None] * len(bad)


def test_tree_wire(checker: Path) -> None:
    """Freeze a signed, asymmetric expression independently of the generator."""
    base = tree.Binary(op="sub", left=_q(2), right=_q(4))
    power = tree.Power(base=base, exponent=-3)
    assert canonical_json_bytes(power) == (
        b'{"base":{"left":{"op":"literal","value":{"denominator":1,"numerator":2}},'
        b'"op":"sub","right":{"op":"literal","value":{"denominator":1,"numerator":4}}},'
        b'"exponent":-3,"op":"power"}\n'
    )
    # (2 - 4)^-3 = -1/8. Check both the binary64 bits and the exact sign.
    assert _run(checker, power) == (0xBFC0000000000000, True)


def test_collection_expansions(checker: Path) -> None:
    """Compare exact values, failures and rounded output for nested formulas."""
    left = tree.Tabulate(axis=("a", "b"), cells=(_q(2), _q(-3)))
    right = tree.Tabulate(axis=left.axis, cells=(_q(5), _q(4)))
    xs = tree.Coordinates(vector=left)
    ys = tree.Coordinates(vector=right)
    empty = tree.Coordinates(vector=tree.Tabulate(axis=(), cells=()))
    single = tree.Coordinates(vector=tree.Tabulate(axis=("a",), cells=(_q(2),)))
    x, y = ScalarInput(binding="x"), ScalarInput(binding="y")
    delta = tree.ZipWith(left=xs, right=ys, body=tree.Binary(op="sub", left=x, right=y))
    squares = tree.Map(source=delta, body=tree.Power(base=x, exponent=2))
    bad = tree.Binary(op="div", left=_q(1), right=_q(0))
    # The distance is (-3)^2 + (-7)^2. The two formulas must agree.
    cases: list[tuple[tree.Node, Fraction | str]] = [
        (tree.Binary(op="squaredDistance", left=left, right=right), Fraction(58)),
        (tree.Reduce(op="sum", source=squares), Fraction(58)),
        (tree.Binary(op="dot", left=left, right=right), Fraction(-2)),
        (tree.Reduce(op="mean", source=xs), Fraction(-1, 2)),
        (tree.Reduce(op="populationVariance", source=xs), Fraction(25, 4)),
        (tree.Reduce(op="populationVariance", source=single), Fraction(0)),
        (tree.Reduce(op="product", source=empty), Fraction(1)),
        (tree.Reduce(op="sum", source=empty), Fraction(0)),
        (tree.Power(base=_q(-3), exponent=-3), Fraction(-1, 27)),
        (tree.Power(base=_q(0), exponent=0), Fraction(1)),
        (tree.Power(base=_q(0), exponent=-1), "undefined"),
        (tree.Power(base=bad, exponent=0), "undefined"),
        (tree.Reduce(op="mean", source=empty), "undefined"),
        (tree.Reduce(op="populationVariance", source=empty), "undefined"),
        (tree.Reduce(op="count", source=tree.Map(source=empty, body=bad)), Fraction(0)),
        (
            tree.Reduce(op="count", source=tree.Map(source=single, body=bad)),
            "undefined",
        ),
        (tree.Reduce(op="count", source=tree.Map(source=empty, body=y)), "rejected"),
        (tree.Index(source=xs, index=2), "rejected"),
        (
            tree.Reduce(op="sum", source=tree.ZipWith(left=xs, right=single, body=x)),
            "rejected",
        ),
    ]
    docs = [
        {"version": 2, "expression": node.model_dump(mode="json")} for node, _ in cases
    ]
    # Bypass Python to check ambiguous labels in the Lean reader as well.
    ambiguous = cases[0][0].model_dump(mode="json")
    ambiguous["left"]["axis"] = ["a", "a"]
    docs.append({"version": 2, "expression": ambiguous})
    subprocess.run(
        ["lake", "-q", "build", "Portable.Certification.Expansions"],
        cwd=sources.ROOT / "lean",
        check=True,
    )
    raw = subprocess.run(
        ["lake", "env", "lean", "--run", "CheckExpansions.lean"],
        cwd=sources.ROOT / "lean",
        input=json.dumps(docs),
        text=True,
        capture_output=True,
        check=True,
        timeout=30,
    )
    answers = json.loads(raw.stdout)
    assert answers.pop() == ["rejected", "rejected"]
    for (node, expected), pair in zip(cases, answers, strict=True):
        if isinstance(expected, Fraction):
            assert pair == [[expected.numerator, expected.denominator]] * 2
            bits = int.from_bytes(struct.pack(">d", float(expected)), "big")
            assert _run(checker, node) == (bits, expected < 0)
        else:
            assert pair == [expected, expected]
            with pytest.raises(VerificationError):
                _run(checker, node)
