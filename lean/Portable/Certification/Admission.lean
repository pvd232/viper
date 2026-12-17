import Portable.Certification.Frontends
import Portable.Certification.Routing

/-! Admission is a statement about the order of runtime observations.
Python provides the resolved identities, source analysis and capability
limits. The probe represents a single invocation of the selected adapter. -/
namespace Portable.Certification.Translation
open Portable.Certification.Routing (classify Decision)

structure Guard where
  code : String
  globals : List String
  signature : List String
  bindings : List String
  specialization : String
  deriving DecidableEq

structure Entry where
  call : Routing.Call
  frozen : Guard
  actual : Guard
  pureBody : Bool

def ready (e : Entry) (p : Program) : Bool :=
  decide (e.frozen = e.actual ∧ e.pureBody = true ∧
    e.actual.specialization = p.specialization ∧ e.call.framework = p.framework ∧
    e.actual.signature = p.inputs.map Prod.fst ∧
    p.framework ∈ ["PyTorch", "NumPy", "JAX"])

/-- The classifier receives purity and capability misses as limits.
Conflicts with a claimed portable decision must reject. -/
def enter (e : Entry) (p : Program) (b : Bindings) (fs : Fields)
    (probe : Program → Trace) : Decision × List Trace :=
  match classify e.call with
  | .reject => (.reject, [])
  | .native reason op => (.native reason op, [])
  | .portable =>
    if ready e p then
      let t := probe p
      (if validate p b t fs then .portable else .reject, [t])
    else (.reject, [])

theorem admission_before_capture (e : Entry) (p : Program) (b : Bindings)
    (fs : Fields) (probe : Program → Trace) :
    ((enter e p b fs probe).2 ≠ [] ↔
      e.call.valid = true ∧ e.call.limits = [] ∧ e.call.bound = true ∧
      e.frozen = e.actual ∧ e.pureBody = true ∧
      e.actual.specialization = p.specialization ∧ e.call.framework = p.framework ∧
      e.actual.signature = p.inputs.map Prod.fst ∧
      p.framework ∈ ["PyTorch", "NumPy", "JAX"]) ∧
    (∀ reason op, classify e.call = .native reason op →
      enter e p b fs probe = (.native reason op, [])) ∧
    ((enter e p b fs probe).1 = .portable →
      (enter e p b fs probe).2 = [probe p] ∧ validate p b (probe p) fs = true ∧
      ∀ i, i < p.inputs.length + p.calls.length → ReachesOutput p i) ∧
    ((enter e p b fs probe).2 ≠ [] → validate p b (probe p) fs = false →
      (enter e p b fs probe).1 = .reject) := by
  have observed : (enter e p b fs probe).2 ≠ [] ↔
      classify e.call = .portable ∧ ready e p = true := by
    cases h : classify e.call <;> cases r : ready e p <;> simp [enter, h, r]
  refine ⟨?_, ?_, ?_, ?_⟩
  · rw [observed, Routing.portable_iff]
    simp only [ready, decide_eq_true_eq, and_assoc]
  · intro r op h
    simp [enter, h]
  · intro ok
    cases h : classify e.call <;> simp [enter, h] at ok
    cases r : ready e p <;> cases v : validate p b (probe p) fs <;> simp [r, v] at ok
    have accepted := v
    simp only [validate, Bool.and_eq_true] at accepted
    exact ⟨by simp [enter,h,r], rfl, all_occurrences p b fs accepted.2⟩
  · intro ran failed
    obtain ⟨h,r⟩ := observed.mp ran
    simp [enter,h,r,failed]

end Portable.Certification.Translation
