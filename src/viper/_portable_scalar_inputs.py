"""Resolve scalar inputs from the approved plan before any arithmetic."""

from pathlib import Path
from typing import Literal

from pydantic import ConfigDict, Field, StrictBool, TypeAdapter

from . import _portable_checker as checker
from ._cloud import canonical_json_bytes
from ._portable_projection import Pin, Projection, Selection, project
from ._portable_tree import Node
from ._portable_types import Binary64
from ._schema import NonEmptyStr, ProtocolModel
from .evidence import VerificationError
from .references import _FileIdentity


class Binding(ProtocolModel):
    """Evaluate one exact scalar from named source groups before its consumer."""

    sources: tuple[tuple[NonEmptyStr, Selection], ...] = Field(
        min_length=1, description="Authenticated groups in first-use order."
    )
    expression: Node


class ExpressionPlan(ProtocolModel):
    """Bind the expression and its ordered selections to a trusted producer."""

    model_config = ConfigDict(strict=True)
    version: Literal[2] = Field(description="Scalar language version.")
    bindings: tuple[tuple[NonEmptyStr, Selection | Binding], ...] = Field(
        description="Name each source group or eager scalar once in first-use order."
    )
    source: Pin | None = Field(description="Producer identity, absent for constants.")
    checker: _FileIdentity = Field(description="Executable approved for this plan.")

    expression: Node


_request = TypeAdapter(ExpressionPlan)
_answer = TypeAdapter(tuple[Binary64, StrictBool])


def resolve(
    wire: bytes,
    *,
    expected: _FileIdentity,
    binary: Path,
    artifact: bytes | None = None,
    inventory: bytes | None = None,
) -> tuple[ExpressionPlan, Projection | None, list[object]]:
    """Bind both arithmetic routes to one authenticated source interpretation."""
    if _FileIdentity._from_bytes(wire) != expected:
        raise VerificationError("VR-SCALAR plan identity mismatch")
    plan = _request.validate_json(wire)
    if canonical_json_bytes(plan) != wire:
        raise VerificationError("VR-SCALAR noncanonical plan")

    projection = None
    names: list[tuple[object, ...]] = []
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
        selections = []
        for name, value in plan.bindings:
            if isinstance(value, Selection):
                selections.append(value)
                names.append((name,))
            else:
                selections.extend(source for _, source in value.sources)
                names.append(
                    (
                        name,
                        tuple(role for role, _ in value.sources),
                        {
                            "version": plan.version,
                            "expression": value.expression.model_dump(mode="json"),
                        },
                    )
                )
        projection = project(
            plan.source,
            artifact,
            tuple(selections),
            inventory=inventory,
            checker=binary,
        )

    formula = plan.model_dump(mode="json", include={"version", "expression"})
    data = projection.model_dump(mode="json") if projection is not None else None
    return plan, projection, [formula, names, data]


def evaluate(
    wire: bytes,
    *,
    expected: _FileIdentity,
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
