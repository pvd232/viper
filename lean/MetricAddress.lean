import Occurrence

/-!
# Keep the address stable when the display changes

Within an authenticated file, number the source observations before
filtering or sorting. A page showing rows 7 and 2 must still refer to
7 and 2, even though their display positions are 0 and 1. Stage files
count nonblank JSONL records. Diagnostics count measurement observations.
-/

namespace MetricAddress

structure Owner where
  run : String
  attempt : Nat
  stage : String
  file : String
  deriving DecidableEq

abbrev Address := Owner × Nat

variable {V : Type} (owner : Owner) (rows : List V)

/-- Attach the ordinal before sorting, filtering, paging or following reuse. -/
def indexed : List (Address × V) :=
  rows.zipIdx.map fun (v, i) => ((owner, i), v)

theorem indexed_iff (a : Address) (v : V) :
    (a, v) ∈ indexed owner rows ↔ a.1 = owner ∧ rows[a.2]? = some v := by
  rcases a with ⟨o, i⟩
  simp [indexed, List.mem_iff_getElem?]
  rw [and_comm, eq_comm (a := owner)]

/-- A page may select and reorder rows, while preserving each original address. -/
theorem retained {page : List (Address × V)} (subset : page ⊆ indexed owner rows)
    {a : Address} {v : V} (inPage : (a, v) ∈ page) :
    a.1 = owner ∧ rows[a.2]? = some v :=
  (indexed_iff owner rows a v).mp (subset inPage)

/-- For diagnostic rows the same address recovers the original receipt. -/
theorem project {observations : List Diagnostic.Observation}
    {i : Nat} {obs : Diagnostic.Observation} (execution : String)
    (h : ((owner, i), obs) ∈ indexed owner observations) :
    Diagnostic.project execution observations i = some (obs.receipt execution) := by
  have source : observations[i]? = some obs :=
    ((indexed_iff owner observations _ _).mp h).2
  simp [Diagnostic.project, source]

end MetricAddress
