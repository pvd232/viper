/-!
# Portable mathematical expressions

Define the mathematical operations supported by VIPER.

Every expression carries its result shape in its type.
The constructors enforce compatibility between operands.

Read Expr (.vector axis) as “an expression that will produce a vector
on exactly this ordered axis.” An axis in braces is inferred from the
operands. For example, a dot product can only be built when its two
inputs have the same axis. The result type records that it is scalar.

The constructor argument names also become fields in the operation
schema. Evaluation supplies values later, after checking input bindings.
-/

namespace Portable

/-! ## 1. Mathematical shapes -/

/-- The mathematical shape of an expression's result. -/
inductive Shape where
  /-- A single numerical value. -/
  | scalar

  /-- A vector whose coordinates have ordered identifiers. -/
  | vector (axis : List String)


/-! ## 2. Expression language -/

/--
A mathematical expression indexed by its result shape.

Each constructor describes an allowed mathematical operation,
the shapes of its operands and the shape of its result.
-/
inductive Expr : Shape → Type where

  /-- Reference a named vector supplied by the caller. -/
  | input (role : String) (axis : List String) :
      Expr (.vector axis)
  /--
  Compute the componentwise arithmetic mean of a collection.

  The collection name identifies the group of supplied vectors.
  The axis specifies the required coordinate ordering.
  The positions specify exactly which source occurrences belong
  to this collection.

  The resulting expression is itself a vector.
  -/
  | mean
      (collectionName : String)
      (axis : List String)
      (expectedPositions : List Nat) :
      Expr (.vector axis)

  /-- Subtract two vectors sharing the same ordered coordinates. -/
  | vsub {axis : List String}
      (left right : Expr (.vector axis)) : Expr (.vector axis)

  /-- Compute the dot product of two aligned vectors. -/
  | dot {axis : List String}
      (left right : Expr (.vector axis)) : Expr .scalar

  /-- Add two scalar expressions. -/
  | add
      (left right : Expr .scalar) : Expr .scalar

  /-- Subtract the second scalar from the first. -/
  | sub
      (left right : Expr .scalar) : Expr .scalar

  /-- Multiply a scalar expression by an exact rational constant. -/
  | scale (factor : Rat) (operand : Expr .scalar) : Expr .scalar


/-! ## 3. Metric definitions -/

/--
Squared Euclidean distance between two aligned vectors.

    (a - b)ᵀ(a - b)

Both vector differences refer to the same subexpression.
-/
def squaredDistance {axis : List String}
    (a b : Expr (.vector axis)) : Expr .scalar :=

  let diff := Expr.vsub a b

  Expr.dot diff diff


/--
Restart separation expressed as four individual dot products.

    (aᵀc + bᵀd - aᵀd - bᵀc) / 2

This is the original, expanded mathematical expression.
The optimization proof preserves this expanded expression.
-/
def restartSeparation {axis : List String}
    (a b c d : Expr (.vector axis)) : Expr .scalar :=

  -- Compute the two corresponding-pair expressions.
  let ac := Expr.dot a c
  let bd := Expr.dot b d

  -- Compute the two cross-pair expressions.
  let ad := Expr.dot a d
  let bc := Expr.dot b c

  -- Sum each group independently.
  let corresponding := Expr.add ac bd
  let crossed := Expr.add ad bc

  -- Return half the difference between the two sums.
  Expr.scale (1 / 2) (Expr.sub corresponding crossed)


/-! ## 4. Compile-time validation -/

section

-- Two expressions with identical ordered coordinates.
private def x := Expr.input "x" ["gene1", "gene2"]
private def y := Expr.input "y" ["gene1", "gene2"]

-- Same length and identifiers, but reversed coordinate order.
private def z := Expr.input "z" ["gene2", "gene1"]

-- Valid expressions must produce scalar results.
example : Expr .scalar := Expr.dot x y
example : Expr .scalar := squaredDistance x y
example : Expr .scalar := restartSeparation x y x y

-- A scalar cannot serve as the first operand of a dot product.
-- Suppress the expected diagnostic while retaining the check.
#guard_msgs (drop info) in
#check_failure Expr.dot (Expr.dot x y) y

-- Equal vector lengths alone cannot establish alignment.
#guard_msgs (drop info) in
#check_failure Expr.dot x z

end

end Portable
