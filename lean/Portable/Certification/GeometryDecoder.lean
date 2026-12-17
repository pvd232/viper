import Portable.GeometryDecoder
import Portable.Certification.Coordinates

/-! Connect every cell of a decoded tabulation to its exact input expression. -/

namespace Portable.Certification.Rational

open Portable.Rational

/-- No successful row can drop, reorder or replace a failed scalar expression. -/
theorem bind_tabulation_iff (term : Tabulation) (inputs : Inputs) (row : Row term.axis) :
    term.bind inputs = some row ↔
      term.cells.toList.map (evaluate inputs) = row.values.toList.map some :=
  tabulate_iff _ _ _

/-- Both operands must be defined even at width zero or when a factor vanishes. -/
theorem geometry_defined (term : GeometryFormula) (inputs : Inputs) :
    (term.run inputs).isSome =
      ((term.left.bind inputs).isSome && (term.right.bind inputs).isSome) := by
  unfold GeometryFormula.run
  cases term.left.bind inputs <;> cases term.right.bind inputs <;> rfl

end Portable.Certification.Rational
