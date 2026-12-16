import Portable.Decoder

/-! Whole-batch verification over the original v1 typed jobs. -/
namespace Portable.Certification.Batch
open Exact Output Decoder

deriving instance DecidableEq for Shape
deriving instance DecidableEq for Expr

structure Call where
  ordinal : Nat
  job : Job

abbrev Replies := List (Nat × MetricResult)

/-- Visit the leaves in first-use order, retaining every position within a mean. -/
def leaves : {s : Shape} → Expr s → List (InputRole × List String)
  | _, .input n a => [(.single n, a)]
  | _, .mean n a ps => ps.map fun i => (.member n i, a)
  | _, .vsub x y | _, .dot x y | _, .add x y | _, .sub x y => leaves x ++ leaves y
  | _, .scale _ x => leaves x

def layout (c : Call) := c.job.inputs.map fun b => (b.role, b.axis)

/-- V1 compares positional axes exactly. The projection and v2 decoders
    separately check their stronger naming rules before batch construction. -/
def Structured (c : Call) : Prop :=
  c.job.request ≠ [] ∧ (c.job.request.map Prod.fst).Nodup ∧
  "" ∉ c.job.request.map Prod.fst ∧
  layout c = (c.job.request.flatMap fun f => leaves f.2).eraseDups

instance (c : Call) : Decidable (Structured c) := by unfold Structured; infer_instance

/-- Equality of typed trees includes field order, rational constants, axes and positions. -/
def Valid (cs : List Call) : Prop :=
  cs ≠ [] ∧ (cs.map Call.ordinal).Nodup ∧
  (∀ c ∈ cs, Structured c) ∧
  ∀ a ∈ cs, ∀ b ∈ cs, a.job.request = b.job.request

def compatible : List Call → Bool
  | [] => false
  | a :: rest => decide ((List.map Call.ordinal (a :: rest)).Nodup) &&
      (a :: rest).all (fun c => decide (Structured c)) &&
      rest.all (fun c => decide (a.job.request = c.job.request))

theorem compatible_iff (cs : List Call) : compatible cs = true ↔ Valid cs := by
  cases cs with
  | nil => simp [compatible, Valid]
  | cons a rest =>
    simp only [compatible, Bool.and_eq_true, decide_eq_true_eq, List.all_eq_true, Valid]
    constructor
    · rintro ⟨⟨unique, well⟩, agree⟩
      refine ⟨List.cons_ne_nil _ _, unique, well, ?_⟩
      have all : ∀ c ∈ a :: rest, a.job.request = c.job.request := by
        simpa using agree
      intro x hx y hy
      exact (all x hx).symm.trans (all y hy)
    · rintro ⟨_, u, w, h⟩
      exact ⟨⟨u,w⟩, fun c hc => h a (by simp) c (by simp [hc])⟩

/-- Independent mathematical meaning. Both lists must end at the same time. -/
def Separate : List Call → Replies → Prop
  | [], [] => True
  | c :: cs, (i, r) :: rs =>
    c.ordinal = i ∧ canonical c.job.request c.job.inputs = some r ∧ Separate cs rs
  | _, _ => False

def check : List Call → Replies → Bool
  | [], [] => true
  | c :: cs, (i, r) :: rs =>
    c.ordinal == i && verify c.job.request c.job.inputs r && check cs rs
  | _, _ => false

def accept (cs : List Call) (rs : Replies) := compatible cs && check cs rs

theorem check_iff (cs : List Call) (rs : Replies) : check cs rs = true ↔ Separate cs rs := by
  induction cs generalizing rs with
  | nil => cases rs <;> simp [check, Separate]
  | cons c cs ih =>
    cases rs with
    | nil => simp [check, Separate]
    | cons p ps => cases p; simp [check, Separate, Output.verify_iff, ih, and_assoc]

theorem batch_acceptance_iff (cs : List Call) (rs : Replies) :
    accept cs rs = true ↔ Valid cs ∧ Separate cs rs := by
  simp only [accept, Bool.and_eq_true, compatible_iff, check_iff]

theorem invalid_rejected (cs : List Call) (rs : Replies) (h : ¬ Valid cs) :
    accept cs rs = false := by
  simp [← Bool.not_eq_true, batch_acceptance_iff, h]

theorem failed_call_rejected (cs : List Call) (rs : Replies) (c : Call)
    (hc : c ∈ cs) (h : canonical c.job.request c.job.inputs = none) :
    accept cs rs = false := by
  apply Bool.eq_false_iff.mpr
  intro ok
  have sep := ((batch_acceptance_iff _ _).mp ok).2
  clear ok
  induction cs generalizing rs with
  | nil => contradiction
  | cons a tail ih =>
    cases rs with
    | nil => exact sep
    | cons p ps =>
      cases p
      rw [Separate] at sep
      rcases List.mem_cons.mp hc with rfl | later
      · rw [h] at sep; simp at sep
      · exact ih ps later sep.2.2

/-- Compute results in caller order. A failed tail cannot return a prefix. -/
def evaluateEach : List Call → Option Replies
  | [] => some []
  | c :: cs => do
    let r ← canonical c.job.request c.job.inputs
    let tail ← evaluateEach cs
    return (c.ordinal, r) :: tail

def evaluateBatch (cs : List Call) : Option Replies :=
  if compatible cs then evaluateEach cs else none

theorem evaluateEach_iff (cs : List Call) (rs : Replies) :
    evaluateEach cs = some rs ↔ Separate cs rs := by
  induction cs generalizing rs with
  | nil => cases rs <;> simp [evaluateEach, Separate]
  | cons c cs ih =>
    cases rs with
    | nil => simp [evaluateEach, Option.bind_eq_some_iff, Separate]
    | cons p ps =>
      cases p
      simp [evaluateEach, Option.bind_eq_some_iff, Separate, ← ih, and_assoc,
        and_left_comm, and_comm]

theorem evaluateBatch_iff (cs : List Call) (rs : Replies) :
    evaluateBatch cs = some rs ↔ accept cs rs = true := by
  rw [batch_acceptance_iff]
  unfold evaluateBatch
  split <;> simp_all [← compatible_iff, evaluateEach_iff]

/-- Reconstruct typed jobs from the trusted request, never from the answers. -/
def readCalls (obj : Lean.Json) : Except String (List Call) := do
  (← obj.getArr?).toList.mapM fun item => do
    let [id, job] := (← item.getArr?).toList | throw "invalid call"
    return ⟨← id.getNat?, ← readJob job.compress 64⟩

/-- Decode each wire result independently of the caller's typed jobs. -/
def readReplies (text : String) : Except String Replies := do
  let items ← (← Lean.Json.parse text).getArr?
  items.toList.mapM fun item => do
    let [id, fields] := (← item.getArr?).toList | throw "invalid reply"
    return (← id.getNat?, ← readMetricResult fields.compress)

def replay (cs : List Call) (text : String) : Bool :=
  match readReplies text with
  | .ok rs => accept cs rs
  | .error _ => false

theorem replay_iff (cs : List Call) (text : String) :
    replay cs text = true ↔ ∃ rs, readReplies text = .ok rs ∧ Valid cs ∧ Separate cs rs := by
  unfold replay
  cases h : readReplies text <;> simp [batch_acceptance_iff]

private def sample (i : Nat) (k : Rat) (w : Nat := 0) : Call :=
  let x := Expr.input "x" ["a"]
  ⟨i, ⟨[("s", .scale k (.dot x x))], [⟨.single "x", ["a"], #[w]⟩]⟩⟩

private def zero (i : Nat) : Nat × MetricResult := (i, [("s", .binary64 0)])

set_option maxRecDepth 4096 in
set_option maxHeartbeats 2000000 in
theorem boundary_witnesses :
    accept [sample 9 1, sample 4 1] [zero 9, zero 4] = true ∧
    accept [sample 9 1] [zero 9] = true ∧ accept [sample 4 2] [zero 4] = true ∧
    accept [sample 9 1, sample 4 2] [zero 9, zero 4] = false ∧
    accept [sample 9 1, sample 9 1] [zero 9, zero 9] = false ∧
    accept [sample 9 1, sample 4 1] [zero 4, zero 9] = false ∧
    accept [sample 9 1, sample 4 1 0x7f800000] [zero 9, zero 4] = false ∧
    accept [sample 9 1] [] = false ∧
    accept [sample 9 1] [zero 9, zero 4] = false ∧
    accept [sample 9 1] [(9,[("s", .binary64 1)])] = false ∧
    accept [] [] = false := by decide +kernel

set_option maxRecDepth 4096 in
set_option maxHeartbeats 2000000 in
theorem overflow_witness :
    canonical (sample 4 (2^1100) 0x3f800000).job.request
      (sample 4 (2^1100) 0x3f800000).job.inputs = none := by decide +kernel

end Portable.Certification.Batch
