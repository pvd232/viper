import Ontology.Correspondence
import Ontology.Inventory
import Ontology.Migration
import Ontology.Relations
open Ontology.Mapping Ontology.Mapping.Library

/-- Reject an ambiguous module or field before linking host code. -/
def main (args : List String) : IO UInt32 := do
  if args == ["--correspondence"] then
    IO.println (Lean.toJson correspondence).compress
    return 0
  if args == ["--consolidations"] then
    IO.println (Lean.toJson consolidations).compress
    return 0
  if args == ["--check-migration"] then
    let input ← (← IO.getStdin).readToEnd
    let original : List Layout ← IO.ofExcept (Lean.Json.parse input >>= Lean.fromJson?)
    unless migrated original (layouts library) do
      IO.eprintln "incomplete or ambiguous migration"
      return 1
    return 0
  unless check library do
    IO.eprintln "invalid library declaration"
    return 1
  IO.println (Lean.toJson Ontology.Relations.exportSchema).compress
  IO.println (Lean.toJson renames).compress
  for m in library do
    IO.println (exportModule m).compress
  return 0
