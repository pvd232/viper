import Portable.Reductions

namespace Portable.Rational

/-- Keep the original position even when two observations have equal values. -/
structure Occurrence (α : Type) where
  position : Nat
  value : α

/-- The resolver supplies only authorized positions in one verified source. -/
def select {α : Type} (resolve : Nat → Option α) (positions : List Nat) :
    Option (List (Occurrence α)) :=
  if positions.Nodup then
    reduceChecked id (positions.map fun p => (resolve p).map (Occurrence.mk p))
  else
    none

/-- Local indices start at zero. A failed sequence stays failed at every index. -/
def index {α : Type} (items : Option (List α)) (i : Nat) : Option α :=
  items.bind fun xs => xs[i]?

end Portable.Rational
