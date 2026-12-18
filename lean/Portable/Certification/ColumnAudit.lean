import Portable.Certification.Screen

/-! Offline audit of signed binary32 output words. The independent evaluator
reads the original operands from the packet, never compiler intermediates. -/
namespace Portable.Certification.ColumnAudit
open Screen

def scale : Int := 2^149

/-- Signed numerator and positive denominator. Zero denominator signals rejection. -/
def fraction (n d : Int) : Int × Nat :=
  (if d < 0 then -n else n, d.natAbs)

def target (op : Nat) (xs : List Int) : Int × Nat :=
  let w := xs.length
  let a := xs[0]?.getD 0
  let b := xs[1]?.getD 0
  let c := xs[2]?.getD 0
  match op with
  | 0 => fraction xs.sum scale
  | 1 => fraction xs.sum (scale*w)
  | 2 => fraction ((xs.take (w/2)).zipWith (· * ·) (xs.drop (w/2))).sum (scale^2)
  | 3 => fraction xs.prod (scale^w)
  | 4 => fraction (a^3) (scale^3)
  | 5 => fraction (a*b+c*scale) (scale*(a+b))
  | 6 => fraction (a*b+a*c) (scale^2)
  | 7 => fraction (3*a+scale) (3*scale)
  | 8 => fraction (a*b+c*scale) (scale^2)
  | _ => (0, 0)

/-- Match the sign of the exact value, including underflow to signed zero.
The magnitude lattice uses units of 2^-149. -/
def accept (q : Int × Nat) (word : Nat) : Bool :=
  decide (0 < q.2 ∧ word / 2^31 = (if q.1 < 0 then 1 else 0)) &&
  cell (q.1.natAbs * 2^149) q.2 (word % 2^31)

def Correct (q : Int × Nat) (word : Nat) : Prop :=
  0 < q.2 ∧ word / 2^31 = (if q.1 < 0 then 1 else 0) ∧
  NearestEven (q.1.natAbs * 2^149) q.2 (word % 2^31)

theorem accept_sound {q : Int × Nat} {word : Nat} (h : accept q word = true) :
    Correct q word := by
  simp only [accept, Bool.and_eq_true, decide_eq_true_eq] at h
  exact ⟨h.1.1, h.1.2, global_nearest h.1.1 h.2⟩

/-- VCA1 header contains opcode, row count and total words per input row.
For dot the two equal-length vectors are concatenated within each row. -/
def shapeOK (a : ByteArray) : Prop :=
  let op := u32 a 4
  let m := width a
  u32 a 0 = 0x31414356 ∧ 0 < rows a ∧ 0 < m ∧
  a.size = 16 + 4*rows a*(m+1) ∧ op ≤ 8 ∧
  (op = 2 → m % 2 = 0) ∧ (op = 3 → m ≤ 64) ∧
  (op = 4 ∨ op = 7 → m = 1) ∧ (op = 5 ∨ op = 6 ∨ op = 8 → m = 3)

instance (a : ByteArray) : Decidable (shapeOK a) := by unfold shapeOK; infer_instance

def inputs (a : ByteArray) (i : Nat) : List Nat :=
  (List.range (width a)).map fun j => u32 a (16+4*(i*width a+j))

def result (a : ByteArray) (i : Nat) := u32 a (16+4*(rows a*width a+i))

def verifyColumns (a : ByteArray) : Bool :=
  decide (shapeOK a) && (List.range (rows a)).all fun i =>
    let xs := inputs a i
    xs.all finite && accept (target (u32 a 4) (xs.map units32)) (result a i)

theorem packet_correct {a : ByteArray} (h : verifyColumns a = true) :
    shapeOK a ∧ ∀ i < rows a, (∀ u ∈ inputs a i, finite u = true) ∧
    Correct (target (u32 a 4) ((inputs a i).map units32)) (result a i) := by
  simp only [verifyColumns, Bool.and_eq_true, decide_eq_true_eq, List.all_eq_true,
    List.mem_range] at h
  exact ⟨h.1, fun i hi => ⟨(h.2 i hi).1, accept_sound (h.2 i hi).2⟩⟩

end Portable.Certification.ColumnAudit
