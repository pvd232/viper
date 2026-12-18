import Portable.Certification.Prepared

/-! Integer guarantees for a stacked Gram matrix and order-independent partial sums. -/
namespace Portable.Certification.Prepared

private def mass (ps : List (Int × Int)) : Nat :=
  (ps.map fun p => (p.1 * p.2).natAbs).sum

private theorem twice (a b : Nat) : 2*(a*b) ≤ a*a + b*b := by
  rcases Nat.le_total a b with h | h
  · obtain ⟨t,rfl⟩ := Nat.exists_eq_add_of_le h
    grind
  · obtain ⟨t,rfl⟩ := Nat.exists_eq_add_of_le h
    grind

/-- The two squared row norms bound the sum of absolute products. -/
theorem gram_bound (ps : List (Int × Int))
    (left : (ps.map (fun p => p.1.natAbs * p.1.natAbs)).sum ≤ 2^53)
    (right : (ps.map (fun p => p.2.natAbs * p.2.natAbs)).sum ≤ 2^53) :
    (ps.map (fun p => (p.1*p.2).natAbs)).sum ≤ 2^53 := by
  have aux (qs : List (Int × Int)) :
      2 * mass qs ≤ (qs.map (fun p => p.1.natAbs * p.1.natAbs)).sum +
        (qs.map (fun p => p.2.natAbs * p.2.natAbs)).sum := by
    induction qs with
    | nil => simp [mass]
    | cons p rest ih =>
      have := twice p.1.natAbs p.2.natAbs
      simp only [mass, List.map_cons, List.sum_cons, Int.natAbs_mul] at ih ⊢
      omega
  have := aux ps
  unfold mass at this
  omega

/-- A subtree may contain any permutation of any subset of occurrences. -/
theorem gram_partial (ps qs : List (Int × Int))
    (bound : (ps.map (fun p => (p.1*p.2).natAbs)).sum ≤ 2^53)
    (part : ∃ zs, qs.Perm zs ∧ zs.Sublist ps) : (dotZ qs).natAbs ≤ 2^53 := by
  have control (xs : List (Int × Int)) : (dotZ xs).natAbs ≤ mass xs := by
    induction xs with
    | nil => simp [dotZ, mass]
    | cons p tail ih =>
      change (p.1*p.2 + dotZ tail).natAbs ≤ (p.1*p.2).natAbs + mass tail
      exact Nat.le_trans (Int.natAbs_add_le _ _) (Nat.add_le_add_left ih _)
  have reorder (xs ys : List (Int × Int)) (h : xs.Perm ys) : mass xs = mass ys := by
    induction h with
    | nil => rfl
    | cons x h ih => simp only [mass, List.map_cons, List.sum_cons] at ih ⊢; omega
    | swap => simp only [mass, List.map_cons, List.sum_cons]; omega
    | trans _ _ a b => exact a.trans b
  have mono (xs ys : List (Int × Int)) (h : xs.Sublist ys) : mass xs ≤ mass ys := by
    induction h with
    | slnil => exact Nat.le_refl _
    | cons a h ih => simp only [mass, List.map_cons, List.sum_cons] at ih ⊢; omega
    | cons_cons a h ih => simp only [mass, List.map_cons, List.sum_cons] at ih ⊢; omega
  obtain ⟨zs,per,sub⟩ := part
  apply Nat.le_trans (control qs)
  rw [reorder _ _ per]
  exact Nat.le_trans (mono _ _ sub) bound

/-- The centered quotient and residual reconstruct even negative inputs. -/
theorem gram_split (x half : Int) (positive : 0 < half) :
    let h := (x+half)/(2*half)
    let l := x - 2*half*h
    2*half*h + l = x ∧ -half ≤ l ∧ l < half := by
  have lo := Int.emod_nonneg (x+half) (by omega : 2*half ≠ 0)
  have hi := Int.emod_lt_of_pos (x+half) (by omega : 0 < 2*half)
  have eq := Int.emod_add_mul_ediv (x+half) (2*half)
  dsimp only
  omega

/-- The four quadrants reconstruct each requested integer dot. -/
theorem gram_recombine (ps : List (Int × Int)) (base : Int) (h : Int → Int) :
    let l := fun x => x-base*h x
    let block := fun (f g : Int → Int) => dotZ (ps.map fun p => (f p.1,g p.2))
    dotZ ps = base*base*block h h + base*(block h l + block l h) + block l l := by
  dsimp only
  induction ps with
  | nil => simp [dotZ]
  | cons p rest ih =>
    simp only [dotZ, List.map_cons, List.sum_cons] at ih ⊢
    grind

end Portable.Certification.Prepared
