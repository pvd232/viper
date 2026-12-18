import Portable.RationalDecoder
import Portable.Selection

open Lean (Json fromJson? toJson)
open Portable.Rational

/-- A null slot models an unavailable position in a sparse source.
A malformed formula is a fixture error, distinct from an unavailable slot. -/
private def slot (raw : Json) : Except String (Option Rat) := do
  if raw == .null then return none
  let term ← readScalar raw
  let some value := evaluate (fun _ => none) term | throw "undefined fixture"
  return some value

/-- Expose the position and both integers of the exact fraction. -/
private def encode (row : Occurrence Rat) : Json :=
  .arr #[toJson row.position, toJson row.value.num, toJson row.value.den]

/-- Return each use separately, including every attempted local read. -/
private def probe (fixture : Json) : Except String Json := do
  let source ← (← (← fixture.getObjVal? "source").getArr?).mapM slot
  let uses ← (← fixture.getObjVal? "uses").getArr?
  let indices ← (← fixture.getObjVal? "indices").getArr?
  let resolve := fun (p : Nat) => source[p]?.join
  return .arr (uses.map fun raw =>
    match fromJson? (α := List Nat) raw with
    | .error _ => .str "invalid positions"
    | .ok positions =>
      let rows := select resolve positions
      let reads := indices.map fun key =>
        match fromJson? (α := Nat) key with
        | .error _ => Json.str "invalid index"
        | .ok i => toJson ((index rows i).map encode)
      .arr #[toJson (rows.map (List.map encode)), .arr reads])

/-- Run a batch in one Lean process. Propagate fixture errors to Python. -/
def main : IO Unit := do
  let input ← (← IO.getStdin).readToEnd
  let fixtures ← IO.ofExcept (Json.parse input >>= Json.getArr?)
  let results ← IO.ofExcept (fixtures.mapM probe)
  IO.println (Json.arr results).compress
