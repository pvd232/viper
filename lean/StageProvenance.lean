/-! Same-attempt dependencies. R stands for the complete immutable StageResultRef.
    Python supplies authenticated receipts and checks each stage's outputs against
    its frozen declaration. Stored pointers and payload bytes have separate checks. -/
namespace StageProvenance

/-- RunPlan admits unique stage names. A failed attempt may stop at any prefix. -/
def order (plan done : List String) (complete : Bool) : Bool :=
  decide (plan.Nodup ∧ done = plan.take done.length ∧ (complete → done = plan))

theorem order_iff (plan done : List String) (complete : Bool) :
    order plan done complete = true ↔
    plan.Nodup ∧ done <+: plan ∧ (complete → done = plan) := by
  simp only [order, decide_eq_true_eq, List.prefix_iff_eq_take]

structure Stage (R : Type) where
  name : String
  receipt : R
  outputs : List String

variable {R : Type} [DecidableEq R]

/-- Check a future input against the completed prefix preceding its consumer.
    The stage name and output come from the plan, the remaining values from
    the resolved input. A stored pointer would select a different input kind. -/
def consumes (done : List (Stage R)) (consumer : Nat) (producer output : String)
    (actual : R) (selected : String) (pointer : Bool) : Bool :=
  decide (consumer < done.length ∧ pointer = false ∧ selected = output) &&
    (done.take consumer).any fun s =>
      decide (s.name = producer ∧ s.receipt = actual ∧ output ∈ s.outputs)

/-- Accepted edges witness strictly earlier positions in the original sequence. -/
theorem consumes_iff (done : List (Stage R)) (consumer : Nat) (producer output : String)
    (actual : R) (selected : String) (pointer : Bool) :
    consumes done consumer producer output actual selected pointer = true ↔
    consumer < done.length ∧ pointer = false ∧ selected = output ∧
    ∃ s i, i < consumer ∧ done[i]? = some s ∧
      s.name = producer ∧ s.receipt = actual ∧ output ∈ s.outputs := by
  simp only [consumes, Bool.and_eq_true, decide_eq_true_eq, List.any_eq_true, and_assoc]
  have earlier (s : Stage R) :
      s ∈ done.take consumer ↔ ∃ i, i < consumer ∧ done[i]? = some s := by
    simp only [List.mem_iff_getElem?, List.getElem?_take]
    apply exists_congr
    intro i
    by_cases h : i < consumer <;> simp [h]
  simp only [earlier, ← exists_and_right, and_assoc]

omit [DecidableEq R] in
/-- Under the order check, a dictionary keyed by stage name can only point to
    one position. Even identical artifact bytes cannot substitute another stage. -/
theorem producer_unique {plan : List String} {done : List (Stage R)} {complete : Bool}
    (valid : order plan (done.map Stage.name) complete = true)
    {i j : Nat} {a b : Stage R} (hi : done[i]? = some a) (hj : done[j]? = some b)
    (same : a.name = b.name) : i = j := by
  obtain ⟨unique, pre, _⟩ := (order_iff ..).mp valid
  obtain ⟨bound, _⟩ := List.getElem?_eq_some_iff.mp hi
  apply ((pre.sublist.nodup unique).getElem?_inj (i := i) (by simpa using bound)).mp
  simp [List.getElem?_map, hi, hj, same]

/-! ## Separate stage completion from function invocation

A download and a reused stage can each complete without a local Python
call. Conversely, a failed attempt can have started its next call without
recording completion. Comparing the two list lengths would lose both cases.
-/

/-- Only actually executed computations require a local invocation receipt. -/
inductive Completion where
  | executed (owner : String)
  | reused
  | download

def required (done : List Completion) : List String :=
  done.filterMap fun
    | .executed owner => some owner
    | .reused | .download => none

/-- After order and identity checks, labels denote authenticated invocation
    owners. In the plan, a download has no workspace invocation. The optional
    next stage uses the full completed count, including downloads and reuse. -/
def invocations (plan : List (Option String)) (done : List Completion)
    (actual : List String) : Bool :=
  decide ((required done).length ≤ actual.length ∧
    actual <+: required done ++ plan[done.length]?.join.toList)

theorem invocations_iff (plan : List (Option String)) (done : List Completion)
    (actual : List String) :
    invocations plan done actual = true ↔
    actual = required done ∨
      ∃ owner, plan[done.length]?.join = some owner ∧ actual = required done ++ [owner] := by
  rw [invocations, decide_eq_true_eq]
  generalize required done = fixed
  cases plan[done.length]?.join with
  | none =>
    simp only [Option.toList_none, List.append_nil]
    exact ⟨fun ⟨h,p⟩ => .inl (p.eq_of_length_le h), by
      rintro (rfl | ⟨_,h,_⟩) <;> simp_all⟩
  | some owner =>
    simp only [Option.toList_some, Option.some.injEq]
    constructor
    · rintro ⟨h,p⟩
      by_cases eq : fixed.length = actual.length
      · left
        rw [List.prefix_iff_eq_take, ← eq] at p
        simpa using p
      · exact .inr ⟨owner, rfl, p.eq_of_length_le (by simp; omega)⟩
    · rintro (rfl | ⟨_, rfl, rfl⟩) <;> simp

example : invocations [none, some "fit", some "eval"] [.download, .reused] ["eval"] = true :=
  by decide
example : invocations [none, some "fit"] [.download, .reused] ["fit"] = false := by decide

/-- Nonempty result streams carry the identity of their original attempt. -/
theorem different_attempt_results {Ref Scope : Type}
    (owner : Ref → Scope)
    {a b : Scope} {xs ys : List Ref}
    (ha : ∀ r ∈ xs, owner r = a)
    (hb : ∀ r ∈ ys, owner r = b)
    (different : a ≠ b)
    (present : xs ≠ []) :
    xs ≠ ys := by
  rintro rfl
  cases xs with
  | nil => exact present rfl
  | cons r _ =>
    exact different (
      (ha r (by simp)).symm.trans (hb r (by simp))
    )

/-- Each pair is a direct producer and consumer of attempt-local results. -/
def requiresExecution
    (edges : List (String × String))
    (stage : String) : Bool :=
  edges.any fun (p, c) => p == stage || c == stage

theorem requiresExecution_iff
    (edges : List (String × String))
    (stage : String) :
    requiresExecution edges stage = true ↔
      ∃ p c, (p, c) ∈ edges ∧
        (p = stage ∨ c = stage) := by
  simp [requiresExecution, List.any_eq_true, Prod.exists]

/-- Python numbers stages locally in blocks of 64. In each block bit i
    represents the same stage in both endpoint sets. Combining them selects
    both ends of every result dependency, including edges across blocks. -/
@[export viper_required_mask_v1]
def requiredMask (producers consumers : UInt64) : UInt64 :=
  producers ||| consumers

/-- If bit i records this stage's two roles, the native result
    agrees with the graph specification for that stage. -/
theorem requiredMask_correct
    (edges : List (String × String)) (stage : String)
    (producers consumers : UInt64) (i : Nat)
    (hp : producers.toNat.testBit i = true ↔ ∃ c, (stage, c) ∈ edges)
    (hc : consumers.toNat.testBit i = true ↔ ∃ p, (p, stage) ∈ edges) :
    (requiredMask producers consumers).toNat.testBit i =
      requiresExecution edges stage := by
  -- Expand one output bit into its producer and consumer predicates.
  rw [Bool.eq_iff_iff, requiredMask, UInt64.toNat_or, Nat.testBit_or,
      Bool.or_eq_true, hp, hc, requiresExecution_iff]
  -- Convert between endpoint membership and a witness edge in either direction.
  constructor
  · rintro (⟨c, h⟩ | ⟨p, h⟩)
    · exact ⟨stage, c, h, Or.inl rfl⟩
    · exact ⟨p, stage, h, Or.inr rfl⟩
  · rintro ⟨p, c, h, rfl | rfl⟩
    · exact Or.inl ⟨c, h⟩
    · exact Or.inr ⟨p, h⟩

end StageProvenance
