import Artifact.Core

/-!
# From a proposed position to a certified row

A table has one shared field, such as an ordered axis, and one payload
per key. For a hit, inspect the proposed position in the original rows.
For a miss, check the complete key sequence. Two equal payloads at different
keys are legitimate. Two rows at the same key would make lookup ambiguous.
-/

namespace Artifact

/-- The admitted source retains every original row, even at repeated values. -/
structure Table (K S R : Type) where
  /-- A common field, such as a vocabulary, unit, or axis. -/
  shared : S
  /-- Ordered source records, prior to mapping, filtering, or sorting. -/
  rows : List (K × R)
  /-- A repeated key invalidates the entire source. -/
  distinct : (rows.map Prod.fst).Nodup

namespace Table
variable {K S R : Type}

/-- Admit once, using the whole key sequence. No dictionary can collapse duplicates. -/
def admit [DecidableEq K] (s : S) (xs : List (K × R)) : Option (Table K S R) :=
  if h : (xs.map Prod.fst).Nodup then some ⟨s, xs, h⟩ else none

/-- Successful admission preserves exactly the original fields and rows. -/
theorem admit_iff [DecidableEq K] (s : S) (xs : List (K × R)) (a : Table K S R) :
    admit s xs = some a ↔ a.shared = s ∧ a.rows = xs := by
  cases a with
  | mk t ys d =>
    simp only [admit]
    split
    · simp [eq_comm]
    · constructor
      · intro h; contradiction
      · rintro ⟨_, rfl⟩; contradiction

/-- Independent specification. The view contains exactly the shared field
    and the payload paired with the requested key in the source. -/
def relates (a : Table K S R) (k : K) (v : S × R) : Prop :=
  v.1 = a.shared ∧ (k, v.2) ∈ a.rows

/-- Two candidate witnesses for one key have the same position, even if two
    different source rows have equal payloads. -/
theorem position_unique (a : Table K S R) (k : K) {i j : Nat} {r t : R}
    (hi : a.rows[i]? = some (k, r)) (hj : a.rows[j]? = some (k, t)) : i = j := by
  obtain ⟨bound, _⟩ := List.getElem?_eq_some_iff.mp hi
  apply (a.distinct.getElem?_inj (i := i) (by simpa using bound)).mp
  simp only [List.getElem?_map, hi, hj]
  rfl

/-- Functional behavior follows from source admission. -/
theorem unique (a : Table K S R) (k : K) (v u : S × R)
    (hv : relates a k v) (hu : relates a k u) : v = u := by
  obtain ⟨i, hi⟩ := List.mem_iff_getElem?.mp hv.2
  obtain ⟨j, hj⟩ := List.mem_iff_getElem?.mp hu.2
  have same := position_unique a k hi hj
  subst j
  exact Prod.ext (hv.1.trans hu.1.symm)
    (congrArg (fun p : K × R => p.2) (Option.some.inj (hi.symm.trans hj)))

variable [DecidableEq K] [DecidableEq S] [DecidableEq R]

/-- Check a successful lookup by position. Check a negative claim by inspecting
    every key. A metric consumer uses Checker.hit and requires a value. -/
def verify (a : Table K S R) (k : K) : Option (S × R) → Nat → Bool
  | some v, i => decide (v.1 = a.shared ∧ a.rows[i]? = some (k, v.2))
  | none, _ => decide (k ∉ a.rows.map Prod.fst)

/-- Indexed comparison is sound and complete for the membership relation. -/
theorem verify_iff (a : Table K S R) (k : K) (out : Option (S × R)) :
    (∃ i, verify a k out i = true) ↔ Supports (relates a) k out := by
  cases out with
  | some v =>
    simp only [verify, decide_eq_true_eq, Supports, relates, List.mem_iff_getElem?]
    exact exists_and_left
  | none =>
    simp only [verify, decide_eq_true_eq, Supports]
    constructor
    · rintro ⟨_, miss⟩ v hv
      exact miss (List.mem_map.mpr ⟨(k, v.2), hv.2, rfl⟩)
    · intro miss
      refine ⟨0, ?_⟩
      intro mem
      obtain ⟨⟨t, r⟩, h, eq⟩ := List.mem_map.mp mem
      change t = k at eq
      subst t
      exact miss (a.shared, r) ⟨rfl, h⟩

/-- Works for any decidable key, shared data and row payload. -/
def checker : Checker (Table K S R) K (S × R) Nat :=
  ⟨relates, unique, verify, verify_iff⟩

end Table
end Artifact
