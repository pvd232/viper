import Portable.Reductions

namespace Portable.Rational

/-- Validate the base even for exponent zero. A negative power needs a reciprocal. -/
def power (base : Option Rat) (k : Int) : Option Rat := do
  let x ← base
  match k with
  | .ofNat n => return x ^ n
  | .negSucc n =>
      guard (x ≠ 0)
      return 1 / (x ^ (n + 1))

/-- Validate each observation once and reject an empty sample before division.
A nonempty sample can contain rows of width zero. -/
def averageChecked {α β : Type} (finish : List α → Rat → β)
    (members : List (Option α)) : Option β := do
  let xs ← reduceChecked id members
  guard (!xs.isEmpty)
  return finish xs xs.length

/-- Divide the exact scalar sum by the number of observations. -/
def mean (members : List (Option Rat)) : Option Rat :=
  averageChecked (fun xs n => xs.sum / n) members

/-- Each coordinate uses the same observation count, independent of width. -/
def meanRows {axis : Axis} (members : List (Option (Row axis))) : Option (Row axis) :=
  averageChecked (fun rows n => ⟨(columns axis .sum rows).values.map (· / n)⟩) members

/-- Share the center across all squared deviations. Both means divide by n. -/
def populationVariance (members : List (Option Rat)) : Option Rat := do
  let center ← mean members
  mean (members.map fun x => power (x.map (· - center)) 2)

end Portable.Rational
