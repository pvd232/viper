import Portable.Expression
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

/-- A caller-supplied vector before numerical validation. -/
structure Binding where
  /-- The expression input this vector supplies. -/
  role : String

  /-- Ordered coordinate identifiers. -/
  axis : List String

  /-- Original unsigned IEEE binary32 bit patterns. -/
  words : Array Nat

/-- A decoded vector whose length agrees with its axis. -/
structure Decoded where
  /-- The original input role. -/
  role : String

  /-- The original ordered coordinate identifiers. -/
  axis : List String

  /-- Exact rational coordinates indexed by axis length. -/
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
  guard (b.role ≠ "")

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
      let row ← rows.find? (fun r => r.role == role)

      if h : row.axis = axis then
        let v := row.values.cast (congrArg List.length h)
        return fun _ => v
      else
        none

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

-- Supply fixed values for a and b.
private def baseInputs : List Binding :=
  [⟨"a", genes, e1⟩,
   ⟨"b", genes, e2⟩]

-- Vary c and d independently.
private def inputs (c d : Array Nat) : List Binding :=
  baseInputs ++
    [⟨"c", genes, c⟩,
     ⟨"d", genes, d⟩]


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

-- Reversed coordinates must reject the request.
#guard (evaluate distance
  [⟨"a", genes.reverse, e1⟩,
   ⟨"b", genes, e2⟩]).isNone

-- Deliberately reverse the outer scalar subtraction.
-- The signed example must distinguish this incorrect formula.
private def reversedSeparation : Expr .scalar :=
  match separation with
  | .scale k (.sub x y) => .scale k (.sub y x)
  | e => e

-- The original formula returns +1 for these same inputs.
#guard evaluate reversedSeparation (inputs e1 e2) == some (-1)


end

end Portable.Exact
