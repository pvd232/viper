import CertifiedEntry
import Bridge
import MetricSignature

/-! One immutable assignment may serve a sequence of independent occurrences.
    The modeled entry, input preparation and score function are fixed.
    Execution history and the Python encoder remain external premises. -/
open Artifact Delivery Profiles.ControlFit
-- ER-PB-07 · ER-VR-AC-01. Recover source words at modeled parameter entry.
#check Profiles.ControlFit.batch_source
#check Artifact.Checker.covers_iff_contract
namespace Bami

/-- With honest decoding and observation, entry preserves the complete ordered
    request and the original gene IDs and weight words for every supplied row.
    Execution history, object identity, and numerical outcomes need runtime tests. -/
theorem entry_exact_source {P X : Type} [DecidableEq P]
    (p : Call Bank Nat (List String × List Nat) Nat P X)
    (profile : p.checker = Profiles.ControlFit.checker)
    (ids : List String) (rows : List (Nat × List Nat))
    (admitted : admit ids rows = some p.source)
    (ss : List (Slot Nat Nat X)) (args : List X)
    (entered : p.entry ss = some args) :
    args = ss.map Slot.arg ∧
    p.Eligible ((p.atEntry ss args).map Prod.fst) ∧
    Checker.Bound p.actualScope p.plannedScope p.reportedScope p.request
      ((p.atEntry ss args).map Prod.fst) ∧
    ∀ x i, (x, i) ∈ p.atEntry ss args →
      x.value.1 = ids ∧ rows[i]? = some (x.key, x.value.2) := by
  obtain ⟨checked, eligible, rfl⟩ := (p.entry_iff ss args).mp entered
  unfold Call.checked at checked
  rw [profile] at checked
  rw [p.atEntry_projection]
  exact ⟨rfl, eligible, batch_source admitted checked⟩

end Bami
#print axioms Bami.entry_exact_source

namespace Diagnostic
variable {A K V W P X Y R : Type} [DecidableEq K] [DecidableEq P]
variable (p : Call A K V W P X)
variable {bank : List (Slot K W X)} {prepare : X → Y}
variable {zs : List (String × Call.Prepared bank prepare)}

/-- Even without any hypothesis about the score, the frozen values are
    the preparation of precisely the original checked arguments. -/
theorem frozen_inputs
    (checked : p.checker.values p.source (p.observed bank) = true)
    (ready : p.FrozenInputs zs) :
    ∃ xs, p.entry ((zs.map Call.choose).map Call.project) = some xs ∧
      xs.map prepare = ready.values := by
  have h := ready.accepted
  rw [p.prepared_score_eq checked zs id] at h
  cases e : p.entry ((zs.map Call.choose).map Call.project) with
  | none => rw [e] at h; contradiction
  | some xs =>
    rw [e] at h
    exact ⟨xs, rfl, Option.some.inj h⟩

/-- Replace rechecking on every invocation, for any length and any
    occurrence-dependent deterministic score. Each ID survives unchanged. -/
theorem repeat_eq
    (checked : p.checker.values p.source (p.observed bank) = true)
    (ready : p.FrozenInputs zs) (ids : List Nat) (score : Nat → List Y → R) :
    ids.map (fun id => (id, some (score id ready.values))) =
    ids.map (fun id => (id, (p.entry ((zs.map Call.choose).map Call.project)).map
      (fun xs => score id (xs.map prepare)))) := by
  obtain ⟨xs, h, eq⟩ := frozen_inputs p checked ready
  simp only [h, Option.map_some, eq]

/-- A replacement kernel must establish the selected relation on the
    reachable prepared inputs. Equality on one sample gives no such law. -/
theorem replacement_iff
    (checked : p.checker.values p.source (p.observed bank) = true)
    (ready : p.FrozenInputs zs) (reference optimized : List Y → R)
    (rel : R → R → Prop) :
    (∃ xs, p.entry ((zs.map Call.choose).map Call.project) = some xs ∧
      rel (reference (xs.map prepare)) (optimized ready.values)) ↔
    rel (reference ready.values) (optimized ready.values) := by
  obtain ⟨xs, h, eq⟩ := frozen_inputs p checked ready
  rw [h]
  simp [eq]

inductive Policy where
  | bits
  | absolute
  | attribution

/-- Exact binary64 value in units of the smallest subnormal, 2^(-1074). -/
def units (bits : Nat) : Int :=
  let exponent := bits / 2^52 % 2048
  let fraction := bits % 2^52
  let magnitude := if exponent = 0 then fraction
                   else (fraction + 2^52) <<< (exponent - 1)
  if bits < 2^63 then Int.ofNat magnitude else -Int.ofNat magnitude

def finite (w : Nat) : Prop := w < 2^64 ∧ w / 2^52 % 2048 < 2047
instance (w : Nat) : Decidable (finite w) := by unfold finite; infer_instance

/-- Attribution authorizes no statement about agreement of scalar values. -/
def Agreement (policy : Policy) (x y : Nat) : Prop :=
  match policy with
  | .bits => x = y
  | .absolute => (units x - units y).natAbs * 10^12 ≤ (1 <<< 1074)
  | .attribution => True

instance (policy : Policy) (x y : Nat) : Decidable (Agreement policy x y) := by
  cases policy <;> unfold Agreement <;> infer_instance

/-- A missing score means exactly the declared zero-norm case. Failed
    executions produce no pair at all. -/
def Valid (policy : Policy) (zero : Bool) (x y : Option Nat) : Prop :=
  match x, y with
  | some a, some b => zero = false ∧ finite a ∧ finite b ∧ Agreement policy a b
  | none, none => zero = true
  | _, _ => False

instance (policy : Policy) (zero : Bool) (x y : Option Nat) :
    Decidable (Valid policy zero x y) := by
  cases x <;> cases y <;> unfold Valid <;> infer_instance

abbrev Pair := Bool × Option Nat × Option Nat

def compareAll (policy : Policy) (ps : List Pair) : Bool :=
  !ps.isEmpty && ps.all fun (zero,x,y) => decide (Valid policy zero x y)

theorem compareAll_iff (policy : Policy) (ps : List Pair) :
    compareAll policy ps = true ↔
    ps ≠ [] ∧ ∀ item ∈ ps, Valid policy item.1 item.2.1 item.2.2 := by
  simp [compareAll, List.all_eq_true]

theorem exact_implies_absolute (z : Bool) (x y : Option Nat)
    (h : Valid .bits z x y) : Valid .absolute z x y := by
  cases x <;> cases y <;> simp [Valid, Agreement] at * <;> try assumption
  obtain ⟨a,b,c,rfl⟩ := h
  exact ⟨a,b,c,by simp⟩

theorem absolute_implies_attribution (z : Bool) (x y : Option Nat)
    (h : Valid .absolute z x y) : Valid .attribution z x y := by
  cases x <;> cases y <;> simp [Valid, Agreement] at * <;> try assumption
  exact ⟨h.1,h.2.1,h.2.2.1⟩

example : compareAll .bits [(false,some 0,some (2^63))] = false := by decide
example : compareAll .absolute [(false,some 0,some (2^63))] = true := by decide
example : compareAll .attribution [(false,some 0,some (1023*2^52))] = true := by decide
example : compareAll .absolute [(false,some 0,some (1023*2^52))] = false := by decide

/-- Finite repeated observations need only one comparison per distinct triple.
    This remains exact even if a kernel is nondeterministic. A changed result
    produces a new comparison obligation, never a borrowed verdict. -/
theorem compare_representatives_iff (policy : Policy) (ps reps : List Pair)
    (coverage : ∀ x, x ∈ ps ↔ x ∈ reps) :
    compareAll policy ps = true ↔ compareAll policy reps = true := by
  have empty : ps = [] ↔ reps = [] := by
    constructor
    · intro h
      cases reps with
      | nil => rfl
      | cons x xs =>
        have bad := (coverage x).mpr List.mem_cons_self
        simp [h] at bad
    · intro h
      cases ps with
      | nil => rfl
      | cons x xs =>
        have bad := (coverage x).mp List.mem_cons_self
        simp [h] at bad
  rw [compareAll_iff, compareAll_iff]
  simp only [ne_eq, empty, coverage]

/-- One acceptance transfers through a fixed deterministic assignment exactly
    when the policy holds on its prepared values. Each execution keeps its ID. -/
theorem first_iff (policy : Policy) (head : Pair) (tail : List Pair)
    (fixed : ∀ x ∈ tail, x = head) :
    compareAll policy (head :: tail) = true ↔ Valid policy head.1 head.2.1 head.2.2 := by
  have covered : ∀ x, x ∈ head :: tail ↔ x ∈ [head] := by
    intro x
    simp only [List.mem_cons, List.not_mem_nil, or_false]
    exact ⟨fun h => h.elim id (fixed x), Or.inl⟩
  rw [compare_representatives_iff policy _ _ covered, compareAll_iff]
  simp

/-- An accepted record preserves the exact diagnostic component, including
    its original ordinal and owner, independently of the comparison policy. -/
structure Expected (B : Type) where
  measurement : String
  verification : String
  binding : B
  zero : Bool

structure Receipt (B : Type) where
  execution : String
  binding : B
  outcome : Option Nat
  deriving DecidableEq

variable {B : Type} [DecidableEq B]

def agrees (e : Expected B) (a b field : Receipt B) : Bool :=
  decide (e.measurement ≠ e.verification ∧
    a.execution = e.measurement ∧ b.execution = e.verification ∧
    a.binding = e.binding ∧ b.binding = e.binding ∧ field = a)

def accept (policy : Policy) (e : Expected B) (a b field : Receipt B) : Bool :=
  if agrees e a b field then decide (Valid policy e.zero a.outcome b.outcome) else false

theorem accept_iff (policy : Policy) (e : Expected B) (a b field : Receipt B) :
    accept policy e a b field = true ↔
    e.measurement ≠ e.verification ∧ a.execution = e.measurement ∧
    b.execution = e.verification ∧ a.binding = e.binding ∧ b.binding = e.binding ∧
    field = a ∧ Valid policy e.zero a.outcome b.outcome := by
  simp [accept, agrees, and_assoc]

theorem two_wrong_rejected (policy : Policy) (e : Expected B) (a b field : Receipt B)
    (same : a.binding = b.binding) (wrong : b.binding ≠ e.binding) :
    accept policy e a b field = false := by
  simp [accept, agrees, same, wrong]

private def word (j : Wire.Json) : Except String (Option Nat) := do
  if j.isNull then return none
  return some (← j.getNat?)

private def pair (j : Wire.Json) : Except String Pair := do
  let [z,x,y] ← Wire.items j | throw "pair"
  let flag ← z.getNat?
  unless flag ≤ 1 do throw "domain"
  return (flag == 1, ← word x, ← word y)

/-- The plan chooses the comparison policy. Compare the whole batch once. -/
def verify (mode version raw : String) : Except String Unit := do
  unless version == "binary64/v1" do throw "version"
  let policy ← match mode with
    | "bitwise" => pure Policy.bits
    | "absolute" => pure Policy.absolute
    | "attribution" => pure Policy.attribution
    | _ => throw "comparison policy"
  let ps ← Wire.many pair (← Wire.parse raw)
  unless compareAll policy ps do throw "invalid outcomes"

end Diagnostic
#print axioms Diagnostic.repeat_eq
#print axioms Diagnostic.replacement_iff
#print axioms Diagnostic.compareAll_iff

#print axioms Diagnostic.compare_representatives_iff
#print axioms Diagnostic.first_iff
#print axioms Diagnostic.accept_iff
#print axioms Diagnostic.two_wrong_rejected
