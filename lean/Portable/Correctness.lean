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
      if row.role = InputRole.single role then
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
      by_cases hr : row.role = InputRole.single role

      · rw [ite_eq_left hr, beq_iff_eq.mpr hr]

        -- A matching role must also have a matching axis.
        by_cases ha : row.axis = axis <;>
          simp [runPlan, ha]

      · rw [ite_eq_right hr, beq_eq_false_iff_ne.mpr hr]

        -- Apply the result already established for the tail.
        exact ih

/-! ## Collection membership specification -/

/--
Select a source occurrence belonging to a requested collection.

Return its original position and complete decoded row.
Ignore individual inputs and members of other collections.
-/
def selectMember
    (collectionName : String)
    (row : Decoded) :
    Option (Nat × Decoded) :=

  match row.role with

  | InputRole.single _ =>
      none

  | InputRole.member suppliedName suppliedPosition =>

      if suppliedName = collectionName then
        some (suppliedPosition, row)
      else
        none


/--
Convert a selected source occurrence into an aligned member.

The accumulated result remains unavailable if any selected
occurrence has an incompatible coordinate axis.
-/
private def prependMember
    (expectedAxis : List String)
    (occurrence : Nat × Decoded)
    (remaining : Option (List (Collection.Member expectedAxis))) :
    Option (List (Collection.Member expectedAxis)) := do

  let position : Nat := occurrence.fst
  let row : Decoded := occurrence.snd

  -- Require successful alignment of the remaining members.
  let remainingMembers ← remaining

  -- Preserve the actual axis and original source position.
  let suppliedMember : Collection.Member row.axis :=
    {
      position := position
      values := row.values
    }

  -- Require agreement with the requested axis.
  let alignedMember ←
    Collection.align expectedAxis suppliedMember

  return List.cons alignedMember remainingMembers


/--
Mathematical specification of collection resolution.

First select the relevant occurrences in source order.
Then require every selected occurrence to be aligned.
-/
def membersSpec
    (collectionName : String)
    (expectedAxis : List String)
    (rows : List Decoded) :
    Option (List (Collection.Member expectedAxis)) :=

  let selected : List (Nat × Decoded) :=
    rows.filterMap (selectMember collectionName)

  selected.foldr
    (prependMember expectedAxis)
    (some [])


/--
The executable recursive resolver agrees with the specification
that independently selects and aligns collection members.
-/
theorem resolveMembers_correct
    (collectionName : String)
    (expectedAxis : List String)
    (rows : List Decoded) :

    resolveMembers collectionName expectedAxis rows =
      membersSpec collectionName expectedAxis rows := by

  induction rows with

  -- Both implementations return an empty collection.
  | nil =>
      rfl

  -- Establish correctness for one additional supplied row.
  | cons currentRow remainingRows remainingCorrect =>

      -- Expand one recursive step of the executable resolver.
      rw [resolveMembers]

      -- Replace the recursive calculation with its specification.
      rw [remainingCorrect]

      -- Expand the mathematical selection procedure.
      unfold membersSpec

      rw [List.filterMap_cons]

      -- Consider each possible kind of input.
      cases roleIdentity : currentRow.role with

      -- Individual vectors are ignored by both implementations.
      | single individualName =>
          simp [selectMember, roleIdentity]

      -- Collection members require an additional name comparison.
      | member suppliedName suppliedPosition =>

          by_cases sameCollection :
              suppliedName = collectionName

          -- Both implementations preserve and align this member.
          · simp [
              selectMember,
              roleIdentity,
              sameCollection,
              prependMember
            ]

          -- Both implementations ignore this unrelated member.
          · simp [
              selectMember,
              roleIdentity,
              sameCollection
            ]

/-! ## Mathematical specification of collection means -/

/--
Compute the mathematical mean independently at each coordinate.

For coordinate j, collect every member's j-th value,
sum those values and divide by the collection size.
-/
private def coordinateMean
    {axis : List String}
    (members : List (Collection.Member axis)) :
    Coords axis.length :=

  _root_.Vector.ofFn fun coordinate : Fin axis.length =>

    -- Extract one coordinate across the entire collection.
    let coordinateValues : List Rat :=
      members.map
        (fun member => member.values[coordinate.val])

    -- Sum the coordinate values using exact rational addition.
    let coordinateTotal : Rat :=
      coordinateValues.foldr
        (fun value subtotal => value + subtotal)
        0

    -- Convert the collection size into an exact rational.
    let memberCount : Rat := members.length

    coordinateTotal / memberCount


/--
The mathematical meaning of a collection mean.

The result exists precisely when the requested collection
is nonempty and all expected occurrences are present in order.
-/
def meanSpec
    {axis : List String}
    (expectedPositions : List Nat)
    (members : List (Collection.Member axis)) :
    Option (Coords axis.length) :=

  if expectedPositions ≠ [] ∧
      expectedPositions.Nodup ∧
      members.map Collection.Member.position = expectedPositions
  then
    some (coordinateMean members)
  else
    none

/--
Executing a prepared mean agrees with the mathematical
coordinatewise definition for every supplied collection.

This includes successful calculations and rejected collections.
-/
theorem prepareMean_correct
    {axis : List String}
    (expectedPositions : List Nat)
    (members : List (Collection.Member axis)) :

    runPlan (prepareMean expectedPositions members) =
      meanSpec expectedPositions members := by

  -- Expose the executable membership checks.
  unfold prepareMean

  -- Generate separate proof obligations for valid and
  -- invalid collection membership.
  split

  -- Case 1. The collection satisfies every requirement.
  · rename_i validMembership

    unfold meanSpec

    -- The mathematical specification accepts this collection.
    rw [ite_eq_left validMembership]

    -- Recover the proof that the executable mean exists.
    have meanExists :
        (Collection.mean expectedPositions members).isSome = true :=

      (Collection.mean_accepts_iff expectedPositions members).mpr
        validMembership

    -- Give the successfully computed vector a descriptive name.
    let computedMean : Coords axis.length :=
      Option.get
        (Collection.mean expectedPositions members)
        meanExists

    -- Establish the relationship between the optional result
    -- and the extracted vector.
    have computationSucceeded :
        Collection.mean expectedPositions members =
          some computedMean :=

      Option.eq_some_of_isSome meanExists

    -- Express the remaining goal as equality of two vectors.
    change some computedMean = some (coordinateMean members)

    -- Equality of the underlying vectors establishes equality
    -- of the two successful optional results.
    apply congrArg some

    -- Two vectors are equal if every coordinate is equal.
    apply _root_.Vector.ext

    intro coordinate
    intro coordinateInBounds

    -- Expose the independent mathematical calculation.
    unfold coordinateMean

    rw [_root_.Vector.getElem_ofFn]

    -- Apply our previously established arithmetic theorem.
    have coordinateCorrect :=
      Collection.mean_correct
        expectedPositions
        members
        computedMean
        computationSucceeded
        coordinate
        coordinateInBounds

    -- Express mathematical summation using a right fold.
    rw [List.sum_eq_foldr] at coordinateCorrect

    -- The existing theorem now matches our proof obligation.
    exact coordinateCorrect

  -- Case 2. The collection violates a membership requirement.
  · rename_i invalidMembership

    unfold meanSpec

    -- Both the executable calculation and specification reject.
    change (none : Option (Coords axis.length)) = _

    rw [ite_eq_right invalidMembership]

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
  -- A collection mean derives its meaning from the selected
  -- source occurrences and their coordinatewise mean.
  | _, Expr.mean collectionName axis expectedPositions => do

      let members ←
        membersSpec collectionName axis rows

      meanSpec expectedPositions members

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

  -- Collection means are resolved from supplied source rows.
  | mean collectionName axis expectedPositions =>

      -- Expand the executable implementation.
      rw [bindExpr]

      -- Expand the mathematical specification.
      rw [denote]

      -- Substitute the independently verified member resolution.
      rw [resolveMembers_correct]

      -- Consider successful and unsuccessful member resolution.
      cases membersSpec collectionName axis rows with

      -- Both implementations reject an unavailable collection.
      | none =>
          rfl

      -- Both implementations agree on the resulting mean.
      | some resolvedMembers =>
          exact prepareMean_correct
            expectedPositions
            resolvedMembers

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
