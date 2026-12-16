import Std

/-! Runtime supplies observed parameter binding, original callable outcomes and
guard bytes. The decision below never executes a callable while inspecting it. -/
namespace Portable.Certification.Interface

inductive Convention where
  | array | context | stateful | entity
  deriving DecidableEq, Repr

structure Signature where
  version : Nat
  parameters : List String
  config : String
  implementation : String
  convention : Option Convention
  deriving DecidableEq, Repr

structure Entry where
  frozen : Signature
  actual : Signature
  declaration : Bool
  plain : Bool
  injected : Bool
  accumulated : Bool
  joint : Bool
  arguments : List Nat
  context : Nat
  epoch : Option Nat
  step : Option Nat
  deriving Repr

def selectCall (e : Entry) : Option Convention :=
  if !e.declaration || e.actual != e.frozen then none else
  match e.frozen.convention with
  | some .array => if e.plain then some .array else none
  | some .context => if e.injected then some .context else none
  | some .entity => if e.plain && e.joint then some .entity else none
  | some .stateful => if e.accumulated && e.arguments.isEmpty then some .stateful else none
  | none => match e.plain, e.injected with
    | true, false => some .array
    | false, true => some .context
    | _, _ => none

def Valid (e : Entry) (k : Convention) : Prop :=
  e.declaration = true ∧ e.actual = e.frozen ∧
  match k with
  | .array => e.plain = true ∧ (e.frozen.convention = some .array ∨
      (e.frozen.convention = none ∧ e.injected = false))
  | .context => e.injected = true ∧ (e.frozen.convention = some .context ∨
      (e.frozen.convention = none ∧ e.plain = false))
  | .entity => e.frozen.convention = some .entity ∧ e.plain = true ∧ e.joint = true
  | .stateful => e.frozen.convention = some .stateful ∧ e.accumulated = true ∧ e.arguments = []

theorem select_iff (e : Entry) (k : Convention) :
    selectCall e = some k ↔ Valid e k := by
  by_cases h : e.actual = e.frozen
  · cases hd : e.declaration <;> simp [selectCall, Valid, h, hd]
    cases hc : e.frozen.convention with
    | none => cases k <;> cases hp : e.plain <;> cases hi : e.injected <;> simp
    | some c => cases c <;> cases k <;> simp <;> split <;> simp_all
  · simp [selectCall, Valid, h]

structure Outcome where
  result : Except String (String × String × String × List Nat)
  -- Native return type, device, dtype and raw value words, or original exception.
  gradients : List Nat
  effects : List Nat

def decorate (f : List Nat → Outcome) (_metadata : String) := f

def record (e : Entry) (f : List Nat → Outcome) :=
  (selectCall e).map fun k =>
    (k, e.epoch, e.step, f (if k = .context then e.context :: e.arguments else e.arguments))

theorem ordinary_entry_preserved (e : Entry) (f : List Nat → Outcome)
    (metadata : String) (args : List Nat) :
    decorate f metadata = f ∧ decorate f metadata args = f args ∧
    (∀ k, selectCall e = some k ↔ Valid e k) ∧
    (∀ k, Valid e k → record e (decorate f metadata) =
      some (k, e.epoch, e.step, f (if k = .context then e.context :: e.arguments else e.arguments))) ∧
    (record e f = none ↔ ¬ ∃ k, Valid e k) := by
  refine ⟨rfl, rfl, select_iff e, ?_, ?_⟩
  · intro k hk
    simp [record, (select_iff e k).mpr hk, decorate]
  · simp only [record, ← select_iff]
    cases selectCall e <;> simp

inductive Route where
  | native (reason operation : String)
  | portable (expression : List Nat)
  deriving DecidableEq

structure Plan where
  source : String
  guards : List String
  frontend : String
  route : Route
  deriving DecidableEq

structure Evidence where
  fields : List (String × UInt64)
  uses : List (List Nat)
  status : String
  verification : List Nat

def inspectPlan (planner : List String → Option Plan) (inputs : List String) :=
  planner inputs

def evaluate (run : Plan → Except String Evidence) (owner : Nat)
    (saved current : Option Plan) (rebind : Bool) :=
  match saved with
  | none => none
  | some p => if rebind || current != some p then none else some (owner, p.route, run p)

theorem standalone_matches_managed (planner : List String → Option Plan)
    (run : Plan → Except String Evidence) (inputs : List String)
    (saved : Option Plan) (a b : Nat) (replace : Bool) :
    inspectPlan planner inputs = planner inputs ∧
    (evaluate run a saved (planner inputs) replace = none ↔
      saved = none ∨ replace = true ∨ saved ≠ planner inputs) ∧
    (∀ p, saved = some p → planner inputs = some p →
      evaluate run a saved (planner inputs) false = some (a, p.route, run p) ∧
      evaluate run b (inspectPlan planner inputs) (planner inputs) false =
        some (b, p.route, run p) ∧
      (a ≠ b → (a, p.route, run p) ≠ (b, p.route, run p))) := by
  refine ⟨rfl, ?_, ?_⟩
  · cases saved <;> cases replace <;> simp [evaluate, ne_comm]
  · intro p hs hp
    simp [evaluate, inspectPlan, hs, hp]

def exampleEntry : Entry :=
  let s : Signature := ⟨1, ["p"], "{}", "entropy", none⟩
  ⟨s,s,true,true,false,false,false,[7],9,some 1,some 2⟩

theorem boundaries :
    selectCall exampleEntry = some .array ∧
    selectCall { exampleEntry with injected := true } = none ∧
    selectCall { exampleEntry with declaration := false } = none ∧
    selectCall { exampleEntry with plain := false, injected := true } = some .context := by
  decide
def examplePlan : Plan := ⟨"entropy", ["p"], "PyTorch", .native "unsupported_operation" "torch.log"⟩

theorem invocation_witnesses :
    let run : Plan → Except String Evidence := fun _ => .ok ⟨[("value", 7)], [[0]], "native", []⟩
    let p := some examplePlan
    evaluate run 1 p p false = some (1,examplePlan.route,run examplePlan) ∧
    evaluate run 2 p p true = none ∧
    evaluate run 2 p (some {examplePlan with guards := ["q"]}) false = none ∧
    evaluate run 2 p (some {examplePlan with source := "changed"}) false = none ∧
    evaluate run 2 none none false = none := by exact ⟨rfl,rfl,rfl,rfl,rfl⟩

theorem legacy_witnesses :
    let state := {exampleEntry.frozen with convention := some .stateful}
    let entity := {exampleEntry.frozen with convention := some .entity}
    selectCall {exampleEntry with frozen := state, actual := state, arguments := [], accumulated := true} = some .stateful ∧
    selectCall {exampleEntry with frozen := state, actual := state, accumulated := true} = none ∧
    selectCall {exampleEntry with frozen := entity, actual := entity, joint := true} = some .entity ∧
    selectCall {exampleEntry with frozen := entity, actual := entity} = none ∧
    selectCall {exampleEntry with actual := entity} = none := by decide
end Portable.Certification.Interface
