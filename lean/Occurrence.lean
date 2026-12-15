import Diagnostic
import Lean.Elab.Term

namespace Diagnostic

abbrev Roles := List (String × Nat × Nat)
abbrev OutcomeWord := Option Nat

/-- One worker's observation. The worker owns the execution identity.
    Outcomes are the exact binary64 words, or the declared undefined case. -/
structure Observation where
  ordinal : Nat
  field : String
  binding : Roles
  outcome : OutcomeWord

abbrev Address := Nat × String × Roles

def Observation.receipt (o : Observation) (execution : String) : Receipt Address :=
  ⟨execution, (o.ordinal, o.field, o.binding), o.outcome⟩

/-- The projection uses the original observation at the expected ordinal. -/
def project (execution : String) (rows : List Observation) (i : Nat) :
    Option (Receipt Address) :=
  rows[i]?.map (·.receipt execution)

/-- Omitting the third score preserves exactly the original acceptance
    criterion, including occurrence identity for equal-valued results. -/
theorem project_iff (p : Policy) (e : Expected Address)
    (left right : List Observation) (m v : String) (field : Receipt Address) :
    (∃ a b, project m left e.binding.1 = some a ∧
      project v right e.binding.1 = some b ∧ accept p e a b field = true) ↔
    (∃ b, project m left e.binding.1 = some field ∧
      project v right e.binding.1 = some b ∧
      e.measurement ≠ e.verification ∧ field.execution = e.measurement ∧
      b.execution = e.verification ∧ field.binding = e.binding ∧
      b.binding = e.binding ∧ Valid p e.zero field.outcome b.outcome) := by
  constructor
  · rintro ⟨a, b, src, check, ok⟩
    obtain ⟨hne, h₁, h₂, h₃, h₄, rfl, valid⟩ := (accept_iff ..).mp ok
    exact ⟨b, src, check, hne, h₁, h₂, h₃, h₄, valid⟩
  · rintro ⟨b, src, check, hne, h₁, h₂, h₃, h₄, valid⟩
    exact ⟨field, b, src, check, (accept_iff ..).mpr
      ⟨hne, h₁, h₂, h₃, h₄, rfl, valid⟩⟩

/-- A single check on representatives of all actual pairs is equivalent to
    independent checks for each nonempty execution. Coverage concerns actual
    outcomes, even when two batches request identical rows. -/
theorem group_compare_iff (p : Policy) (group : List (List Pair)) (reps : List Pair)
    (owners : group ≠ []) (calls : ∀ ps ∈ group, ps ≠ [])
    (coverage : ∀ x, x ∈ group.flatten ↔ x ∈ reps) :
    compareAll p reps = true ↔ group.all (compareAll p) = true := by
  rw [← compare_representatives_iff p _ _ coverage, compareAll_iff, List.all_eq_true]
  constructor
  · rintro ⟨_, ok⟩ ps h
    exact (compareAll_iff p ps).mpr ⟨calls ps h, fun x hx =>
      ok x (List.mem_flatten.mpr ⟨ps, h, hx⟩)⟩
  · intro ok
    obtain ⟨ps, h⟩ := List.exists_mem_of_ne_nil group owners
    obtain ⟨x, hx⟩ := List.exists_mem_of_ne_nil ps (calls ps h)
    refine ⟨List.ne_nil_of_mem (List.mem_flatten.mpr ⟨ps, h, hx⟩), ?_⟩
    intro y hy
    obtain ⟨ys, hys, mem⟩ := List.mem_flatten.mp hy
    exact ((compareAll_iff p ys).mp (ok ys hys)).2 y mem

end Diagnostic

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
def main : IO Unit := IO.print (r#""""Generated from Diagnostic.Observation by lean/Occurrence.lean."""

from typing import Annotated, Generic, TypeVar

from pydantic import Field

from ._schema import ProtocolModel, Symbol
from .ids import HumanId

Natural = Annotated[int, Field(strict=True, ge=0)]
_Outcome = TypeVar("_Outcome")


class ObservationModel(ProtocolModel, Generic[_Outcome]):
    """An original worker observation with an exact outcome encoding."""

"# ++ observationFields)
