import Ontology.Basis

/-! Registration of an immutable result and erasure tests for the concrete wire types.
The operator, its named arguments, and the evidence determine what can be checked.
The Python class spelling is absent from the publication decision.
-/
namespace Ontology.Publication

open Ontology.Mapping Ontology.Basis Lean

inductive Output where
  | words | links | verdict
  deriving DecidableEq

def output : Wire.Purpose → Output
  | .metric => .words
  | .verification => .verdict
  | .stage | .diagnostic | .report => .links

def tag : Output → String
  | .words => "metric"
  | .verdict => "verification"
  | .links => "references"

def label : Wire.Purpose → String
  | .metric => "metric"
  | .stage => "stage"
  | .verification => "verification"
  | .diagnostic => "diagnostic"
  | .report => "report"

def purposes : List Wire.Purpose := [.metric, .stage, .verification, .diagnostic, .report]

def routes := purposes.map fun p => (label p, tag (output p))

def admits (purpose : Wire.Purpose) (proposed : Output) : Bool :=
  routes.contains (label purpose, tag proposed)

theorem routes_exact (purpose : Wire.Purpose) (proposed : Output) :
    admits purpose proposed = true ↔ proposed = output purpose := by
  cases purpose <;> cases proposed <;> decide +kernel

theorem route_keys_unique : (routes.map Prod.fst).Nodup := by decide +kernel

/-- All possible admission questions characterize exactly the output family.
A diagnostic, a stage and a report can share an output validator. Their actual
definitions and ordered inputs remain independently addressable. -/
theorem output_minimal :
    Minimal.Minimal admits output := by
  constructor
  · intro p q same
    funext candidate
    apply Bool.eq_iff_iff.mpr
    rw [routes_exact, routes_exact, same]
  · intro p q same
    apply (routes_exact q (output p)).mp
    rw [← same]
    exact (routes_exact p _).mpr rfl

/-- The name determines the type on which the experiment must operate.
An unknown name has no inhabitants and cannot supply a witness. -/
def Domain : String → Type
  | "ArtifactRef" => Wire.ArtifactRef
  | "Definition" => Wire.Definition
  | "Application" => Wire.Application
  | "Assignment" => Wire.Assignment
  | "Execution" => Wire.Execution
  | "Data" => Wire.Data
  | "Verdict" => Wire.Verdict
  | "Recording" => Wire.Recording
  | "Result" => Wire.Result Wire.ArtifactRef Wire.Words
  | "MetricResult" => Wire.Result Wire.ArtifactRef Wire.Words
  | "VerificationResult" => Wire.Result Wire.ArtifactRef Wire.Verdict
  | "History" => Wire.History
  | _ => Empty

/-- Admission stores the actual inputs and operations alongside the proof.
A pair of different numbers alone cannot be registered. -/
structure Test where
  name : String
  role : Concept
  question : String
  scenario : String
  Retained : Type
  read : Domain name → Nat
  keep : Domain name → Retained
  pair : Separation read keep

def Test.before (t : Test) := t.read t.pair.first
def Test.after (t : Test) := t.read t.pair.second
theorem Test.distinct (t : Test) : t.before ≠ t.after := t.pair.changed

theorem Test.insufficient (t : Test) : ¬ Minimal.Sufficient t.read t.keep :=
  rejects_erasure t.pair

def test {B : Type} (name : String) (role : Concept) (question scenario : String)
    (read : Domain name → Nat) (keep : Domain name → B)
    (pair : Separation read keep) : Test :=
  ⟨name, role, question, scenario, B, read, keep, pair⟩

private def src (n : Nat) : Wire.ArtifactRef := ⟨BitVec.ofNat 256 n, []⟩
private def call : Wire.Application := ⟨src 1, [("input", src 2)]⟩
private def selected (i : Nat) : Wire.ArtifactRef :=
  ⟨(src 1).digest, [.position i]⟩

def core : List Test := [
  test "ArtifactRef" .reference "Resolve the selected output" "Same owner, positions 0 and 1"
    (fun r : Wire.ArtifactRef => match r.selector with
      | [.position i] => [13, 9][i]!
      | _ => 0)
    Wire.ArtifactRef.digest ⟨selected 0, selected 1, rfl, by decide +kernel⟩,
  test "Definition" .definition "Admit a missing score" "Same metric, nullable versus required score"
    (fun d : Wire.Definition => if "score" ∈ d.nullable then 1 else 0)
    (fun d => (d.purpose, d.implementation, d.inputs, d.outputs))
    ⟨⟨.metric, 1, ["x"], ["score"], []⟩, ⟨.metric, 1, ["x"], ["score"], ["score"]⟩,
     rfl, by decide +kernel⟩,
  test "Application" .application "Resolve the left operand" "Swap inputs of a directional operation"
    (fun a : Wire.Application => (a.arguments.head?.map fun x => x.2.digest.toNat).getD 0)
    (fun a => (a.definition, a.arguments.map Prod.fst))
    ⟨⟨src 1, [("x", src 2), ("y", src 3)]⟩, ⟨src 1, [("x", src 3), ("y", src 2)]⟩,
     rfl, by decide +kernel⟩,
  test "Assignment" .authorization "Admit a reply for grant A" "Identical calls under two grants"
    (fun a : Wire.Assignment => if a.scope = "A" then 1 else 0)
    Wire.Assignment.calls ⟨⟨"A", [call]⟩, ⟨"B", [call]⟩, rfl, by decide +kernel⟩,
  test "Execution" .execution "Identify whether worker B participated" "Same request, distinct starts"
    (fun e : Wire.Execution => if "B" ∈ e.starts then 1 else 0)
    Wire.Execution.assignment
    ⟨⟨src 1, ["A", "B"]⟩, ⟨src 1, ["A", "C"]⟩, rfl, by decide +kernel⟩,
  test "Data" .representation "Decode bytes 01 00" "Same payload with two byte orders"
    (fun d : Wire.Data =>
      let x := d.content[0]!.toNat
      let y := d.content[1]!.toNat
      if d.format = "le" then x + 256 * y else 256 * x + y)
    Wire.Data.content
    ⟨⟨"le", ⟨#[1,0]⟩⟩, ⟨"be", ⟨#[1,0]⟩⟩, rfl, by decide +kernel⟩,
  test "Verdict" .verification "May the subject pass?" "Failed and passed checks can cite the same evidence"
    (fun v : Wire.Verdict => if v.decision = .passed then 1 else 0)
    Wire.Verdict.reason
    ⟨⟨.passed, "evidence 7"⟩, ⟨.failed, "evidence 7"⟩, rfl, by decide +kernel⟩,
  test "Recording" .provenance "Select step 3" "Two training observations in the same epoch"
    (fun r : Wire.Recording => if r.step = some 3 then 1 else 0)
    (fun r => (r.run_id, r.attempt_id, r.stage_id, r.measured_at, r.epoch))
    ⟨⟨"r", ⟨1, by decide⟩, "s", "2026-12-17T00:00:00Z", some 2, some 3, none⟩,
     ⟨"r", ⟨1, by decide⟩, "s", "2026-12-17T00:00:00Z", some 2, some 8, none⟩, rfl, by decide +kernel⟩,
  test "Result" .result "Authenticate the result of the first call" "Two equal scores from different positions"
    (fun r : Wire.Result Wire.ArtifactRef Wire.Words => if r.producer = selected 0 then 1 else 0)
    Wire.Result.fields
    ⟨⟨selected 0, [("score", some 0)]⟩, ⟨selected 1, [("score", some 0)]⟩, rfl, by decide +kernel⟩,
  test "MetricResult" .result "Select the named score" "One value at two different field names"
    (fun r : Wire.Result Wire.ArtifactRef Wire.Words => if (r.fields.map Prod.fst).contains "loss" then 1 else 0)
    (fun r => (r.producer, r.fields.map Prod.snd))
    ⟨⟨selected 0, [("loss", some 0)]⟩, ⟨selected 0, [("score", some 0)]⟩, rfl, by decide +kernel⟩,
  test "VerificationResult" .result "Identify the verdict's producing call" "An equal verdict from two different checks"
    (fun r : Wire.Result Wire.ArtifactRef Wire.Verdict => if r.producer = selected 0 then 1 else 0)
    (fun r => (r.fields.decision, r.fields.reason))
    ⟨⟨selected 0, ⟨.passed, "checked"⟩⟩, ⟨selected 1, ⟨.passed, "checked"⟩⟩, rfl, by decide +kernel⟩,
  test "History" .representation "Follow a previously published owner" "Same scope and row, inline versus independently issued"
    (fun h : Wire.History => match h.observations with
      | [.inr _] => 1
      | _ => 0)
    Wire.History.scope
    ⟨⟨"r", [.inl ⟨selected 0, [("score", some 0)]⟩]⟩,
     ⟨"r", [.inr (src 1)]⟩, rfl, by decide +kernel⟩
]

theorem unique_tests : (core.map Test.name).Nodup := by decide +kernel

def accepts (declarations : List Declaration) : Bool :=
  decide ((declarations.map fun d => (d.name, d.concept)) =
    (core.map fun t => (t.name, t.role)))

theorem coverage (ds : List Declaration) (ok : accepts ds = true)
    (d : Declaration) (existsIn : d ∈ ds) :
    ∃ t ∈ core, (t.name, t.role) = (d.name, d.concept) ∧ t.before ≠ t.after := by
  have eq := of_decide_eq_true ok
  have found : (d.name, d.concept) ∈ ds.map (fun row => (row.name, row.concept)) :=
    List.mem_map.mpr ⟨d, existsIn, rfl⟩
  rw [eq] at found
  obtain ⟨t, present, same⟩ := List.mem_map.mp found
  exact ⟨t, present, same, t.distinct⟩

def exportCore := core.map fun t =>
  Json.arr #[toJson t.name, toJson t.role, toJson t.question, toJson t.scenario,
    toJson t.before, toJson t.after]

end Ontology.Publication
