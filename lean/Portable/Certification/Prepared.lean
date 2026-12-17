import Std

/-! Exact fixed-width arithmetic on integer coordinates with a common unit. -/
namespace Portable.Certification.Prepared

abbrev limit : Nat := 2^63 - 1

private theorem exact64 (x : Int) (h : x.natAbs ≤ limit) :
    (Int64.ofInt x).toInt = x := by
  apply Int64.toInt_ofInt_of_le <;> unfold limit at h <;> omega

private theorem nowrap (x : Int) (h : x.natAbs ≤ limit) :
    x.bmod (2^64) = x := by
  apply Int.bmod_eq_of_le <;> unfold limit at h <;> omega

/-- The sum of two magnitude bounds licenses a signed vector difference. -/
theorem sub_exact (x y : Int) (a b : Nat)
    (hx : x.natAbs ≤ a) (hy : y.natAbs ≤ b) (safe : a + b ≤ limit) :
    (Int64.ofInt x - Int64.ofInt y).toInt = x - y ∧ (x-y).natAbs ≤ a+b := by
  have bound := Nat.le_trans (Int.natAbs_sub_le x y) (Nat.add_le_add hx hy)
  rw [Int64.toInt_sub, exact64 x (by omega), exact64 y (by omega),
      nowrap _ (Nat.le_trans bound safe)]
  exact ⟨rfl, bound⟩

/-- Signed products and sums, with the same pairing as the integer oracle. -/
def dot64 : List (Int × Int) → Int64
  | [] => 0
  | (x,y) :: rest => Int64.ofInt x * Int64.ofInt y + dot64 rest

def dotZ (pairs : List (Int × Int)) : Int :=
  (pairs.map fun p => p.1 * p.2).sum

/-- Every partial sum fits. No product or accumulation can wrap. -/
theorem dot_exact (pairs : List (Int × Int)) (a b : Nat)
    (ha : a ≤ limit) (hb : b ≤ limit)
    (inputs : ∀ p ∈ pairs, p.1.natAbs ≤ a ∧ p.2.natAbs ≤ b)
    (safe : pairs.length * (a*b) ≤ limit) :
    (dot64 pairs).toInt = dotZ pairs ∧
    (dotZ pairs).natAbs ≤ pairs.length * (a*b) := by
  induction pairs with
  | nil => simp [dot64, dotZ]
  | cons p rest ih =>
    rcases p with ⟨x,y⟩
    obtain ⟨hx, hy⟩ := inputs (x,y) (by simp)
    have prod : (x*y).natAbs ≤ a*b := by
      rw [Int.natAbs_mul]
      exact Nat.mul_le_mul hx hy
    rw [List.length_cons, Nat.succ_mul] at safe ⊢
    obtain ⟨eq, tail⟩ := ih (fun p h => inputs p (by simp [h])) (by omega)
    have bound := Int.natAbs_add_le (x*y) (dotZ rest)
    change (dot64 ((x,y) :: rest)).toInt = x*y + dotZ rest ∧
      (x*y + dotZ rest).natAbs ≤ rest.length * (a*b) + a*b
    rw [dot64, Int64.toInt_add, Int64.toInt_mul, exact64 x (Nat.le_trans hx ha),
      exact64 y (Nat.le_trans hy hb), nowrap (x*y) (by omega), eq,
      nowrap (x*y + dotZ rest) (by omega)]
    exact ⟨rfl, by omega⟩

/-- A common rational unit can be applied twice after the integer dot. -/
theorem restore_scale (pairs : List (Int × Int)) (u : Rat) :
    (pairs.map (fun p => ((p.1 : Rat) * u) * ((p.2 : Rat) * u))).sum =
      (dotZ pairs : Rat) * (u*u) := by
  induction pairs with
  | nil => simp [dotZ]
  | cons p rest ih =>
    simp only [List.map_cons, List.sum_cons]
    rw [ih]
    simp only [dotZ, List.map_cons, List.sum_cons, Rat.intCast_add, Rat.intCast_mul]
    grind

end Portable.Certification.Prepared
