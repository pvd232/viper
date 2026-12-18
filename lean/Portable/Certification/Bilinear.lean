import Portable.Correctness

/-! Exact dot-product rewrites preserve both values and the first error. -/
namespace Portable.Certification.Planning

open Portable.Exact

-- Subtraction distributes over a finite sum, including the empty axis.
private theorem sum_sub {n : Nat} (f g : Fin n → Rat) :
    (List.ofFn f).sum - (List.ofFn g).sum =
      (List.ofFn fun i => f i - g i).sum := by
  induction n with
  | zero => simp only [List.ofFn_zero, List.sum_nil]; grind
  | succ n ih =>
    simp only [List.ofFn_succ, List.sum_cons]
    have tail := ih (fun i => f i.succ) (fun i => g i.succ)
    grind

/-- Apply a binary operation. The left error wins when both operands fail. -/
def strict {ε α β γ : Type} (f : α → β → γ)
    (x : Except ε α) (y : Except ε β) : Except ε γ := do
  let a ← x
  let b ← y
  return f a b

variable {ε : Type} {n : Nat}

/-- Factor a common right operand. Check it before the second left
operand, exactly where its first occurrence was in the original. -/
def factorLeft (x y z : Except ε (Coords n)) : Except ε Rat := do
  let a ← x
  let c ← z
  let b ← y
  return dotSpec (subSpec a b) c

/-- Factor a common left operand. Its first use precedes both others. -/
def factorRight (x y z : Except ε (Coords n)) : Except ε Rat := do
  let a ← x
  let b ← y
  let c ← z
  return dotSpec a (subSpec b c)

-- Share the arithmetic proof across the two positions of the common vector.
private theorem distribute {n : Nat} (a b c : Coords n) :
    dotSpec a c - dotSpec b c = dotSpec (subSpec a b) c ∧
    dotSpec a b - dotSpec a c = dotSpec a (subSpec b c) := by
  simp only [dotSpec, subSpec, _root_.Vector.getElem_ofFn,
    ← _root_.Vector.sum_toList, _root_.Vector.toList_ofFn]
  constructor <;> rw [sum_sub] <;> congr 2 <;> funext i <;> grind

/-- Two products become one. Equality includes the exact error payload. -/
theorem factor_left_correct (x y z : Except ε (Coords n)) :
    strict (· - ·) (strict dotSpec x z) (strict dotSpec y z) =
      factorLeft x y z := by
  cases x <;> cases z <;> cases y <;> try rfl
  exact congrArg Except.ok (distribute _ _ _).1

/-- The other orientation needs its own evaluation order. -/
theorem factor_right_correct (x y z : Except ε (Coords n)) :
    strict (· - ·) (strict dotSpec x y) (strict dotSpec x z) =
      factorRight x y z := by
  cases x <;> cases y <;> cases z <;> try rfl
  exact congrArg Except.ok (distribute _ _ _).2

/-- A naive (x - y) · z would incorrectly report y first. -/
theorem first_error (a : Coords n) :
    factorLeft (.ok a) (.error "y") (.error "z") = .error "z" ∧
    strict dotSpec (strict subSpec (.ok a) (.error "y")) (.error "z") =
      .error "y" := by
  exact ⟨rfl, rfl⟩

-- Asymmetric inputs distinguish the two rules and catch a reversed sign.
example :
    let x : Except String (Coords 2) := .ok #v[2, 5]
    let y : Except String (Coords 2) := .ok #v[-3, 4]
    let z : Except String (Coords 2) := .ok #v[1, 2]
    (factorLeft x y z).toOption = some 7 ∧
    (factorRight x y z).toOption = some 2 := by
  decide +kernel

/-- Subtract two scaled sums in their original order. Each dot checks its
left argument first. The first appearances of the inputs are x, z, y, w. -/
def expanded (k : Rat) (x y z w : Except ε (Coords n)) : Except ε Rat :=
  let pair := fun p q => strict (fun a b : Rat => k * (a + b)) p q
  strict (· - ·)
    (pair (strict dotSpec x z) (strict dotSpec y w))
    (pair (strict dotSpec x w) (strict dotSpec y z))

/-- Check each shared operand once, even when the multiplier is zero. -/
def factored (k : Rat) (x y z w : Except ε (Coords n)) : Except ε Rat := do
  let a ← x
  let c ← z
  let b ← y
  let d ← w
  return k * dotSpec (subSpec a b) (subSpec c d)

/-- Compose both rules for any rational multiplier and any vector width. -/
theorem scaled_correct (k : Rat) (x y z w : Except ε (Coords n)) :
    expanded k x y z w = factored k x y z w := by
  cases x <;> cases z <;> cases y <;> cases w <;> try rfl
  -- Factor the left differences first, then the right difference.
  rename_i a c b d
  change Except.ok (k * (dotSpec a c + dotSpec b d) -
    k * (dotSpec a d + dotSpec b c)) = Except.ok _
  apply congrArg Except.ok
  rw [← (distribute (subSpec a b) c d).2,
      ← (distribute a b c).1, ← (distribute a b d).1]
  grind

-- Both averages round to 2^52 in binary64. Keep the half-unit gap.
example :
    let a : Except String (Coords 2) := .ok #v[9007199254740992, 1]
    let b : Except String (Coords 2) := .ok #v[9007199254740992, 0]
    let c : Except String (Coords 2) := .ok #v[1, 1]
    let d : Except String (Coords 2) := .ok #v[0, 0]
    (factored (1 / 2) a b c d).toOption = some (1 / 2) := by
  decide +kernel

end Portable.Certification.Planning
