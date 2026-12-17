import Portable.GeometryDecoder
import Portable.Mapping
import Portable.Statistics

/-! Decode scalar sequences while retaining the ordered axis through every step. -/

namespace Portable.Rational
open Lean (Json)

/-- A map preserves the axis. A zip requires both children to have that axis. -/
inductive SeriesExpr : Axis → Type where
  | coordinates (row : Tabulation) : SeriesExpr row.axis
  | map {a : Axis} (source : SeriesExpr a) (body : Scalar) : SeriesExpr a
  | zipWith {a : Axis} (left right : SeriesExpr a) (body : Scalar) : SeriesExpr a

/-- The names determine an axis. Its uniqueness proof adds no extra data. -/
private theorem sameAxis (a b : Axis) (h : a.names = b.names) : a = b := by
  cases a
  cases b
  simp_all

/-- Infer the axis from the source and charge every child one level of depth. -/
def readSeries (depth : Nat) (node : Json) : Except String (Σ a, SeriesExpr a) := do
  match depth with
  | 0 => throw "missing series depth"
  | n + 1 =>
    let size := (← node.getObj?).size
    match ← (← node.getObjVal? "op").getStr? with
    | "coordinates" =>
      if size != 2 then throw "wrong coordinates fields"
      let row ← readTabulation (← node.getObjVal? "vector") n
      return ⟨row.axis, .coordinates row⟩
    | "map" =>
      if size != 3 then throw "wrong map fields"
      let ⟨a, xs⟩ ← readSeries n (← node.getObjVal? "source")
      return ⟨a, .map xs (← readNode n (← node.getObjVal? "body"))⟩
    | "zipWith" =>
      if size != 4 then throw "wrong zipWith fields"
      let ⟨a, xs⟩ ← readSeries n (← node.getObjVal? "left")
      let ⟨b, ys⟩ ← readSeries n (← node.getObjVal? "right")
      if h : a.names = b.names then
        let body ← readNode n (← node.getObjVal? "body")
        return ⟨a, .zipWith xs ((sameAxis a b h).symm ▸ ys) body⟩
      throw "different coordinate order"
    | _ => throw "unknown series operation"

/-- Bind x in map, x and y in zipWith. Other names use the supplied resolver. -/
def SeriesExpr.run {a : Axis} (inputs : Inputs) : SeriesExpr a → Option (Series Rat)
  | .coordinates row => do
    let values ← row.bind inputs
    return ⟨some row.axis, values.values.toList⟩
  | .map source body => do
    let xs ← source.run inputs
    let localX := fun name : String => if name == "x" then some (id : Rat → Rat) else none
    mapChecked (scalarBody (some localX) inputs body) xs
  | .zipWith left right body => do
    let xs ← left.run inputs
    let ys ← right.run inputs
    let locals := fun name : String => match name with
      | "x" => some (Prod.fst : Rat × Rat → Rat)
      | "y" => some Prod.snd
      | _ => none
    zipWithChecked (scalarBody (some locals) inputs body) xs ys

/-- The outer operation consumes a fully evaluated scalar sequence. -/
inductive SeriesOp where
  | sum | product | count | mean | populationVariance

/-- Preserve the requested reduction and its typed source for later evaluation. -/
structure SeriesFormula where
  op : SeriesOp
  axis : Axis
  source : SeriesExpr axis

/-- Accept exactly one outer operation over a nested coordinate sequence. -/
def readSeriesFormula (doc : Json) (depth : Nat := 64) : Except String SeriesFormula := do
  let n + 1 := depth | throw "missing reduction depth"
  let node ← readV2Root doc
  if (← node.getObj?).size != 2 then throw "wrong reduction fields"
  let op ← match ← (← node.getObjVal? "op").getStr? with
    | "sum" => pure SeriesOp.sum
    | "product" => pure SeriesOp.product
    | "count" => pure SeriesOp.count
    | "mean" => pure SeriesOp.mean
    | "populationVariance" => pure SeriesOp.populationVariance
    | _ => throw "unknown reduction"
  let ⟨axis, source⟩ ← readSeries n (← node.getObjVal? "source")
  return ⟨op, axis, source⟩

/-- Even count waits for all upstream arithmetic to succeed. -/
def SeriesFormula.run (term : SeriesFormula) (inputs : Inputs) : Option Rat := do
  let xs ← term.source.run inputs
  match term.op with
  | .sum => return Reduction.sum.apply xs.values
  | .product => return Reduction.product.apply xs.values
  | .count => return xs.values.length
  | .mean => mean (xs.values.map some)
  | .populationVariance => populationVariance (xs.values.map some)

end Portable.Rational
