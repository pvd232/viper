import Ontology.Wire
import Methods.CheckResult
import Lean

/-! Field dependencies inside a verified run attempt. The assignment fixture uses
a host-authenticated topological order and frozen consumer argument bindings. -/
namespace Methods.CheckDependency
open Ontology.Wire

/-- Both references identify exact occurrences, including the ordered rows.
A missing output represents a call without a verified assignment result. -/
structure Call where
  rows : ArtifactRef
  output : Option (ArtifactRef × List Nat)
  input : Option ArtifactRef
  deriving DecidableEq

def assignments (ref : ArtifactRef) : ArtifactRef :=
  { ref with selector := ref.selector ++ [.name "assignments"] }

/-- Resolve both calls before matching their declared argument and result.
This fixture requires the same ordered point matrix for both operations. -/
def accepts (log : List Call) (producer consumer : Nat)
    (expected input : ArtifactRef) (labels : List Nat) : Bool :=
  match log[producer]?, log[consumer]? with
  | some p, some c =>
    decide (producer < consumer ∧ p.rows = c.rows ∧
      p.output = some (expected, labels) ∧
      c.input = some input ∧ input = assignments expected)
  | _, _ => false

theorem accepts_iff (log : List Call) (p c : Nat) (expected input : ArtifactRef)
    (labels : List Nat) :
    accepts log p c expected input labels = true ↔
      ∃ left right, log[p]? = some left ∧ log[c]? = some right ∧
        p < c ∧ left.rows = right.rows ∧ left.output = some (expected, labels) ∧
        right.input = some input ∧ input = assignments expected := by
  cases hp : log[p]? <;> cases hc : log[c]? <;> simp [accepts, hp, hc]

private def first : ArtifactRef := ⟨7, [.position 0]⟩
private def second : ArtifactRef := ⟨7, [.position 1]⟩
private def points : ArtifactRef := ⟨8, []⟩
private def calls : List Call :=
  [⟨points, some (first, [0, 1, 1]), none⟩,
   ⟨points, some (second, [0, 1, 1]), some (assignments second)⟩,
   ⟨points, none, some (assignments first)⟩,
   ⟨⟨9, []⟩, none, some (assignments first)⟩,
   ⟨points, none, some (assignments second)⟩]

example : accepts calls 0 2 first (assignments first) [0, 1, 1] = true := by decide
-- A consumer of the first result cannot use the second, even for equal values.
example : accepts calls 1 2 second (assignments second) [0, 1, 1] = false := by decide
example : accepts calls 1 2 first (assignments first) [0, 1, 1] = false := by decide
example : accepts calls 0 2 first ⟨7, [.position 0, .name "centers"]⟩ [0, 1, 1] = false := by decide
example : accepts calls 0 2 first (assignments first) [1, 0, 1] = false := by decide
example : accepts calls 0 3 first (assignments first) [0, 1, 1] = false := by decide
example : accepts calls 2 4 second (assignments second) [0, 1, 1] = false := by decide
example : accepts calls 1 1 second (assignments second) [0, 1, 1] = false := by decide
example : accepts calls 1 0 second (assignments second) [0, 1, 1] = false := by decide
example : accepts calls 0 999 first (assignments first) [0, 1, 1] = false := by decide

/-! Typed arguments and transitive verification.

The host supplies a trusted index of calls in a successful sealed attempt, their pinned argument
policies and the replay function. A selected reference is decomposed into its
whole parent occurrence and one field name. The order is a proposed topological
ordering derived from those references, independent of epochs and user steps.
Within a stream, the authenticated row position also orders its occurrences.
Positions in different streams have no common time origin.
-/
open Methods.CheckResult (Field Outputs)

abbrev Scope := RunId × AttemptNumber × StageId

/-- The host derives these directed edges from earlier completed producers
of declared stage inputs in the frozen plan. Each consumer has its own scope. -/
abbrev Links := List (StageId × StageId)

def attemptOf (s : Scope) := (s.1, s.2.1)

def permits (links : Links) (parent child : Scope) : Bool :=
  decide (attemptOf parent = attemptOf child ∧
    (parent.2.2 = child.2.2 ∨ (parent.2.2, child.2.2) ∈ links))

theorem direct_input {links : Links} {parent child : Scope}
    (ok : permits links parent child = true) (different : parent.2.2 ≠ child.2.2) :
    attemptOf parent = attemptOf child ∧ (parent.2.2, child.2.2) ∈ links := by
  obtain ⟨same, edge⟩ := of_decide_eq_true ok
  exact ⟨same, edge.resolve_left different⟩

structure Source where
  parent : ArtifactRef
  field : String
  deriving DecidableEq

/-- The authenticated signature determines the admissible input kind.
Matrices feed fitting or scoring, natural iteration counts feed fitting,
labels with an ordered point reference feed silhouette, and vectors feed MSE. -/
inductive Input where
  | scalar (q : Rat)
  | matrix (values : List KMeans.Point)
  | iterations (n : Nat)
  | labels (rows : ArtifactRef) (values : List Nat)
  | vector (values : List Rat)

/-- The requirement pins the eligible plan and field. Sealing fixes which
eligible occurrence supplied this particular argument. -/
structure Argument where
  name : String
  required : Option (Ontology.Digest × String)
  sealedSource : Option Source
  suppliedName : String
  suppliedSource : Option Source
  value : Input

structure Node where
  scope : Scope
  metricId : String
  position : Nat
  plan : Ontology.Digest
  outputs : Outputs
  inputs : List Argument
  sameResult : List String
  /-- Source of the ordered input points for a registered Lloyd fit only. -/
  fitPoints : Option ArtifactRef := none

def groupedInputs (n : Node) : List Argument :=
  n.inputs.filter (fun a => n.sameResult.contains a.name)

/-- A group is empty or names at least two distinct required arguments in
signature order. All members select fields from one whole occurrence. -/
def groupBinds (n : Node) : Bool :=
  if n.sameResult = [] then true
  else
    decide (2 ≤ n.sameResult.length ∧ n.sameResult.Nodup ∧
            (groupedInputs n).map Argument.name = n.sameResult) &&
      match (groupedInputs n).head?.bind Argument.sealedSource with
      | none => false
      | some firstSource =>
        (groupedInputs n).all (fun a =>
          a.required.isSome && decide (a.sealedSource.map Source.parent = some firstSource.parent))

theorem same_result {n : Node} (nonempty : n.sameResult ≠ []) (ok : groupBinds n = true) :
    2 ≤ n.sameResult.length ∧ n.sameResult.Nodup ∧
    (groupedInputs n).map Argument.name = n.sameResult ∧
    ∃ parent, ∀ a ∈ n.inputs, a.name ∈ n.sameResult →
      a.required.isSome = true ∧ a.sealedSource.map Source.parent = some parent := by
  unfold groupBinds at ok
  rw [ite_eq_right nonempty] at ok
  obtain ⟨header, slots⟩ := Bool.and_eq_true_iff.mp ok
  obtain ⟨size, unique, ordered⟩ := of_decide_eq_true header
  refine ⟨size, unique, ordered, ?_⟩
  split at slots
  · contradiction
  · rename_i firstSource _
    refine ⟨firstSource.parent, ?_⟩
    intro a mem named
    have member : a ∈ groupedInputs n := by simp [groupedInputs, mem, named]
    have slot := List.all_eq_true.mp slots a member
    simpa using slot

abbrev Index := ArtifactRef → Option Node
abbrev Replay := ArtifactRef → Option Outputs

/-- Check the selected name, payload and receiving slot. Matrix and label
values already passed host shape checks and are replayed in their original order. -/
def matchesInput (p : Node) (key name : String) : Input → Bool
  | .scalar q =>
    decide ((Methods.CheckResult.select p.outputs key).bind Field.asRat = some q)
  | .matrix rows =>
    decide (p.fitPoints.isSome = true ∧ key = "centers" ∧
      (name = "points" ∨ name = "initial_centers") ∧
      Methods.CheckResult.select p.outputs key = some (.centers rows))
  | .iterations n =>
    decide (p.fitPoints.isSome = true ∧ key = "iterations" ∧ name = "max_iterations" ∧
      Methods.CheckResult.select p.outputs key = some (.natural n))
  | .labels points values =>
    decide (p.fitPoints = some points ∧ key = "assignments" ∧ name = "labels" ∧
      Methods.CheckResult.select p.outputs key = some (.labels values))
  | .vector values =>
    match Methods.CheckResult.select p.outputs key with
    | some (.labels labels) =>
      decide (p.fitPoints.isSome = true ∧ key = "assignments" ∧
        (name = "predictions" ∨ name = "targets") ∧
        values = labels.map (fun n : Nat => (n : Rat)))
    | _ => false

theorem scalar_iff (p : Node) (key name : String) (q : Rat) :
    matchesInput p key name (.scalar q) = true ↔
      ∃ v, Methods.CheckResult.select p.outputs key = some v ∧
        (v = .exact q ∨ ∃ n : Nat, v = .natural n ∧ ↑n = q) := by
  simp only [← Methods.CheckResult.asRat_iff]
  cases h : Methods.CheckResult.select p.outputs key <;> simp [matchesInput, h]

theorem labels_iff (p : Node) (key name : String) (points : ArtifactRef) (values : List Nat) :
    matchesInput p key name (.labels points values) = true ↔
      p.fitPoints = some points ∧ key = "assignments" ∧ name = "labels" ∧
        Methods.CheckResult.select p.outputs key = some (.labels values) := by
  simp [matchesInput]

theorem matrix_iff (p : Node) (key name : String) (rows : List KMeans.Point) :
    matchesInput p key name (.matrix rows) = true ↔
      p.fitPoints.isSome = true ∧ key = "centers" ∧
      (name = "points" ∨ name = "initial_centers") ∧
      Methods.CheckResult.select p.outputs key = some (.centers rows) := by
  simp [matchesInput]

theorem iterations_iff (p : Node) (key name : String) (n : Nat) :
    matchesInput p key name (.iterations n) = true ↔
      p.fitPoints.isSome = true ∧ key = "iterations" ∧ name = "max_iterations" ∧
        Methods.CheckResult.select p.outputs key = some (.natural n) := by
  simp [matchesInput]

theorem vector_iff (p : Node) (key name : String) (values : List Rat) :
    matchesInput p key name (.vector values) = true ↔
      ∃ labels, Methods.CheckResult.select p.outputs key = some (.labels labels) ∧
        p.fitPoints.isSome = true ∧ key = "assignments" ∧
        (name = "predictions" ∨ name = "targets") ∧
        values = labels.map (fun n : Nat => (n : Rat)) := by
  cases h : Methods.CheckResult.select p.outputs key with
  | none => simp [matchesInput, h]
  | some value => cases value <;> simp [matchesInput, h]

def resolves (links : Links) (scope : Scope) (a : Argument) (src : Source) (p : Node) : Bool :=
  decide (src.parent.selector = [] ∧ permits links p.scope scope = true ∧
          (a.required = none ∨ a.required = some (p.plan, src.field)) ∧
          matchesInput p src.field a.name a.value = true)

/-- Each slot is checked separately, including two slots from the same parent. -/
def binds (index : Index) (scope : Scope) (a : Argument) (links : Links := []) : Bool :=
  decide (a.name = a.suppliedName ∧ a.sealedSource = a.suppliedSource) &&
    match a.sealedSource with
    | none => a.required.isNone
    | some src =>
      match index src.parent with
      | none => false
      | some p => resolves links scope a src p

/-- Even a receiver that accepts literals must authenticate a cited field
whenever supplied. This covers registered arrays as well as scalars. -/
theorem selected_source {index : Index} {scope : Scope} {links : Links} {a : Argument} {src : Source}
    (selected : a.sealedSource = some src) (ok : binds index scope a links = true) :
    ∃ p, a.name = a.suppliedName ∧ a.suppliedSource = some src ∧
      index src.parent = some p ∧ src.parent.selector = [] ∧ permits links p.scope scope = true ∧
      (a.required = none ∨ a.required = some (p.plan, src.field)) ∧
      matchesInput p src.field a.name a.value = true := by
  unfold binds at ok
  obtain ⟨h, hres⟩ := Bool.and_eq_true_iff.mp ok
  obtain ⟨hn, hs⟩ := of_decide_eq_true h
  cases hp : index src.parent with
  | none => simp [selected, hp] at hres
  | some p =>
    refine ⟨p, hn, hs.symm.trans selected, rfl, ?_⟩
    simpa [selected, hp, resolves] using hres

theorem required_source {index : Index} {scope : Scope} {links : Links} {a : Argument}
    {plan : Ontology.Digest} {field : String}
    (policy : a.required = some (plan, field)) (ok : binds index scope a links = true) :
    ∃ src p, a.name = a.suppliedName ∧ a.sealedSource = some src ∧
      a.suppliedSource = some src ∧ index src.parent = some p ∧
      src.parent.selector = [] ∧ permits links p.scope scope = true ∧ plan = p.plan ∧ field = src.field ∧
      matchesInput p field a.name a.value = true := by
  unfold binds at ok
  obtain ⟨h, hres⟩ := Bool.and_eq_true_iff.mp ok
  obtain ⟨hn, hs⟩ := of_decide_eq_true h
  cases hsrc : a.sealedSource with
  | none => simp [hsrc, policy] at hres
  | some src =>
    cases hp : index src.parent with
    | none => simp [hsrc, hp] at hres
    | some p =>
      simp [hsrc, hp, resolves, policy] at hres
      obtain ⟨whole, stage, ⟨identity, name⟩, value⟩ := hres
      exact ⟨src, p, hn, rfl, hs.symm.trans hsrc, hp, whole, stage, identity, name, name.symm ▸ value⟩

def prior (order : List ArtifactRef) (child : ArtifactRef) (a : Argument) : Bool :=
  match a.sealedSource with
  | none => true
  | some src => decide (src.parent ∈ order ∧ order.idxOf src.parent < order.idxOf child)

/-- The authenticated stage index supplies the metric identifier and the
zero-based row position. Each stage starts its own streams. -/
def streamPrior (index : Index) (child : Node) (a : Argument) : Bool :=
  match a.sealedSource with
  | none => true
  | some src =>
    match index src.parent with
    | none => false
    | some parent => decide (parent.scope = child.scope ∧ parent.metricId = child.metricId → parent.position < child.position)

def checked (links : Links) (index : Index) (replay : Replay) (scope : Scope) (order : List ArtifactRef)
    (ref : ArtifactRef) : Bool :=
  match index ref with
  | none => false
  | some node =>
    decide (attemptOf node.scope = attemptOf scope ∧ replay ref = some node.outputs ∧ groupBinds node = true) &&
      node.inputs.all (fun a => binds index node.scope a links && prior order ref a && streamPrior index node a)

def verified (index : Index) (replay : Replay) (scope : Scope) (order : List ArtifactRef)
    (root : ArtifactRef) (links : Links := []) : Bool :=
  decide (root ∈ order ∧ order.Nodup ∧ (index root).map Node.scope = some scope) &&
    order.all (checked links index replay scope order)

/-- An edge is derived from the frozen consumer input, never from an optional
list of parents supplied by a caller. -/
inductive Reaches (index : Index) (root : ArtifactRef) : ArtifactRef → Prop
  | self : Reaches index root root
  | step {child node a src} : Reaches index root child → index child = some node →
      a ∈ node.inputs → a.sealedSource = some src → Reaches index root src.parent

theorem checked_iff (links : Links) (index : Index) (replay : Replay) (scope : Scope)
    (order : List ArtifactRef) (ref : ArtifactRef) :
    checked links index replay scope order ref = true ↔
    ∃ node, index ref = some node ∧ attemptOf node.scope = attemptOf scope ∧
      replay ref = some node.outputs ∧ groupBinds node = true ∧
      ∀ a ∈ node.inputs, binds index node.scope a links = true ∧ prior order ref a = true ∧
        streamPrior index node a = true := by
  cases h : index ref <;> simp [checked, h, and_assoc]

/-- Every reachable ancestor belongs to the verified attempt, agrees with
replay, and satisfies every argument policy. A cycle would require a strict
descent of positions back to the starting position. -/
theorem closure {index : Index} {replay : Replay} {scope : Scope} {links : Links}
    {order : List ArtifactRef} {root ref : ArtifactRef}
    (ok : verified index replay scope order root links = true) (path : Reaches index root ref) :
    ref ∈ order ∧ checked links index replay scope order ref = true := by
  obtain ⟨h, hall⟩ := Bool.and_eq_true_iff.mp ok
  have all := List.all_eq_true.mp hall
  induction path with
  | self =>
    have hr := (of_decide_eq_true h).1
    exact ⟨hr, all root hr⟩
  | @step child node a src _ hc ha hs ih =>
    obtain ⟨other, ho, _, _, _, inputs⟩ := (checked_iff ..).mp ih.2
    have eq := Option.some.inj (ho.symm.trans hc)
    subst other
    have edge := (inputs a ha).2.1
    simp [prior, hs] at edge
    exact ⟨edge.1, all src.parent edge.1⟩

/-- A dependency between two occurrences in the same stream must point
strictly backwards in that stream, even when the graph alone is acyclic. -/
theorem same_stream_prior {index : Index} {replay : Replay} {scope : Scope} {links : Links}
    {order : List ArtifactRef} {root child : ArtifactRef} {node parent : Node}
    {a : Argument} {src : Source}
    (ok : verified index replay scope order root links = true) (path : Reaches index root child)
    (hc : index child = some node) (ha : a ∈ node.inputs) (hs : a.sealedSource = some src)
    (hp : index src.parent = some parent)
    (sameStage : parent.scope = node.scope) (same : parent.metricId = node.metricId) :
    parent.position < node.position := by
  obtain ⟨other, ho, _, _, _, inputs⟩ := (checked_iff ..).mp (closure ok path).2
  have eq := Option.some.inj (ho.symm.trans hc)
  subst other
  simpa [streamPrior, hs, hp, sameStage, same] using (inputs a ha).2.2

/-- On every nonempty path from the verified claim, the final producer
has a strictly smaller order index. In particular it cannot be the claim. -/
theorem strict_descent {index : Index} {replay : Replay} {scope : Scope} {links : Links}
    {order : List ArtifactRef} {root child : ArtifactRef} {node : Node}
    {a : Argument} {src : Source}
    (ok : verified index replay scope order root links = true) (path : Reaches index root child)
    (hc : index child = some node) (ha : a ∈ node.inputs) (hs : a.sealedSource = some src) :
    order.idxOf src.parent < order.idxOf root := by
  have drop : ∀ {c n b s}, Reaches index root c → index c = some n →
      b ∈ n.inputs → b.sealedSource = some s → order.idxOf s.parent < order.idxOf c := by
    intro c n b s reach nodeEq mem slot
    obtain ⟨other, ho, _, _, _, inputs⟩ := (checked_iff ..).mp (closure ok reach).2
    have eq := Option.some.inj (ho.symm.trans nodeEq)
    subst other
    have edge := (inputs b mem).2.1
    simp [prior, slot] at edge
    exact edge.2
  apply Nat.lt_of_lt_of_le (drop path hc ha hs)
  clear hc ha hs
  induction path with
  | self => exact Nat.le_refl _
  | step earlier found member source ih =>
    exact Nat.le_trans (Nat.le_of_lt (drop earlier found member source)) ih

/-- Model the publication loop over a completed topological order. One entry
records one request to the numerical replay oracle. This trace excludes plan
compilation, storage accesses, and work internal to the oracle. -/
def replayTrace (replay : Replay) (order : List ArtifactRef) :
    List (ArtifactRef × Option Outputs) :=
  order.map fun ref => (ref, replay ref)

/-- Every reachable occurrence has exactly one replay event with its original
outputs, regardless of the number of paths or fields by which it is cited.
The host must implement the single pass modeled by `replayTrace`. -/
theorem replay_once {index : Index} {replay : Replay} {scope : Scope} {links : Links}
    {order : List ArtifactRef} {root ref : ArtifactRef}
    (ok : verified index replay scope order root links = true) (path : Reaches index root ref) :
    ∃ node, index ref = some node ∧
      (replayTrace replay order).filter (fun event => event.1 == ref) =
        [(ref, some node.outputs)] := by
  obtain ⟨mem, valid⟩ := closure ok path
  obtain ⟨node, found, _, reproduced, _, _⟩ := (checked_iff ..).mp valid
  have unique := (of_decide_eq_true (Bool.and_eq_true_iff.mp ok).1).2.1
  refine ⟨node, found, ?_⟩
  rw [replayTrace, List.filter_map]
  simp only [Function.comp_def, List.filter_beq, unique.count_of_mem mem]
  simp [reproduced]

/-- A host that discovers nodes only by traversing sealed arguments from the
root also excludes every unrelated occurrence. Acceptance alone allows extra
valid nodes, so the discovery premise is explicit. -/
theorem replay_scope {index : Index} {replay : Replay} {scope : Scope} {links : Links}
    {order : List ArtifactRef} {root ref : ArtifactRef}
    (ok : verified index replay scope order root links = true)
    (discovered : ∀ r ∈ order, Reaches index root r) :
    (∃ output, (ref, output) ∈ replayTrace replay order) ↔ Reaches index root ref := by
  constructor
  · rintro ⟨output, event⟩
    obtain ⟨r, member, eq⟩ := List.mem_map.mp event
    have id : r = ref := congrArg Prod.fst eq
    exact id ▸ discovered r member
  · intro path
    exact ⟨replay ref, List.mem_map.mpr ⟨ref, (closure ok path).1, rfl⟩⟩

/-! The full attempt provides a separate consistency witness. The host supplies
all authenticated occurrences of the attempt. Each stream has a unique row at
each position starting at zero. An adjacent row constrains the possible
interleavings, but supplies no scientific input to the later row. -/
private def positionOf (index : Index) (ref : ArtifactRef) : Option (Scope × String × Nat) :=
  (index ref).map fun n => (n.scope, n.metricId, n.position)

private def streamOrder (index : Index) (order : List ArtifactRef)
    (child : ArtifactRef) (node : Node) : Bool :=
  let previous := fun r => positionOf index r = some (node.scope, node.metricId, node.position - 1)
  if node.position = 0 then true
  else order.any (fun r => decide (previous r)) &&
    order.all (fun r => decide (previous r → order.idxOf r < order.idxOf child))

/-- Check a proposed interleaving of the complete attempt. The host computes one
using a topological sort. This certificate checks the witness independently of
that algorithm, without adding any stream links to `Reaches` or `replayTrace`. -/
def stageSchedule (index : Index) (scope : Scope) (rows order : List ArtifactRef) : Bool :=
  decide (order.Perm rows ∧ order.Nodup ∧ (order.map (positionOf index)).Nodup) &&
    order.all fun child =>
      match index child with
      | none => false
      | some node => decide (attemptOf node.scope = attemptOf scope) && node.inputs.all (prior order child) &&
          streamOrder index order child node

/-- A nonempty path may alternate between frozen citations and consecutive
positions of a single stream. The row list is the complete sealed attempt. -/
inductive StagePath (index : Index) (rows : List ArtifactRef) : ArtifactRef → ArtifactRef → Prop
  | citation {child node a src} : child ∈ rows → index child = some node →
      a ∈ node.inputs → a.sealedSource = some src → StagePath index rows src.parent child
  | next {parent child p c} : parent ∈ rows → child ∈ rows →
      index parent = some p → index child = some c → p.scope = c.scope → p.metricId = c.metricId →
      p.position + 1 = c.position → StagePath index rows parent child
  | trans {a b c} : StagePath index rows a b → StagePath index rows b c → StagePath index rows a c

/-- Every mixed path strictly increases in any accepted interleaving. The
witness establishes logical feasibility, without reconstructing wall time. -/
theorem stage_schedule {index : Index} {scope : Scope} {rows order : List ArtifactRef}
    {parent child : ArtifactRef} (ok : stageSchedule index scope rows order = true)
    (path : StagePath index rows parent child) :
    order.idxOf parent < order.idxOf child := by
  obtain ⟨header, all⟩ := Bool.and_eq_true_iff.mp ok
  have perm := (of_decide_eq_true header).1
  have valid : ∀ {r node}, r ∈ rows → index r = some node →
      node.inputs.all (prior order r) = true ∧ streamOrder index order r node = true := by
    intro r node mem found
    have row := List.all_eq_true.mp all r (perm.mem_iff.mpr mem)
    simp only [found, Bool.and_eq_true_iff] at row
    exact ⟨row.1.2, row.2⟩
  induction path with
  | citation mem found slot selected =>
    have edge := List.all_eq_true.mp (valid mem found).1 _ slot
    simp [prior, selected] at edge
    exact edge.2
  | @next p c pn cn pm cm hp hc sameStage same adjacent =>
    have stream := (valid cm hc).2
    have pos : cn.position ≠ 0 := by omega
    unfold streamOrder at stream
    simp only [ite_eq_right pos] at stream
    have before := List.all_eq_true.mp (Bool.and_eq_true_iff.mp stream).2 p (perm.mem_iff.mpr pm)
    apply of_decide_eq_true before
    simp [positionOf, hp, sameStage, same, ← adjacent]
  | trans _ _ firstEdge secondEdge => exact Nat.lt_trans firstEdge secondEdge

theorem reject_stage_cycle {index : Index} {scope : Scope} {rows order : List ArtifactRef}
    {ref : ArtifactRef} (cycle : StagePath index rows ref ref) :
    stageSchedule index scope rows order = false := by
  apply Bool.eq_false_iff.mpr
  intro ok
  exact (Nat.lt_irrefl _) (stage_schedule ok cycle)

private def qc : Scope := ("run", ⟨1, by decide⟩, "select_cells")
private def selection : ArtifactRef := ⟨10, []⟩
private def ratio : ArtifactRef := ⟨11, []⟩
private def alternative : ArtifactRef := ⟨12, []⟩
private def rates : Outputs := [("retention", .exact (2/3)), ("exclusion", .exact (1/3))]
private def quotient : Outputs := [("value", .exact 2)]

private def arg (parent : ArtifactRef) (plan : Ontology.Digest) (key : String) (q : Rat) :
    Argument := ⟨key, some (plan, key), some ⟨parent, key⟩, key, some ⟨parent, key⟩, .scalar q⟩
private def keep := arg selection 1 "retention" (2/3)
private def drop := arg selection 1 "exclusion" (1/3)
private def base : Node := ⟨qc, "rates", 0, 1, rates, [], [], none⟩
private def derived : Node := ⟨qc, "ratio", 0, 2, quotient, [keep, drop], ["retention", "exclusion"], none⟩

-- An alternative occurrence has the same plan and output, but a different identity.
private def graph (parent : Node := base) (consumer : Node := derived) : Index := fun r =>
  if r = selection then some parent else if r = alternative then some base
  else if r = ratio then some consumer else none

private def replay : Replay := fun r =>
  if r = ratio then some quotient else if r = selection ∨ r = alternative then some rates
  else none

private def report : Scope := ("run", ⟨1, by decide⟩, "report")
private def cross (links : Links) (origin : Scope := qc) : Bool :=
  verified (graph {base with scope := origin} {derived with scope := report})
    replay report [selection, ratio] ratio links

example : cross [("select_cells", "report")] = true := by decide +kernel
example : cross [] = false := by decide +kernel
example : cross [("report", "select_cells")] = false := by decide +kernel
example : cross [("select_cells", "report")] ("run", ⟨2, by decide⟩, "select_cells") = false :=
  by decide +kernel
example : cross [("select_cells", "report")] ("other", ⟨1, by decide⟩, "select_cells") = false :=
  by decide +kernel

example : verified (graph base) replay qc [selection, ratio] ratio = true := by decide +kernel
example : verified (graph base) replay qc [ratio] ratio = false := by decide +kernel
example : verified (graph base) replay qc [ratio, selection] ratio = false := by decide +kernel
example : verified (graph base) replay qc [selection, selection, ratio] ratio = false := by decide +kernel
example : verified (graph base) (fun _ => none) qc [selection, ratio] ratio = false := by decide +kernel
example : binds (graph base) qc {keep with sealedSource := none, suppliedSource := none}
    = false := by decide +kernel
example : binds (graph base) qc
    {keep with required := none, sealedSource := none, suppliedSource := none} = true :=
  by decide +kernel
example : binds (graph base) qc {keep with suppliedSource := some ⟨alternative, "retention"⟩}
    = false := by decide +kernel
example : binds (graph base) qc {keep with suppliedName := "exclusion"} = false := by decide +kernel
example : binds (graph base) qc {keep with required := some (1, "exclusion")}
    = false := by decide +kernel
example : binds (graph base) qc {keep with required := some (2, "retention")}
    = false := by decide +kernel
example : binds (fun _ => none) qc keep = false := by decide +kernel
example : binds (graph base) ("run", ⟨2, by decide⟩, "select_cells") keep
    = false := by decide +kernel
example : binds (graph base) qc {drop with value := .scalar (6004799503160661/18014398509481984)}
    = false := by decide +kernel
example : binds (graph { base with outputs := [("exclusion", .bounded 0 (1/4) (1/2))] })
    qc drop = false := by decide +kernel

-- Equal rates from individually valid calls cannot satisfy a grouped requirement.
private def mixed := { derived with inputs := [keep, arg alternative 1 "exclusion" (1/3)] }
example : verified (graph base mixed) replay qc [selection, alternative, ratio] ratio = false :=
  by decide +kernel
example : verified (graph base {mixed with sameResult := []}) replay qc
    [selection, alternative, ratio] ratio = true := by decide +kernel
example : groupBinds {derived with sameResult := ["retention"]} = false := by decide +kernel
example : groupBinds {derived with sameResult := ["retention", "retention"]} = false :=
  by decide +kernel
example : groupBinds {derived with sameResult := ["exclusion", "retention"]} = false :=
  by decide +kernel
example : groupBinds {derived with inputs := [keep, {drop with required := none}]} = false :=
  by decide +kernel

-- Keep the topological order fixed, varying only the sealed stream coordinates.
private def streamCase (metricId : String) (producer consumer : Nat) : Bool :=
  let parent : Node := ⟨qc, metricId, producer, 2, quotient, [], [], none⟩
  let child : Node := ⟨qc, "ratio", consumer, 2, quotient,
    [arg selection 2 "value" 2], [], none⟩
  verified (graph parent child) (fun _ => some quotient) qc [selection, ratio] ratio

example : streamCase "ratio" 0 1 = true := by decide +kernel
example : streamCase "ratio" 1 0 = false := by decide +kernel
example : streamCase "ratio" 0 0 = false := by decide +kernel
example : streamCase "other" 1 0 = true := by decide +kernel

private def a0 : ArtifactRef := ⟨20, []⟩
private def a1 : ArtifactRef := ⟨21, []⟩
private def b0 : ArtifactRef := ⟨22, []⟩
private def b1 : ArtifactRef := ⟨23, []⟩

private def interleaved (crossed : Bool) : Index := fun ref =>
  if ref = a0 then some ⟨qc, "A", 0, 1, quotient,
    if crossed then [arg b1 2 "value" 2] else [], [], none⟩
  else if ref = a1 then some ⟨qc, "A", 1, 1, quotient,
    if crossed then [] else [arg b1 2 "value" 2], [], none⟩
  else if ref = b0 then some ⟨qc, "B", 0, 2, quotient,
    [arg (if crossed then a1 else a0) 1 "value" 2], [], none⟩
  else if ref = b1 then some ⟨qc, "B", 1, 2, quotient, [], [], none⟩
  else none

private def interleaving (crossed : Bool) : Bool :=
  stageSchedule (interleaved crossed) qc [a0, a1, b0, b1] [a0, b0, b1, a1]

example : interleaving false = true := by decide +kernel
example : interleaving true = false := by decide +kernel

-- The crossed fixture fails in every possible order, even though each of its
-- two citations in isolation points to a different stream.
theorem interleaved_cycle (order : List ArtifactRef) :
    stageSchedule (interleaved true) qc [a0, a1, b0, b1] order = false := by
  apply reject_stage_cycle (ref := a0)
  apply StagePath.trans (b := a1)
  · exact .next (by decide) (by decide) rfl rfl rfl rfl rfl
  apply StagePath.trans (b := b0)
  · exact .citation (a := arg a1 1 "value" 2) (src := ⟨a1, "value"⟩)
      (by decide) rfl (by simp) rfl
  apply StagePath.trans (b := b1)
  · exact .next (by decide) (by decide) rfl rfl rfl rfl rfl
  exact .citation (a := arg b1 2 "value" 2) (src := ⟨b1, "value"⟩)
    (by decide) rfl (by simp) rfl

-- Both local values match, but each result depends on the other.
private def cycle := graph {base with inputs := [arg ratio 2 "value" 2]}
example : verified cycle replay qc [selection, ratio] ratio = false := by decide +kernel
example : verified cycle replay qc [ratio, selection] ratio = false := by decide +kernel

-- A shared ancestor occurs once, with both outgoing edges verified.
private def join : ArtifactRef := ⟨13, []⟩
private def diamond : Index := fun r =>
  if r = join then some ⟨qc, "join", 0, 3, quotient, [arg ratio 2 "value" 2,
      {arg alternative 2 "value" 2 with name := "right", suppliedName := "right"}], [], none⟩
  else if r = alternative then some {derived with position := 1} else graph base derived r
example : verified diamond (fun r => if r = selection then some rates else some quotient)
    qc [selection, ratio, alternative, join] join = true := by decide +kernel

-- Registered labels and an exact scalar in the same transitive closure.
private def fit : Node := ⟨qc, "fit", 0, 4, [("assignments", .labels [0, 1, 1]),
  ("centers", .centers [[0], [3]]), ("iterations", .natural 2)], [], [], some points⟩
private def labels : Argument := ⟨"labels", none, some ⟨selection, "assignments"⟩,
    "labels", some ⟨selection, "assignments"⟩, .labels points [0, 1, 1]⟩
private def score : Node := ⟨qc, "score", 0, 5, [("value", .exact (1/3))], [labels], [], none⟩
private def dependent : Node := ⟨qc, "dependent", 0, 6, quotient, [arg ratio 5 "value" (1/3)], [], none⟩
private def chain (a : Argument) : Index := fun ref =>
  if ref = selection then some fit else if ref = ratio then some {score with inputs := [a]}
  else if ref = join then some dependent else none
private def chainReplay : Replay := fun ref =>
  if ref = selection then some fit.outputs else if ref = ratio then some score.outputs
  else if ref = join then some quotient else none

example : verified (chain labels) chainReplay qc [selection, ratio, join] join = true :=
  by decide +kernel
example : verified (chain {labels with value := .labels alternative [0, 1, 1]})
    chainReplay qc [selection, ratio, join] join = false := by decide +kernel
example : verified (chain {labels with value := .labels points [1, 0, 0]})
    chainReplay qc [selection, ratio, join] join = false := by decide +kernel
example : matchesInput fit "centers" "initial_centers" (.matrix [[0], [3]]) = true := by decide +kernel
example : matchesInput fit "centers" "points" (.matrix [[3], [0]]) = false := by decide +kernel
example : matchesInput fit "iterations" "max_iterations" (.iterations 2) = true := by decide +kernel
example : matchesInput fit "iterations" "labels" (.iterations 2) = false := by decide +kernel
example : matchesInput fit "assignments" "targets" (.vector [0, 1, 1]) = true := by decide +kernel
example : matchesInput fit "assignments" "predictions" (.vector [0, 1]) = false := by decide +kernel

/-- The focused module checks and the release audit cover the same claims. -/
def fieldClaims : Array Lean.Name := #[
  ``Methods.CheckResult.asRat_iff,
  ``Methods.CheckResult.select_iff,
  ``Methods.CheckResult.unique_selection,
  ``Methods.CheckResult.exclude_verdict,
  ``Methods.CheckResult.exclude_links,
  ``Methods.CheckResult.accepts_iff,
  ``Methods.CheckResult.unique_result,
  ``Methods.CheckDependency.accepts_iff,
  ``Methods.CheckDependency.same_result,
  ``Methods.CheckDependency.scalar_iff,
  ``Methods.CheckDependency.labels_iff,
  ``Methods.CheckDependency.matrix_iff,
  ``Methods.CheckDependency.iterations_iff,
  ``Methods.CheckDependency.vector_iff,
  ``Methods.CheckDependency.direct_input,
  ``Methods.CheckDependency.selected_source,
  ``Methods.CheckDependency.required_source,
  ``Methods.CheckDependency.checked_iff,
  ``Methods.CheckDependency.closure,
  ``Methods.CheckDependency.strict_descent,
  ``Methods.CheckDependency.same_stream_prior,
  ``Methods.CheckDependency.replay_once,
  ``Methods.CheckDependency.stage_schedule,
  ``Methods.CheckDependency.reject_stage_cycle,
  ``Methods.CheckDependency.interleaved_cycle,
  ``Methods.CheckDependency.replay_scope
]

open Lean in
run_cmd do
  let allowed := #[``propext, ``Classical.choice, ``Quot.sound]
  for claim in fieldClaims do
    let .thmInfo _ ← getConstInfo claim
      | throwError "{claim} must be a theorem"
    for dep in ← collectAxioms claim do
      unless allowed.contains dep do
        throwError "{claim} depends on forbidden axiom {dep}"
  logInfo m!"Field provenance axiom audit passed for {fieldClaims.size} theorems"

-- Compare these decisions with the Python argument and graph validators in FP-T17.
private def fieldCases : List (String × Bool) :=
  let checks := [
    ("cross_direct", cross [("select_cells", "report")]),
    ("cross_undeclared", cross []),
    ("cross_reverse", cross [("report", "select_cells")]),
    ("cross_attempt", cross [("select_cells", "report")] ("run", ⟨2, by decide⟩, "select_cells")),
    ("third", binds (graph base) qc drop),
    ("rounded", binds (graph base) qc
      {drop with value := .scalar (6004799503160661/18014398509481984)}),
    ("required_literal", binds (graph base) qc
      {keep with sealedSource := none, suppliedSource := none}),
    ("wrong_selector", binds (graph base) qc {keep with required := some (1, "exclusion")}),
    ("wrong_plan", binds (graph base) qc {keep with required := some (2, "retention")}),
    ("wrong_attempt", binds (graph base) ("run", ⟨2, by decide⟩, "select_cells") keep),
    ("mixed", groupBinds mixed),
    ("shared", groupBinds derived),
    ("wrong_group_order", groupBinds {derived with sameResult := ["exclusion", "retention"]}),
    ("same_stream_prior", streamCase "ratio" 0 1),
    ("same_stream_forward", streamCase "ratio" 1 0),
    ("same_stream_equal", streamCase "ratio" 0 0),
    ("parallel_streams", streamCase "other" 1 0),
    ("interleaved_valid", interleaving false),
    ("interleaved_cycle", interleaving true),
    ("order", verified (graph base) replay qc [selection, ratio] ratio),
    ("missing", verified (graph base) replay qc [ratio] ratio),
    ("cycle", verified cycle replay qc [selection, ratio] ratio)]
  let slots : List (String × String × Input) := [
    ("kmeans", "points", .matrix [[0], [3]]),
    ("kmeans", "initial_centers", .matrix [[0], [3]]),
    ("kmeans", "max_iterations", .iterations 2),
    ("silhouette_score", "points", .matrix [[0], [3]]),
    ("silhouette_score", "labels", .labels points [0, 1, 1]),
    ("mean_squared_error", "predictions", .vector [0, 1, 1]),
    ("mean_squared_error", "targets", .vector [0, 1, 1])]
  checks ++ slots.flatMap fun (methodName, name, input) =>
    ["assignments", "centers", "iterations", "converged", "inertia"].map fun key =>
      (methodName ++ "." ++ name ++ "." ++ key, matchesInput fit key name input)

#eval IO.println ("VIPER_FIELD_CASES " ++ (Lean.toJson fieldCases).compress)

end Methods.CheckDependency
