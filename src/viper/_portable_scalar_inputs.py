"""Resolve scalar inputs from the approved plan before any arithmetic."""

from pathlib import Path
from typing import Literal

from pydantic import ConfigDict, Field, StrictBool, TypeAdapter

from . import _portable_checker as checker
from ._cloud import canonical_json_bytes
from ._occurrence import Natural
from ._portable_projection import Pin, Projection, Selection, project
from ._portable_scalar import ScalarExpr
from ._portable_tree import Node
from ._portable_types import Binary64
from ._schema import NonEmptyStr, ProtocolModel
from .evidence import VerificationError
from .references import FileIdentity


class SourceBinding(ProtocolModel):
    """Authorize a named source group independently of its expression uses."""

    name: NonEmptyStr
    selection: Selection


class Binding(ProtocolModel):
    """Choose one named coordinate of the unique member of a source selection."""

    name: NonEmptyStr = Field(description="Scalar name used in the formula.")
    selection: Selection = Field(description="Authorized source restart and keys.")
    coordinate: NonEmptyStr = Field(description="Column name on the original axis.")


class IndexedBinding(Binding):
    """Read one coordinate after selecting original columns in an explicit order."""

    positions: tuple[Natural, ...] = Field(
        description="Distinct authorized source columns in request order."
    )
    index: Natural = Field(description="Zero-based offset within the selected columns.")


_Reduction = Literal["sum", "product", "mean"]


class VectorReduction(ProtocolModel):
    """Reduce selected original columns on the source's ordered axis."""

    selection: Selection = Field(description="Authorized restart and keys.")
    positions: tuple[Natural, ...] = Field(description="Ordered source columns.")
    reduction: _Reduction = Field(description="Coordinatewise operation.")


class GeometryBinding(ProtocolModel):
    """Bind one exact scalar to a comparison of two complete reduced vectors."""

    name: NonEmptyStr = Field(description="Scalar name used in the formula.")
    op: Literal["dot", "squaredDistance"] = Field(description="Vector operation.")
    left: VectorReduction = Field(description="First vector operand.")
    right: VectorReduction = Field(description="Second vector operand.")


class ReducedBinding(Binding):
    """Read one named coordinate after reducing whole authenticated vectors."""

    positions: tuple[Natural, ...] = Field(
        description="Distinct authorized source columns in request order."
    )
    reduction: _Reduction = Field(
        description="Exact coordinatewise operation on the selected rows."
    )


def _selections(
    binding: GeometryBinding | SourceBinding | Binding,
) -> tuple[Selection, ...]:
    """Preserve both uses even when they request the same source group."""
    if isinstance(binding, GeometryBinding):
        return binding.left.selection, binding.right.selection
    return (binding.selection,)


def _binding_fields(
    binding: GeometryBinding | SourceBinding | Binding,
) -> tuple[object, ...]:
    """Keep the operand order identical to the order of the projected groups."""
    if isinstance(binding, GeometryBinding):
        return (
            binding.name,
            binding.op,
            binding.left.positions,
            binding.left.reduction,
            binding.right.positions,
            binding.right.reduction,
        )
    if isinstance(binding, SourceBinding):
        return (binding.name,)
    pair = (binding.name, binding.coordinate)
    if isinstance(binding, ReducedBinding):
        return (*pair, binding.positions, binding.reduction)
    if isinstance(binding, IndexedBinding):
        return (*pair, binding.positions, binding.index)
    return pair


class _Plan(ProtocolModel):
    """Bind the expression and its ordered selections to a trusted producer."""

    model_config = ConfigDict(strict=True)
    version: Literal[2] = Field(description="Scalar language version.")
    bindings: tuple[
        GeometryBinding | ReducedBinding | IndexedBinding | SourceBinding | Binding, ...
    ] = Field(description="One entry per name in first-use order.")
    source: Pin | None = Field(description="Producer identity, absent for constants.")
    checker: FileIdentity = Field(description="Executable approved for this plan.")


class ScalarPlan(_Plan):
    """Retain the original generated scalar constructors."""

    expression: ScalarExpr = Field(description="Original formula before rewriting.")


class ExpressionPlan(_Plan):
    """Evaluate one recursive tree with a scalar report field."""

    expression: Node


_request = TypeAdapter(ScalarPlan | ExpressionPlan)
_answer = TypeAdapter(tuple[Binary64, StrictBool])


def resolve(
    wire: bytes,
    *,
    expected: FileIdentity,
    binary: Path,
    artifact: bytes | None = None,
    inventory: bytes | None = None,
) -> tuple[ScalarPlan | ExpressionPlan, Projection | None, list[object]]:
    """Bind both arithmetic routes to one authenticated source interpretation."""
    if FileIdentity.from_bytes(wire) != expected:
        raise VerificationError("VR-SCALAR plan identity mismatch")
    plan = _request.validate_json(wire)
    if canonical_json_bytes(plan) != wire:
        raise VerificationError("VR-SCALAR noncanonical plan")

    projection = None
    if plan.source is None:
        if plan.bindings or artifact is not None or inventory is not None:
            raise VerificationError("VR-SCALAR unexpected source data")
    else:
        if not plan.bindings or artifact is None or inventory is None:
            raise VerificationError("VR-SCALAR missing source data")
        if plan.source.checker != plan.checker:
            raise VerificationError("VR-SCALAR checker mismatch")

        # The existing projection checker authenticates the file and reconstructs
        # the original members. The expression supplies no numerical input bits.
        projection = project(
            plan.source,
            artifact,
            tuple(q for b in plan.bindings for q in _selections(b)),
            inventory=inventory,
            checker=binary,
        )

    formula = plan.model_dump(mode="json", include={"version", "expression"})
    names = [_binding_fields(b) for b in plan.bindings]
    data = projection.model_dump(mode="json") if projection is not None else None
    return plan, projection, [formula, names, data]


def evaluate(
    wire: bytes,
    *,
    expected: FileIdentity,
    binary: Path,
    artifact: bytes | None = None,
    inventory: bytes | None = None,
) -> tuple[int, bool]:
    """Return the rounded bits and exact negativity under the owning run's plan."""
    plan, _, request = resolve(
        wire, expected=expected, binary=binary, artifact=artifact, inventory=inventory
    )
    reply = checker.evaluate_scalar(binary, plan.checker, request)
    return _answer.validate_json(reply, strict=True)
