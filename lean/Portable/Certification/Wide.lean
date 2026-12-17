import Portable.Certification.Prepared

/-! A coarse dot and a residue suffice when the signed correction fits. -/
namespace Portable.Certification.Prepared

/-- A wrapping 64-bit dot still supplies the exact low word. -/
theorem dot_residue (pairs : List (Int × Int)) :
    (dot64 pairs).toInt % (↑(2^64 : Nat) : Int) = dotZ pairs % (↑(2^64 : Nat) : Int) := by
  induction pairs with
  | nil => simp [dot64, dotZ]
  | cons p rest ih =>
    rcases p with ⟨x,y⟩
    change (dot64 ((x,y) :: rest)).toInt % (↑(2^64 : Nat) : Int) = (x*y + dotZ rest) % (↑(2^64 : Nat) : Int)
    rw [dot64, Int64.toInt_add, Int64.toInt_mul, Int64.toInt_ofInt, Int64.toInt_ofInt]
    rw [Int.bmod_emod, Int.add_emod]
    rw [Int.bmod_emod, Int.mul_emod (x.bmod _) (y.bmod _)]
    rw [Int.bmod_emod, Int.bmod_emod]
    rw [← Int.mul_emod]
    rw [ih, ← Int.add_emod]

/-- If u and v are shift bases, x = u*h + r and y = v*k + s.
The per-coordinate error uses magnitudes, so signs can be arbitrary. -/
theorem product_error (x y u v : Int) (hu : 0 < u) (hv : 0 < v)
    (a b : Nat) (hx : x.natAbs ≤ a) (hy : y.natAbs ≤ b) :
    (x*y - (x/u)*(y/v)*(u*v)).natAbs ≤
      a * (v.toNat-1) + b * (u.toNat-1) + (u.toNat-1)*(v.toNat-1) := by
  have rem (z d : Int) (hd : 0 < d) : (z % d).natAbs ≤ d.toNat - 1 := by
    have := Int.emod_nonneg z (by omega : d ≠ 0)
    have := Int.emod_lt_of_pos z hd
    omega
  have eq : x*y - (x/u)*(y/v)*(u*v) =
      x*(y%v) + y*(x%u) - (x%u)*(y%v) := by
    have ex := Int.emod_add_mul_ediv x u
    have ey := Int.emod_add_mul_ediv y v
    grind
  rw [eq]
  apply Nat.le_trans (Int.natAbs_sub_le _ _)
  apply Nat.add_le_add
  · apply Nat.le_trans (Int.natAbs_add_le _ _)
    rw [Int.natAbs_mul, Int.natAbs_mul]
    exact Nat.add_le_add (Nat.mul_le_mul hx (rem y v hv)) (Nat.mul_le_mul hy (rem x u hu))
  · rw [Int.natAbs_mul]
    exact Nat.mul_le_mul (rem x u hu) (rem y v hv)

/-- The correction is unique in the signed range, even for negative dots. -/
theorem recover_dot (pairs : List (Int × Int)) (estimate : Int)
    (safe : (dotZ pairs - estimate).natAbs ≤ limit) :
    estimate + ((dot64 pairs).toInt - estimate).bmod (2^64) = dotZ pairs := by
  have same : ((dot64 pairs).toInt - estimate).bmod (2^64) =
      (dotZ pairs - estimate).bmod (2^64) := by
    have eq : ((dot64 pairs).toInt - estimate) % (↑(2^64 : Nat) : Int) =
        (dotZ pairs - estimate) % (↑(2^64 : Nat) : Int) := by
      rw [Int.sub_emod, dot_residue, ← Int.sub_emod]
    rw [Int.bmod_eq_emod, Int.bmod_eq_emod]
    rw [eq]
  rw [same, Int.bmod_eq_of_le] <;> unfold limit at safe <;> omega

/-- Summing the individual errors justifies the correction for a whole block. -/
theorem wide_exact (pairs : List (Int × Int)) (u v : Int) (hu : 0 < u) (hv : 0 < v)
    (a b : Nat) (inputs : ∀ p ∈ pairs, p.1.natAbs ≤ a ∧ p.2.natAbs ≤ b)
    (safe : pairs.length * (a*(v.toNat-1) + b*(u.toNat-1) +
      (u.toNat-1)*(v.toNat-1)) ≤ limit) :
    let high := dotZ (pairs.map (fun p => (p.1/u, p.2/v))) * (u*v)
    high + ((dot64 pairs).toInt - high).bmod (2^64) = dotZ pairs := by
  let cost := a*(v.toNat-1) + b*(u.toNat-1) + (u.toNat-1)*(v.toNat-1)
  apply recover_dot
  apply Nat.le_trans _ safe
  clear safe
  induction pairs with
  | nil => simp [dotZ]
  | cons p rest ih =>
    rcases p with ⟨x,y⟩
    obtain ⟨hx,hy⟩ := inputs (x,y) (by simp)
    have head := product_error x y u v hu hv a b hx hy
    have tail := ih (fun p h => inputs p (by simp [h]))
    let z := dotZ (rest.map fun p => (p.1/u,p.2/v))
    change (x*y + dotZ rest - (x/u*(y/v) + z)*(u*v)).natAbs ≤ (rest.length+1)*cost
    have regroup (i j k l : Int) : i+j-(k+l) = (i-k)+(j-l) := by omega
    rw [Int.add_mul, regroup, Nat.succ_mul, Nat.add_comm]
    exact Nat.le_trans (Int.natAbs_add_le _ _) (Nat.add_le_add head tail)

/-- The block length computed by integer division is maximal for this guard. -/
theorem block_iff (n work : Nat) (positive : 0 < work) :
    n ≤ limit / work ↔ n * work ≤ limit := Nat.le_div_iff_mul_le positive

end Portable.Certification.Prepared
