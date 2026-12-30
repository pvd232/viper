import Ontology.Behavior
import Ontology.Lifecycle
import Ontology.Computation
import Ontology.Expressions
import Ontology.Storage
import Ontology.Runtime
import Ontology.Operations
import Portable.Certification.Scientific
import Ontology.Erasure
import Ontology.Publication
import Ontology.Correspondence
import Ontology.Inventory
import Ontology.Passive
import Ontology.Relations
open Ontology.Mapping Ontology.Mapping.Library

/-- Reject an ambiguous module or field before linking host code. -/
def main : IO UInt32 := do
  unless check library do
    IO.eprintln "invalid library declaration"
    return 1
  let raw ← (← IO.getStdin).getLine
  let .ok json := Lean.Json.parse raw | throw (IO.userError "expected baseline names")
  let .ok (baseline, observations) :=
      Lean.fromJson? (α := List Qualified × List Ontology.Passive.Layout) json
    | throw (IO.userError "invalid baseline")
  let emitted := manifest library
  unless Ontology.Passive.accepts observations (Ontology.Passive.layouts library) do
    let layouts := Ontology.Passive.layouts library
    for row in observations do
      unless layouts.contains (Ontology.Passive.target row) do
        IO.eprintln (Lean.toJson (row, Ontology.Passive.target row)).compress
    throw (IO.userError "an audited observation has no matching ordered layout")
  IO.println (Lean.toJson (observations.map Ontology.Passive.target)).compress
  unless baseline.length == 624 && Ontology.Reduction.covers baseline emitted do
    throw (IO.userError "incomplete reduction or retired class in the runtime")
  let inventory := baseline ++ Ontology.Reduction.compiler ++
    ((Ontology.Behavior.storageDecisions ++ Ontology.Behavior.authoringDecisions).map Ontology.Runtime.key) ++ [("api.py", "IndexedRunReference")]
  unless decide inventory.Nodup && Ontology.Reduction.closed inventory emitted do
    throw (IO.userError "unaccounted declaration or missing constituent of a reduced layout")
  IO.println (Lean.toJson (Ontology.Reduction.bindings.map (fun (k,t) => (k,render t)))).compress
  IO.println (Lean.toJson Ontology.Reduction.reductions).compress
  IO.println (Lean.toJson Ontology.Relations.exportSchema).compress
  let shapes := (library.filter fun m => m.path == "_ontology.py").flatMap Module.declarations
  unless Ontology.Publication.accepts shapes do
    throw (IO.userError "a core declaration has no checked erasure test")
  IO.println Ontology.Basis.exportTrials.compress
  IO.println (Lean.toJson Ontology.Publication.exportCore).compress
  IO.println (Lean.toJson Ontology.Publication.routes).compress
  IO.println (Lean.toJson (Ontology.Erasure.adapters observations)).compress
  IO.println (Lean.toJson Portable.Certification.Scientific.summarySchema).compress
  let views := (library.filter fun m => m.path == "api.py").flatMap Module.declarations
  unless Ontology.Operations.accepts views && Ontology.Operations.validSignatures do
    throw (IO.userError "missing API consumer or ambiguous operation")
  IO.println (Lean.toJson (Ontology.Operations.endpoints.map fun e =>
    (Ontology.Operations.pythonEndpoint e, e.inputs.map Ontology.Operations.Operand.name))).compress
  IO.println (Lean.toJson Ontology.Operations.witnesses).compress
  unless Ontology.Runtime.accepts library do
    throw (IO.userError "runtime obligation and declared boundary differ")
  let surfaces := Ontology.Runtime.interfaces library
  unless Ontology.Runtime.separated surfaces do
    throw (IO.userError "two runtime interfaces admit the same field queries")
  IO.println (Lean.toJson Ontology.Runtime.witnesses).compress
  IO.println (Lean.toJson surfaces).compress
  unless Ontology.Storage.accepts library observations do
    throw (IO.userError "unmatched storage authority, reduction or consumer")
  unless Ontology.Expressions.accepts library observations do
    throw (IO.userError "unmatched expression, source or graph consumer")
  unless Ontology.Computation.accepts library observations do
    throw (IO.userError "missing portable computation consumer")
  IO.println (Lean.toJson (Ontology.Storage.witnesses ++ Ontology.Expressions.witnesses ++
    Ontology.Computation.witnesses)).compress
  unless Ontology.Lifecycle.accepts library observations do
    throw (IO.userError "unmatched lifecycle consumer or substituted source")
  IO.println (Lean.toJson Ontology.Lifecycle.witnesses).compress
  unless Ontology.Behavior.accepts library do
    throw (IO.userError "unmatched or repeated library decision")
  IO.println (Lean.toJson Ontology.Behavior.witnesses).compress
  IO.println (Lean.toJson (Ontology.Lifecycle.trainNames, Ontology.Lifecycle.evalNames)).compress
  for m in library do
    IO.println (exportModule m).compress
  return 0
