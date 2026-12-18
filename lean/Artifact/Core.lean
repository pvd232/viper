import Resolution

/-!
# Certification of partial, keyed artifact observations

A is an admitted source under a fixed interpretation. K, V and W are the
request, observable value, and certificate types. An empty outcome asserts
that a valid source has no value at this key. Decoder failure stays outside
this type. Each concrete instance supplies a specification, a computation,
and proofs connecting them.
-/
namespace Artifact

variable {A K V W : Type}

/-- A claim about one key. Absence requires the full inverse image to be empty. -/
def Supports (spec : K → V → Prop) (k : K) : Option V → Prop
  -- The successful and absent cases have different proof obligations.
  | some v => spec k v
  | none => ∀ v, ¬ spec k v

/-- Artifact-specific proof obligations for an executable checker. -/
structure Checker (A K V W : Type) where
  /-- Authoritative relation, interpreted independently of a proposed result. -/
  spec : A → K → V → Prop
  /-- Each admitted key has at most one observable value. -/
  unique : ∀ a k u v, spec a k u → spec a k v → u = v
  /-- Decide a claim using the original source and an untrusted witness. -/
  check : A → K → Option V → W → Bool
  /-- A witness exists exactly for semantically correct answers. -/
  correct : ∀ a k out, (∃ w, check a k out w = true) ↔ Supports (spec a) k out

namespace Checker
variable (c : Checker A K V W)

/-- Link a checker to the relation selected independently by its caller. -/
def Implements (expected : A → K → V → Prop) : Prop :=
  ∀ a k v, c.spec a k v ↔ expected a k v

/-- Every accepted witness justifies the supplied observation. -/
theorem sound {a : A} {k : K} {out : Option V} {w : W}
    (h : c.check a k out w = true) : Supports (c.spec a) k out :=
  (c.correct a k out).mp ⟨w, h⟩

/-- Every supported observation has a successful witness. -/
theorem complete {a : A} {k : K} {out : Option V}
    (h : Supports (c.spec a) k out) : ∃ w, c.check a k out w = true :=
  (c.correct a k out).mpr h

/-- A single accepted answer agrees with any independently verified resolver.
    This also handles a certified absence. -/
theorem accepted_eq_resolved {a : A} {f : K → Option V}
    (hf : ViperResolution.Contract (c.spec a) f)
    {k : K} {out : Option V} {w : W} (h : c.check a k out w = true) :
    f k = out := by
  have supported := c.sound h
  cases out with
  | some v => exact (hf k v).mpr supported
  | none =>
    cases eq : f k with
    | none => rfl
    | some v => exact False.elim (supported v ((hf k v).mp eq))

/-- Two accepted claims for one key always agree, including hit versus miss. -/
theorem certified_outcome_unique {a : A} {k : K} {x y : Option V} {u v : W}
    (hx : c.check a k x u = true) (hy : c.check a k y v = true) : x = y := by
  have sx := c.sound hx
  have sy := c.sound hy
  cases x <;> cases y
  · rfl
  · exact False.elim (sx _ sy)
  · exact False.elim (sy _ sx)
  · exact congrArg some (c.unique a k _ _ sx sy)

/-- Lift the same checker to a profile whose sources must carry a validity proof.
    The proof erases at compilation. The checked data stay unchanged. -/
def restrict (valid : A → Prop) : Checker {a : A // valid a} K V W where
  spec a := c.spec a.val
  unique a := c.unique a.val
  check a := c.check a.val
  correct a := c.correct a.val

/-- Checking every answer, including absence, is equivalent to ER-01.
    The universal quantifier over keys is essential. -/
theorem contract_iff_certified (a : A) (f : K → Option V) :
    ViperResolution.Contract (c.spec a) f ↔ ∀ k, ∃ w, c.check a k (f k) w = true := by
  constructor
  · intro contract k
    apply c.complete
    cases h : f k with
    | none =>
      intro v hv
      have hit := (contract k v).mpr hv
      rw [h] at hit
      contradiction
    | some v => exact (contract k v).mp h
  · intro certified k v
    obtain ⟨w, hw⟩ := certified k
    have ok := c.sound hw
    cases h : f k with
    | none =>
      rw [h] at ok
      exact ⟨by intro e; contradiction, fun hv => False.elim (ok v hv)⟩
    | some u =>
      rw [h] at ok
      exact ⟨fun e => Option.some.inj e ▸ (show c.spec a k u from ok),
        fun hv => congrArg some (c.unique a k u v ok hv)⟩

/-- A metric input requires an actual value. A correct miss cannot supply one. -/
def hit (a : A) (k : K) (v : V) (w : W) : Bool := c.check a k (some v) w

/-- Exact per-key guarantee available to a caller that requires a value. -/
theorem hit_iff (a : A) (k : K) (v : V) :
    (∃ w, c.hit a k v w = true) ↔ c.spec a k v :=
  c.correct a k (some v)

/-- Turn any executable ER-01 resolver into a checker by recomputing its
    exact answer. The proof uses the supplied relation. The caller must choose it independently.
    Choose this construction when a separate witness offers no advantage. -/
def ofResolver [DecidableEq V] (relation : A → K → V → Prop)
    (resolve : A → K → Option V)
    (refines : ∀ a, ViperResolution.Contract (relation a) (resolve a)) :
    Checker A K V Unit where
  spec := relation
  unique a k u v hu hv :=
    Option.some.inj (((refines a k u).mpr hu).symm.trans ((refines a k v).mpr hv))
  check a k out _ := decide (resolve a k = out)
  correct a k out := by
    simp only [decide_eq_true_eq, exists_const]
    cases out with
    | some v => exact refines a k v
    | none =>
      constructor
      · intro h v hv
        have hit := (refines a k v).mpr hv
        rw [h] at hit
        contradiction
      · intro miss
        cases e : resolve a k with
        | none => rfl
        | some v => exact False.elim (miss v ((refines a k v).mp e))

end Checker
end Artifact
