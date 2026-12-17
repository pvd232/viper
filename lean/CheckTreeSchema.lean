import Portable.ExpressionTree

open Lean (Json toJson)
open Portable.Rational.Tree (readLayer)

/-- Round-trip one layer with the production reader. Children stay opaque here. -/
private def probe (node : Json) : Except String Json := do
  let layer ← readLayer node
  let tag ← node.getObjVal? "op"
  let payload ← (toJson layer).getObjVal? (← tag.getStr?)
  return .obj ((← payload.getObj?).insert "op" tag)

/-- Keep one response per sample, including rejected records. -/
def main : IO Unit := do
  let input ← (← IO.getStdin).readToEnd
  let nodes ← IO.ofExcept (Json.parse input >>= Json.getArr?)
  IO.println (Json.arr (nodes.map fun node => (probe node).toOption.getD .null)).compress
