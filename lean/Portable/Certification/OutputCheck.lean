import Portable.Certification.RationalReplay
import Portable.Certification.ColumnAudit
import Portable.Certification.Planning

/-! The release predicate consumes the original ordered expressions and the
two untrusted answers. No numeric property of the optimizer is a premise.
The caller pins the input bytes, requested width and exact-output policy. -/
namespace Portable.Certification.OutputCheck

open Portable.Rational
open Portable.Certification.Rational

/-- The local binary32 cell test is also complete, including ties at zero
and at the virtual successor. -/
theorem cell_complete {x b k : Nat} (pos : 0 < b) (h : Screen.NearestEven x b k) :
    Screen.cell x b k = true := by
  simp only [Screen.cell, decide_eq_true_eq]
  obtain ⟨bound, h⟩ := h
  refine ⟨bound, ?_, ?_⟩
  · by_cases hk : k = 0
    · exact Or.inl hk
    have lower := h (k-1) (by omega) (by omega)
    have inc := Nat.mul_lt_mul_of_pos_left (Screen.grid_strict (show k-1 < k by omega)) pos
    unfold Screen.error at lower
    omega
  · have upper := h (k+1) (by omega) (by omega)
    have inc := Nat.mul_lt_mul_of_pos_left (Screen.grid_strict (show k < k+1 by omega)) pos
    unfold Screen.error at upper
    omega

def word (q : Rat) (width bits : Nat) : Bool :=
  if width = 32 then ColumnAudit.accept (q.num, q.den) bits
  else decide (width = 64) && Binary64.accepts q bits

def Requested (q : Rat) (width bits : Nat) : Prop :=
  (width = 32 ∧ ColumnAudit.Correct (q.num, q.den) bits) ∨
  (width = 64 ∧ Binary64.encode q = some bits)

theorem word_iff (q : Rat) (w u : Nat) : word q w u = true ↔ Requested q w u := by
  by_cases h : w = 32
  · subst w
    simp only [word, ite_true, Requested, true_and, show (32 : Nat) ≠ 64 by decide,
      false_and, or_false]
    refine ⟨ColumnAudit.accept_sound, fun ok => ?_⟩
    exact Bool.and_eq_true_iff.mpr ⟨decide_eq_true ⟨ok.1, ok.2.1⟩, cell_complete ok.1 ok.2.2⟩
  · simp [word, Requested, h, Binary64.encode_correct]

/-- A field's name, destination width, exactness demand and original v2
document all come from the request. A worker cannot relax any of them. -/
abbrev Field := String × Nat × Bool × Lean.Json
abbrev Answer := String × Nat × Option (Int × Nat × Bool)

def evidence (exact : Bool) (q : Rat) : Option (Int × Nat × Bool) :=
  if exact then some (q.num, q.den, decide (q < 0)) else none

def valid (f : Field) (y : Answer) : Prop :=
  ∃ q, readExactWith expanded f.2.2.2 = .ok (some q) ∧
    y.1 = f.1 ∧ y.2.2 = evidence f.2.2.1 q ∧ Requested q f.2.1 y.2.1

def verifyField (f : Field) (y : Answer) : Bool :=
  match readExactWith Tree.named f.2.2.2 with
  | .ok (some q) =>
    decide (y.1 = f.1 ∧ y.2.2 = evidence f.2.2.1 q) && word q f.2.1 y.2.1
  | _ => false

theorem field_iff (f : Field) (y : Answer) : verifyField f y = true ↔ valid f y := by
  unfold verifyField valid
  rw [collection_expansions.1]
  cases readExactWith expanded f.2.2.2 with
  | error => simp
  | ok v => cases v <;> simp [word_iff, and_assoc]

def ordered : List Field → List Answer → Bool
  | [], [] => true
  | f :: fs, y :: ys => verifyField f y && ordered fs ys
  | _, _ => false

def corresponding : List Field → List Answer → Prop
  | [], [] => True
  | f :: fs, y :: ys => valid f y ∧ corresponding fs ys
  | _, _ => False

theorem ordered_iff (fs : List Field) (ys : List Answer) :
    ordered fs ys = true ↔ corresponding fs ys := by
  induction fs generalizing ys with
  | nil => cases ys <;> simp [corresponding, ordered]
  | cons f fs ih => cases ys <;> simp [corresponding, ordered, field_iff, ih]

def verify (fs : List Field) (ys zs : List Answer) : Bool :=
  decide (fs ≠ [] ∧ (fs.map Prod.fst).Nodup ∧ ys = zs) && ordered fs ys

/-- Soundness, completeness and rejection for arbitrary expression lists.
The recursive relation covers all original positions, excluding truncated or padded answers. -/
theorem verify_iff (fs : List Field) (ys zs : List Answer) :
    verify fs ys zs = true ↔
      fs ≠ [] ∧ (fs.map Prod.fst).Nodup ∧ ys = zs ∧ corresponding fs ys := by
  simp [verify, ordered_iff, and_assoc]

theorem reject_undefined (f : Field) (y : Answer)
    (h : ∀ q, readExactWith expanded f.2.2.2 ≠ .ok (some q)) :
    verifyField f y = false := by
  apply Bool.eq_false_iff.mpr
  rw [Ne, field_iff]
  rintro ⟨q, ok, _⟩
  exact h q ok

/-- Check the selected index against every reconstructed cost, with a strict
inequality for earlier candidates. Missing and out-of-range choices fail. -/
def minimum (costs : List Nat) (i : Nat) : Bool :=
  match costs[i]? with
  | none => false
  | some c => (costs.take i).all (c < ·) && (costs.drop (i+1)).all (c ≤ ·)

theorem minimum_iff (costs : List Nat) (i : Nat) :
    minimum costs i = true ↔ ∃ c, costs[i]? = some c ∧
      (∀ p ∈ costs.take i, c < p) ∧ (∀ p ∈ costs.drop (i+1), c ≤ p) := by
  unfold minimum
  cases costs[i]? <;> simp [List.all_eq_true]

def checkPacket (raw : Lean.Json) : Except String Bool := do
  let (fs, ys, zs) ← Lean.fromJson? (α := List Field × List Answer × List Answer) raw
  return verify fs ys zs

/-- Single-kernel audit has no worker identities and requires one complete
ordered answer. Names and widths are fixed by the input side of the packet. -/
def auditWords (raw : Lean.Json) : Except String Bool := do
  let (fs, ys) ← Lean.fromJson? (α := List Field × List Answer) raw
  return decide (fs ≠ [] ∧ (fs.map Prod.fst).Nodup) && ordered fs ys

end Portable.Certification.OutputCheck
