import Portable.Reductions

namespace Portable.Certification.Rational

open Portable.Rational

/-- Successful validation preserves every value in the original order. -/
private theorem members_iff {α : Type} (members : List (Option α)) (values : List α) :
    members.mapM id = some values ↔ members = values.map some := by
  induction members generalizing values with
  | nil => cases values <;> simp
  | cons head tail ih =>
      -- A missing member fails even when the reduction would ignore it.
      cases head <;> cases values <;>
        simp [List.mapM_cons, Option.bind_eq_some_iff, ih]
      exact and_comm

/-- A reduction succeeds exactly when all members exist and their expansion
gives this answer. This covers count, scalar arithmetic and whole rows. -/
theorem reduction_iff {α β : Type} (finish : List α → β)
    (members : List (Option α)) (answer : β) :
    reduceChecked finish members = some answer ↔
      ∃ values, members = values.map some ∧ finish values = answer := by
  simp only [reduceChecked, Option.map_eq_some_iff, members_iff]

/-- Each output coordinate uses that same coordinate of every admitted row.
This also covers zero rows because the coordinate belongs to the axis. -/
theorem reduction_coordinate (axis : Axis) (op : Reduction)
    (rows : List (Row axis)) (i : Fin axis.names.length) :
    (columns axis op rows).values[i] =
      op.apply (rows.map fun row => row.values[i]) := by
  simp [columns]

end Portable.Certification.Rational
