import Ontology
import Lean.Data.Json

/-! Declarative Python boundary. A type expression denotes the host representation
of a field. Its projection determines which computation fact that field supplies.
Encoding choices (including validators and default arguments) remain explicit.
-/
namespace Ontology.Mapping
open Lean

inductive Concept where
  | value | signature | definition | application | authorization | execution
  | result | observation | verification | representation | reference | selector
  | provenance | policy | evidence | locator | implementation | failure | view
  deriving DecidableEq, Repr, ToJson

inductive Part where
  | value | arguments | definition | producer | fields | evidence | selector
  | source | context | storage | behavior | constraints
  deriving DecidableEq, Repr, ToJson

/-- Constructor application and alternation are structural. The host owns the
spelling of primitives, literals, annotation metadata and callables. -/
inductive Term where
  | name (spelling : String)
  | specialize (constructor : String) (arguments : List Term)
  | either (left right : Term)
  deriving Repr

partial def render : Term → String
  | .name x => x
  | .specialize n args => n ++ "[" ++ String.intercalate ", " (args.map render) ++ "]"
  | .either a b => render a ++ " | " ++ render b

structure Field where
  name : String
  part : Part
  annotation : Term
  initial : Option String := none

structure Declaration where
  name : String
  concept : Concept
  bases : List String
  fields : List Field
  methods : List String

structure Module where
  path : String
  declarations : List Declaration
  functions : List String

def fields (d : Declaration) := d.fields.map Field.name

def valid (d : Declaration) : Bool :=
  !d.name.isEmpty && decide (fields d).Nodup &&
    d.fields.all fun f => !f.name.isEmpty && !(render f.annotation).isEmpty

def manifest (library : List Module) : List (String × String) :=
  library.flatMap fun m => m.declarations.map fun d => (m.path, d.name)

def check (library : List Module) : Bool :=
  decide (library.map Module.path).Nodup &&
    library.all fun m =>
      decide (m.declarations.map Declaration.name).Nodup && m.declarations.all valid

theorem check_iff (library : List Module) :
    check library = true ↔ (library.map Module.path).Nodup ∧
      ∀ m ∈ library, (m.declarations.map Declaration.name).Nodup ∧
        ∀ d ∈ m.declarations, valid d = true := by
  simp [check]

/-- The declared positions are the domain, including inherited and private
names when the corresponding owner is selected. Never use equality of values
to infer an original position. -/
def project {α : Type} (d : Declaration) (read : String → α) :=
  d.fields.map fun f => (f.part, f.name, read f.name)

def recover {α : Type} (rows : List (Part × String × α)) :=
  rows.map Prod.snd

theorem recover_projection {α : Type} (d : Declaration) (read : String → α) :
    recover (project d read) = (fields d).map (fun k => (k, read k)) := by
  simp [recover, project, fields, Function.comp_def]

theorem projection_injective {α : Type} (d : Declaration) (x y : String → α) :
    project d x = project d y ↔ ∀ key ∈ fields d, x key = y key := by
  simp [project, fields]

/-- Keyed consolidation is safe only if every retained field value agrees.
Equal names in different modules never imply equal definitions. -/
def encode {α : Type} (owner : String) (d : Declaration) (read : String → α) :=
  (owner, d.name, project d read)

theorem same_definition {α : Type} (left right : String) (d : Declaration)
    (x y : String → α) :
    encode left d x = encode right d y ↔
      left = right ∧ ∀ key ∈ fields d, x key = y key := by
  simp [encode, projection_injective]

def exportModule (m : Module) : Json :=
  .arr #[toJson m.path, toJson m.functions, toJson (m.declarations.map fun d =>
    Json.arr #[toJson d.name, toJson d.concept, toJson d.bases, toJson d.methods,
      toJson (d.fields.map fun f => Json.arr #[toJson f.name, toJson f.part,
        toJson (render f.annotation), toJson f.initial])])]

end Ontology.Mapping

namespace Ontology.Mapping

abbrev Qualified := String × String

/-- A legacy name and its replacement are two spellings of the same evidence.
Keep the module in the key to distinguish equally named records. -/
def renames : List (Qualified × Qualified) := [
  (("_diagnostic.py", "DiagnosticRef"), ("_diagnostic.py", "DiagnosticReceipt")),
  (("_portable_run.py", "MetricResult"), ("_portable_run.py", "MetricEvidence"))
]

def exchange (a b x : Qualified) :=
  if x = a then b else if x = b then a else x

theorem exchange_twice (a b x : Qualified) : exchange a b (exchange a b x) = x := by
  unfold exchange
  split <;> split <;> simp_all <;> split <;> simp_all

def translate (pairs : List (Qualified × Qualified)) (x : Qualified) :=
  pairs.foldl (fun n p => exchange p.1 p.2 n) x

theorem recover_name (pairs : List (Qualified × Qualified)) (x : Qualified) :
    translate pairs.reverse (translate pairs x) = x := by
  induction pairs generalizing x with
  | nil => rfl
  | cons a as ih =>
    simp only [translate, List.reverse_cons, List.foldl_cons, List.foldl_append,
      List.foldl_nil] at *
    rw [ih, exchange_twice]

theorem distinct_names (x y : Qualified) :
    translate renames x = translate renames y ↔ x = y := by
  refine ⟨fun h => ?_, fun h => h ▸ rfl⟩
  simpa only [recover_name] using congrArg (translate renames.reverse) h

end Ontology.Mapping
