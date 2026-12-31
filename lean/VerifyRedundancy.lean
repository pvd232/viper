import Lean
import Ontology
import Ontology.Basis
import Ontology.Behavior
import Ontology.Computation
import Ontology.Correspondence
import Ontology.Derived
import Ontology.Erasure
import Ontology.Expressions
import Ontology.Inventory
import Ontology.Library
import Ontology.Lifecycle
import Ontology.Mapping
import Ontology.Minimal
import Ontology.Operations
import Ontology.Passive
import Ontology.Publication
import Ontology.Reduction
import Ontology.Relations
import Ontology.Replay
import Ontology.Runtime
import Ontology.Storage
import Ontology.Wire

/-! Advisory comparison of elaborated declarations. Compare theorem statements,
never proof terms. Keep this audit outside the trusted ontology. -/
open Lean Meta

namespace Redundancy

/-- Number parameters by first use, including dependencies in their types.
Keep unused parameters too, so dropping a premise changes the signature. -/
private def signature (xs : Array Expr) (body : Expr) : MetaM (Array Expr) := do
  let mut seen := collectFVars {} body
  for _ in [:xs.size] do
    let old := seen.fvarIds
    for id in old do
      seen := collectFVars seen (← id.getType)
    if old.size == seen.fvarIds.size then break
  for x in xs do
    seen := collectFVars seen x
  let order := seen.fvarIds.map mkFVar
  let types ← order.mapM fun x => inferType x
  return (types.push body).map fun e => e.abstract order

/-- Expose one layer of a project predicate. Avoid normalizing arbitrary
programs or recursively unfolding the generated library. -/
private def expose (e : Expr) : MetaM Expr := do
  let some n := e.getAppFn.constName? | return e
  if !(`Ontology).isPrefixOf n then return e
  return (← unfoldDefinition? e).getD e

/-- Compare both orientations of a conjunction, including on the left of
an iff. This is a review heuristic, distinct from definitional equality. -/
private def forms (e : Expr) : MetaM (Array Expr) := do
  let iff := e.isAppOfArity ``Iff 2
  let lhs ← expose (if iff then e.appFn!.appArg! else e)
  let rhs ← if iff then expose e.appArg! else pure e
  let wrap := fun x => if iff then mkApp2 (mkConst ``Iff) x rhs else x
  if !lhs.isAppOfArity ``And 2 then return #[wrap lhs]
  let a ← expose lhs.appFn!.appArg!
  let b ← expose lhs.appArg!
  return #[wrap (mkApp2 (mkConst ``And) a b), wrap (mkApp2 (mkConst ``And) b a)]

/-- One key per permitted orientation. Include the result type for programs. -/
private def keys (info : ConstantInfo) : MetaM (Array (Array Expr)) :=
  forallTelescope info.type fun xs result => do
    if info.isTheorem then
      (← forms result).mapM (signature xs)
    else if let .defnInfo d := info then
      let body := (mkAppN d.value xs).headBeta
      if result.isProp then
        (← forms body).mapM (signature xs)
      else
        pure #[(← signature xs body).push info.type]
    else pure #[]

/-- For records, compare declared field names and constructor domains,
excluding the nominal result. A matching layout can serve different roles. -/
private def recordKey (env : Environment) (n : Name) : MetaM (Array Name × Array Expr) := do
  let ind ← getConstInfoInduct n
  let ctor ← getConstInfoCtor ind.ctors.head!
  let mut domains := #[]
  let mut ty := ctor.type
  while ty.isForall do
    domains := domains.push ty.bindingDomain!
    ty := ty.bindingBody!
  return (getStructureFields env n, domains)

/-- Group by the full expression key. Hash collisions alone never match. -/
private def scan : MetaM Unit := do
  let env ← getEnv
  let mut names := #[]
  let mut records := #[]
  for (n, info) in env.constants do
    unless (`Ontology).isPrefixOf n && !n.isInternal do continue
    if isStructure env n && (getStructureFields env n).size ≥ 2 then
      records := records.push n
    if env.isProjectionFn n || isAuxRecursor env n || (← isMatcher n) then continue
    match info with
    | .defnInfo d => if !d.type.isForall && !d.type.isProp then continue
    | .thmInfo _ => pure ()
    | _ => continue
    names := names.push n
  let mut index : Std.HashMap (Bool × Array Expr) Name := {}
  let mut hits : Nat := 0
  for n in names.qsort (fun a b => a.toString < b.toString) do
    let info ← getConstInfo n
    let mut reported := false
    for shape in ← keys info do
      let key := (info.isTheorem, shape)
      if let some owner := index[key]? then
        if owner != n && !reported then
          logWarning m!"[reuse review] {owner} and {n} share a normalized signature"
          reported := true
          hits := hits + 1
      else index := index.insert key n
  let mut layouts : Std.HashMap (Array Name × Array Expr) Name := {}
  for n in records.qsort (fun a b => a.toString < b.toString) do
    let key ← recordKey env n
    if let some owner := layouts[key]? then
      logWarning m!"[reuse review] {owner} and {n} share a record layout"
      hits := hits + 1
    else layouts := layouts.insert key n
  logInfo m!"Reviewed {names.size} declarations and {records.size} records, {hits} reuse candidates"

end Redundancy

namespace AuditExamples

def left {S A B : Type} (read : S → A) (key : S → B) := ∀ x y, key x = key y → read x = read y
def right {T X Y : Type} (f : T → X) (g : T → Y) := ∀ a b, f a = f b → g a = g b
def weaker {S A B : Type} (read : S → A) (key : S → B) := ∀ x y, key x = key y ∨ read x = read y
theorem forward (p q : Prop) : (p ∧ q) ↔ (p ∧ q) := Iff.rfl
theorem swapped (p q : Prop) : (q ∧ p) ↔ (p ∧ q) := and_comm
theorem one (n : Nat) : n = n := rfl
theorem two (m : Nat) : m = m := by rfl
theorem premise (m : Nat) (_ : m > 0) : m = m := by rfl

structure First where
  x : Nat
  y : Bool

structure Same where
  x : Nat
  y : Bool

structure Other where
  x : Nat
  y : Nat

end AuditExamples

set_option maxHeartbeats 4000000 in
run_cmd Lean.Elab.Command.liftTermElabM fun _ => do
  let check := fun a b expected => do
    let xs ← Redundancy.keys (← getConstInfo a)
    let ys ← Redundancy.keys (← getConstInfo b)
    unless (xs.any fun x => ys.contains x) == expected do
      throwError m!"unexpected redundancy result for {a} and {b}"
  check ``AuditExamples.left ``AuditExamples.right true
  check ``AuditExamples.left ``AuditExamples.weaker false
  check ``AuditExamples.forward ``AuditExamples.swapped true
  check ``AuditExamples.one ``AuditExamples.two true
  check ``AuditExamples.one ``AuditExamples.premise false
  let env ← getEnv
  let layout ← Redundancy.recordKey env ``AuditExamples.First
  unless layout == (← Redundancy.recordKey env ``AuditExamples.Same) &&
      layout != (← Redundancy.recordKey env ``AuditExamples.Other) do
    throwError "layout comparison lost field types or retained the nominal result"
  Redundancy.scan
