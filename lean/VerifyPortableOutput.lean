import Lean.Data.Json
import Portable.Output

/-!
# Native regression example

The request, plan and bindings come from Portable.Output.Example. This
executable has no request parser. It produces the five fields, checks them
against the original request, then emits the inputs and results so the
Python runner can compare independent builds.
-/

open Portable.Exact
open Portable.Output
open Portable.Output.Example

/-- Preserve the role, source position, ordered axis and binary32 input bits. -/
private def describeInput (input : Binding) : Lean.Json :=
  let position : Option Nat :=
    match input.role with
    | InputRole.single _ => none
    | InputRole.member _ index => some index
  Lean.toJson (input.role.name, position, input.axis, input.words)

/-- Reject undefined outcomes because every field of this example is finite. -/
private def describeField (field : String × Outcome) : IO Lean.Json := do
  let (name, outcome) := field
  match outcome with
  | Outcome.binary64 bits => return Lean.toJson (name, bits)
  | Outcome.zeroNorm => throw (IO.userError s!"Unexpected zeroNorm for {name}")

/-- Execute the certified plan and check it against the original request. -/
def main : IO Unit := do
  let some report := produce plan inputs
    | throw (IO.userError "Restart report production failed")
  unless verify request inputs report do
    throw (IO.userError "Restart report verification failed")
  let results ← report.mapM describeField
  let evidence := Lean.Json.mkObj [
    ("inputs", Lean.toJson (inputs.map describeInput)),
    ("results", Lean.toJson results)
  ]
  IO.println evidence.compress
