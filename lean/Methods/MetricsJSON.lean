import Methods.KMeansJSON
import Methods.Metrics

/-! Exact scalar values use a canonical pair of signed numerator and positive
denominator strings. An irrational enclosure carries both rational endpoints
and the unsigned decimal binary64 word common to both endpoints. -/
namespace Methods.Metrics
open Lean (Json toJson)
open Methods.KMeans (fraction coordinate matrix)

private def vector (value : Json) : Except String (List Rat) := do
  (← value.getArr?).toList.mapM coordinate

def mseJSON (request : Json) : Except String Json := do
  unless (← request.getObj?).size == 2 do throw "expected predictions and targets"
  let xs ← vector (← request.getObjVal? "predictions")
  let ys ← vector (← request.getObjVal? "targets")
  let some value := mse xs ys | throw "expected aligned nonempty vectors"
  return fraction value

def silhouetteJSON (request : Json) : Except String Json := do
  unless (← request.getObj?).size == 2 do throw "expected points and labels"
  let points ← matrix (← request.getObjVal? "points")
  let labels ← (← (← request.getObjVal? "labels").getArr?).toList.mapM Json.getNat?
  let some result := silhouette points labels
    | throw "invalid silhouette domain or ambiguous rounding"
  match result with
  | .exact q => return fraction q
  | .rounded bits lo hi => return Json.mkObj [
      ("bits", toJson (toString bits)), ("lower", fraction lo), ("upper", fraction hi)]

end Methods.Metrics
