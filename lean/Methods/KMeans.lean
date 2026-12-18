import Std

/-! Exact, unweighted Lloyd iteration with explicit initial centers. -/
namespace Methods.KMeans

abbrev Point := List Rat

structure Result where
  /-- Zero-based center index per input row, in input order. -/
  assignments : List Nat
  centers : List Point
  /-- Number of completed center updates. Initial assignment is free. -/
  iterations : Nat
  /-- The last update left all assignments unchanged. -/
  converged : Bool
  /-- Sum of squared distances to the returned centers. -/
  inertia : Rat
  deriving DecidableEq, Repr

private def squaredDistance (x y : Point) : Rat :=
  (List.zipWith (fun a b => (a - b) * (a - b)) x y).sum

private def nearest (x first : Point) (rest : List Point) : Nat × Rat :=
  -- Scan in index order. A tie never displaces the earlier center.
  (rest.zipIdx 1).foldl (fun best (center, i) =>
    let d := squaredDistance x center
    if d < best.2 then (i, d) else best) (0, squaredDistance x first)

private def assign (points centers : List Point) (iterations : Nat) : Option Result := do
  let first :: rest := centers | none
  let choices := points.map fun x => nearest x first rest
  return { assignments := choices.map Prod.fst, centers, iterations,
           converged := false, inertia := (choices.map Prod.snd).sum }

private def update (rows : List (Point × Nat)) (i : Nat) (old : Point) : Point :=
  let members := rows.filterMap fun (x, label) => if label = i then some x else none
  match members with
  | [] => old
  | x :: xs =>
    let total := xs.foldl (List.zipWith (· + ·)) x
    total.map fun s => s / ((xs.length + 1 : Nat) : Rat)

private def iterate (points : List Point) : Nat → Result → Option Result
  | 0, state => some state
  | fuel + 1, state => do
    let rows := points.zip state.assignments
    let centers := state.centers.mapIdx (update rows)
    let next ← assign points centers (state.iterations + 1)
    if next.assignments = state.assignments then
      return { next with converged := true }
    iterate points fuel next

/-- Require nonempty matrices with a common positive width. Duplicate centers
    and more centers than points are allowed. Empty clusters retain their center.
    Even at the iteration limit, labels and inertia refer to the final centers.
    A zero budget returns the initial assignment without claiming convergence. -/
def fit (points initialCenters : List Point) (maxIterations : Nat) : Option Result := do
  let x :: _ := points | none
  guard (!x.isEmpty && points.all (·.length == x.length) &&
         initialCenters.all (·.length == x.length))
  let initial ← assign points initialCenters 0
  iterate points maxIterations initial

theorem no_points (centers : List Point) (budget : Nat) :
    fit [] centers budget = none := by rfl

example : fit [[0, 1], [2]] [[0, 1]] 1 = none := by decide
example : fit [[1]] [] 1 = none := by decide
example : fit [[]] [[]] 1 = none := by decide

-- At equal distances the first center wins, including before the first update.
example : fit [[1]] [[0], [2]] 0 =
    some ⟨[0], [[0], [2]], 0, false, 1⟩ := by decide +kernel

-- The empty cluster stays in place. The mean and inertia are exact fractions.
example : fit [[0], [1]] [[0], [4]] 3 =
    some ⟨[0, 0], [[1/2], [4]], 1, true, 1/2⟩ := by decide +kernel

-- Identical centers do not split a tie. Distances include every coordinate.
example : fit [[1, 2], [3, 4]] [[0, 0], [0, 0]] 1 =
    some ⟨[0, 0], [[2, 3], [0, 0]], 1, true, 4⟩ := by decide +kernel

-- The point at 4 moves to the first cluster after the update. Report that
-- reassignment even when there is no budget for the next center update.
example : fit [[0], [4], [12]] [[0], [6]] 1 =
    some ⟨[0, 0, 1], [[0], [8]], 1, false, 32⟩ := by decide +kernel

end Methods.KMeans
