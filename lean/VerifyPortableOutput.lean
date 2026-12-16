import Lean.Data.Json
import Portable.Decoder

/-!
# Check numerical reports

The default run reproduces the built-in restart example. With --verify,
the caller supplies a request and a separate list of proposed answers.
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
private def exampleReport : IO Unit := do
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

/-- Keep the original zero-argument example and add a two-file verification mode. -/
def main (args : List String) : IO UInt32 := do
  match args with
  | [] =>
    exampleReport
    return 0
  | ["--verify", requestPath, reportPath] =>
    let request ← IO.FS.readFile requestPath
    let report ← IO.FS.readFile reportPath
    -- Limit nesting to 64 operations along any path through a formula.
    match Portable.Decoder.verify request report 64 with
    | .ok true =>
      IO.println "true"
      return 0
    | .ok false =>
      IO.println "false"
      return 1
    | .error reason =>
      IO.eprintln reason
      return 2
  | _ =>
    IO.eprintln "usage: verifyPortableOutput [--verify REQUEST.json REPORT.json]"
    return 2
