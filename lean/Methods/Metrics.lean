import Portable.Statistics
import Portable.Encoder
import Init.Data.Nat.Sqrt.Lemmas

/-! Exact vector MSE and the mean Euclidean silhouette of occupied clusters. -/
namespace Methods.Metrics

/-- Require aligned, nonempty vectors. A mismatch must fail before zipWith. -/
def mse (predictions targets : List Rat) : Option Rat :=
  if predictions.length = targets.length then Portable.Rational.mean (List.zipWith
    (fun p t => some ((p - t) * (p - t))) predictions targets)
  else none

theorem mse_length {xs ys : List Rat} {q : Rat} (h : mse xs ys = some q) :
    xs.length = ys.length := by
  by_cases he : xs.length = ys.length
  · exact he
  · simp [mse, he] at h

/-- Counting centers would incorrectly accept a fit with empty clusters. -/
def eligible (rows : Nat) (labels : List Nat) : Bool :=
  let occupied := labels.eraseDups.length
  labels.length == rows && 2 ≤ occupied && occupied < rows

inductive Score where
  | exact (value : Rat)
  | rounded (bits : Nat) (lower upper : Rat)
  deriving DecidableEq, Repr

private abbrev Bounds := Rat × Rat

/-- For x = n/d, sqrt(x) = sqrt(n*d*scale²)/(d*scale). An integer square
gives an exact answer, otherwise use the two consecutive integers around it. -/
private def distance (scale : Nat) (x : Rat) : Bounds :=
  let radicand := x.num.natAbs * x.den * scale * scale
  let k := Nat.sqrt radicand
  let d : Rat := (x.den * scale : Nat)
  let lower := (k : Rat) / d
  if k * k == radicand then (lower, lower) else (lower, ((k+1 : Nat) : Rat) / d)

theorem radical_bounds (n : Nat) :
    n.sqrt * n.sqrt ≤ n ∧ n < (n.sqrt + 1) * (n.sqrt + 1) :=
  ⟨Nat.sqrt_le n, Nat.lt_succ_sqrt n⟩

private def average (xs : List Bounds) : Bounds :=
  let (lo, hi) := xs.foldl (fun s x => (s.1 + x.1, s.2 + x.2)) (0, 0)
  (lo / xs.length, hi / xs.length)

private def coefficient (a b : Rat) : Rat :=
  if a == b then 0 else (b - a) / max a b

private def squared (x y : List Rat) : Rat :=
  (List.zipWith (fun p t => (p - t) * (p - t)) x y).sum

private abbrev Row := (List Rat × Nat) × Nat

/-- Exclude the row itself by its index. Normalize by a shared positive distance
per row because it cancels out of each silhouette. This preserves exact ratios
when the distances share one irrational scale. -/
private def rowBounds (scale : Nat) (groups : List Nat) (rows : List Row)
    (row : Row) : Bounds := Id.run do
  let ((x, label), i) := row
  let squares := rows.filterMap fun ((y, other), j) =>
    if i == j then none else some (other, squared x y)
  if !squares.any (fun r => r.1 == label) then return (0, 0)
  let some (_, unit) := squares.find? (fun r => r.2 > 0) | return (0, 0)
  let distances := squares.map fun (g, q) => (g, distance scale (q / unit))
  let mean (g : Nat) := average (distances.filterMap fun (h, d) =>
    if g == h then some d else none)
  let a := mean label
  let first :: rest := (groups.filter (· != label)).map mean | return (0, 0)
  let b := rest.foldl (fun s u => (min s.1 u.1, min s.2 u.2)) first
  -- The coefficient decreases in a and increases in b, including at (0,0).
  return (coefficient a.2 b.1, coefficient a.1 b.2)

/-- Release an inexact enclosure only when both ends round to the same word. -/
private def certifyWith (encode : Rat → Option Nat) (lo hi : Rat) : Option Score :=
  if lo = hi then some (.exact lo)
  else if lo < hi then
    match encode lo with
    | none => none
    | some bits =>
      if encode hi = some bits then some (.rounded bits lo hi)
      else none
  else none

private theorem agreement (encode : Rat → Option Nat) {lo hi l h : Rat} {bits : Nat}
    (ok : certifyWith encode lo hi = some (.rounded bits l h)) :
    encode l = some bits ∧ encode h = some bits := by
  unfold certifyWith at ok
  split at ok
  · cases ok
  split at ok
  · split at ok
    · cases ok
    · split at ok
      · cases ok
        constructor <;> assumption
      · cases ok
  · cases ok

def certify := certifyWith Portable.Binary64.encode

theorem rounded_agreement {lo hi l h : Rat} {bits : Nat}
    (ok : certify lo hi = some (.rounded bits l h)) :
    Portable.Binary64.encode l = some bits ∧ Portable.Binary64.encode h = some bits :=
  agreement Portable.Binary64.encode ok

/-- Cap the wire size of inexact endpoints by rounding outwards. Keep exact
fractions intact. Recheck containment before certifying the wider interval. -/
def enclose (scale : Nat) (lo hi : Rat) : Option Score := do
  if lo == hi then return .exact lo
  guard (lo < hi && scale > 0)
  let lower := ((lo * scale).floor : Rat) / scale
  let upper := ((hi * scale).ceil : Rat) / scale
  guard (lower ≤ lo && hi ≤ upper)
  certify lower upper

/-- Standard Euclidean silhouette. Singletons and zero denominators score zero.
Refine rational bounds at most four times and fail closed on ambiguity. -/
def silhouette (points : List (List Rat)) (labels : List Nat) : Option Score := do
  let x :: _ := points | none
  guard (!x.isEmpty && points.all (·.length == x.length) && eligible points.length labels)
  let groups := labels.eraseDups
  let rows := (points.zip labels).zipIdx
  [80, 160, 320, 1152].findSome? fun precision =>
    let scale := 2 ^ (precision : Nat)
    let bounds := average (rows.map (rowBounds scale groups rows))
    enclose scale bounds.1 bounds.2

end Methods.Metrics
