import Portable.Decoder
import Portable.Certification.OutputCheck

/-! Signed enclosures for independent CPU replay. The coordinate grid is
integral before normalization by the source scale and the group size. -/
namespace Portable.Certification.Arithmetic
open OutputCheck

def block (x : Int) (k : Nat) : Int × Int :=
  let size := (2:Int)^k
  let low := x / size * size
  (low, low + size - 1)

theorem signed_block (x : Int) (k : Nat) :
    (block x k).1 ≤ x ∧ x ≤ (block x k).2 ∧ (block x k).1 ≤ (block x k).2 := by
  have pos : 0 < (2:Int)^k := Int.pow_pos (by decide)
  have lo := Int.emod_nonneg x (Int.ne_of_gt pos)
  have hi := Int.emod_lt_of_pos x pos
  have eq := Int.emod_add_ediv_mul x ((2:Int)^k)
  unfold block
  dsimp only
  omega

theorem singleton (x : Int) : block x 0 = (x,x) := by simp [block]

abbrev Range := Rat × Rat
def inside (x : Rat) (a : Range) : Prop := a.1 ≤ x ∧ x ≤ a.2

def times (a b : Range) : Range :=
  let p := a.1 * b.1
  let q := a.1 * b.2
  let r := a.2 * b.1
  let s := a.2 * b.2
  (min (min p q) (min r s), max (max p q) (max r s))

private theorem edge {x : Rat} {a : Range} (h : inside x a) (y : Rat) :
    (a.1*y ≤ x*y ∧ x*y ≤ a.2*y) ∨ (a.2*y ≤ x*y ∧ x*y ≤ a.1*y) := by
  by_cases pos : 0 ≤ y
  · exact .inl ⟨Rat.mul_le_mul_of_nonneg_right h.1 pos, Rat.mul_le_mul_of_nonneg_right h.2 pos⟩
  have neg : 0 ≤ -y := by grind
  have := Rat.mul_le_mul_of_nonneg_right h.1 neg
  have := Rat.mul_le_mul_of_nonneg_right h.2 neg
  right
  grind

theorem signed_product {x y : Rat} {a b : Range} (hx : inside x a) (hy : inside y b) :
    inside (x*y) (times a b) := by
  have h := edge hx y
  have l := edge hy a.1
  have r := edge hy a.2
  simp only [inside, times, Rat.mul_comm y, Rat.mul_comm b.1, Rat.mul_comm b.2] at *
  grind

theorem sum_range {x y : Rat} {a b : Range} (hx : inside x a) (hy : inside y b) :
    inside (x+y) (a.1+b.1, a.2+b.2) ∧ inside (x-y) (a.1-b.2, a.2-b.1) := by
  unfold inside at *
  grind

theorem guarded_mean {x : Rat} {a : Range} (hx : inside x a) (d : Rat) (pos : 0 < d) :
    inside (x/d) (a.1/d, a.2/d) := by
  unfold inside at *
  have h : 0 ≤ d⁻¹ := Rat.le_of_lt (Rat.inv_pos.mpr pos)
  simp only [Rat.div_def]
  exact ⟨Rat.mul_le_mul_of_nonneg_right hx.1 h, Rat.mul_le_mul_of_nonneg_right hx.2 h⟩

/-- A proposed bound is useful only if replay independently reconstructs it.
Exact verification remains mandatory for the released fields. -/
def sign (x : Rat) : Int := if x < 0 then -1 else if x = 0 then 0 else 1

def sameCell (a : Range) (bits : Nat) (s : Int) : Bool :=
  decide (sign a.1 = s ∧ sign a.2 = s) &&
  Binary64.accepts a.1 bits && Binary64.accepts a.2 bits

abbrev Ratio := Int × Nat
abbrev Evidence := Ratio × Ratio × Ratio × Nat × Int × Bool

def decode (p : Ratio) : Rat := (p.1 : Rat) / (p.2 : Rat)

def checked (item : Evidence) : Bool :=
  let (q, l, h, bits, s, retry) := item
  let a := (decode l, decode h)
  decide (0 < q.2 ∧ 0 < l.2 ∧ 0 < h.2 ∧
    a.1 ≤ decode q ∧ decode q ≤ a.2 ∧ sign (decode q) = s ∧
    retry = !sameCell a bits s) && Binary64.accepts (decode q) bits

def canonical (item : Evidence) : Prop :=
  let (q, l, h, bits, s, retry) := item
  let a := (decode l, decode h)
  0 < q.2 ∧ 0 < l.2 ∧ 0 < h.2 ∧ inside (decode q) a ∧
    sign (decode q) = s ∧ retry = !sameCell a bits s ∧
    Binary64.encode (decode q) = some bits

theorem checked_iff (item : Evidence) : checked item = true ↔ canonical item := by
  simp only [checked, canonical, inside, Bool.and_eq_true, decide_eq_true_eq,
    Binary64.encode_correct, and_assoc]

/-- Prices and the ordered decisions are reconstructed by the parent. Bounds
can never change eligibility or replace a canonical final-word check. -/
def independent (costs : List Nat) (i : Nat) (xs : List Evidence) : Bool :=
  minimum costs i && !xs.isEmpty && xs.all checked

theorem decisions_iff (costs : List Nat) (i : Nat) (xs : List Evidence) :
    independent costs i xs = true ↔
    (∃ c, costs[i]? = some c ∧ (∀ p ∈ costs.take i, c < p) ∧
      (∀ p ∈ costs.drop (i+1), c ≤ p)) ∧
    xs ≠ [] ∧ ∀ x ∈ xs, canonical x := by
  simp [independent, minimum_iff, checked_iff, and_assoc]

def checkPacket (raw : Lean.Json) : Except String Bool := do
  let (costs, i, xs) ← Lean.fromJson? (α := List Nat × Nat × List Evidence) raw
  return independent costs i xs


open Portable.Output Portable.Optimization

abbrev FieldEvidence := String × Evidence

def claimed (xs : List FieldEvidence) : Results :=
  xs.map fun (name, item) => (name, decode item.1)

def proposed (xs : List FieldEvidence) : MetricResult :=
  xs.map fun (name, item) => (name, .binary64 item.2.2.2.1)

/-- The executable parent gate. Its two report arguments are decoded separately
from the requested operands. The certificate fixes each named exact result,
its classification and the word to which both workers are committed. -/
def release (job : Decoder.Job) (left right : MetricResult)
    (costs : List Nat) (i : Nat) (xs : List FieldEvidence) : Bool :=
  decide (expectedResults job.request job.inputs = some (claimed xs) ∧
    left = proposed xs ∧ right = left) &&
  checkFields (claimed xs) left && independent costs i (xs.map Prod.snd)

theorem independent_acceptance_iff (job : Decoder.Job) (left right : MetricResult)
    (costs : List Nat) (i : Nat) (xs : List FieldEvidence) :
    release job left right costs i xs = true ↔
    expectedResults job.request job.inputs = some (claimed xs) ∧
    left = proposed xs ∧ right = left ∧ encodeFields (claimed xs) = some left ∧
    (∃ c, costs[i]? = some c ∧ (∀ p ∈ costs.take i, c < p) ∧
      (∀ p ∈ costs.drop (i+1), c ≤ p)) ∧
    xs ≠ [] ∧ ∀ x ∈ xs, canonical x.2 := by
  have extract : (∀ e ∈ xs.map Prod.snd, canonical e) ↔ ∀ x ∈ xs, canonical x.2 := by
    constructor
    · exact fun h x hx => h x.2 (List.mem_map.mpr ⟨x, hx, rfl⟩)
    · intro h e he
      obtain ⟨x, hx, rfl⟩ := List.mem_map.mp he
      exact h x hx
  simp only [release, Bool.and_eq_true, decide_eq_true_eq, checkFields_iff,
    decisions_iff, extract, Ne, List.map_eq_nil_iff, and_assoc]

theorem original_correct (job : Decoder.Job) (left right : MetricResult)
    (costs : List Nat) (i : Nat) (xs : List FieldEvidence)
    (h : release job left right costs i xs = true) :
    Output.canonical job.request job.inputs = some left ∧ right = left := by
  obtain ⟨source, _, same, enc, _⟩ := (independent_acceptance_iff ..).mp h
  exact ⟨by simp [Output.canonical, source, enc], same⟩

def checkOriginal (raw : Lean.Json) : Except String Bool := do
  let (text, left, right, costs, i, xs) ← Lean.fromJson?
    (α := String × String × String × List Nat × Nat × List FieldEvidence) raw
  let job ← Decoder.readJob text 64
  return release job (← Decoder.readMetricResult left)
    (← Decoder.readMetricResult right) costs i xs

end Portable.Certification.Arithmetic
