import Portable.Certification.Sharing
import Portable.Certification.Batch

/-! Whole-workload classes and call-level scheduling over authenticated operands. -/

namespace Portable.Certification.Sharing
open P

/-- One resident evaluation for each distinct scoped key. -/
def resident {α : Type} [DecidableEq α] : List α → List α
  | [] => []
  | x :: xs => if x ∈ xs then resident xs else x :: resident xs

theorem resident_mem {α : Type} [DecidableEq α] (x : α) (xs : List α) :
    x ∈ resident xs ↔ x ∈ xs := by
  induction xs with
  | nil => simp [resident]
  | cons a xs ih =>
    rw [resident]
    split
    · rename_i h
      simp only [ih, List.mem_cons]
      exact ⟨Or.inr, fun e => e.elim (fun he => he ▸ h) id⟩
    · simp [ih]

theorem resident_unique {α : Type} [DecidableEq α] (xs : List α) :
    (resident xs).Nodup := by
  induction xs with
  | nil => simp [resident]
  | cons a xs ih =>
    rw [resident]
    split
    · exact ih
    · rename_i h
      exact List.nodup_cons.mpr ⟨fun hc => h ((resident_mem _ _).mp hc),ih⟩

/-- Arbitrary physical visits keep the original discovery table. Each real
occurrence keeps its scoped structural class even with colliding hashes. -/
theorem discovery_precedes_partition (hash : Tree Key → Nat) (env : Envs)
    (fs : Fields) (visits : List Occ) (ok : ready env fs = true)
    (p : visits.Perm (occurrences fs)) :
    (∃ out, discover hash env fs = some out ∧
      (visits.map fun x => (x, assign hash fs x)).Perm out) ∧
    (∀ x ∈ visits, ∀ y ∈ visits,
      assign hash fs x = assign hash fs y ↔
        scope x.1 = scope y.1 ∧ erase x.2.2 = erase y.2.2) ∧
    (∀ x ∈ visits, (resident (visits.map (assign hash fs))).count
      (assign hash fs x) = 1) ∧
    (visits.map (assign hash fs)).length = (occurrences fs).length := by
  refine ⟨⟨_, by simp [discover,ok], p.map _⟩, ?_, ?_, by simpa using p.length_eq⟩
  · intro x hx y hy
    exact bucket_iff _ _ _ _ _ _ ((table_exact _ _).mpr ⟨x,p.mem_iff.mp hx,rfl⟩)
      ((table_exact _ _).mpr ⟨y,p.mem_iff.mp hy,rfl⟩)
  · intro x hx
    exact (resident_unique _).count_of_mem
      ((resident_mem _ _).mpr (List.mem_map.mpr ⟨x,hx,rfl⟩))

/-- A schedule may reorder the authenticated uses, including repeated uses.

Each use keeps its original node, and each distinct node has one resident entry.
Eviction and recomputation can still cause multiple physical evaluations. -/
theorem projected_partition
    (hash : Tree Key → Nat)
    (projections : List CallProjection)
    (fields : Fields)
    (discovered)
    (accepted : discoverProjected hash projections fields = .ok discovered)
    (visits : List Occ)
    (covers : visits.Perm (discovered.map Prod.fst)) :

    let nodeFor := assign hash fields
    let scheduled := visits.map fun visit => (visit, nodeFor visit)
    let residentNodes := resident (visits.map nodeFor)

    scheduled.Perm discovered ∧
      ∀ visit ∈ visits, residentNodes.count (nodeFor visit) = 1 := by

  intro nodeFor scheduled residentNodes
  let environment := projectedEnv projections

  -- Recover the discovery result under the authenticated role bindings.
  have discovery :
      discover hash environment fields = some discovered := by

    obtain ⟨_, result⟩ :=
      (projected_success_iff hash projections fields discovered).mp accepted

    exact result

  -- Discovery returns no graph when the workload fails validation.
  have workloadReady : ready environment fields = true := by

    cases status : ready environment fields with
    | true => rfl
    | false => simp [discover, status] at discovery

  -- Removing node IDs recovers the original uses in caller order.
  have originalUses :
      discovered.map Prod.fst = occurrences fields := by

    have complete := discovery_complete hash environment fields

    rw [discovery, ite_eq_left workloadReady] at complete

    exact Option.some.inj complete

  -- The scheduling theorem expects coverage of the original workload.
  have coversWorkload :
      visits.Perm (occurrences fields) := by

    rw [← originalUses]
    exact covers

  obtain ⟨preservesAssignments, _, oneEntryPerNode, _⟩ :=
    discovery_precedes_partition hash environment fields visits
      workloadReady coversWorkload

  -- Identify the graph from the scheduling theorem with the one we accepted.
  obtain ⟨graph, graphDiscovered, sameAssignments⟩ :=
    preservesAssignments

  have sameGraph : graph = discovered := by

    rw [discovery] at graphDiscovered
    exact (Option.some.inj graphDiscovered).symm

  constructor
  · show scheduled.Perm discovered
    rw [← sameGraph]
    exact sameAssignments

  · exact oneEntryPerNode

end Portable.Certification.Sharing

namespace Portable.Certification.Batch

/-- A physical slot retains the original caller position, ID and failure boundary. -/
structure Ticket where
  pos : Nat
  ordinal : Nat
  batch : String
  deriving DecidableEq

abbrev Tiles := List (List (Option Ticket))

def live (ts : Tiles) := ts.flatMap fun t => t.filterMap id

def tailOK (b : String) : List (Option Ticket) → Bool
  | [] => true
  | none :: rest => rest.all Option.isNone
  | some x :: rest => x.batch == b && tailOK b rest

def tileOK : List (Option Ticket) → Bool
  | some x :: rest => tailOK x.batch rest
  | _ => false

def Covers (xs : List Ticket) (ts : Tiles) : Prop :=
  xs ≠ [] ∧ (xs.map Ticket.pos).Nodup ∧ (xs.map Ticket.ordinal).Nodup ∧
    (∀ t ∈ ts, tileOK t = true) ∧ (live ts).Perm xs

instance (xs : List Ticket) (ts : Tiles) : Decidable (Covers xs ts) := by
  unfold Covers
  infer_instance

/-- Keep all uses even for failed calls. Values are exact field vectors. -/
structure Inputs where
  uses : Ticket → List Nat
  value : Ticket → Option (List Rat)
  failed : Nat → Bool

def errorAt (r : Inputs) (x : Ticket) : Bool :=
  (r.value x).isNone || (r.uses x).any r.failed

def blocked (r : Inputs) (xs : List Ticket) (x : Ticket) : Bool :=
  xs.any fun y => y.batch == x.batch && errorAt r y

def outcome (r : Inputs) (xs : List Ticket) (x : Ticket) :=
  (r.uses x, if blocked r xs x then none else r.value x)

theorem failure_iff (r : Inputs) (xs : List Ticket) (x : Ticket) (hx : x ∈ xs) :
    (outcome r xs x).2 = none ↔
    ∃ y ∈ xs, y.batch = x.batch ∧
      (r.value y = none ∨ ∃ k ∈ r.uses y, r.failed k = true) := by
  have h : blocked r xs x = true ↔
      ∃ y ∈ xs, y.batch = x.batch ∧
        (r.value y = none ∨ ∃ k ∈ r.uses y, r.failed k = true) := by
    simp [blocked, errorAt, List.any_eq_true]
  rw [← h]
  simp only [outcome]
  split
  · simp_all
  · rename_i no
    exact iff_of_false (fun e => no (h.mpr ⟨x,hx,rfl,Or.inl e⟩)) no

theorem shared_failure (r : Inputs) (xs : List Ticket) (x y : Ticket)
    (hx : x ∈ xs) (hy : y ∈ xs) (hb : y.batch = x.batch)
    (k : Nat) (hu : k ∈ r.uses y) (hf : r.failed k = true) :
    (outcome r xs x).2 = none :=
  (failure_iff _ _ _ hx).mpr ⟨y,hy,hb,Or.inr ⟨k,hu,hf⟩⟩

theorem lookup_order {α : Type} (f : Ticket → α) (xs : List Ticket)
    (x : Ticket) (hx : x ∈ xs) :
    (xs.map fun y => (y, f y)).lookup x = some (f x) := by
  induction xs with
  | nil => simp at hx
  | cons a xs ih =>
    by_cases h : a = x
    · subst a; simp
    · have hm : x ∈ xs := (List.mem_cons.mp hx).resolve_left (Ne.symm h)
      have ne : (x == a) = false := by simpa using Ne.symm h
      simp [List.lookup_cons, ne, ih hm]

def scatter (r : Inputs) (xs : List Ticket) (ts : Tiles) :=
  if Covers xs ts then
    let physical := (live ts).map fun y => (y,outcome r (live ts) y)
    some (xs.map fun x => (x,physical.lookup x))
  else none

/-- Accept exactly a valid partition with every live reply restored in order,
including original uses and atomic failure over every batch. -/
theorem schedule_preserves_batch (r : Inputs) (xs : List Ticket) (ts : Tiles)
    (out : List (Ticket × Option (List Nat × Option (List Rat)))) :
    scatter r xs ts = some out ↔
      Covers xs ts ∧ out = xs.map (fun x => (x,some (outcome r xs x))) := by
  unfold scatter
  split
  · rename_i valid
    have hp := valid.2.2.2.2
    have agree (x : Ticket) : blocked r (live ts) x = blocked r xs x := by
      apply Bool.eq_iff_iff.mpr
      simp only [blocked,List.any_eq_true]
      exact ⟨fun ⟨y,hy,h⟩ => ⟨y,hp.mem_iff.mp hy,h⟩,
        fun ⟨y,hy,h⟩ => ⟨y,hp.mem_iff.mpr hy,h⟩⟩
    simp only [Option.some.injEq,valid,true_and]
    rw [eq_comm]
    have restored :
        (xs.map fun x => (x, ((live ts).map fun y => (y,outcome r (live ts) y)).lookup x)) =
          xs.map (fun x => (x,some (outcome r xs x))) := by
      apply List.map_congr_left
      intro x hx
      rw [lookup_order (outcome r (live ts)) _ _ (hp.mem_iff.mpr hx)]
      simp [outcome, agree]
    rw [restored]
  · rename_i h
    simp [h]

theorem invalid_schedule (r : Inputs) (xs : List Ticket) (ts : Tiles)
    (bad : ¬ Covers xs ts) : scatter r xs ts = none := by
  simp [scatter,bad]


/-- Each call occupies one live slot across the full schedule. -/
theorem live_once (xs : List Ticket) (ts : Tiles) (h : Covers xs ts)
    (x : Ticket) (hx : x ∈ xs) :
    ((live ts).map Ticket.pos).count x.pos = 1 := by
  rw [(h.2.2.2.2.map Ticket.pos).count_eq]
  exact h.2.1.count_of_mem (List.mem_map.mpr ⟨x,hx,rfl⟩)

/-- Flattening the execution slots permutes the original occurrences.
The global interning result can therefore be used before or after gathering. -/
theorem visit_coverage (xs : List Ticket) (ts : Tiles) (h : Covers xs ts)
    (visit : Ticket → List Portable.Certification.Sharing.Occ) :
    ((live ts).flatMap visit).Perm (xs.flatMap visit) :=
  h.2.2.2.2.flatMap_right visit

/-- An unaffected batch returns every original exact field. -/
theorem independent_success (r : Inputs) (xs : List Ticket) (x : Ticket)
    (ok : ∀ y ∈ xs, y.batch = x.batch → errorAt r y = false) :
    outcome r xs x = (r.uses x, r.value x) := by
  have clean : blocked r xs x = false := by
    apply Bool.eq_false_iff.mpr
    intro bad
    simp only [blocked,List.any_eq_true,Bool.and_eq_true,beq_iff_eq] at bad
    obtain ⟨y,hy,eq,fail⟩ := bad
    exact Bool.noConfusion ((ok y hy eq).symm.trans fail)
  simp [outcome,clean]

private def ta : Ticket := ⟨0,9,"A"⟩
private def tb : Ticket := ⟨1,4,"B"⟩
private def tc : Ticket := ⟨2,17,"C"⟩
private def demo : Inputs :=
  ⟨fun x => if x.pos < 2 then [1] else [2],fun _ => some [3],fun k => k == 1⟩

/-- When a shared node is marked failed, every call in a consuming batch
loses its values. The reply still records that call's original uses.
A batch with no errors keeps all its exact values. -/
theorem scatter_batch_failure
    (inputs : Inputs)
    (calls : List Ticket)
    (tiles : Tiles)
    (replies)
    (accepted : scatter inputs calls tiles = some replies)
    (call : Ticket)
    (requested : call ∈ calls) :

    let reply := (replies.lookup call).join

    (∀ consumer ∈ calls, consumer.batch = call.batch →
      ∀ node ∈ inputs.uses consumer, inputs.failed node = true →
        reply = some (inputs.uses call, none)) ∧

    ((∀ other ∈ calls, other.batch = call.batch → errorAt inputs other = false) →
      reply = some (inputs.uses call, inputs.value call)) := by

  intro reply

  -- Scatter restores caller order after removing padding.
  obtain ⟨_, restored⟩ :=
    (schedule_preserves_batch inputs calls tiles replies).mp accepted

  have originalReply :
      reply = some (outcome inputs calls call) := by
    unfold reply
    rw [restored]
    rw [lookup_order (fun ticket => some (outcome inputs calls ticket))
      calls call requested]
    rfl

  rw [originalReply]
  constructor

  · -- The failed node may belong to another call in this batch.
    intro consumer present sameBatch node used failed

    have noValues :=
      shared_failure inputs calls call consumer requested present
        sameBatch node used failed

    have rejected :
        outcome inputs calls call = (inputs.uses call, none) :=
      Prod.ext rfl noValues

    rw [rejected]

  · -- A failure outside this batch leaves its exact values intact.
    intro batchHealthy
    rw [independent_success inputs calls call batchHealthy]

theorem schedule_witnesses :
    Covers [ta,tb,tc] [[some tc,none],[some tb],[some ta]] ∧
    ¬ Covers [ta,tb] [[some ta],[some ta]] ∧
    ¬ Covers [ta] [[none,some ta]] ∧
    ¬ Covers [ta,tb] [[some ta,some tb]] ∧
    (outcome demo [ta,tb,tc] ta).2 = none ∧
    (outcome demo [ta,tb,tc] tb).2 = none ∧
    (outcome demo [ta,tb,tc] tc).2 = some [3] := by decide

end Portable.Certification.Batch
