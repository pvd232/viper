import Portable.RationalDecoder
import Portable.Geometry
import Portable.Coordinates

/-! Decode exact vector formulas under a single v2 envelope and depth budget. -/

namespace Portable.Rational

open Lean (Json fromJson?)

/-- Keep the original scalar expressions until the caller supplies its inputs. -/
structure Tabulation where
  axis : Axis
  cells : Vector Scalar axis.names.length

/-- Each cell consumes the remaining depth. A nested version envelope is invalid. -/
def readTabulation (node : Json) (depth : Nat) : Except String Tabulation := do
  let remaining + 1 := depth | throw "missing tabulation depth"
  if (← node.getObj?).size != 3 || (← node.getObjVal? "op") != .str "tabulate" then
    throw "expected tabulation"
  let names : List String ← fromJson? (← node.getObjVal? "axis")
  let some axis := Axis.fromNames names | throw "duplicate coordinate"
  let raw ← (← node.getObjVal? "cells").getArr?
  let cells ← raw.toList.mapM fun cell =>
    readNode remaining cell
  if h : cells.length = axis.names.length then
    return ⟨axis, ⟨cells.toArray, by simpa using h⟩⟩
  throw "wrong tabulation width"

/-- A failure in any cell invalidates the entire row, even opposite a zero. -/
def Tabulation.bind (term : Tabulation) (inputs : Inputs) : Option (Row term.axis) :=
  tabulate term.axis (term.cells.toList.map (evaluate inputs))

/-- Distinguish the two operations even when their numerical results coincide. -/
inductive GeometryOp where
  | dot
  | squaredDistance

/-- The right vector must have exactly the same ordered names as the left. -/
structure GeometryFormula where
  op : GeometryOp
  left : Tabulation
  right : Tabulation
  aligned : left.axis.names = right.axis.names

/-- Share the version and field checks across v2 geometry and series documents. -/
def readV2Root (doc : Json) : Except String Json := do
  let .num version ← doc.getObjVal? "version" | throw "expected version number"
  if (← doc.getObj?).size != 2 || version.exponent != 0 || version.mantissa != 2 then
    throw "expected expression version 2"
  doc.getObjVal? "expression"

/-- One version tag covers the operator, both vectors and all scalar subtrees. -/
def readGeometry (doc : Json) (depth : Nat := 64) : Except String GeometryFormula := do
  let remaining + 1 := depth | throw "missing geometry depth"
  let node ← readV2Root doc
  if (← node.getObj?).size != 3 then throw "wrong geometry fields"
  let op ← match ← (← node.getObjVal? "op").getStr? with
    | "dot" => pure GeometryOp.dot
    | "squaredDistance" => pure GeometryOp.squaredDistance
    | _ => throw "unknown geometry operation"
  let left ← readTabulation (← node.getObjVal? "left") remaining
  let right ← readTabulation (← node.getObjVal? "right") remaining
  if h : left.axis.names = right.axis.names then
    return ⟨op, left, right, h⟩
  throw "different coordinate order"

/-- Transport the right row across the proven equality without reordering it. -/
def GeometryFormula.run (term : GeometryFormula) (inputs : Inputs) : Option Rat := do
  let u ← term.left.bind inputs
  let v ← term.right.bind inputs
  let width := congrArg List.length term.aligned.symm
  let aligned : Row term.left.axis := ⟨v.values.cast width⟩
  return match term.op with
    | .dot => dot u aligned
    | .squaredDistance => squaredDistance u aligned

end Portable.Rational
