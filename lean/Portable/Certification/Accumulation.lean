import Portable.Certification.Prepared

/-! Signed dot products with a runtime width certificate and ordered batched results. -/
namespace Portable.Certification.Accumulation
open Portable.Certification.Prepared

abbrev Terms := List (Int × Int)
abbrev bound (w : Nat) := 2^(w-1) - 1
def Fits (w a b : Nat) (xs : Terms) : Prop :=
  (∀ p ∈ xs, p.1.natAbs ≤ a ∧ p.2.natAbs ≤ b) ∧ xs.length * (a*b) ≤ bound w

/-- Maximum safe length for this guard. A zero factor permits any length. -/
theorem capacity (w n a b : Nat) :
    n * (a*b) ≤ bound w ↔ a*b = 0 ∨ n ≤ bound w / (a*b) := by
  by_cases h : a*b = 0
  · simp [h]
  · simp only [h, false_or, Nat.le_div_iff_mul_le (Nat.pos_of_ne_zero h)]

/-- Triangle inequality handles cancellation without relying on its occurrence. -/
theorem magnitude (xs : Terms) (a b : Nat)
    (h : ∀ p ∈ xs, p.1.natAbs ≤ a ∧ p.2.natAbs ≤ b) :
    (dotZ xs).natAbs ≤ xs.length * (a*b) := by
  induction xs with
  | nil => simp [dotZ]
  | cons p xs ih =>
    obtain ⟨hx,hy⟩ := h p (by simp)
    have tail := ih (fun t ht => h t (by simp [ht]))
    rw [List.length_cons, Nat.succ_mul, Nat.add_comm]
    change (p.1*p.2 + dotZ xs).natAbs ≤ _
    apply Nat.le_trans (Int.natAbs_add_le _ _)
    rw [Int.natAbs_mul]
    exact Nat.add_le_add (Nat.mul_le_mul hx hy) tail

/-- Every sublist of any permutation fits, including each unrolled partial sum. -/
theorem partial_safe {xs ys zs : Terms} {w a b : Nat} (h : Fits w a b xs)
    (perm : xs.Perm ys) (sub : zs.Sublist ys) : Fits w a b zs := by
  refine ⟨fun t ht => h.1 t (perm.symm.subset (sub.subset ht)), ?_⟩
  have len := sub.length_le
  rw [← perm.length_eq] at len
  exact Nat.le_trans (Nat.mul_le_mul_right _ len) h.2

/-- Sign-extend each operand, then multiply and accumulate in a w-bit register. -/
def machine (w : Nat) : Terms → BitVec w
  | [] => 0
  | (x,y)::xs => BitVec.ofInt w x * BitVec.ofInt w y + machine w xs

theorem machine_mod (w : Nat) (xs : Terms) :
    machine w xs = BitVec.ofInt w (dotZ xs) := by
  induction xs with
  | nil => simp [machine, dotZ]
  | cons p xs ih =>
    rcases p with ⟨x,y⟩
    change machine w ((x,y)::xs) = BitVec.ofInt w (x*y + dotZ xs)
    rw [machine, ih, BitVec.ofInt_add, BitVec.ofInt_mul]

/-- A successful runtime check makes signed bit-vector evaluation exact. -/
theorem exact_dot {w a b : Nat} (hw : 0 < w) {xs : Terms} (h : Fits w a b xs) :
    (machine w xs).toInt = dotZ xs := by
  have abs := Nat.le_trans (magnitude xs a b h.1) h.2
  have pos : 0 < 2^(w-1) := Nat.pow_pos (by decide)
  have lt : (dotZ xs).natAbs < 2^(w-1) := by unfold bound at abs; omega
  have cast : ((dotZ xs).natAbs : Int) < (2 : Int)^(w-1) := by exact_mod_cast lt
  rw [machine_mod]
  apply BitVec.toInt_ofInt_eq_self hw <;> omega

/-- A permutation changes traversal only. Duplicates remain separate terms. -/
theorem permuted {xs ys : Terms} {w a b : Nat} (hw : 0 < w)
    (h : Fits w a b xs) (perm : xs.Perm ys) :
    (machine w ys).toInt = dotZ xs := by
  rw [exact_dot hw (partial_safe h perm (List.Sublist.refl ys))]
  suffices ∀ x y : Terms, x.Perm y → dotZ y = dotZ x from this xs ys perm
  intro x y hp
  induction hp with
  | nil => rfl
  | cons p _ ih => simp only [dotZ, List.map_cons, List.sum_cons] at ih ⊢; omega
  | swap => simp only [dotZ, List.map_cons, List.sum_cons]; omega
  | trans _ _ ih jh => exact jh.trans ih

/-- Pointwise certificates preserve the exact order and multiplicity of requests. -/
theorem batch (jobs : List Terms)
    (ok : ∀ xs ∈ jobs, ∃ a b, Fits 128 a b xs) :
    jobs.map (fun xs => (machine 128 xs).toInt) = jobs.map dotZ := by
  apply List.map_congr_left
  intro xs hx
  obtain ⟨a,b,fit⟩ := ok xs hx
  exact exact_dot (by decide) fit

/-- Conversion to unsigned 128-bit bits, low word and signed high word on readback. -/
def decode (z : Int) : Int :=
  let raw := z % 2^128
  let hi := raw / 2^64
  raw % 2^64 + 2^64 * (if hi < 2^63 then hi else hi - 2^64)

/-- Even negative results survive the two-word native interface. -/
theorem unpack (z : Int) (lo : -(2^127) ≤ z) (hi : z < 2^127) : decode z = z := by
  unfold decode
  dsimp
  split <;> omega

/-- Join the native words and restore the rational unit after exact accumulation. -/
theorem scaled {xs : Terms} {a b : Nat} (h : Fits 128 a b xs) (unit weight : Rat) :
    weight * (decode (machine 128 xs).toInt : Rat) * (unit*unit) =
      weight * (xs.map (fun p => ((p.1 : Rat) * unit) * ((p.2 : Rat) * unit))).sum := by
  have abs := Nat.le_trans (magnitude xs a b h.1) h.2
  unfold bound at abs
  rw [exact_dot (by decide) h, unpack _ (by omega) (by omega), restore_scale]
  grind

end Portable.Certification.Accumulation
