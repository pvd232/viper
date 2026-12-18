import Methods.KMeans
import Ontology.Wire

/-!
Contract tests for one public Result with typed scientific payloads.
The stage index and the independent replay function are trusted inputs here.
These tests exercise the existing Wire.admit boundary. They do not implement
a Python codec or turn a standalone reference calculation into a stage result.
-/
namespace Methods.CheckResult

open Ontology.Wire

/-- Fields of a replayed scientific result. The scalar summary stored in the
search index has a distinct constructor from the exact value it summarizes. -/
inductive Field where
  | exact (value : Rat)
  | natural (value : Nat)
  | flag (value : Bool)
  | binary64 (bits : BitVec 64)
  | bounded (bits : BitVec 64) (lower upper : Rat)
  | labels (values : List Nat)
  | centers (values : List KMeans.Point)
  deriving DecidableEq

/-- Only lossless conversions enter the exact rational interpreter. -/
def Field.asRat : Field → Option Rat
  | .exact q => some q
  | .natural n => some n
  | _ => none

theorem asRat_iff (v : Field) (q : Rat) :
    v.asRat = some q ↔ v = .exact q ∨ ∃ n : Nat, v = .natural n ∧ ↑n = q := by
  cases v <;> simp [Field.asRat]

abbrev Outputs := List (String × Field)

/-- A selector must match exactly one declared, replayed field. -/
def select (outputs : Outputs) (field : String) : Option Field :=
  match outputs.filter (fun pair => pair.1 == field) with
  | [(_, v)] => some v
  | _ => none

/-- Selection succeeds exactly when there is a single matching pair. This
also rules out two identical copies of the requested declaration. -/
theorem select_iff (outputs : Outputs) (field : String) (v : Field) :
    select outputs field = some v ↔
      outputs.filter (fun pair => pair.1 == field) = [(field, v)] := by
  constructor
  · intro ok
    unfold select at ok
    split at ok
    · rename_i name value entries
      have mem : (name, value) ∈ outputs.filter (fun pair => pair.1 == field) := by
        rw [entries]
        simp
      have key : name = field := by simpa using (List.mem_filter.mp mem).2
      rw [entries, key, Option.some.inj ok]
    · contradiction
  · intro only
    simp [select, only]

theorem unique_selection {outputs : Outputs} {field : String} {v w : Field}
    (hv : select outputs field = some v) (hw : select outputs field = some w) :
    v = w := Option.some.inj (hv.symm.trans hw)

example : select [("x", .exact 1), ("x", .exact 1)] "x" = none := by decide
example : select [("x", .exact 1)] "other" = none := by decide
example : (Field.natural 1).asRat = some 1 := by decide +kernel
example : (Field.flag true).asRat = none := rfl
example : (Field.binary64 0x3fd5555555555555).asRat = none := rfl
example : (Field.bounded 0x3fd5555555555555 (1/4) (1/2)).asRat = none := rfl

/-- This candidate public interface admits only scientific data. An arbitrary
wire Result may also hold a verification decision or a set of links. -/
inductive Kind where
  | words | exact | clustering | verdict | links
  deriving DecidableEq

abbrev Fields : Kind → Type
  | .words => Words
  | .exact => Rat
  | .clustering => KMeans.Result
  | .verdict => Verdict
  | .links => Bindings

def scientific : Kind → Bool
  | .words | .exact | .clustering => true
  | .verdict | .links => false

theorem exclude_verdict : scientific .verdict = false := rfl
theorem exclude_links : scientific .links = false := rfl

/-- A reader pins an occurrence in a successful stage and independently
replays the expected definition with its frozen arguments. -/
def accepts (kind : Kind) [DecidableEq (Fields kind)]
    (stage : ArtifactRef → Option ArtifactRef) (expected citation : ArtifactRef)
    (replay : ArtifactRef → Option (Fields kind)) (row : Result ArtifactRef (Fields kind)) : Bool :=
  (admit (fun producer fields =>
    scientific kind = true ∧ expected = citation ∧
    stage citation = some producer ∧ replay producer = some fields) row).isSome

theorem accepts_iff (kind : Kind) [DecidableEq (Fields kind)]
    (stage : ArtifactRef → Option ArtifactRef) (expected citation : ArtifactRef)
    (replay : ArtifactRef → Option (Fields kind)) (row : Result ArtifactRef (Fields kind)) :
    accepts kind stage expected citation replay row = true ↔
      scientific kind = true ∧ expected = citation ∧
      stage citation = some row.producer ∧ replay row.producer = some row.fields :=
  admit_iff _ _

/-- For one authenticated occurrence and one fixed replay, both the producer
and every output field are unique. This holds for arrays and scalar fields. -/
theorem unique_result {kind : Kind} [DecidableEq (Fields kind)]
    {stage : ArtifactRef → Option ArtifactRef} {expected first second : ArtifactRef}
    {replay : ArtifactRef → Option (Fields kind)} {a b : Result ArtifactRef (Fields kind)}
    (ha : accepts kind stage expected first replay a = true)
    (hb : accepts kind stage expected second replay b = true) : first = second ∧ a = b := by
  obtain ⟨_, fa, sa, ra⟩ := (accepts_iff ..).mp ha
  obtain ⟨_, fb, sb, rb⟩ := (accepts_iff ..).mp hb
  subst first
  subst second
  refine ⟨rfl, ?_⟩
  have hp := Option.some.inj (sa.symm.trans sb)
  rw [hp] at ra
  have hf := Option.some.inj (ra.symm.trans rb)
  cases a
  cases b
  simp_all

private def call : ArtifactRef := ⟨1, [.position 0]⟩
private def cite : ArtifactRef := ⟨2, [.position 0]⟩
private def stage (ref : ArtifactRef) : Option ArtifactRef :=
  if ref = cite then some call else none

-- An ordinary scalar preserves its exact signed-zero encoding.
private def scalar : Words := [("loss", some 0x8000000000000000)]
example : accepts .words stage cite cite (fun _ => some scalar) ⟨call, scalar⟩ = true := by decide +kernel
example : accepts .words stage cite cite (fun _ => some scalar) ⟨call, [("loss", some 0)]⟩ = false :=
  by decide +kernel

-- A binary approximation cannot silently replace the exact rational value.
example : accepts .exact stage cite cite (fun _ => some (1/3 : Rat))
    ⟨call, (6004799503160661/18014398509481984 : Rat)⟩ = false := by decide +kernel

private def replay (_ : ArtifactRef) := KMeans.fit [[0], [1]] [[0], [1]] 1
private def original : KMeans.Result := ⟨[0, 1], [[0], [1]], 1, true, 0⟩
private def swapped : KMeans.Result := { original with assignments := [1, 0] }

-- Reversing the input rows changes only assignments. Inertia alone cannot
-- authenticate the clustering, even when the centers are also checked.
example : KMeans.fit [[1], [0]] [[0], [1]] 1 = some swapped ∧
    original.inertia = swapped.inertia ∧ original.centers = swapped.centers :=
  by decide +kernel
example : accepts .clustering stage cite cite replay ⟨call, original⟩ = true := by decide +kernel
example : accepts .clustering stage cite cite replay ⟨call, swapped⟩ = false := by decide +kernel
example : accepts .clustering (fun _ => none) cite cite replay ⟨call, original⟩ = false := by decide +kernel
example : accepts .clustering (fun _ => some call) cite ⟨2, [.position 1]⟩ replay ⟨call, original⟩ = false := by decide +kernel
example : accepts .clustering stage cite cite replay ⟨⟨1, [.position 1]⟩, original⟩ = false := by decide +kernel
example : accepts .clustering stage cite cite (fun _ => none) ⟨call, original⟩ = false := by decide +kernel

end Methods.CheckResult
