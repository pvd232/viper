import Portable.Coordinates
import Portable.RationalDecoder

open Lean (Json fromJson? toJson)
open Portable.Rational

/-- Parse the axis before any cells. Each cell uses the v2 scalar decoder. -/
private def probe (fixture : Json) : Except String Json := do
  let names ← fromJson? (← fixture.getObjVal? "names")
  let some axis := Axis.fromNames names | return .str "duplicate coordinate"
  let cells ← (← fixture.getObjVal? "cells").getArr?
  let terms ← cells.toList.mapM fun raw => readScalar raw
  let some row := tabulate axis (terms.map (evaluate fun _ => none)) | return .null
  let queries : List String ← fromJson? (← fixture.getObjVal? "queries")
  return toJson (queries.map fun name =>
    (coordinate row name).map fun x => (x.num, x.den))

/-- A rejected row returns null. A missing name returns null at its query. -/
def main : IO Unit := do
  let start ← IO.monoNanosNow
  IO.eprintln "ENTER"
  let input ← (← IO.getStdin).readToEnd
  let got ← IO.monoNanosNow
  let fixtures ← IO.ofExcept (Json.parse input >>= Json.getArr?)
  let result := (Json.arr (← IO.ofExcept (fixtures.mapM probe))).compress
  IO.println result
  let done ← IO.monoNanosNow
  IO.eprintln s!"WORK {got-start} {done-got}"
