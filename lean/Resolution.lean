/-!
# What makes a lookup correct?

Fix an interpretation of a source. The relation S says which values are
allowed for each key. A lookup function returns at most one value. For
these two descriptions to coincide, we need soundness, completeness and
uniqueness. The rest of the file applies that idea to a row index.
-/

namespace ViperResolution
variable {K V I : Type}

/-- S is fixed for an available artifact and frozen interpretation.
    V is the observable view. none means no resolved view. -/
def Contract (S : K → V → Prop) (f : K → Option V) : Prop :=
  ∀ k v, f k = some v ↔ S k v

theorem contract_iff (S : K → V → Prop) (f : K → Option V) :
    Contract S f ↔
    (∀ k v, f k = some v → S k v) ∧
    (∀ k, (∃ v, S k v) → ∃ w, f k = some w) ∧
    (∀ k v w, S k v → S k w → v = w) := by
  constructor
  · intro agrees
    -- The forward direction gives soundness. The reverse direction
    -- produces a successful lookup whenever the relation has a value.
    constructor
    · intro key value found
      exact (agrees key value).mp found
    constructor
    · intro key existsValue
      obtain ⟨value, supported⟩ := existsValue
      exact ⟨value, (agrees key value).mpr supported⟩
    · intro key first second firstSupported secondSupported
      -- A single function call cannot return two different values.
      have left := (agrees key first).mpr firstSupported
      have right := (agrees key second).mpr secondSupported
      exact Option.some.inj (left.symm.trans right)

  · intro properties key value
    obtain ⟨sound, complete, unique⟩ := properties
    constructor
    · exact sound key value
    · intro supported
      -- Completeness gives some answer. Uniqueness identifies it with
      -- this particular value, which is stronger than mere existence.
      obtain ⟨answer, found⟩ := complete key ⟨value, supported⟩
      have same := unique key answer value (sound key answer found) supported
      rw [same] at found
      exact found

/-- Index certificate for an ID column: every key is present exactly at its
    row, and missing keys have no entry. -/
def IndexOK (key : I → K) (index : K → Option I) : Prop :=
  ∀ k i, index k = some i ↔ key i = k

theorem rows_unique (key : I → K) (index : K → Option I)
    (ok : IndexOK key index) (i j : I) (same : key i = key j) : i = j :=
  Option.some.inj (((ok (key j) i).mpr same).symm.trans ((ok (key j) j).mpr rfl))

theorem projection_correct (key : I → K) (index : K → Option I)
    (view : I → V) (ok : IndexOK key index) :
    Contract (fun k v => ∃ i, key i = k ∧ view i = v)
      (fun k => (index k).map view) := by
  intro k v
  change (index k).map view = some v ↔ ∃ i, key i = k ∧ view i = v
  constructor
  · intro h
    cases eq : index k with
    | none => rw [eq] at h; contradiction
    | some i =>
        rw [eq] at h
        exact ⟨i, (ok k i).mp eq, Option.some.inj h⟩
  · rintro ⟨i, hit, rfl⟩
    rw [(ok k i).mpr hit]
    rfl
end ViperResolution
