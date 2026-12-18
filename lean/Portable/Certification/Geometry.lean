import Portable.Geometry

namespace Portable.Certification.Rational

open Portable.Rational

/-- Each difference uses the same declared position in both inputs. -/
theorem vsub_coordinate {a : Axis} (u v : Row a) (i : Fin a.names.length) :
    (vsub u v).values[i] = u.values[i] - v.values[i] := by
  simp [vsub]

/-- Every successful result consumes two complete rows and all aligned products. -/
theorem dot_iff {a : Axis} (left right : Option (Row a)) (y : Rat) :
    onRows dot left right = some y ↔
      ∃ u v, left = some u ∧ right = some v ∧
        (List.ofFn fun i : Fin a.names.length => u.values[i] * v.values[i]).sum = y := by
  cases left <;> cases right <;> simp [onRows, dot, Reduction.apply]

/-- Expand the shared dot product into the exact sum of squared differences.
This also characterizes failure, including an absent row at width zero. -/
theorem squaredDistance_iff {a : Axis} (left right : Option (Row a)) (y : Rat) :
    onRows squaredDistance left right = some y ↔
      ∃ u v, left = some u ∧ right = some v ∧
        (List.ofFn fun i : Fin a.names.length =>
          (u.values[i] - v.values[i]) ^ 2).sum = y := by
  have square (q : Rat) : q ^ 2 = q * q := by
    rw [Rat.pow_succ, Rat.pow_succ, Rat.pow_zero, Rat.one_mul]
  cases left <;> cases right <;>
    simp [onRows, squaredDistance, dot, Reduction.apply, vsub, square]

end Portable.Certification.Rational
