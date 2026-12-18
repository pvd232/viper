import Ontology
import Lean.Data.Json

/-! Concrete record vocabulary for the canonical v1 encoder.
The host reader checks each path against the decoded source before use. -/
namespace Ontology.Wire

inductive Segment where
  | name (value : String)
  | position (value : Nat)
  deriving DecidableEq

abbrev Path := List Segment

structure ArtifactRef where
  digest : Digest
  selector : Path
  deriving DecidableEq

abbrev Names := List String
abbrev Bindings := List (String × ArtifactRef)
abbrev Words := List (String × Option (BitVec 64))
abbrev Binary := ByteArray

inductive ExecutionMode where
  | reproducible | relaxed | custom
  deriving DecidableEq

inductive DocumentKind where
  | stage_invocation | artifact_pointer | run_spec | resolved_run | benchmark_spec | benchmark_result | attempt_journal | resolved_attempt | stage_reuse
  deriving DecidableEq, Lean.ToJson

inductive Purpose where
  | metric | stage | verification | diagnostic | report
  deriving DecidableEq

structure Definition where
  purpose : Purpose
  implementation : Digest
  inputs : Names
  outputs : Names
  nullable : Names

structure Application where
  definition : ArtifactRef
  arguments : Bindings

abbrev Calls := List Application
structure Assignment where
  scope : String
  calls : Calls

structure Execution where
  assignment : ArtifactRef
  starts : Names

structure Data where
  format : String
  content : Binary

inductive Decision where
  | passed | failed | inconclusive
  deriving DecidableEq

structure Verdict where
  decision : Decision
  reason : String

abbrev RunId := String
abbrev StageId := String
abbrev AttemptNumber := { n : Nat // n > 0 }
abbrev ObservedAt := String
abbrev Coordinate := Option Nat
abbrev RouteEvidence := Option String

/-- Evidence recorded at the worker boundary before a history is sealed. -/
structure Recording where
  run_id : RunId
  attempt_id : AttemptNumber
  stage_id : StageId
  measured_at : ObservedAt
  epoch : Coordinate
  step : Coordinate
  evidence : RouteEvidence

structure Result (Producer Fields : Type) where
  producer : Producer
  fields : Fields

/-- A row published before sealing keeps its independent owner. -/
abbrev Observation := Sum (Result ArtifactRef Words) ArtifactRef
abbrev Observations := List Observation

def retain (issued : Option ArtifactRef) (row : Result ArtifactRef Words) : Observation :=
  match issued with
  | none => .inl row
  | some ref => .inr ref

def follow (lookup : ArtifactRef → Option (Result ArtifactRef Words)) :
    Observation → Option (Result ArtifactRef Words)
  | .inl row => some row
  | .inr ref => lookup ref

theorem retain_iff (lookup : ArtifactRef → Option (Result ArtifactRef Words))
    (issued : Option ArtifactRef) (row : Result ArtifactRef Words) :
    follow lookup (retain issued row) = some row ↔
    ∀ ref, issued = some ref → lookup ref = some row := by
  cases issued <;> simp [follow, retain]

theorem retain_order (lookup : ArtifactRef → Option (Result ArtifactRef Words))
    (rows : List (Option ArtifactRef × Result ArtifactRef Words))
    (valid : ∀ p ∈ rows, ∀ ref, p.1 = some ref → lookup ref = some p.2) :
    (rows.map (fun p => retain p.1 p.2)).map (follow lookup) =
      rows.map (fun p => some p.2) := by
  rw [List.map_map]
  apply List.map_congr_left
  intro p hp
  exact (retain_iff lookup p.1 p.2).mpr (valid p hp)

theorem published_unique (lookup : ArtifactRef → Option (Result ArtifactRef Words))
    (ref : ArtifactRef) (a b : Result ArtifactRef Words)
    (first : follow lookup (retain (some ref) a) = some a)
    (second : follow lookup (retain (some ref) b) = some b) : a = b :=
  Option.some.inj (first.symm.trans second)
structure History where
  scope : String
  observations : Observations

/-- The erased wire value acquires its index only after checking its producer. -/
def Admitted {F : Type} (valid : ArtifactRef → F → Prop) :=
  Ontology.Result ArtifactRef (fun p => { x : F // valid p x })

def admit {F : Type} (valid : ArtifactRef → F → Prop)
    [∀ p x, Decidable (valid p x)] (r : Result ArtifactRef F) : Option (Admitted valid) :=
  if ok : valid r.producer r.fields then some ⟨r.producer, r.fields, ok⟩ else none

theorem admit_iff {F : Type} (valid : ArtifactRef → F → Prop)
    [∀ p x, Decidable (valid p x)] (r : Result ArtifactRef F) :
    (admit valid r).isSome = true ↔ valid r.producer r.fields := by
  unfold admit
  split <;> simp_all <;> rfl

def validMetric (d : Definition) (fields : Words) : Prop :=
  d.purpose = .metric ∧ d.outputs ≠ [] ∧ d.outputs.Nodup ∧
  fields.map Prod.fst = d.outputs ∧
  ∀ name, (name, none) ∈ fields → name ∈ d.nullable

theorem field_order (d : Definition) (fields : Words) (h : validMetric d fields)
    (i : Nat) : fields[i]?.map Prod.fst = d.outputs[i]? := by
  rw [← h.2.2.2.1, List.getElem?_map]

theorem field_unique (d : Definition) (fields : Words) (h : validMetric d fields) :
    (fields.map Prod.fst).Nodup := h.2.2.2.1.symm ▸ h.2.2.1

/-- One write per issued position. Retrying the same publication is idempotent. -/
def bind (existing : Option Digest) (candidate : Digest) : Option Digest :=
  match existing with
  | none => some candidate
  | some prior => if prior = candidate then some prior else none

theorem bind_iff (old : Option Digest) (value : Digest) :
    bind old value = some value ↔ old = none ∨ old = some value := by
  cases old <;> simp [bind] <;> split <;> simp_all

theorem bind_once (a b : Digest) :
    bind (bind none a) b = some b ↔ a = b := by simp [bind_iff, show bind none a = some a by rfl]

/-- Accept precisely the canonical spelling of a successful parse. -/
def canonical {A : Type} (encode : A → ByteArray) (parse : ByteArray → Option A)
    (roundtrip : ∀ a, parse (encode a) = some a) : Representation A ByteArray where
  encode := encode
  decode b := (parse b).filter fun a => encode a == b
  roundtrip := by intro a; simp [roundtrip]
  canonical := by
    intro b a
    cases h : parse b with
    | none => simp
    | some x =>
      simp

theorem canonical_iff {A : Type} (encode : A → ByteArray) (parse : ByteArray → Option A)
    (law : ∀ a, parse (encode a) = some a) (bytes : ByteArray) (a : A) :
    (canonical encode parse law).decode bytes = some a ↔ encode a = bytes := by
  constructor
  · exact (canonical encode parse law).canonical bytes a
  · rintro rfl
    exact (canonical encode parse law).roundtrip a

end Ontology.Wire
