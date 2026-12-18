import Portable.Binary64

/-!
# Verified binary64 encoding

Construct the correctly rounded binary64 representation of
an exact rational using bounded binary search.

Establish agreement between the executable encoder and
the previously verified acceptance procedure.
-/

namespace Portable.Binary64

/-! ## 1. Binary search -/

/--
Search the inclusive interval from lower to upper. The pivot names the
last code of the lower half, so its boundary separates the two halves.
At equality the even neighbor wins. The proof below shows that the step
budget runs out only when the interval already contains a single code.
-/
private def search
    (target : Nat)
    (boundary : Nat → Nat)
    (steps lower upper : Nat) : Nat :=
  match steps with
  | 0 => lower
  | remaining + 1 =>
      if lower = upper then
        lower
      else
        let pivot := (lower + upper) / 2
        let threshold := boundary pivot
        if target < threshold ∨ (target = threshold ∧ pivot % 2 = 0) then
          search target boundary remaining lower pivot
        else
          search target boundary remaining (pivot + 1) upper


/-! ## 2. Search invariant -/

/--
Describe the mathematical properties that a valid search
interval must preserve throughout execution.

This structure contains propositions and their proofs.
-/
private structure Window
    (target : Nat)
    (boundary : Nat → Nat)
    (limit lower upper : Nat) : Prop where

  /-- The interval has a meaningful ordering. -/
  ordered : lower ≤ upper

  /-- The interval remains within the permitted grid. -/
  bounded : upper ≤ limit

  /--
  The target satisfies the lower rounding boundary.

  Zero has no preceding neighbor.
  An exact tie belongs to an even magnitude code.
  -/
  lowerValid :
    lower = 0 ∨
    boundary (lower - 1) < target ∨
    (boundary (lower - 1) = target ∧ lower % 2 = 0)

  /--
  The target satisfies the upper rounding boundary.

  The final grid point has no subsequent neighbor.
  An exact tie belongs to an even magnitude code.
  -/
  upperValid :
    upper = limit ∨
    target < boundary upper ∨
    (target = boundary upper ∧ upper % 2 = 0)


/-! ## 3. Correctness of binary search -/

/--
A valid search interval with a sufficient iteration budget
produces a singleton interval satisfying both rounding boundaries.

The budget condition states that the interval width must be
strictly smaller than two raised to the number of remaining steps.
-/
private theorem search_correct
    (target : Nat)
    (boundary : Nat → Nat)
    (limit : Nat)
    (steps lower upper : Nat)
    (valid : Window target boundary limit lower upper)
    (budget : upper - lower < 2 ^ steps) :

    let result := search target boundary steps lower upper

    Window target boundary limit result result := by

  -- The endpoints change at every step. Induction must therefore cover
  -- every valid interval of this width, including intervals away from zero.
  induction steps generalizing lower upper with
  | zero =>
      have ordered := valid.ordered
      rw [Nat.pow_zero] at budget
      -- An ordered integer interval of width less than one is a singleton.
      have same : upper = lower := by omega
      subst upper
      exact valid

  | succ remaining inductionHypothesis =>
      have ordered := valid.ordered
      have bounded := valid.bounded
      rw [Nat.pow_succ] at budget
      rw [search]
      split
      · rename_i same
        subst upper
        exact valid
      · rename_i distinct
        let pivot := (lower + upper) / 2
        dsimp only
        split

        -- Keep the old lower boundary. The test at the pivot gives us
        -- the upper boundary, including the case of an even pivot at a tie.
        · rename_i chooseLower
          have nextWindow : Window target boundary limit lower pivot := by
            apply Window.mk
            · omega
            · omega
            · exact valid.lowerValid
            · exact Or.inr chooseLower

          have enoughSteps : pivot - lower < 2 ^ remaining := by omega
          exact inductionHypothesis lower pivot nextWindow enoughSteps

        -- The pivot lost. On a tie this means the pivot was odd and
        -- its successor is even. The upper boundary stays unchanged.
        · rename_i chooseUpper
          change ¬ (target < boundary pivot ∨
            (target = boundary pivot ∧ pivot % 2 = 0)) at chooseUpper

          have nextWindow : Window target boundary limit (pivot + 1) upper := by
            apply Window.mk
            · omega
            · exact bounded
            · apply Or.inr
              rw [Nat.add_sub_cancel]
              omega
            · exact valid.upperValid

          have enoughSteps : upper - (pivot + 1) < 2 ^ remaining := by omega
          exact inductionHypothesis (pivot + 1) upper nextWindow enoughSteps


/-! ## 4. Specialization to binary64 arithmetic -/

/--
Express the exact rational numerator in the same integer
comparison scale used by the rounding acceptance checker.
-/
private def scaledTarget (value : Rat) : Nat :=

  Rounding.scaledTarget (value.num.natAbs ^ 2)


/--
Calculate the exact scaled midpoint between two adjacent
binary64 magnitude codes.
-/
private def scaledBoundary
    (value : Rat)
    (index : Nat) : Nat :=

  Rounding.midpoint
    Portable.units64
    (value.den ^ 2)
    index


/--
Construct the rounded magnitude with at most 63 iterations.

The search includes the additional overflow grid point.
-/
def roundedMagnitude (value : Rat) : Nat :=

  search
    (scaledTarget value)
    (scaledBoundary value)
    63
    0
    overflowIndex


/-! ## 5. Correctness of magnitude construction -/

/--
The magnitude constructed by binary search always satisfies
the previously defined numerical acceptance rule.
-/
theorem roundedMagnitude_correct
    (value : Rat) :

    acceptsMagnitude value (roundedMagnitude value) = true := by

  -- At the endpoints there is no outer neighbor, so both outer
  -- inequalities hold without inspecting the target.
  have initialWindow :
      Window (scaledTarget value) (scaledBoundary value)
        overflowIndex 0 overflowIndex := by
    apply Window.mk
    · exact Nat.zero_le overflowIndex
    · exact Nat.le_refl overflowIndex
    · exact Or.inl rfl
    · exact Or.inl rfl

  -- The sign is handled separately. The magnitude grid, including
  -- the overflow sentinel, fits in the remaining 63 bits.
  have enoughSteps : overflowIndex - 0 < 2 ^ 63 := by decide
  have finalWindow :=
    search_correct (scaledTarget value) (scaledBoundary value)
      overflowIndex 63 0 overflowIndex initialWindow enoughSteps

  -- The checker asks only about the winning code and its neighbors.
  -- The two interval bounds now describe that same single code.
  unfold acceptsMagnitude Rounding.accepts
  apply decide_eq_true
  constructor
  · exact Nat.pow_pos value.den_pos
  constructor
  · exact finalWindow.bounded
  constructor
  · exact finalWindow.lowerValid
  · exact finalWindow.upperValid


/-! ## 6. Complete signed binary64 encoding -/

/--
Encode an exact rational as an unsigned integer containing
the complete IEEE binary64 bit representation.

Return none when the correctly rounded result overflows.
-/
def encode (value : Rat) : Option Nat :=

  -- Construct the correctly rounded magnitude.
  let magnitude : Nat := roundedMagnitude value

  -- Only finite magnitude codes may be released.
  if magnitude < overflowIndex then

    -- Restore the sign from the original exact rational.
    some (magnitude + signOffset value)

  else

    -- The overflow grid point cannot be released.
    none


/-! ## 7. Equivalence between encoding and verification -/

/--
A proposed word passes numerical verification if and only if
it equals the word constructed by the executable encoder.
-/
theorem encode_correct
    (value : Rat)
    (word : Nat) :

    accepts value word = true ↔
      encode value = some word := by

  -- Our binary search always produces an accepted magnitude.
  have magnitudeAccepted :=
    roundedMagnitude_correct value

  -- Prove both directions of the equivalence.
  apply Iff.intro

  -- Forward direction. Every accepted proposal equals the
  -- encoder's result.
  · intro wordAccepted

    -- Extract the acceptance conditions proved in PM-06A.
    have properties :=
      (accepts_iff value word).mp wordAccepted

    have signValid :
        signOffset value ≤ word :=
      properties.left

    have magnitudeFinite :
        word - signOffset value < overflowIndex :=
      properties.right.left

    have proposalAccepted :
        acceptsMagnitude value (word - signOffset value) = true :=
      properties.right.right

    -- Uniqueness forces both accepted magnitudes to agree.
    have sameMagnitude :
        roundedMagnitude value = word - signOffset value :=

      magnitude_unique
        value
        (roundedMagnitude value)
        (word - signOffset value)
        magnitudeAccepted
        proposalAccepted

    -- Expand the encoder and substitute the known magnitude.
    unfold encode

    rw [sameMagnitude]

    -- The proposed result lies within the finite range.
    rw [ite_eq_left magnitudeFinite]

    -- Removing and restoring the sign recovers the original word.
    rw [Nat.sub_add_cancel signValid]


  -- Reverse direction. Every word constructed by the encoder
  -- satisfies the numerical acceptance rule.
  · intro encoded

    unfold encode at encoded

    dsimp only at encoded

    -- Consider successful encoding and overflow separately.
    split at encoded

    · rename_i finite

      -- Equality of two successful optional results implies
      -- equality of their contained words.
      have wordEquality :=
        Option.some.inj encoded

      rw [← wordEquality]

      -- Establish each acceptance condition.
      apply (accepts_iff value
        (roundedMagnitude value + signOffset value)).mpr

      -- Remove the restored sign contribution.
      rw [Nat.add_sub_cancel]

      apply And.intro

      -- The resulting word contains the required sign.
      · exact Nat.le_add_left
          (signOffset value)
          (roundedMagnitude value)

      -- The magnitude is finite and numerically accepted.
      · exact And.intro finite magnitudeAccepted

    -- Overflow cannot produce a successful encoded word.
    · cases encoded


/-! ## 8. Characterization of overflow -/

/--
The encoder rejects a rational exactly when its correctly
rounded magnitude reaches the overflow grid point.
-/
theorem encode_overflow_iff
    (value : Rat) :

    encode value = none ↔
      acceptsMagnitude value overflowIndex = true := by

  have magnitudeAccepted :=
    roundedMagnitude_correct value

  -- Every accepted magnitude lies within the extended grid.
  have withinGrid :
      roundedMagnitude value ≤ overflowIndex := by

    unfold acceptsMagnitude at magnitudeAccepted
    unfold Rounding.accepts at magnitudeAccepted

    have conditions :=
      of_decide_eq_true magnitudeAccepted

    exact conditions.right.left

  apply Iff.intro

  -- A rejected encoding must have selected the overflow point.
  · intro noWord

    unfold encode at noWord

    dsimp only at noWord

    split at noWord

    -- A finite magnitude would have produced a word.
    · cases noWord

    · rename_i outsideFiniteRange

      -- The magnitude is both at least and at most the limit.
      have atLimit :
          roundedMagnitude value = overflowIndex :=

        Nat.le_antisymm
          withinGrid
          (Nat.le_of_not_lt outsideFiniteRange)

      rw [← atLimit]

      exact magnitudeAccepted

  -- An accepted overflow point forces encoding to reject.
  · intro overflowAccepted

    have atLimit :
        roundedMagnitude value = overflowIndex :=

      magnitude_unique
        value
        (roundedMagnitude value)
        overflowIndex
        magnitudeAccepted
        overflowAccepted

    unfold encode

    rw [atLimit]

    rw [ite_eq_right (Nat.lt_irrefl overflowIndex)]


/-! ## 9. Encoder regression checks -/

section

-- Exact mathematical zero.
#guard encode 0 == some 0x0000000000000000

-- Positive and negative one.
#guard encode 1 == some 0x3ff0000000000000
#guard encode (-1) == some 0xbff0000000000000

-- A rational without an exact finite binary representation.
#guard encode (1 / 3) == some 0x3fd5555555555555


-- Halfway between zero and the smallest subnormal.
private def encoderHalfSubnormal : Rat :=
  Rat.divInt 1 (2 ^ 1075)

-- The even neighboring magnitude is zero.
#guard encode encoderHalfSubnormal ==
  some 0x0000000000000000

-- Preserve the sign when a negative value underflows.
#guard encode (-encoderHalfSubnormal) ==
  some 0x8000000000000000

-- The upper neighbor wins an exact midpoint tie here.
#guard encode (3 * encoderHalfSubnormal) ==
  some 0x0000000000000002


-- Halfway between the largest subnormal and smallest normal.
private def normalBoundary : Rat :=
  Rat.divInt (2 ^ 53 - 1) (2 ^ 1075)

#guard encode normalBoundary ==
  some 0x0010000000000000


-- Halfway between one and its immediate successor.
private def encoderHalfwayAboveOne : Rat :=
  1 + Rat.divInt 1 (2 ^ 53)

#guard encode encoderHalfwayAboveOne ==
  some 0x3ff0000000000000


-- Verify the largest finite result and overflow boundary.
private def encoderOverflowThreshold : Rat :=
  Rat.ofInt (2 ^ 1024 - 2 ^ 970)

#guard encode (encoderOverflowThreshold - 1) ==
  some 0x7fefffffffffffff

#guard (encode encoderOverflowThreshold).isNone

#guard (encode (-encoderOverflowThreshold)).isNone

end

end Portable.Binary64
