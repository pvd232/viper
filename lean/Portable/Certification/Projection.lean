import Lean.Data.Json
import Portable.Evaluation

/-! Source interpretation after authenticated NPZ decoding. A keyed matrix
has one table. A tensor has one table per restart. Identity commits to the
producer, inventory, artifact, interpretation, dimensions and array digests. -/
namespace Portable.Certification.Projection

structure Source where
  identity : String
  tensor : Bool
  axis : List String
  width : Nat
  labels : List (List Int)
  words : List (List (Array Nat))
  deriving Lean.FromJson

structure Selection where
  restart : Nat
  keys : List Int
  deriving DecidableEq, Lean.FromJson

structure Member where
  restart : Nat
  column : Nat
  label : Int
  words : Array Nat
  deriving DecidableEq, Lean.FromJson

structure Reply where
  identity : String
  axis : List String
  selection : List Selection
  groups : List (List Member)
  deriving DecidableEq, Lean.FromJson

def ValidSource (s : Source) : Prop :=
  s.identity ≠ "" ∧ s.axis.Nodup ∧ "" ∉ s.axis ∧
  s.words.length = s.labels.length ∧
  (s.tensor = false → s.labels.length = 1) ∧
  (∀ row ∈ s.labels, row.length = s.width ∧
    (s.tensor = false → row.Nodup ∧ ∀ k ∈ row, 0 ≤ k)) ∧
  ∀ table ∈ s.words, table.length = s.width ∧
    ∀ v ∈ table, v.size = s.axis.length ∧
      v.all (fun w => decide (w < 2^32 ∧ w / 2^23 % 256 ≠ 255)) = true

instance (s : Source) : Decidable (ValidSource s) := by
  unfold ValidSource
  infer_instance

/-- Enumerate the original assignment row before filtering. Never number a
filtered group again or use a label as the position of a vector. -/
def members (s : Source) (q : Selection) : List Member :=
  let labels := s.labels[q.restart]?.getD []
  let vectors := s.words[q.restart]?.getD []
  ((labels.zip vectors).zipIdx.filter fun p => q.keys.contains p.1.1).map fun p =>
    ⟨q.restart, p.2, p.1.1, p.1.2⟩

def Authorized (s : Source) (q : Selection) : Prop :=
  q.restart < s.labels.length ∧
  if s.tensor then q.keys.length = 1 ∧ members s q ≠ []
  else q.keys ≠ [] ∧ q.keys.Nodup ∧ (members s q).map Member.label = q.keys

instance (s : Source) (q : Selection) : Decidable (Authorized s q) := by
  unfold Authorized
  infer_instance

def Valid (s : Source) (qs : List Selection) : Prop :=
  ValidSource s ∧ ∀ q ∈ qs, Authorized s q

def accept (s : Source) (qs : List Selection) (p : Reply) : Bool :=
  decide (ValidSource s) && qs.all (fun q => decide (Authorized s q)) &&
    decide (p = ⟨s.identity, s.axis, qs, qs.map (members s)⟩)

/-- Read through both the use index and the local position. -/
def read (p : Reply) (useIndex localIndex : Nat) : Option Member := do
  let group ← p.groups[useIndex]?
  group[localIndex]?

theorem projection_preserves_occurrences (s : Source) (qs : List Selection) (p : Reply) :
    accept s qs p = true ↔
    Valid s qs ∧ p.identity = s.identity ∧ p.axis = s.axis ∧ p.selection = qs ∧
    p.groups = qs.map (members s) ∧
    ∀ i j, read p i j = (qs[i]?.bind fun q => (members s q)[j]?) := by
  simp only [accept, Bool.and_eq_true, decide_eq_true_eq, List.all_eq_true, Valid]
  constructor
  · rintro ⟨h, rfl⟩
    refine ⟨h, rfl, rfl, rfl, rfl, ?_⟩
    intro i j
    simp [read, List.getElem?_map, Option.bind_map, Function.comp_def]
  · rintro ⟨h, h1, h2, h3, h4, _⟩
    exact ⟨h, by cases p; simp_all⟩

theorem invalid_rejected (s : Source) (qs : List Selection) (p : Reply)
    (h : ¬ Valid s qs) : accept s qs p = false := by
  simp [← Bool.not_eq_true, projection_preserves_occurrences, h]

/-- Every emitted coordinate and word is read at the pre-filter source index. -/
theorem original_index (s : Source) (q : Selection) (m : Member)
    (h : m ∈ members s q) :
    m.restart = q.restart ∧ m.label ∈ q.keys ∧
    (s.labels[m.restart]?.getD [])[m.column]? = some m.label ∧
    (s.words[m.restart]?.getD [])[m.column]? = some m.words := by
  unfold members at h
  obtain ⟨⟨⟨k,v⟩,i⟩, hi, rfl⟩ := List.mem_map.mp h
  obtain ⟨pos, key⟩ := List.mem_filter.mp hi
  simp only [List.mem_zipIdx_iff_getElem?] at pos
  exact ⟨rfl, by simpa using key, List.getElem?_zip_eq_some.mp pos⟩

/-- Conversely, every requested original pair is present, even when the
same bits or assignment occur in other columns. -/
theorem complete_index (s : Source) (q : Selection) (i : Nat) (k : Int) (v : Array Nat)
    (key : k ∈ q.keys)
    (label : (s.labels[q.restart]?.getD [])[i]? = some k)
    (bits : (s.words[q.restart]?.getD [])[i]? = some v) :
    (⟨q.restart, i, k, v⟩ : Member) ∈ members s q := by
  unfold members
  apply List.mem_map.mpr
  refine ⟨((k,v),i), List.mem_filter.mpr ⟨?_, by simpa using key⟩, rfl⟩
  exact List.mem_zipIdx_iff_getElem?.mpr (List.getElem?_zip_eq_some.mpr ⟨label, bits⟩)

/-- Strictly increasing original columns exclude both duplication and reordering.
The same selection can still appear repeatedly in the outer list of uses. -/
theorem source_order (s : Source) (q : Selection) :
    (members s q).Pairwise (fun a b => a.column < b.column) := by
  unfold members
  apply List.pairwise_map.mpr
  apply List.Pairwise.filter
  rw [List.pairwise_iff_getElem]
  intros
  simp [List.getElem_zipIdx]
  assumption

/-- Bind a checked local occurrence directly to a v1 evaluator row. -/
def binding (p : Reply) (useIndex localIndex : Nat) (role : Exact.InputRole) :
    Option Exact.Binding :=
  (read p useIndex localIndex).map fun m => ⟨role, p.axis, m.words⟩

theorem binding_correct (s : Source) (qs : List Selection) (p : Reply)
    (ok : accept s qs p = true) (i j : Nat) (role : Exact.InputRole) :
    binding p i j role =
      (qs[i]?.bind fun q => (members s q)[j]?).map
        (fun m => (⟨role, s.axis, m.words⟩ : Exact.Binding)) := by
  obtain ⟨_, _, axis, _, _, localRead⟩ := (projection_preserves_occurrences _ _ _).mp ok
  simp only [binding, localRead, axis]

def decodeReply (text : String) : Except String Reply := do
  Lean.fromJson? (← Lean.Json.parse text)

def replay (s : Source) (qs : List Selection) (text : String) : Bool :=
  match decodeReply text with
  | .ok p => accept s qs p
  | .error _ => false

theorem replay_iff (s : Source) (qs : List Selection) (text : String) :
    replay s qs text = true ↔
    ∃ p, decodeReply text = .ok p ∧ Valid s qs ∧ p.identity = s.identity ∧
      p.axis = s.axis ∧ p.selection = qs ∧ p.groups = qs.map (members s) := by
  unfold replay
  cases h : decodeReply text with
  | error _ => simp
  | ok p =>
    simp only [Except.ok.injEq, projection_preserves_occurrences]
    constructor
    · exact fun ⟨a,b,c,d,e,_⟩ => ⟨p,rfl,a,b,c,d,e⟩
    · rintro ⟨_,rfl,a,b,c,d,e⟩
      refine ⟨a,b,c,d,e,?_⟩
      simp [read, e, List.getElem?_map, Option.bind_map, Function.comp_def]

private def bank (tensor : Bool) : Source :=
  ⟨"fixture", tensor, ["x"], 2, [[4,9]], [[#[0],#[0]]]⟩

private def first : Member := ⟨0,0,4,#[0]⟩
private def last : Member := ⟨0,1,9,#[0]⟩
private def q : Selection := ⟨0,[4]⟩
private def answer (ms : List Member) : Reply := ⟨"fixture",["x"],[q],[ms]⟩

set_option maxRecDepth 4096 in
theorem boundary_witnesses :
    accept (bank false) [q] (answer [first]) = true ∧
    accept (bank true) [q] (answer [first]) = true ∧
    accept (bank false) [q] (answer [last]) = false ∧
    accept (bank true) [q] (answer []) = false ∧
    accept (bank true) [q] (answer [first, first]) = false ∧
    accept { bank true with labels := [[4]] } [q] (answer [first]) = false ∧
    accept { bank false with labels := [[4,4]] } [q] (answer [first]) = false ∧
    accept (bank true) [⟨1,[4]⟩] (answer [first]) = false := by decide +kernel

set_option maxRecDepth 4096 in
theorem repeated_use_witness :
    let s := { bank true with labels := [[4,4]] }
    let second := { last with label := 4 }
    let group := [first, second]
    let p : Reply := ⟨"fixture", ["x"], [q,q], [group,group]⟩
    accept s [q,q] p = true ∧ read p 1 1 = some second ∧ read p 1 2 = none ∧
    accept s [q,q] { p with groups := [group, [second, first]] } = false ∧
    accept s [q,q] { p with groups := [group, [first]] } = false ∧
    accept s [q,q] { p with identity := "stale" } = false ∧
    accept s [q,q] { p with axis := ["other"] } = false := by decide +kernel

end Portable.Certification.Projection
