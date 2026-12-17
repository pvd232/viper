import Portable.Certification.Radix

/-! Algebra at the boundary of the prepared column evaluator.

The reduction-tree lemma assumes nearest integer rounding at binary64 precision.
The screening lemma assumes the supplied interval encloses the real result.
Screen.packet_sound discharges enclosure on the executable packet path.
The generic lemmas here remain independent of the numerical producer.
-/
namespace Portable.Certification.ColumnPlans

open Portable.Certification.Accumulation Portable.Certification.Prepared
open Portable.Certification.Radix

theorem square (x : Rat) : x^2 = x*x := by
  grind
theorem positiveProduct (a b : Int) (ha : 0 < a) (hb : 0 < b) :
    0 < a * b := Int.mul_pos ha hb
theorem normalize (a b : Int) (hb : 0 < b) :
    (if b < 0 then (-a, -b) else (a,b))=(a,b) := by
  simp [show ¬ b < 0 by omega]
theorem distanceDigits (a b c d r : Int) :
    ((a*r+b)-(c*r+d))^2 = (a-c)^2*r^2 + 2*r*(a-c)*(b-d) + (b-d)^2 := by
  grind
theorem zipDot (xs ys : List Rat) :
    (List.zipWith (fun x y => x*y) xs ys).sum =
    ((List.zip xs ys).map (fun p => p.1*p.2)).sum := by
  induction xs generalizing ys with
  | nil => simp
  | cons x xs ih =>
    cases ys with
    | nil => simp
    | cons y ys => simp [ih]
theorem mapSquare (xs : List Rat) :
    (xs.map (fun x => x^2)).sum = (List.zipWith (fun x y => x*y) xs xs).sum := by
  induction xs with
  | nil => simp
  | cons a xs ih =>
    simp only [List.map_cons, List.zipWith_cons_cons, List.sum_cons, ih]
    rw [square a]
theorem sumShift (xs : List Int) (m : Int) :
    (xs.map (fun x => (x-m)^2)).sum =
    (xs.map (fun x => x^2)).sum - 2*m*xs.sum + xs.length*m^2 := by
  induction xs with
  | nil => simp
  | cons x xs ih =>
    simp only [List.map_cons, List.sum_cons, List.length_cons, Int.natCast_add, Int.natCast_one, ih]
    grind
theorem rowBound (xs : List Int) (m : Int) (h : ∀ x ∈ xs, -m ≤ x ∧ x ≤ m) :
    -(xs.length*m) ≤ xs.sum ∧ xs.sum ≤ xs.length*m := by
  induction xs with
  | nil => simp
  | cons x xs ih =>
    have hx := h x (by simp)
    have rest := ih (fun y hy => h y (by simp [hy]))
    simp only [List.sum_cons, List.length_cons, Int.natCast_add, Int.natCast_one, Int.add_mul, Int.one_mul]
    omega
theorem moment (n q s : Rat) (hn : 0 < n) :
    q / n - (s / n)^2 = (n*q-s*s)/(n*n) := by
  have h : n ≠ 0 := by grind
  grind
theorem stepBound (x y m : Int) (a : -m ≤ x ∧ x ≤ m) (b : -m ≤ y ∧ y ≤ m) :
    -(m*m) ≤ x*y ∧ x*y ≤ m*m := by
  have hm : 0 ≤ m := by omega
  by_cases hx : x ≥ 0
  · have h₁ := Int.mul_nonneg (show 0 ≤ m-x by omega) hm
    have h₂ := Int.mul_nonneg hx (show 0 ≤ m-y by omega)
    have h₃ := Int.mul_nonneg hx (show 0 ≤ m+y by omega)
    grind
  · have h₁ := Int.mul_nonneg (show 0 ≤ m+x by omega) hm
    have h₂ := Int.mul_nonneg (show 0 ≤ -x by omega) (show 0 ≤ m-y by omega)
    have h₃ := Int.mul_nonneg (show 0 ≤ -x by omega) (show 0 ≤ m+y by omega)
    grind
theorem roundInterval {α β : Type} [LE α] [LE β]
    (f : α → β) (mono : ∀ a b, a ≤ b → f a ≤ f b)
    (antisymm : ∀ a b : β, a ≤ b → b ≤ a → a=b)
    (lo x hi : α) (l : lo ≤ x) (r : x ≤ hi) (same : f lo=f hi) : f x=f lo := by
  have h := mono x hi r
  rw [← same] at h
  exact antisymm _ _ h (mono lo x l)

/-- A product of nonnegative numerator bounds is preserved under all
    regroupings of the terms, including a fused multiply and add. -/
theorem digitTree (t : Tree) (a b : Nat) (q : Int → Int)
    (near : Nearest 53 q)
    (digits : ∀ p ∈ terms t, p.1.natAbs ≤ a ∧ p.2.natAbs ≤ b)
    (safe : (terms t).length * (a*b) < 2^53) :
    run q t = dotZ (terms t) := by
  apply tree_exact (a := a) (b := b) near
  refine ⟨digits, ?_⟩
  change (terms t).length * (a*b) ≤ 2^53 - 1
  omega

/-- Inductively reconstruct the square of any number of weighted digits.
    The cross term is doubled in the unbounded accumulator. -/
def triangular : List Int → Int
  | [] => 0
  | d :: ds => d*d + 2*d*ds.sum + triangular ds

theorem triangularExact (ds : List Int) : triangular ds = ds.sum^2 := by
  induction ds with
  | nil => simp [triangular]
  | cons d ds ih =>
    rw [triangular, List.sum_cons, ih]
    grind

theorem positiveSum (a b : Int) (ha : 0 < a) (hb : 0 < b) : 0 < a + b := by
  omega

/-- The Python variance plan restores the common denominator once. -/
theorem scaledVariance (n q s d : Rat) (hn : 0 < n) (hd : 0 < d) :
    q / (d*d) / n - (s/d/n)^2 = (n*q-s*s)/((n*n)*(d*d)) := by
  have nz : n ≠ 0 := by grind
  have dz : d ≠ 0 := by grind
  grind

/-- The product of two signed digits can use the sum of the two axis bounds. -/
theorem diffBound (x y : Int) (a : Nat) (hx : x.natAbs ≤ a) (hy : y.natAbs ≤ a) :
    (x-y).natAbs ≤ a+a :=
  Nat.le_trans (Int.natAbs_sub_le _ _) (Nat.add_le_add hx hy)

end Portable.Certification.ColumnPlans
