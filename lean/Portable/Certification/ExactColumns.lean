import Portable.Certification.ColumnPlans
import Portable.Certification.VectorPlanes

/-! Correctness of affine propagation and digit-plane contraction.
    Machine reductions assume nearest binary64 arithmetic on the integer grid.
    The literal screen assumes the supplied error budget bounds the operations. -/
namespace Portable.Certification.ExactColumns

open Portable.Certification.Prepared Portable.Certification.Radix
open Portable.Certification.Accumulation

/-- Shift a literal past an existing coefficient without crossing a division. -/
theorem affine (x a b c : Int) :
    a*(x+c)+b = a*x+(b+a*c) ∧ a*(x-c)+b = a*x+(b-a*c) ∧
    a*(c-x)+b = (-a)*x+(b+a*c) ∧ a*(x*c)+b = (a*c)*x+b := by
  grind

/-- Common factor removal, including flipping a negative denominator. -/
theorem cancel (x a b d g : Rat) (hd : d ≠ 0) (hg : g ≠ 0) :
    ((g*a)*x+g*b)/(g*d) = (a*x+b)/d := by
  grind

theorem guardPreserved {E A B : Type} (check : Except E A) (f g : A → B)
    (same : ∀ a, f a = g a) : check.map f = check.map g := by
  cases check <;> simp [Except.map, same]

/-- Widen by sixteen error units, reserving four for rounding each
    endpoint and four for the constant and residual additions together. -/
theorem enclosure (v exact lo hi e : Rat) (unit : 0 ≤ e)
    (residual : v-4*e ≤ exact ∧ exact ≤ v+4*e)
    (lower : lo ≤ (v-16*e)+4*e) (upper : (v+16*e)-4*e ≤ hi) :
    lo ≤ exact ∧ exact ≤ hi := by
  grind

/-- Both endpoint tests use this implication, including the final outer addition. -/
theorem screened {A : Type} (round : Rat → A) (s v exact r : Rat)
    (covers : v-r ≤ exact ∧ exact ≤ v+r)
    (bin : ∀ a x b, a ≤ x → x ≤ b → round a = round b → round x = round a)
    (same : round (s+(v-r)) = round (s+(v+r))) :
    round (s+exact) = round (s+(v-r)) := by
  exact bin _ _ _ (by grind) (by grind) same

/-- Reserve one bit per operand for differences and one bit of headroom. -/
theorem budget (n s k : Nat) (size : n ≤ 2^s) (bits : s+2*(k+1) ≤ 52) :
    n * (2^(k+1)*2^(k+1)) ≤ 2^52 := by
  apply Nat.le_trans (Nat.mul_le_mul_right _ size)
  rw [← Nat.pow_add, ← Nat.pow_add]
  exact Nat.pow_le_pow_right (by decide) (by omega)

/-- At most six ordered terms (including mirrored entries) per diagonal. -/
theorem diagonal (xs : List Int) (size : xs.length ≤ 6)
    (cap : ∀ x ∈ xs, -(2^53) ≤ x ∧ x ≤ 2^53) :
    (Int64.ofInt xs.sum).toInt = xs.sum := by
  have h := ColumnPlans.rowBound xs (2^53) cap
  apply Int64.toInt_ofInt_of_le <;> omega

theorem cell {n k s : Nat} (size : n ≤ 2^s) (bits : s+2*(k+1) ≤ 52)
    (t : Tree) (q : Int → Int) (near : Nearest 53 q)
    (len : (terms t).length = n)
    (digits : ∀ p ∈ terms t, p.1.natAbs ≤ 2^(k+1) ∧ p.2.natAbs ≤ 2^(k+1)) :
    run q t = dotZ (terms t) := by
  apply ColumnPlans.digitTree t _ _ q near digits
  rw [len]
  exact Nat.lt_of_le_of_lt (budget n s k size bits) (by decide)

theorem mirror (x y w : Int) : w*(x*y)+w*(y*x) = w*(2*(x*y)) := by grind

def horner (b : Int) (xs : List Int) : Int :=
  xs.foldl (fun z t => z*b+t) 0

theorem reconstruct (b a : Int) (xs : List Int) :
    xs.foldl (fun z t => z*b+t) a = a*b^xs.length + horner b xs := by
  induction xs generalizing a with
  | nil => simp [horner]
  | cons x xs ih =>
    rw [List.foldl_cons, ih, List.length_cons, Int.pow_succ]
    unfold horner
    rw [List.foldl_cons, ih]
    unfold horner
    grind

theorem diagonalWeight (b x y : Int) (i j : Nat) :
    (b^i*x)*(b^j*y) = b^(i+j)*(x*y) := by
  rw [Int.pow_add]
  grind

private theorem plusSum {A : Type} (xs : List A) (f g : A → Int) :
    (xs.map (fun i => f i + g i)).sum =
    (xs.map f).sum + (xs.map g).sum := by
  induction xs with
  | nil => simp
  | cons i tail ih => simp only [List.map_cons,List.sum_cons,ih]; omega

private theorem scaleSum {A : Type} (xs : List A) (s : Int) (f : A → Int) :
    (xs.map (fun i => s * f i)).sum = s * (xs.map f).sum := by
  induction xs with
  | nil => simp
  | cons i tail ih => simp only [List.map_cons,List.sum_cons,ih,Int.mul_add]

private theorem swapSum {A B : Type} (xs : List A) (ys : List B) (f : A → B → Int) :
    (xs.map (fun i => (ys.map (f i)).sum)).sum =
    (ys.map (fun j => (xs.map (fun i => f i j)).sum)).sum := by
  induction xs with
  | nil =>
    induction ys with
    | nil => rfl
    | cons y tail ih =>
      simp only [List.map_nil, List.sum_nil, List.map_cons, List.sum_cons, Int.zero_add] at *
      exact ih
  | cons i tail ih =>
    simp only [List.map_cons,List.sum_cons,ih]
    rw [plusSum]

def restore {I : Type} (is : List I) (w : I → Int) (d : I → Int) :=
  (is.map fun i => w i * d i).sum

theorem outer {I J : Type} (is : List I) (js : List J)
    (u : I → Int) (v : J → Int) (a : I → Int) (b : J → Int) :
    (is.map (fun i => (js.map (fun j => (u i*v j)*(a i*b j))).sum)).sum =
      restore is u a * restore js v b := by
  induction is with
  | nil => simp [restore]
  | cons i tail ih =>
    simp only [List.map_cons, List.sum_cons, ih]
    have h : (js.map (fun j => (u i*v j)*(a i*b j))).sum = u i*a i*restore js v b := by
      unfold restore
      rw [← scaleSum]
      congr 1
      apply List.map_congr_left
      intros
      grind
    rw [h]
    simp only [restore, List.map_cons, List.sum_cons, Int.add_mul]

/-- A batch of individually bounded binary64 dot products reconstructs the
    exact dot for arbitrary signed plane weights and arbitrary coordinates. -/
theorem fused {I J K : Type} (is : List I) (js : List J) (ks : List K)
    (u : I → Int) (v : J → Int) (x : K → I → Int) (y : K → J → Int)
    (entry : I → J → Int)
    (correct : ∀ i j, entry i j = (ks.map fun k => x k i * y k j).sum) :
    (is.map (fun i => (js.map (fun j => (u i*v j)*entry i j)).sum)).sum =
    (ks.map fun k => restore is u (x k) * restore js v (y k)).sum := by
  have inner (i : I) :
      (js.map (fun j => (u i*v j)*entry i j)).sum =
      (ks.map (fun k => (js.map (fun j => (u i*v j)*(x k i*y k j))).sum)).sum := by
    rw [swapSum ks js (fun k j => (u i*v j)*(x k i*y k j))]
    simp only [correct, scaleSum]
  simp only [inner]
  rw [swapSum is ks (fun i k => (js.map (fun j => (u i*v j)*(x k i*y k j))).sum)]
  simp only [outer]

/-- A stored exact intermediate can be reused by every downstream rational expression. -/
theorem compose {A : Type} (n d : Int) (x : Rat) (hd : 0 < d)
    (represented : (n : Rat) = x*(d : Rat)) (next : Rat → A) :
    next ((n : Rat)/(d : Rat)) = next x := by
  have h : (d : Rat) ≠ 0 := by
    have : d ≠ 0 := by omega
    exact_mod_cast this
  rw [represented]
  congr 1
  grind

end Portable.Certification.ExactColumns
