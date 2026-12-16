import Portable.Expression
import Portable.Collection
import Portable.Cosine


/-!
# Exact evaluation of portable mathematical expressions

Decode finite binary32 inputs into exact rational values.
Validate every supplied input and resolve every required role
before performing metric arithmetic.

All intermediate calculations preserve exact mathematical values.
-/

namespace Portable.Exact

/-! ## 1. Mathematical values -/

/--
A vector containing exactly n rational coordinates.

The explicit root namespace distinguishes Lean's standard
Vector type from the existing Portable.Vector cosine structure.
-/
abbrev Coords (n : Nat) := _root_.Vector Rat n

/--
Associate each expression shape with its computational value type.

A scalar evaluates to one rational number.
A vector evaluates to exactly one rational per axis coordinate.
-/
abbrev Value : Shape → Type
  | .scalar => Rat
  | .vector axis => Coords axis.length


/-! ## 2. Input representation -/

/--
Identify either an individual vector or a particular occurrence
within a named collection.

Two members of the same collection have distinct identities
when their source positions differ.
-/
inductive InputRole where

  /-- An independently supplied vector. -/
  | single (name : String)

  /-- One occurrence within a named collection. -/
  | member (collectionName : String) (position : Nat)

  deriving DecidableEq


/--
Extract the name associated with either kind of input.

This supports the existing validation requirement that
every input must have a nonempty name.
-/
def InputRole.name (role : InputRole) : String :=

  match role with

  | InputRole.single individualName =>
      individualName

  | InputRole.member collectionName _ =>
      collectionName

/-- A supplied vector before numerical validation. -/
structure Binding where

  /-- Individual input identity or collection membership. -/
  role : InputRole

  /-- Ordered coordinate identifiers. -/
  axis : List String

  /-- Original IEEE binary32 bit patterns. -/
  words : Array Nat


/-- A validated vector with exact rational coordinates. -/
structure Decoded where

  /-- Preserve the original supplied identity. -/
  role : InputRole

  /-- Preserve the original ordered coordinate identifiers. -/
  axis : List String

  /-- Require exactly one rational value per coordinate. -/
  values : Coords axis.length

/-! ## 3. Exact binary32 decoding -/

/--
Decode one finite IEEE binary32 word.

Every finite binary32 value is an integer multiple of 2⁻¹⁴⁹.
The existing units32 function supplies that signed integer.

Reject oversized words, infinities and NaNs.
-/
def decodeWord (w : Nat) : Option Rat := do
  guard (w < 2^32)
  guard ((w / 2^23) % 256 ≠ 255)

  return Rat.divInt (Portable.units32 w) (2^149)

/--
Validate and decode an entire input vector.

The proof h establishes that the coordinate count agrees
with the declared axis length.
-/
def decodeBinding (b : Binding) : Option Decoded := do
  guard (b.role.name ≠ "")

  -- Decode every coordinate. Any failure rejects the vector.
  let xs ← b.words.mapM decodeWord

  -- Construct a length-indexed vector using the equality proof.
  if h : xs.size = b.axis.length then
    return ⟨b.role, b.axis, ⟨xs, h⟩⟩
  else
    none


/-! ## 4. Exact vector arithmetic -/

/-- Subtract corresponding coordinates across the entire axis. -/
def vectorSub {n : Nat} (x y : Coords n) : Coords n :=
  _root_.Vector.zipWith (· - ·) x y

/-- Multiply corresponding coordinates and sum their products. -/
def dotProduct {n : Nat} (x y : Coords n) : Rat :=
  let products := _root_.Vector.zipWith (· * ·) x y
  products.foldl (· + ·) 0

/-! ## Collection input resolution -/

/--
Select the members belonging to a requested collection.

Preserve their original order and source positions.
Reject any selected member whose coordinate axis differs
from the requested axis.

Inputs belonging to other collections remain available
for their own expressions.
-/
def resolveMembers
    (collectionName : String)
    (expectedAxis : List String)
    (rows : List Decoded) :
    Option (List (Collection.Member expectedAxis)) :=

  match rows with

  -- An exhausted input list contains no additional members.
  | [] =>
      some []

  -- Separate the first supplied row from the remaining rows.
  | currentRow :: remainingRows => do

      -- Resolve the remaining collection recursively.
      let remainingMembers ←
        resolveMembers collectionName expectedAxis remainingRows

      -- Determine how the current row participates.
      match currentRow.role with

      -- Individual vectors belong to separate expressions.
      | InputRole.single _ =>
          return remainingMembers

      -- A collection member carries its own source position.
      | InputRole.member suppliedName suppliedPosition =>

          if suppliedName = collectionName then

            -- Preserve the actual axis until alignment succeeds.
            let suppliedMember : Collection.Member currentRow.axis :=
              {
                position := suppliedPosition
                values := currentRow.values
              }

            -- Verify the exact ordering of coordinate identifiers.
            let alignedMember ←
              Collection.align expectedAxis suppliedMember

            -- Restore the original source ordering.
            return List.cons alignedMember remainingMembers

          else

            -- This row belongs to another collection.
            return remainingMembers

/--
Validate collection membership before performing arithmetic.

A successful result contains a deferred calculation.
The calculation becomes available only after Lean has
established that the requested mean exists.
-/
def prepareMean
    {axis : List String}
    (expectedPositions : List Nat)
    (members : List (Collection.Member axis)) :
    Option (Unit → Coords axis.length) :=

  -- Establish all three membership requirements.
  if validMembership :
      expectedPositions ≠ [] ∧
      expectedPositions.Nodup ∧
      members.map Collection.Member.position = expectedPositions
  then

    -- Apply the theorem we proved in Collection.lean.
    -- Its reverse implication establishes that valid membership
    -- guarantees the existence of a mean.
    have meanExists :
        (Collection.mean expectedPositions members).isSome = true :=

      (Collection.mean_accepts_iff expectedPositions members).mpr
        validMembership

    -- Define the calculation without executing it.
    let computeMean : Unit → Coords axis.length :=

      fun _ =>
        Option.get
          (Collection.mean expectedPositions members)
          meanExists

    -- Return the validated, deferred calculation.
    some computeMean

  else

    -- Invalid collections cannot produce an execution plan.
    none

/-! ## 5. Expression evaluation -/

/--
Resolve an expression against its decoded inputs.

Each successful branch returns a deferred calculation.
This lets us verify every input binding before executing
any of the metric's arithmetic.
-/
def bindExpr (rows : List Decoded) :
    {s : Shape} → Expr s → Option (Unit → Value s)

  -- Locate the requested role and verify its ordered axis.
  | _, .input role axis => do
      let row ← rows.find?
        (fun candidate => candidate.role == InputRole.single role)

      if h : row.axis = axis then
        let v := row.values.cast (congrArg List.length h)
        return fun _ => v
      else
        none

  -- Resolve and validate a collection before preparing its mean.
  | _, Expr.mean collectionName axis expectedPositions => do

      -- Retrieve every supplied member of this collection.
      let members ←
        resolveMembers collectionName axis rows

      -- Check membership and defer the numerical calculation.
      prepareMean expectedPositions members

  -- Resolve both operands before scheduling subtraction.
  | _, .vsub a b => do
      let x ← bindExpr rows a
      let y ← bindExpr rows b
      return fun _ => vectorSub (x ()) (y ())

  -- Resolve both operands before scheduling a dot product.
  | _, .dot a b => do
      let x ← bindExpr rows a
      let y ← bindExpr rows b
      return fun _ => dotProduct (x ()) (y ())

  -- Exact scalar addition.
  | _, .add a b => do
      let x ← bindExpr rows a
      let y ← bindExpr rows b
      return fun _ => x () + y ()

  -- Exact scalar subtraction.
  | _, .sub a b => do
      let x ← bindExpr rows a
      let y ← bindExpr rows b
      return fun _ => x () - y ()

  -- Exact multiplication by a rational constant.
  | _, .scale factor a => do
      let x ← bindExpr rows a
      return fun _ => factor * x ()

/--
Evaluate a typed expression against its supplied inputs.

Reject duplicate roles, malformed vectors, missing roles
and incompatible axes before executing the calculation.
-/
def evaluate {s : Shape}
    (expr : Expr s)
    (inputs : List Binding) : Option (Value s) := do

  -- Each role must identify a unique supplied vector.
  guard (inputs.map Binding.role).Nodup

  -- Validate every supplied input.
  let rows ← inputs.mapM decodeBinding

  -- Resolve every expression dependency.
  let compute ← bindExpr rows expr

  -- Execute the complete mathematical expression.
  return compute ()


/-! ## 6. Numerical regression checks -/

section

-- Two coordinate identifiers shared by our example vectors.
private def genes := ["gene1", "gene2"]

-- IEEE binary32 representations of (1, 0) and (0, 1).
private def e1 : Array Nat := #[0x3f800000, 0]
private def e2 : Array Nat := #[0, 0x3f800000]

-- Construct the symbolic restart separation expression.
private def separation : Expr .scalar :=
  restartSeparation
    (.input "a" genes)
    (.input "b" genes)
    (.input "c" genes)
    (.input "d" genes)

-- Construct the symbolic squared-distance expression.
private def distance : Expr .scalar :=
  squaredDistance
    (.input "a" genes)
    (.input "b" genes)

/-- Supply the two fixed individual vectors. -/
private def baseInputs : List Binding :=
  [
    Binding.mk (InputRole.single "a") genes e1,
    Binding.mk (InputRole.single "b") genes e2
  ]


/-- Supply the two additional comparison vectors. -/
private def inputs
    (c : Array Nat)
    (d : Array Nat) : List Binding :=

  baseInputs ++
    [
      Binding.mk (InputRole.single "c") genes c,
      Binding.mk (InputRole.single "d") genes d
    ]


-- Binary32 decoding.
#guard decodeWord 0x3f800000 == some 1
#guard decodeWord 0xbf800000 == some (-1)
#guard decodeWord 0x80000000 == some 0

-- Reject infinity, NaN and oversized words.
#guard (decodeWord 0x7f800000).isNone
#guard (decodeWord 0x7fc00000).isNone
#guard (decodeWord (2^32)).isNone


-- Corresponding vectors match perfectly.
#guard evaluate separation (inputs e1 e2) == some 1

-- Swapping the two vectors reverses the sign.
#guard evaluate separation (inputs e2 e1) == some (-1)

-- Identical comparison vectors cancel.
#guard evaluate separation (inputs e1 e1) == some 0

-- Squared distance between orthogonal unit vectors is two.
#guard evaluate distance baseInputs == some 2

-- Rational scaling preserves the exact fraction.
#guard evaluate (.scale (1 / 3) distance) baseInputs ==
  some (2 / 3 : Rat)

-- A large intermediate value must preserve small differences.
private def large : Expr .scalar :=
  .scale (2 ^ (60 : Nat)) distance

#guard evaluate (.sub (.add large distance) large) baseInputs ==
  some 2


-- Missing roles c and d must reject the request.
#guard (evaluate separation baseInputs).isNone

-- Duplicate role bindings must reject the request.
#guard (evaluate distance (baseInputs ++ baseInputs)).isNone

-- Incorrect coordinate counts must reject the request.
#guard (evaluate separation (inputs #[0] e2)).isNone

-- Reject an individual vector with reversed coordinates.
#guard (evaluate distance
  [
    Binding.mk (InputRole.single "a") genes.reverse e1,
    Binding.mk (InputRole.single "b") genes e2
  ]).isNone

-- Deliberately reverse the outer scalar subtraction.
-- The signed example must distinguish this incorrect formula.
private def reversedSeparation : Expr .scalar :=
  match separation with
  | .scale k (.sub x y) => .scale k (.sub y x)
  | e => e

-- The original formula returns +1 for these same inputs.
#guard evaluate reversedSeparation (inputs e1 e2) == some (-1)

/-! ### Collection expression regression checks -/

/--
Three source occurrences, including two numerically identical
vectors with distinct source positions.
-/
private def firstMean : Expr (.vector genes) :=
  Expr.mean "A" genes [4, 9, 12]


/-- A second collection containing a single occurrence. -/
private def secondMean : Expr (.vector genes) :=
  Expr.mean "B" genes [4]


/-- Interleave collections to exercise independent resolution. -/
private def collectionInputs : List Binding :=
  [
    Binding.mk (InputRole.member "A" 4) genes e1,
    Binding.mk (InputRole.member "B" 4) genes e2,
    Binding.mk (InputRole.member "A" 9) genes e1,
    Binding.mk (InputRole.member "A" 12) genes e2
  ]


-- Verify that repeated numerical values contribute independently.
#guard evaluate firstMean collectionInputs ==
  some #v[(2 / 3 : Rat), (1 / 3 : Rat)]


-- Verify that a singleton preserves its original value.
#guard evaluate secondMean collectionInputs ==
  some #v[(0 : Rat), (1 : Rat)]


-- Compose collection means with an existing metric.
private def collectionDistance : Expr .scalar :=
  squaredDistance firstMean secondMean


-- Verify the exact squared distance between unequal collections.
#guard evaluate collectionDistance collectionInputs ==
  some (8 / 9 : Rat)


-- Removing the final occurrence invalidates collection A.
#guard (evaluate firstMean collectionInputs.dropLast).isNone


-- An unexpected source position must invalidate the expression.
private def substitutedInputs : List Binding :=
  collectionInputs.dropLast ++
    [
      Binding.mk (InputRole.member "A" 99) genes e2
    ]

#guard (evaluate firstMean substitutedInputs).isNone

end

end Portable.Exact
