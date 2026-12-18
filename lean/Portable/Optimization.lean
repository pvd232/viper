import Portable.Correctness

/-!
# Verified algebraic optimization

Establish the bilinear dot-product identity and use it to
construct execution plans that preserve requested outputs.

The original mathematical expression remains the specification
against which each execution plan is verified.
-/

namespace Portable.Optimization

open Portable.Exact

/-! ## 1. Algebraic foundation -/

/--
Prove the bilinear identity over an arbitrary finite sequence
of rational coordinates.

Each function maps a coordinate index to its rational value.
The proof proceeds by induction over the vector dimension.
-/
private theorem sum_four
    {n : Nat}
    (a b c d : Fin n → Rat) :

    (List.ofFn (fun i => (a i - b i) * (c i - d i))).sum =
      ((List.ofFn (fun i => a i * c i)).sum +
       (List.ofFn (fun i => b i * d i)).sum) -
      ((List.ofFn (fun i => a i * d i)).sum +
       (List.ofFn (fun i => b i * c i)).sum) := by

  induction n with

  -- Empty vectors contribute zero to every sum.
  | zero =>
      simp only [List.ofFn_zero, List.sum_nil]
      grind

  -- Separate the first coordinate from the remaining vector.
  | succ n ih =>
      simp only [List.ofFn_succ, List.sum_cons]

      -- Apply the identity already proved for the remaining n
      -- coordinates.
      rw [ih
        (fun i => a i.succ)
        (fun i => b i.succ)
        (fun i => c i.succ)
        (fun i => d i.succ)]

      -- Distribute multiplication and rearrange rational terms.
      grind


/--
The dot product of two vector differences equals the
corresponding signed combination of four dot products.

This theorem holds for every dimension and every rational vector.
-/
theorem four_dot
    {n : Nat}
    (a b c d : Coords n) :

    dotSpec (subSpec a b) (subSpec c d) =
      (dotSpec a c + dotSpec b d) -
      (dotSpec a d + dotSpec b c) := by

  -- Express vector arithmetic as sums over coordinates.
  simp only [
    dotSpec,
    subSpec,
    _root_.Vector.getElem_ofFn,
    ← _root_.Vector.sum_toList,
    _root_.Vector.toList_ofFn
  ]

  -- Apply the finite-sum identity.
  exact sum_four
    (fun i : Fin n => a[i.val])
    (fun i : Fin n => b[i.val])
    (fun i : Fin n => c[i.val])
    (fun i : Fin n => d[i.val])


/-! ## 2. Expression-level optimization -/

section

-- These parameters remain available throughout this section.
-- All four expressions share the same ordered coordinate axis.
variable {axis : List String}
variable (a b c d : Expr (.vector axis))

/--
An equivalent restart separation expression using one dot
product and two vector subtractions.
-/
def factored : Expr .scalar :=
  .scale (1 / 2)
    (.dot (.vsub a b) (.vsub c d))


/--
The optimized expression has exactly the same mathematical
meaning as the original expression.

The equality also covers unavailable operands.
-/
theorem factored_correct (rows : List Decoded) :

    denote rows (factored a b c d) =
      denote rows (restartSeparation a b c d) := by

  -- Expand the mathematical meaning of both expressions.
  simp only [factored, restartSeparation, denote]

  -- Each operand either supplies a value or is unavailable.
  -- Consider every combination and apply the algebraic identity.
  cases denote rows a <;>
    cases denote rows b <;>
    cases denote rows c <;>
    cases denote rows d <;>
    simp [both, four_dot]


/--
The actual executable evaluator returns identical results
for the original and optimized expressions on every input.
-/
theorem evaluate_factored (inputs : List Binding) :

    evaluate (factored a b c d) inputs =
      evaluate (restartSeparation a b c d) inputs := by

  -- Evaluator correctness connects execution to mathematical meaning.
  -- The preceding theorem establishes equality of those meanings.
  simp only [evaluate_correct, factored_correct]

end


/-! ## 3. General execution-plan abstraction -/

/-- The requested fields in order. A caller asking for the component
products constrains the plan more than a caller asking only for the score. -/
abbrev Request := List (String × Expr .scalar)

/-- The corresponding ordered collection of exact results. -/
abbrev Results := List (String × Rat)

/--
Interpret every requested expression according to its
mathematical meaning.

Preserve the requested field names and their order.
Reject the complete request if any result is unavailable.
-/
def reference (rows : List Decoded) :
    Request → Option Results

  | [] => some []

  | (name, expr) :: rest => do
      let value ← denote rows expr
      let remaining ← reference rows rest
      return (name, value) :: remaining


/--
An execution plan certified against a particular request.

Constructing a plan requires both an executable implementation
and a proof that it preserves the complete requested result.
-/
structure Plan (request : Request) where

  /-- Resolve dependencies and prepare the calculation. -/
  prepare : List Decoded → Option (Unit → Results)

  /-- Every prepared calculation agrees with the specification. -/
  correct : ∀ rows,
    runPlan (prepare rows) = reference rows request


/--
Validate and decode the inputs once, then execute the
certified plan.
-/
def execute {request : Request}
    (plan : Plan request)
    (inputs : List Binding) : Option Results := do

  let rows ← decodeInputs inputs
  runPlan (plan.prepare rows)


/--
Every certified execution plan returns the complete requested
results after the common input admission procedure.
-/
theorem execute_correct
    {request : Request}
    (plan : Plan request)
    (inputs : List Binding) :

    execute plan inputs =
      (do
        guard (inputs.map Binding.role).Nodup
        let rows ← inputs.mapM decodeBinding
        reference rows request) := by

  unfold execute
  simp only [decodeInputs, bind_assoc, plan.correct]


/-! ## 4. Scalar-only execution plan -/

section

variable {axis : List String}
variable (a b c d : Expr (.vector axis))

/-- Preserve the original expression as the requested metric. -/
def scalarRequest : Request :=
  [("separation", restartSeparation a b c d)]


/--
Execute the factored expression when only the final scalar
has been requested.
-/
def scalarPlan : Plan (scalarRequest a b c d) where

  prepare rows := do
    let score ← bindExpr rows (factored a b c d)

    return fun _ =>
      [("separation", score ())]

  correct rows := by

    -- Rewrite the original specification using our proven identity.
    simp only [scalarRequest, reference, ← factored_correct]

    -- Connect mathematical meaning to executable evaluation.
    simp only [← bindExpr_correct]

    -- Establish agreement for success and rejection.
    cases bindExpr rows (factored a b c d) <;> rfl


/-! ## 5. Multi-output execution plan -/

/--
Request both the final separation and its four constituent
dot products.
-/
def detailedRequest : Request :=
  [("separation", restartSeparation a b c d),
   ("ac", .dot a c),
   ("bd", .dot b d),
   ("ad", .dot a d),
   ("bc", .dot b c)]


/--
Expose the original expression in terms of its four component
values without expanding their internal calculations.
-/
private theorem separation_parts (rows : List Decoded) :

    denote rows (restartSeparation a b c d) =
      (both (· - ·)
        (both (· + ·)
          (denote rows (.dot a c))
          (denote rows (.dot b d)))
        (both (· + ·)
          (denote rows (.dot a d))
          (denote rows (.dot b c)))).map
            (fun x => (1 / 2 : Rat) * x) := by

  rfl


/--
Compute each requested component once and reuse its value
to construct the final separation.
-/
def detailedPlan : Plan (detailedRequest a b c d) where

  prepare rows := do

    -- Resolve all four computations before executing arithmetic.
    let ac ← bindExpr rows (.dot a c)
    let bd ← bindExpr rows (.dot b d)
    let ad ← bindExpr rows (.dot a d)
    let bc ← bindExpr rows (.dot b c)

    return fun _ =>

      -- Each call with () executes one deferred dot product. Bind its
      -- result here so both the score and the returned field use it.
      let p := ac ()
      let q := bd ()
      let r := ad ()
      let s := bc ()

      -- Reuse the materialized values.
      let score := (1 / 2 : Rat) * ((p + q) - (r + s))

      -- Preserve every requested field and its position.
      [("separation", score),
       ("ac", p),
       ("bd", q),
       ("ad", r),
       ("bc", s)]

  correct rows := by

    -- Express the specification through the component results.
    simp only [detailedRequest, reference, separation_parts]

    -- Substitute the verified executable computations.
    simp only [← bindExpr_correct]

    -- Check every possible combination of available components.
    cases bindExpr rows (.dot a c) <;>
      cases bindExpr rows (.dot b d) <;>
      cases bindExpr rows (.dot a d) <;>
      cases bindExpr rows (.dot b c) <;>
      rfl


/--
Both concrete plans preserve their complete original requests.
Expose the two proofs together for the axiom audit.
-/
theorem restart_plans_correct (rows : List Decoded) :

    runPlan ((scalarPlan a b c d).prepare rows) =
      reference rows (scalarRequest a b c d) ∧

    runPlan ((detailedPlan a b c d).prepare rows) =
      reference rows (detailedRequest a b c d) := by

  exact ⟨(scalarPlan a b c d).correct rows,
         (detailedPlan a b c d).correct rows⟩

end


/-! ## 6. Execution-plan regression checks -/

section

-- Construct four symbolic inputs on a shared coordinate axis.
private def operand (name : String) :=
  Expr.input name ["x", "y"]

private def scoreOnly :=
  scalarPlan
    (operand "a") (operand "b")
    (operand "c") (operand "d")

private def withComponents :=
  detailedPlan
    (operand "a") (operand "b")
    (operand "c") (operand "d")

-- Two orthogonal binary32 unit vectors.
private def e1 : Array Nat := #[0x3f800000, 0]
private def e2 : Array Nat := #[0, 0x3f800000]

-- Corresponding inputs are identical.
/-- Individual vector inputs for the original plan regression. -/
private def sample : List Binding :=
  [
    Binding.mk (InputRole.single "a") ["x", "y"] e1,
    Binding.mk (InputRole.single "b") ["x", "y"] e2,
    Binding.mk (InputRole.single "c") ["x", "y"] e1,
    Binding.mk (InputRole.single "d") ["x", "y"] e2
  ]
-- Scalar-only execution produces the expected score.
#guard execute scoreOnly sample ==
  some [("separation", 1)]

-- Detailed execution preserves every requested component.
#guard execute withComponents sample ==
  some [("separation", 1),
        ("ac", 1),
        ("bd", 1),
        ("ad", 0),
        ("bc", 0)]

-- Losing a component changes the result even when its
-- numerical value duplicates another component.
#guard execute withComponents sample !=
  some [("separation", 1),
        ("ac", 1),
        ("bd", 1),
        ("ad", 0)]

-- Both plans reject missing input roles.
#guard (execute scoreOnly sample.dropLast).isNone
#guard (execute withComponents sample.dropLast).isNone
/-! ### Optimized execution over collection means -/

/-- Shared coordinate ordering for all four collections. -/
private def sharedAxis : List String :=
  ["x", "y"]

/-- Collection A contains three source occurrences. -/
private def meanA : Expr (.vector sharedAxis) :=
  Expr.mean "A" sharedAxis [4, 9, 12]

/-- Collection B contains one source occurrence. -/
private def meanB : Expr (.vector sharedAxis) :=
  Expr.mean "B" sharedAxis [4]

/-- Collection C contains one source occurrence. -/
private def meanC : Expr (.vector sharedAxis) :=
  Expr.mean "C" sharedAxis [7]

/-- Collection D contains two source occurrences. -/
private def meanD : Expr (.vector sharedAxis) :=
  Expr.mean "D" sharedAxis [2, 8]


/-- Supply aligned vectors with unequal collection sizes. -/
private def restartInputs : List Binding :=
  [
    Binding.mk (InputRole.member "A" 4) sharedAxis e1,
    Binding.mk (InputRole.member "A" 9) sharedAxis e1,
    Binding.mk (InputRole.member "A" 12) sharedAxis e2,

    Binding.mk (InputRole.member "B" 4) sharedAxis e2,

    Binding.mk (InputRole.member "C" 7) sharedAxis e1,

    Binding.mk (InputRole.member "D" 2) sharedAxis e1,
    Binding.mk (InputRole.member "D" 8) sharedAxis e2
  ]


/-- Reuse the existing scalar-only execution plan. -/
private def restartScoreOnly :=
  scalarPlan meanA meanB meanC meanD


/-- Reuse the existing multi-output execution plan. -/
private def restartWithComponents :=
  detailedPlan meanA meanB meanC meanD


-- Verify the optimized calculation.
#guard execute restartScoreOnly restartInputs ==
  some [("separation", (1 / 3 : Rat))]


-- Verify every component of the expanded calculation.
#guard execute restartWithComponents restartInputs ==
  some [
    ("separation", (1 / 3 : Rat)),
    ("ac", (2 / 3 : Rat)),
    ("bd", (1 / 2 : Rat)),
    ("ad", (1 / 2 : Rat)),
    ("bc", (0 : Rat))
  ]


-- Both execution plans must reject a missing occurrence.
#guard (execute restartScoreOnly restartInputs.dropLast).isNone

#guard (execute restartWithComponents restartInputs.dropLast).isNone

end

end Portable.Optimization
