import Portable.RationalDecoder

/-! Exercise the scalar reader on test fixtures. The second input is a fixture
environment and has no authority to certify a producer or a saved result. -/

open Lean (Json toJson)
open Portable.Rational

/-- Decode one expression with independently supplied test values. -/
private def probe (fixture : Json) : Except String Json := do
  let formula ← fixture.getObjVal? "formula"
  let term ← readScalar formula
  -- Equal numerical values can hide a changed tree. Compare the formula first.
  if encodeScalar term != formula then return .str "roundtrip mismatch"
  let environment ← (← fixture.getObjVal? "inputs").getObj?
  let inputs : Inputs := fun name =>
    (environment.get? name).bind fun value => value.getNat?.toOption
  let some value := evaluate inputs term | return .str "undefined"
  let some answer := observe value | return .str "overflow"
  return Json.mkObj [
    ("numerator", toJson value.num),
    ("denominator", toJson value.den),
    ("bits", toJson answer.bits),
    ("negative", toJson answer.negative)
  ]

/-- One machine-readable verdict per fixture. A crash cannot pass a negative test. -/
def main : IO Unit := do
  let input ← (← IO.getStdin).readToEnd
  let fixtures ← IO.ofExcept (Json.parse input >>= Json.getArr?)
  let answers := fixtures.map fun item =>
    match probe item with
    | .ok answer => answer
    | .error _ => Json.str "invalid"
  IO.println (Json.arr answers).compress

