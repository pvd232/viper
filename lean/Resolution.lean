import Std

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
  · intro c
    refine ⟨fun k v => (c k v).mp, ?_, ?_⟩
    · rintro k ⟨v, hv⟩
      exact ⟨v, (c k v).mpr hv⟩
    · intro k v w hv hw
      exact Option.some.inj (((c k v).mpr hv).symm.trans ((c k w).mpr hw))
  · rintro ⟨sound, complete, unique⟩ k v
    refine ⟨sound k v, ?_⟩
    intro hv
    obtain ⟨w, hw⟩ := complete k ⟨v, hv⟩
    exact hw.trans (congrArg some (unique k w v (sound k w hw) hv))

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
#print axioms ViperResolution.contract_iff
#print axioms ViperResolution.rows_unique
#print axioms ViperResolution.projection_correct
