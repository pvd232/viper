import Ontology.Publication
import Ontology.Passive

/-! Erasure concerns what a consumer can observe. The source name is useful
for generating a Python adapter but does not participate in the product.
The interpretation of a value is fixed by the chosen consumer. -/
namespace Ontology.Erasure

open Ontology.Mapping Ontology.Basis Ontology.Minimal

variable {Tag Args Observation : Type}

/-- A consumer can discard an adapter name exactly when changing just
that name cannot change its answer on any admissible arguments. -/
theorem omit_name_iff (read : Tag × Args → Observation) :
    Sufficient read Prod.snd ↔
      ∀ (a b : Tag) (x : Args), read (a, x) = read (b, x) := by
  constructor
  · intro enough a b x
    exact enough (a, x) (b, x) rfl
  · rintro same ⟨a, x⟩ ⟨b, y⟩ eq
    change x = y at eq
    subst y
    exact same a b x

inductive Operation where
  | stage | run | retry | benchmark
  deriving DecidableEq

/-- The four public functions supply the operation. Both the file and its
interpretation are observable. The generic argument record alone cannot
determine which function was called. -/
def execute (operation : Operation) (run : Operation → Args → Observation)
    (argument : Tag × Args) : Observation :=
  run operation argument.2

theorem shared_request (op : Operation) (run : Operation → Args → Observation) :
    Sufficient (execute (Tag := Tag) op run) Prod.snd := by
  exact (omit_name_iff _).mpr fun _ _ _ => rfl

def retryWitness : Separation (fun x : Operation × String => decide (x.1 = .retry)) Prod.snd :=
  ⟨(.run, "plan.yaml"), (.retry, "plan.yaml"), rfl, by decide⟩

theorem operation_required :
    ¬ Sufficient (fun x : Operation × String => decide (x.1 = .retry)) Prod.snd :=
  rejects_erasure retryWitness

/-- Callers supply the candidate type. Winner is evidence submitted by
a worker. Replay separately determines whether it is the expected winner. -/
abbrev Choice (Candidate : Type) := List Candidate × List Nat × Nat

def replay {Candidate : Type} [DecidableEq Candidate]
    (expected : Choice Candidate) (submitted : Tag × Choice Candidate) : Bool :=
  decide (submitted.2 = expected)

theorem shared_decision {Candidate : Type} [DecidableEq Candidate]
    (expected : Choice Candidate) :
    Sufficient (replay (Tag := Tag) expected) Prod.snd := by
  exact (omit_name_iff _).mpr fun _ _ _ => rfl

def expectedTie : Choice Nat := ([7, 7], [3, 3], 0)
def dropWinner (c : Choice Nat) := (c.1, c.2.1)
def checkTie (c : Choice Nat) := replay expectedTie ((), c)

theorem winner_required : ¬ Sufficient checkTie dropWinner :=
  rejects_erasure ⟨expectedTie, ([7, 7], [3, 3], 1), rfl, by decide +kernel⟩

/-- Query an anonymous product by ordered occurrence. The operation can
inspect role and position. It cannot recover the originating Python name. -/
abbrev Product (V : Type) := Concept × List (Part × String × V)

def query {V : Type} (x : Tag × Product V) (i : Nat) :=
  (x.2.1, x.2.2[i]?)

theorem anonymous_product {V : Type} :
    Minimal (query (Tag := Tag) (V := V)) Prod.snd := by
  constructor
  · exact (omit_name_iff _).mpr fun _ _ _ => rfl
  · intro x y eq
    apply Prod.ext
    · have sameRole := congrArg Prod.fst (congrFun eq 0)
      exact sameRole
    · apply List.ext_getElem?
      intro i
      exact congrArg Prod.snd (congrFun eq i)

/-- One compiler decision for every original row. Only the target role
and field projections reach the anonymous representation. -/
def adapters (sources : List Passive.Layout) :=
  (sources.map fun s => Passive.owner s.1).eraseDups

theorem adapter_coverage (sources : List Passive.Layout) (q : Qualified) :
    q ∈ adapters sources ↔ ∃ s ∈ sources, Passive.owner s.1 = q := by
  simp [adapters]

/-- An admitted summary recovers the selection and the exact evidence.
The reference also retains which execution produced equal evidence. -/
theorem finding_erasure {X Plan Stats : Type} (ref : X → Wire.ArtifactRef)
    (plan : X → Plan) (stats : X → Stats)
    (resolve : Wire.ArtifactRef → Option (Plan × Stats))
    (valid : ∀ x, resolve (ref x) = some (plan x, stats x)) :
    Minimal (fun x => (ref x, plan x, stats x)) ref := by
  constructor
  · intro x y eq
    apply Prod.ext eq
    apply Option.some.inj
    exact (valid x).symm.trans ((congrArg resolve eq).trans (valid y))
  · intro x y eq
    exact congrArg Prod.fst eq

def projectFields (refs : List (List Wire.ArtifactRef)) (field : String) :=
  refs.map (fun row => row.map (fun ref => Ontology.Minimal.select ref field))

/-- The diagnostic and group positions select the original occurrence,
even when two diagnostics in the same report have equal references. -/
theorem cell_erasure (refs : List (List Wire.ArtifactRef)) (field : String)
    (i j : Nat) (row : List Wire.ArtifactRef) (ref : Wire.ArtifactRef)
    (hi : refs[i]? = some row) (hj : row[j]? = some ref) :
    ((projectFields refs field)[i]?.bind fun r => r[j]?) =
      some (Ontology.Minimal.select ref field) := by
  simp [projectFields, hi, hj]

theorem position_required (ref : Wire.ArtifactRef) :
    ¬ Sufficient (fun i : Fin 2 => (i, ref)) (fun _ => ref) := by
  intro h
  have eq : (0 : Fin 2) = 1 := congrArg Prod.fst (h 0 1 rfl)
  exact (by decide : (0 : Fin 2) ≠ 1) eq

/-- Name occurrences rather than deduplicating equal targets. -/
def numbered (role : String) : Nat → List Wire.ArtifactRef → Wire.Bindings
  | _, [] => []
  | i, r :: rs => (role ++ "_" ++ toString i, r) :: numbered role (i+1) rs

theorem numbered_roundtrip (role : String) (i : Nat) (refs : List Wire.ArtifactRef) :
    (numbered role i refs).map Prod.snd = refs := by
  induction refs generalizing i with
  | nil => rfl
  | cons r rs ih => simp [numbered, ih]

def groupResult (x : Wire.ArtifactRef × List Wire.ArtifactRef) :
    Wire.Result Wire.ArtifactRef Wire.Bindings :=
  ⟨x.1, numbered "group" 0 x.2⟩

/-- For admitted groups the producer and original summary occurrences survive.
The preceding finding_erasure theorem recovers each plan and exact payload. -/
theorem diagnostic_erasure :
    Minimal (id : Wire.ArtifactRef × List Wire.ArtifactRef → _) groupResult := by
  constructor
  · intro x y h
    have eq := congrArg (fun r : Wire.Result Wire.ArtifactRef Wire.Bindings =>
      (r.producer, r.fields.map Prod.snd)) h
    simp [groupResult, numbered_roundtrip] at eq
    exact Prod.ext eq.1 eq.2
  · intro x y h
    exact congrArg groupResult h

abbrev Presentation := Wire.ArtifactRef × Wire.ArtifactRef × Wire.ArtifactRef ×
  List Wire.ArtifactRef

def presentation (definition : Wire.ArtifactRef) (p : Presentation) : Wire.Application :=
  ⟨definition, ("title", p.1) :: ("kind", p.2.1) :: ("field", p.2.2.1) ::
    numbered "diagnostic" 0 p.2.2.2⟩

def diagnosticsOf (a : Wire.Application) := (a.arguments.drop 3).map Prod.snd

/-- The previous echo output is a projection of the application, including
every repeated input. This says nothing about an independently rendered view. -/
theorem report_echo (definition : Wire.ArtifactRef) (p : Presentation) :
    diagnosticsOf (presentation definition p) = p.2.2.2 := by
  simp [diagnosticsOf, presentation, numbered_roundtrip]

theorem report_erasure (definition : Wire.ArtifactRef) :
    Minimal (id : Presentation → _) (presentation definition) := by
  constructor
  · rintro ⟨t,k,f,ds⟩ ⟨t',k',f',ds'⟩ eq
    have ordered := congrArg diagnosticsOf eq
    simp only [report_echo] at ordered
    simp [presentation] at eq
    exact Prod.ext eq.1 (Prod.ext eq.2.1 (Prod.ext eq.2.2.1 ordered))
  · intro x y h
    exact congrArg (presentation definition) h

/-- Changing the field is observable even when the input list stays fixed. -/
theorem field_required (t k f g d : Wire.ArtifactRef) (diff : f ≠ g) :
    ¬ Sufficient (fun p : Presentation => p.2.2.1) (fun p => p.2.2.2) :=
  fun h => diff (h (t,k,f,[d]) (t,k,g,[d]) rfl)

end Ontology.Erasure
