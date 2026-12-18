import Portable.Certification.Sharing

/-! Reusing a successful projected discovery under an unchanged admission.
The concrete guard must imply equality of the decoded request and scope. -/
namespace Portable.Certification.Reuse

open Sharing

/-- One admission binds the worker, original projections and ordered fields.
The stamp includes the execution, authorization and checker observation. -/
structure Input where
  worker : Nat
  stamp : List String
  calls : List CallProjection
  fields : Fields

abbrev Graph := List (Occ × ((String × String × String × String × String) × Nat × Nat))

def fresh (hash : Tree P.Key → Nat) (x : Input) :=
  discoverProjected hash x.calls x.fields

/-- Admit only a graph that was discovered from this very request. -/
structure Held (hash : Tree P.Key → Nat) where
  input : Input
  graph : Graph
  verified : fresh hash input = .ok graph

variable {hash : Tree P.Key → Nat}

/-- Operational guard. Its host implementation can conservatively refuse reuse. -/
def reuse (h : Held hash) (live same : Bool) : Option Graph :=
  if live && same then some h.graph else none

/-- A successful guarded read agrees with fresh discovery, with the same
ordered occurrences. The host equality guard need only be sound. -/
theorem reuse_exact (h : Held hash) (now : Input) (live same : Bool)
    (sound : same = true → now = h.input) (g : Graph)
    (ok : reuse h live same = some g) :
    live = true ∧ now = h.input ∧ fresh hash now = .ok g ∧
    g.map Prod.fst = occurrences now.fields := by
  cases live <;> cases same <;> simp [reuse] at ok
  have eq := sound rfl
  subst now
  subst g
  have good := (projected_success_iff hash h.input.calls h.input.fields h.graph).mp h.verified
  have order := discovery_complete hash (projectedEnv h.input.calls) h.input.fields
  rw [good.2, Option.map_some] at order
  refine ⟨rfl, rfl, h.verified, ?_⟩
  split at order
  · exact Option.some.inj order
  · contradiction

/-- Changed scope, checker, ordered bindings or call contents preclude a hit. -/
theorem reject_changed (h : Held hash) (now : Input) (live same : Bool)
    (sound : same = true → now = h.input) (bad : live = false ∨ now ≠ h.input) :
    reuse h live same = none := by
  cases live <;> cases same <;> simp_all [reuse]

/-- Apply any partial evaluator again. Its failure is preserved as well. -/
theorem run_again {α : Type} (f : Graph → Option α) (h : Held hash)
    (now : Input) (live same : Bool) (sound : same = true → now = h.input)
    (ok : live && same) :
    (reuse h live same).bind f = (fresh hash now).toOption.bind f := by
  obtain ⟨l,s⟩ := Bool.and_eq_true_iff.mp ok
  rw [sound s, h.verified]
  simp [reuse,l,s,Except.toOption]

/-- IDs refer to retained objects inside one worker. The immutable leaf store
is fixed for the lifetime of the snapshot. Record edges include the type tag
and each field reference, and files include path, device, inode and both clocks. -/
structure Snapshot where
  process : Nat
  thread : Nat
  token : Nat
  root : Nat
  records : List (Nat × Nat × List Nat)
  files : List (String × Nat × Nat × Nat × Nat)
  deriving DecidableEq

def guarded (saved entry exit : Snapshot) (live : Bool) :=
  live && decide (entry = saved) && decide (exit = saved)

/-- Checking the retained record graph on both sides of execution is sufficient
for the same decoded interpretation at each endpoint, for any fixed leaf store. -/
theorem endpoints (decode : Snapshot → Input) (saved entry exit : Snapshot) (live : Bool)
    (ok : guarded saved entry exit live = true) :
    live = true ∧ decode entry = decode saved ∧ decode exit = decode saved := by
  simp [guarded] at ok
  obtain ⟨⟨l,rfl⟩,rfl⟩ := ok
  exact ⟨l,rfl,rfl⟩

/-- With this guard, the exact fresh projected graph and all its ordered
occurrences are available at delivery. No injective hash assumption is needed. -/
theorem delivery (h : Held hash) (decode : Snapshot → Input)
    (saved entry exit : Snapshot) (live : Bool) (bound : decode saved = h.input)
    (ok : guarded saved entry exit live = true) :
    fresh hash (decode exit) = .ok h.graph ∧
    h.graph.map Prod.fst = occurrences (decode entry).fields := by
  obtain ⟨_,e,x⟩ := endpoints decode saved entry exit live ok
  rw [e,x,bound]
  exact (reuse_exact h h.input true true (fun _ => rfl) h.graph rfl).2.2

/-- Only the projection fact is retained. Its type fixes all checked sources,
ordered role selections, pins and replies. It carries no result or graph. -/
structure Bank where
  calls : List CallProjection
  nonempty : calls.isEmpty = false
  checked : calls.all CallProjection.accept = true

/-- Rebuild every field-dependent obligation against the fixed bank.
The scope, ordinal, role and path checks still see the new fields. -/
def derive (b : Bank) (hash : Tree P.Key → Nat) (fs : Fields) :=
  let env := projectedEnv b.calls
  if decide ((fs.map fun f => f.1.call).eraseDups = List.range b.calls.length) &&
      decide ((fs.map fun f => scope f.1).Pairwise Eq) &&
      fs.all (fun f => ordered env fs f.1.call) &&
      (records fs).all (fun r => P.bound (env r.1.call) r.2) then
    match discover hash env fs with
    | some graph => Except.ok graph
    | none => Except.error "VR-USE"
  else Except.error "VR-MAP"

/-- Every new field list, including malformed ones, gets exactly the original
discovery result or error. No theorem about a previous formula is required. -/
theorem derive_eq (b : Bank) (hash : Tree P.Key → Nat) (fs : Fields) :
    derive b hash fs = discoverProjected hash b.calls fs := by
  have yes : (!b.calls.isEmpty && b.calls.all CallProjection.accept) = true := by
    rw [b.nonempty, b.checked]
    rfl
  simp only [derive, discoverProjected, sourcesReady, yes, Bool.true_and]
  rfl

/-- A fresh receiver can select its own hash and fields. No saved graph or
claim of agreement between workers enters the independent discovery. -/
theorem new_fields (b : Bank) (hash : Tree P.Key → Nat) (fs : Fields) (g : Graph) :
    derive b hash fs = .ok g ↔ sourcesReady b.calls fs = true ∧
      discover hash (projectedEnv b.calls) fs = some g := by
  rw [derive_eq, projected_success_iff]

end Portable.Certification.Reuse
