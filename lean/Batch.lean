import Occurrence

/-! One finite group of executions under a single frozen plan. The parent
    reserves origins and authenticates each worker's ordered reply. File
    identities, isolation and actual calls remain runtime obligations. -/
namespace Diagnostic.Batch
open Delivery

structure Authorization where
  origin : String
  plan : String
  measurement : String
  verification : String
  deriving DecidableEq

/-- Bind every authorization to the plan and reject reuse across either role. -/
def permit (plan : String) (group : List Authorization) : Bool :=
  !group.isEmpty && group.all (fun a => decide (a.plan = plan)) &&
    decide (group.map Authorization.origin).Nodup &&
    decide (group.flatMap fun a => [a.measurement, a.verification]).Nodup

/-- After checking each original binding, pair the actual outcomes with their
    source-derived zero flag. A passing first comparison covers only its pair. -/
def accept (plan : String) (group : List Authorization) (count : Nat)
    (policy : Policy) (reports : List (Authorization × List Pair)) : Bool :=
  permit plan group && decide (reports.map Prod.fst = group) &&
    reports.all fun r => decide (r.2.length = count) && compareAll policy r.2

/-- Order, both execution tokens and every occurrence matter at publication. -/
theorem accept_iff (plan : String) (group : List Authorization) (count : Nat)
    (policy : Policy) (reports : List (Authorization × List Pair)) :
    accept plan group count policy reports = true ↔
      group ≠ [] ∧ (∀ a ∈ group, a.plan = plan) ∧
      (group.map Authorization.origin).Nodup ∧
      (group.flatMap fun a => [a.measurement, a.verification]).Nodup ∧
      reports.map Prod.fst = group ∧
      ∀ r ∈ reports, r.2.length = count ∧ r.2 ≠ [] ∧
        ∀ item ∈ r.2, Valid policy item.1 item.2.1 item.2.2 := by
  simp [accept, permit, List.all_eq_true, compareAll_iff, and_assoc]

/-- Only an exact byte hit takes the cached branch. A miss runs the same
    decoder, including failures. Different encodings may decode identically. -/
theorem decode_reuse {T : Type} (decode : ByteArray → Option T)
    {saved : ByteArray} {value : T} (ok : decode saved = some value) (raw : ByteArray) :
    (if raw = saved then some value else decode raw) = decode raw := by
  split
  · next h => exact h.symm ▸ ok.symm
  · rfl

/-- The host supplies the round trip of a typed prediction, including its
    new authorization. A mismatch still runs the ordinary validating decoder. -/
theorem prediction_iff {T : Type} (decode : ByteArray → Option T)
    (encode : T → ByteArray) (predicted : T)
    (ok : decode (encode predicted) = some predicted) (raw : ByteArray) (value : T) :
    (if raw = encode predicted then some predicted else decode raw) = some value ↔
      decode raw = some value := by
  rw [decode_reuse decode ok raw]

/-- Reusing a row after a fresh metric call preserves the complete observation.
    The outcome is an exact word, including the sign bit of zero. -/
theorem reuse_observation (saved fresh : Observation)
    (ordinal : saved.ordinal = fresh.ordinal) (field : saved.field = fresh.field)
    (binding : saved.binding = fresh.binding) (word : saved.outcome = fresh.outcome) :
    saved = fresh := by
  cases saved
  cases fresh
  simp_all

/-- Both ordered worker lists include ordinal, field, role/key/row bindings
    and the exact outcome word or undefined marker. -/
abbrev Body := List Observation × List Observation

/-- Fix the plan, authenticated source and checker in the body predicate.
    Repeating an accepted body for any number of new owners removes only
    that predicate. Every fresh envelope and the cumulative permit remain. -/
theorem body_reuse_iff (plan : String) (history group : List Authorization)
    (reports : List (Authorization × Body)) (envelope : Authorization → Prop)
    (check : Body → Prop) {saved : Body} (ok : check saved)
    (same : ∀ r ∈ reports, r.2 = saved) :
    (group ≠ [] ∧ permit plan (history ++ group) = true ∧
      reports.map Prod.fst = group ∧ ∀ r ∈ reports, envelope r.1 ∧ check r.2) ↔
    (group ≠ [] ∧ permit plan (history ++ group) = true ∧
      reports.map Prod.fst = group ∧ ∀ r ∈ reports, envelope r.1) := by
  refine and_congr_right fun _ => and_congr_right fun _ => and_congr_right fun _ => ?_
  exact ⟨fun h r hr => (h r hr).1, fun h r hr => ⟨h r hr, (same r hr).symm ▸ ok⟩⟩

-- Even equal scores cannot authorize a swapped batch or a recycled token.
private def a : Authorization := ⟨"run1", "p", "m1", "v1"⟩
private def b : Authorization := ⟨"run2", "p", "m2", "v2"⟩
private def ok : List Pair := [(false, some 0, some 0)]

example : accept "p" [a,b] 1 .bits [(a,ok), (b,ok)] = true := by decide
example : accept "p" [a,b] 1 .bits [(b,ok), (a,ok)] = false := by decide
example : permit "p" [a,{ b with measurement := a.verification }] = false := by decide
example : accept "p" [a,b] 1 .bits [(a,ok), (b,[(false,some 0,some 1)])] = false := by decide

variable {A K V W P X Y R : Type} [DecidableEq K] [DecidableEq P]
variable (p : Call A K V W P X) (bank : List (Slot K W X)) (prepare : X → Y)

/-- A distinct assignment can change the ordered request alone. -/
structure Assignment where
  request : List (String × K)
  picks : List (String × Call.Prepared bank prepare)
  ready : ({ p with request } : Call A K V W P X).FrozenInputs picks

variable {p bank prepare}

/-- Score each occurrence in order. The score can depend on the execution
    identity and ordinal, even when two assignments use the same rows. -/
def run (plan : String) (group : List Authorization)
    (calls : List (Assignment p bank prepare))
    (inputs : Assignment p bank prepare → Option (List Y))
    (score : Authorization → Nat → List Y → R) :=
  if permit plan group && !calls.isEmpty then
    some (group.map fun a => (a, calls.zipIdx.map fun (c, i) =>
      (i, c.request, (inputs c).map (score a i))))
  else none

/-- For either worker, keep all execution and assignment identities while
    replacing every fresh entry check by the prepared values of that call. -/
theorem reuse_eq (checked : p.checker.values p.source (p.observed bank) = true)
    (plan : String) (group : List Authorization)
    (calls : List (Assignment p bank prepare))
    (score : Authorization → Nat → List Y → R) :
    run plan group calls (fun c => some c.ready.values) score =
    run plan group calls (fun c =>
      (({ p with request := c.request } : Call A K V W P X).entry
        ((c.picks.map Call.choose).map Call.project)).map (List.map prepare)) score := by
  apply congrArg (fun inputs => run plan group calls inputs score)
  funext c
  obtain ⟨xs, entry, eq⟩ := frozen_inputs
    ({ p with request := c.request } : Call A K V W P X) checked c.ready
  rw [entry, Option.map_some, eq]

/-- For a fixed prepared plan, splitting a valid sequence of owners at a
    request boundary preserves the full execution history. The parent checks
    freshness across requests and each worker retains only its own inputs. -/
theorem run_append (plan : String) (as bs : List Authorization)
    (calls : List (Assignment p bank prepare))
    (inputs : Assignment p bank prepare → Option (List Y))
    (score : Authorization → Nat → List Y → R)
    (first : permit plan as = true) (next : permit plan bs = true)
    (both : permit plan (as ++ bs) = true) (nonempty : calls ≠ []) :
    run plan (as ++ bs) calls inputs score =
      (run plan as calls inputs score).bind fun a =>
        (run plan bs calls inputs score).map fun b => a ++ b := by
  simp [run, first, next, both, nonempty]

/-- Compare each exact sweep against the retained first vector, including
    undefined slots. Both workers still contribute a fresh observation. -/
theorem anchored_iff {T : Type} (anchor : T) (history : List (T × T)) :
    (∀ pair ∈ history, pair.1 = anchor ∧ pair.1 = pair.2) ↔
    (∀ pair ∈ history, pair = (anchor, anchor)) := by
  constructor
  · rintro h ⟨x,y⟩ mem
    obtain ⟨a,b⟩ := h (x,y) mem
    exact Prod.ext a (b.symm.trans a)
  · intro h pair mem
    rw [h pair mem]
    exact ⟨rfl,rfl⟩

/-- Verify the tail first, then the first owner. Moving that last reply
    back to the front preserves every pure, owner-specific observation. -/
theorem restore_order {T : Type} (observe : Authorization → T)
    (first : Authorization) (rest : List Authorization) :
    let replies := (rest ++ [first]).map observe
    replies.drop rest.length ++ replies.take rest.length =
      (first :: rest).map observe := by
  simp

/-- If both workers have the same position-dependent history, a one-step
    rotation can agree bit for bit only when the observations are constant.
    Apply this per call ordinal, to outcome words without owner labels. -/
theorem rotation_iff {T : Type} (x : T) (xs : List T) :
    xs ++ [x] = x :: xs ↔ ∀ y ∈ xs, y = x := by
  induction xs with
  | nil => simp
  | cons a xs ih =>
    simp only [List.cons_append, List.cons.injEq, List.forall_mem_cons]
    constructor
    · rintro ⟨rfl, h⟩
      exact ⟨rfl, ih.mp h⟩
    · rintro ⟨rfl, h⟩
      exact ⟨rfl, ih.mpr h⟩

end Diagnostic.Batch

#print axioms Diagnostic.Batch.accept_iff
#print axioms Diagnostic.Batch.reuse_eq
#print axioms Diagnostic.Batch.decode_reuse
#print axioms Diagnostic.Batch.reuse_observation
#print axioms Diagnostic.Batch.prediction_iff
#print axioms Diagnostic.Batch.body_reuse_iff
