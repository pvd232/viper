import Portable.Certification.Expansions

open Lean (Json toJson)
open Portable.Rational
open Portable.Certification.Rational (expanded)

/-- Expose the exact answer before rounding. These fixtures grant no external inputs. -/
private def result : Except String (Option Rat) → Json
  | .error _ => .str "rejected"
  | .ok none => .str "undefined"
  | .ok (some q) => .arr #[toJson q.num, toJson q.den]

/-- Compare the two interpretations on the same original document. -/
def main : IO Unit := do
  let input ← (← IO.getStdin).readToEnd
  let docs ← IO.ofExcept (Json.parse input >>= Json.getArr?)
  let axis : Axis := ⟨[], by simp⟩
  let replies := docs.map fun doc =>
    Json.arr #[result (Tree.run doc axis []), result (Tree.runWith expanded doc axis [])]
  IO.println (Json.arr replies).compress
