import Portable.Decoder
import Portable.Certification.OutputCheck

/-! Independently expand signed products, enumerate the bounded search,
lower every reachable choice and charge every resident operation once.
The caller provides the authenticated typed graph in postorder. Source
indices distinguish equal values selected at different keys. -/
namespace Portable.Certification.PlanReplay
open Portable.Exact Planning OutputCheck

abbrev Term := Nat × Nat × Rat

inductive Shape where
  | left (a b c : Nat)
  | right (a c d : Nat)
  | both (a b c d : Nat)
  deriving DecidableEq, Repr

def expand (s : Shape) (k : Rat) : List Term :=
  match s with
  | .left a b c => [(a,c,k),(b,c,-k)]
  | .right a c d => [(a,c,k),(a,d,-k)]
  | .both a b c d => [(a,c,k),(b,d,k),(a,d,-k),(b,c,-k)]

def value {n : Nat} (v : Nat → Coords n) (t : Term) :=
  t.2.2 * dotSpec (v t.1) (v t.2.1)

def product {n : Nat} (v : Nat → Coords n) (s : Shape) (k : Rat) :=
  k * match s with
  | .left a b c => dotSpec (subSpec (v a) (v b)) (v c)
  | .right a c d => dotSpec (v a) (subSpec (v c) (v d))
  | .both a b c d => dotSpec (subSpec (v a) (v b)) (subSpec (v c) (v d))

private theorem perm_sum {xs ys : List Rat} (p : xs.Perm ys) : xs.sum = ys.sum := by
  induction p with
  | nil => rfl
  | cons _ _ h => simp only [List.sum_cons, h]
  | swap => simp only [List.sum_cons]; grind
  | trans _ _ l r => exact l.trans r

/-- The actual discovery guard. Each occurrence contributes its coefficient,
even if it is zero. A mere equality of measured values is insufficient. -/
def matchesTerms (xs : List Term) (s : Shape) (k : Rat) :=
  xs.isPerm (expand s k)

theorem matches_iff (xs : List Term) (s : Shape) (k : Rat) :
    matchesTerms xs s k = true ↔ ∀ term, xs.count term = (expand s k).count term := by
  rw [matchesTerms, List.isPerm_iff, List.perm_iff_count]

theorem weighted_correct {n : Nat} (v : Nat → Coords n) (xs : List Term) (s : Shape)
    (k : Rat) (h : matchesTerms xs s k = true) :
    (xs.map (value v)).sum = product v s k := by
  rw [perm_sum ((List.isPerm_iff.mp h).map (value v))]
  cases s with
  | left a b c =>
    have eq := factor_left_correct (ε := String) (.ok (v a)) (.ok (v b)) (.ok (v c))
    change Except.ok (_ - _ : Rat) = Except.ok _ at eq
    have e := Except.ok.inj eq
    simp only [expand, List.map_cons, List.map_nil, List.sum_cons, List.sum_nil,
      value,product]
    grind
  | right a c d =>
    have eq := factor_right_correct (ε := String) (.ok (v a)) (.ok (v c)) (.ok (v d))
    change Except.ok (_ - _ : Rat) = Except.ok _ at eq
    have e := Except.ok.inj eq
    simp only [expand, List.map_cons, List.map_nil, List.sum_cons, List.sum_nil,
      value,product]
    grind
  | both a b c d =>
    have eq := scaled_correct (ε := String) k (.ok (v a)) (.ok (v b)) (.ok (v c)) (.ok (v d))
    simp only [expanded, factored, strict, Bind.bind, Except.bind, pure, Except.pure,
      Except.ok.injEq] at eq
    simp only [expand, List.map_cons, List.map_nil, List.sum_cons, List.sum_nil,
      value,product]
    grind

def checks (xs : List Term) : List Nat := xs.flatMap fun t => [t.1,t.2.1]

theorem strict_product {n : Nat} {ε : Type} (v : Nat → Coords n)
    (visit : List Nat → Except ε Unit) (xs : List Term) (s : Shape)
    (k : Rat) (h : matchesTerms xs s k = true) :
    (visit (checks xs)).map (fun _ => (xs.map (value v)).sum) =
    (visit (checks xs)).map (fun _ => product v s k) := by
  rw [weighted_correct v xs s k h]

structure Op where
  tag : String
  args : List Nat
  width : Nat
  source : Nat
  members : Nat
  num : Int
  den : Nat
  deriving Lean.FromJson, DecidableEq, Inhabited

structure Program where
  rules : List Nat
  nodes : List Op
  roots : List Nat
  deriving Lean.FromJson, DecidableEq

private structure Rule where
  id : Nat
  shape : Shape
  k : Rat
  guard : List Nat

private def collect (prev : Array (List Term)) (op : Op) : List Term :=
  match op.tag, op.args with
  | "dot", [x,y] => [(x,y,1)]
  | "scale", [i] =>
    let k := (op.num : Rat) / (op.den : Rat)
    prev[i]!.map fun (a,b,w) => (a,b,w*k)
  | tag, [i,j] =>
    let l := prev[i]!
    let r := prev[j]!
    if l.isEmpty || r.isEmpty || l.length + r.length > 4 then []
    else if tag == "add" then l ++ r
    else if tag == "sub" then l ++ r.map fun (a,b,w) => (a,b,-w)
    else []
  | _, _ => []

private def propose (xs : List Term) (i : Nat) : Option Rule := do
  let k := (← xs.head?).2.2
  let s ← match (xs.map Prod.fst).eraseDups, (xs.map (·.2.1)).eraseDups with
    | [a,b],[c] => some (Shape.left a b c)
    | [a],[c,d] => some (Shape.right a c d)
    | [a,b],[c,d] => some (Shape.both a b c d)
    | _,_ => none
  guard (matchesTerms xs s k)
  return ⟨i,s,k,checks xs⟩

private def discover (nodes : List Op) : List Rule := Id.run do
  let mut terms := #[]
  let mut found := #[]
  for op in nodes do
    let ts := collect terms op
    if let some r := propose ts terms.size then found := found.push r
    terms := terms.push ts
  return found.toList

/-- A bounded list of nonempty subsets. Merging by cardinality then by
index order avoids constructing a power set even when many roots match. -/
private def subsets (ids : List Nat) : List (List Nat) :=
  ids.foldr (fun i acc =>
    let more := [i] :: acc.map (i :: ·)
    ((more ++ acc).mergeSort (fun a b => decide
      (a.length < b.length ∨ (a.length = b.length ∧ a ≤ b)))).take 30) []

private structure State where
  code : Array Op := #[]
  mapping : List (Nat × Nat) := []

private abbrev Build := StateT State Option

private def emit (op : Op) : Build Nat := do
  let ops := (← get).code
  let index := ops.idxOf op
  if index = ops.size then modify fun st => {st with code := ops.push op}
  return index

private def lower (nodes : Array Op) (rules : List Rule) (fuel i : Nat) : Build Nat := do
  match fuel with
  | 0 => failure
  | fuel + 1 =>
    if let some k := (← get).mapping.lookup i then return k
    let some op := nodes[i]? | failure
    let recChild := lower nodes rules fuel
    let j ← match rules.find? (·.id == i) with
      | none => do emit {op with args := ← op.args.mapM recChild}
      | some rule => do
        let visits ← rule.guard.mapM recChild
        let some first := rule.guard.head? | failure
        let width := nodes[first]!.width
        let diff := fun x y => do emit ⟨"vsub",[← recChild x, ← recChild y],width,0,0,0,1⟩
        let pair ← match rule.shape with
          | .left a b c => do pure (← diff a b, ← recChild c)
          | .right a c d => do pure (← recChild a, ← diff c d)
          | .both a b c d => do pure (← diff a b, ← diff c d)
        let dot ← emit ⟨"dot",[pair.1,pair.2],width,0,0,0,1⟩
        let result ← if rule.k == 1 then pure dot
          else emit ⟨"scale",[dot],0,0,0,rule.k.num,rule.k.den⟩
        emit ⟨"guard",visits ++ [result],0,0,0,0,1⟩
    modify fun st => {st with mapping := (i,j) :: st.mapping}
    return j

private def compile (nodes : List Op) (roots : List Nat) (rules : List Rule) :
    Option Program := do
  let (out,s) ← (roots.mapM (lower nodes.toArray rules (nodes.length + 1))).run {}
  let used := rules.filter fun r => (s.mapping.lookup r.id).isSome
  return ⟨used.map Rule.id,s.code.toList,out⟩

def inventory (nodes : List Op) (roots : List Nat) : Option (List Program) := do
  guard (!nodes.isEmpty && !roots.isEmpty)
  for (op,i) in nodes.zipIdx do
    guard (op.den > 0 && op.args.all (· < i))
  let rules := discover nodes
  let ids := rules.map Rule.id
  let ref := Program.mk [] nodes roots
  guard (roots.all (· < nodes.length))
  if rules.isEmpty then return [ref]
  let more := (subsets ids).filter (· != ids)
  let rows ← (ids :: more).mapM fun selected =>
    compile nodes roots (rules.filter fun r => selected.contains r.id)
  return (ref :: rows).eraseDups

def work (op : Op) : Nat :=
  match op.tag with
  | "guard" => 0
  | "input" => op.width * op.members
  | "mean" => 2 * op.width * op.members + op.width
  | "dot" => 2 * op.width
  | "vsub" => op.width
  | _ => 1

def costs (ps : List Program) : List Nat :=
  ps.map fun p => (p.nodes.map work).sum

def accept (nodes : List Op) (roots : List Nat) (ps : List Program)
    (prices : List Nat) (winner : Nat) : Bool :=
  match inventory nodes roots with
  | none => false
  | some expected => decide (ps = expected) && decide (prices = costs expected) &&
    minimum prices winner

theorem acceptance_iff (nodes : List Op) (roots : List Nat) (ps : List Program)
    (prices : List Nat) (winner : Nat) :
    accept nodes roots ps prices winner = true ↔
      inventory nodes roots = some ps ∧ prices = costs ps ∧
      ∃ c, prices[winner]? = some c ∧ (∀ p ∈ prices.take winner, c < p) ∧
        (∀ p ∈ prices.drop (winner+1), c ≤ p) := by
  unfold accept
  cases inventory nodes roots with
  | none => simp
  | some expected =>
    simp only [Bool.and_eq_true, decide_eq_true_eq, minimum_iff, Option.some.injEq, and_assoc]
    constructor
    · rintro ⟨rfl, cost, first⟩
      exact ⟨rfl, cost, first⟩
    · rintro ⟨rfl, cost, first⟩
      exact ⟨rfl, cost, first⟩

theorem reject_omission (nodes : List Op) (roots : List Nat) (ps expected : List Program)
    (prices : List Nat) (winner : Nat)
    (h : inventory nodes roots = some expected) (lost : ps.length < expected.length) :
    accept nodes roots ps prices winner = false := by
  apply Bool.eq_false_iff.mpr
  intro ok
  have e := ((acceptance_iff ..).mp ok).1
  rw [h] at e
  cases e
  exact Nat.lt_irrefl _ lost

private structure SourceState where
  code : Array Op := #[]
  sources : List ((String × List Nat) × Nat) := []

private abbrev Read := StateT SourceState Option
abbrev Bindings := List (String × Nat)

private def intern (op : Op) : Read Nat := do
  let ops := (← get).code
  let index := ops.idxOf op
  if index = ops.size then modify fun st => {st with code := ops.push op}
  return index

private def source (bindings : Bindings) (role tag : String) (w m : Nat) : Read Nat := do
  let keys := (bindings.filter (·.1 == role)).map Prod.snd
  guard (keys.length == m)
  let key := (tag,keys)
  let s ← get
  if let some i := s.sources.lookup key then return i
  let i ← intern ⟨tag,[],w,s.code.size,m,0,1⟩
  modify fun st => {st with sources := (key,i) :: st.sources}
  return i

/-- Recover the graph from the decoded typed syntax. Input equality uses
original ordered row keys even when all the input bits are identical. -/
private def derive (bindings : Bindings) : {t : Portable.Shape} → Expr t → Read Nat
  | _, .input name axis => source bindings name "input" axis.length 1
  | _, .mean name axis ps => source bindings name "mean" axis.length ps.length
  | _, @Expr.vsub axis l r => do
    intern ⟨"vsub",[← derive bindings l,← derive bindings r],axis.length,0,0,0,1⟩
  | _, @Expr.dot axis l r => do
    intern ⟨"dot",[← derive bindings l,← derive bindings r],axis.length,0,0,0,1⟩
  | _, .scale k x => do intern ⟨"scale",[← derive bindings x],0,0,0,k.num,k.den⟩
  | _, .add x y => do intern ⟨"add",[← derive bindings x,← derive bindings y],0,0,0,0,1⟩
  | _, .sub x y => do intern ⟨"sub",[← derive bindings x,← derive bindings y],0,0,0,0,1⟩

def original (bindings : Bindings) (fields : Optimization.Request) :
    Option (List Op × List Nat) := do
  let (roots,s) ← ((fields.map Prod.snd).mapM (derive bindings)).run {}
  return (s.code.toList,roots)

theorem rename_outputs (bindings : Bindings) (fields : Optimization.Request)
    (rename : String → String) :
    original bindings (fields.map fun p => (rename p.1,p.2)) = original bindings fields := by
  simp [original,Function.comp_def]

def renameRoles (f : String → String) : {t : Portable.Shape} → Expr t → Expr t
  | _, .input name axis => .input (f name) axis
  | _, .mean name axis ps => .mean (f name) axis ps
  | _, .vsub a b => .vsub (renameRoles f a) (renameRoles f b)
  | _, .dot a b => .dot (renameRoles f a) (renameRoles f b)
  | _, .scale k x => .scale k (renameRoles f x)
  | _, .add a b => .add (renameRoles f a) (renameRoles f b)
  | _, .sub a b => .sub (renameRoles f a) (renameRoles f b)

def relabel (f : String → String) (bs : Bindings) :=
  bs.map fun b => (f b.1,b.2)

private theorem sameSource (bs : Bindings) (f : String → String)
    (hf : ∀ a b, f a = f b → a = b) (name tag : String) (w m : Nat) :
    source (relabel f bs) (f name) tag w m = source bs name tag w m := by
  have eq : ((relabel f bs).filter (·.1 == f name)).map Prod.snd =
      (bs.filter (·.1 == name)).map Prod.snd := by
    induction bs with
    | nil => rfl
    | cons b bs ih =>
      have iff : f b.1 = f name ↔ b.1 = name := ⟨hf _ _,congrArg f⟩
      by_cases h : b.1 = name <;>
        simp [relabel, iff, h] at ih ⊢ <;> exact ih
  unfold source
  rw [eq]

private theorem sameGraph (bs : Bindings) (f : String → String)
    (hf : ∀ a b, f a = f b → a = b) {t : Portable.Shape} (e : Expr t) :
    derive (relabel f bs) (renameRoles f e) = derive bs e := by
  induction e <;> simp only [derive, renameRoles, sameSource bs f hf, *]

theorem rename_roles (bs : Bindings) (fields : Optimization.Request)
    (f : String → String) (hf : ∀ a b, f a = f b → a = b) :
    original (relabel f bs) (fields.map fun p => (p.1,renameRoles f p.2)) =
    original bs fields := by
  have eq : ((fields.map fun p => (p.1,renameRoles f p.2)).map Prod.snd).mapM
        (derive (relabel f bs)) = (fields.map Prod.snd).mapM (derive bs) := by
    induction fields with
    | nil => rfl
    | cons x xs ih => simp only [List.map_cons, List.mapM_cons, sameGraph bs f hf, ih]
  unfold original
  rw [eq]


def verify (bindings : Bindings) (fields : Optimization.Request)
    (ps : List Program) (prices : List Nat) (winner : Nat) : Bool :=
  match original bindings fields with
  | none => false
  | some (nodes,roots) => accept nodes roots ps prices winner

theorem original_iff (bindings : Bindings) (fields : Optimization.Request)
    (ps : List Program) (prices : List Nat) (winner : Nat) :
    verify bindings fields ps prices winner = true ↔
      (∃ nodes roots, original bindings fields = some (nodes,roots) ∧
        inventory nodes roots = some ps) ∧ prices = costs ps ∧
      ∃ c, prices[winner]? = some c ∧ (∀ p ∈ prices.take winner, c < p) ∧
        (∀ p ∈ prices.drop (winner+1), c ≤ p) := by
  unfold verify
  cases original bindings fields with
  | none => simp
  | some pair =>
    obtain ⟨nodes,roots⟩ := pair
    simp only [acceptance_iff, Option.some.injEq, Prod.mk.injEq]
    constructor
    · rintro ⟨h, rest⟩
      exact ⟨⟨nodes,roots,⟨rfl,rfl⟩,h⟩,rest⟩
    · rintro ⟨⟨_,_,⟨rfl,rfl⟩,h⟩,rest⟩
      exact ⟨h,rest⟩

def packet (raw : Lean.Json) : Except String Bool := do
  let (text,keys,ps,prices,winner) ← Lean.fromJson?
    (α := String × List Nat × List Program × List Nat × Nat) raw
  let job ← Decoder.readJob text 64
  if keys.length != job.inputs.length then return false
  let bindings := (job.inputs.map (·.role.name)).zip keys
  return verify bindings job.request ps prices winner

end Portable.Certification.PlanReplay
