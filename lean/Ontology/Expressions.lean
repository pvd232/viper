import Ontology.Runtime
import Ontology.Passive
import Portable.Certification.ScalarInputs

/-!
A wire layout fixes an ordered list of named typed operands. The opcode
remains in the wire and determines evaluation. Two operations can reuse
a layout exactly when those signatures agree. This bound concerns total
records with fixed slots, independent of the implementation language.
-/
namespace Ontology.Expressions
open Mapping Lean
open _root_.Ontology.Runtime (Boundary test)
open Portable.Rational Portable.Certification.Projection Portable.Certification.Rational

abbrev Shape := List (String × String)
abbrev Constructor := String × Shape

def tags (ops : List Constructor) (shape : Shape) : List String :=
  (ops.filter fun c => decide (c.2 = shape)).map Prod.fst

def families (ops : List Constructor) : List (List String) :=
  (ops.map Prod.snd).eraseDups.map (tags ops)

theorem covered (ops : List Constructor) (c : Constructor) (h : c ∈ ops) :
    tags ops c.2 ∈ families ops ∧ c.1 ∈ tags ops c.2 := by
  constructor
  · apply List.mem_map.mpr
    exact ⟨c.2, List.mem_eraseDups.mpr (List.mem_map.mpr ⟨c, h, rfl⟩), rfl⟩
  · exact List.mem_map.mpr ⟨c, List.mem_filter.mpr ⟨h, by simp⟩, rfl⟩

theorem member_iff (ops : List Constructor) (tag : String) (shape : Shape) :
    tag ∈ tags ops shape ↔ (tag, shape) ∈ ops := by
  simp only [tags, List.mem_map, List.mem_filter, decide_eq_true_eq]
  constructor
  · rintro ⟨⟨a, b⟩, ⟨h, rfl⟩, rfl⟩
    exact h
  · exact fun h => ⟨(tag, shape), ⟨h, rfl⟩, rfl⟩

theorem minimal {α : Type} (ops : List Constructor) (encode : Constructor → α)
    (read : α → Shape) (sound : ∀ c ∈ ops, read (encode c) = c.2)
    (a b : Constructor) (ha : a ∈ ops) (hb : b ∈ ops) (diff : a.2 ≠ b.2) :
    encode a ≠ encode b := by
  intro same
  exact diff ((sound a ha).symm.trans ((congrArg read same).trans (sound b hb)))

/-- The actual checker must finish a defined scalar for each nonempty
assignment, even if the enclosing consumer never visits its body. -/
theorem scalar_iff (axis : Axis) (formula : Json) (names : List String)
    (groups : List (List Member)) (q : Rat) :
    scalarValue Tree.named axis formula names groups = .ok q ↔
    names ≠ [] ∧ names.length = groups.length ∧
      Tree.run formula axis (sourceInputs names groups) = .ok (some q) := by
  unfold scalarValue Tree.run
  cases names with
  | nil => simp [Bind.bind, Except.bind, throw, pure, Except.pure]
  | cons n ns =>
    by_cases len : (n :: ns).length = groups.length
    · generalize Tree.runWith Tree.named formula axis (sourceInputs (n :: ns) groups) = result
      cases result with
      | error => simp [len, Bind.bind, Except.bind] at *
      | ok x => cases x <;> simp [len, Bind.bind, Except.bind, throw, pure, Except.pure] at *
    · simp only [List.length_cons] at len
      simp [len, Bind.bind, Except.bind, throw, pure, Except.pure]

/-- Replace the protocol reply with the original projection, in order.
The parse must consume each name in first-use order and return the exact
rational witnessed by the scalar denotation. -/
theorem authenticated_scalar (source : Source) (qs : List Selection) (reply : Reply)
    (checked : accept source qs reply = true) (axis : Axis)
    (formula : Json) (names : List String) (q : Rat) :
    scalarValue Tree.named axis formula names reply.groups = .ok q ↔
    names ≠ [] ∧ names.length = qs.length ∧
    Tree.run formula axis (sourceInputs names (qs.map (members source))) = .ok (some q) := by
  obtain ⟨_, _, _, _, groups, _⟩ :=
    (projection_preserves_occurrences source qs reply).mp checked
  rw [groups, scalar_iff, List.length_map]

theorem first_use (axis : Axis) (formula : Json) (names : List String)
    (groups : List (List Member)) (q : Rat)
    (ok : scalarValue Tree.named axis formula names groups = .ok q) :
    ∃ p, Tree.parse formula axis (sourceInputs names groups) = .ok p ∧
      p.2.reverse.eraseDups = names := by
  obtain ⟨_, h, run⟩ := (scalar_iff _ _ _ _ _).mp ok
  obtain ⟨p, _, parse, order, _, _⟩ := (Tree.run_iff _ _ _ _).mp run
  exact ⟨p, parse, by simpa [sourceInputs, List.map_fst_zip, ← h] using order⟩

theorem split_groups {α : Type} (front rest : List α) (names : List String)
    (h : names.length = front.length) :
    (front ++ rest).take names.length = front ∧ (front ++ rest).drop names.length = rest := by
  simp [h]

/-- Repeated member values retain their own positions. -/
theorem ordered_reads {M : Type} (positions : List Nat) (members : List M)
    (lengths : positions.length = members.length) :
    (positions.zip members).unzip = (positions, members) := by
  induction positions generalizing members with
  | nil => cases members <;> simp_all
  | cons x xs ih =>
    cases members with
    | nil => simp at lengths
    | cons y ys => simp [ih ys (by simpa using lengths)]

def roots {A : Type} (uses : List ((A × List Nat) × Nat)) : List (A × Nat) :=
  (uses.filter fun u => u.1.2.isEmpty).map fun u => (u.1.1, u.2)

theorem roots_append {A : Type} (a b : List ((A × List Nat) × Nat)) :
    roots (a ++ b) = roots a ++ roots b := by simp [roots]

theorem rooted_use {A : Type} (address : A) (link : Nat) (path : List Nat) :
    roots [((address, path), link)] = if path = [] then [(address, link)] else [] := by
  cases path <;> simp [roots]

theorem source_origin {K Pin Selection M : Type} (key : K) (pin : Pin) (s : Selection)
    (members : List M) :
    ((Sum.inl key : Sum K (Pin × Selection)), members) ≠ (Sum.inr (pin, s), members) := by
  simp

theorem source_substitution {K Pin S M : Type} (p p' : Pin) (s s' : S) (xs ys : List M) :
    ((Sum.inr (p, s) : Sum K (Pin × S)), xs) = (Sum.inr (p', s'), ys) ↔
      (p = p' ∧ s = s') ∧ xs = ys := by simp

theorem fixed_policy {Op Policy : Type} (fixed : Policy) (x : Op × Policy)
    (admitted : x.2 = fixed) : (x.1, fixed) = x := by rw [← admitted]

/-- Each contrast fixes a consumer and varies an input to that consumer.
These witnesses require the information, independently of class identity. -/
def boundaries : List Boundary := [
  ⟨"_portable_tree.py", "Constant", "value", "Check that a literal can serve as a denominator",
    test 1 0 (· != 0)⟩,
  ⟨"_portable_tree.py", "ScalarInput", "binding", "Resolve a scalar in the current scope",
    test "x" "y" (["x"].contains ·)⟩,
  ⟨"_portable_tree.py", "Binary", "op", "Division by zero fails while multiplication remains defined",
    test "mul" "div" (fun op => op != "div" || (0 : Nat) != 0)⟩,
  ⟨"_portable_tree.py", "Power", "exponent", "Check definedness at a zero base",
    test (1 : Int) (-1) (fun n => decide (0 ≤ n))⟩,
  ⟨"_portable_tree.py", "Select", "positions", "Keep the original position of the first selected element",
    test [1,0] [0,1] (fun xs => xs.head? == some 1)⟩,
  ⟨"_portable_tree.py", "Index", "index", "Check the local offset against the projected length",
    test 0 1 (fun i => [7][i]?.isSome)⟩,
  ⟨"_portable_tree.py", "VectorInput", "axis", "Require equal ordered axes before applying a vector operator",
    test ["x","y"] ["y","x"] (· == ["x","y"])⟩,
  ⟨"_portable_tree.py", "Tabulate", "cells", "Require one cell per name on a two-coordinate axis",
    test [1,2] [1] (fun xs => xs.length == 2)⟩,
  ⟨"_portable_tree.py", "Coordinate", "name", "Find a name on the vector axis",
    test "x" "z" (["x","y"].contains ·)⟩,
  ⟨"_portable_tree.py", "Coordinates", "vector", "Enumerate scalars in vector order before indexing",
    test [3,5] [5,3] (fun xs => xs[1]? == some 5)⟩,
  ⟨"_portable_tree.py", "Map", "body", "Evaluate the mapping body at a single bound element",
    test "x" "y" (fun name => [("x",7)].lookup name == some 7)⟩,
  ⟨"_portable_tree.py", "ZipWith", "right", "Require a matching length for the right sequence",
    test [2,3] [2] (fun xs => xs.length == 2)⟩,
  ⟨"_portable_tree.py", "Reduce", "op", "Decide whether the empty sequence has an identity",
    test "sum" "mean" (["sum","product","count"].contains ·)⟩,
  ⟨"_portable_scalar_inputs.py", "Binding", "sources", "Match the supplied assignments against distinct names in first-use order",
    test ["x","y"] ["y","x"] (· == ["x","x","y"].eraseDups)⟩,
  ⟨"_portable_scalar_inputs.py", "ExpressionPlan", "checker", "Accept only the checker pinned by the run",
    test "a" "b" (· == "a")⟩,
  ⟨"_portable_sharing.py", "Scope", "execution", "Prevent sharing across distinct worker executions",
    test "w1" "w2" (· == "w1")⟩,
  ⟨"_portable_sharing.py", "Request", "batches", "Require exactly one failure boundary for each call",
    test ["a","a"] ["a"] (fun xs => xs.length == 2)⟩,
  ⟨"_portable_sharing.py", "Source", "origin", "Reject a different authenticated selection even for identical rows",
    test ("p",1) ("p",2) (· == ("p",1))⟩,
  ⟨"_portable_sharing.py", "Op", "positions", "Align original positions and members without truncation",
    test [2,0] [2] (fun xs => xs.length == 2)⟩,
  ⟨"_portable_sharing.py", "Address", "call", "Route equal results to the original call occurrence",
    test 0 1 (fun i => ["a","b"][i]? == some "a")⟩,
  ⟨"_portable_sharing.py", "Use", "path", "Emit roots only at empty paths",
    test ([] : List Nat) [0] (fun p => !(roots [((0,p),1)]).isEmpty)⟩,
  ⟨"_portable_sharing.py", "Node", "children", "Keep operand order in a shared subtraction",
    test [1,2] [2,1] (fun xs => xs.head? == some 1)⟩,
  ⟨"_portable_sharing.py", "Graph", "links", "Reject links outside a two-node graph",
    test [0,1] [0,2] (fun xs => xs.all (· < 2))⟩
]

set_option maxHeartbeats 5000000 in
theorem unique : (boundaries.map Runtime.key).Nodup := by decide +kernel

def inScope (path : String) : Bool :=
  ["_portable_tree.py", "_portable_scalar_inputs.py", "_portable_sharing.py"].contains path

def scope (lib : List Mapping.Module) : List (String × Declaration) :=
  lib.flatMap fun m => if inScope m.path then m.declarations.map (m.path, ·) else []

def accepts (lib : List Mapping.Module) (sources : List Passive.Layout) : Bool :=
  let audited := sources.filter fun src => inScope src.1.1
  let ds := scope lib
  audited.length == 28 && ds.length == boundaries.length &&
    audited.all (fun a => (boundaries.map Runtime.key).contains (Passive.owner a.1)) &&
    boundaries.all (fun b => ds.any (fun d => Runtime.matchesDecl b d.1 d.2)) &&
    ds.all (fun d => boundaries.any (fun b => Runtime.matchesDecl b d.1 d.2))

theorem coverage (lib : List Mapping.Module) (sources : List Passive.Layout)
    (ok : accepts lib sources = true) (d : String × Declaration) (hd : d ∈ scope lib) :
    ∃ b ∈ boundaries, Runtime.matchesDecl b d.1 d.2 = true ∧
      ¬ ∃ read : Unit → Bool, ∀ x, read () = b.contrast.observe x := by
  unfold accepts at ok
  have all := (Bool.and_eq_true _ _).mp ok |>.2
  obtain ⟨b, hb, seen⟩ := List.any_eq_true.mp (List.all_eq_true.mp all d hd)
  exact ⟨b, hb, seen, Runtime.cannot_erase b.contrast ()⟩

def witnesses : List (Array Json) := boundaries.map fun b =>
  let c := b.contrast
  #[toJson b.path, toJson b.record, toJson b.slot, toJson b.consumer,
    toJson (c.display c.first), toJson (c.display c.second),
    toJson (c.observe c.first), toJson (c.observe c.second)]

end Ontology.Expressions
