import Portable.Reductions

namespace Portable.Rational

/-- Coordinate sequences retain their ordered axis. Ordinary lists have none. -/
structure Series (α : Type) where
  axis : Option Axis
  values : List α

/-- Resolve both operands now. Build their arithmetic node only on application. -/
def pairBody {α : Type} (op : Scalar → Scalar → Scalar)
    (left right : Option (α → Scalar)) : Option (α → Scalar) := do
  let l ← left
  let r ← right
  return fun x => op (l x) (r x)

/-- Substitute exact local values and capture verified external scalars.
A missing name fails here, even if no member ever reaches the body. -/
def bindBody {α : Type} (locals : String → Option (α → Rat)) (inputs : Inputs) :
    Scalar → Option (α → Scalar)
  | .literal q => some fun _ => .literal q
  | .scalarInput name => do
      guard (name ≠ "")
      if let some get := locals name then return fun x => .literal (get x)
      let q ← evaluate inputs (.scalarInput name)
      return fun _ => .literal q
  | .add x y => pairBody .add (bindBody locals inputs x) (bindBody locals inputs y)
  | .sub x y => pairBody .sub (bindBody locals inputs x) (bindBody locals inputs y)
  | .mul x y => pairBody .mul (bindBody locals inputs x) (bindBody locals inputs y)
  | .div x y => pairBody .div (bindBody locals inputs x) (bindBody locals inputs y)

/-- A failed strict argument makes the whole local environment unavailable.
Only closed expressions reach the original strict scalar evaluator. -/
def scalarBody {α : Type} (environment : Option (String → Option (α → Rat)))
    (inputs : Inputs) (term : Scalar) : Option (α → Option Rat) := do
  let locals ← environment
  let build ← bindBody locals inputs term
  return fun x => evaluate (fun _ => none) (build x)

/-- Check the declared width and the body before traversing any members. -/
def mapChecked {α β : Type} (body : Option (α → Option β)) (xs : Series α) :
    Option (Series β) := do
  guard (xs.axis.all fun a => a.names.length == xs.values.length)
  let f ← body
  reduceChecked (Series.mk xs.axis) (xs.values.map f)

/-- Check length before List.zip can truncate. Matching axes give both
inputs the same width check, including the distinction between none and []. -/
def zipWithChecked {α β γ : Type} (body : Option (α × β → Option γ))
    (xs : Series α) (ys : Series β) : Option (Series γ) := do
  guard (xs.values.length = ys.values.length)
  guard (xs.axis.map Axis.names = ys.axis.map Axis.names)
  mapChecked body ⟨xs.axis, xs.values.zip ys.values⟩

end Portable.Rational
