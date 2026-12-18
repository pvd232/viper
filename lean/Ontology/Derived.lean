import Ontology.Mapping
import Ontology.Minimal

/-! A record keeps the observations allowed at its boundary. A consumer
can distinguish the producer, its original position and the selected field.
Repeated use remains observable even when all numerical values agree. -/
namespace Ontology.Derived

open Mapping Minimal

variable {Value Key Change : Type}

/-- Recover the ordered payload without exposing the roles used by the linker.
The declaration fixes the module, bases, validators and specialization. -/
def answers (d : Declaration) (read : String → Value) :=
  (fields d).map fun name => (name, read name)

/-- The role-annotated projection and the declared queries distinguish
exactly the same records, even when the class has no direct fields. -/
theorem projection_minimal (d : Declaration) :
    Minimal (answers (Value := Value) d) (project d) := by
  constructor
  · intro left right same
    have original := congrArg recover same
    rw [recover_projection, recover_projection] at original
    exact original
  · intro left right same
    apply (projection_injective d left right).mpr
    simpa [answers] using same

/-- A slot can be removed only if agreement everywhere else implies
agreement at this slot on admitted records. This test also covers constants,
dependent fields, and values recoverable from a reference. -/
theorem omit_iff {Record : Type} (stored : Record → Key) (slot : Record → Value) :
    Minimal (fun x => (stored x, slot x)) stored ↔
      ∀ x y, stored x = stored y → slot x = slot y := by
  constructor
  · intro sufficient x y same
    exact congrArg Prod.snd (sufficient.1 x y same)
  · intro determined
    constructor
    · intro x y same
      exact Prod.ext same (determined x y same)
    · intro x y same
      exact congrArg Prod.fst same

/-- Both comparisons store two run IDs and the complete ordered changes.
The empty sequence is the unique equality case. -/
def equalRuns (comparison : Key × List Change) : Bool :=
  comparison.2.isEmpty

theorem comparison_minimal :
    Minimal (fun x : Key × List Change => (x, equalRuns x)) id :=
  derived equalRuns

theorem equalRuns_iff (comparison : Key × List Change) :
    equalRuns comparison = true ↔ comparison.2 = [] := by
  simp [equalRuns]

/-- At a fixed role, wrapping a payload in a response adds no independent
choice of operation. Across roles, the discriminator remains observable. -/
theorem response_minimal (operation : Key) :
    Minimal (fun payload : Value => (operation, payload)) id := by
  constructor
  · intro a b same
    exact congrArg (fun x => (operation, x)) same
  · intro a b same
    exact congrArg Prod.snd same

/-- Factor the common settings out of two stage declarations. The sum
retains the evidence type for the lock at each lifecycle step. -/
def environment {Requested Resolved : Type} :
    Sum (Key × Requested) (Key × Resolved) → Key × Sum Requested Resolved
  | .inl (settings, lock) => (settings, .inl lock)
  | .inr (settings, lock) => (settings, .inr lock)

def expand {Requested Resolved : Type} :
    Key × Sum Requested Resolved → Sum (Key × Requested) (Key × Resolved)
  | (settings, .inl lock) => .inl (settings, lock)
  | (settings, .inr lock) => .inr (settings, lock)

theorem recover_environment {Requested Resolved : Type}
    (original : Sum (Key × Requested) (Key × Resolved)) :
    expand (environment original) = original := by
  cases original <;> rfl

theorem environment_minimal {Requested Resolved : Type} :
    Minimal (id : Sum (Key × Requested) (Key × Resolved) →
      Sum (Key × Requested) (Key × Resolved)) environment := by
  constructor
  · intro left right same
    have recovered := congrArg expand same
    rw [recover_environment, recover_environment] at recovered
    exact recovered
  · intro left right same
    exact congrArg environment same

theorem lock_required {Requested Resolved : Type}
    (requested : Requested) (resolved : Resolved) (settings : Key) :
    ¬ Sufficient (id : Key × Sum Requested Resolved → Key × Sum Requested Resolved)
      Prod.fst := by
  intro enough
  have impossible : (Sum.inl requested : Sum Requested Resolved) = Sum.inr resolved :=
    congrArg Prod.snd (enough (settings, Sum.inl requested) (settings, Sum.inr resolved) rfl)
  cases impossible

/-- A report is an ordered composition of selections. A missing citation
invalidates the composition. Values never replace their source references. -/
def present (read : Key → Option Value) : List Key → Option (List (Key × Value))
  | [] => some []
  | key :: rest => do
    let value ← read key
    let tail ← present read rest
    return (key, value) :: tail

theorem present_iff (read : Key → Option Value)
    (requested : List Key) (shown : List (Key × Value)) :
    present read requested = some shown ↔
      shown.map Prod.fst = requested ∧
      ∀ item ∈ shown, read item.1 = some item.2 := by
  induction requested generalizing shown with
  | nil => cases shown <;> simp [present]
  | cons key rest ih =>
    constructor
    · intro accepted
      cases step : read key with
      | none => simp [present, step] at accepted
      | some value =>
        cases next : present read rest with
        | none => simp [present, step, next] at accepted
        | some tail =>
          have output : (key, value) :: tail = shown := by
            simpa [present, step, next] using accepted
          subst shown
          obtain ⟨order, supported⟩ := (ih tail).mp next
          refine ⟨by simp [order], ?_⟩
          intro item member
          rcases List.mem_cons.mp member with equal | later
          · subst item
            exact step
          · exact supported item later
    · rintro ⟨order, supported⟩
      cases shown with
      | nil => simp at order
      | cons head tail =>
        obtain ⟨source, value⟩ := head
        obtain ⟨same, remaining⟩ := List.cons.inj order
        change source = key at same
        subst source
        have first : read key = some value :=
          supported (key, value) (List.mem_cons_self ..)
        have suffix : present read rest = some tail :=
          (ih tail).mpr ⟨remaining, fun item member =>
            supported item (List.mem_cons_of_mem _ member)⟩
        simp [present, first, suffix]

end Ontology.Derived
