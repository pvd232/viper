import Ontology.Library
open Ontology.Mapping Ontology.Mapping.Library

/-- Reject an ambiguous module or field before linking host code. -/
def main : IO UInt32 := do
  unless check library do
    IO.eprintln "invalid library declaration"
    return 1
  for m in library do
    IO.println (exportModule m).compress
  return 0
