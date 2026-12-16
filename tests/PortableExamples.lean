import Portable.Decoder

/-!
# Compare the formulas themselves

The Python test passes two requests with identical numerical answers.
Only the first should contain the operations in the original order.
-/

open Portable
open Portable.Output.Example

deriving instance DecidableEq for Shape
deriving instance DecidableEq for Expr

/-- Read all named formulas in a request before any arithmetic runs. -/
private def readFormulas (path : String) : IO Optimization.Request := do
  let text ← IO.FS.readFile path
  match Decoder.readJob text 64 with
  | .ok job => return job.request
  | .error reason => throw (IO.userError reason)

/-- Check both original definitions and detect two exchanged dot product arguments. -/
def main (args : List String) : IO Unit := do
  let [original, swapped] := args
    | throw (IO.userError "expected two request files")
  let expected := request ++ [("distance", squaredDistance b c)]
  let actual ← readFormulas original
  let changed ← readFormulas swapped
  unless actual = expected do
    throw (IO.userError "Python and Lean built different formulas")
  if changed = expected then
    throw (IO.userError "the decoder lost the order of the dot product arguments")
