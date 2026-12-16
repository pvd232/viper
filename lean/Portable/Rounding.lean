
/-! Nearest-even rounding of a nonnegative cosine magnitude sqrt(A/B).
    A code i denotes f i times 2^(-1074). Squaring is order preserving on
    magnitudes, so the test uses only exact natural-number arithmetic. -/
namespace Rounding

/-- Twice the binary64 scale exponent is 2148. Squaring 2 gives 4. -/
def scaledTarget (squaredNumerator : Nat) : Nat :=
  4 * squaredNumerator * 2^2148

/-- Cross-multiplied square of the midpoint between codes i and i+1. -/
def midpoint (f : Nat → Nat) (B i : Nat) : Nat :=
  B * (f i + f (i + 1)) ^ 2

/-- Zero has no lower neighbor. The last code has no upper neighbor.
    At either exact midpoint only the even code can claim the tie. -/
def accepts (f : Nat → Nat) (top A B u : Nat) : Bool :=
  let n := scaledTarget A
  let m := midpoint f B
  decide (0 < B ∧ u ≤ top ∧
    (u = 0 ∨ m (u-1) < n ∨ (m (u-1) = n ∧ u % 2 = 0)) ∧
    (u = top ∨ n < m u ∨ (n = m u ∧ u % 2 = 0)))

private theorem increasing {f : Nat → Nat} {top i j : Nat}
    (inc : ∀ k, k < top → f k < f (k+1)) (lt : i < j) (hi : j ≤ top) :
    f i < f j := by
  induction lt with
  | refl => exact inc i hi
  | @step k _ ih =>
    exact Nat.lt_trans (ih (by omega)) (inc k hi)

theorem midpoint_lt {f : Nat → Nat} {top B i j : Nat}
    (inc : ∀ k, k < top → f k < f (k+1)) (pos : 0 < B)
    (lt : i < j) (hi : j < top) :
    midpoint f B i < midpoint f B j := by
  apply Nat.mul_lt_mul_of_pos_left _ pos
  apply Nat.pow_lt_pow_left _ (by decide)
  exact Nat.add_lt_add (increasing inc lt (by omega))
    (increasing inc (by omega) (by omega))

/-- Adjacent winners would both have to be even. For a wider gap,
strictly increasing midpoints would put the target on incompatible sides. -/
private theorem exclude_larger {f : Nat → Nat} {top A B u v : Nat}
    (inc : ∀ i, i < top → f i < f (i+1)) (pos : 0 < B)
    (hu : accepts f top A B u = true) (hv : accepts f top A B v = true) :
    ¬ u < v := by
  intro lt
  simp only [accepts, decide_eq_true_eq] at hu hv
  by_cases adjacent : v - 1 = u
  · rw [adjacent] at hv
    omega
  · have gap := midpoint_lt (i := u) (j := v-1) inc pos (by omega) (by omega)
    omega

/-- Equal accepted magnitudes have identical codes, including endpoint ties. -/
theorem unique (f : Nat → Nat) (top A B u v : Nat)
    (inc : ∀ i, i < top → f i < f (i+1)) (pos : 0 < B)
    (hu : accepts f top A B u = true) (hv : accepts f top A B v = true) :
    u = v :=
  Nat.le_antisymm (Nat.le_of_not_lt (exclude_larger inc pos hv hu))
    (Nat.le_of_not_lt (exclude_larger inc pos hu hv))

/-- Extend the code range one endpoint at a time. If the old winner now
    fails the new upper guard, the next code passes its lower guard. -/
theorem exists_accepted (f : Nat → Nat) (top A B : Nat) (pos : 0 < B) :
    ∃ u, accepts f top A B u = true := by
  induction top with
  | zero =>
    refine ⟨0, ?_⟩
    simp only [accepts, decide_eq_true_eq, true_or, and_true, pos, Nat.le_refl]
  | succ top ih =>
    obtain ⟨u, hu⟩ := ih
    by_cases keep : accepts f (top+1) A B u = true
    · exact ⟨u, keep⟩
    · refine ⟨top + 1, ?_⟩
      simp only [accepts, decide_eq_true_eq, Nat.add_sub_cancel,
        true_or, and_true] at hu keep ⊢
      by_cases last : u = top
      · subst u
        omega
      · omega

end Rounding

namespace Portable

/-- Decode a nonnegative finite binary64 word in units of 2^(-1074).
    The exponent is unbounded outside that domain so the extension stays
    strictly increasing. The caller enforces the allowed range of words. -/
def units64 (u : Nat) : Nat :=
  let e := u / 2^52
  let f := u % 2^52
  if e = 0 then f else (2^52 + f) * 2^(e - 1)

@[simp] theorem units64_zero : units64 0 = 0 := by decide

set_option exponentiation.threshold 1100 in
@[simp] theorem units64_one : units64 0x3ff0000000000000 = 2^1074 := by decide

/-- Within an exponent the significand orders the values. Each exponent
    ends strictly below the start of the next, including the first normal. -/
theorem units64_strict {a b : Nat} (h : a < b) : units64 a < units64 b := by
  unfold units64
  dsimp only
  have ordered := Nat.div_le_div_right (c := 2^52) (Nat.le_of_lt h)
  by_cases same : a / 2^52 = b / 2^52
  · rw [same]
    have frac : a % 2^52 < b % 2^52 := by omega
    split
    · exact frac
    · exact Nat.mul_lt_mul_of_pos_right (Nat.add_lt_add_left frac _) (Nat.pow_pos (by decide))
  have positive : b / 2^52 ≠ 0 := by omega
  rw [ite_eq_right positive]
  have bound : 2^52 * 2^(a / 2^52) ≤ (2^52 + b % 2^52) * 2^(b / 2^52 - 1) :=
    Nat.mul_le_mul (Nat.le_add_right ..) (Nat.pow_le_pow_right (by decide) (by omega))
  apply Nat.lt_of_lt_of_le _ bound
  split
  · rename_i hzero
    rw [hzero, Nat.pow_zero, Nat.mul_one]
    exact Nat.mod_lt _ (by decide)
  · rename_i hpos
    calc
      _ < (2^52 * 2) * 2^(a / 2^52 - 1) :=
        Nat.mul_lt_mul_of_pos_right (by omega) (Nat.pow_pos (by decide))
      _ = _ := by
        have hs : Nat.succ (a / 2^52 - 1) = a / 2^52 := by omega
        rw [Nat.mul_assoc, Nat.mul_comm 2 _, ← Nat.pow_succ, hs]

end Portable
