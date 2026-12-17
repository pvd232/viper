import Portable.Certification.Radix

/-! Sparse correction of a signed dot product. All four terms use the same
    canonical integer unit. No sign, dimension, or support assumptions. -/
open Portable.Certification.Accumulation Portable.Certification.Prepared
namespace Portable.Certification.SparseResidual

/-- The least adequate shift can only reduce the set of nonzero residuals. -/
theorem support_mono (x : Int) {s t : Nat} (st : s ≤ t)
    (hn : x % (2:Int)^s ≠ 0) : x % (2:Int)^t ≠ 0 := by
  intro h
  have hd : (2:Int)^s ∣ (2:Int)^t := by
    refine ⟨2^(t-s), ?_⟩
    rw [← Int.pow_add, Nat.add_sub_of_le st]
  exact hn (Int.emod_eq_zero_of_dvd (Int.dvd_trans hd (Int.dvd_of_emod_eq_zero h)))

/-- The runtime uses the bit length of (peak - 1) / cap. The minus one
    preserves equality at an exact power-of-two boundary. -/
theorem shift_guard {peak cap : Nat} (hp : 0 < peak) (hc : 0 < cap) (s : Nat) :
    (peak - 1) / cap < 2^s ↔ peak ≤ 2^s * cap := by
  rw [Nat.div_lt_iff_lt_mul hc]
  omega

/-- On the branch where the original peak exceeds the safe quotient cap,
    this bit length is the least safe shift for the symmetric envelope. -/
theorem minimal_shift {peak cap : Nat} (hc : 0 < cap) (large : cap < peak) (s : Nat) :
    ((peak - 1) / cap).log2 + 1 ≤ s ↔ peak ≤ 2^s * cap := by
  have hn : (peak - 1) / cap ≠ 0 := by
    intro hz
    have lt := (Nat.div_lt_iff_lt_mul hc).mp (show (peak-1) / cap < 1 by omega)
    simp only [Nat.one_mul] at lt
    omega
  rw [← shift_guard (by omega) hc s, ← Nat.log2_lt hn]
  omega

/-- Arithmetic right shift and the low s bits are Euclidean quotient
    and remainder, even for a negative input. -/
theorem split_bits (x : Int) (s : Nat) :
    (x >>> s) = x / (2:Int)^s ∧
    ((BitVec.ofInt s x).toNat : Int) = x % (2:Int)^s := by
  rw [Int.shiftRight_eq_div_pow,BitVec.toNat_ofInt]
  simp only [Int.natCast_pow]
  exact ⟨rfl, Int.toNat_of_nonneg (Int.emod_nonneg x (Int.pow_ne_zero (by decide : (2:Int) ≠ 0)))⟩

/-- A low-word survey of a difference needs no full-width subtraction. -/
theorem survey (x y : Int) {s w : Nat} (sw : s ≤ w) :
    ((BitVec.ofInt w x - BitVec.ofInt w y).toInt % (2:Int)^s) =
      (x-y) % (2:Int)^s := by
  have hd : (2:Int)^s ∣ (2:Int)^w := by
    refine ⟨2^(w-s), ?_⟩
    rw [← Int.pow_add,Nat.add_sub_of_le sw]
  have neg : BitVec.ofInt w x - BitVec.ofInt w y = BitVec.ofInt w (x-y) := by
    rw [BitVec.sub_eq_add_neg,Int.sub_eq_add_neg,BitVec.ofInt_add,BitVec.ofInt_neg]
  rw [neg,BitVec.toInt_ofInt,← Int.emod_emod_of_dvd _ hd]
  have e := Int.bmod_emod (x:=x-y) (m:=2^w)
  simp only [Int.natCast_pow] at e
  change (x-y).bmod (2^w) % (2:Int)^w = (x-y) % (2:Int)^w at e
  rw [e,Int.emod_emod_of_dvd _ hd]

/-- A common upper bound on absolute input magnitudes controls both parts,
    including a negative dividend just below a multiple of B. -/
theorem parts {q low : Nat} {x b : Int} (pos : 0 < b)
    (hx : x.natAbs ≤ low) (cap : (low : Int) ≤ (q : Int)*b) :
    (x / b).natAbs ≤ q ∧ (x % b).natAbs ≤ b.toNat - 1 := by
  have up : x / b ≤ (q:Int) := Int.ediv_le_of_le_mul pos (by omega)
  have down : -(q:Int) ≤ x / b := by
    rw [Int.le_ediv_iff_mul_le pos, Int.neg_mul]
    omega
  have r := Int.emod_lt_of_pos x pos
  have p := Int.emod_nonneg x (by omega : b ≠ 0)
  omega

def trim (xs : Terms) : Terms := xs.filter fun t => t.1 != 0

/-- Column indices visit each nonzero left factor once, retaining order. -/
theorem trim_exact (xs : Terms) : dotZ (trim xs) = dotZ xs := by
  induction xs with
  | nil => rfl
  | cons t ts ih =>
    simp only [trim, List.filter_cons, dotZ, List.map_cons, List.sum_cons] at *
    by_cases h : t.1 = 0 <;> simp [h,ih]

def major (b : Int) (xs : Terms) : Terms := xs.map fun t => (t.1/b, t.2/b)
def mixed (b : Int) (xs : Terms) : Terms :=
  (xs.map fun t => (t.1%b, t.2/b)) ++ (xs.map fun t => (t.2%b, t.1/b))
def minor (b : Int) (xs : Terms) : Terms := xs.map fun t => (t.1%b, t.2%b)

/-- The low-low term needs a lookup from just one support. Its omission
    requires pointwise disjointness, never a small population estimate. -/
theorem disjoint (b : Int) (xs : Terms)
    (dis : ∀ t ∈ xs, t.1%b = 0 ∨ t.2%b = 0) : dotZ (trim (minor b xs)) = 0 := by
  rw [trim_exact]
  induction xs with
  | nil => rfl
  | cons t ts ih =>
    have h := ih (fun p hp => dis p (by simp [hp]))
    change (t.1%b)*(t.2%b) + dotZ (minor b ts) = 0
    rcases dis t (by simp) with l|r
    · simp [h,l]
    · simp [h,r]

theorem reconstruct (b : Int) (xs : Terms) :
    b*b*dotZ (major b xs) + b*dotZ (trim (mixed b xs)) +
      dotZ (trim (minor b xs)) = dotZ xs := by
  rw [trim_exact, trim_exact]
  induction xs with
  | nil => simp [major, mixed, minor, dotZ]
  | cons t ts ih =>
    have first := Int.emod_add_mul_ediv t.1 b
    have second := Int.emod_add_mul_ediv t.2 b
    simp only [major,mixed,minor,dotZ,List.map_append,List.sum_append,
      List.map_cons,List.sum_cons] at ih ⊢
    grind

/-- Either orientation gives exactly the same result. -/
theorem shorter_side (xs : Terms) :
    dotZ (xs.map fun t => (t.2,t.1)) = dotZ xs := by
  induction xs with
  | nil => rfl
  | cons t ts ih =>
    simp only [dotZ,List.map_cons,List.sum_cons] at *
    grind

def Safe (w q : Nat) (b : Int) (xs : Terms) : Prop :=
  Fits w q q (major b xs) ∧ Fits w (b.toNat-1) q (trim (mixed b xs)) ∧
    Fits w (b.toNat-1) (b.toNat-1) (trim (minor b xs))

private theorem prune {w a b : Nat} {xs : Terms} (h : Fits w a b xs) :
    Fits w a b (trim xs) :=
  partial_safe h (List.Perm.refl _) List.filter_sublist

theorem guards {w q peak : Nat} {b : Int} {xs : Terms}
    (pos : 0 < b) (h : ∀ t ∈ xs, t.1.natAbs ≤ peak ∧ t.2.natAbs ≤ peak)
    (cap : (peak : Int) ≤ (q : Int)*b)
    (big : xs.length * (q*q) ≤ bound w)
    (cross : 2 * xs.length * ((b.toNat-1)*q) ≤ bound w)
    (small : xs.length * ((b.toNat-1)*(b.toNat-1)) ≤ bound w) :
    Safe w q b xs := by
  refine ⟨⟨?_,by simpa [major] using big⟩, prune ⟨?_,?_⟩, prune ⟨?_,by simpa [minor] using small⟩⟩
  · intro u hu
    obtain ⟨t,ht,rfl⟩ := List.mem_map.mp hu
    exact ⟨(parts pos (h t ht).1 cap).1, (parts pos (h t ht).2 cap).1⟩
  · intro u hu
    rcases List.mem_append.mp hu with hl|hr
    · obtain ⟨t,ht,rfl⟩ := List.mem_map.mp hl
      exact ⟨(parts pos (h t ht).1 cap).2, (parts pos (h t ht).2 cap).1⟩
    · obtain ⟨t,ht,rfl⟩ := List.mem_map.mp hr
      exact ⟨(parts pos (h t ht).2 cap).2, (parts pos (h t ht).1 cap).1⟩
  · simpa [mixed,Nat.two_mul] using cross
  · intro u hu
    obtain ⟨t,ht,rfl⟩ := List.mem_map.mp hu
    exact ⟨(parts pos (h t ht).1 cap).2, (parts pos (h t ht).2 cap).2⟩

/-- Refinement via signed machine accumulators and a possibly wider output.
    The three shifted contributions can wrap modulo the output width. -/
def run (w out : Nat) (b : Int) (xs : Terms) : Int :=
  (Radix.combine out [((machine w (major b xs)).toInt,b*b),
    ((machine w (trim (mixed b xs))).toInt,b),
    ((machine w (trim (minor b xs))).toInt,1)]).toInt

theorem exact {w out q : Nat} {b : Int} {xs : Terms}
    (hw : 0 < w) (ho : 0 < out) (safe : Safe w q b xs)
    (lo : -(2^(out-1) : Int) ≤ dotZ xs) (hi : dotZ xs < (2:Int)^(out-1)) :
    run w out b xs = dotZ xs := by
  unfold run
  rw [exact_dot hw safe.1, exact_dot hw safe.2.1, exact_dot hw safe.2.2]
  have value : dotZ [(dotZ (major b xs), b*b), (dotZ (trim (mixed b xs)), b),
      (dotZ (trim (minor b xs)), 1)] = dotZ xs := by
    have h := reconstruct b xs
    change dotZ (major b xs)*(b*b) + (dotZ (trim (mixed b xs))*b +
      (dotZ (trim (minor b xs))*1 + 0)) = dotZ xs
    grind
  rw [Radix.packed out _ ho (by rw [value]; exact lo) (by rw [value]; exact hi), value]

/-- Each job may take its own safe orientation. Map preserves every occurrence. -/
theorem ordered {w out q : Nat} {b : Int} (jobs : List Terms)
    (hw : 0 < w) (ho : 0 < out)
    (ok : ∀ xs ∈ jobs, Safe w q b xs ∧ -(2^(out-1) : Int) ≤ dotZ xs ∧
      dotZ xs < (2:Int)^(out-1)) :
    jobs.map (run w out b) = jobs.map dotZ := by
  apply List.map_congr_left
  intro xs hx
  obtain ⟨safe,lo,hi⟩ := ok xs hx
  exact exact hw ho safe lo hi

end Portable.Certification.SparseResidual
