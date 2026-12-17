import Portable.Rational

namespace Portable.Rational

/-- Validate every member before a reduction can discard information.
In particular, count must see a failed division even though it ignores values. -/
def reduceChecked {α β : Type} (finish : List α → β)
    (members : List (Option α)) : Option β :=
  (members.mapM id).map finish

/-- Count observations once each, regardless of the number of coordinates. -/
def count {α : Type} (members : List (Option α)) : Option Rat :=
  reduceChecked (fun values => (values.length : Rat)) members

/-- These two operations preserve the element type. Count always returns a scalar. -/
inductive Reduction where
  | sum
  | product

/-- Keep the exact rational throughout. Empty sums give zero and products give one. -/
def Reduction.apply (op : Reduction) (values : List Rat) : Rat :=
  match op with
  | .sum => values.sum
  | .product => values.prod

/-- The declared axis survives even when the sequence contains no rows. -/
structure Axis where
  names : List String
  distinct : names.Nodup

/-- Reject ambiguous coordinate names even when no rows will be supplied. -/
def Axis.fromNames (names : List String) : Option Axis :=
  if unique : names.Nodup then some ⟨names, unique⟩ else none

/-- Equal widths do not make two differently labelled rows interchangeable. -/
structure Row (axis : Axis) where
  values : Vector Rat axis.names.length

/-- Check order and width before assigning the declared axis to a row. -/
def bindRow (axis : Axis) (names : List String) (cells : List (Option Rat)) :
    Option (Row axis) := do
  guard (names = axis.names)
  let values ← cells.mapM id
  if width : values.length = axis.names.length then
    return ⟨⟨values.toArray, by simpa using width⟩⟩
  else
    none

/-- Derive the output width from the declared axis, without reading a first row. -/
def columns (axis : Axis) (op : Reduction) (rows : List (Row axis)) : Row axis :=
  ⟨Vector.ofFn fun i => op.apply (rows.map fun row => row.values[i])⟩

end Portable.Rational
