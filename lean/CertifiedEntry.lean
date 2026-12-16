import Delivery

/-! A call may change the role of an initialized slot. Its key, witness and
argument remain attached. Source, checker, observation function and scope
stay fixed for the life of a bank. This is a theorem about immutable Lean
values. Python must enforce those equalities for every enabled execution. -/
namespace Delivery.Call
open Artifact
variable {A K V W P X : Type}
variable (p : Call A K V W P X)

/-! ## Selecting an argument from a certified bank

Think of a pick as a position together with proof that it belongs to
this bank. When a caller changes the role label, the proof follows
the selected value. The ordered roles and joint rule still need checking.
-/

/-- A caller can only draw a slot from this particular initialized bank. -/
abbrev Pick (bank : List (Slot K W X)) := String × { s // s ∈ bank }

/-- The only new field supplied by a pick is the current parameter name. -/
def project {bank : List (Slot K W X)} (pick : Pick bank) : Slot K W X :=
  { pick.2.val with role := pick.1 }

/-- Initialization discharges every future per-value witness comparison.
    Repetition, omission and permutation are allowed here. The binding and
    signature checks below still decide which assignments may enter. -/
theorem inherited_hits (bank : List (Slot K W X))
    (checked : p.checker.values p.source (p.observed bank) = true)
    (picks : List (Pick bank)) :
    p.checker.values p.source (p.observed (picks.map project)) = true := by
  unfold Checker.values at checked ⊢
  apply List.all_eq_true.mpr
  intro item mem
  obtain ⟨slot, hs, rfl⟩ := List.mem_map.mp mem
  obtain ⟨pick, _, rfl⟩ := List.mem_map.mp hs
  exact List.all_eq_true.mp checked (evidence p.view pick.2.val)
    (List.mem_map.mpr ⟨pick.2.val, pick.2.property, rfl⟩)

variable [DecidableEq P] [DecidableEq K]

/-- Fast path. It uses the same ordered arguments, scopes, request, signature
    and joint predicate as entry. It never calls the row checker. -/
def entryFromBank {bank : List (Slot K W X)} (picks : List (Pick bank)) :
    Option (List X) :=
  let ss := picks.map project
  let xs := (p.observed ss).map Prod.fst
  if Checker.bindings p.actualScope p.plannedScope p.reportedScope p.request xs &&
      decide (xs.map Observation.role = p.signature.names) && p.signature.test xs
  then some (ss.map Slot.arg) else none

/-- The fast path agrees on rejection and on the exact accepted argument list. -/
theorem entryFromBank_eq (bank : List (Slot K W X))
    (checked : p.checker.values p.source (p.observed bank) = true)
    (picks : List (Pick bank)) :
    p.entryFromBank picks = p.entry (picks.map project) := by
  unfold entryFromBank entry Call.checked Checker.batch
  dsimp only
  rw [p.inherited_hits bank checked picks, Bool.and_true]

/-- A prepared value is tied to one checked slot, regardless of the role
    assigned later. The invariant is established when building the bank. -/
structure Prepared (bank : List (Slot K W X)) {Y : Type} (prepare : X → Y) where
  slot : { s // s ∈ bank }
  value : Y
  valid : value = prepare slot.val.arg

variable {Y R : Type} {bank : List (Slot K W X)} {prepare : X → Y}

/-- Assign the role without rebuilding the argument. -/
def choose (z : String × Prepared bank prepare) : Pick bank := (z.1, z.2.slot)

/-- A score computed from already prepared values after all live checks. -/
def scoreFromBank (zs : List (String × Prepared bank prepare)) (score : List Y → R) :
    Option R :=
  (p.entryFromBank (zs.map choose)).map fun _ => score (zs.map fun z => z.2.value)

/-- For every ordered reuse of the same certified rows, the fast result
    equals checking every witness again and preparing every argument again.
    The score function is identical, including its numerical policy. -/
theorem prepared_score_eq
    (checked : p.checker.values p.source (p.observed bank) = true)
    (zs : List (String × Prepared bank prepare)) (score : List Y → R) :
    p.scoreFromBank zs score =
      (p.entry ((zs.map choose).map project)).map (fun args => score (args.map prepare)) := by
  unfold scoreFromBank
  rw [p.entryFromBank_eq bank checked]
  cases h : p.entry ((zs.map choose).map project) with
  | none => rfl
  | some args =>
    have ha := ((p.entry_iff _ _).mp h).2.2
    subst args
    simp only [Option.map_some, List.map_map, Function.comp_def, choose, project, Prepared.valid]

/-- Freeze a whole assignment after its last live check. The type indexes
    the decision by the call and picks. Both are fixed at initialization. -/
structure FrozenInputs (zs : List (String × Prepared bank prepare)) where
  values : List Y
  accepted : p.scoreFromBank zs id = some values

/-- A rejected call never produces an executable collection of inputs. -/
def freeze (zs : List (String × Prepared bank prepare)) : Option (p.FrozenInputs zs) :=
  match h : p.scoreFromBank zs id with
  | none => none
  | some ys => some ⟨ys, h⟩

/-- After a successful freeze, execution only reads already prepared values.
    The result is the same as rechecking and preparing the fixed call afresh.
    This concerns the score alone. Each occurrence still needs its own record. -/
theorem frozen_score_eq
    (checked : p.checker.values p.source (p.observed bank) = true)
    {zs : List (String × Prepared bank prepare)} (ready : p.FrozenInputs zs)
    (score : List Y → R) :
    some (score ready.values) =
      (p.entry ((zs.map choose).map project)).map (fun args => score (args.map prepare)) := by
  have same := ready.accepted
  rw [p.prepared_score_eq checked zs id] at same
  cases h : p.entry ((zs.map choose).map project) with
  | none => rw [h] at same; contradiction
  | some args =>
    rw [h] at same
    have hv : args.map prepare = ready.values := Option.some.inj same
    rw [← hv]
    rfl

/-- Fail at initialization precisely when the full checker would refuse entry. -/
theorem freeze_rejects_iff
    (checked : p.checker.values p.source (p.observed bank) = true)
    (zs : List (String × Prepared bank prepare)) :
    p.freeze zs = none ↔ p.entry ((zs.map choose).map project) = none := by
  unfold freeze
  split
  · rename_i h
    rw [p.prepared_score_eq checked zs id] at h
    exact iff_of_true rfl (Option.map_eq_none_iff.mp h)
  · rename_i h
    rw [p.prepared_score_eq checked zs id] at h
    constructor
    · intro hbad; contradiction
    · intro hbad; rw [hbad] at h; contradiction

end Delivery.Call
