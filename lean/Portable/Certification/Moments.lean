import Portable.Certification.Gram
import Portable.Certification.Statistics

/-! Exact reductions of integer numerators with one shared denominator. -/
namespace Portable.Certification.Prepared

open Portable.Rational
open Portable.Certification.Rational

/-- A linear reduction can combine matching quadrant totals before shifting. -/
theorem sum_planes (ps : List (Int × Int × Int × Int)) (b : Int) :
    (ps.map fun p => b*b*p.1 + b*(p.2.1+p.2.2.1) + p.2.2.2).sum =
      b*b*(ps.map fun p => p.1).sum +
      b*((ps.map fun p => p.2.1).sum + (ps.map fun p => p.2.2.1).sum) +
      (ps.map fun p => p.2.2.2).sum := by
  induction ps with
  | nil => simp
  | cons p rest ih =>
    simp only [List.map_cons, List.sum_cons]
    grind

/-- Every partial plane sum fits the signed accumulator under the count guard.
Repeated requests count separately. The bound holds in any order. -/
theorem plane_safe (xs : List Int) (count bound : Nat)
    (terms : ∀ x ∈ xs, x.natAbs ≤ bound)
    (size : xs.length ≤ count) (safe : count*bound ≤ limit) :
    xs.sum.natAbs ≤ limit := by
  apply Nat.le_trans _ (Nat.le_trans (Nat.mul_le_mul_right bound size) safe)
  clear size safe
  induction xs with
  | nil => simp
  | cons x rest ih =>
    have head := terms x (by simp)
    have tail := ih (fun y h => terms y (by simp [h]))
    rw [List.length_cons, Nat.succ_mul, Nat.add_comm, List.sum_cons]
    exact Nat.le_trans (Int.natAbs_add_le _ _) (Nat.add_le_add head tail)

/-- One pass accumulates both moments with no restriction on their width. -/
theorem fold_moments (xs : List Int) (s q : Int) :
    xs.foldl (fun a x => (a.1+x, a.2+x*x)) (s,q) =
      (s+xs.sum, q+(xs.map fun x => x*x).sum) := by
  induction xs generalizing s q with
  | nil => simp
  | cons x rest ih =>
    simp only [List.foldl_cons, List.map_cons, List.sum_cons, ih, Int.add_assoc]

/-- One exact division suffices for the entire sum. -/
theorem shared_total (xs : List Int) (d : Rat) :
    (xs.map fun (x : Int) => (x : Rat)/d).sum = (xs.sum : Rat)/d := by
  induction xs with
  | nil => simp [Rat.div_def, Rat.zero_mul]
  | cons x rest ih =>
    simp only [List.map_cons, List.sum_cons, Rat.intCast_add, Rat.div_def]
    grind

private theorem nat_nonzero (n : Nat) (h : n ≠ 0) : (n : Rat) ≠ 0 := by
  intro he
  exact h ((Rat.natCast_inj (a := n) (b := 0)).mp he)

private theorem inv_product (x y : Rat) (hx : x ≠ 0) (hy : y ≠ 0) :
    (x*y)⁻¹ = x⁻¹*y⁻¹ := by
  have a := Rat.mul_inv_cancel x hx
  have b := Rat.mul_inv_cancel y hy
  have nz : x*y ≠ 0 := by intro h; grind
  have c := Rat.mul_inv_cancel (x*y) nz
  grind

/-- The common scale and the occurrence count enter the denominator once. -/
theorem shared_mean (xs : List Int) (d : Rat) (hd : d ≠ 0) (hx : xs ≠ []) :
    mean ((xs.map fun (x : Int) => (x : Rat)/d).map some) =
      some ((xs.sum : Rat)/(d * (xs.length : Rat))) := by
  apply (mean_iff ..).mpr
  refine ⟨_,rfl,by simp [hx],?_⟩
  have hn := nat_nonzero xs.length (by simp [hx])
  rw [shared_total, List.length_map, Rat.div_def, Rat.div_def, Rat.div_def,
      inv_product d _ hd hn]
  grind

private theorem deviations (xs : List Int) (d c : Rat) :
    (xs.map fun (x : Int) => ((x : Rat)/d-c)^2).sum =
      (((xs.map fun x => x*x).sum : Int) : Rat)*d⁻¹*d⁻¹ -
      2*(xs.sum : Rat)*d⁻¹*c + (xs.length : Rat)*c*c := by
  induction xs with
  | nil => simp only [List.map_nil, List.sum_nil, List.length_nil, Rat.intCast_zero]; grind
  | cons x rest ih =>
    rw [List.map_cons, List.sum_cons, ih]
    simp only [List.map_cons, List.sum_cons, List.length_cons, Rat.natCast_add,
      Rat.intCast_add, Rat.intCast_mul, Rat.div_def, Rat.pow_succ, Rat.pow_zero]
    grind

/-- The integer formula agrees with the original mean of squared deviations. -/
theorem shared_variance (xs : List Int) (d : Rat) (hd : d ≠ 0) (hx : xs ≠ []) :
    populationVariance ((xs.map fun (x : Int) => (x : Rat)/d).map some) =
      some (((xs.length : Rat)*(((xs.map fun x => x*x).sum : Int) : Rat) -
        (xs.sum : Rat)*(xs.sum : Rat)) /
        ((d*(xs.length : Rat))*(d*(xs.length : Rat)))) := by
  apply (variance_iff ..).mpr
  refine ⟨_,rfl,by simp [hx],?_⟩
  have hn := nat_nonzero xs.length (by simp [hx])
  have cancel := Rat.mul_inv_cancel _ hn
  have nz : d*(xs.length : Rat) ≠ 0 := by
    have := Rat.mul_inv_cancel d hd
    intro h
    grind
  rw [shared_total, List.length_map, List.map_map]
  simp only [Function.comp_def]
  rw [deviations, Rat.div_def, Rat.div_def, Rat.div_def, Rat.div_def,
      inv_product _ _ nz nz, inv_product d _ hd hn]
  grind


/-- Unordered products for one coordinate, with every position used once. -/
def pairSum : List Int → Int
  | [] => 0
  | x :: xs => x*xs.sum + pairSum xs

/-- Squaring the column sum counts each unordered pair twice. -/
theorem pair_identity (xs : List Int) :
    xs.sum * xs.sum - (xs.map fun x => x*x).sum = 2 * pairSum xs := by
  induction xs with
  | nil => simp [pairSum]
  | cons a rest ih =>
    rw [List.sum_cons, List.map_cons, List.sum_cons, pairSum]
    grind

/-- Column sums combine linearly before the final exact division by two. -/
theorem panel_total (cols : List (List Int)) :
    ((cols.map fun xs => xs.sum*xs.sum).sum -
      (cols.map fun xs => (xs.map fun x => x*x).sum).sum) / 2 =
      (cols.map pairSum).sum := by
  have aux : (cols.map fun xs => xs.sum*xs.sum).sum -
      (cols.map fun xs => (xs.map fun x => x*x).sum).sum = 2 * (cols.map pairSum).sum := by
    induction cols with
    | nil => simp
    | cons xs rest ih =>
      have := pair_identity xs
      simp only [List.map_cons, List.sum_cons]
      omega
  rw [aux]
  omega

end Portable.Certification.Prepared
