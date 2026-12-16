import Portable.Rounding

/-!
# Portable binary64 acceptance

Verify that a proposed IEEE binary64 word represents the
correctly rounded value of an exact rational number.

All acceptance calculations use integer arithmetic.

The rounding policy is nearest, ties to even.
Overflow is rejected.
-/

namespace Portable.Binary64

/-! ## 1. Binary64 constants -/

/--
The most significant bit of a binary64 word.

Adding this value to a nonnegative magnitude code sets
the sign bit.
-/
def signBit : Nat :=
  0x8000000000000000


/--
The first magnitude code outside the finite binary64 range.

The rounding checker includes this additional mathematical
grid point to detect overflow correctly.

This code cannot be released as a finite numerical result.
-/
def overflowIndex : Nat :=
  0x7ff0000000000000


/--
Determine the sign bit from the exact rational input.

Exact zero always receives the positive sign.

A negative nonzero number retains its negative sign even
when its magnitude rounds to zero.
-/
def signOffset (value : Rat) : Nat :=

  if value.num < 0 then
    signBit
  else
    0


/-! ## 2. Magnitude acceptance -/

/--
Check whether a proposed magnitude is the correctly rounded
magnitude of an exact rational number.

For a rational p/q, its absolute value equals sqrt(p²/q²).

This allows us to reuse the existing verified rounding logic.
-/
def acceptsMagnitude
    (value : Rat)
    (proposedMagnitude : Nat) : Bool :=

  -- Extract the absolute numerator.
  let numerator : Nat := value.num.natAbs

  -- Rational denominators are strictly positive.
  let denominator : Nat := value.den

  -- Convert the rational magnitude into the existing
  -- square-root representation.
  let squaredNumerator : Nat := numerator ^ 2
  let squaredDenominator : Nat := denominator ^ 2

  -- Check the proposed magnitude against adjacent midpoints.
  Rounding.accepts
    Portable.units64
    overflowIndex
    squaredNumerator
    squaredDenominator
    proposedMagnitude


/-! ## 3. Existence of a rounded magnitude -/

/--
Every exact rational has an accepted magnitude on the
extended rounding grid.

The winning magnitude may represent overflow.
-/
theorem magnitude_exists
    (value : Rat) :

    ∃ magnitude : Nat,
      acceptsMagnitude value magnitude = true := by

  -- Every rational number has a positive denominator.
  have positiveDenominator :
      0 < value.den :=
    value.den_pos

  -- Squaring a positive number preserves positivity.
  have positiveSquaredDenominator :
      0 < value.den ^ 2 :=
    Nat.pow_pos positiveDenominator

  -- Instantiate the existing general existence theorem
  -- with the squared rational numerator and denominator.
  exact Rounding.exists_accepted
    Portable.units64
    overflowIndex
    (value.num.natAbs ^ 2)
    (value.den ^ 2)
    positiveSquaredDenominator


/-! ## 4. Uniqueness of the rounded magnitude -/

/--
Two accepted magnitude codes for the same exact rational
must be identical.
-/
theorem magnitude_unique
    (value : Rat)
    (firstMagnitude : Nat)
    (secondMagnitude : Nat)
    (firstAccepted :
      acceptsMagnitude value firstMagnitude = true)
    (secondAccepted :
      acceptsMagnitude value secondMagnitude = true) :

    firstMagnitude = secondMagnitude := by

  -- Establish strict ordering of adjacent magnitude codes.
  have strictlyIncreasing :
      ∀ index : Nat,
        index < overflowIndex →
        Portable.units64 index <
          Portable.units64 (index + 1) := by

    intro index
    intro _withinRange

    -- Every natural number is smaller than its successor.
    have nextIndexIsLarger :
        index < index + 1 :=
      Nat.lt_succ_self index

    -- Apply the verified ordering property of binary64.
    exact Portable.units64_strict nextIndexIsLarger

  -- The denominator remains positive after squaring.
  have positiveSquaredDenominator :
      0 < value.den ^ 2 :=
    Nat.pow_pos value.den_pos

  -- Instantiate the general uniqueness theorem.
  exact Rounding.unique
    Portable.units64
    overflowIndex
    (value.num.natAbs ^ 2)
    (value.den ^ 2)
    firstMagnitude
    secondMagnitude
    strictlyIncreasing
    positiveSquaredDenominator
    firstAccepted
    secondAccepted


/-! ## 5. Signed binary64 acceptance -/

/--
Verify the complete binary64 word.

The proposed word must have the expected sign, a finite
magnitude and the correctly rounded numerical value.
-/
def accepts
    (value : Rat)
    (proposedWord : Nat) : Bool :=

  -- Determine the required sign from the exact input.
  let requiredSign : Nat := signOffset value

  -- Remove the sign contribution from the proposed word.
  let magnitude : Nat := proposedWord - requiredSign

  -- Reject an inconsistent sign or nonfinite magnitude
  -- before applying the numerical acceptance rule.
  decide (requiredSign ≤ proposedWord) &&
    decide (magnitude < overflowIndex) &&
    acceptsMagnitude value magnitude


/--
Describe precisely what successful word acceptance establishes.

This theorem translates an executable Boolean check into
mathematical propositions usable in subsequent proofs.
-/
theorem accepts_iff
    (value : Rat)
    (proposedWord : Nat) :

    accepts value proposedWord = true ↔

      signOffset value ≤ proposedWord ∧

      proposedWord - signOffset value < overflowIndex ∧

      acceptsMagnitude
        value
        (proposedWord - signOffset value) = true := by

  -- Expose the executable acceptance conditions.
  unfold accepts

  -- Translate Boolean conjunction and decidable comparisons
  -- into logical conjunction and mathematical inequalities.
  simp only [
    Bool.and_eq_true,
    decide_eq_true_eq,
    and_assoc
  ]


/-! ## 6. Uniqueness of the complete binary64 word -/

/--
Any two accepted binary64 words for the same exact rational
must be bitwise identical.
-/
theorem acceptedWord_unique
    (value : Rat)
    (firstWord : Nat)
    (secondWord : Nat)
    (firstAccepted : accepts value firstWord = true)
    (secondAccepted : accepts value secondWord = true) :

    firstWord = secondWord := by

  -- Extract the mathematical consequences of each
  -- successful acceptance check.
  have firstProperties :=
    (accepts_iff value firstWord).mp firstAccepted

  have secondProperties :=
    (accepts_iff value secondWord).mp secondAccepted

  -- Establish that both proposed words contain at least
  -- the required numerical sign contribution.
  have firstSignValid :
      signOffset value ≤ firstWord :=
    firstProperties.left

  have secondSignValid :
      signOffset value ≤ secondWord :=
    secondProperties.left

  -- Both proposed magnitudes passed numerical verification.
  have firstMagnitudeAccepted :
      acceptsMagnitude
        value
        (firstWord - signOffset value) = true :=
    firstProperties.right.right

  have secondMagnitudeAccepted :
      acceptsMagnitude
        value
        (secondWord - signOffset value) = true :=
    secondProperties.right.right

  -- Apply our previously established magnitude uniqueness.
  have identicalMagnitudes :
      firstWord - signOffset value =
      secondWord - signOffset value :=

    magnitude_unique
      value
      (firstWord - signOffset value)
      (secondWord - signOffset value)
      firstMagnitudeAccepted
      secondMagnitudeAccepted

  -- Restore the same sign contribution to both magnitudes.
  calc
    firstWord =
        firstWord - signOffset value + signOffset value :=
          (Nat.sub_add_cancel firstSignValid).symm

    _ = secondWord - signOffset value + signOffset value := by
          rw [identicalMagnitudes]

    _ = secondWord :=
          Nat.sub_add_cancel secondSignValid


/-! ## 7. Numerical boundary checks -/

section

-- Exact zero must have the positive-zero encoding.
#guard accepts 0 0x0000000000000000

-- Reject negative zero for an exact mathematical zero.
#guard accepts 0 0x8000000000000000 == false


-- Exact positive and negative one.
#guard accepts 1 0x3ff0000000000000
#guard accepts (-1) 0xbff0000000000000

-- Reject a sign substitution.
#guard accepts 1 0xbff0000000000000 == false


-- The smallest positive binary64 subnormal is 2⁻¹⁰⁷⁴.
private def smallestSubnormal : Rat :=
  Rat.divInt 1 (2 ^ 1074)

#guard accepts smallestSubnormal 0x0000000000000001


-- Exactly halfway between zero and the smallest subnormal.
private def halfSubnormal : Rat :=
  Rat.divInt 1 (2 ^ 1075)

-- Ties to even select zero.
#guard accepts halfSubnormal 0x0000000000000000

-- Preserve the sign of a negative nonzero input.
#guard accepts (-halfSubnormal) 0x8000000000000000

-- Reject the neighboring odd magnitude.
#guard accepts halfSubnormal 0x0000000000000001 == false


-- Halfway between magnitude codes one and two.
-- The even code is now the upper neighbor.
#guard accepts (3 * halfSubnormal) 0x0000000000000002


-- Exactly halfway between 1 and its next representable value.
private def halfwayAboveOne : Rat :=
  1 + Rat.divInt 1 (2 ^ 53)

-- The lower neighbor has an even significand.
#guard accepts halfwayAboveOne 0x3ff0000000000000

-- Reject the adjacent, incorrectly rounded result.
#guard accepts halfwayAboveOne 0x3ff0000000000001 == false


-- The exact round-to-nearest overflow boundary.
private def overflowThreshold : Rat :=
  Rat.ofInt (2 ^ 1024 - 2 ^ 970)

-- Immediately below the boundary, accept the largest
-- finite binary64 value.
#guard accepts (overflowThreshold - 1) 0x7fefffffffffffff

-- At the boundary, the extended magnitude wins.
#guard acceptsMagnitude overflowThreshold overflowIndex

-- Reject both saturation and infinity as released results.
#guard accepts overflowThreshold 0x7fefffffffffffff == false
#guard accepts overflowThreshold 0x7ff0000000000000 == false

end

end Portable.Binary64
