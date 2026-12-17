import Portable.Selection
import Portable.Certification.Reductions

namespace Portable.Certification.Rational

open Portable.Rational

variable {α : Type} (resolve : Nat → Option α) (positions : List Nat)

/-- Compare the entire answer to the ordered expansion, including repetitions
of equal values. Only the requested positions must be distinct. -/
theorem selection_iff (rows : List (Occurrence α)) :
    select resolve positions = some rows ↔
      positions.Nodup ∧
      positions.map (fun p => (resolve p).map (Occurrence.mk p)) = rows.map some := by
  by_cases unique : positions.Nodup
  · simp [select, unique, reduction_iff]
  · simp [select, unique]

/-- Admission requires a successful lookup at every requested position. -/
theorem selection_domain :
    (select resolve positions).isSome = true ↔
      positions.Nodup ∧ ∀ p ∈ positions, (resolve p).isSome = true := by
  by_cases unique : positions.Nodup
  · simp [select, unique, reduceChecked]
    clear unique
    induction positions with
    | nil => simp
    | cons p rest ih =>
      cases tail : rest.mapM (fun q => (resolve q).map (Occurrence.mk q)) <;>
        cases found : resolve p <;> simp [List.mapM_cons, found, tail] at ih ⊢ <;>
        simp_all
  · simp [select, unique]

/-- A local read first finds the requested position, then its source value.
Beyond the end, both sides return none. -/
theorem index_selection (rows : List (Occurrence α))
    (accepted : select resolve positions = some rows) (i : Nat) :
    index (select resolve positions) i =
      positions[i]?.bind fun p => (resolve p).map (Occurrence.mk p) := by
  have ordered := ((selection_iff resolve positions rows).mp accepted).2
  have atIndex := congrArg (fun xs => xs[i]?) ordered
  rw [accepted]
  simp only [List.getElem?_map] at atIndex
  have flattened := congrArg Option.join atIndex.symm
  simpa [index, Option.join, Option.bind_map, Function.comp_def] using flattened

end Portable.Certification.Rational
