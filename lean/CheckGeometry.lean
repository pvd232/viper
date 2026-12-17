import Portable.GeometryDecoder

/-! Read literal-only v2 formulas and distinguish malformed and undefined terms. -/

open Lean (Json toJson)
open Portable.Rational

/-- A valid tree can still contain a division by zero or an unresolved input. -/
private def probe (doc : Json) : Json :=
  match readGeometry doc with
  | .error _ => .str "invalid"
  | .ok term =>
    match term.run (fun _ => none) with
    | none => .str "undefined"
    | some q => toJson (q.num, q.den)

/-- Keep the position of each failure so a crash cannot count as a rejection. -/
def main : IO Unit := do
  let raw ← (← IO.getStdin).readToEnd
  let docs ← IO.ofExcept (Json.parse raw >>= Json.getArr?)
  IO.println (Json.arr (docs.map probe)).compress
