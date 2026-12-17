import Portable.Binary32
import Portable.Encoder

/-!
# Exact scalar arithmetic for version two

A source resolver supplies the trusted binary32 bits for each binding.
A failed lookup, a nonfinite input or a zero divisor invalidates the result.
A literal-only expression needs no source. Keep the rational until the last
operation so a consumer can distinguish a negative gap from an exact tie.
-/

namespace Portable.Rational

/-- A scalar formula. Each input name is resolved within the current call. -/
inductive Scalar where
  /-- An exact constant stored in lowest terms. -/
  | literal (value : Rat)
  /-- A named scalar with an externally authenticated binary32 value. -/
  | scalarInput (binding : String)
  /-- The sum of two defined expressions. -/
  | add (left right : Scalar)
  /-- Subtract the second value from the first. -/
  | sub (left right : Scalar)
  /-- Require both values even when a factor vanishes. -/
  | mul (left right : Scalar)
  /-- Require a defined numerator and a nonzero denominator. -/
  | div (left right : Scalar)

/-- Resolve a scalar within a verified environment. Missing names fail. -/
abbrev Inputs := String → Option Nat

/-- Lean's total division requires a separate domain check for metric formulas. -/
def quotient (numerator denominator : Rat) : Option Rat :=
  if denominator = 0 then none else some (numerator / denominator)

/-- Evaluate every dependency before applying the operation that consumes it. -/
def evaluate (inputs : Inputs) : Scalar → Option Rat
  | .literal value => some value
  | .scalarInput binding =>
      if binding = "" then none else (inputs binding).bind Exact.decodeWord
  | .add left right => do
      return (← evaluate inputs left) + (← evaluate inputs right)
  | .sub left right => do
      return (← evaluate inputs left) - (← evaluate inputs right)
  | .mul left right => do
      return (← evaluate inputs left) * (← evaluate inputs right)
  | .div left right => do
      quotient (← evaluate inputs left) (← evaluate inputs right)

/-- Expose a general sign decision separately from the rounded field. -/
structure Observation where
  /-- Nearest finite binary64 encoding of the exact answer. -/
  bits : Nat
  /-- Strict comparison with rational zero, including subnormal underflow. -/
  negative : Bool
  deriving DecidableEq, Repr

/-- Produce both observations from the same exact value. Reject overflow. -/
def observe (value : Rat) : Option Observation := do
  let bits ← Binary64.encode value
  return ⟨bits, decide (value < 0)⟩

end Portable.Rational
