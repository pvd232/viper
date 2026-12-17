import Portable.Rational

/-!
# Domain and sign of a scalar calculation

The mathematical definition below states when a value exists. It uses
witnesses for both operands, independently of the evaluator's control flow.
The input resolver is a premise. The storage layer owns authentication.
-/

namespace Portable.Certification.Rational

open Portable.Rational

/-- The mathematical meaning of a strict binary operation. -/
private def combine (left right : Rat → Prop) (op : Rat → Rat → Rat)
    (result : Rat) : Prop :=
  ∃ x y, left x ∧ right y ∧ op x y = result

/-- Give each defined expression its exact value. Division needs an extra premise. -/
def denotes (inputs : Inputs) : Scalar → Rat → Prop
  | .literal value, result => value = result
  | .scalarInput binding, result =>
      binding ≠ "" ∧ ∃ bits, inputs binding = some bits ∧
        Portable.Exact.decodeWord bits = some result
  | .add left right, result =>
      combine (denotes inputs left) (denotes inputs right) (· + ·) result
  | .sub left right, result =>
      combine (denotes inputs left) (denotes inputs right) (· - ·) result
  | .mul left right, result =>
      combine (denotes inputs left) (denotes inputs right) (· * ·) result
  | .div left right, result =>
      ∃ x y, denotes inputs left x ∧ denotes inputs right y ∧
        y ≠ 0 ∧ x / y = result

/-- A quotient exists exactly on the nonzero domain. -/
theorem quotient_iff (x y result : Rat) :
    quotient x y = some result ↔ y ≠ 0 ∧ x / y = result := by
  by_cases zero : y = 0 <;> simp [quotient, zero]

/-- For every supplied environment, the interpreter returns exactly the
mathematically defined answers. Both directions include the domain checks. -/
theorem evaluate_iff (inputs : Inputs) (formula : Scalar) (result : Rat) :
    evaluate inputs formula = some result ↔ denotes inputs formula result := by
  induction formula generalizing result with
  | literal value => simp [evaluate, denotes]
  | scalarInput binding =>
      by_cases empty : binding = ""
      · simp [evaluate, denotes, empty]
      · simp [evaluate, denotes, empty, Option.bind_eq_some_iff]
  | add left right ihLeft ihRight
  | sub left right ihLeft ihRight
  | mul left right ihLeft ihRight =>
      -- The evaluator visits each operand. The specification needs a value for each.
      simp [evaluate, denotes, combine, Option.bind_eq_some_iff, ihLeft, ihRight,
        ← exists_and_left]
  | div left right ihLeft ihRight =>
      -- The two operands must also satisfy the independent divisor check.
      simp [evaluate, denotes, Option.bind_eq_some_iff, quotient_iff, ihLeft, ihRight,
        ← exists_and_left]

/-- A failed subexpression cannot be hidden by multiplication by zero. -/
theorem zero_preserves_failure (inputs : Inputs) (operand : Scalar)
    (failed : evaluate inputs operand = none) :
    evaluate inputs (.mul (.literal 0) operand) = none := by
  simp [evaluate, failed]

/-- A consumer may reuse the comparison even when the displayed value is zero. -/
theorem exact_sign (value : Rat) (answer : Observation)
    (accepted : observe value = some answer) :
    Portable.Binary64.encode value = some answer.bits ∧
      (answer.negative = true ↔ value < 0) := by
  unfold observe at accepted
  cases encoded : Portable.Binary64.encode value with
  | none => simp [encoded] at accepted
  | some bits =>
      simp [encoded] at accepted
      subst answer
      simp

end Portable.Certification.Rational
