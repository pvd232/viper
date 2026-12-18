import Portable.Binary32
import Portable.Certification.Energy

/-! A running sum gives every unordered dot once, without a matrix of products. -/
namespace Portable.Certification.Prepared

/-- Remove a common binary scale directly from a word. An exponent of
zero uses no hidden bit. Either sign of zero can use every base. -/
def directUnits (w base : Nat) : Int :=
  let e := (w / 2^23) % 256
  let m := w % 2^23 + (if e = 0 then 0 else 2^23)
  let v : Nat := m * 2^((e-1)-base)
  if w < 2^31 then v else -(v : Int)

/-- The shift removed from units32 is base = lowest nonzero level minus one. -/
theorem direct_units (w base : Nat)
    (span : base ≤ (w / 2^23) % 256 - 1 ∨
      ((w / 2^23) % 256 = 0 ∧ w % 2^23 = 0)) :
    units32 w = directUnits w base * (2:Int)^base := by
  have scale (m e : Nat) (h : base ≤ e) :
      (m * 2^e : Nat) = (m * 2^(e-base)) * 2^base := by
    rw [Nat.mul_assoc, ← Nat.pow_add, Nat.sub_add_cancel h]
  unfold units32 directUnits
  dsimp only
  by_cases zero : (w / 2^23) % 256 = 0
  · rcases span with h | ⟨_,h⟩
    · have : base = 0 := by omega
      simp [zero,this]
    · simp [zero,h]
  · have h : base ≤ (w / 2^23) % 256 - 1 := by omega
    simp only [ite_eq_right zero, Nat.add_comm (w % 2^23), scale _ _ h]
    split <;> simp [Int.neg_mul]

/-- Process an arbitrary suffix with an initial prefix sum and accumulator. -/
theorem prefix_products (xs : List Int) (s a : Int) :
    xs.foldl (fun p x => (p.1+x, p.2+p.1*x)) (s,a) =
      (s+xs.sum, a+s*xs.sum+pairSum xs) := by
  induction xs generalizing s a with
  | nil => simp [pairSum]
  | cons x rest ih =>
    rw [List.foldl_cons, ih, List.sum_cons, pairSum]
    simp only [Prod.mk.injEq]
    constructor <;> grind

/-- Adding the per-coordinate prefix results agrees with the energy identity. -/
theorem prefix_panel (cols : List (List Int)) :
    (cols.map fun xs =>
      (xs.foldl (fun p x => (p.1+x,p.2+p.1*x)) (0,0)).2).sum =
      ((cols.map fun xs => xs.sum*xs.sum).sum -
       (cols.map fun xs => (xs.map fun x => x*x).sum).sum) / 2 := by
  rw [panel_total]
  simp [prefix_products]

/-- Bound any partial accumulation by the number of processed products
times the maximum coordinate and the maximum prefix magnitude. -/
theorem prefix_bound (ps : List (Int × Int)) (n w m : Nat)
    (count : ps.length ≤ w*n)
    (small : ∀ p ∈ ps, p.1.natAbs ≤ n*m ∧ p.2.natAbs ≤ m)
    (safe : w*((n*m)*(n*m)) < 2^127) : (dotZ ps).natAbs < 2^127 := by
  have reorder : w*((n*m)*(n*m)) = w*n*((n*m)*m) := by grind
  rw [reorder] at safe
  apply Nat.lt_of_le_of_lt _ safe
  apply Nat.le_trans _ (Nat.mul_le_mul_right _ count)
  clear count safe
  induction ps with
  | nil => simp [dotZ]
  | cons p ps ih =>
    obtain ⟨a,b⟩ := small p (by simp)
    have tail := ih (fun q h => small q (by simp [h]))
    change (p.1*p.2 + dotZ ps).natAbs ≤ _
    rw [List.length_cons, Nat.succ_mul, Nat.add_comm _ (n*m*m)]
    apply Nat.le_trans (Int.natAbs_add_le _ _)
    rw [Int.natAbs_mul]
    exact Nat.add_le_add (Nat.mul_le_mul a b) tail

end Portable.Certification.Prepared
