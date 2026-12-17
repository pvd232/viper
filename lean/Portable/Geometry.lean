import Portable.Reductions

namespace Portable.Rational

/-- The shared axis type makes the coordinate order part of both arguments. -/
def vsub {a : Axis} (u v : Row a) : Row a :=
  ⟨Vector.ofFn fun i => u.values[i] - v.values[i]⟩

/-- Sum exact products over the declared positions, including the empty sum. -/
def dot {a : Axis} (u v : Row a) : Rat :=
  Reduction.sum.apply (List.ofFn fun i : Fin a.names.length => u.values[i] * v.values[i])

/-- Compute the differences once and preserve both uses in the dot product. -/
def squaredDistance {a : Axis} (u v : Row a) : Rat :=
  let delta := vsub u v
  dot delta delta

/-- An invalid row must fail even when the other row is zero or the axis is empty. -/
def onRows {a : Axis} (op : Row a → Row a → Rat)
    (left right : Option (Row a)) : Option Rat := do
  let u ← left
  let v ← right
  return op u v

end Portable.Rational
