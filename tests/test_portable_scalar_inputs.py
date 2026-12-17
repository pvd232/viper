"""Check the complete source-to-scalar path with real NPZ data and Lean."""

from pathlib import Path
from typing import Literal

import pytest

from tests import test_portable_projection as sources
from viper import _portable_scalar_inputs as inputs
from viper import _portable_tree as tree
from viper._cloud import canonical_json_bytes
from viper._file_identity import identify_path
from viper._portable_projection import Selection
from viper._portable_types import Rational
from viper.evidence import VerificationError
from viper.references import FileIdentity

checker = sources.checker


def _ratio(binary: Path, key: int = 4, coordinate: str = "b", *, tensor: bool = False):
    """Request x/x from a matrix key or a restart label."""
    pin, data = sources._fixture(binary, tensor=tensor)
    x = tree.ScalarInput(binding="x")
    binding = inputs.Binding(
        name="x", selection=Selection(restart=0, keys=(key,)), coordinate=coordinate
    )
    plan = inputs.ExpressionPlan(
        version=2,
        expression=tree.Binary(op="div", left=x, right=x),
        bindings=(binding,),
        source=pin,
        checker=pin.checker,
    )
    return canonical_json_bytes(plan), data


def _evaluate(
    binary: Path, wire: bytes, data: bytes, inventory: bytes = sources.INVENTORY
):
    """Supply an approved test plan and independent archive bytes."""
    return inputs.evaluate(
        wire,
        expected=FileIdentity.from_bytes(wire),
        binary=binary,
        artifact=data,
        inventory=inventory,
    )


def test_repeated_input(checker: Path) -> None:
    """The least positive binary32 value divided by itself gives exactly one."""
    wire, data = _ratio(checker)
    assert _evaluate(checker, wire, data) == (0x3FF0000000000000, False)


def test_asymmetric_scalar_inputs(checker: Path) -> None:
    """Preserve source keys, coordinates and operand order through division.

    The two authenticated inputs differ by 149 binary exponents.
    Both quotients are exactly representable in binary64.
    """
    pin, data = sources._fixture(checker, tensor=False)

    # Key 4, coordinate b contains the smallest positive binary32 value.
    x = inputs.Binding(
        name="x",
        selection=Selection(restart=0, keys=(4,)),
        coordinate="b",
    )

    # Key 12, coordinate a contains exactly one.
    y = inputs.Binding(
        name="y",
        selection=Selection(restart=0, keys=(12,)),
        coordinate="a",
    )

    def divide(
        numerator: inputs.Binding,
        denominator: inputs.Binding,
    ) -> tuple[int, bool]:
        """Evaluate one quotient using the authenticated source artifact."""
        expression = tree.Binary(
            op="div",
            left=tree.ScalarInput(binding=numerator.name),
            right=tree.ScalarInput(binding=denominator.name),
        )

        # Bind each name exactly once, in first-use order.
        plan = inputs.ExpressionPlan(
            version=2,
            expression=expression,
            bindings=(numerator, denominator),
            source=pin,
            checker=pin.checker,
        )

        return _evaluate(checker, canonical_json_bytes(plan), data)

    # Check the exact binary64 encoding and mathematical sign independently.
    assert divide(x, y) == (0x36A0_0000_0000_0000, False)  # 2^-149
    assert divide(y, x) == (0x4940_0000_0000_0000, False)  # 2^149


def test_equal_values_different_keys(checker: Path) -> None:
    """Keys 4 and 9 contain identical bits but only key 4 was authorized."""
    approved, data = _ratio(checker)
    original = inputs.ExpressionPlan.model_validate_json(approved)
    other = Selection(restart=0, keys=(9,))
    binding = original.bindings[0].model_copy(update={"selection": other})
    changed = canonical_json_bytes(original.model_copy(update={"bindings": (binding,)}))
    with pytest.raises(VerificationError, match="plan identity"):
        inputs.evaluate(
            changed,
            expected=FileIdentity.from_bytes(approved),
            binary=checker,
            artifact=data,
            inventory=sources.INVENTORY,
        )


def test_source_substitution(checker: Path) -> None:
    """Reject changed source bytes and a different inventory before arithmetic."""
    wire, data = _ratio(checker)
    with pytest.raises(VerificationError, match="VR-MAP"):
        _evaluate(checker, wire, data + b"x")
    with pytest.raises(VerificationError, match="VR-MAP"):
        _evaluate(checker, wire, data, b"other inventory")


@pytest.mark.parametrize(
    ("key", "coordinate", "tensor", "reason"),
    [
        (4, "a", False, "rejected by Lean"),  # negative zero divided by itself
        (4, "unknown", False, "invalid scalar bindings"),
        (13, "b", True, "invalid scalar bindings"),  # two members at restart zero
    ],
)
def test_undefined_or_ambiguous(checker: Path, key, coordinate, tensor, reason):
    """Never simplify x/x until its binding and nonzero value are established."""
    wire, data = _ratio(checker, key, coordinate, tensor=tensor)
    with pytest.raises(VerificationError, match=reason):
        _evaluate(checker, wire, data)


def test_no_source_for_literals(checker: Path) -> None:
    """A tiny negative constant rounds to negative zero and retains its sign."""
    value = Rational(numerator=-1, denominator=2**1076)
    plan = inputs.ExpressionPlan(
        version=2,
        expression=tree.Constant(value=value),
        bindings=(),
        source=None,
        checker=identify_path(checker)[0],
    )
    wire = canonical_json_bytes(plan)
    assert inputs.evaluate(
        wire, expected=FileIdentity.from_bytes(wire), binary=checker
    ) == (2**63, True)


@pytest.mark.parametrize("names", [("y",), ("x", "x")])
def test_binding_names(checker: Path, names: tuple[str, ...]) -> None:
    """Require exactly one binding for x even when x occurs twice."""
    wire, data = _ratio(checker)
    plan = inputs.ExpressionPlan.model_validate_json(wire)
    bindings = tuple(plan.bindings[0].model_copy(update={"name": n}) for n in names)
    invalid = plan.model_copy(update={"bindings": bindings})
    with pytest.raises(VerificationError, match="invalid scalar bindings"):
        _evaluate(checker, canonical_json_bytes(invalid), data)


def _indexed_plan(
    binary: Path, *, tensor: bool = True
) -> tuple[inputs.ExpressionPlan, bytes]:
    """Authorize columns zero and two, then read column two first."""
    pin, data = sources._fixture(binary, tensor=tensor)
    group = sources.GROUP if tensor else Selection(restart=0, keys=(4, 12))
    binding = inputs.IndexedBinding(
        name="x", selection=group, coordinate="a", positions=(2, 0), index=0
    )
    return inputs.ExpressionPlan(
        version=2,
        expression=tree.ScalarInput(binding="x"),
        bindings=(binding,),
        source=pin,
        checker=pin.checker,
    ), data


@pytest.mark.parametrize("tensor", [False, True])
def test_indexed_source(checker: Path, tensor: bool) -> None:
    """Distinguish original columns, selection order and local indices in NPZ data."""
    plan, data = _indexed_plan(checker, tensor=tensor)
    x = plan.bindings[0]
    assert isinstance(x, inputs.IndexedBinding)
    assert _evaluate(checker, canonical_json_bytes(plan), data) == (
        0x3FF0000000000000,
        False,
    )

    # At local index one, column zero supplies the least positive binary32 value.
    y = x.model_copy(update={"name": "y", "coordinate": "b", "index": 1})
    quotient = tree.Binary(
        op="div", left=plan.expression, right=tree.ScalarInput(binding="y")
    )
    ratio = plan.model_copy(update={"bindings": (x, y), "expression": quotient})
    assert _evaluate(checker, canonical_json_bytes(ratio), data) == (
        0x4940000000000000,
        False,
    )


@pytest.mark.parametrize(
    ("positions", "index"),
    [((2, 1), 0), ((2, 2), 0), ((2, 99), 0), ((2, 0), 2), ((), 0)],
)
def test_invalid_indexed_source(
    checker: Path, positions: tuple[int, ...], index: int
) -> None:
    """Reject a hidden unauthorized column, duplicate, missing column or bad offset."""
    plan, data = _indexed_plan(checker)
    bad = plan.bindings[0].model_copy(update={"positions": positions, "index": index})
    wire = canonical_json_bytes(plan.model_copy(update={"bindings": (bad,)}))
    with pytest.raises(VerificationError, match="invalid indexed binding"):
        _evaluate(checker, wire, data)


def test_indexed_plan_identity(checker: Path) -> None:
    """A permutation and compensating index still change the approved request."""
    plan, data = _indexed_plan(checker)
    approved = FileIdentity.from_bytes(canonical_json_bytes(plan))
    changed = plan.bindings[0].model_copy(update={"positions": (0, 2), "index": 1})
    wire = canonical_json_bytes(plan.model_copy(update={"bindings": (changed,)}))
    with pytest.raises(VerificationError, match="plan identity"):
        inputs.evaluate(
            wire,
            expected=approved,
            binary=checker,
            artifact=data,
            inventory=sources.INVENTORY,
        )


@pytest.mark.parametrize("tensor", [False, True])
@pytest.mark.parametrize(
    ("op", "positions", "coordinate", "bits"),
    [
        ("mean", (2, 0), "a", 0x3FE0000000000000),  # 1/2
        ("mean", (2, 0), "b", 0x3690000000000000),  # 2^-150
        ("mean", (2,), "a", 0x3FF0000000000000),
        ("sum", (2, 0), "a", 0x3FF0000000000000),
        ("product", (2, 0), "a", 0),
        ("sum", (), "b", 0),
        ("product", (), "b", 0x3FF0000000000000),
    ],
)
def test_vector_reduction(checker: Path, tensor, op, positions, coordinate, bits):
    """Preserve both coordinates and the declared axis, even for empty inputs."""
    plan, data = _indexed_plan(checker, tensor=tensor)
    assert isinstance(plan.bindings[0], inputs.IndexedBinding)
    binding = inputs.ReducedBinding(
        name="x",
        selection=plan.bindings[0].selection,
        coordinate=coordinate,
        positions=positions,
        reduction=op,
    )
    wire = canonical_json_bytes(plan.model_copy(update={"bindings": (binding,)}))
    assert _evaluate(checker, wire, data) == (bits, False)


def test_exact_vector_intermediate(checker: Path) -> None:
    """Count both equal rows. Keep 1/3 exact until 3 times the mean minus 1."""
    plan, data = _indexed_plan(checker, tensor=False)
    center = inputs.ReducedBinding(
        name="m",
        selection=Selection(restart=0, keys=(4, 9, 12)),
        coordinate="a",
        positions=(2, 0, 1),
        reduction="mean",
    )
    triple = tree.Binary(
        op="mul",
        left=tree.Constant(value=Rational(numerator=3, denominator=1)),
        right=tree.ScalarInput(binding="m"),
    )
    # The indexed x is exactly one. Premature binary64 rounding leaves a residual.
    residual = tree.Binary(op="sub", left=triple, right=plan.expression)
    combined = plan.model_copy(
        update={"bindings": (center, *plan.bindings), "expression": residual}
    )
    assert _evaluate(checker, canonical_json_bytes(combined), data) == (0, False)


@pytest.mark.parametrize(
    ("positions", "coordinate", "reason"),
    [
        ((), "a", "invalid vector reduction"),
        ((2, 1), "a", "invalid vector reduction"),
        ((2, 2), "a", "invalid vector reduction"),
        ((2, 99), "a", "invalid vector reduction"),
        ((2, 0), "missing", "unknown vector coordinate"),
    ],
)
def test_invalid_vector_mean(checker: Path, positions, coordinate, reason):
    """A zero multiplier cannot hide a failed selection, mean or coordinate."""
    plan, data = _indexed_plan(checker)
    assert isinstance(plan.bindings[0], inputs.IndexedBinding)
    binding = inputs.ReducedBinding(
        name="x",
        selection=plan.bindings[0].selection,
        coordinate=coordinate,
        positions=positions,
        reduction="mean",
    )
    zero = tree.Constant(value=Rational(numerator=0, denominator=1))
    term = tree.Binary(op="mul", left=zero, right=plan.expression)
    bad = plan.model_copy(update={"bindings": (binding,), "expression": term})
    with pytest.raises(VerificationError, match=reason):
        _evaluate(checker, canonical_json_bytes(bad), data)


def _geometry_plan(
    binary: Path, *, tensor: bool, op: Literal["dot", "squaredDistance"]
) -> tuple[inputs.ExpressionPlan, bytes]:
    """Compare the mean of two columns with a separately authorized vector."""
    plan, data = _indexed_plan(binary, tensor=tensor)
    x = plan.bindings[0]
    assert isinstance(x, inputs.IndexedBinding)
    left = inputs.VectorReduction(
        selection=x.selection, positions=(2, 0), reduction="mean"
    )
    # Tensor restart zero stores the second vector at original column two.
    right = inputs.VectorReduction(
        selection=Selection(restart=0, keys=(15,) if tensor else (9,)),
        positions=(2,) if tensor else (1,),
        reduction="mean",
    )
    pair = inputs.GeometryBinding(name="x", op=op, left=left, right=right)
    return plan.model_copy(update={"bindings": (pair,)}), data


@pytest.mark.parametrize("tensor", [False, True])
def test_source_geometry(checker: Path, tensor: bool) -> None:
    """Both coordinates contribute, even when rounding would hide the second term."""
    plan, data = _geometry_plan(checker, tensor=tensor, op="dot")
    # (1/2, 2^-150) dotted with (0, 2^-149) gives 2^-299.
    assert _evaluate(checker, canonical_json_bytes(plan), data) == (
        0x2D40000000000000,
        False,
    )
    gap, data = _geometry_plan(checker, tensor=tensor, op="squaredDistance")
    assert _evaluate(checker, canonical_json_bytes(gap), data) == (
        0x3FD0000000000000,
        False,
    )
    # Subtract 1/4 inside the formula, before the final binary64 observation.
    quarter = tree.Constant(value=Rational(numerator=1, denominator=4))
    residual = tree.Binary(op="sub", left=gap.expression, right=quarter)
    wire = canonical_json_bytes(gap.model_copy(update={"expression": residual}))
    assert _evaluate(checker, wire, data) == (0x2D30000000000000, False)


def test_two_group_means(checker: Path) -> None:
    """Two overlapping groups of sizes two and three have distinct divisors."""
    plan, data = _geometry_plan(checker, tensor=False, op="squaredDistance")
    pair = plan.bindings[0]
    assert isinstance(pair, inputs.GeometryBinding)
    all_rows = inputs.VectorReduction(
        selection=Selection(restart=0, keys=(4, 9, 12)),
        positions=(2, 1, 0),
        reduction="mean",
    )
    # The difference is (1/6, -2^-149 / 6). Recover its small squared component.
    both = pair.model_copy(update={"right": all_rows})
    scale = tree.Constant(value=Rational(numerator=36, denominator=1))
    one = tree.Constant(value=Rational(numerator=1, denominator=1))
    term = tree.Binary(
        op="sub",
        left=tree.Binary(op="mul", left=scale, right=plan.expression),
        right=one,
    )
    mixed = plan.model_copy(update={"bindings": (both,), "expression": term})
    assert _evaluate(checker, canonical_json_bytes(mixed), data) == (
        0x2D50000000000000,
        False,
    )


def test_geometry_group_order(checker: Path) -> None:
    """Repeated groups can select different columns before a scalar read."""
    plan, data = _geometry_plan(checker, tensor=True, op="dot")
    pair = plan.bindings[0]
    assert isinstance(pair, inputs.GeometryBinding)
    row = pair.left.model_copy(update={"positions": (2,), "reduction": "sum"})
    geometry = pair.model_copy(update={"right": row})
    y = inputs.Binding(name="y", selection=pair.right.selection, coordinate="b")
    term = tree.Binary(
        op="mul", left=plan.expression, right=tree.ScalarInput(binding="y")
    )
    mixed = plan.model_copy(update={"bindings": (geometry, y), "expression": term})
    # The dot product is 1/2 and the third group supplies 2^-149.
    assert _evaluate(checker, canonical_json_bytes(mixed), data) == (
        0x3690000000000000,
        False,
    )


@pytest.mark.parametrize("side", ["left", "right"])
@pytest.mark.parametrize("positions", [(), (2, 2), (99,)])
def test_invalid_geometry_operand(checker: Path, side, positions):
    """A zero vector cannot hide an empty mean, duplicate or missing column."""
    plan, data = _geometry_plan(checker, tensor=True, op="dot")
    pair = plan.bindings[0]
    assert isinstance(pair, inputs.GeometryBinding)
    zero = pair.left.model_copy(update={"positions": (), "reduction": "sum"})
    bad = pair.left.model_copy(update={"positions": positions})
    operands = {"left": zero, "right": zero, side: bad}
    invalid = plan.model_copy(update={"bindings": (pair.model_copy(update=operands),)})
    with pytest.raises(VerificationError, match="invalid vector geometry"):
        _evaluate(checker, canonical_json_bytes(invalid), data)


def test_geometry_plan_identity(checker: Path) -> None:
    """Swapping operands preserves the distance but changes the approved plan."""
    plan, data = _geometry_plan(checker, tensor=True, op="squaredDistance")
    pair = plan.bindings[0]
    assert isinstance(pair, inputs.GeometryBinding)
    swapped = pair.model_copy(update={"left": pair.right, "right": pair.left})
    wire = canonical_json_bytes(plan.model_copy(update={"bindings": (swapped,)}))
    with pytest.raises(VerificationError, match="plan identity"):
        inputs.evaluate(
            wire,
            expected=FileIdentity.from_bytes(canonical_json_bytes(plan)),
            binary=checker,
            artifact=data,
            inventory=sources.INVENTORY,
        )
