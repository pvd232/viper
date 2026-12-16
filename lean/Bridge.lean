import Delivery
import WireProof

/-!
# When does a wire check justify a function call?

Read the premises of entry_iff_wire as a checklist for the host. The
three decoded scopes must describe this call. The decoded keys and
observations must describe these exact slots, including order.

Only then can the proof replace the executable wire check with the
typed membership predicate. The joint argument rule and the projection
of slots to actual arguments remain separate obligations.
-/
namespace Delivery.Call
open Artifact Wire

variable {A K V W X : Type} [DecidableEq K]

/-- Under explicit decoding correspondence the implemented v2 batch test
    is precisely the membership check in the entry theorem. The joint rule
    and argument projection are separate, mandatory conditions. -/
theorem entry_iff_wire (p : Call A K V W Scope X) (ss : List (Slot K W X)) (args : List X)
    (key : Read K) (value : Read V) (witness : Read W) (i : Input)
    (domain : Option (Domain (p.checker.spec p.source)))
    (src : i.source.1 = p.actualScope) (req : i.request.1 = p.plannedScope)
    (obs : i.observed.1 = p.reportedScope)
    (keys : many (pair label key) i.request.2 = .ok p.request)
    (pairs : many (observation key value witness) i.observed.2 = .ok (p.observed ss)) :
    p.entry ss = some args ↔
    run p.checker p.source key value witness i false domain = .ok () ∧
    p.Eligible ((p.observed ss).map Prod.fst) ∧ args = ss.map Slot.arg := by
  rw [p.entry_iff]
  have bridge : run p.checker p.source key value witness i false domain = .ok () ↔
      p.checked (p.observed ss) = true := by
    unfold run checked
    rw [keys, pairs]
    simp only [src,req,obs,bind,Except.bind]
    cases h : p.checker.batch p.source p.actualScope p.plannedScope p.reportedScope
        p.request (p.observed ss)
    · constructor <;> intro h' <;> contradiction
    · exact ⟨fun _ => rfl, fun _ => rfl⟩
  rw [bridge]
end Delivery.Call
