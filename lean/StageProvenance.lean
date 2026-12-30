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

/-! ## Which stages need fresh results?

The frozen plan gives two tables. A metric belongs to its declaring stage.
An input names its consumer and, only for a stage artifact, a local source.
Repeated rows are harmless. Neither table depends on a completed attempt.
-/

structure MetricDecl (ι : Type) where
  owner : ι
  computation : Bool
  dependencies : Bool
  array : Bool
  specification : Bool

structure InputDecl (ι : Type) where
  consumer : ι
  computation : Bool
  source : Option ι

variable {ι κ : Type}

/-- Independent specification. A stored pointer has no source in this plan.
    A file-recomputed metric cannot supply a worker result occurrence. -/
def NeedsExecution (metrics : List (MetricDecl ι)) (inputs : List (InputDecl ι))
    (stage : ι) : Prop :=
  ∃ m ∈ metrics, ∃ i ∈ inputs,
    i.source = some m.owner ∧ m.computation = true ∧ i.computation = true ∧
    m.dependencies = false ∧ m.array = true ∧ m.specification = true ∧
    (stage = m.owner ∨ stage = i.consumer)

/-- The executable join. This is the only place that classifies a binding.
    The scalar arguments also let the native export avoid allocating Lean objects. -/
@[inline] def carriesResult (sameSource producer consumer dependencies array spec : Bool) :
    Bool :=
  sameSource && producer && consumer && !dependencies && array && spec

/-- Emit both endpoints of a qualifying binding. One result for each metric
    lets the runner retain exactly the streams that a worker can request. -/
def endpoints [DecidableEq ι] (m : MetricDecl ι) (i : InputDecl ι) : List ι :=
  if carriesResult (decide (i.source = some m.owner)) m.computation i.computation
      m.dependencies m.array m.specification then [m.owner, i.consumer]
  else []

/-- Indexing the declarations by owner skips unrelated metrics before the
    native call. The proof below compares this with the unrestricted relation. -/
def requiredStages [DecidableEq ι] (metrics : List (MetricDecl ι))
    (inputs : List (InputDecl ι)) : List ι :=
  inputs.flatMap fun i =>
    (metrics.filter fun m => decide (i.source = some m.owner)).flatMap fun m =>
      endpoints m i

private theorem endpoint_iff [DecidableEq ι] (m : MetricDecl ι) (i : InputDecl ι)
    (s : ι) :
    s ∈ endpoints m i ↔
      i.source = some m.owner ∧ m.computation = true ∧ i.computation = true ∧
      m.dependencies = false ∧ m.array = true ∧ m.specification = true ∧
      (s = m.owner ∨ s = i.consumer) := by
  unfold endpoints
  split <;> simp_all [carriesResult, and_assoc]

/-- Every stage we force to execute has a concrete witness in the plan. -/
theorem required_sound [DecidableEq ι] (ms : List (MetricDecl ι))
    (ins : List (InputDecl ι)) (s : ι) (h : s ∈ requiredStages ms ins) :
    NeedsExecution ms ins s := by
  simp only [requiredStages, List.mem_flatMap, List.mem_filter, endpoint_iff] at h
  obtain ⟨i, hi, m, ⟨hm, _⟩, binding⟩ := h
  exact ⟨m, hm, i, hi, binding⟩

/-- Every endpoint in the specification is selected, even if a previous
    attempt stopped before its consumer ran. -/
theorem required_complete [DecidableEq ι] (ms : List (MetricDecl ι))
    (ins : List (InputDecl ι)) (s : ι) (h : NeedsExecution ms ins s) :
    s ∈ requiredStages ms ins := by
  obtain ⟨m, hm, i, hi, binding⟩ := h
  simp only [requiredStages, List.mem_flatMap, List.mem_filter, endpoint_iff]
  exact ⟨i, hi, m, ⟨hm, decide_eq_true binding.1⟩, binding⟩

def MetricDecl.rename (f : ι → κ) (m : MetricDecl ι) : MetricDecl κ :=
  ⟨f m.owner, m.computation, m.dependencies, m.array, m.specification⟩

def InputDecl.rename (f : ι → κ) (i : InputDecl ι) : InputDecl κ :=
  ⟨f i.consumer, i.computation, i.source.map f⟩

theorem required_iff [DecidableEq ι] (ms : List (MetricDecl ι))
    (ins : List (InputDecl ι)) (s : ι) :
    s ∈ requiredStages ms ins ↔ NeedsExecution ms ins s :=
  ⟨required_sound ms ins s, required_complete ms ins s⟩

/-- Distinct stage names may receive any distinct local integer IDs. -/
theorem required_rename [DecidableEq ι] [DecidableEq κ] (f : ι → κ)
    (hf : Function.Injective f) (ms : List (MetricDecl ι))
    (ins : List (InputDecl ι)) (s : ι) :
    f s ∈ requiredStages (ms.map (MetricDecl.rename f)) (ins.map (InputDecl.rename f)) ↔
      s ∈ requiredStages ms ins := by
  have source (a : Option ι) (b : ι) : a.map f = some (f b) ↔ a = some b := by
    cases a <;> simp [hf.eq_iff]
  rw [required_iff, required_iff]
  constructor
  · rintro ⟨m, hm, i, hi, binding⟩
    obtain ⟨a, ha, rfl⟩ := List.mem_map.mp hm
    obtain ⟨b, hb, rfl⟩ := List.mem_map.mp hi
    exact ⟨a, ha, b, hb, by
      simpa only [MetricDecl.rename, InputDecl.rename, source, hf.eq_iff] using binding⟩
  · rintro ⟨m, hm, i, hi, binding⟩
    exact ⟨_, List.mem_map_of_mem hm, _, List.mem_map_of_mem hi, by
      simpa only [MetricDecl.rename, InputDecl.rename, source, hf.eq_iff] using binding⟩

/-- Zero means no local source or no emitted pair. The runner numbers real
    stages from one. The high word names the producer and the low word the consumer. -/
@[export viper_result_pair_v2]
def resultPair (owner source consumer : UInt32)
    (producerStage consumerStage dependencies array spec : Bool) : UInt64 :=
  if carriesResult (source != 0 && source == owner) producerStage consumerStage
      dependencies array spec then
    owner.toUInt64 * 4294967296 + consumer.toUInt64
  else 0

def decodePair (word : UInt64) : List UInt32 :=
  if word == 0 then [] else [(word / 4294967296).toUInt32, word.toUInt32]

private theorem unpack (a b : UInt32) (ha : a ≠ 0) :
    decodePair (a.toUInt64 * 4294967296 + b.toUInt64) = [a, b] := by
  have radix : (4294967296 : UInt64).toNat = 4294967296 := rfl
  have boundA := a.toNat_lt
  have boundB := b.toNat_lt
  have positive : a.toNat ≠ 0 := fun h => ha (UInt32.toNat_inj.mp h)
  have value : (a.toUInt64 * 4294967296 + b.toUInt64).toNat =
      a.toNat * 4294967296 + b.toNat := by
    simp only [UInt64.toNat_add, UInt64.toNat_mul, UInt32.toNat_toUInt64, radix]
    omega
  unfold decodePair
  split
  · rename_i h
    rw [beq_iff_eq] at h
    rw [h] at value
    change 0 = a.toNat * 4294967296 + b.toNat at value
    omega
  · congr 1
    · apply UInt32.toNat_inj.mp
      rw [UInt64.toNat_toUInt32, UInt64.toNat_div, value, radix]
      omega
    · congr 1
      apply UInt32.toNat_inj.mp
      rw [UInt64.toNat_toUInt32, value]
      omega

/-- Decoding the actual compiled function gives exactly the abstract endpoints. -/
theorem resultPair_correct (m : MetricDecl UInt32) (i : InputDecl UInt32)
    (real : m.owner ≠ 0) :
    decodePair (resultPair m.owner (i.source.getD 0) i.consumer m.computation
      i.computation m.dependencies m.array m.specification) = endpoints m i := by
  have same : (i.source.getD 0 != 0 && i.source.getD 0 == m.owner) =
      decide (i.source = some m.owner) := by
    cases h : i.source with
    | none => simp
    | some id =>
      by_cases e : id = m.owner
      · simp [e, real]
      · simp [e]
  unfold resultPair endpoints
  rw [same]
  split
  · exact unpack _ _ real
  · rfl

/-- Compose the scalar ABI with the owner index. The only numbering condition
    here is that zero is reserved for inputs from outside the current plan. -/
theorem native_required_iff (ms : List (MetricDecl UInt32)) (ins : List (InputDecl UInt32))
    (s : UInt32) (positive : ∀ m ∈ ms, m.owner ≠ 0) :
    (∃ i ∈ ins, ∃ m ∈ ms, i.source = some m.owner ∧
      s ∈ decodePair (resultPair m.owner (i.source.getD 0) i.consumer
        m.computation i.computation m.dependencies m.array m.specification)) ↔
    NeedsExecution ms ins s := by
  rw [← required_iff]
  simp only [requiredStages, List.mem_flatMap, List.mem_filter, decide_eq_true_eq]
  constructor
  · rintro ⟨i, hi, m, hm, source, h⟩
    rw [resultPair_correct m i (positive m hm)] at h
    exact ⟨i, hi, m, ⟨hm, source⟩, h⟩
  · rintro ⟨i, hi, m, ⟨hm, source⟩, h⟩
    exact ⟨i, hi, m, hm, source, by rwa [resultPair_correct m i (positive m hm)]⟩

end StageProvenance
