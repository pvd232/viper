import Artifact.Core

/-!
# One request against one source

A role is a parameter name. A key selects a source value. Two distinct
roles may select the same key, but a role cannot occur twice. The caller
supplies the expected scope separately from what the worker reports.

This file checks the list of arguments for one call. Diagnostic.Batch
checks a sequence of authorized executions of a plan.
-/
namespace Artifact

/-- Observations carry their actual role, key, and the value delivered. -/
structure Observation (K V : Type) where
  /-- Name of the consuming parameter. -/
  role : String
  /-- Local key within the named source. -/
  key : K
  /-- Exact value to check. -/
  value : V

namespace Checker
variable {A K V W P : Type} (c : Checker A K V W)

/-- Match the source, expected scope, reported scope and complete ordered
    role assignment. P can be any independently established provenance type. -/
def Bound (source expected observed : P) (request : List (String × K))
    (xs : List (Observation K V)) : Prop :=
  source = expected ∧ observed = expected ∧ request ≠ [] ∧
  (request.map Prod.fst).Nodup ∧ xs.map (fun x => (x.role, x.key)) = request

/-- The batch specification separates binding from per-value truth. -/
def SupportedBatch (a : A) (source expected observed : P)
    (request : List (String × K)) (xs : List (Observation K V)) : Prop :=
  Bound source expected observed request xs ∧ ∀ x ∈ xs, c.spec a x.key x.value

/-- Run the per-value checker against every original witness. -/
def values (a : A) (pairs : List (Observation K V × W)) : Bool :=
  pairs.all fun (x,w) => c.hit a x.key x.value w

/-- Existence of certificates for exactly these observations is equivalent
    to pointwise agreement with the semantic relation. -/
theorem values_iff (a : A) (xs : List (Observation K V)) :
    (∃ pairs, pairs.map Prod.fst = xs ∧ c.values a pairs = true) ↔
    ∀ x ∈ xs, c.spec a x.key x.value := by
  constructor
  · rintro ⟨pairs, rfl, ok⟩ x hx
    obtain ⟨⟨y,w⟩, hy, eq⟩ := List.mem_map.mp hx
    change y = x at eq
    subst y
    exact (c.hit_iff a _ _).mp ⟨w, List.all_eq_true.mp ok _ hy⟩
  · induction xs with
    | nil => exact fun _ => ⟨[], rfl, rfl⟩
    | cons x xs ih =>
      intro good
      obtain ⟨w, hw⟩ := (c.hit_iff a _ _).mpr (good x (by simp))
      obtain ⟨ps, hp, hv⟩ := ih (fun y hy => good y (by simp [hy]))
      refine ⟨(x, w) :: ps, by simp [hp], ?_⟩
      exact Bool.and_eq_true_iff.mpr ⟨hw, hv⟩

variable [DecidableEq P] [DecidableEq K]

/-- Executable binding check with no sorting or role deduplication. -/
def bindings (source expected observed : P) (request : List (String × K))
    (xs : List (Observation K V)) : Bool :=
  decide (source = expected) && decide (observed = expected) &&
  decide (request ≠ []) && decide (request.map Prod.fst).Nodup &&
  decide (xs.map (fun x => (x.role, x.key)) = request)

/-- Translate the Boolean test once. Both soundness and completeness
use the same binding rule, including order and role uniqueness. -/
theorem bindings_iff (source expected observed : P)
    (request : List (String × K)) (xs : List (Observation K V)) :
    bindings source expected observed request xs = true ↔
      Bound source expected observed request xs := by
  simp only [bindings, Bool.and_eq_true, decide_eq_true_eq, Bound, and_assoc]

/-- The same operation called by the executable after typed decoding. -/
def batch (a : A) (source expected observed : P)
    (request : List (String × K)) (pairs : List (Observation K V × W)) : Bool :=
  bindings source expected observed request (pairs.map Prod.fst) && c.values a pairs

/-- A successful batch validates every supplied witness, including its
    exact position when the checker uses a positional certificate. -/
theorem batch_sound {a : A} {src req obs : P} {keys : List (String × K)}
    {pairs : List (Observation K V × W)} (h : c.batch a src req obs keys pairs = true) :
    Bound src req obs keys (pairs.map Prod.fst) ∧
    ∀ x w, (x,w) ∈ pairs → c.hit a x.key x.value w = true := by
  obtain ⟨hb,hv⟩ := Bool.and_eq_true_iff.mp h
  constructor
  · exact (bindings_iff src req obs keys (pairs.map Prod.fst)).mp hb
  · intro x w mem
    exact List.all_eq_true.mp hv (x, w) mem

/-- Whole-batch soundness and certificate completeness. Replacing the list
    by a permutation, dropping an item, or changing the scope changes the claim. -/
theorem batch_iff (a : A) (source expected observed : P)
    (request : List (String × K)) (xs : List (Observation K V)) :
    (∃ pairs, pairs.map Prod.fst = xs ∧ c.batch a source expected observed request pairs = true) ↔
    c.SupportedBatch a source expected observed request xs := by
  unfold SupportedBatch
  rw [← c.values_iff]
  have hb := bindings_iff source expected observed request xs
  constructor
  · rintro ⟨ps, h, hp⟩
    obtain ⟨hk, hv⟩ := Bool.and_eq_true_iff.mp hp
    rw [h] at hk
    exact ⟨hb.mp hk, ps, h, hv⟩
  · rintro ⟨hk, ps, h, hv⟩
    exact ⟨ps, h, Bool.and_eq_true_iff.mpr ⟨by rw [h]; exact hb.mpr hk, hv⟩⟩

end Checker
end Artifact

namespace Artifact.Checker
variable {A K V W P : Type} {c : Checker A K V W} {a : A}

/-- Fixed role and key sequences determine the values of supported observations. -/
private theorem functional (xs ys : List (Observation K V))
    (e : xs.map (fun x => (x.role,x.key)) = ys.map (fun y => (y.role,y.key)))
    (l : ∀ x ∈ xs, c.spec a x.key x.value)
    (r : ∀ y ∈ ys, c.spec a y.key y.value) :
    xs = ys := by
  induction xs generalizing ys with
  | nil => simpa using e
  | cons x xs ih =>
    cases ys with
    | nil => simp at e
    | cons y ys =>
      obtain ⟨xr,xk,xv⟩ := x
      obtain ⟨yr,yk,yv⟩ := y
      simp only [List.map_cons, List.cons.injEq, Prod.mk.injEq] at e
      obtain ⟨⟨rfl,rfl⟩, t⟩ := e
      have hv : xv = yv := c.unique a xk xv yv
        (l ⟨xr,xk,xv⟩ (List.mem_cons_self)) (r ⟨xr,xk,yv⟩ (List.mem_cons_self))
      have ht := ih ys t (fun z h => l z (List.mem_cons_of_mem _ h))
        (fun z h => r z (List.mem_cons_of_mem _ h))
      rw [hv, ht]

/-- Independent validation against one source and one plan forces identical
    ordered observations. A witness or occurrence may still differ. -/
theorem agree [DecidableEq K] [DecidableEq P]
    {src req obs₁ obs₂ : P} {ks : List (String × K)}
    {xs ys : List (Observation K V × W)}
    (hl : c.batch a src req obs₁ ks xs = true)
    (hr : c.batch a src req obs₂ ks ys = true) :
    xs.map Prod.fst = ys.map Prod.fst := by
  obtain ⟨⟨_,_,_,_,lx⟩,lv⟩ :=
    (c.batch_iff a src req obs₁ ks (xs.map Prod.fst)).mp ⟨xs,rfl,hl⟩
  obtain ⟨⟨_,_,_,_,rx⟩,rv⟩ :=
    (c.batch_iff a src req obs₂ ks (ys.map Prod.fst)).mp ⟨ys,rfl,hr⟩
  exact functional _ _ (lx.trans rx.symm) lv rv

end Artifact.Checker
