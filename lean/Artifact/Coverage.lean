import Artifact.Batch
import Artifact.Keyed

/-!
# Which keys does the checked lookup cover?

A batch can establish the values at the requested keys while saying
nothing about the rest of the source. A Domain enumerates every supported
key. Checking coverage against it upgrades the lookup built from these
observations to the all-keys contract. The proof applies only to that lookup.
-/

namespace Artifact.Checker
variable {A K V W : Type} [DecidableEq K]

/-- Return the first checked value for this key, otherwise return none.
    Distinct roles can ask for the same key. Uniqueness forces equal values. -/
def collected (ps : List (Observation K V × W)) (k : K) : Option V :=
  (ps.find? (fun p => decide (p.1.key = k))).map (fun p => p.1.value)

/-- A validated snapshot implements the all-keys contract precisely when
    the snapshot covers the relation's support. The key type can be infinite. -/
theorem collected_contract_iff (c : Checker A K V W) (a : A)
    (ps : List (Observation K V × W)) (checked : c.values a ps = true) :
    ViperResolution.Contract (c.spec a) (collected ps) ↔
    ∀ k v, c.spec a k v → k ∈ ps.map (fun p => p.1.key) := by
  constructor
  · intro ok k v hv
    have hit := (ok k v).mpr hv
    unfold collected at hit
    cases h : ps.find? (fun p => decide (p.1.key = k)) with
    | none => rw [h] at hit; contradiction
    | some p =>
      exact List.mem_map.mpr ⟨p, List.mem_of_find?_eq_some h,
        of_decide_eq_true (List.find?_some (p := fun q : Observation K V × W => decide (q.1.key = k)) h)⟩
  · intro covered
    apply (c.contract_iff_certified a (collected ps)).mpr
    intro k
    unfold collected
    cases h : ps.find? (fun p => decide (p.1.key = k)) with
    | none =>
      apply c.complete
      intro v hv
      obtain ⟨p,mem,eq⟩ := List.mem_map.mp (covered k v hv)
      exact (List.find?_eq_none.mp h p mem) (decide_eq_true eq)
    | some p =>
      have eq : p.1.key = k := of_decide_eq_true
        (List.find?_some (p := fun q : Observation K V × W => decide (q.1.key = k)) h)
      subst k
      exact ⟨p.2, List.all_eq_true.mp checked p (List.mem_of_find?_eq_some h)⟩

end Artifact.Checker

namespace Artifact
variable {A K V W : Type}

/-- A source-derived enumeration. An implementation must prove both directions
    against the interpretation. Evidence cannot choose what counts as complete. -/
structure Domain (spec : K → V → Prop) where
  keys : List K
  mem_iff : ∀ k, k ∈ keys ↔ ∃ v, spec k v

/-- Original keys enumerate exactly the possible lookups of a keyed table. -/
def Table.domain {S R : Type} (a : Table K S R) : Domain (Table.relates a) where
  keys := a.rows.map Prod.fst
  mem_iff k := by
    constructor
    · intro h
      obtain ⟨⟨t,r⟩, hr, eq⟩ := List.mem_map.mp h
      change t = k at eq
      subst t
      exact ⟨(a.shared,r), rfl, hr⟩
    · rintro ⟨v, hv⟩
      exact List.mem_map.mpr ⟨(k,v.2), hv.2, rfl⟩

variable [DecidableEq K] {c : Checker A K V W} {a : A}

/-- Require every supported key, independently of observation order and aliases. -/
def Domain.covers {spec : K → V → Prop} (d : Domain spec)
    (ps : List (Observation K V × W)) : Bool :=
  let seen := ps.map fun p => p.1.key
  d.keys.all fun k => decide (k ∈ seen)

/-- For checked observations the finite test is necessary and sufficient
    for the collected lookup to implement ER-01, including every absent key. -/
theorem Checker.covers_iff_contract (d : Domain (c.spec a)) (ps : List (Observation K V × W))
    (checked : c.values a ps = true) :
    d.covers ps = true ↔ ViperResolution.Contract (c.spec a) (collected ps) := by
  rw [c.collected_contract_iff a ps checked]
  simp only [Domain.covers, List.all_eq_true, decide_eq_true_eq, d.mem_iff]
  exact ⟨fun h k v hv => h k ⟨v,hv⟩, fun h k ⟨v,hv⟩ => h k v hv⟩

/-- Construct the actual lookup with its proof. Failures yield no lookup.
    Callers requiring role binding also validate the ordered request with batch. -/
def Checker.certify (c : Checker A K V W) (a : A) (d : Domain (c.spec a))
    (ps : List (Observation K V × W)) :
    Option {f : K → Option V // ViperResolution.Contract (c.spec a) f} :=
  if h : c.values a ps = true ∧ d.covers ps = true then
    some ⟨collected ps, (covers_iff_contract d ps h.1).mp h.2⟩
  else none

end Artifact
