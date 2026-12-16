import Diagnostic

/-!
# One address for each physical call

The metric can return identical bits twice. The ordinal still distinguishes
the calls. A displayed field points to the original measurement observation,
so it cannot acquire an independently supplied third score.

The schema generator reads the fields of Observation directly. Preserve
their wire meanings when changing how a receipt is projected.
-/

namespace Diagnostic

/-- Each triple records the role name, entity key and position in the source. -/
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
