import Ontology.Correspondence
import Ontology.Inventory
import Ontology.Reduction
import Ontology.Relations
open Ontology.Mapping Ontology.Mapping.Library

/-- Reject an ambiguous module or field before linking host code. -/
def main : IO UInt32 := do
  unless check library do
    IO.eprintln "invalid library declaration"
    return 1
  let raw ← (← IO.getStdin).getLine
  let .ok json := Lean.Json.parse raw | throw (IO.userError "expected baseline names")
  let .ok baseline := Lean.fromJson? (α := List Qualified) json
    | throw (IO.userError "invalid baseline")
  let emitted := manifest library
  unless baseline.length == 624 && Ontology.Reduction.covers baseline emitted do
    throw (IO.userError "incomplete reduction or retired class in the runtime")
  let inventory := baseline ++ Ontology.Reduction.compiler
  unless decide inventory.Nodup && Ontology.Reduction.closed inventory emitted do
    throw (IO.userError "unaccounted declaration or missing constituent of a reduced layout")
  IO.println (Lean.toJson (Ontology.Reduction.bindings.map (fun (k,t) => (k,render t)))).compress
  IO.println (Lean.toJson Ontology.Reduction.changes).compress
  IO.println (Lean.toJson Ontology.Relations.exportSchema).compress
  for m in library do
    IO.println (exportModule m).compress
  return 0
