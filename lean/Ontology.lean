import MetricAddress
import Std

/-! The immutable catalog and producer-indexed result model. Physical storage
and the implementation of each decoder are explicit parameters. -/
namespace Ontology
universe u v

structure Representation (A Wire : Type) where
  encode : A → Wire
  decode : Wire → Option A
  roundtrip : ∀ o, decode (encode o) = some o
  canonical : ∀ w o, decode w = some o → encode o = w

abbrev Digest := BitVec 256
abbrev HashBytes := ByteArray → Digest

variable {A B : Type} {Step : Type → Type → Type}

/-- The encoding covers the complete, tagged, versioned source record. -/
def address (codec : Representation A ByteArray) (hash : HashBytes)
    (source : A) : Digest :=
  hash (codec.encode source)

/-- A path starts at the whole artifact. Only schema-defined steps extend it. -/
inductive Selector (Step : Type → Type → Type) : Type → Type → Type 1 where
  | whole {S} : Selector Step S S
  | extend {S T U} : Selector Step S T → Step T U → Selector Step S U

structure ArtifactRef (Step : Type → Type → Type) (S T : Type) where
  digest : Digest
  selector : Selector Step S T

def reference (codec : Representation A ByteArray) (hash : HashBytes)
    (source : A) (path : Selector Step A B) : ArtifactRef Step A B :=
  ⟨address codec hash source, path⟩

def ArtifactRef.select (ref : ArtifactRef Step A B) {C : Type}
    (step : Step B C) : ArtifactRef Step A C :=
  ⟨ref.digest, .extend ref.selector step⟩

abbrev Catalog := Digest → Option ByteArray

variable (codec : Representation A ByteArray) (hash : HashBytes) (catalog : Catalog)

def registered (source : A) : Prop :=
  catalog (address codec hash source) = some (codec.encode source)

/-- Both publications must belong to the same immutable catalog. -/
theorem address_eq_iff {left right : A}
    (leftSaved : registered codec hash catalog left)
    (rightSaved : registered codec hash catalog right) :
    address codec hash left = address codec hash right ↔ left = right := by
  constructor
  · intro sameAddress
    unfold registered at leftSaved rightSaved
    rw [sameAddress, rightSaved] at leftSaved
    have sameBytes := (Option.some.inj leftSaved).symm
    have sameDecoded := congrArg codec.decode sameBytes
    rw [codec.roundtrip, codec.roundtrip] at sameDecoded
    exact Option.some.inj sameDecoded
  · intro sameRecord
    exact congrArg (address codec hash) sameRecord

def Selector.read (applyStep : ∀ {S T : Type}, Step S T → S → Option T)
    {U V : Type} (path : Selector Step U V) (source : U) : Option V :=
  match path with
  | .whole => some source
  | .extend prior step => (prior.read applyStep source).bind (applyStep step)
termination_by structural path

variable (applyStep : ∀ {S T : Type}, Step S T → S → Option T)

def resolve (ref : ArtifactRef Step A B) : Option B := do
  let bytes ← catalog ref.digest
  if hash bytes = ref.digest then
    let source ← codec.decode bytes
    ref.selector.read applyStep source
  else
    none

theorem resolve_reference (source : A) (path : Selector Step A B)
    (saved : registered codec hash catalog source) :
    resolve codec hash catalog applyStep (reference codec hash source path) =
      path.read applyStep source := by
  unfold registered at saved
  unfold resolve reference
  dsimp only
  rw [saved]
  change (if hash (codec.encode source) = address codec hash source then
            (codec.decode (codec.encode source)).bind (path.read applyStep)
          else none) = _
  unfold address
  rw [ite_eq_left rfl, codec.roundtrip]
  rfl

theorem collision_rejected (left right : A) (different : left ≠ right)
    (first : registered codec (fun _ => 0) catalog left) :
    ¬ registered codec (fun _ => 0) catalog right := by
  intro second
  exact different ((address_eq_iff codec _ catalog first second).mp rfl)

theorem selection_preserves_address (ref : ArtifactRef Step A B) {C : Type}
    (step : Step B C) : (ref.select step).digest = ref.digest := rfl

theorem resolve_whole (source : A) (saved : registered codec hash catalog source) :
    resolve codec hash catalog applyStep (reference codec hash source .whole) =
      some source :=
  resolve_reference codec hash catalog applyStep source .whole saved

theorem distinct_executions {Occurrence : Type} (producedBy : A → Occurrence)
    {x y : A} (distinct : producedBy x ≠ producedBy y)
    (hx : registered codec hash catalog x) (hy : registered codec hash catalog y) :
    address codec hash x ≠ address codec hash y := by
  intro same
  exact distinct (congrArg producedBy ((address_eq_iff codec hash catalog hx hy).mp same))

/-- Reading the whole source recovers exactly the unique registered value at d. -/
theorem resolve_whole_iff (d : Digest) (x : A) :
    resolve codec hash catalog applyStep (A := A) (B := A) ⟨d, .whole⟩ = some x ↔
      registered codec hash catalog x ∧ address codec hash x = d := by
  constructor
  · intro found
    unfold resolve at found
    dsimp only at found
    cases stored : catalog d with
    | none =>
      rw [stored] at found
      contradiction
    | some bytes =>
      rw [stored] at found
      change (if hash bytes = d then (codec.decode bytes).bind some else none) = some x at found
      split at found
      · rename_i matchesDigest
        have decoded : codec.decode bytes = some x := by
          cases parsed : codec.decode bytes with
          | none =>
            rw [parsed] at found
            contradiction
          | some value =>
            rw [parsed] at found
            exact found
        have encoded := codec.canonical bytes x decoded
        have located : address codec hash x = d :=
          (congrArg hash encoded).trans matchesDigest
        have saved : registered codec hash catalog x := by
          unfold registered
          rw [located, stored, encoded]
        exact ⟨saved, located⟩
      · contradiction
  · rintro ⟨saved, rfl⟩
    exact resolve_whole codec hash catalog applyStep x saved

def catalogRepresentation :
    Representation { x : A // registered codec hash catalog x } Digest where
  encode x := address codec hash x.val
  decode d :=
    match found : resolve codec hash catalog applyStep (A := A) (B := A) ⟨d, .whole⟩ with
    | none => none
    | some x =>
      have saved := ((resolve_whole_iff codec hash catalog applyStep d x).mp found).1
      some ⟨x, saved⟩
  roundtrip := by
    rintro ⟨x, saved⟩
    dsimp only
    have expected := (resolve_whole_iff codec hash catalog applyStep _ x).mpr ⟨saved, rfl⟩
    split
    · rename_i missing
      rw [expected] at missing
      contradiction
    · rename_i y found
      rw [expected] at found
      cases Option.some.inj found
      rfl
  canonical := by
    intro d stored
    dsimp only
    split
    · intro impossible
      contradiction
    · rename_i y found
      intro accepted
      cases accepted
      exact ((resolve_whole_iff codec hash catalog applyStep d y).mp found).2

variable {Occurrence : Type u} {Application : Type v}

abbrev Admitted (allow : Application → Prop) :=
  { a : Application // allow a }

abbrev AuthorizedAt (issued : Occurrence → Application → Prop) (o : Occurrence) :=
  { a : Application // issued o a }

abbrev Grant (issued : Occurrence → Application → Prop) :=
  (o : Occurrence) × AuthorizedAt issued o

variable (issued : Occurrence → Application → Prop)

/-- Retain the fact that some authorization exists, but forget which one. -/
def forget (g : Grant issued) : Admitted (fun a => ∃ o, issued o a) :=
  ⟨g.2.val, g.1, g.2.property⟩

theorem forget_injective_iff :
    Function.Injective (forget issued) ↔
    ∀ a i j, issued i a → issued j a → i = j := by
  constructor
  · intro unique a i j first second
    have same : forget issued ⟨i, a, first⟩ = forget issued ⟨j, a, second⟩ :=
      Subtype.ext rfl
    exact congrArg Sigma.fst (unique same)
  · rintro once ⟨i, a, first⟩ ⟨j, b, second⟩ same
    have sameApplication : a = b := congrArg Subtype.val same
    subst b
    have sameOccurrence := once a i j first second
    subst j
    rfl

section Positions

abbrev Bijective {X : Type u} {Y : Type v} (f : X → Y) :=
  Function.Injective f ∧ Function.Surjective f

variable {Position : Type u} {Value : Type v} (bound : Position → Value → Prop)

/-- Keep just the position, with a proof that it has a binding. -/
def position (grant : Grant bound) : { p : Position // ∃ x, bound p x } :=
  ⟨grant.1, grant.2.val, grant.2.property⟩

/-- A position suffices exactly when it determines one value. -/
theorem position_bijective_iff :
    Bijective (position bound) ↔
      ∀ p x y, bound p x → bound p y → x = y := by
  constructor
  · rintro ⟨unique, _⟩ p x y first second
    have same : position bound ⟨p, x, first⟩ = position bound ⟨p, y, second⟩ :=
      Subtype.ext rfl
    exact congrArg (fun g => g.2.val) (unique same)
  · intro functional
    constructor
    · rintro ⟨p, x, first⟩ ⟨q, y, second⟩ same
      have samePosition : p = q := congrArg Subtype.val same
      subst q
      have sameValue := functional p x y first second
      subst y
      rfl
    · rintro ⟨p, x, saved⟩
      exact ⟨⟨p, x, saved⟩, rfl⟩

/-- A partial lookup already has the required uniqueness property. -/
theorem lookup_suffices (lookup : Position → Option Value) :
    Bijective (position (fun p x => lookup p = some x)) := by
  apply (position_bijective_iff _).mpr
  intro p x y first second
  exact Option.some.inj (first.symm.trans second)

/-- For one fixed catalog and decoder, an existing resolvable reference
    carries enough information to recover the selected value. -/
theorem reference_suffices {A B : Type} {Step : Type → Type → Type}
    (codec : Representation A ByteArray) (hash : HashBytes) (catalog : Catalog)
    (applyStep : ∀ {S T : Type}, Step S T → S → Option T) :
    Bijective (position (fun (ref : ArtifactRef Step A B) value =>
      resolve codec hash catalog applyStep ref = some value)) :=
  lookup_suffices (resolve codec hash catalog applyStep)

/-- In a single growing history, every retained original address keeps
    its binding when new entries are appended. -/
theorem address_survives_append {V : Type}
    (owner : MetricAddress.Owner) (rows later : List V)
    {page : List (MetricAddress.Address × V)}
    (valid : page ⊆ MetricAddress.indexed owner rows)
    {addr : MetricAddress.Address} {value : V} (shown : (addr, value) ∈ page) :
    (addr, value) ∈ MetricAddress.indexed owner (rows ++ later) := by
  obtain ⟨owned, found⟩ := MetricAddress.retained owner rows valid shown
  obtain ⟨within, _⟩ := List.getElem?_eq_some_iff.mp found
  apply (MetricAddress.indexed_iff owner (rows ++ later) addr value).mpr
  exact ⟨owned, (List.getElem?_append_left within).trans found⟩

/-- A typed selector for an original position within one fixed ordered record. -/
inductive At (X : Type) : Type → Type → Type where
  | entry (index : Nat) : At X (List X) X

def readAt {X : Type} : ∀ {S T : Type}, At X S T → S → Option T
  | _, _, .entry index, entries => entries[index]?

def entryRef {X : Type} (owner : Digest) (index : Nat) :
    ArtifactRef (At X) (List X) X :=
  ⟨owner, .extend .whole (.entry index)⟩

/-- For this canonical selector, the reference distinguishes exactly
    the owner and the original index, even if the values coincide. -/
theorem entry_ref_iff {X : Type} (left right : Digest) (i j : Nat) :
    entryRef (X := X) left i = entryRef right j ↔ left = right ∧ i = j := by
  constructor
  · intro same
    have owners : left = right := congrArg ArtifactRef.digest same
    have paths := congrArg ArtifactRef.selector same
    change Selector.extend .whole (At.entry (X := X) i) =
      Selector.extend .whole (At.entry (X := X) j) at paths
    cases paths
    exact ⟨owners, rfl⟩
  · rintro ⟨rfl, rfl⟩
    rfl

theorem resolve_entry {X : Type} (codec : Representation (List X) ByteArray)
    (hash : HashBytes) (catalog : Catalog) (rows : List X) (index : Nat)
    (saved : registered codec hash catalog rows) :
    resolve codec hash catalog readAt (entryRef (address codec hash rows) index)
      = rows[index]? :=
  resolve_reference codec hash catalog readAt rows
    (.extend .whole (.entry index)) saved

-- Two consumer entries can point to one and the same saved result.
example (result : Digest) : [result, result][0]? = [result, result][1]? := rfl

example (owner : Digest) :
    entryRef (X := Digest) owner 0 ≠ entryRef owner 1 := by
  intro same
  exact (by decide : (0 : Nat) ≠ 1) ((entry_ref_iff (X := Digest) owner owner 0 1).mp same).2

end Positions

section Computations

structure Signature where
  domain : Type
  codomain : domain → Type

abbrev Signature.Implementation (s : Signature) :=
  (x : s.domain) → s.codomain x

abbrev Signature.Observation (s : Signature) :=
  (x : s.domain) × s.codomain x

def Signature.Agrees (s : Signature) (f : s.Implementation)
    (o : s.Observation) : Prop :=
  o.2 = f o.1

def Signature.observe (s : Signature) (f : s.Implementation)
    (x : s.domain) : s.Observation :=
  ⟨x, f x⟩

class Computation (Spec : Type) where
  signature : Spec → Signature

def fixed (A B : Type) : Signature := ⟨A, fun _ => B⟩
example (A B : Type) : (fixed A B).Implementation = (A → B) := rfl

/-- A report is an ordinary computation with an ordered output. -/
abbrev Report (Input Fragment : Type) :=
  (fixed Input (List Fragment)).Implementation

/-- Run each branch against the same input, in the author's order. -/
def collect {I O : Type} (branches : List (I → O)) (x : I) : List O :=
  branches.map fun branch => branch x

theorem report_is_function (I O : Type) :
    Report I O = (I → List O) := rfl

theorem at_position {I O : Type} (branches : List (I → O)) (x : I) (i : Nat) :
    (collect branches x)[i]? = branches[i]?.map (fun f => f x) := by
  exact List.getElem?_map

/-- A string stands for a trusted source reference in this small example. -/
abbrev Cited (A : Type) := String × A

def cite {A B : Type} (f : A → B) (input : Cited A) : Cited B :=
  (input.1, f input.2)

/-- The same input can feed two distinct computations. A replayable record
retains a reference to each computation definition as well as the input. -/
def recorded {A B : Type} (op : Cited (A → B)) (input : Cited A) :
    String × String × B :=
  (op.1, cite op.2 input)

theorem replay_iff {A B : Type} (f g : Cited (A → B)) (x y : Cited A) :
    recorded f x = recorded g y ↔
      f.1 = g.1 ∧ x.1 = y.1 ∧ f.2 x.2 = g.2 y.2 := by
  simp only [recorded, cite, Prod.mk.injEq]

abbrev Result (Producer : Type u) (Fields : Producer → Type v) :=
  (producer : Producer) × Fields producer

theorem result_is_observation (s : Signature) :
    Result s.domain s.codomain = s.Observation := rfl

/-- The domain is the actual producing calls. The input selects the output type. -/
def recordedSignature {P : Type} (s : Signature) (inputs : P → s.domain) : Signature :=
  ⟨P, fun p => s.codomain (inputs p)⟩

theorem result_at_producer {P : Type} (s : Signature) (inputs : P → s.domain) :
    Result P (fun p => s.codomain (inputs p)) = (recordedSignature s inputs).Observation := rfl

structure Record (P : Type u) (F : P → Type v) where
  producer : P
  fields : F producer

variable {P : Type u} {F : P → Type v}
def pack (x : Record P F) : Result P F := ⟨x.producer, x.fields⟩
def unpack (x : Result P F) : Record P F := ⟨x.1, x.2⟩

theorem recover_old (x : Record P F) : unpack (pack x) = x := rfl
theorem recover_new (x : Result P F) : pack (unpack x) = x := rfl

namespace Verification

abbrev Verdict (P : Prop) := Option (Decidable P)

abbrev Verifier {Input : Type u} (spec : Input → Prop) :=
  (x : Input) → Verdict (spec x)

abbrev VerificationResult {Producer : Type u} (checked : Producer → Prop) :=
  Result Producer (fun p => Verdict (checked p))

/-- The verifier uses the same dependent signature as any other computation. -/
def signature {Input : Type} (spec : Input → Prop) : Signature :=
  ⟨Input, fun x => Verdict (spec x)⟩

theorem verifier_is_computation {Input : Type} (spec : Input → Prop) :
    Verifier spec = (signature spec).Implementation := rfl

/-- The producing call determines the subject and evidence that were checked. -/
def record {Input : Type u} {Producer : Type v} {spec : Input → Prop}
    (inputOf : Producer → Input) (check : Verifier spec) (producer : Producer) :
    VerificationResult (fun p => spec (inputOf p)) :=
  ⟨producer, check (inputOf producer)⟩

inductive Tag where
  | passed
  | failed
  | inconclusive
  deriving DecidableEq, Repr

def tag {P : Prop} : Verdict P → Tag
  | some (.isTrue _) => .passed
  | some (.isFalse _) => .failed
  | none => .inconclusive

theorem passed_sound {P : Prop} (v : Verdict P) (h : tag v = .passed) : P := by
  cases v with
  | none => contradiction
  | some decision =>
    cases decision with
    | isTrue proof => exact proof
    | isFalse _ => contradiction

theorem failed_sound {P : Prop} (v : Verdict P) (h : tag v = .failed) : ¬ P := by
  cases v with
  | none => contradiction
  | some decision =>
    cases decision with
    | isTrue _ => contradiction
    | isFalse refutation => exact refutation

theorem no_conflict {P : Prop} (a b : Verdict P)
    (ha : tag a = .passed) (hb : tag b = .failed) : False :=
  failed_sound b hb (passed_sound a ha)

/-- Convert an executable checker with a proved equivalence into a decision. -/
def fromChecker {P : Prop} (test : Bool) (correct : test = true ↔ P) :
    Decidable P :=
  if yes : test = true then .isTrue (correct.mp yes)
  else .isFalse (fun proof => yes (correct.mpr proof))

theorem decisive {P : Prop} (decision : Decidable P) :
    (tag (some decision) = .passed ↔ P) ∧
    (tag (some decision) = .failed ↔ ¬ P) ∧
    tag (some decision) ≠ .inconclusive := by
  cases decision with
  | isTrue proof =>
    constructor
    · exact ⟨fun _ => proof, fun _ => rfl⟩
    constructor
    · constructor
      · intro impossible
        contradiction
      · intro refutation
        exact (refutation proof).elim
    · intro impossible
      contradiction
  | isFalse refutation =>
    constructor
    · constructor
      · intro impossible
        contradiction
      · intro proof
        exact (refutation proof).elim
    constructor
    · exact ⟨fun _ => refutation, fun _ => rfl⟩
    · intro impossible
      contradiction

end Verification

namespace Diagnostic

universe w

variable {Requirement : Type u} {Ref : Type v}

/-- The expected bindings come from an independently admitted application.
The lookup returns none for a reference that cannot supply an accepted binding. -/
abbrev Panel (expected : List Requirement) (resolve : Ref → Option Requirement) :=
  { refs : List Ref // refs.map resolve = expected.map some }

abbrev DiagnosticResult {Producer : Type w}
    (requests : Producer → List Requirement) (resolve : Ref → Option Requirement) :=
  Result Producer (fun p => Panel (requests p) resolve)

/-- The same result shape accepts the higher-universe typed references of §13. -/
abbrev ReferencedPanel {Producer : Type w} {Step : Type → Type → Type}
    {SavedMetric : Type}
    (requests : Producer → List Requirement)
    (resolve : ArtifactRef Step SavedMetric SavedMetric → Option Requirement) :=
  DiagnosticResult requests resolve

def signature {Input Need R : Type}
    (requests : Input → List Need) (resolve : R → Option Need) : Signature :=
  ⟨Input, fun x => Panel (requests x) resolve⟩

theorem diagnostic_is_result {P Need R : Type}
    (requests : P → List Need) (resolve : R → Option Need) :
    DiagnosticResult requests resolve = (signature requests resolve).Observation := rfl

/-- One equality enforces the length and every binding at its original position. -/
theorem coverage_iff (expected : List Requirement) (resolve : Ref → Option Requirement)
    (refs : List Ref) :
    refs.map resolve = expected.map some ↔
      refs.length = expected.length ∧
      ∀ (i : Nat) (need : Requirement), expected[i]? = some need →
        ∃ ref, refs[i]? = some ref ∧ resolve ref = some need := by
  constructor
  · intro covered
    constructor
    · simpa only [List.length_map] using congrArg List.length covered
    · intro i need requested
      have here := congrArg (fun xs : List (Option Requirement) => xs[i]?) covered
      simp only [List.getElem?_map, requested, Option.map_some] at here
      cases found : refs[i]? with
      | none =>
        rw [found] at here
        contradiction
      | some ref =>
        rw [found] at here
        exact ⟨ref, rfl, Option.some.inj here⟩
  · rintro ⟨sameLength, each⟩
    apply List.ext_getElem?
    intro i
    rw [List.getElem?_map, List.getElem?_map]
    cases requested : expected[i]? with
    | none =>
      have outside := List.getElem?_eq_none_iff.mp requested
      rw [List.getElem?_eq_none_iff.mpr (sameLength.symm ▸ outside)]
      rfl
    | some need =>
      obtain ⟨ref, found, matchesNeed⟩ := each i need requested
      rw [found]
      exact congrArg some matchesNeed

/-- Pin a particular evaluation when replaying a previously recorded diagnostic. -/
def pinned (resolve : Ref → Option Requirement) (ref : Ref) :
    Option (Requirement × Ref) :=
  (resolve ref).map fun requested => (requested, ref)

/-- Pinned replay preserves both the requested bindings and the exact uses. -/
theorem pinned_iff (expected : List (Requirement × Ref))
    (resolve : Ref → Option Requirement) (refs : List Ref) :
    refs.map (pinned resolve) = expected.map some ↔
      refs.map resolve = (expected.map Prod.fst).map some ∧
      refs = expected.map Prod.snd := by
  induction expected generalizing refs with
  | nil => cases refs <;> simp
  | cons first rest ih =>
    obtain ⟨need, original⟩ := first
    cases refs with
    | nil => simp
    | cons ref more =>
      change (pinned resolve ref :: more.map (pinned resolve) =
        some (need, original) :: rest.map some) ↔ _
      rw [List.cons.injEq, ih]
      cases h : resolve ref <;>
        simp [pinned, h, and_assoc, and_left_comm]

end Diagnostic

end Computations

namespace Citation

variable {State Key Owner Slot Value : Type}

/-- A key determines a fact if equal keys force equal facts. -/
def Determines (key : State → Key) (fact : State → Value) : Prop :=
  ∀ x y, key x = key y → fact x = fact y

/-- A citation must distinguish all and only changes in the cited fact. -/
def Exact (key : State → Key) (fact : State → Value) : Prop :=
  Determines key fact ∧ Determines fact key

theorem selection_criterion
    (key : State → Key) (owner : State → Owner) (slot : State → Slot) :
    Exact key (fun x => (owner x, slot x)) ↔
      Determines key owner ∧ Determines key slot ∧
        (∀ x y, owner x = owner y → slot x = slot y → key x = key y) := by
  constructor
  · rintro ⟨recover, stable⟩
    refine ⟨?_, ?_, ?_⟩
    · exact fun x y same => congrArg Prod.fst (recover x y same)
    · exact fun x y same => congrArg Prod.snd (recover x y same)
    · exact fun x y sameOwner sameSlot =>
        stable x y (Prod.ext sameOwner sameSlot)
  · rintro ⟨recoverOwner, recoverSlot, stable⟩
    constructor
    · exact fun x y same =>
        Prod.ext (recoverOwner x y same) (recoverSlot x y same)
    · exact fun x y same =>
        stable x y (congrArg Prod.fst same) (congrArg Prod.snd same)

/-- A second identifier adds no distinctions precisely when it is derivable. -/
theorem extra_identifier
    (key : State → Key) (extra : State → Value) :
    Exact (fun x => (key x, extra x)) key ↔ Determines key extra := by
  constructor
  · exact fun h x y same => congrArg Prod.snd (h.2 x y same)
  · intro derive
    exact ⟨fun _ _ same => congrArg Prod.fst same,
      fun x y same => Prod.ext same (derive x y same)⟩

/-- A target recovers the slot that cited it exactly when each target
    occurs in at most one slot in the domain under consideration. -/
theorem target_recovers_slot (target : Slot → Value) :
    Determines target id ↔ Function.Injective target := by
  constructor
  · exact fun recover {_ _} same => recover _ _ same
  · exact fun unique _ _ same => unique same

/-- The same target in two distinct slots witnesses loss of provenance. -/
theorem two_uses (target : Slot → Value) (first second : Slot)
    (distinct : first ≠ second) (shared : target first = target second) :
    ¬ Determines target id := by
  intro recover
  exact distinct (recover first second shared)

end Citation

end Ontology
