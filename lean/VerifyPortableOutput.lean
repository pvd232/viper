import Methods.MetricsJSON
import Portable.Certification.Specification
import Portable.Certification.PlanReplay
import Portable.Certification.WorkerReplay
import Portable.Certification.Arithmetic
import Portable.Certification.Source
import Portable.Certification.Scientific
import Portable.Certification.ScalarInputs
import Portable.Certification.Batch
import Portable.Certification.Projection
import Lean.Data.Json
import Portable.Decoder

/-!
# Check numerical results

The default run reproduces the built-in restart example. Each worker uses
--evaluate to compute answers from its own inputs. The parent uses --verify
to check those answers against a request it builds independently.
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

/-- Reject undefined outcomes because this language returns finite numbers. -/
private def describeField (field : String × Outcome) : IO Lean.Json := do
  let (name, outcome) := field
  match outcome with
  | Outcome.binary64 bits => return Lean.toJson (name, bits)
  | Outcome.zeroNorm => throw (IO.userError s!"Unexpected zeroNorm for {name}")

/-- Execute the certified plan and check it against the original request. -/
private def exampleResult : IO Unit := do
  let some result := produce plan inputs
    | throw (IO.userError "Restart report production failed")
  unless verify request inputs result do
    throw (IO.userError "Restart report verification failed")
  let results ← result.mapM describeField
  let evidence := Lean.Json.mkObj [
    ("inputs", Lean.toJson (inputs.map describeInput)),
    ("results", Lean.toJson results)
  ]
  IO.println evidence.compress

/-- The parent supplies a trusted request and an independently serialized reply. -/
private def replay (mode : String) (text : String) : Except String Bool := do
  let [request, reply] := (← (← Lean.Json.parse text).getArr?).toList
    | throw "expected request and reply"
  let wire ← reply.getStr?
  if mode == "--batch" then
    return Portable.Certification.Batch.replay
      (← Portable.Certification.Batch.readCalls request) wire
  else
    let [source, selection] := (← request.getArr?).toList | throw "invalid projection"
    return Portable.Certification.Projection.replay
      (← Lean.fromJson? source) (← Lean.fromJson? selection) wire

open Portable.Certification.Scientific

private def fraction (q : Rat) : Lean.Json :=
  Lean.toJson (toString q.num, toString q.den)

/-- Independently fold included exact observations and encode each summary once. -/
private def summarize (text : String) : Except String Lean.Json := do
  let items : List (Bool × String × String) ← Lean.fromJson? (← Lean.Json.parse text)
  let rows ← items.mapM fun (keep, n, d) => do
    let some num := n.toInt? | throw "invalid numerator"
    let some den := d.toNat? | throw "invalid denominator"
    if den == 0 then throw "zero denominator"
    return (keep, (num : Rat) / (den : Rat))
  let fields ← (summaryFields rows).mapM fun (name, value) => do
    let some q := value | return Lean.toJson (name, Lean.Json.null)
    let some bits := Portable.Binary64.encode q | throw "summary overflow"
    return Lean.toJson (name, (fraction q, bits))
  return Lean.toJson fields

/-- Read the caller’s request in both modes, with the same depth limit. -/
def main (args : List String) : IO UInt32 := do
  match args with
  | ["--verify-plan-inventory"] | ["--verify-v2-replay"]
  | ["--verify-outputs"] | ["--verify-selection"] | ["--verify-original"] | ["--verify-words"] =>
    let .ok packet := Lean.Json.parse (← (← IO.getStdin).readToEnd) | return 2
    let verdict := if args == ["--verify-plan-inventory"] then
        Portable.Certification.PlanReplay.packet packet
      else if args == ["--verify-v2-replay"] then
        Portable.Certification.WorkerReplay.packet packet
      else if args == ["--verify-selection"] then
        Portable.Certification.Arithmetic.checkPacket packet
      else if args == ["--verify-original"] then
        Portable.Certification.Arithmetic.checkOriginal packet
      else if args == ["--verify-words"] then
        Portable.Certification.OutputCheck.auditWords packet
      else Portable.Certification.OutputCheck.checkPacket packet
    match verdict with
    | .ok accepted => IO.println accepted; return if accepted then 0 else 1
    | .error reason => IO.eprintln reason; return 2
  | ["--kmeans"] | ["--mse"] | ["--silhouette"] =>
    let text ← (← IO.getStdin).readToEnd
    let run := if args == ["--kmeans"] then Methods.KMeans.fitJSON
      else if args == ["--mse"] then Methods.Metrics.mseJSON
      else Methods.Metrics.silhouetteJSON
    match Lean.Json.parse text >>= run with
    | .ok value => IO.println value.compress; return 0
    | .error reason => IO.eprintln reason; return 2
  | ["--compile-rational-spec"] =>
    let text ← (← IO.getStdin).readToEnd
    match Lean.Json.parse text >>= Portable.Certification.Specification.compileRational with
    | .ok value => IO.println value.compress; return 0
    | .error reason => IO.eprintln reason; return 2
  | ["--check-specification"] =>
    let text ← (← IO.getStdin).readToEnd
    match Lean.Json.parse text >>= Portable.Certification.Specification.checkRates with
    | .ok value => IO.println value.compress; return 0
    | .error reason => IO.eprintln reason; return 2
  | ["--check-source"] =>
    let text ← (← IO.getStdin).readToEnd
    match Lean.Json.parse text >>= Portable.Certification.Translation.checkSource with
    | .ok (some result) => IO.println result.compress; return 0
    | .ok none => IO.println "false"; return 1
    | .error reason => IO.eprintln reason; return 2
  | ["--evaluate-scalar"] | ["--evaluate-exact"] =>
    let text ← (← IO.getStdin).readToEnd
    let .ok document := Lean.Json.parse text | return 2
    match Portable.Certification.Rational.readExactWith Portable.Rational.Tree.named document with
    | .error reason =>
        IO.eprintln reason
        return 2
    | .ok none =>
        IO.println "false"
        return 1
    | .ok (some q) =>
        let some result := Portable.Rational.observe q | IO.println "false"; return 1
        -- A worker can agree after rounding while disagreeing on the exact value.
        let pair := Lean.toJson (result.bits, result.negative)
        if args == ["--evaluate-exact"] then
          IO.println (Lean.Json.arr #[pair, Lean.toJson q.num, Lean.toJson q.den]).compress
        else
          IO.println pair.compress
        return 0
  | ["--summary"] =>
    match summarize (← (← IO.getStdin).readToEnd) with
    | .ok value => IO.println value.compress; return 0
    | .error reason => IO.eprintln reason; return 2
  | ["--verify-exact", requestPath, resultPath] =>
    let .ok job := Portable.Decoder.readJob (← IO.FS.readFile requestPath) 64 | return 2
    let .ok reply := Portable.Decoder.readMetricResult (← IO.FS.readFile resultPath) | return 2
    let some values := expectedResults job.request job.inputs | return 1
    let some checked := certified values reply | return 1
    IO.println (Lean.toJson (checked.map fun (k, q) => (k, fraction q))).compress
    return 0
  | ["--evaluate-batch"] =>
    let text ← (← IO.getStdin).readToEnd
    let .ok calls := (Lean.Json.parse text).bind Portable.Certification.Batch.readCalls
      | return 2
    let some results := Portable.Certification.Batch.evaluateBatch calls
      | IO.println "false"; return 1
    let items ← results.mapM fun (i, fields) => do
      let values ← fields.mapM describeField
      return Lean.toJson (i, values)
    IO.println (Lean.toJson items).compress
    return 0
  | [mode] =>
    unless mode == "--batch" || mode == "--projection" do return 2
    match replay mode (← (← IO.getStdin).readToEnd) with
    | .error reason => IO.eprintln reason; return 2
    | .ok result => IO.println result; return if result then 0 else 1
  | [] =>
    exampleResult
    return 0
  | ["--evaluate", requestPath] =>
    let request ← IO.FS.readFile requestPath
    match Portable.Decoder.readJob request 64 with
    | .error reason =>
      IO.eprintln reason
      return 2
    | .ok job =>
      -- Use exact fractions until the final rounding of each requested field.
      let some result := canonical job.request job.inputs
        | throw (IO.userError "Cannot evaluate the complete portable request")
      let results ← result.mapM describeField
      IO.println (Lean.toJson results).compress
      return 0
  | ["--verify", requestPath, resultPath] =>
    let request ← IO.FS.readFile requestPath
    let result ← IO.FS.readFile resultPath
    -- Limit nesting to 64 operations along any path through a formula.
    match Portable.Decoder.verify request result 64 with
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
    IO.eprintln "usage: verifyPortableOutput [--evaluate REQUEST.json | --verify REQUEST.json REPORT.json]"
    return 2
