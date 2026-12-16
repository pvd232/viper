import Portable.Cosine
import Portable.Encoder
import Portable.Optimization

/-!
# Portable metric results

Convert exact mathematical results into portable numerical
representations and independently verify proposed results.

Every accepted report must preserve the requested names,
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
An ordered collection of named numerical outcomes.

The order and names are part of the report's identity.
-/
abbrev Report := List (String × Outcome)

/-! ## 2. Report encoding and verification -/

/--
Encode every requested exact scalar.

If any scalar overflows, reject the entire report.
-/
def encodeFields : Results → Option Report

  -- An empty request produces an empty report.
  | [] => some []

  -- Encode the current value and recursively encode the rest.
  | (name, value) :: rest => do

      let bits ← Binary64.encode value
      let tail ← encodeFields rest

      return (name, Outcome.binary64 bits) :: tail


/--
Independently verify a proposed report against exact results.

Each field must have the expected name and numerical value.
Missing, additional or undefined fields are rejected.
-/
def checkFields : Results → Report → Bool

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
A proposed report passes independent verification if and
only if it equals the report constructed by the encoder.
-/
theorem checkFields_iff
    (values : Results)
    (proposal : Report) :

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
    (inputs : List Binding) : Option Report := do

  let values ← expectedResults request inputs

  encodeFields values


/--
Produce a numerical report using a certified execution plan.
-/
def produce
    {request : Request}
    (plan : Plan request)
    (inputs : List Binding) : Option Report := do

  let values ← execute plan inputs

  encodeFields values


/--
Verify a proposed report against the original expression.
-/
def verify
    (request : Request)
    (inputs : List Binding)
    (proposal : Report) : Bool :=

  match expectedResults request inputs with

  | none => false

  | some values =>
      checkFields values proposal

/--
Every certified execution plan produces the canonical report.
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

A proposed report is accepted exactly when it is the
canonical numerical representation of the original request.
-/
theorem verify_iff
    (request : Request)
    (inputs : List Binding)
    (proposal : Report) :

    verify request inputs proposal = true ↔
      canonical request inputs = some proposal := by

  unfold verify
  unfold canonical

  cases expectedResults request inputs with

  -- Input admission or mathematical evaluation failed.
  | none =>
      simp

  -- Apply our report-level encoding theorem.
  | some values =>
      exact checkFields_iff values proposal

/-! ## 5. Numerical portability -/

/--
Any two certified execution plans for the same request
produce identical numerical reports.
-/
theorem plan_parity
    {request : Request}
    (left right : Plan request)
    (inputs : List Binding) :

    produce left inputs = produce right inputs := by

  -- Both reports equal the same canonical report.
  rw [produce_correct left inputs]
  rw [produce_correct right inputs]


/--
Any two independently accepted reports are identical.

This includes every output name and every numerical bit.
-/
theorem accepted_unique
    (request : Request)
    (inputs : List Binding)
    (first second : Report)
    (firstAccepted : verify request inputs first = true)
    (secondAccepted : verify request inputs second = true) :

    first = second := by

  -- Both accepted reports equal the canonical result.
  have firstCanonical :=
    (verify_iff request inputs first).mp firstAccepted

  have secondCanonical :=
    (verify_iff request inputs second).mp secondAccepted

  -- Substitute the first report into the second equality.
  rw [firstCanonical] at secondCanonical

  -- Remove the surrounding Option.some constructors.
  exact Option.some.inj secondCanonical

/--
Numerically verify the first report and compare the second
report against it using exact equality.
-/
def verifyPair
    (request : Request)
    (inputs : List Binding)
    (first second : Report) : Bool :=

  verify request inputs first && decide (first = second)


/--
Reusing an accepted numerical result is equivalent to
independently verifying both numerical reports.
-/
theorem verifyPair_iff
    (request : Request)
    (inputs : List Binding)
    (first second : Report) :

    verifyPair request inputs first second = true ↔
      verify request inputs first = true ∧
      verify request inputs second = true := by

  unfold verifyPair

  simp only [Bool.and_eq_true, decide_eq_true_eq]

  apply Iff.intro

  -- Forward direction.
  -- Equal reports inherit the same verification result.
  · intro checked

    have same := checked.right

    rw [← same]

    exact And.intro checked.left checked.left

  -- Reverse direction.
  -- Independently accepted reports must be identical.
  · intro both

    have same :=
      accepted_unique request inputs first second
        both.left both.right

    exact And.intro both.left same

/-! ## 6. Existence of accepted reports -/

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
has an encoded report.
-/
private theorem encodeFields_exists
    (values : Results)
    (fits : Fits values) :

    ∃ report, encodeFields values = some report := by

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

          -- Construct the complete encoded report.
          apply Exists.intro ((name, Outcome.binary64 bits) :: tail)

          simp [encodeFields, headResult, tailResult]


/--
Every certified plan produces an accepted report whenever
evaluation succeeds and all requested results are representable.
-/
theorem accepted_exists
    {request : Request}
    (plan : Plan request)
    (inputs : List Binding)
    (values : Results)
    (valid : expectedResults request inputs = some values)
    (fits : Fits values) :

    ∃ report,
      produce plan inputs = some report ∧
      verify request inputs report = true := by

  -- Obtain the encoded representation.
  obtain ⟨report, encoded⟩ :=
    encodeFields_exists values fits

  -- Establish that it is the canonical report.
  have result : canonical request inputs = some report := by

    unfold canonical
    rw [valid]

    exact encoded

  -- Supply the report as our existence witness.
  apply Exists.intro report

  -- Prove both production and acceptance.
  apply And.intro

  · rw [produce_correct plan inputs]
    exact result

  · exact (verify_iff request inputs report).mpr result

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


-- Construct a proposed report with a configurable score.
def reportWith (score : Nat) : Report :=
  [
    ("separation", Outcome.binary64 score),
    ("ac", Outcome.binary64 0x3fe5555555555555),
    ("bd", Outcome.binary64 0),
    ("ad", Outcome.binary64 0),
    ("bc", Outcome.binary64 0)
  ]


-- Correctly rounded binary64 representation of 1/3.
def expected := reportWith 0x3fd5555555555555

-- Exactly one representable step above the correct answer.
def adjacent := reportWith 0x3fd5555555555556


-- The certified plan produces every expected binary64.
#guard produce plan inputs == some expected

-- Two correct reports pass.
#guard verifyPair request inputs expected expected

-- Two identical but incorrect reports fail.
#guard verifyPair request inputs adjacent adjacent == false

-- Incorrect ordering and incomplete reports fail.
#guard verify request inputs expected.reverse == false

#guard verify request inputs expected.dropLast == false

-- Missing inputs fail both production and verification.
#guard verify request inputs.dropLast expected == false

#guard (produce plan inputs.dropLast).isNone

-- A single overflow invalidates the entire report.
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
