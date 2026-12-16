import Occurrence
import Lean.Elab.Term

/-! Generate the Python observation schema from the verified Lean structure. -/
open Lean Elab Term

/-- Reflect the very structure used by project_iff. Reject unmapped types. -/
elab "observationFields" : term => do
  let mut fields := ""
  for name in getStructureFields (← getEnv) ``Diagnostic.Observation do
    let info ← getConstInfo (``Diagnostic.Observation ++ name)
    let type := info.type.bindingBody!
    let annotation ←
      if type.isConstOf ``Nat then pure "Natural"
      else if type.isConstOf ``String then pure "HumanId"
      else if type.isConstOf ``Diagnostic.Roles then
        pure "tuple[tuple[Symbol, Natural, Natural], ...] = Field(min_length=1)"
      else if type.isConstOf ``Diagnostic.OutcomeWord then pure "_Outcome"
      else throwError "unsupported observation field {name} with type {type}"
    fields := fields ++ s!"    {name}: {annotation}\n"
  return mkStrLit fields

/-- Generate the Python model with a typed adapter for finite floats and zero norms. -/
def main : IO Unit := IO.print (r#""""Generated from Diagnostic.Observation by lean/GenerateOccurrence.lean."""

from typing import Annotated, Generic, TypeVar

from pydantic import Field

from ._schema import ProtocolModel, Symbol
from .ids import HumanId

Natural = Annotated[int, Field(strict=True, ge=0)]
_Outcome = TypeVar("_Outcome")


class ObservationModel(ProtocolModel, Generic[_Outcome]):
    """An original worker observation with an exact outcome encoding."""

"# ++ observationFields)
