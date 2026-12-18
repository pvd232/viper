import Ontology.Expressions
import Portable.Certification.Bilinear
import Portable.Certification.Cost
import Portable.Certification.Prepared
import Portable.Certification.Replay
import Portable.Certification.Scheduling

/-!
The authorized formula fixes source slots. The graph fixes each legal
rewrite and caller identity. Only choices relative to those objects need
to cross execution boundaries. The underlying file checks and process
isolation are runtime obligations.
-/
namespace Ontology.Computation
open Mapping Lean
open _root_.Ontology.Runtime (Boundary test)
open Portable.Certification

/-- The requirements come from first use of each role in the authorized
formula. A key alone cannot change the declared row of a collection. -/
abbrev Requirement := String × Option Nat

def bindKeys (required : List Requirement) (keys : List Nat) :=
  if required.length = keys.length then some (required.zip keys) else none

theorem bindings_iff (required : List Requirement) (keys : List Nat)
    (rows : List (Requirement × Nat)) :
    bindKeys required keys = some rows ↔
      rows.map Prod.fst = required ∧ rows.map Prod.snd = keys := by
  constructor
  · unfold bindKeys
    split
    · rename_i h
      rintro ⟨⟩
      constructor
      · simp [List.map_fst_zip, ← h]
      · simp [List.map_snd_zip, h]
    · simp
  · rintro ⟨rfl, rfl⟩
    simp [bindKeys]
    induction rows with
    | nil => rfl
    | cons row rest ih => simp [ih]

theorem key_substitution (slots : List Requirement) (a b : List Nat)
    (rows : List (Requirement × Nat)) (ok : bindKeys slots a = some rows)
    (changed : a ≠ b) : bindKeys slots b ≠ some rows := by
  intro bad
  exact changed (((bindings_iff _ _ _).mp ok).2.symm.trans ((bindings_iff _ _ _).mp bad).2)

/-- Each ordered product has a left and a right source. A rewrite address
selects those products from the checked graph. A caller never supplies
a replacement weight or the order in which to visit sources. -/
abbrev Terms := List (Nat × Nat × Rat)

def visits (ts : Terms) : List Nat := ts.flatMap fun t => [t.1, t.2.1]

theorem ordered_visits (a b : Terms) : visits (a ++ b) = visits a ++ visits b := by
  simp [visits]

theorem visit_count (ts : Terms) : (visits ts).length = 2 * ts.length := by
  induction ts with
  | nil => rfl
  | cons t ts ih =>
    change ([t.1,t.2.1] ++ visits ts).length = _
    simp [ih, Nat.mul_add]

def lowerAt (legal : Nat → Option Terms) (ids : List Nat) :=
  if ids.Nodup then ids.mapM legal else none

theorem duplicate_rejected (legal : Nat → Option Terms) (ids : List Nat)
    (bad : ¬ids.Nodup) : lowerAt legal ids = none := by simp [lowerAt, bad]

theorem proposals_unique (legal : Nat → Option Terms) (ids : List Nat)
    (a b : List Terms) (ha : lowerAt legal ids = some a)
    (hb : lowerAt legal ids = some b) : a = b :=
  Option.some.inj (ha.symm.trans hb)

/-- A program stores the reachable rewrites beside its instructions and roots.
Packing the previous pair cannot affect selection or the order of tied prices. -/
theorem fuse_program {I R : Type} (x : List Nat × I × R) :
    let program := (x.2.1, x.2.2, x.1)
    (program.2.2, program.1, program.2.1) = x := by rfl

theorem prices_preserve {P : Type} (price : P → Nat) (valid : P → Prop)
    (first : P) (rest : List P) (ok : ∀ p ∈ first :: rest, valid p) :
    valid (Planning.cheapest price first rest) :=
  Planning.selection_preserves price valid first rest ok

/-- Model sequential child evaluation. The guard returns the final child
only after every dependency succeeds, including repeated occurrences. -/
def guardResult {ε α : Type} : List (Except ε α) → Except ε α → Except ε α
  | [], out => out
  | .error e :: _, _ => .error e
  | .ok _ :: xs, out => guardResult xs out

theorem guard_prefix {ε α : Type} (xs : List α) (rest : List (Except ε α))
    (e : ε) (out : Except ε α) :
    guardResult (xs.map Except.ok ++ .error e :: rest) out = .error e := by
  induction xs <;> simp_all [guardResult]

theorem guard_value {ε α : Type} (xs : List α) (out : Except ε α) :
    guardResult (xs.map Except.ok) out = out := by
  induction xs <;> simp_all [guardResult]

/-- The actual scaled-dot law includes the error payload, even at scale zero. -/
theorem guarded_dot {ε : Type} {n : Nat} (k : Rat)
    (a b c d : Except ε (Portable.Exact.Coords n)) :
    Planning.expanded k a b c d = Planning.factored k a b c d :=
  Planning.scaled_correct k a b c d

open Portable.Certification.Batch

abbrev Placement := List (List (Option Nat))

def positions (ts : Tiles) : Placement :=
  ts.map (List.map (Option.map Ticket.pos))

def restore (atCall : Nat → Ticket) (p : Placement) : Tiles :=
  p.map (List.map (Option.map atCall))

/-- Reconstruct all live slots, including arbitrary ordinal order, batch
membership and padding. Only the trusted table supplies these values. -/
theorem tile_roundtrip (xs : List Ticket) (ts : Tiles) (atCall : Nat → Ticket)
    (lookup : ∀ x ∈ xs, atCall x.pos = x) (valid : Covers xs ts) :
    restore atCall (positions ts) = ts := by
  unfold restore positions
  rw [List.map_map, List.map_congr_left (g := id)]
  · simp
  intro tile ht
  simp only [Function.comp_apply, List.map_map]
  rw [List.map_congr_left (g := id)]
  · simp
  intro slot hs
  cases slot with
  | none => rfl
  | some x =>
    have hx : x ∈ live ts := List.mem_flatMap.mpr ⟨tile, ht,
      List.mem_filterMap.mpr ⟨some x, hs, rfl⟩⟩
    simp [lookup x (valid.2.2.2.2.mem_iff.mp hx)]

theorem placement_preserves (r : Inputs) (xs : List Ticket) (ts : Tiles)
    (atCall : Nat → Ticket) (lookup : ∀ x ∈ xs, atCall x.pos = x)
    (valid : Covers xs ts) :
    scatter r xs (restore atCall (positions ts)) =
      some (xs.map fun x => (x, some (outcome r xs x))) := by
  rw [tile_roundtrip xs ts atCall lookup valid]
  exact (schedule_preserves_batch _ _ _ _).mpr ⟨valid, rfl⟩

theorem invalid_placement (r : Inputs) (xs : List Ticket) (p : Placement)
    (atCall : Nat → Ticket) (bad : ¬ Covers xs (restore atCall p)) :
    scatter r xs (restore atCall p) = none := invalid_schedule _ _ _ bad

/-- Read original key and column pairs once for each use, in trace order.
Two nodes with equal values but different labels still give different rows. -/
def inputUses (rows : List Sharing.Record) : List (String × String × Int × Nat) :=
  rows.flatMap fun (address, _, role, key) =>
    match role, key.op with
    | some r, .input _ origin | some r, .mean _ _ origin =>
        origin.group.map fun m => (address.name, r, m.label, m.column)
    | _, _ => []

theorem worker_inputs (roles : Sharing.P.Env) (fs : Sharing.Fields)
    (purpose execution : String) (worker : Sharing.WorkerGraph)
    (checked : Sharing.checkWorker roles fs purpose execution worker = true) :
    worker.purpose = purpose ∧ worker.execution = execution ∧
    inputUses worker.uses = inputUses (Sharing.records fs) := by
  have ok := Sharing.checked_worker_faithful roles fs purpose execution worker checked
  exact ⟨ok.1, ok.2.1, congrArg inputUses ok.2.2.2.1⟩

theorem repeated_inputs (a b : List Sharing.Record) :
    inputUses (a ++ b) = inputUses a ++ inputUses b := by simp [inputUses]

/-- Membership alone is insufficient. Each visited node must have the
corresponding original product in the same position in the derived list. -/
theorem lowering_iff (legal : Nat → Option Terms) (ids : List Nat) (result : List Terms) :
    lowerAt legal ids = some result ↔ ids.Nodup ∧
      ids.map legal = result.map some := by
  have go (ks : List Nat) (rs : List Terms) :
      ks.mapM legal = some rs ↔ ks.map legal = rs.map some := by
    induction ks generalizing rs with
    | nil => cases rs <;> simp
    | cons i is ih =>
      cases h : legal i with
      | none => cases rs <;> simp [List.mapM_cons, h]
      | some ts =>
        cases rs <;> simp [List.mapM_cons, h, Option.bind_eq_some_iff, ih]
        exact and_comm
  unfold lowerAt
  split <;> simp_all

/-- The layout generator uses a symmetric product triangle for matrix
multiplication, or one evaluation per coefficient of a degree 2d-2 product. -/
def planes (matrix : Bool) (digits : Nat) :=
  if matrix then digits * (digits + 1) / 2 else 2 * digits - 1

def triangle : Nat → Nat
  | 0 => 0
  | n+1 => triangle n + (n+1)

theorem matrix_planes (n : Nat) : planes true n = triangle n := by
  have double (k : Nat) : 2 * triangle k = k * (k+1) := by
    induction k with
    | zero => rfl
    | succ k ih =>
      rw [triangle, Nat.mul_add, ih]
      grind
  simp [planes, ← double]

theorem product_planes (degree : Nat) :
    planes false (degree + 1) = degree + degree + 1 := by
  simp [planes]
  omega

/-- Only local deterministic preparation can infer the route. The submitted
worker winner still has to be compared with the independently priced choice. -/
def mode : List (String × Nat) → String
  | [] => "panel"
  | first :: rest => (Planning.cheapest Prod.snd first rest).1

theorem mode_order (first : String × Nat) (rest : List (String × Nat)) :
    ∃ pre post cost, first :: rest = pre ++ (mode (first :: rest), cost) :: post ∧
      (∀ x ∈ pre, cost < x.2) ∧ (∀ x ∈ post, cost ≤ x.2) := by
  obtain ⟨pre, post, split, earlier, later⟩ := Planning.first_minimum Prod.snd first rest
  exact ⟨pre, post, _, split, earlier, later⟩

theorem reported_winner_required :
    mode [("fused",1),("compact",1)] = "fused" ∧ mode [] = "panel" ∧
    (["fused","compact"] : List String)[0]? ≠ ["fused","compact"][1]? := by decide

/-- Changing execution epochs changes the physical work for the very same
two logical demands for a shared value. -/
def work (cost : Nat) (epochs : List Nat) := cost * epochs.eraseDups.length

theorem flush_observable (cost : Nat) (h : 0 < cost) :
    work cost [0,0] ≠ work cost [0,1] := by
  change cost * 1 ≠ cost * 2
  omega

theorem prepared_exact (pairs : List (Int × Int)) (unit : Rat) :
    (pairs.map (fun p => ((p.1 : Rat) * unit) * ((p.2 : Rat) * unit))).sum =
      (Prepared.dotZ pairs : Rat) * (unit * unit) :=
  Prepared.restore_scale pairs unit

/-- Each counterexample distinguishes a consumer's decisions with its
other inputs fixed. It certifies a distinction in information, independently
of the Python type chosen for that distinction. -/
def boundaries : List Boundary := [
  ⟨"_portable_bank.py", "Demand", "root", "Verify a disclosure against the independently retained bank root",
    test "a" "b" (· == "a")⟩,
  ⟨"_portable_batch.py", "Call", "ordinal", "Deliver a result to its original caller across a physical reorder",
    test 7 4 (fun i => [(4,0),(7,1)].lookup i == some 1)⟩,
  ⟨"_portable_batch.py", "ProjectedCall", "bindings", "Match the first-use order of authenticated role assignments",
    test ["a","b"] ["b","a"] (· == ["a","a","b"].eraseDups)⟩,
  ⟨"_portable_energy.py", "Energy", "digit", "Check the accumulation bound for a fixed batch of two squares",
    test 3 4 (fun d => decide (2*d*d < 32))⟩,
  ⟨"_portable_energy.py", "PairMean", "costs", "Choose prefix accumulation or packed evaluation at the requested reuse count",
    test [("prefix",1),("packed",2)] [("prefix",3),("packed",2)] (fun xs => mode xs == "prefix")⟩,
  ⟨"_portable_execution.py", "_Job", "purpose", "Dispatch the invocation reserved for this worker",
    test "measurement" "verification" (fun p => [("measurement",7),("verification",8)].lookup p == some 7)⟩,
  ⟨"_portable_execution.py", "_Execution", "exact", "Distinguish exact rational values that round to the same binary64",
    test 9007199254740992 9007199254740993 (fun n => n % 2 == 0)⟩,
  ⟨"_portable_execution.py", "Record", "verification", "Require an independent reply agreeing with the measured exact fields",
    test [("gap",7)] [("gap",8)] (· == [("gap",7)])⟩,
  ⟨"_portable_expression.py", "Input", "role", "Resolve a single vector in the current assignment",
    test "a" "b" (fun key => [("a",1),("b",2)].lookup key == some 1)⟩,
  ⟨"_portable_expression.py", "Mean", "expected_positions", "Match the original source columns before averaging",
    test [2,0] [0,2] (· == [2,0])⟩,
  ⟨"_portable_expression.py", "Binary", "op", "Distinguish the sum of equal scores from their difference",
    test "add" "sub" (fun op => (if op == "add" then 1+1 else 1-1) == 2)⟩,
  ⟨"_portable_expression.py", "Scale", "factor", "Apply the requested multiplier to the exact score",
    test 2 3 (fun k => k * 7 == 14)⟩,
  ⟨"_portable_gram.py", "Block", "wide_total", "Include the wide column sum in the cost of this group",
    test true false (fun wide => (if wide then 8 else 0) > 0)⟩,
  ⟨"_portable_plan.py", "Plan", "keys", "Cover every selection required by the formula",
    test [13,15] [13] (fun ks => (bindKeys [("a",some 0),("a",some 1)] ks).isSome)⟩,
  ⟨"_portable_plan.py", "Formula", "name", "Preserve unique output names in a multi-field calculation",
    test "second" "first" (fun name => ["first",name].eraseDups.length == 2)⟩,
  ⟨"_portable_plan.py", "InputUse", "row", "Verify the original row even when the adjacent row has equal bits",
    test 1 0 (fun r => [13,15][r]? == some 15)⟩,
  ⟨"_portable_planning.py", "Program", "factors", "Reject a duplicate rewrite at the same original node",
    test [1,2] [1,1] (fun ids => (lowerAt (fun _ => some []) ids).isSome)⟩,
  ⟨"_portable_planning.py", "Decision", "winner", "Check the submitted occurrence against the first minimum on ties",
    test 0 1 (fun i => ["fused","compact"][i]? == some (mode [("fused",1),("compact",1)]))⟩,
  ⟨"_portable_prepared.py", "Prepared", "denominator", "Restore the squared unit after a scaled integer dot",
    test 2 4 (fun d => d * d * 3 == 12)⟩,
  ⟨"_portable_projection.py", "BoundPin", "checker", "Require the located binary to match the pinned checker",
    test "local" "other" (fun path => [("local",3),("other",4)].lookup path == some 3)⟩,
  ⟨"_portable_projection.py", "Member", "column", "Recover the requested occurrence among identical labels",
    test 2 3 (fun i => [2,4].contains i)⟩,
  ⟨"_portable_projection.py", "_Source", "tensor", "Check whether a repeated label is allowed within a restart",
    test true false (fun tensor => tensor || [7,7].eraseDups.length == 2)⟩,
  ⟨"_portable_radix.py", "Layout", "digits", "Size the product workspace before packing",
    test 2 3 (fun d => decide (planes true d ≤ 3))⟩,
  ⟨"_portable_resident.py", "Dot", "right", "Select the second vector from the resident role table",
    test "x" "y" (fun key => [("x",3),("y",5)].lookup key == some 3)⟩,
  ⟨"_portable_resident.py", "Shared", "denominator", "Decode an ordered numerator stream in a common unit",
    test 2 3 (fun d => 2 * d == 4)⟩,
  ⟨"_portable_resident.py", "Program", "evaluate", "Deliver fields only in the worker scope that admitted the panel",
    test "current" "stale" (fun worker => ["current"].contains worker)⟩,
  ⟨"_portable_scheduling.py", "Schedule", "tiles", "Account for repeated physical work after eviction",
    test [0,0] [0,1] (fun epochs => work 7 epochs == 7)⟩,
  ⟨"_portable_scheduling.py", "Attempt", "error", "Propagate a failed shared operation to all consuming batches",
    test false true (fun failed => !failed)⟩,
  ⟨"_portable_scheduling.py", "Result", "failed", "Withhold the entire failed batch even if some fields succeeded",
    test ["b"] ["a","b"] (fun failed => !failed.contains "a")⟩
]

set_option maxHeartbeats 5000000 in
theorem unique : (boundaries.map Runtime.key).Nodup := by decide +kernel

def modules := ["bank","batch","energy","execution","expression","gram","plan",
  "planning","prepared","projection","radix","resident","scheduling"].map
    (fun n => "_portable_" ++ n ++ ".py")

/-- The existing Decision spans two source rows. Guard lowers to the
existing shared graph Node, whose operand witness lives in Expressions. -/
def accepts (lib : List Mapping.Module) (sources : List Passive.Layout) : Bool :=
  let audited := sources.filter fun a => modules.contains a.1.1
  let owners := audited.map (fun a => Passive.owner a.1)
  let checked := boundaries ++ Expressions.boundaries
  (audited.filter (fun a => a.1.2 != "Decision")).length == 32 &&
    owners.all (fun k => (checked.map Runtime.key).contains k) &&
    boundaries.all (fun b => owners.contains (Runtime.key b) &&
      lib.any (fun m => m.declarations.any (Runtime.matchesDecl b m.path)))

theorem coverage (lib : List Mapping.Module) (sources : List Passive.Layout)
    (ok : accepts lib sources = true) (a : Passive.Layout)
    (ha : a ∈ sources) (h : modules.contains a.1.1 = true) :
    ∃ b ∈ boundaries ++ Expressions.boundaries, Runtime.key b = Passive.owner a.1 ∧
      ¬ ∃ read : Unit → Bool, ∀ x, read () = b.contrast.observe x := by
  unfold accepts at ok
  have all := ((Bool.and_eq_true _ _).mp ((Bool.and_eq_true _ _).mp ok).1).2
  have found := List.all_eq_true.mp all (Passive.owner a.1)
    (List.mem_map.mpr ⟨a, List.mem_filter.mpr ⟨ha,h⟩, rfl⟩)
  obtain ⟨b,hb,eq⟩ := List.mem_map.mp (List.contains_iff_mem.mp found)
  exact ⟨b, hb, eq, Runtime.cannot_erase b.contrast ()⟩

def witnesses : List (Array Json) := boundaries.map fun b =>
  let c := b.contrast
  #[toJson b.path, toJson b.record, toJson b.slot, toJson b.consumer,
    toJson (c.display c.first), toJson (c.display c.second),
    toJson (c.observe c.first), toJson (c.observe c.second)]

end Ontology.Computation
