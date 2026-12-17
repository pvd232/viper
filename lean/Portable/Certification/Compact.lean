import Portable.Certification.Resident

/-! Compilation over the authorized roles of a single resident call. -/
namespace Portable.Certification.Compact
open Resident Prepared
variable {n : Nat} (u : Rat) (rows : Nat → Option (ZRow n))

/-- An instruction closes over its validated operands. A slot is an earlier action.
This is the functional interpretation of the evaluator's append-only value array. -/
inductive Code where
  | product (left right : Vec)
  | scale (k : Rat) (child : Code)
  | combine (op : Rat → Rat → Rat) (left right : Code)

def lower : Field → Code
  | .dot a b => .product a b
  | .scale k x => .scale k (lower x)
  | .add x y => .combine (· + ·) (lower x) (lower y)
  | .sub x y => .combine (· - ·) (lower x) (lower y)

/-- Emit dependencies before the consumer. Both operands must succeed. -/
def run : Code → Option Rat
  | .product a b => scalar rows (packed u) (.dot a b)
  | .scale k c => do return k * (← run c)
  | .combine op a b => do return op (← run a) (← run b)

theorem correct (f : Field) :
    run u rows (lower f) = scalar (source u rows) exact f := by
  rw [field_eq]
  induction f with
  | dot => rfl
  | scale k x hx => simp only [lower,run,hx,scalar]
  | add x y hx hy | sub x y hx hy => simp only [lower,run,hx,hy,scalar]

theorem ordered (fs : List Field) :
    (fs.map lower).mapM (run u rows) = fs.mapM (scalar (source u rows) exact) := by
  induction fs with
  | nil => rfl
  | cons f fs ih => simp only [List.map_cons,List.mapM_cons,correct,ih]

/-- An unordered dot may be shared even when one operand is missing. -/
theorem reverse (a b : Vec) :
    scalar rows (packed u) (.dot a b) = scalar rows (packed u) (.dot b a) := by
  simp only [scalar]
  cases vector rows a <;> cases vector rows b <;> simp [packed,dotZ,List.map_ofFn,
    Function.comp_def,Int.mul_comm]

/-- Restoring a common power of two after a column block is exact. -/
theorem restore (ps : List (Int × Int)) (d : Nat) :
    dotZ (ps.map fun p => (p.1 * 2^d, p.2 * 2^d)) = dotZ ps * 2^(2*d) := by
  induction ps with
  | nil => simp [dotZ]
  | cons p ps ih =>
    simp only [dotZ,List.map_cons,List.sum_cons] at ih ⊢
    rw [Int.add_mul, ih]
    simp only [Nat.two_mul,Int.pow_add]
    ac_rfl

/-- The same absolute bound covers each prefix and any permutation of a block. -/
theorem bound (ps : List (Int × Int)) (cap : Nat)
    (h : ∀ p ∈ ps, p.1.natAbs * p.2.natAbs ≤ cap) :
    (dotZ ps).natAbs ≤ ps.length * cap := by
  induction ps with
  | nil => simp [dotZ]
  | cons p ps ih =>
    have head := h p (by simp)
    have tail := ih (fun q hq => h q (by simp [hq]))
    rw [List.length_cons,Nat.succ_mul,Nat.add_comm]
    change (p.1 * p.2 + dotZ ps).natAbs ≤ _
    apply Nat.le_trans (Int.natAbs_add_le _ _)
    rw [Int.natAbs_mul]
    exact Nat.add_le_add head tail

theorem safe (ps : List (Int × Int)) (peak width bits : Nat)
    (count : ps.length ≤ width)
    (h : ∀ p ∈ ps, p.1.natAbs ≤ peak ∧ p.2.natAbs ≤ peak)
    (limit : width * (peak*peak) < 2^bits) :
    (dotZ ps).natAbs < 2^bits := by
  apply Nat.lt_of_le_of_lt _ limit
  exact Nat.le_trans (bound ps _ (fun p hp => Nat.mul_le_mul (h p hp).1 (h p hp).2))
    (Nat.mul_le_mul_right _ count)

end Portable.Certification.Compact
