/-!
# Exact collection means

Compute componentwise rational means over aligned vectors.

Preserve source occurrence identities independently of numerical
values and reject collections with invalid membership.
-/

namespace Portable.Collection

/-! ## 1. Collection representation -/

/--
One occurrence within a collection.

The axis determines the number and order of coordinates.
The position identifies the occurrence within its source.
-/
structure Member (axis : List String) where

  /-- Original position in the source collection. -/
  position : Nat

  /-- Exact rational coordinates. -/
  values : _root_.Vector Rat axis.length


/--
Admit a member only when its actual coordinate axis agrees
with the expected ordered axis.
-/
def align
    (expected : List String)
    {actual : List String}
    (member : Member actual) :

    Option (Member expected) :=

  -- The equality proof changes the index of Member without moving a
  -- single coordinate. A permutation would require different data.
  if h : actual = expected then
    some (h ▸ member)
  else
    none


/-! ## 2. Exact componentwise arithmetic -/

/--
Add a collection member to the running coordinate totals.
-/
private def accumulate
    {axis : List String}
    (totals : _root_.Vector Rat axis.length)
    (member : Member axis) :

    _root_.Vector Rat axis.length :=

  _root_.Vector.zipWith (· + ·) totals member.values


/--
Check the source positions once, before scheduling arithmetic.

The outer Option describes admission. The inner function takes the
single value of type Unit, written (), to start the calculation.
Two identical vectors at distinct positions count as two observations.
-/
def prepare
    {axis : List String}
    (expected : List Nat)
    (rows : List (Member axis)) :
    Option (Unit → _root_.Vector Rat axis.length) :=

  if expected ≠ [] ∧
      expected.Nodup ∧
      rows.map Member.position = expected then
    some (fun _ =>
      let zero := _root_.Vector.replicate axis.length (0 : Rat)
      let totals := rows.foldl accumulate zero
      totals.map (fun x => x / (rows.length : Rat)))
  else
    none

/-- Standalone callers execute the same calculation immediately. -/
def mean
    {axis : List String}
    (expected : List Nat)
    (rows : List (Member axis)) :
    Option (_root_.Vector Rat axis.length) := do
  let compute ← prepare expected rows
  return compute ()


/-! ## 3. Membership correctness -/

/--
A mean is available exactly when the collection is nonempty,
the expected positions are unique, and the supplied positions
match the expected sequence.
-/
theorem mean_accepts_iff
    {axis : List String}
    (expected : List Nat)
    (rows : List (Member axis)) :

    (mean expected rows).isSome = true ↔
      expected ≠ [] ∧
      expected.Nodup ∧
      rows.map Member.position = expected := by

  unfold mean prepare
  split
  · rename_i valid
    constructor
    · intro _
      exact valid
    · intro _
      rfl
  · rename_i invalid
    constructor
    · intro success
      -- The rejected branch cannot return a value.
      change false = true at success
      cases success
    · intro valid
      exact False.elim (invalid valid)


/-! ## 4. Arithmetic correctness -/

/--
For every coordinate, accumulating a collection produces
the initial coordinate value plus the mathematical sum of
that coordinate across all supplied members.
-/
private theorem accumulate_correct
    {axis : List String}
    (rows : List (Member axis))
    (initial : _root_.Vector Rat axis.length)
    (i : Nat)
    (hi : i < axis.length) :

    (rows.foldl accumulate initial)[i] =
      initial[i] +
      (rows.map (fun row => row.values[i])).sum := by

  -- The running total changes during recursion, so establish
  -- the result for every possible initial accumulator.
  induction rows generalizing initial with

  -- An empty collection leaves the accumulator unchanged.
  | nil =>
      simp only [
        List.foldl_nil,
        List.map_nil,
        List.sum_nil,
        Rat.add_zero
      ]

  -- Add the first member and apply the induction hypothesis
  -- to the remaining collection.
  | cons row rest ih =>
      rw [List.foldl_cons, ih]

      simp only [
        accumulate,
        _root_.Vector.getElem_zipWith,
        List.map_cons,
        List.sum_cons,
        Rat.add_assoc
      ]


/--
Every coordinate of a successfully computed mean equals the
mathematical sum of that coordinate divided by the number
of supplied members.
-/
theorem mean_correct
    {axis : List String}
    (expected : List Nat)
    (rows : List (Member axis))
    (result : _root_.Vector Rat axis.length)
    (h : mean expected rows = some result)
    (i : Nat)
    (hi : i < axis.length) :

    result[i] =
      (rows.map (fun row => row.values[i])).sum /
      (rows.length : Rat) := by

  unfold mean prepare at h

  -- Successful evaluation requires valid membership.
  split at h

  · -- Substitute the actual computed vector for result.
    cases h

    -- Apply the accumulator proof independently at coordinate i.
    simp only [
      _root_.Vector.getElem_map,
      accumulate_correct,
      _root_.Vector.getElem_replicate,
      Rat.zero_add
    ]

  · -- An invalid collection cannot produce a successful result.
    cases h


/-! ## 5. Regression checks -/

section

-- Unit vectors with independently supplied source positions.
private def x (position : Nat) : Member ["x", "y"] :=
  ⟨position, #v[1, 0]⟩

private def y (position : Nat) : Member ["x", "y"] :=
  ⟨position, #v[0, 1]⟩


-- A singleton collection preserves the original vector.
#guard mean [4] [x 4] ==
  some #v[1, 0]

-- Orthogonal unit vectors produce an unnormalized mean.
#guard mean [4, 9] [x 4, y 9] ==
  some #v[(1 / 2 : Rat), (1 / 2 : Rat)]

-- Equal-valued vectors at distinct positions both contribute.
#guard mean [4, 9, 12] [x 4, x 9, y 12] ==
  some #v[(2 / 3 : Rat), (1 / 3 : Rat)]


-- Reject an empty collection.
#guard (mean (axis := ["x", "y"]) [] []).isNone

-- Reject duplicate expected positions.
#guard (mean [4, 4] [x 4, x 4]).isNone

-- Reject a missing occurrence.
#guard (mean [4, 9] [x 4]).isNone

-- Reject a repeated occurrence.
#guard (mean [4, 9] [x 4, x 4]).isNone

-- Reject substitution even when numerical values agree.
#guard (mean [4, 9] [x 4, x 12]).isNone

-- Reject reordered source positions.
#guard (mean [4, 9] [y 9, x 4]).isNone

-- Reject reordered coordinate identifiers.
#guard (align ["y", "x"] (x 4)).isNone

end

end Portable.Collection
