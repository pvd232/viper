import Portable.Binary32
import Portable.Rounding

/-!
# Verifying an exact cosine

First bound the integer dot product using Cauchy–Schwarz. This bounds
the magnitude by one whenever both norms are positive. Next check the
sign and the two neighboring rounding boundaries. Finally prove that
these local tests agree with comparison against every legal magnitude.

The caller verifies the original finite input words and coordinate order.
Here d denotes the signed dot product and b the product of squared norms.
-/

namespace Portable

/-- Exact dot product of coordinates in a common integral scale. -/
def dot (x y : List Int) : Int := (List.zipWith (· * ·) x y).sum

/-- Accumulate exact integer products directly, without a list of products. -/
private def accumulate : List Int → List Int → Int → Int
  | x :: xs, y :: ys, acc => accumulate xs ys (acc + x * y)
  | _, _, acc => acc

private theorem accumulate_eq (xs ys : List Int) (acc : Int) :
    accumulate xs ys acc = acc + dot xs ys := by
  induction xs generalizing ys acc with
  | nil => simp [accumulate, dot]
  | cons x xs ih =>
    cases ys with
    | nil => simp [accumulate, dot]
    | cons y ys =>
      rw [accumulate, ih, Int.add_assoc]
      rfl

private def dotLoop (xs ys : List Int) : Int := accumulate xs ys 0

-- The compiler may replace the list-based definition with the loop.
-- The equality is proved for all inputs before the replacement is enabled.
@[csimp] theorem dot_eq_dotLoop : @dot = @dotLoop := by
  funext xs ys
  simp [dotLoop, accumulate_eq]

private theorem sq_nonneg (a : Int) : 0 ≤ a * a := by
  rw [← Int.natAbs_mul_self]
  omega

theorem dot_nonneg (x : List Int) : 0 ≤ dot x x := by
  induction x with
  | nil => exact Int.le_refl 0
  | cons a xs ih => exact Int.add_nonneg (sq_nonneg a) ih

private theorem zero_dot (x y : List Int) (len : x.length = y.length)
    (zero : dot y y = 0) : dot x y = 0 := by
  induction x generalizing y with
  | nil => rfl
  | cons a xs ih =>
    cases y with
    | nil => simp at len
    | cons b ys =>
      change b * b + dot ys ys = 0 at zero
      have hb := sq_nonneg b
      have hy := dot_nonneg ys
      have hz : b * b = 0 := by omega
      have eb : b = 0 := (Int.mul_eq_zero.mp hz).elim id id
      change a * b + dot xs ys = 0
      rw [ih ys (Nat.succ.inj len) (by omega), eb, Int.mul_zero, Int.add_zero]

/-- The quadratic form is a sum of squares of t*x_i - u*y_i. -/
private theorem quadratic (x y : List Int) (len : x.length = y.length) (t u : Int) :
    0 ≤ dot x x * t * t - 2 * dot x y * t * u + dot y y * u * u := by
  induction x generalizing y with
  | nil => cases y <;> simp_all [dot]
  | cons a xs ih =>
    cases y with
    | nil => simp at len
    | cons b ys =>
      change 0 ≤ (a*a + dot xs xs) * t * t - 2 * (a*b + dot xs ys) * t * u +
        (b*b + dot ys ys) * u * u
      have inc := Int.add_nonneg (sq_nonneg (a*t - b*u)) (ih ys (Nat.succ.inj len))
      grind

/-- Integral Cauchy–Schwarz, including empty vectors and zero norms. -/
theorem bounded (x y : List Int) (len : x.length = y.length) :
    (dot x y).natAbs ^ 2 ≤ (dot x x).natAbs * (dot y y).natAbs := by
  by_cases h : dot y y = 0
  · simp [zero_dot x y len h, h]
  have positive : 0 < dot y y := by have := dot_nonneg y; omega
  apply Int.ofNat_le.mp
  rw [Nat.pow_two, Int.natAbs_mul_self, Int.natCast_mul, Int.natAbs_of_nonneg (dot_nonneg x),
    Int.natAbs_of_nonneg (dot_nonneg y)]
  apply Int.le_of_mul_le_mul_right _ positive
  have q := quadratic x y len (dot y y) (dot x y)
  grind

/-! ## Admitting a proposed cosine result -/

abbrev oneCode : Nat := 0x3ff0000000000000
def offset (d : Int) : Nat := if d < 0 then 2^63 else 0

/-- An undefined observation is required precisely for a zero denominator.
    A zero dot product with positive denominator has positive zero as its code. -/
def verdict (d : Int) (b : Nat) : Option Nat → Bool
  | none => decide (b = 0)
  | some w =>
    let m := w - offset d
    decide (offset d ≤ w) && decide (m ≤ oneCode) &&
      Rounding.accepts units64 oneCode (d.natAbs^2) b m

theorem defined_iff (d : Int) (b w : Nat) :
    verdict d b (some w) = true ↔
    offset d ≤ w ∧ (w - offset d) ≤ oneCode ∧
    Rounding.accepts units64 oneCode (d.natAbs^2) b (w - offset d) = true := by
  simp only [verdict, Bool.and_eq_true, decide_eq_true_eq, and_assoc]

theorem exists_result (d : Int) (b : Nat) : ∃ w, verdict d b w = true := by
  by_cases h : b = 0
  · exact ⟨none, by simp [verdict, h]⟩
  obtain ⟨u, ok⟩ := Rounding.exists_accepted units64 oneCode (d.natAbs^2) b (by omega)
  have bound : u ≤ oneCode := by
    simp only [Rounding.accepts, decide_eq_true_eq] at ok
    exact ok.2.1
  refine ⟨some (offset d + u), (defined_iff ..).mpr ?_⟩
  rw [Nat.add_sub_cancel_left]
  exact ⟨Nat.le_add_right .., bound, ok⟩

set_option exponentiation.threshold 2200 in
theorem zero_iff (d : Int) (w : Option Nat) : verdict d 0 w = true ↔ w = none := by
  cases w <;> simp [verdict, Rounding.accepts]

theorem unique_result (d : Int) (b : Nat) (u v : Option Nat)
    (hu : verdict d b u = true) (hv : verdict d b v = true) : u = v := by
  by_cases hb : b = 0
  · subst b
    exact ((zero_iff ..).mp hu).trans ((zero_iff ..).mp hv).symm
  cases u with
  | none => simp [verdict, hb] at hu
  | some x =>
    cases v with
    | none => simp [verdict, hb] at hv
    | some y =>
      obtain ⟨lx, _, ax⟩ := (defined_iff ..).mp hu
      obtain ⟨ly, _, ay⟩ := (defined_iff ..).mp hv
      have eq := Rounding.unique units64 oneCode (d.natAbs^2) b _ _
        (fun i _ => units64_strict (Nat.lt_succ_self i)) (by omega) ax ay
      congr 1
      omega

/-- The checker owns preparation of the exact input words. -/
structure Vector where
  entries : List Int
  normSq : Nat

def prepare (xs : List Nat) : Vector :=
  let vs := xs.map units32
  ⟨vs, (dot vs vs).natAbs⟩

def check (x y : Vector) (w : Option Nat) : Bool :=
  verdict (dot x.entries y.entries) (x.normSq * y.normSq) w

theorem exact_range {xs ys : List Nat} (h : xs.length = ys.length) :
    (dot (prepare xs).entries (prepare ys).entries).natAbs^2 ≤
      (prepare xs).normSq * (prepare ys).normSq :=
  bounded _ _ (by simpa [prepare] using h)

/-- Any two accepted proposals, regardless of their producers, agree exactly.
    The returned type distinguishes an undefined value from every bit pattern. -/
theorem parity (xs ys : List Nat) (u v : Option Nat)
    (hu : check (prepare xs) (prepare ys) u = true)
    (hv : check (prepare xs) (prepare ys) v = true) : u = v :=
  unique_result _ _ u v hu hv

theorem total (xs ys : List Nat) :
    ∃ w, check (prepare xs) (prepare ys) w = true :=
  exists_result _ _

/-! ## From neighboring codes to all legal codes -/

/-- In units of 2^(-1074), the exact magnitude is on the u side of
    every midpoint with another legal code. Equality favors the even code.
    This specification quantifies over the entire encoding interval. -/
def nearest (a b u : Nat) : Prop :=
  let n := 4*a*2^2148
  0 < b ∧ u ≤ oneCode ∧
  (∀ v, v < u → let m := b * (units64 v + units64 u)^2;
                 m < n ∨ (m = n ∧ u % 2 = 0)) ∧
  (∀ v, u < v → v ≤ oneCode → let m := b * (units64 u + units64 v)^2;
                               n < m ∨ (n = m ∧ u % 2 = 0))

/-- The executable needs only the two immediate neighbors. -/
theorem nearest_iff (a b u : Nat) :
    Rounding.accepts units64 oneCode a b u = true ↔ nearest a b u := by
  simp only [Rounding.accepts, decide_eq_true_eq]
  simp only [nearest, Rounding.midpoint, Rounding.scaledTarget]
  constructor
  · rintro ⟨hb, htop, lo, hi⟩
    refine ⟨hb, htop, ?_, ?_⟩
    · intro v hv
      rw [show u - 1 + 1 = u by omega] at lo
      have le : b*(units64 v + units64 u)^2 ≤ b*(units64 (u-1) + units64 u)^2 := by
        apply Nat.mul_le_mul_left
        apply Nat.pow_le_pow_left
        apply Nat.add_le_add_right
        by_cases eq : v = u-1
        · exact Nat.le_of_eq (congrArg _ eq)
        exact Nat.le_of_lt (units64_strict (by omega))
      omega
    · intro v hv _
      have le : b*(units64 u + units64 (u+1))^2 ≤ b*(units64 u + units64 v)^2 := by
        apply Nat.mul_le_mul_left
        apply Nat.pow_le_pow_left
        apply Nat.add_le_add_left
        by_cases eq : u+1 = v
        · exact Nat.le_of_eq (congrArg _ eq)
        exact Nat.le_of_lt (units64_strict (by omega))
      omega
  · rintro ⟨hb, htop, lo, hi⟩
    refine ⟨hb, htop, ?_, ?_⟩
    · by_cases hz : u = 0
      · exact Or.inl hz
      right
      rw [show u - 1 + 1 = u by omega]
      exact lo _ (by omega)
    · by_cases last : u = oneCode
      · exact Or.inl last
      exact Or.inr (hi (u+1) (by omega) (by omega))

/-- Relate the executable signed test to the all-codes specification. -/
theorem numerical_iff (d : Int) (b w : Nat) :
    verdict d b (some w) = true ↔
    offset d ≤ w ∧ nearest (d.natAbs^2) b (w-offset d) := by
  rw [defined_iff, nearest_iff]
  constructor
  · intro accepted
    obtain ⟨sign, _, closest⟩ := accepted
    exact ⟨sign, closest⟩
  · intro specification
    obtain ⟨sign, closest⟩ := specification
    -- The legal range is already part of the nearest-code definition.
    have withinRange : w - offset d ≤ oneCode := closest.right.left
    exact ⟨sign, withinRange, closest⟩

end Portable
