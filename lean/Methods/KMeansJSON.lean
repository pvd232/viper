import Methods.KMeans
import Lean.Data.Json

/-! Exact JSON boundary for the reference implementation of Lloyd iteration. -/
namespace Methods.KMeans
open Lean (Json toJson)

def fraction (q : Rat) : Json :=
  toJson (toString q.num, toString q.den)

def coordinate (value : Json) : Except String Rat := do
  let [n, d] := (← value.getArr?).toList | throw "expected [numerator, denominator]"
  let some num := (← n.getStr?).toInt? | throw "invalid numerator"
  let some den := (← d.getStr?).toNat? | throw "invalid denominator"
  if den == 0 then throw "expected a positive denominator"
  let q := (num : Rat) / (den : Rat)
  unless fraction q == value do throw "expected a reduced, canonical rational pair"
  return q

def matrix (value : Json) : Except String (List Point) := do
  (← value.getArr?).toList.mapM fun row => do
    (← row.getArr?).toList.mapM coordinate

/-- Decode canonical rational pairs and return exact centers and inertia. -/
def fitJSON (request : Json) : Except String Json := do
  unless (← request.getObj?).size == 3 do
    throw "expected exactly points, initialCenters, maxIterations"
  let points ← matrix (← request.getObjVal? "points")
  let centers ← matrix (← request.getObjVal? "initialCenters")
  let budget ← (← request.getObjVal? "maxIterations").getNat?
  let some result := fit points centers budget
    | throw "expected nonempty matrices with the same positive width"
  return Json.mkObj [
    ("assignments", toJson result.assignments),
    ("centers", toJson (result.centers.map fun row => row.map fraction)),
    ("iterations", toJson result.iterations),
    ("converged", toJson result.converged),
    ("inertia", fraction result.inertia)
  ]

end Methods.KMeans
