import Portable.Statistics
import Portable.Certification.Reductions

namespace Portable.Certification.Rational

open Portable.Rational

/-- Relate the executable natural power to the specified repeated product. -/
private theorem copies (x : Rat) (n : Nat) : x ^ n = (List.replicate n x).prod := by
  induction n with
  | zero => simp [Rat.pow_zero]
  | succ n ih => rw [Rat.pow_succ, ih, List.replicate_succ, List.prod_cons, Rat.mul_comm]

/-- Exact signed powers require a defined base and exclude zero for k < 0. -/
theorem power_iff (base : Option Rat) (k : Int) (y : Rat) :
    power base k = some y ↔
      ∃ x, base = some x ∧ (k < 0 → x ≠ 0) ∧
        (if k < 0 then 1 / (List.replicate k.natAbs x).prod
         else (List.replicate k.natAbs x).prod) = y := by
  cases base <;> cases k <;> simp [power, guard, copies, Option.bind_eq_some_iff]
  simp [Int.not_lt.mpr (Int.natCast_nonneg _)]

/-- A successful average has a nonempty list of defined observations. -/
private theorem average_iff {α β : Type} (finish : List α → Rat → β)
    (members : List (Option α)) (out : β) :
    averageChecked finish members = some out ↔
      ∃ xs, members = xs.map some ∧ xs ≠ [] ∧ finish xs xs.length = out := by
  simp [averageChecked, guard, Option.bind_eq_some_iff, reduction_iff]

/-- The exact arithmetic mean exists precisely on nonempty valid samples. -/
theorem mean_iff (members : List (Option Rat)) (y : Rat) :
    mean members = some y ↔
      ∃ xs, members = xs.map some ∧ xs ≠ [] ∧ xs.sum / (xs.length : Rat) = y :=
  average_iff _ _ _

/-- Characterize the entire output row, including every coordinate and its order. -/
theorem meanRows_iff {axis : Axis} (members : List (Option (Row axis))) (out : Row axis) :
    meanRows members = some out ↔
      ∃ rows, members = rows.map some ∧ rows ≠ [] ∧
        ∀ i : Fin axis.names.length,
          (rows.map fun row => row.values[i]).sum / (rows.length : Rat) = out.values[i] := by
  rw [meanRows, average_iff]
  refine exists_congr fun rows => and_congr_right fun _ => and_congr_right fun _ => ?_
  cases out
  simp [columns, Reduction.apply, Vector.ext_iff, Fin.forall_iff]

/-- For a valid sample, every squared deviation exists and the count is unchanged. -/
private theorem deviations (xs : List Rat) (valid : xs ≠ []) (center : Rat) :
    mean ((xs.map some).map fun x => power (x.map (· - center)) 2) =
      some ((xs.map fun x => (x - center) ^ 2).sum / (xs.length : Rat)) := by
  apply (mean_iff ..).mpr
  refine ⟨xs.map fun x => (x - center) ^ 2, ?_, ?_, ?_⟩ <;>
    simp [power, Function.comp_def, valid]

/-- A second mean of exact squared deviations gives the population variance. -/
theorem variance_iff (members : List (Option Rat)) (y : Rat) :
    populationVariance members = some y ↔
      ∃ xs, members = xs.map some ∧ xs ≠ [] ∧
        (xs.map fun x => (x - xs.sum / (xs.length : Rat)) ^ 2).sum /
          (xs.length : Rat) = y := by
  simp only [populationVariance, bind, Option.bind_eq_some_iff]
  constructor
  · rintro ⟨center, first, second⟩
    obtain ⟨xs, rfl, valid, rfl⟩ := (mean_iff ..).mp first
    refine ⟨xs, rfl, valid, ?_⟩
    simpa only [deviations xs valid, Option.some.injEq] using second
  · rintro ⟨xs, rfl, valid, rfl⟩
    refine ⟨_, (mean_iff ..).mpr ⟨xs, rfl, valid, rfl⟩, ?_⟩
    exact deviations xs valid _

/-- The one observation is its own center. There is no sample correction. -/
theorem variance_singleton (x : Rat) : populationVariance [some x] = some 0 := by
  apply (variance_iff ..).mpr
  refine ⟨[x], rfl, by simp, ?_⟩
  have unit : (1 : Rat)⁻¹ = 1 := by decide +kernel
  simp [Rat.div_def, unit, Rat.add_zero, Rat.mul_one, Rat.sub_self, Rat.pow_succ,
    Rat.pow_zero, Rat.mul_zero]

end Portable.Certification.Rational
