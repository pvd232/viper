import Portable.Coordinates
import Portable.Certification.Reductions

namespace Portable.Certification.Rational

open Portable.Rational

/-- Every decoded list of names must pass this check before binding cells. -/
theorem axis_iff (names : List String) :
    (Axis.fromNames names).isSome = true ↔ names.Nodup := by
  unfold Axis.fromNames
  split <;> simp_all

/-- A name identifies the value at its unique position on this axis. -/
theorem coordinate_at {axis : Axis} (row : Row axis) (i : Fin axis.names.length) :
    coordinate row axis.names[i] = some row.values[i] := by
  simp [coordinate, axis.distinct.idxOf_getElem, i.isLt]

/-- A name outside the declared axis always fails, including at width zero. -/
theorem coordinate_missing {axis : Axis} (row : Row axis) (name : String)
    (missing : name ∉ axis.names) : coordinate row name = none := by
  simp [coordinate, List.idxOf_eq_length missing]

/-- Success preserves every cell in order, with exactly the declared width. -/
theorem tabulate_iff (axis : Axis) (cells : List (Option Rat)) (row : Row axis) :
    tabulate axis cells = some row ↔ cells = row.values.toList.map some := by
  have checked (xs : List Rat) : cells.mapM id = some xs ↔ cells = xs.map some := by
    simpa [reduceChecked] using (reduction_iff id cells xs)
  simp [tabulate, bindRow, guard, Option.bind_eq_some_iff, checked]
  constructor
  · rintro ⟨values, rfl, width, rfl⟩
    simp
  · intro same
    refine ⟨row.values.toList, same, by simp, ?_⟩
    obtain ⟨⟨values, width⟩⟩ := row
    simp

end Portable.Certification.Rational
