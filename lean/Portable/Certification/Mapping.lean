import Portable.Mapping
import Portable.Certification.Reductions

namespace Portable.Certification.Rational

open Portable.Rational

/-- Binding checks names and both subtrees. Arithmetic has no precondition here. -/
def bound {α : Type} (locals : String → Option (α → Rat)) (inputs : Inputs) :
    Scalar → Prop
  | .literal _ => True
  | .scalarInput n => n ≠ "" ∧
      ((locals n).isSome ∨ (evaluate inputs (.scalarInput n)).isSome)
  | .add x y | .sub x y | .mul x y | .div x y =>
      bound locals inputs x ∧ bound locals inputs y

/-- An unused body must still have a meaning for every name. -/
theorem body_iff {α : Type} (environment : Option (String → Option (α → Rat)))
    (inputs : Inputs) (term : Scalar) :
    (scalarBody environment inputs term).isSome ↔
      ∃ locals, environment = some locals ∧ bound locals inputs term := by
  cases environment with
  | none => simp [scalarBody]
  | some locals =>
    simp [scalarBody, Option.isSome_bind]
    induction term with
    | literal => simp [bindBody, bound]
    | scalarInput n =>
        by_cases h : n = "" <;> cases l : locals n <;>
          simp [bindBody, bound, h, l, guard]
        cases evaluate inputs (.scalarInput n) <;> rfl
    | add x y ihx ihy | sub x y ihx ihy | mul x y ihx ihy | div x y ihx ihy =>
        rw [bound, ← ihx, ← ihy]
        cases hx : bindBody locals inputs x <;> cases hy : bindBody locals inputs y <;>
          simp [bindBody, pairBody, hx, hy]

/-- Successful mapping preserves the axis and each result in order.
The body witness is required even when both value lists are empty. -/
theorem map_iff {α β : Type} (body : Option (α → Option β)) (xs : Series α)
    (out : Series β) :
    mapChecked body xs = some out ↔
      (∀ a ∈ xs.axis, a.names.length = xs.values.length) ∧
      ∃ f, body = some f ∧ ∃ values, xs.values.map f = values.map some ∧
        Series.mk xs.axis values = out := by
  cases xs with
  | mk axis values =>
      cases axis <;> simp [mapChecked, guard, Option.bind_eq_some_iff, reduction_iff]

/-- No dropped suffix, implicit permutation or invented empty application. -/
theorem zipWith_iff {α β γ : Type} (body : Option (α × β → Option γ))
    (xs : Series α) (ys : Series β) (out : Series γ) :
    zipWithChecked body xs ys = some out ↔
      xs.values.length = ys.values.length ∧
      xs.axis.map Axis.names = ys.axis.map Axis.names ∧
      (∀ a ∈ xs.axis, a.names.length = xs.values.length) ∧
      ∃ f, body = some f ∧ ∃ values,
        (xs.values.zip ys.values).map f = values.map some ∧
        Series.mk xs.axis values = out := by
  by_cases h : xs.values.length = ys.values.length
  · simp [zipWithChecked, guard, h, Option.bind_eq_some_iff, map_iff]
  · simp [zipWithChecked, guard, h, Alternative.failure]

end Portable.Certification.Rational
