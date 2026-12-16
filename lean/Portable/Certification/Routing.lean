import Portable.Certification.Interface

namespace Portable.Certification.Routing
open Interface

inductive Reason where
  | unsupported_operation | unsupported_option | unsupported_dtype | unsupported_shape
  | unsupported_control_flow | unsupported_effect | mixed_frameworks | unavailable_adapter
  | unavailable_source | unbound_inputs
  deriving DecidableEq, Repr

structure Call where
  callable : Nat
  arguments : List Nat
  options : List (String × Nat)
  framework : String
  lifecycle : Convention
  limits : List (Reason × String)
  bound : Bool
  valid : Bool

inductive Decision where
  | reject
  | portable
  | native (reason : Reason) (operation : String)
  deriving DecidableEq, Repr

def classify (c : Call) : Decision :=
  if !c.valid then .reject else
  match c.limits with
  | (r,op) :: _ => .native r op
  | [] => if c.bound then .portable else .native .unbound_inputs ""

theorem classify_iff (c : Call) (r : Reason) (op : String) :
    classify c = .native r op ↔ c.valid = true ∧
      ((∃ tail, c.limits = (r,op) :: tail) ∨
      (c.limits = [] ∧ c.bound = false ∧ r = .unbound_inputs ∧ op = "")) := by
  cases hv : c.valid <;> cases hl : c.limits with
  | nil => cases hb : c.bound <;> simp [classify, hv, hl, hb] <;> grind
  | cons a t => obtain ⟨x,y⟩ := a; simp [classify, hv, hl]

abbrev Runtime := Nat → Call → Nat × Outcome
abbrev Event := Call × Reason × String × Outcome

/-- Dispatch a complete invocation. Only the native arm can enter Python.
The next scheduled invocation sees the original effects, including on error. -/
def dispatch (runtime : Runtime) (s : Nat) (c : Call) : Nat × List Event :=
  match classify c with
  | .native r op =>
    let answer := runtime s c
    (answer.1, [(c,r,op,answer.2)])
  | _ => (s,[])

def schedule (runtime : Runtime) (s : Nat) : List Call → Nat × List Event
  | [] => (s,[])
  | c :: cs =>
    let first := dispatch runtime s c
    let rest := schedule runtime first.1 cs
    (rest.1, first.2 ++ rest.2)

theorem native_once (runtime : Runtime) (s : Nat) (c : Call) (cs : List Call) :
    (∀ r op, classify c = .native r op →
      schedule runtime s (c :: cs) =
        let answer := runtime s c
        let rest := schedule runtime answer.1 cs
        (rest.1,(c,r,op,answer.2) :: rest.2)) ∧
    ((classify c = .reject ∨ classify c = .portable) →
      schedule runtime s (c :: cs) = schedule runtime s cs) ∧
    (c :: cs).map classify = classify c :: cs.map classify := by
  refine ⟨?_, ?_, rfl⟩
  · intro r op h
    simp [schedule, dispatch, h]
  · rintro (h|h) <;> simp [schedule, dispatch, h]

theorem event_count (runtime : Runtime) (s : Nat) (cs : List Call) :
    (schedule runtime s cs).2.length =
      (cs.filter fun c => match classify c with | .native .. => true | _ => false).length := by
  induction cs generalizing s with
  | nil => rfl
  | cons c cs ih =>
    cases h : classify c <;> simp [schedule, dispatch, h, ih, List.filter, Nat.add_comm]

/-- Even identical scheduled calls have separate events in the original order. -/
theorem event_order (runtime : Runtime) (s : Nat) (cs : List Call) :
    (schedule runtime s cs).2.map Prod.fst =
      cs.filter fun c => match classify c with | .native .. => true | _ => false := by
  induction cs generalizing s with
  | nil => rfl
  | cons c cs ih =>
    cases h : classify c <;> simp [schedule, dispatch, h, ih, List.filter]

theorem portable_iff (c : Call) : classify c = .portable ↔
    c.valid = true ∧ c.limits = [] ∧ c.bound = true := by
  cases hv : c.valid <;> cases hl : c.limits <;> cases hb : c.bound <;>
    simp [classify, hv, hl, hb]

theorem rejection_iff (c : Call) : classify c = .reject ↔ c.valid = false := by
  cases hv : c.valid <;> cases hl : c.limits <;> cases hb : c.bound <;>
    simp [classify, hv, hl, hb]

def entropy : Call := ⟨1,[2],[],"PyTorch",.array,[(.unsupported_operation,"torch.log")],false,true⟩

theorem routing_boundaries :
    classify entropy = .native .unsupported_operation "torch.log" ∧
    classify { entropy with valid := false } = .reject ∧
    classify { entropy with limits := [] } = .native .unbound_inputs "" ∧
    classify { entropy with limits := [], bound := true } = .portable := by decide
def failing : Runtime := fun s c => (s+1, ⟨.error "native failure", [], c.arguments⟩)

theorem repeated_failure :
    let other := { entropy with limits := [], bound := true }
    let events := schedule failing 0 [entropy,other,entropy]
    events.1 = 2 ∧ events.2.map (fun e => e.2.2.2.effects) = [[2],[2]] ∧
    events.2.map (fun e => e.2.2.2.result) = [.error "native failure", .error "native failure"] := by
  exact ⟨rfl,rfl,rfl⟩
end Portable.Certification.Routing
