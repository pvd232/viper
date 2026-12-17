import Portable.RationalDecoder
import Portable.Statistics
import Portable.Geometry

/-! Test fixtures reuse the v2 scalar decoder. No external bindings are granted. -/
open Lean (Json fromJson? toJson)
open Portable.Rational

/-- Keep a failed expression in its original position for strict reduction. -/
private def cell (formula : Json) : Option Rat := do
  let term ← (readScalar formula).toOption
  evaluate (fun _ => none) term

/-- Preserve the exact fraction across the Python comparison. -/
private def fraction (value : Rat) : Json :=
  .arr #[toJson value.num, toJson value.den]

/-- Collect separate verdicts so a failing product cannot conceal a bad count. -/
private def answers {α : Type} (members : List (Option α))
    (finish : Reduction → List α → α) (encode : α → Json) : Json :=
  .arr #[
    toJson ((reduceChecked (finish .sum) members).map encode),
    toJson ((reduceChecked (finish .product) members).map encode),
    toJson ((count members).map fraction)
  ]

/-- The fixture declares its axis separately from every row's own labels. -/
private def probe (fixture : Json) : Except String Json := do
  -- Read the exponent separately so a failed base reaches power even at zero.
  if let .ok raw := fixture.getObjVal? "exponent" then
    let k : Int ← fromJson? raw
    return toJson ((power (cell (← fixture.getObjVal? "base")) k).map fraction)
  let statistics := fixture.getObjValD "statistics" == .bool true
  let items ← (← fixture.getObjVal? "items").getArr?
  let axisJson ← fixture.getObjVal? "axis"
  if axisJson == .null then
    let xs := items.toList.map cell
    if statistics then
      return .arr #[toJson ((mean xs).map fraction),
                    toJson ((populationVariance xs).map fraction)]
    return answers xs Reduction.apply fraction

  let names : List String ← fromJson? axisJson
  let some axis := Axis.fromNames names | return .str "duplicate coordinate"
  let rows ← items.toList.mapM fun row => do
    let labels ← fromJson? (← row.getObjVal? "names")
    let cells ← (← row.getObjVal? "cells").getArr?
    return bindRow axis labels (cells.toList.map cell)

  -- Bind both operands to the declared axis before extracting coordinates.
  if fixture.getObjValD "geometry" == .bool true then
    let [u, v] := rows | throw "geometry needs two vectors"
    return .arr #[toJson ((onRows dot u v).map fraction),
                  toJson ((onRows squaredDistance u v).map fraction)]
  let encode := fun (row : Row axis) => toJson (axis.names.zip (row.values.toList.map fraction))
  if statistics then return toJson ((meanRows rows).map encode)
  return answers rows (columns axis) encode

/-- Malformed fixtures fail the process instead of counting as expected rejections. -/
def main : IO Unit := do
  let input ← (← IO.getStdin).readToEnd
  let fixtures ← IO.ofExcept (Json.parse input >>= Json.getArr?)
  let results ← IO.ofExcept (fixtures.mapM probe)
  IO.println (Json.arr results).compress
