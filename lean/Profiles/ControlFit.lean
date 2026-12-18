import Artifact.Keyed
import Artifact.Batch

/-!
# Interpreting a table as a control fit

The shared field is an ordered list of gene identifiers. Each row binds
one cluster identifier to a binary32 word per coordinate. Table admission
rules out duplicate keys. This profile adds the axis, length and finite
value checks. Another profile can reuse the table proof with different
conditions.
-/

namespace Profiles.ControlFit
open Artifact

/-- The high sign bit is unconstrained. Exponent 255 encodes infinities and NaNs. -/
def finiteWord (w : Nat) : Prop :=
  w < 2^32 ∧ (w / 2^23) % 256 ≠ 255

/-- A decoded record has a nonnegative int32 cluster ID and one finite
    binary32 word per gene. Both signs of zero are valid. -/
def goodRow (n : Nat) (r : Nat × List Nat) : Prop :=
  r.1 < 2^31 ∧ r.2.length = n ∧ ∀ w ∈ r.2, finiteWord w

/-- Structural admission includes every row, including unrequested rows.
    Key uniqueness is supplied separately by Table.admit. -/
def Valid (ids : List String) (rows : List (Nat × List Nat)) : Prop :=
  ids ≠ [] ∧ ids.Nodup ∧ "" ∉ ids ∧ rows ≠ [] ∧ ∀ r ∈ rows, goodRow ids.length r

/-- Check the full typed source before accepting any selection. -/
def validate (ids : List String) (rows : List (Nat × List Nat)) : Bool :=
  decide (ids ≠ []) && decide ids.Nodup && decide ("" ∉ ids) && decide (rows ≠ []) &&
  rows.all fun r => decide (r.1 < 2^31) && decide (r.2.length = ids.length) &&
    r.2.all fun w => decide (w < 2^32) && decide ((w / 2^23) % 256 ≠ 255)

/-- The schema check enforces the exact typed representation predicate. -/
theorem validate_iff (ids : List String) (rows : List (Nat × List Nat)) :
    validate ids rows = true ↔ Valid ids rows := by
  simp only [validate, Valid, goodRow, finiteWord, Bool.and_eq_true,
    decide_eq_true_eq, List.all_eq_true, and_assoc]

/-- A bare table guarantees distinct keys and can represent many formats. -/
abbrev RawBank := Table Nat (List String) (List Nat)

/-- An admitted fit also carries every profile invariant in its type. -/
abbrev Bank := {t : RawBank // Valid t.shared t.rows}

/-- The fitted value consists of the full shared axis and the payload at the key. -/
def relates (a : Bank) : Nat → (List String × List Nat) → Prop :=
  Table.relates a.val

/-- Only a validated fit can enter this checker. -/
def checker : Checker Bank Nat (List String × List Nat) Nat :=
  Table.checker.restrict (fun t : RawBank => Valid t.shared t.rows)

/-- Admit distinct keys before checking all fields of the very same table. -/
def admit (ids : List String) (rows : List (Nat × List Nat)) : Option Bank := do
  let t ← Table.admit ids rows
  if h : validate t.shared t.rows then
    some ⟨t, (validate_iff _ _).mp h⟩
  else none

/-- Successful admission preserves every original field and row. -/
theorem admit_iff (ids : List String) (rows : List (Nat × List Nat)) (a : Bank) :
    admit ids rows = some a ↔ Valid ids rows ∧ a.val.shared = ids ∧ a.val.rows = rows := by
  constructor
  · intro ha
    unfold admit at ha
    cases ht : Table.admit ids rows with
    | none => simp [ht] at ha
    | some t =>
      rw [ht] at ha
      change (if h : validate t.shared t.rows then some (⟨t, (validate_iff _ _).mp h⟩ : Bank)
        else none) = some a at ha
      split at ha
      · rename_i valid
        cases Option.some.inj ha
        obtain ⟨hs, hr⟩ := (Table.admit_iff _ _ _).mp ht
        exact ⟨hs ▸ hr ▸ (validate_iff _ _).mp valid, hs, hr⟩
      · contradiction
  · rintro ⟨_, hs, hr⟩
    have table := (Table.admit_iff ids rows a.val).mpr ⟨hs,hr⟩
    have check := (validate_iff _ _).mpr a.property
    simp [admit, table, check]

/-- End-to-end typed selection: admission plus an actual checked row implies
    exact shared labels and exact original word sequence at the proposed index. -/
theorem exact_source (ids : List String) (rows : List (Nat × List Nat))
    (a : Bank) (k : Nat) (v : List String × List Nat) (i : Nat)
    (ha : admit ids rows = some a) (hit : checker.hit a k v i = true) :
    Valid ids rows ∧ (rows.map Prod.fst).Nodup ∧ v.1 = ids ∧ rows[i]? = some (k, v.2) := by
  obtain ⟨hv, hs, hr⟩ := (admit_iff _ _ _).mp ha
  subst ids rows
  exact ⟨hv, a.val.distinct, of_decide_eq_true hit⟩

/-- A typed batch accepted by the executable has the requested scope and
    ordered roles. Every supplied witness fixes the exact ID, gene order
    and original binary32 words at its claimed row. -/
theorem batch_source {P : Type} [DecidableEq P]
    {ids : List String} {rows : List (Nat × List Nat)} {a : Bank}
    {src req obs : P} {keys : List (String × Nat)}
    {pairs : List (Observation Nat (List String × List Nat) × Nat)}
    (ha : admit ids rows = some a)
    (ok : checker.batch a src req obs keys pairs = true) :
    Checker.Bound src req obs keys (pairs.map Prod.fst) ∧
    ∀ x i, (x, i) ∈ pairs → x.value.1 = ids ∧ rows[i]? = some (x.key, x.value.2) := by
  obtain ⟨bound, verified⟩ := checker.batch_sound ok
  refine ⟨bound, ?_⟩
  intro x i mem
  exact (exact_source ids rows a x.key x.value i ha (verified x i mem)).2.2

end Profiles.ControlFit
