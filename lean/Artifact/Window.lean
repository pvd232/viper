import Artifact.Core

/-!
# Selecting an interval from a stream

The key is (start, length). For a stream of length three, (3, 0)
selects an empty list and (3, 1) is out of bounds. This distinction
between some [] and none is why the checker tests bounds before slicing.
The specification describes each offset independently.
-/

namespace Artifact.Window

variable {T : Type}

/-- The range must fit in full. Empty windows at the end are valid. -/
def relates (xs : List T) (k : Nat × Nat) (ys : List T) : Prop :=
  k.1 + k.2 ≤ xs.length ∧ ys.length = k.2 ∧
    ∀ i, i < k.2 → ys[i]? = xs[k.1 + i]?

/-- Pointwise agreement fixes the entire window. -/
theorem unique (xs : List T) (k : Nat × Nat) (u v : List T)
    (hu : relates xs k u) (hv : relates xs k v) : u = v := by
  apply List.ext_getElem?
  intro i
  by_cases h : i < k.2
  · exact (hu.2.2 i h).trans (hv.2.2 i h).symm
  · rw [List.getElem?_eq_none_iff.mpr (by rw [hu.2.1]; omega),
        List.getElem?_eq_none_iff.mpr (by rw [hv.2.1]; omega)]

/-- Executable extraction with explicit failure instead of truncation. -/
def extract (xs : List T) (k : Nat × Nat) : Option (List T) :=
  if k.1 + k.2 ≤ xs.length then some ((xs.drop k.1).take k.2) else none

/-- A length-zero query can yield a present empty result, including at the end. -/
theorem window_empty_iff (xs : List T) (start : Nat) :
    extract xs (start, 0) = some [] ↔ start ≤ xs.length := by
  simp [extract]

/-- Link the concrete slicing operation to the same ER-01 contract. -/
theorem extract_correct (xs : List T) :
    ViperResolution.Contract (relates xs) (extract xs) := by
  intro k v
  have slice (h : k.1 + k.2 ≤ xs.length) :
      relates xs k ((xs.drop k.1).take k.2) := by
    refine ⟨h, ?_, ?_⟩
    · rw [List.length_take, List.length_drop]; omega
    · intro i hi
      rw [List.getElem?_take, ite_eq_left hi, List.getElem?_drop]
  unfold extract
  split
  · rename_i h
    exact ⟨fun e => Option.some.inj e ▸ slice h,
      fun hv => congrArg some (unique xs k _ _ (slice h) hv)⟩
  · rename_i h
    exact ⟨by intro e; contradiction, fun hv => False.elim (h hv.1)⟩

/-- The range itself is sufficient. This instance needs no auxiliary witness. -/
def checker [DecidableEq T] : Checker (List T) (Nat × Nat) (List T) Unit :=
  Checker.ofResolver relates extract extract_correct

end Artifact.Window
