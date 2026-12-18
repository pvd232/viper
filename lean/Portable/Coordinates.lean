import Portable.Reductions

namespace Portable.Rational

/-- The declared axis supplies the labels. Reuse the strict row binder. -/
def tabulate (axis : Axis) (cells : List (Option Rat)) : Option (Row axis) :=
  bindRow axis axis.names cells

/-- A missing name has index equal to the width, so the checked read fails. -/
def coordinate {axis : Axis} (row : Row axis) (name : String) : Option Rat :=
  row.values[axis.names.idxOf name]?

end Portable.Rational
