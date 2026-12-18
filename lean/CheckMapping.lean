import Portable.Mapping
import Portable.RationalDecoder

open Lean (Json fromJson? toJson)
open Portable.Rational

/-- Each source member must succeed even when the body ignores its input. -/
private def series (inputs : Inputs) (raw : Json) : Option (Series Rat) := do
  let names : Option (List String) ← (fromJson? (raw.getObjValD "names")).toOption
  let axis ← names.mapM Axis.fromNames
  let items ← (raw.getObjValD "items").getArr?.toOption
  let values ← items.toList.mapM fun item => do
    evaluate inputs (← (readScalar item).toOption)
  return ⟨axis, values⟩

/-- The fixture supplies test words separately. The local k is a strict argument.
Only zipWith introduces y. An absent right series selects unary map. -/
private def probe (raw : Json) : Option Json := do
  let words ← (raw.getObjValD "inputs").getObj?.toOption
  let inputs : Inputs := fun n => (words.get? n).bind fun w => w.getNat?.toOption
  let term ← (readScalar (raw.getObjValD "body")).toOption
  let arg := evaluate inputs (← (readScalar (raw.getObjValD "arg")).toOption)
  let xs ← series inputs (raw.getObjValD "left")
  let out ← match raw.getObjValD "right" with
    | .null =>
        let env := arg.map fun k (n : String) => match n with
          | "x" => some (id : Rat → Rat)
          | "k" => some fun _ => k
          | _ => none
        mapChecked (scalarBody env inputs term) xs
    | right => do
        let ys ← series inputs right
        let env := arg.map fun k (n : String) => match n with
          | "x" => some (Prod.fst : Rat × Rat → Rat)
          | "y" => some Prod.snd
          | "k" => some fun _ => k
          | _ => none
        zipWithChecked (scalarBody env inputs term) xs ys
  -- Count consumes the checked result, so any earlier failure propagates.
  let size ← count (out.values.map some)
  return Json.mkObj [
    ("names", toJson (out.axis.map Axis.names)),
    ("items", toJson (out.values.map fun q => (q.num, q.den))),
    ("count", toJson (size.num, size.den))]

/-- Return a verdict for each case. A process failure fails the entire test. -/
def main : IO Unit := do
  let input ← (← IO.getStdin).readToEnd
  let fixtures ← IO.ofExcept (Json.parse input >>= Json.getArr?)
  IO.println (Json.arr (fixtures.map fun raw => (probe raw).getD .null)).compress
