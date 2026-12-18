import Ontology.Mapping
import Ontology.Minimal

/-! Consumer observations for the VIPER core.

A witness consists of an operation, a fixed environment and two admissible
alternatives. Neither the old class name nor its field list is an input.
The finite experiments give lower bounds for these particular operations.
They cannot determine how many Python classes a host needs.
-/
namespace Ontology.Basis

open Ontology.Mapping Ontology.Minimal Lean

/-- A witness for forgetting a distinction must agree on what remains.
A pair of unequal records alone would establish nothing. -/
structure Separation {S A B : Type} (read : S → A) (keep : S → B) where
  first : S
  second : S
  erased : keep first = keep second
  changed : read first ≠ read second

theorem rejects_erasure {S A B : Type} {read : S → A} {keep : S → B}
    (pair : Separation read keep) : ¬ Sufficient read keep := by
  intro sufficient
  exact pair.changed (sufficient _ _ pair.erased)

/-- Any replacement must preserve the distinction, even if it uses a wholly
different encoding or stores no fields with the old names. -/
theorem separation_required {S A B C : Type} {read : S → A} {keep : S → B}
    (pair : Separation read keep) (encode : S → C)
    (sound : Sufficient read encode) : encode pair.first ≠ encode pair.second :=
  cannot_merge read encode sound pair.first pair.second pair.changed

def roles : List Concept :=
  [.value, .signature, .definition, .application, .authorization, .execution,
   .result, .observation, .verification, .representation, .reference, .selector,
   .provenance, .policy, .evidence, .locator, .implementation, .failure, .view]

theorem complete (role : Concept) : role ∈ roles := by cases role <;> decide
theorem unique : roles.Nodup := by decide
theorem size : roles.length = 19 := by rfl

/-- Every test fixes a common context. A choice denotes a local change,
independent of any spelling or location in a Python declaration. -/
structure Trial where
  question : String
  fixed : String
  first : String
  second : String
  deriving ToJson

def trial : Concept → Trial
  | .value => ⟨"Is the gap negative?", "zero threshold", "gap = -1", "gap = 1"⟩
  | .signature => ⟨"Does this vector fit?", "two input coordinates", "width 2", "width 3"⟩
  | .definition => ⟨"What does this operator return?", "inputs 2 and 3", "multiply", "add"⟩
  | .application => ⟨"What is left minus right?", "sources 2 and 3", "left = 2", "left = 3"⟩
  | .authorization => ⟨"May call 7 run?", "same metric and inputs", "grant 7", "grant 8"⟩
  | .execution => ⟨"Which attempt produced this?", "two identical outcomes", "attempt 1", "attempt 2"⟩
  | .result => ⟨"Is the submitted sum correct?", "2 + 3", "submitted 5", "submitted 6"⟩
  | .observation => ⟨"Which step is cited?", "loss 4 at steps 3 and 8", "first position", "second position"⟩
  | .verification => ⟨"May the result be published?", "same submitted fields", "accept", "reject"⟩
  | .representation => ⟨"Which unsigned integer is decoded?", "bytes 01 00", "little endian", "big endian"⟩
  | .reference => ⟨"Which immutable owner resolves?", "same field 0", "owner A with value 7", "owner B with value 9"⟩
  | .selector => ⟨"Which value resolves?", "one owner with fields 7 and 9", "first field", "second field"⟩
  | .provenance => ⟨"Is the record downstream of A?", "equal input bytes from A and B", "edge to A", "edge to B"⟩
  | .policy => ⟨"Is the tied score eligible?", "score = cutoff = 3", "inclusive", "exclusive"⟩
  | .evidence => ⟨"Are the agreeing workers distinct?", "two replies of 5", "starts 4 and 5", "starts 4 and 4"⟩
  | .locator => ⟨"Is the object locally available?", "same digest, only local store mounted", "local", "remote"⟩
  | .implementation => ⟨"How many products execute?", "same product requested twice", "shared", "recomputed"⟩
  | .failure => ⟨"Can supplying the missing input repair this?", "no output", "missing input", "zero divisor"⟩
  | .view => ⟨"Which citation comes first?", "citations 13 and 9", "authored order", "reverse order"⟩

/-- These are the consumers of the trial inputs. A rejected submission is
a valid checker input. Publication only accepts a positive verdict. -/
def observe : Concept → Bool → Int
  | .value, b => if (if b then 1 else -1 : Int) < 0 then 1 else 0
  | .signature, b => if [2, 3].length = (if b then 3 else 2) then 1 else 0
  | .definition, b => if b then 2 + 3 else 2 * 3
  | .application, b =>
      let args : Int × Int := if b then (3, 2) else (2, 3)
      args.1 - args.2
  | .authorization, b => if 7 ∈ (if b then [8] else [7]) then 1 else 0
  | .execution, b => [(1, 5), (2, 5)][if b then 1 else 0]!.1
  | .result, b => if (if b then 6 else 5) = 2 + 3 then 1 else 0
  | .observation, b => [(3, 4), (8, 4)][if b then 1 else 0]!.1
  | .verification, b => if (if b then "reject" else "accept") = "accept" then 1 else 0
  | .representation, b =>
      let bytes : Int × Int := if b then (1, 0) else (0, 1)
      256 * bytes.1 + bytes.2
  | .reference, b => (if b then [9] else [7])[0]!
  | .selector, b => [7, 9][if b then 1 else 0]!
  | .provenance, b => if "A" ∈ (if b then ["B"] else ["A"]) then 1 else 0
  | .policy, b => if (if b then decide (3 < 3) else decide (3 ≤ 3)) then 1 else 0
  | .evidence, b => if [4, if b then 4 else 5].Nodup then 1 else 0
  | .locator, b => if (if b then "remote" else "local") ∈ ["local"] then 1 else 0
  | .implementation, b => Int.ofNat (if b then [6, 6] else [6]).length
  | .failure, b => if (if b then "zero divisor" else "missing input") = "missing input" then 1 else 0
  | .view, b => (if b then [13, 9].reverse else [13, 9]).head!

theorem distinguish (role : Concept) :
    observe role false ≠ observe role true := by
  cases role <;> decide +kernel

/-- The independent experimental choices are a test space, not an assertion
that every product of arbitrary production records is a legal workflow. -/
abbrev Choices := Concept → Bool

def answers (w : Choices) (query : Concept) : Int := observe query (w query)

def discard (forgotten : Concept) (w : Choices) (k : Concept) : Option Bool :=
  if k = forgotten then none else some (w k)

def counterexample (k : Concept) : Separation answers (discard k) where
  first := fun _ => false
  second := fun j => decide (j = k)
  erased := by
    funext j
    by_cases same : j = k <;> simp [discard, same]
  changed := by
    intro same
    have answer := congrFun same k
    simp [answers, distinguish k] at answer

theorem necessary (k : Concept) : ¬ Sufficient answers (discard k) :=
  rejects_erasure (counterexample k)

theorem choices_minimal : Minimal answers (id : Choices → Choices) := by
  constructor
  · intro x y h
    exact congrArg answers h
  · intro x y h
    funext k
    have eq : observe k (x k) = observe k (y k) := congrFun h k
    change x k = y k
    cases hx : x k <;> cases hy : y k <;> rw [hx, hy] at eq
    · exact (distinguish k eq).elim
    · exact (distinguish k eq.symm).elim

def exportTrials : Json :=
  toJson (roles.map fun k => (k, trial k, observe k false, observe k true))

end Ontology.Basis
