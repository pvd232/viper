import Portable.Certification.Moments
import Portable.Certification.Cost

/-! Reconstruct arbitrary digit products and rescaled coordinate groups. -/
namespace Portable.Certification.Prepared

/-- Least significant digit first. A final high digit can carry either sign. -/
def digitsValue (b : Int) : List Int → Int
  | [] => 0
  | x :: xs => x + b * digitsValue b xs

/-- A centered split followed by any correct encoding of the quotient. -/
theorem digit_step (x h : Int) (pos : 0 < h) (xs : List Int)
    (rest : digitsValue (2*h) xs = (x+h)/(2*h)) :
    let d := x - 2*h*((x+h)/(2*h))
    digitsValue (2*h) (d :: xs) = x ∧ -h ≤ d ∧ d < h := by
  have split := gram_split x h pos
  dsimp only [digitsValue]
  rw [rest, Int.add_comm]
  exact split

private theorem scale_digits (b x : Int) (ys : List Int) :
    digitsValue b (ys.map fun y => x*y) = x * digitsValue b ys := by
  induction ys with
  | nil => simp [digitsValue]
  | cons y ys ih =>
    simp only [List.map_cons, digitsValue, ih]
    grind

/-- Every ordered digit pair contributes at the sum of its positions. -/
theorem digit_product (b : Int) (xs ys : List Int) :
    digitsValue b (xs.map fun x => digitsValue b (ys.map fun y => x*y)) =
      digitsValue b xs * digitsValue b ys := by
  induction xs with
  | nil => simp [digitsValue]
  | cons x xs ih =>
    rw [List.map_cons, digitsValue, ih, scale_digits, digitsValue]
    grind

/-- This is the row-norm hypothesis required by gram_bound. -/
theorem digit_norm (xs : List Int) (h : Nat)
    (small : ∀ x ∈ xs, x.natAbs ≤ h) (safe : xs.length * (h*h) ≤ 2^53) :
    (xs.map fun x => x.natAbs*x.natAbs).sum ≤ 2^53 := by
  apply Nat.le_trans _ safe
  clear safe
  induction xs with
  | nil => simp
  | cons x xs ih =>
    have a := small x (by simp)
    have r := ih (fun y hy => small y (by simp [hy]))
    rw [List.map_cons, List.sum_cons, List.length_cons, Nat.succ_mul, Nat.add_comm _ (h*h)]
    exact Nat.add_le_add (Nat.mul_le_mul a a) r

private theorem permuted_dot {xs ys : List (Int × Int)} (p : xs.Perm ys) :
    dotZ xs = dotZ ys := by
  induction p with
  | nil => rfl
  | cons x p ih => simp only [dotZ, List.map_cons, List.sum_cons] at ih ⊢; omega
  | swap => simp only [dotZ, List.map_cons, List.sum_cons]; omega
  | trans _ _ a b => exact a.trans b

/-- Reorder matched coordinate pairs together. Scaling both inputs squares
the factor. A unit scale gives the ordinary contiguous tile rule. -/
theorem grouped_dot (xs bulk tail : List (Int × Int)) (s : Int)
    (cover : xs.Perm ((bulk.map fun p => (s*p.1, s*p.2)) ++ tail)) :
    dotZ xs = s*s*dotZ bulk + dotZ tail := by
  rw [permuted_dot cover]
  clear cover
  induction bulk with
  | nil => simp [dotZ]
  | cons p ps ih =>
    simp only [dotZ, List.map_cons, List.cons_append, List.sum_cons] at ih ⊢
    grind

end Portable.Certification.Prepared
