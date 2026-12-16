import Portable.Cosine
import Portable.Encoder
import Portable.Optimization

/-!
# Portable metric results

Convert exact mathematical results into portable numerical
representations and independently verify proposed results.

Every accepted result must preserve the requested names,
ordering, numerical values and definedness policy.
-/

namespace Portable.Output

open Portable.Exact
open Portable.Optimization


/-! ## 1. Result representation -/

/--
A numerical result has one of two representations.

The binary64 constructor carries a candidate bit pattern. Its Nat type
alone imposes no width or finiteness check. Acceptance establishes both.

An undefined result carries a specific mathematical reason.
Currently, cosine similarity permits zeroNorm.
-/
inductive Outcome where
  | binary64 (bits : Nat)
  | zeroNorm
  deriving DecidableEq, Repr


/--
One metric call returns its named outcomes in the requested order.
The checker compares field names, positions and values.
-/
abbrev MetricResult := List (String × Outcome)

/-! ## 2. Metric result encoding and verification -/

/--
Encode every requested exact scalar.

If any scalar overflows, reject the entire result.
-/
def encodeFields : Results → Option MetricResult

  -- An empty request produces an empty result.
  | [] => some []

  -- Encode the current value and recursively encode the rest.
  | (name, value) :: rest => do

      let bits ← Binary64.encode value
      let tail ← encodeFields rest

      return (name, Outcome.binary64 bits) :: tail


/--
Independently verify a proposed result against exact results.

Each field must have the expected name and numerical value.
Missing, additional or undefined fields are rejected.
-/
def checkFields : Results → MetricResult → Bool

  -- Both lists have been consumed successfully.
  | [], [] => true

  -- Compare the next expected value with the proposed binary64.
  | (name, value) :: rest, (label, Outcome.binary64 bits) :: claims =>

      decide (name = label) &&
      Binary64.accepts value bits &&
      checkFields rest claims

  -- Every other combination is invalid.
  | _, _ => false

/--
A proposed result passes independent verification if and
only if it equals the result constructed by the encoder.
-/
theorem checkFields_iff
    (values : Results)
    (proposal : MetricResult) :

    checkFields values proposal = true ↔
      encodeFields values = some proposal := by

  -- A recursive step consumes one field from each list. Generalizing
  -- the proposal lets the induction hypothesis apply to its shorter tail.
  induction values generalizing proposal with
  | nil =>
    cases proposal with
    | nil =>
      simp [checkFields, encodeFields]
    | cons claim claims =>
      simp [checkFields, encodeFields]

  | cons field rest inductionHypothesis =>
    obtain ⟨name, value⟩ := field

    cases proposal with
    | nil =>
      simp [checkFields, encodeFields, Option.bind_eq_some_iff]

    | cons claim claims =>
      obtain ⟨label, outcome⟩ := claim

      cases outcome with
      | zeroNorm =>
        simp [checkFields, encodeFields, Option.bind_eq_some_iff]

      | binary64 bits =>

              -- Consider whether the current value overflows.
              cases headResult : Binary64.encode value with

              | none =>
                  simp [checkFields, encodeFields,
                    Binary64.encode_correct, headResult]

              | some actual =>

                  -- Consider whether the remaining values encode.
                  cases tailResult : encodeFields rest with

                  | none =>
                      simp [checkFields, encodeFields,
                        inductionHypothesis, headResult, tailResult]

                  | some tail =>

                      -- Apply PM-06B to the current scalar.
                      -- Apply induction to all remaining scalars.
                      simp [checkFields, encodeFields,
                        Binary64.encode_correct, inductionHypothesis,
                        headResult, tailResult, and_assoc]
/-! ## 3. Undefined numerical outcomes -/

/--
Translate our common representation into the existing
certified cosine checker's representation.
-/
def acceptsCosine
    (left right : Portable.Vector)
    (claim : Outcome) : Bool :=

  match claim with
  | Outcome.binary64 bits =>
      Portable.check left right (some bits)

  | Outcome.zeroNorm =>
      Portable.check left right none


/--
Cosine similarity is undefined exactly when at least one
of the admitted vectors has zero squared norm.
-/
theorem cosine_zeroNorm_iff
    (left right : Portable.Vector) :

    acceptsCosine left right Outcome.zeroNorm = true ↔
      left.normSq = 0 ∨ right.normSq = 0 := by

  simp [acceptsCosine, Portable.check,
    Portable.verdict, Nat.mul_eq_zero]

/-! ## 4. End-to-end numerical correctness -/

/--
Evaluate the original mathematical request after admitting
and decoding its inputs.

This provides the reference meaning independently of any
particular optimized execution plan.
-/
def expectedResults
    (request : Request)
    (inputs : List Binding) : Option Results := do

  let rows ← decodeInputs inputs

  reference rows request


/--
The canonical numerical meaning of a request.

First evaluate exactly, then round each requested scalar.
-/
def canonical
    (request : Request)
    (inputs : List Binding) : Option MetricResult := do

  let values ← expectedResults request inputs

  encodeFields values


/--
Produce a numerical result using a certified execution plan.
-/
def produce
    {request : Request}
    (plan : Plan request)
    (inputs : List Binding) : Option MetricResult := do

  let values ← execute plan inputs

  encodeFields values


/--
Verify a proposed result against the original expression.
-/
def verify
    (request : Request)
    (inputs : List Binding)
    (proposal : MetricResult) : Bool :=

  match expectedResults request inputs with

  | none => false

  | some values =>
      checkFields values proposal

/--
Every certified execution plan produces the canonical result.
-/
theorem produce_correct
    {request : Request}
    (plan : Plan request)
    (inputs : List Binding) :

    produce plan inputs = canonical request inputs := by

  unfold produce

  -- Replace the selected plan with the reference request. Unfold
  -- admission to see the same checks in the same order on both sides.
  rw [execute_correct plan inputs]
  simp only [canonical, expectedResults, decodeInputs, bind_assoc]


/--
The portable metrics acceptance rule.

A proposed result is accepted exactly when it is the
canonical numerical representation of the original request.
-/
theorem verify_iff
    (request : Request)
    (inputs : List Binding)
    (proposal : MetricResult) :

    verify request inputs proposal = true ↔
      canonical request inputs = some proposal := by

  unfold verify
  unfold canonical

  cases expectedResults request inputs with

  -- Input admission or mathematical evaluation failed.
  | none =>
      simp

  -- Apply our result-level encoding theorem.
  | some values =>
      exact checkFields_iff values proposal

/-! ## 5. Numerical portability -/

/--
Any two certified execution plans for the same request
produce identical numerical results.
-/
theorem plan_parity
    {request : Request}
    (left right : Plan request)
    (inputs : List Binding) :

    produce left inputs = produce right inputs := by

  -- Both results equal the same canonical result.
  rw [produce_correct left inputs]
  rw [produce_correct right inputs]


/--
Any two independently accepted results are identical.

This includes every output name and every numerical bit.
-/
theorem accepted_unique
    (request : Request)
    (inputs : List Binding)
    (first second : MetricResult)
    (firstAccepted : verify request inputs first = true)
    (secondAccepted : verify request inputs second = true) :

    first = second := by

  -- Both accepted results equal the canonical result.
  have firstCanonical :=
    (verify_iff request inputs first).mp firstAccepted

  have secondCanonical :=
    (verify_iff request inputs second).mp secondAccepted

  -- Substitute the first result into the second equality.
  rw [firstCanonical] at secondCanonical

  -- Remove the surrounding Option.some constructors.
  exact Option.some.inj secondCanonical

/--
Numerically verify the first result and compare the second
result against it using exact equality.
-/
def verifyPair
    (request : Request)
    (inputs : List Binding)
    (first second : MetricResult) : Bool :=

  verify request inputs first && decide (first = second)


/--
Reusing an accepted numerical result is equivalent to
independently verifying both numerical results.
-/
theorem verifyPair_iff
    (request : Request)
    (inputs : List Binding)
    (first second : MetricResult) :

    verifyPair request inputs first second = true ↔
      verify request inputs first = true ∧
      verify request inputs second = true := by

  unfold verifyPair

  simp only [Bool.and_eq_true, decide_eq_true_eq]

  apply Iff.intro

  -- Forward direction.
  -- Equal results inherit the same verification result.
  · intro checked

    have same := checked.right

    rw [← same]

    exact And.intro checked.left checked.left

  -- Reverse direction.
  -- Independently accepted results must be identical.
  · intro both

    have same :=
      accepted_unique request inputs first second
        both.left both.right

    exact And.intro both.left same

/-! ## 6. Existence of accepted results -/

/--
Every requested value lies below the binary64 overflow
threshold after rounding.
-/
def Fits (values : Results) : Prop :=

  ∀ field ∈ values,
    Binary64.acceptsMagnitude field.snd
      Binary64.overflowIndex = false


/--
Every finite collection of representable exact values
has an encoded result.
-/
private theorem encodeFields_exists
    (values : Results)
    (fits : Fits values) :

    ∃ result, encodeFields values = some result := by

  induction values with

  | nil =>
      exact Exists.intro [] rfl

  | cons field rest inductionHypothesis =>

      obtain ⟨name, value⟩ := field

      -- The first value cannot overflow.
      have headFits :
          Binary64.acceptsMagnitude value
            Binary64.overflowIndex = false :=
        fits (name, value) (by simp)

      -- The remaining values cannot overflow either.
      have tailFits : Fits rest := by

        intro entry
        intro member

        exact fits entry
          (List.mem_cons_of_mem (name, value) member)

      -- Obtain an encoding of the remaining values.
      obtain ⟨tail, tailResult⟩ :=
        inductionHypothesis tailFits

      cases headResult : Binary64.encode value with

      | none =>

          -- PM-06B says encoding failure implies overflow.
          have overflow :=
            (Binary64.encode_overflow_iff value).mp headResult

          -- This contradicts our representability assumption.
          rw [headFits] at overflow

          cases overflow

      | some bits =>

          -- Construct the complete encoded result.
          apply Exists.intro ((name, Outcome.binary64 bits) :: tail)

          simp [encodeFields, headResult, tailResult]


/--
Every certified plan produces an accepted result whenever
evaluation succeeds and all requested results are representable.
-/
theorem accepted_exists
    {request : Request}
    (plan : Plan request)
    (inputs : List Binding)
    (values : Results)
    (valid : expectedResults request inputs = some values)
    (fits : Fits values) :

    ∃ result,
      produce plan inputs = some result ∧
      verify request inputs result = true := by

  -- Obtain the encoded representation.
  obtain ⟨result, encoded⟩ :=
    encodeFields_exists values fits

  -- Establish that it is the canonical result.
  have canonicalValue : canonical request inputs = some result := by

    unfold canonical
    rw [valid]

    exact encoded

  -- Supply the result as our existence witness.
  apply Exists.intro result

  -- Prove both production and acceptance.
  apply And.intro

  · rw [produce_correct plan inputs]
    exact canonicalValue

  · exact (verify_iff request inputs result).mpr canonicalValue

/-! ## 7. Restart separation regression tests -/

namespace Example

def axis : List String := ["x"]

-- Averages to exactly 2/3.
def a := Expr.mean "A" axis [4, 9, 12]

def b := Expr.input "B" axis
def c := Expr.input "C" axis
def d := Expr.input "D" axis


-- Raw binary32 inputs.
-- A = [1, 1, 0], B = 0, C = 1, D = 0.
def inputs : List Binding :=
  [
    Binding.mk (InputRole.member "A" 4) axis #[0x3f800000],
    Binding.mk (InputRole.member "A" 9) axis #[0x3f800000],
    Binding.mk (InputRole.member "A" 12) axis #[0],

    Binding.mk (InputRole.single "B") axis #[0],
    Binding.mk (InputRole.single "C") axis #[0x3f800000],
    Binding.mk (InputRole.single "D") axis #[0]
  ]


def request := detailedRequest a b c d

def plan := detailedPlan a b c d


-- Construct a proposed result with a configurable score.
def resultWith (score : Nat) : MetricResult :=
  [
    ("separation", Outcome.binary64 score),
    ("ac", Outcome.binary64 0x3fe5555555555555),
    ("bd", Outcome.binary64 0),
    ("ad", Outcome.binary64 0),
    ("bc", Outcome.binary64 0)
  ]


-- Correctly rounded binary64 representation of 1/3.
def expected := resultWith 0x3fd5555555555555

-- Exactly one representable step above the correct answer.
def adjacent := resultWith 0x3fd5555555555556


-- The certified plan produces every expected binary64.
#guard produce plan inputs == some expected

-- Two correct results pass.
#guard verifyPair request inputs expected expected

-- Two identical but incorrect results fail.
#guard verifyPair request inputs adjacent adjacent == false

-- Incorrect ordering and incomplete results fail.
#guard verify request inputs expected.reverse == false

#guard verify request inputs expected.dropLast == false

-- Missing inputs fail both production and verification.
#guard verify request inputs.dropLast expected == false

#guard (produce plan inputs.dropLast).isNone

-- A single overflow invalidates the entire result.
#guard (encodeFields [
  ("ok", 1),
  ("huge", Rat.ofInt (2 ^ 1024))
]).isNone

-- Numerical zero cannot be substituted with undefined.
#guard checkFields [("x", 0)] [("x", Outcome.zeroNorm)] == false

-- A genuine zero-norm cosine input permits undefined.
#guard acceptsCosine
  (Portable.prepare [0])
  (Portable.prepare [0x3f800000])
  Outcome.zeroNorm

-- Two nonzero vectors prohibit undefined.
#guard acceptsCosine
  (Portable.prepare [0x3f800000])
  (Portable.prepare [0x3f800000])
  Outcome.zeroNorm == false

end Example

end Portable.Output
