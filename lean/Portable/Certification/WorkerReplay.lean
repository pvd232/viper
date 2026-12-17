import Portable.Certification.OutputCheck

/-! Reconstruct a worker's entire v2 trace directly from the original document.
A path identifies syntax, a slot identifies a computation, and a pair of
application path and slot identifies a materialization. -/
namespace Portable.Certification.WorkerReplay
open Lean (Json)
open Portable.Rational
open OutputCheck

abbrev Path := List Nat
abbrev Visit := Path × Nat
abbrev Instruction := String × List Nat
abbrev Trace := List Visit × List Instruction × List Visit

/-- An empty map still has a body in the source. Its body has no visits. -/
private def children : Tree.Layer → List Json
  | .literal _ | .scalarInput _ | .vectorInput .. | .select .. => []
  | .add x y | .sub x y | .mul x y | .div x y | .dot x y | .squaredDistance x y => [x,y]
  | .power x _ | .index x _ | .coordinate x _ | .coordinates x
  | .sum x | .product x | .count x | .mean x | .populationVariance x => [x]
  | .tabulate _ cells => cells
  | .map xs f => [xs,f]
  | .zipWith xs ys f => [xs,ys,f]

private structure Slot where
  key : String
  instruction : Instruction
  width : Nat
  count : Nat

private structure Table where
  slots : Array Slot := #[]
  uses : Array Visit := #[]

private def enumerate (shared : Bool) (axis : Nat) (depth : Nat)
    (path : Path) (node : Json) : StateT Table (Except String) Nat := do
  match depth with
  | 0 => throw "depth"
  | fuel + 1 =>
    let layer ← Tree.readLayer node
    let tag ← (← node.getObjVal? "op").getStr?
    let args ← (children layer).zipIdx.mapM fun (child,i) =>
      enumerate shared axis fuel (path ++ [i]) child
    let t ← get
    let key := node.compress
    let id := if shared then t.slots.findIdx (·.key == key) else t.slots.size
    if id = t.slots.size then
      let first := args.head?.bind (t.slots[·]?)
      let last := args.getLast?.bind (t.slots[·]?)
      let w := (first.map Slot.width).getD 0
      let width := match layer with
        | .vectorInput ns _ | .tabulate ns _ => ns.length
        | .select .. => axis
        | .map .. | .zipWith .. => (last.map Slot.width).getD 0
        | .index .. | .sum _ | .product _ | .mean _ => w
        | _ => 0
      let count := match layer with
        | .select _ positions => positions.length
        | .coordinates _ => w
        | .map .. | .zipWith .. => (first.map Slot.count).getD 0
        | _ => 0
      modify fun s => {s with slots := s.slots.push ⟨key,(tag,args),width,count⟩}
    modify fun s => {s with uses := s.uses.push (path,id)}
    return id

private structure Schedule where
  seen : Std.HashSet Visit := {}
  visits : Array Visit := #[]

/-- Build the postorder of first visits with fresh caches at every application.
The size of a sequence is determined by its source, never by a worker. -/
private def execute (slots : Array Slot) (depth : Nat) (scope : Path) (id : Nat) :
    StateT Schedule (Except String) Unit := do
  match depth with
  | 0 => throw "depth"
  | fuel + 1 =>
    if (← get).seen.contains (scope,id) then return
    let some slot := slots[id]? | throw "missing slot"
    let (tag,args) := slot.instruction
    if tag == "map" || tag == "zipWith" then
      for i in args.dropLast do execute slots fuel scope i
      let some body := args.getLast? | throw "missing body"
      for j in [:slot.count] do execute slots fuel (scope ++ [id,j]) body
    else
      for i in args do execute slots fuel scope i
    modify fun s => ⟨s.seen.insert (scope,id),s.visits.push (scope,id)⟩

def reconstruct (doc : Json) (shared : Bool) : Except String Trace := do
  let [formula,_,projected] := (← doc.getArr?).toList | throw "document"
  let p : Option Projection.Reply ← Lean.fromJson? projected
  let axis := (p.map (·.axis.length)).getD 0
  let root ← readV2Root formula
  let (id,t) ← (enumerate shared axis 64 [] root).run {}
  let (_,visits) ← (execute t.slots 64 [] id).run {}
  return (t.uses.toList,t.slots.toList.map Slot.instruction,visits.visits.toList)

/-- Equality at every position, including the first position past the end.
This rules out truncation, permutation and duplication on all three tapes. -/
def Covers {α : Type} (xs ys : List α) : Prop := ∀ i : Nat, xs[i]? = ys[i]?

theorem covers_iff {α : Type} (xs ys : List α) : Covers xs ys ↔ xs = ys :=
  ⟨fun h => List.ext_getElem? h, by rintro rfl _; rfl⟩

def faithful (t u : Trace) : Prop :=
  Covers t.1 u.1 ∧ Covers t.2.1 u.2.1 ∧ Covers t.2.2 u.2.2

theorem faithful_iff (t u : Trace) : faithful t u ↔ t = u := by
  simp only [faithful, covers_iff, Prod.ext_iff]

abbrev Reply := Answer × Trace

set_option synthInstance.maxSize 512 in
def accept (doc : Json) (shared : Bool) (a b : Reply) : Bool :=
  match reconstruct doc shared with
  | .error _ => false
  | .ok expected =>
    decide (a.2 = expected ∧ b.2 = expected) &&
      verify [("value",64,true,doc)] [a.1] [b.1]

theorem acceptance_iff (doc : Json) (shared : Bool) (a b : Reply) :
    accept doc shared a b = true ↔
      (∃ t, reconstruct doc shared = .ok t ∧ faithful a.2 t ∧ faithful b.2 t) ∧
      a.1 = b.1 ∧ valid ("value",64,true,doc) a.1 := by
  unfold accept
  cases reconstruct doc shared <;> simp [verify_iff, faithful_iff, corresponding, and_assoc]

theorem reject_omission (doc : Json) (shared : Bool) (a b : Reply) (t : Trace)
    (h : reconstruct doc shared = .ok t) (missing : a.2.1.length < t.1.length) :
    accept doc shared a b = false := by
  apply Bool.eq_false_iff.mpr
  intro ok
  obtain ⟨⟨t',ht,ha,_⟩,_⟩ := (acceptance_iff ..).mp ok
  rw [h] at ht
  cases ht
  rw [(faithful_iff ..).mp ha] at missing
  exact Nat.lt_irrefl _ missing

def packet (raw : Json) : Except String Bool := do
  let (doc,shared,a,b) ← Lean.fromJson? (α := Json × Bool × Reply × Reply) raw
  return accept doc shared a b

end Portable.Certification.WorkerReplay
