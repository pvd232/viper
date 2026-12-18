import Methods.Metrics
import Methods.KMeans

/-! Mathematical fixtures run against the production Lean definitions. -/
namespace Methods.CheckMetrics
open Methods.Metrics

private def afterFit (points centers : List KMeans.Point) : Option Score := do
  let result ← KMeans.fit points centers 3
  silhouette points result.assignments

-- Two initial centers can leave only one occupied cluster.
#guard afterFit [[0], [1], [2]] [[0], [10]] == none
-- One cluster per observation also makes silhouette undefined.
#guard afterFit [[0], [4]] [[0], [4]] == none
#guard afterFit [[0], [1], [4]] [[0], [4]] == some (.exact (17 / 36))
#guard afterFit [[0], [1], [4], [5]] [[0], [4]] == some (.exact (47 / 63))
example : eligible 4 [0, 0, 1] = false := by decide

-- Enforce matching row counts, a rectangular matrix and a positive dimension.
#guard silhouette [[0], [1], [4], [5]] [0, 0, 1] == none
#guard silhouette [[0], [1], [4, 0]] [0, 0, 1] == none
#guard silhouette [[], [], []] [0, 0, 1] == none
#guard silhouette [[0], [0], [0]] [0, 0, 1] == some (.exact 0)
#guard silhouette [[0,0], [1,1], [4,4]] [4,4,11] == some (.exact (17 / 36))

-- Euclidean distances give (1 - 1/sqrt(2))/3. Squared distances give 1/6.
#guard match silhouette [[0,0], [1,0], [0,1]] [0,0,1] with
  | some (.rounded bits lo hi) => bits == 0x3fb8fe5999576089 && lo < hi
  | _ => false
#guard certify 0 1 == none
#guard certify 1 0 == none
-- Exact values retain arbitrary denominators. Outward rounding rejects
-- ambiguous coarse grids, and the sign of both bounds matters.
#guard enclose 8 (1/3) (1/3) == some (.exact (1/3))
#guard enclose 8 (1/3) (2/5) == none
#guard match enclose (2^80) (-1/3 - 1/(2^100)) (-1/3) with
  | some (.rounded _ lo hi) =>
    lo ≤ -1/3 - 1/(2^100) && -1/3 ≤ hi && lo.den ≤ 2^80 && hi.den ≤ 2^80
  | _ => false

example : mse [] [] = none := by decide +kernel
example : mse [1, 9] [1] = none := by decide +kernel
example : mse [1] [1, 9] = none := by decide +kernel
example : mse [0, 1, 2] [1, 1, 2] = some (1 / 3) := by decide +kernel

end Methods.CheckMetrics
