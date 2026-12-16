import Artifact

/-! A model of a single synchronous entry. The argument is distinct from
    its observable value. The entry function has no second argument channel.
    All data here are immutable Lean values. Python must preserve the
    identity and contents of each slot until the actual invocation. -/
namespace Delivery
open Artifact

variable {A K V W P X : Type}

/-- A trusted selector binds its witness and actual key to one argument. -/
structure Slot (K W X : Type) where
  role : String
  key : K
  witness : W
  arg : X

/-- Observe the actual argument without consulting an expected lookup. -/
def evidence (view : X → V) (s : Slot K W X) : Observation K V × W :=
  (⟨s.role,s.key,view s.arg⟩, s.witness)

/-- Signature-specific joint rules, independent of the resolution checker. -/
structure Signature (K V : Type) where
  names : List String
  joint : List (Observation K V) → Prop
  test : List (Observation K V) → Bool
  correct : ∀ xs, test xs = true ↔ joint xs

/-- A typed, admitted invocation. P is the source scope. The trusted plan
    supplies the callable's real parameter names and the ordered request. -/
structure Call (A K V W P X : Type) where
  checker : Checker A K V W
  source : A
  actualScope : P
  plannedScope : P
  reportedScope : P
  request : List (String × K)
  signature : Signature K V
  view : X → V

namespace Call
variable (p : Call A K V W P X)

/-- The observation sequence must satisfy both the positional and joint rules. -/
def Eligible (xs : List (Observation K V)) : Prop :=
  xs.map Observation.role = p.signature.names ∧ p.signature.joint xs

/-- A request is checked using the witnesses actually supplied. -/
def observed (ss : List (Slot K W X)) := ss.map (evidence p.view)

/-- Read an entry through the metadata of each corresponding slot. Length
    equality is independently guaranteed by the entry theorem. -/
def atEntry (ss : List (Slot K W X)) (args : List X) : List (Observation K V × W) :=
  (ss.zip args).map fun (s,x) => (⟨s.role,s.key,p.view x⟩,s.witness)

theorem atEntry_projection (ss : List (Slot K W X)) :
    p.atEntry ss (ss.map Slot.arg) = p.observed ss := by
  induction ss with
  | nil => rfl
  | cons s ss ih =>
    unfold atEntry observed at *
    simp only [List.map_cons, List.zip_cons_cons, ih]
    rfl

/-- A partial codec only needs to represent source-supported values.
    Carry every actual witness through preparation without changing its key. -/
private theorem represent (ps : List (Observation K V × W))
    (ready : ∀ z ∈ ps, ∃ arg, p.view arg = z.1.value) :
    ∃ ss, p.observed ss = ps := by
  induction ps with
  | nil => exact ⟨[], rfl⟩
  | cons z ps ih =>
    obtain ⟨x,hx⟩ := ready z List.mem_cons_self
    obtain ⟨ss,hs⟩ := ih (fun y h => ready y (List.mem_cons_of_mem _ h))
    refine ⟨⟨z.1.role,z.1.key,z.2,x⟩ :: ss, ?_⟩
    unfold observed at *
    simp only [List.map_cons, hs, evidence, hx]

variable [DecidableEq P] [DecidableEq K]

/-- Reuse the v2 batch verifier, including its ordered role and scope checks. -/
def checked (ps : List (Observation K V × W)) : Bool :=
  p.checker.batch p.source p.actualScope p.plannedScope p.reportedScope p.request ps

/-- The modeled entry event is the actual ordered list of arguments. -/
def entry (ss : List (Slot K W X)) : Option (List X) :=
  let ps := p.observed ss
  let xs := ps.map Prod.fst
  if p.checked ps && decide (xs.map Observation.role = p.signature.names) &&
      p.signature.test xs then some (ss.map Slot.arg) else none

/-- Necessary and sufficient conditions for this exact event. -/
theorem entry_iff (ss : List (Slot K W X)) (args : List X) :
    p.entry ss = some args ↔
      p.checked (p.observed ss) = true ∧ p.Eligible ((p.observed ss).map Prod.fst) ∧
      args = ss.map Slot.arg := by
  unfold entry Eligible
  dsimp only
  split
  · rename_i yes
    simp only [Bool.and_eq_true, decide_eq_true_eq, p.signature.correct, and_assoc] at yes
    simp only [yes.1, yes.2.1, yes.2.2, true_and, Option.some.injEq]
    exact eq_comm
  · rename_i no
    simp only [Bool.and_eq_true, decide_eq_true_eq, p.signature.correct, and_assoc] at no
    exact ⟨fun e => by contradiction, fun ⟨a,⟨b,c⟩,_⟩ => False.elim (no ⟨a,b,c⟩)⟩

/-- Any failed check excludes a modeled entry. -/
theorem rejected (ss : List (Slot K W X)) :
    p.entry ss = none ↔
      ¬ (p.checked (p.observed ss) = true ∧ p.Eligible ((p.observed ss).map Prod.fst)) := by
  constructor
  · intro no h
    have yes := (p.entry_iff ss _).mpr ⟨h.1,h.2,rfl⟩
    rw [no] at yes
    contradiction
  · intro invalid
    cases e : p.entry ss with
    | none => rfl
    | some args =>
      obtain ⟨check,eligible,_⟩ := (p.entry_iff _ _).mp e
      exact False.elim (invalid ⟨check,eligible⟩)

/-- Re-observe the arguments at the modeled entry. The result satisfies the
    independently selected relation and validates every actual witness. -/
theorem entry_sound {S : A → K → V → Prop} (implements : p.checker.Implements S)
    {ss : List (Slot K W X)} {args : List X} (h : p.entry ss = some args) :
    let ps := p.atEntry ss args
    let xs := ps.map Prod.fst
    args = ss.map Slot.arg ∧ ps = p.observed ss ∧ p.Eligible xs ∧
    p.checker.SupportedBatch p.source p.actualScope p.plannedScope p.reportedScope p.request xs ∧
    (∀ x ∈ xs, S p.source x.key x.value) ∧
    (∀ x w, (x,w) ∈ ps → p.checker.hit p.source x.key x.value w = true) := by
  obtain ⟨hb, joint, rfl⟩ := (p.entry_iff _ _).mp h
  dsimp only
  rw [p.atEntry_projection]
  unfold checked at hb
  have good := (p.checker.batch_iff _ _ _ _ _ _).mp ⟨_, rfl, hb⟩
  exact ⟨rfl, rfl, joint, good, fun x hx => (implements _ _ _).mp (good.2 x hx),
    (p.checker.batch_sound hb).2⟩

/-- Supported observations can enter with suitable witnesses. The codec needs
    a faithful realization only on the support of this source. -/
theorem preparable
    (roundtrip : ∀ k v, p.checker.spec p.source k v → ∃ arg, p.view arg = v)
    {xs : List (Observation K V)} (eligible : p.Eligible xs)
    (ok : p.checker.SupportedBatch p.source p.actualScope p.plannedScope p.reportedScope
      p.request xs) :
    ∃ ss, (p.observed ss).map Prod.fst = xs ∧ p.entry ss = some (ss.map Slot.arg) := by
  obtain ⟨ps, eq, hb⟩ := (p.checker.batch_iff _ _ _ _ _ _).mpr ok
  have ready : ∀ z ∈ ps, ∃ arg, p.view arg = z.1.value := by
    intro z hz
    have mem : z.1 ∈ xs := eq ▸ List.mem_map_of_mem hz
    exact roundtrip _ _ (ok.2 z.1 mem)
  obtain ⟨ss, same⟩ := p.represent ps ready
  refine ⟨ss, by rw [same,eq], (p.entry_iff _ _).mpr ?_⟩
  rw [same,eq]
  exact ⟨hb,eligible,rfl⟩

end Call
end Delivery
