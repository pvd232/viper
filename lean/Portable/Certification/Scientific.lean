import Portable.Output

/-! Exact evidence and grouped summaries for saved scientific results. -/
namespace Portable.Certification.Scientific

open Portable.Output Portable.Optimization

/-- Release the original ordered operands only for an accepted binary64 reply. -/
def certified (values : Results) (reply : MetricResult) : Option Results :=
  if checkFields values reply then some values else none

theorem certified_iff (values claimed : Results) (reply : MetricResult) :
    certified values reply = some claimed ↔
    encodeFields values = some reply ∧ values = claimed := by
  unfold certified
  rw [← checkFields_iff]
  split <;> simp_all

/-- A scalar selection requires an unambiguous name, or a singleton result. -/
def select (values : Results) (name : Option String) : Option (String × Rat) :=
  match name with
  | none => match values with | [v] => some v | _ => none
  | some k => match values.filter (·.1 == k) with | [v] => some v | _ => none

theorem ambiguous (a b : String × Rat) (rest : Results) :
    select (a :: b :: rest) none = none := rfl

theorem selected_member (values : Results) (k : String) (v : String × Rat)
    (h : select values (some k) = some v) : v ∈ values ∧ v.1 = k := by
  simp only [select] at h
  split at h
  · next x he =>
      have m : v ∈ values.filter (·.1 == k) := by simp [he, Option.some.inj h]
      simpa using m
  · contradiction

/-- Keep every eligible occurrence in its original order, including exact ties. -/
def eligible (rows : List (Bool × Rat)) : List Rat :=
  (rows.filter Prod.fst).map Prod.snd

/-- An excluded group has no measured mean or reversal rate. -/
def summary (xs : List Rat) : Option (Rat × Rat) :=
  if xs.isEmpty then none else
    some (xs.sum / xs.length, ((xs.filter (· < 0)).length : Rat) / xs.length)

theorem undefined_iff (rows : List (Bool × Rat)) :
    summary (eligible rows) = none ↔ ∀ r ∈ rows, r.1 = false := by
  have h (xs : List Rat) : summary xs = none ↔ xs = [] := by
    cases xs <;> simp [summary]
  rw [h]
  simp [eligible, List.filter_eq_nil_iff]

theorem exact_summary (rows : List (Bool × Rat)) (mean rate : Rat) :
    summary (eligible rows) = some (mean, rate) ↔
      eligible rows ≠ [] ∧ (eligible rows).sum / (eligible rows).length = mean ∧
      (((eligible rows).filter (· < 0)).length : Rat) / (eligible rows).length = rate := by
  cases eligible rows <;> simp [summary]

/-- One metric signature for every partition, including an empty eligible set.
Only the two ratios can be undefined. -/
def summaryFields (rows : List (Bool × Rat)) : List (String × Option Rat) :=
  let xs := eligible rows
  let values := summary xs
  [("denominator", some (xs.length : Rat)),
   ("ties", some ((xs.filter (· == 0)).length : Rat)),
   ("mean", values.map Prod.fst),
   ("reversal_fraction", values.map Prod.snd)]

def summarySchema := (summaryFields []).map fun (name, q) => (name, q.isNone)

theorem summary_signature (rows : List (Bool × Rat)) :
    (summaryFields rows).map Prod.fst = summarySchema.map Prod.fst := rfl

theorem summary_empty (rows : List (Bool × Rat)) :
    summaryFields rows = [("denominator", some 0), ("ties", some 0),
      ("mean", none), ("reversal_fraction", none)] ↔
      ∀ r ∈ rows, r.1 = false := by
  rw [← undefined_iff]
  unfold summaryFields
  cases eligible rows <;> simp [summary]

/-- Equality of ordered numeric fields recovers every previously observable
statistic. The two counts stay exact in the certified rational evidence. -/
theorem statistics_erasure (a b : List (Bool × Rat)) :
    summaryFields a = summaryFields b ↔
    ((eligible a).length = (eligible b).length ∧
     ((eligible a).filter (· == 0)).length = ((eligible b).filter (· == 0)).length ∧
     summary (eligible a) = summary (eligible b)) := by
  cases ha : summary (eligible a) <;> cases hb : summary (eligible b) <;>
    simp [summaryFields, ha, hb, Prod.ext_iff]

/-- For each output, two groups agree on every other field. A consumer
given only those other fields cannot reconstruct the omitted output. -/
theorem summary_minimal (field : String) (h : field ∈ summarySchema.map Prod.fst) :
    ∃ a b : List (Bool × Rat), summaryFields a ≠ summaryFields b ∧
      (summaryFields a).filter (·.1 != field) = (summaryFields b).filter (·.1 != field) := by
  have names : summarySchema.map Prod.fst =
      ["denominator", "ties", "mean", "reversal_fraction"] := rfl
  rw [names] at h
  simp only [List.mem_cons, List.not_mem_nil, or_false] at h
  rcases h with rfl | rfl | rfl | rfl
  · exact ⟨[(true,1)], [(true,1), (true,1)], by decide +kernel⟩
  · exact ⟨[(true,0), (true,2)], [(true,1), (true,1)], by decide +kernel⟩
  · exact ⟨[(true,1)], [(true,2)], by decide +kernel⟩
  · exact ⟨[(true,-1), (true,3)], [(true,1), (true,1)], by decide +kernel⟩

/-- A view preserves every ordered address even when all displayed values coincide. -/
def project {ι α β : Type} (view : α → β) (saved : List (ι × α)) : List (ι × β) :=
  saved.map fun (id, value) => (id, view value)

theorem report_lineage {ι α β : Type} (view : α → β) (saved : List (ι × α))
    (id : ι) (shown : β) :
    (id, shown) ∈ project view saved ↔ ∃ x, (id, x) ∈ saved ∧ view x = shown := by
  simp [project]
  constructor
  · rintro ⟨a, b, h, rfl, e⟩
    exact ⟨b, h, e⟩
  · rintro ⟨x, h, e⟩
    exact ⟨id, x, h, rfl, e⟩

/-- Distinct occurrences survive projection, even if their projected values coincide. -/
theorem ordered_identity {ι α β : Type} (view : α → β) (saved : List (ι × α)) :
    (project view saved).map Prod.fst = saved.map Prod.fst := by
  simp [project, List.map_map, Function.comp_def]

/-- Independent questions select their original ordered subset of an immutable input. -/
def group {α : Type} (key : α → String) (name : String) (rows : List α) :=
  rows.filter fun row => key row == name

theorem group_spec {α : Type} (key : α → String) (name : String) (rows : List α) :
    (group key name rows).Sublist rows ∧
      ∀ row, row ∈ group key name rows ↔ row ∈ rows ∧ key row = name := by
  exact ⟨List.filter_sublist, by simp [group]⟩

/-- Checking the entire ordered view also rejects moved equal-valued addresses. -/
theorem projection_iff {ι α β : Type} [DecidableEq ι] [DecidableEq β]
    (view : α → β) (saved : List (ι × α)) (claimed : List (ι × β)) :
    decide (claimed = project view saved) = true ↔
      claimed.map Prod.fst = saved.map Prod.fst ∧
      claimed.map Prod.snd = saved.map (fun row => view row.2) := by
  rw [decide_eq_true_eq]
  constructor
  · rintro rfl
    exact ⟨ordered_identity view saved, by simp [project, Function.comp_def]⟩
  · rintro ⟨h₁, h₂⟩
    have h : claimed.map Prod.fst = (project view saved).map Prod.fst := by
      rw [ordered_identity, h₁]
    have h' : claimed.map Prod.snd = (project view saved).map Prod.snd := by
      simp [project, Function.comp_def, h₂]
    generalize project view saved = ys at h h' ⊢
    clear h₁ h₂
    induction claimed generalizing ys with
    | nil => cases ys <;> simp_all
    | cons a xs ih =>
      cases ys with
      | nil => simp at h
      | cons b ys =>
        simp only [List.map_cons, List.cons.injEq] at h h'
        rw [Prod.ext h.1 h'.1, ih ys h.2 h'.2]

end Portable.Certification.Scientific
