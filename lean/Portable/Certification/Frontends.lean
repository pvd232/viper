import Portable.Certification.Translation
import Portable.Certification.Screen

/-! Check the observed dispatcher stream, separately from the candidate V2 trees.
The Python boundary observes library objects, closes Jaxpr and pins the options
whose interpretation depends on the installed version. -/
namespace Portable.Certification.Translation
open Lean (FromJson ToJson)
open Portable.Certification.Rational (expanded collection_expansions)
open Portable.Rational.Tree (named)
open Portable.Certification.Screen (cell grid limit32)

structure Event where
  kind : String
  call : Call
  shape : List Nat
  deriving FromJson, ToJson, DecidableEq

structure Trace where
  framework : String
  inputs : List (String × List Nat)
  named : Bool
  specialization : String
  eager : Nat
  events : List Event
  outputs : List (String × Nat)
  deriving FromJson, ToJson, DecidableEq

def numpy (c : Call) : Event :=
  let kind := if c.op.startsWith "." then "method" else if c.op == "index" then "index"
    else if c.op ∈ ["mean", "sum", "prod", "var", "dot"] then "function" else "ufunc"
  ⟨kind, c, []⟩

def fx (c : Call) : Event :=
  ⟨if c.op.startsWith "." then "call_method" else "call_function", c, []⟩

/-- JAX stores a converted binary32 literal in the graph. Check its rounding
cell without changing the source rational that enters V2. -/
private def guess (n d : Nat) : Nat := Id.run do
  let x := n * 2^149
  let mut lo := 0
  let mut hi := limit32
  for _ in [:31] do
    let mid := (lo + hi) / 2
    let twice := d * (grid mid + grid (mid + 1))
    if 2*x < twice || (2*x == twice && mid % 2 == 0) then hi := mid
    else lo := mid + 1
  return lo

def magnitude (n d : Nat) : Option Nat :=
  let k := guess n d
  if 0 < d ∧ cell (n * 2^149) d k then some k else none

/-- A proposal from the search can only denote the globally nearest even code. -/
theorem literal_nearest (n d k : Nat) (h : magnitude n d = some k) :
    Portable.Certification.Screen.NearestEven (n * 2^149) d k := by
  simp only [magnitude] at h
  split at h
  · rename_i valid
    cases Option.some.inj h
    exact Portable.Certification.Screen.global_nearest valid.1 valid.2
  · contradiction

private def floatArg (n : Int) (d : Nat) : Option Operand := do
  let code ← magnitude n.natAbs d
  return .integer (if n < 0 then (code : Int) + 2^31 else code)

abbrev Slots := List (Nat × List Nat)

private def arg (env : Slots) : Operand → Option Operand
  | .ref i => do return .ref (← env[i]?).1
  | .integer n => floatArg n 1
  | .fraction n d z => if z then some (.integer (2^31)) else floatArg n d
  | .flag _ => none

private def prim (op : String) (args : List Operand) (shape : List Nat)
    (opts : List (String × Operand) := []) : Event :=
  ⟨"primitive", ⟨op, args, opts⟩, shape⟩

/-- Expand one occurrence. A mean consumes two physical slots. The divisor
comes from its own input shape. A coordinate consumes a slice and a squeeze. -/
def expand (env : Slots) (pc : Nat) (c : Call) : Option (List Event × List Nat) := do
  let i :: _ := c.args.filterMap (fun a => match a with
    | .ref i => some i | _ => none) | none
  let (_, shape) ← env[i]?
  let op := if c.op.startsWith "." || c.op.startsWith "@" then
    (c.op.drop 1).toString else c.op
  let x ← arg env (← c.args.head?)
  match op, c.args with
  | "mean", _ | "sum", _ | "prod", _ =>
    let n :: rest := shape | none
    let sum := prim (if op == "prod" then "reduce_prod" else "reduce_sum") [x] rest [("axis", .integer 0)]
    if op != "mean" then return ([sum], rest)
    return ([sum, prim "div" [.ref pc, ← floatArg n 1] rest], rest)
  | "dot", _ | "matmul", _ =>
    return ([prim "dot_general" (← c.args.mapM (arg env)) []
      [("left", .integer 0), ("right", .integer 0), ("batch", .integer 0)]], [])
  | "index", [_, .integer k] =>
    return ([prim "slice" [x] [1] [("start", .integer k), ("limit", .integer (k+1))],
      prim "squeeze" [.ref pc] [] [("axis", .integer 0)]], [])
  | "power", [_, .integer k] =>
    return ([prim "integer_pow" [x] shape [("y", .integer k)]], shape)
  | "square", [_] => return ([prim "square" [x] shape], shape)
  | "var", _ =>
    return ([prim "_var" [x] [] [("correction", .integer 0)]], [])
  | _, [_, _] =>
    let name ← [("add","add"),("subtract","sub"),("multiply","mul"),
      ("divide","div")].lookup op
    return ([prim name (← c.args.mapM (arg env)) shape], shape)
  | _, _ => none

def advance (env : Slots) (pc : Nat) (chunk : List Event) (shape : List Nat) : Slots :=
  env ++ [(pc + chunk.length - 1, shape)]

/-- The specification consumes the physical trace in non-overlapping chunks. -/
inductive Aligned : Slots → Nat → List Call → List Event → Slots → Prop where
  | done (env pc) : Aligned env pc [] [] env
  | step {env pc c cs chunk shape tail final}
      (one : expand env pc c = some (chunk, shape))
      (rest : Aligned (advance env pc chunk shape) (pc + chunk.length) cs tail final) :
      Aligned env pc (c :: cs) (chunk ++ tail) final

def unroll (env : Slots) (pc : Nat) : List Call → Option (List Event × Slots)
  | [] => some ([], env)
  | c :: cs => do
    let (events, shape) ← expand env pc c
    let (tail, final) ← unroll (advance env pc events shape) (pc + events.length) cs
    return (events ++ tail, final)

theorem unroll_iff (env : Slots) (pc : Nat) (cs : List Call) (events : List Event)
    (final : Slots) :
    unroll env pc cs = some (events, final) ↔ Aligned env pc cs events final := by
  constructor
  · induction cs generalizing env pc events final with
    | nil =>
      simp only [unroll, Option.some.injEq, Prod.mk.injEq]
      rintro ⟨rfl, rfl⟩
      exact .done _ _
    | cons c cs ih =>
      cases one : expand env pc c with
      | none => simp [unroll, one]
      | some pair =>
        obtain ⟨chunk, shape⟩ := pair
        cases rest : unroll (advance env pc chunk shape) (pc + chunk.length) cs with
        | none => simp [unroll, one, rest]
        | some pair =>
          obtain ⟨tail, last⟩ := pair
          simp [unroll, one, rest]
          rintro ⟨rfl, rfl⟩ rfl
          exact .step one (ih _ _ _ _ rest)
  · intro aligned
    induction aligned with
    | done => rfl
    | step one _ ih => simp [unroll, one, ih]

def start (p : Program) : Slots := p.inputs.zipIdx.map fun ((_, shape), i) => (i, shape)

def leaves (p : Program) (env : Slots) : Option (List (String × Nat)) := do
  let sorted := p.outputs.mergeSort fun a b => decide (a.1 ≤ b.1)
  sorted.mapM fun (key, i) => do
    let (slot, []) ← env[i]? | none
    return (key, slot)

def matchesHeader (p : Program) (t : Trace) : Bool :=
  decide (p.framework = t.framework ∧ p.inputs = t.inputs ∧ p.named = t.named ∧
    p.specialization = t.specialization ∧ t.eager = 0)

def matchesAdapter (p : Program) (t : Trace) : Bool :=
  match p.framework with
  | "NumPy" => decide (t.events = p.calls.map numpy ∧ t.outputs = p.outputs)
  | "PyTorch" => decide (t.events = p.calls.map fx ∧ t.outputs = p.outputs)
  | "JAX" =>
    match unroll (start p) p.inputs.length p.calls with
    | none => false
    | some (es, env) => decide (t.events = es ∧ leaves p env = some t.outputs)
  | _ => false

def validate (p : Program) (b : Bindings) (t : Trace) (fs : Fields) : Bool :=
  matchesHeader p t && matchesAdapter p t && accepts p b fs

def Corresponds (p : Program) (b : Bindings) (t : Trace) (fs : Fields) : Prop :=
  t.framework = p.framework ∧ t.inputs = p.inputs ∧ t.named = p.named ∧
  t.specialization = p.specialization ∧ t.eager = 0 ∧
  (∀ i, i < p.inputs.length + p.calls.length → ReachesOutput p i) ∧
  (∀ doc, (reconstruct p b).map (interpret expanded doc) = some (interpret named doc fs))

private theorem common (p : Program) (b : Bindings) (t : Trace) (fs : Fields)
    (h : validate p b t fs = true) : Corresponds p b t fs := by
  simp only [validate, matchesHeader, Bool.and_eq_true, decide_eq_true_eq] at h
  obtain ⟨⟨⟨a,b',c,d,e⟩, _⟩, ok⟩ := h
  exact ⟨a.symm, b'.symm, c.symm, d.symm, e, all_occurrences p b fs ok,
    fun doc => checked_lowering p b fs doc ok⟩

theorem numpy_translation_correct (p : Program) (b : Bindings) (t : Trace) (fs : Fields)
    (lib : p.framework = "NumPy") (ok : validate p b t fs = true) :
    Corresponds p b t fs ∧ t.events = p.calls.map numpy ∧
    t.events.map Event.call = p.calls ∧ t.outputs = p.outputs := by
  have facts := common p b t fs ok
  simp [validate, matchesAdapter, lib] at ok
  obtain ⟨⟨_, h, roots⟩, _⟩ := ok
  exact ⟨facts, h, by simp [h, Function.comp_def, numpy], roots⟩

theorem fx_translation_correct (p : Program) (b : Bindings) (t : Trace) (fs : Fields)
    (lib : p.framework = "PyTorch") (ok : validate p b t fs = true) :
    Corresponds p b t fs ∧ t.eager = 0 ∧ t.events = p.calls.map fx ∧
    t.events.map Event.call = p.calls ∧ t.outputs = p.outputs := by
  have facts := common p b t fs ok
  simp [validate, matchesAdapter, lib] at ok
  obtain ⟨⟨_, h, roots⟩, _⟩ := ok
  exact ⟨facts, facts.2.2.2.2.1, h, by simp [h, Function.comp_def, fx], roots⟩

theorem jax_translation_correct (p : Program) (b : Bindings) (t : Trace) (fs : Fields)
    (lib : p.framework = "JAX") (ok : validate p b t fs = true) :
    Corresponds p b t fs ∧ ∃ env,
      Aligned (start p) p.inputs.length p.calls t.events env ∧
      leaves p env = some t.outputs := by
  refine ⟨common p b t fs ok, ?_⟩
  simp only [validate, Bool.and_eq_true] at ok
  have adapter := ok.1.2
  unfold matchesAdapter at adapter
  rw [lib] at adapter
  cases h : unroll (start p) p.inputs.length p.calls with
  | none => simp [h] at adapter
  | some result =>
    obtain ⟨events, env⟩ := result
    simp [h] at adapter
    exact ⟨env, (unroll_iff ..).mp (adapter.1.symm ▸ h), adapter.2⟩

/-- The common premise is equality of normalized source instructions and
bindings. No assumption about candidate expressions or output samples is used. -/
theorem frontend_agreement (p q : Program) (b d : Bindings) (t u : Trace) (x y : Fields)
    (h : validate p b t x = true) (k : validate q d u y = true)
    (equiv : normalize p b = normalize q d) (distinct : p.framework ≠ q.framework) :
    x = y ∧ t ≠ u ∧ ∀ doc, interpret named doc x = interpret expanded doc y := by
  have hp := (common _ _ _ _ h).1
  have hq := (common _ _ _ _ k).1
  simp only [validate, Bool.and_eq_true] at h k
  have hx := ((accepted_iff ..).mp h.2).2
  have hy := ((accepted_iff ..).mp k.2).2
  rw [reconstruct, equiv] at hx
  rw [reconstruct] at hy
  have same := Option.some.inj (hx.symm.trans hy)
  refine ⟨same, ?_, ?_⟩
  · intro eq
    exact distinct (hp.symm.trans ((congrArg Trace.framework eq).trans hq))
  · intro doc
    rw [same, collection_expansions.1]

end Portable.Certification.Translation
