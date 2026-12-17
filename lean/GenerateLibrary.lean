import Ontology.Correspondence
import Ontology.Inventory
import Ontology.Minimal
import Ontology.Relations
open Ontology.Mapping Ontology.Mapping.Library

/-- Reject an ambiguous module or field before linking host code. -/
def main : IO UInt32 := do
  unless check library do
    IO.eprintln "invalid library declaration"
    return 1
  IO.println (Lean.toJson Ontology.Relations.exportSchema).compress
  for m in library do
    IO.println (exportModule m).compress
  return 0
