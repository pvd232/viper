import Portable.Certification.Adaptive

/-! Exact quadratic reductions on integer values, independent of layout. -/
namespace Portable.Certification.Prepared

/-- Squaring may discard a sign, even when coordinates are permuted. -/
theorem magnitude_energy (xs : List Int) :
    (xs.map fun x => (x.natAbs : Int) * x.natAbs).sum =
      (xs.map fun x => x*x).sum := by
  induction xs with
  | nil => simp
  | cons x xs ih =>
    simp only [List.map_cons, List.sum_cons, ih]
    rcases Int.natAbs_eq x with h | h <;> grind

/-- Grouping any disjoint cover by scale preserves every squared term. -/
theorem scaled_energy (xs : List Int) (groups : List (Int × List Int))
    (cover : xs.Perm (groups.flatMap fun g => g.2.map fun x => g.1*x)) :
    (xs.map fun x => x*x).sum =
      (groups.map fun g => g.1*g.1*(g.2.map fun x => x*x).sum).sum := by
  have same (as' bs : List Int) (h : as'.Perm bs) : as'.sum = bs.sum := by
    induction h with
    | nil => rfl
    | cons x p ih => simp only [List.sum_cons]; omega
    | swap => simp only [List.sum_cons]; omega
    | trans _ _ a b => exact a.trans b
  rw [same _ _ (cover.map (fun x => x*x))]
  clear cover
  induction groups with
  | nil => simp
  | cons g rest ih =>
    have scale (s : Int) (ys : List Int) :
        ((ys.map fun y => s*y).map fun x => x*x).sum =
          s*s*(ys.map fun y => y*y).sum := by
      induction ys with
      | nil => simp
      | cons y ys h =>
        simp only [List.map_cons, List.sum_cons]
        grind
    rw [List.flatMap_cons, List.map_append, List.sum_append, ih, scale]
    rfl

/-- One pass can accumulate the two squares and the mixed term independently. -/
theorem fused_energy (ps : List (Int × Int)) (b : Int) :
    (ps.map fun p => (b*p.1+p.2)*(b*p.1+p.2)).sum =
      b*b*(ps.map fun p => p.1*p.1).sum +
      2*b*(ps.map fun p => p.1*p.2).sum + (ps.map fun p => p.2*p.2).sum := by
  induction ps with
  | nil => simp
  | cons p rest ih =>
    simp only [List.map_cons, List.sum_cons]
    grind

/-- A guard on the maximum covers every partial sum in any order.
Use 64 bits for each group and 128 bits for the reconstruction. -/
theorem energy_bound (ps : List (Nat × Nat)) (m n bits : Nat)
    (small : ∀ p ∈ ps, p.1 ≤ m ∧ p.2 ≤ m)
    (count : ps.length ≤ n) (guard : n*(m*m) < 2^bits) :
    (ps.map fun p => p.1*p.2).sum < 2^bits := by
  apply Nat.lt_of_le_of_lt _ guard
  apply Nat.le_trans _ (Nat.mul_le_mul_right (m*m) count)
  clear count guard
  induction ps with
  | nil => simp
  | cons p rest ih =>
    obtain ⟨a,b⟩ := small p (by simp)
    have tail := ih (fun q h => small q (by simp [h]))
    rw [List.map_cons, List.sum_cons, List.length_cons, Nat.succ_mul, Nat.add_comm _ (m*m)]
    exact Nat.add_le_add (Nat.mul_le_mul a b) tail

/-- The host reconstructs the exact integer from two output limbs. -/
theorem energy_limbs (x : Nat) (safe : x < 2^128) :
    x / 2^64 < 2^64 ∧ x / 2^64 * 2^64 + x % 2^64 = x := by
  omega

end Portable.Certification.Prepared
