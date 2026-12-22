import Std

/- Decoded benchmark receipts. A key denotes an authenticated content identity.
   The verifier supplies the expected evidence for a receipt independently of
   the fields offered by the publisher. Arithmetic uses exact finite values. -/
namespace BenchmarkSelection

structure Member where
  run : Nat
  receipt : Nat
  spec : Nat
  metric : Nat
  value : Rat
  verified : Bool
  deriving DecidableEq, Repr

abbrev Evidence := Nat → Option Member

def valid (source : Evidence) (spec metric : Nat) (m : Member) : Bool :=
  m.verified && decide (source m.receipt = some m) &&
    decide (m.spec = spec) && decide (m.metric = metric)

def admit (source : Evidence) (s k : Nat) (xs : List Member) : Bool :=
  !xs.isEmpty && decide (xs.map Member.run).Nodup &&
    decide (xs.map Member.receipt).Nodup && xs.all (valid source s k)

theorem admit_iff (source : Evidence) (s k : Nat) (xs : List Member) :
    admit source s k xs = true ↔
      xs ≠ [] ∧ (xs.map Member.run).Nodup ∧ (xs.map Member.receipt).Nodup ∧
      ∀ m ∈ xs, m.verified = true ∧ source m.receipt = some m ∧ m.spec = s ∧ m.metric = k := by
  simp [admit, valid, List.all_eq_true, and_assoc]

theorem reject_unverified (source : Evidence) (s k : Nat) (xs : List Member)
    (m : Member) (h : m ∈ xs) (bad : m.verified = false ∨ source m.receipt ≠ some m) :
    admit source s k xs = false := by
  apply Bool.eq_false_iff.mpr
  intro ok
  have good := ((admit_iff source s k xs).mp ok).2.2.2 m h
  rcases bad with h₁ | h₂
  · simp [h₁] at good
  · exact h₂ good.2.1

theorem reject_incompatible (source : Evidence) (s k : Nat) (xs : List Member)
    (m : Member) (h : m ∈ xs) (bad : m.spec ≠ s ∨ m.metric ≠ k) :
    admit source s k xs = false := by
  apply Bool.eq_false_iff.mpr
  intro ok
  have good := ((admit_iff source s k xs).mp ok).2.2.2 m h
  exact bad.elim (fun e => e good.2.2.1) (fun e => e good.2.2.2)

structure Publication where
  members : List Member
  mean : Rat
  deriving DecidableEq, Repr

def aggregate (source : Evidence) (s k : Nat) (xs : List Member) : Option Publication :=
  if admit source s k xs then some ⟨xs, (xs.map Member.value).sum / xs.length⟩ else none

theorem aggregate_members {e : Evidence} {s k : Nat} {xs : List Member} {p : Publication}
    (h : aggregate e s k xs = some p) :
    p.members = xs ∧ admit e s k xs = true := by
  unfold aggregate at h
  split at h
  · cases h
    exact ⟨rfl, by assumption⟩
  · contradiction

theorem mean_exact {e : Evidence} {s k : Nat} {xs : List Member} {p : Publication}
    (h : aggregate e s k xs = some p) :
    p.mean * xs.length = (xs.map Member.value).sum := by
  have nz := ((admit_iff e s k xs).mp (aggregate_members h).2).1
  unfold aggregate at h
  split at h
  · cases h
    exact Rat.div_mul_cancel (by simp [nz])
  · contradiction

structure State where
  objects : Nat → Option Publication
  log : String → List Nat

def empty : State := ⟨fun _ => none, fun _ => []⟩

def publish (st : State) (id : Nat) (p : Publication) : State :=
  {st with objects := fun i => if i = id ∧ st.objects i = none then some p else st.objects i}

theorem publication_preserves (st : State) (id i : Nat) (a b : Publication)
    (h : st.objects i = some a) :
    (publish st id b).objects i = some a ∧ (publish st id b).log = st.log := by
  simp [publish, h]

theorem publish_new (st : State) (id : Nat) (p : Publication)
    (h : st.objects id = none) : (publish st id p).objects id = some p := by
  simp [publish, h]

def Good (e : Evidence) (p : Publication) : Prop :=
  ∃ s k xs, aggregate e s k xs = some p

def Sound (e : Evidence) (st : State) : Prop :=
  (∀ i p, st.objects i = some p → Good e p) ∧
  ∀ n i, i ∈ st.log n → ∃ p, st.objects i = some p

theorem initial_sound (e : Evidence) : Sound e empty := by simp [Sound, empty]

theorem published_stays_valid {e : Evidence} {st : State} (ok : Sound e st)
    (id : Nat) {p : Publication} (hp : Good e p) :
    Sound e (publish st id p) := by
  constructor
  · intro i a h
    simp only [publish] at h
    split at h
    · cases h
      exact hp
    · exact ok.1 i a h
  · intro n i h
    obtain ⟨a, ha⟩ := ok.2 n i h
    exact ⟨a, (publication_preserves st id i a p ha).1⟩

def promote (st : State) (name : String) (id : Nat) : Option State :=
  match st.objects id with
  | none => none
  | some _ => some {st with log := fun n => if n = name then id :: st.log n else st.log n}

theorem promote_requires_published (st : State) (n : String) (i : Nat) :
    (promote st n i).isSome = true ↔ ∃ p, st.objects i = some p := by
  cases h : st.objects i <;> simp [promote, h]

theorem preserves_history {st next : State} {n : String} {i : Nat}
    (h : promote st n i = some next) :
    next.log n = i :: st.log n ∧ next.objects = st.objects := by
  unfold promote at h
  split at h
  · contradiction
  · cases h
    simp

theorem independent_name {st next : State} {n other : String} {i : Nat}
    (h : promote st n i = some next) (hne : other ≠ n) : next.log other = st.log other := by
  unfold promote at h
  split at h
  · contradiction
  · cases h
    simp [hne]

def current (st : State) (n : String) := (st.log n).head?

theorem promoted_head {st next : State} {n : String} {i : Nat}
    (h : promote st n i = some next) : current next n = some i := by
  simp [current, (preserves_history h).1]

theorem unique_current {st : State} {n : String} {i j : Nat}
    (h : current st n = some i) (h' : current st n = some j) : i = j :=
  Option.some.inj (h.symm.trans h')

theorem referential_integrity {e : Evidence} {st next : State} {n : String} {i : Nat}
    (ok : Sound e st) (h : promote st n i = some next) : Sound e next := by
  obtain ⟨a, ha⟩ := (promote_requires_published st n i).mp (by simp [h])
  obtain ⟨history, same⟩ := preserves_history h
  constructor
  · rw [same]
    exact ok.1
  · intro name j hj
    rw [same]
    by_cases eq : name = n
    · subst name
      rw [history, List.mem_cons] at hj
      exact hj.elim (fun he => ⟨a, he.symm ▸ ha⟩) (ok.2 n j)
    · rw [independent_name h eq] at hj
      exact ok.2 name j hj

def resolve (defaultName : String) (overrideName : Option String) :=
  overrideName.getD defaultName

theorem resolve_default (d : String) : resolve d none = d := rfl
theorem resolve_override (d name : String) : resolve d (some name) = name := rfl

inductive Command where
  | publish (id : Nat) (members : List Member) (spec metric : Nat)
  | pin (name : String) (id : Nat)
  | current (name : String)
  | history (name : String)
  | verify (name : String)

inductive Response where
  | updated (st : State)
  | selected (result : Option Nat)
  | events (items : List Nat)
  | checked (ok : Bool)

/-- Recompute membership and the exact score using evidence available now. -/
def recheck (e : Evidence) (st : State) (i : Nat) : Bool :=
  match st.objects i with
  | none => false
  | some p =>
    match p.members with
    | [] => false
    | m :: ms => decide (aggregate e m.spec m.metric (m :: ms) = some p)

theorem recheck_valid {e : Evidence} {st : State} {i : Nat}
    (h : recheck e st i = true) : ∃ p, st.objects i = some p ∧ Good e p := by
  unfold recheck at h
  split at h
  · contradiction
  · rename_i p hp
    refine ⟨p, hp, ?_⟩
    split at h
    · contradiction
    · rename_i m ms _
      exact ⟨m.spec, m.metric, m :: ms, of_decide_eq_true h⟩

def verified (e : Evidence) (st : State) (n : String) : Bool :=
  !(st.log n).isEmpty && (st.log n).all (recheck e st)

theorem verified_history {e : Evidence} {st : State} {n : String}
    (h : verified e st n = true) (i : Nat) (hi : i ∈ st.log n) :
    ∃ p, st.objects i = some p ∧ Good e p := by
  simp only [verified, Bool.and_eq_true, List.all_eq_true] at h
  exact recheck_valid (h.2 i hi)

def checkedPin (e : Evidence) (st : State) (n : String) (i : Nat) : Option State :=
  if (i :: st.log n).all (recheck e st) then promote st n i else none

theorem checked_pin_valid {e : Evidence} {st next : State} {n : String} {i : Nat}
    (h : checkedPin e st n i = some next) :
    promote st n i = some next ∧ verified e next n = true := by
  unfold checkedPin at h
  split at h
  · rename_i ok
    obtain ⟨logEq, objEq⟩ := preserves_history h
    have same : recheck e next = recheck e st := by
      funext j
      simp only [recheck, objEq]
    exact ⟨h, by unfold verified; rw [logEq, same, ok]; rfl⟩
  · contradiction

def dispatch (e : Evidence) (st : State) : Command → Option Response
  | .publish i xs s k => (aggregate e s k xs).map fun p => .updated (publish st i p)
  | .pin n i => (checkedPin e st n i).map Response.updated
  | .current n => some (.selected (current st n))
  | .history n => some (.events (st.log n))
  | .verify n => some (.checked (verified e st n))

theorem dispatch_matches (e : Evidence) (st : State) (n : String) (i s k : Nat) (xs : List Member) :
    dispatch e st (.publish i xs s k) = (aggregate e s k xs).map (fun p => .updated (publish st i p)) ∧
    dispatch e st (.pin n i) = (checkedPin e st n i).map Response.updated ∧
    dispatch e st (.current n) = some (.selected (current st n)) ∧
    dispatch e st (.history n) = some (.events (st.log n)) ∧
    dispatch e st (.verify n) = some (.checked (verified e st n)) :=
  ⟨rfl, rfl, rfl, rfl, rfl⟩

/- Check that successful commands preserve the invariant, not merely their
   individual postconditions. Interruption can expose either complete state. -/
theorem dispatch_sound {e : Evidence} {st next : State} (ok : Sound e st) (c : Command)
    (h : dispatch e st c = some (.updated next)) : Sound e next := by
  cases c with
  | publish i xs s k =>
    cases ha : aggregate e s k xs with
    | none => simp [dispatch, ha] at h
    | some p =>
      simp [dispatch, ha] at h
      subst next
      exact published_stays_valid ok i ⟨s,k,xs,ha⟩
  | pin n i =>
    cases hp : checkedPin e st n i with
    | none => simp [dispatch, hp] at h
    | some ns =>
      simp [dispatch, hp] at h
      subst next
      exact referential_integrity ok (checked_pin_valid hp).1
  | current _ | history _ | verify _ => simp [dispatch] at h

theorem resolved_selection {e : Evidence} {st : State} {n : String} {i : Nat}
    (ok : Sound e st) (sel : current st n = some i) :
    ∃ p, st.objects i = some p ∧ Good e p := by
  have mem : i ∈ st.log n := by
    unfold current at sel
    cases h : st.log n with
    | nil => simp [h] at sel
    | cons j xs =>
      simp [h] at sel
      simp [sel]
  obtain ⟨p, hp⟩ := ok.2 n i mem
  exact ⟨p, hp, ok.1 i p hp⟩

theorem refused_substitution {e : Evidence} {st : State} {i : Nat} {p : Publication}
    (ok : Sound e st) (hp : st.objects i = some p) (m : Member) (hm : m ∈ p.members) :
    m.verified = true ∧ e m.receipt = some m := by
  obtain ⟨s,k,xs,h⟩ := ok.1 i p hp
  have good := (admit_iff e s k xs).mp (aggregate_members h).2
  rw [(aggregate_members h).1] at hm
  have checked := good.2.2.2 m hm
  exact ⟨checked.1, checked.2.1⟩

theorem interrupted_promotion {st next : State} {name : String} {id : Nat}
    (h : promote st name id = some next) (committed : Bool) :
    (if committed then next else st).log name =
      (if committed then id :: st.log name else st.log name) := by
  cases committed <;> simp [(preserves_history h).1]

/- Decode name and location overrides separately. The decoder has already
   rejected paths outside its workspace and reserved-name collisions. -/
structure Settings where
  dir : String
  results : String
  file : String
  name : String
  deriving DecidableEq

def settings (dir results file name : Option String) : Settings :=
  ⟨resolve "benchmarks" dir, resolve "results" results,
   resolve "current.json" file, resolve "current" name⟩

theorem layout_defaults :
    settings none none none none = ⟨"benchmarks","results","current.json","current"⟩ := rfl

theorem layout_overrides (d r f n : String) :
    settings (some d) (some r) (some f) (some n) = ⟨d,r,f,n⟩ := rfl

def first : Member := ⟨1, 1, 8, 3, 1/4, true⟩
def second : Member := ⟨2, 2, 8, 3, 3/4, true⟩
def sample (id : Nat) : Option Member := [first, second].find? (fun x => x.receipt == id)

example : aggregate sample 8 3 [first, second] = some ⟨[first, second], 1/2⟩ := by decide +kernel
example : aggregate sample 8 3 [first, first] = none := by decide +kernel
example : aggregate sample 8 3 [{first with value := 1}] = none := by decide +kernel
example : (promote empty "current" 1).isSome = false := by decide +kernel

def saved : State := ⟨fun _ => some ⟨[first], 1/4⟩, fun _ => [1]⟩

example : verified sample saved "current" = true := by decide +kernel
example : verified (fun _ => none) saved "current" = false := by decide +kernel
example : (checkedPin (fun _ => none) saved "current" 1).isSome = false := by decide +kernel
example : verified sample {saved with objects := fun _ => some ⟨[first], 1⟩} "current" = false := by decide +kernel

end BenchmarkSelection

#print axioms BenchmarkSelection.admit_iff
#print axioms BenchmarkSelection.reject_unverified
#print axioms BenchmarkSelection.reject_incompatible
#print axioms BenchmarkSelection.aggregate_members
#print axioms BenchmarkSelection.mean_exact
#print axioms BenchmarkSelection.publication_preserves
#print axioms BenchmarkSelection.publish_new
#print axioms BenchmarkSelection.initial_sound
#print axioms BenchmarkSelection.published_stays_valid
#print axioms BenchmarkSelection.promote_requires_published
#print axioms BenchmarkSelection.preserves_history
#print axioms BenchmarkSelection.independent_name
#print axioms BenchmarkSelection.promoted_head
#print axioms BenchmarkSelection.unique_current
#print axioms BenchmarkSelection.referential_integrity
#print axioms BenchmarkSelection.resolve_default
#print axioms BenchmarkSelection.resolve_override
#print axioms BenchmarkSelection.recheck_valid
#print axioms BenchmarkSelection.verified_history
#print axioms BenchmarkSelection.checked_pin_valid
#print axioms BenchmarkSelection.dispatch_matches
#print axioms BenchmarkSelection.dispatch_sound
#print axioms BenchmarkSelection.resolved_selection
#print axioms BenchmarkSelection.refused_substitution
#print axioms BenchmarkSelection.interrupted_promotion
#print axioms BenchmarkSelection.layout_defaults
#print axioms BenchmarkSelection.layout_overrides
