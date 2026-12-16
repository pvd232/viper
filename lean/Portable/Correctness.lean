import Portable.Evaluation

/-!
# Compositional correctness of portable expressions

Define mathematical semantics independently of the executable
expression evaluator.

Prove agreement for individual vector operations, input lookup
and arbitrary compositions of supported expressions.
-/

namespace Portable.Exact

/-! ## 1. Mathematical specifications -/

/--
Vector subtraction defined independently at every coordinate.

Fin n represents a natural number strictly smaller than n.
Every coordinate access is therefore within bounds.
-/
def subSpec {n : Nat} (x y : Coords n) : Coords n :=
  _root_.Vector.ofFn
    (fun i : Fin n => x[i.val] - y[i.val])

/--
The mathematical dot product.

Construct the product at each coordinate and take their sum.
-/
def dotSpec {n : Nat} (x y : Coords n) : Rat :=
  (_root_.Vector.ofFn
    (fun i : Fin n => x[i.val] * y[i.val])).sum


/-! ## 2. Correctness of primitive vector operations -/

/--
Applying an operation with zipWith produces exactly the vector
defined by applying that operation independently at each index.
-/
private theorem zipWith_correct
    {n : Nat}
    (f : Rat → Rat → Rat)
    (x y : Coords n) :

    _root_.Vector.zipWith f x y =
      _root_.Vector.ofFn
        (fun i : Fin n => f x[i.val] y[i.val]) := by

  -- Two vectors are equal when every coordinate agrees.
  apply _root_.Vector.ext

  -- Choose an arbitrary coordinate and its bounds proof.
  intro i hi

  -- Reduce both sides to the same coordinate calculation.
  simp only [_root_.Vector.getElem_zipWith,
             _root_.Vector.getElem_ofFn]


/--
Executable vector subtraction agrees with its mathematical
definition for every vector length and every pair of inputs.
-/
theorem vectorSub_correct
    {n : Nat} (x y : Coords n) :

    vectorSub x y = subSpec x y := by

  exact zipWith_correct (· - ·) x y


/--
The executable dot product agrees with the mathematical sum
of coordinatewise products.

Rational addition is associative and has zero as its identity,
so the accumulator produces the same exact result.
-/
theorem dotProduct_correct
    {n : Nat} (x y : Coords n) :

    dotProduct x y = dotSpec x y := by

  -- Expose the definitions on both sides.
  unfold dotProduct dotSpec

  -- Replace executable vector multiplication with its
  -- coordinatewise mathematical definition.
  rw [zipWith_correct]

  -- Establish equivalence between summation and accumulation.
  rw [_root_.Vector.sum_eq_foldl]


/-! ## 3. Mathematical input resolution -/

/--
Resolve a role by inspecting the supplied rows in order.

A matching role must also have the expected ordered axis.
An exhausted collection represents a missing input.
-/
def inputSpec (role : String) (axis : List String) :
    List Decoded → Option (Coords axis.length)

  | [] => none

  | row :: rest =>
      if row.role = role then
        if h : row.axis = axis then
          some (row.values.cast (congrArg List.length h))
        else
          none
      else
        inputSpec role axis rest


/-- Execute a successfully prepared calculation. -/
def runPlan {α : Type}
    (plan : Option (Unit → α)) : Option α := do

  let compute ← plan
  return compute ()


/--
The executable input lookup agrees with the mathematical
resolution rule for every collection of decoded inputs.
-/
theorem input_correct
    (rows : List Decoded)
    (role : String)
    (axis : List String) :

    runPlan (bindExpr rows (.input role axis)) =
      inputSpec role axis rows := by

  -- Induct over the supplied collection of inputs.
  induction rows with

  -- An empty collection cannot resolve a role.
  | nil => rfl

  -- Consider the first row and the remaining collection.
  | cons row rest ih =>

      rw [bindExpr, inputSpec, List.find?_cons]

      -- Either the first row matches the requested role,
      -- or resolution continues through the remaining rows.
      by_cases hr : row.role = role

      · rw [ite_eq_left hr, beq_iff_eq.mpr hr]

        -- A matching role must also have a matching axis.
        by_cases ha : row.axis = axis <;>
          simp [runPlan, ha]

      · rw [ite_eq_right hr, beq_eq_false_iff_ne.mpr hr]

        -- Apply the result already established for the tail.
        exact ih


/-! ## 4. Mathematical expression semantics -/

/--
Apply a binary mathematical operation when both operands exist.

Any missing operand makes the complete expression unavailable.
-/
def both {α β : Type}
    (f : α → α → β)
    (x y : Option α) : Option β :=

  match x, y with
  | some a, some b => some (f a b)
  | _, _ => none


/--
The mathematical meaning of each expression constructor.

This definition operates directly on mathematical values.
Each compound expression derives its meaning recursively
from the meanings of its constituent expressions.
-/
def denote (rows : List Decoded) :
    {s : Shape} → Expr s → Option (Value s)

  | _, .input role axis =>
      inputSpec role axis rows

  | _, .vsub a b =>
      both subSpec (denote rows a) (denote rows b)

  | _, .dot a b =>
      both dotSpec (denote rows a) (denote rows b)

  | _, .add a b =>
      both (· + ·) (denote rows a) (denote rows b)

  | _, .sub a b =>
      both (· - ·) (denote rows a) (denote rows b)

  | _, .scale factor a =>
      (denote rows a).map (fun x => factor * x)


/-! ## 5. Structural induction over arbitrary expressions -/

/--
Executing a prepared expression produces exactly its
mathematical meaning for every shape and expression tree.

The equality covers both successful values and rejection.
-/
theorem bindExpr_correct
    (rows : List Decoded)
    {s : Shape}
    (e : Expr s) :

    runPlan (bindExpr rows e) = denote rows e := by

  -- Generate one proof obligation for each Expr constructor.
  induction e with

  -- Base case. Inputs are correct by the lookup theorem.
  | input role axis =>
      exact input_correct rows role axis

  -- Vector subtraction.
  | vsub a b ha hb =>
      simp only [bindExpr, denote, ← ha, ← hb,
                 vectorSub_correct]

      cases bindExpr rows a <;>
        cases bindExpr rows b <;> rfl

  -- Dot product.
  | dot a b ha hb =>
      simp only [bindExpr, denote, ← ha, ← hb,
                 dotProduct_correct]

      cases bindExpr rows a <;>
        cases bindExpr rows b <;> rfl

  -- Scalar addition.
  | add a b ha hb =>
      simp only [bindExpr, denote, ← ha, ← hb]

      cases bindExpr rows a <;>
        cases bindExpr rows b <;> rfl

  -- Scalar subtraction.
  | sub a b ha hb =>
      simp only [bindExpr, denote, ← ha, ← hb]

      cases bindExpr rows a <;>
        cases bindExpr rows b <;> rfl

  -- Rational scaling.
  | scale factor a ha =>
      simp only [bindExpr, denote, ← ha]

      cases bindExpr rows a <;> rfl


/-! ## 6. End-to-end evaluator agreement -/

/--
For every expression and supplied collection of bindings,
evaluation agrees with mathematical interpretation following
the same input admission and binary32 decoding checks.
-/
theorem evaluate_correct
    {s : Shape}
    (e : Expr s)
    (inputs : List Binding) :

    evaluate e inputs =
      (do
        guard (inputs.map Binding.role).Nodup
        let rows ← inputs.mapM decodeBinding
        denote rows e) := by

  unfold evaluate

  -- Replace mathematical interpretation with the equivalent
  -- executable calculation established by structural induction.
  simp only [← bindExpr_correct, runPlan]

end Portable.Exact
