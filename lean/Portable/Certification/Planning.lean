import Portable.Certification.Cost
import Portable.Certification.Bilinear

/-! A plan is a derivation for each requested root. Resolve all identities and
guard dependencies before pricing. A failed operand keeps its error value. -/
namespace Portable.Certification.Planning
open Portable.Exact

variable {ε : Type}
abbrev Result (ε : Type) := Except ε Rat

/-- Keep only strict arithmetic in the rule set. A zero multiplier still
evaluates its child. Equal expressions may share their checked value. -/
inductive Derive : Result ε → Result ε → Prop where
  | reference (x) : Derive x x
  | combine (op : Rat → Rat → Rat) {a b c d} (l : Derive a b) (r : Derive c d) :
      Derive (strict op a c) (strict op b d)
  | scale (k : Rat) {x y} (child : Derive x y) :
      Derive (strict (· * ·) (.ok k) x) (strict (· * ·) (.ok k) y)
  | fold (k l : Rat) (x : Result ε) :
      Derive (strict (· * ·) (.ok k) (strict (· * ·) (.ok l) x))
        (strict (· * ·) (.ok (k * l)) x)
  | discard (x : Result ε) :
      Derive (strict (· * ·) (.ok 0) x) (x.map fun _ => 0)
  | left {n : Nat} (x y z : Except ε (Coords n)) :
      Derive (strict (· - ·) (strict dotSpec x z) (strict dotSpec y z)) (factorLeft x y z)
  | right {n : Nat} (x y z : Except ε (Coords n)) :
      Derive (strict (· - ·) (strict dotSpec x y) (strict dotSpec x z)) (factorRight x y z)
  | both {n : Nat} (k : Rat) (x y z w : Except ε (Coords n)) :
      Derive (expanded k x y z w) (factored k x y z w)
  | chain {a b c} (h : Derive a b) (j : Derive b c) : Derive a c

theorem derivation_sound {x y : Result ε} (p : Derive x y) : x = y := by
  induction p with
  | reference => rfl
  | combine _ _ _ hl hr => rw [hl, hr]
  | scale _ _ h => rw [h]
  | fold k l x =>
    cases x with
    | error => rfl
    | ok q => exact congrArg Except.ok (Rat.mul_assoc k l q).symm
  | discard x =>
    cases x with
    | error => rfl
    | ok q => exact congrArg Except.ok (Rat.zero_mul q)
  | left => exact factor_left_correct _ _ _
  | right => exact factor_right_correct _ _ _
  | both => exact scaled_correct _ _ _ _ _
  | chain _ _ h j => exact h.trans j

inductive Roots : List (Result ε) → List (Result ε) → Prop where
  | nil : Roots [] []
  | cons {x y xs ys} : Derive x y → Roots xs ys → Roots (x :: xs) (y :: ys)

/-- Each result position has its own derivation. Multiple positions may
refer to the same computed result. Prices never enter this relation. -/
structure Choice (source : List (Result ε)) where
  outputs : List (Result ε)
  proof : Roots source outputs
  work : Nat

def referencePlan (source : List (Result ε)) (work : Nat) : Choice source :=
  ⟨source, by
    induction source with
    | nil => exact .nil
    | cons x _ ih => exact .cons (.reference x) ih, work⟩

theorem roots_sound {source : List (Result ε)} (candidate : Choice source) :
    source = candidate.outputs := by
  obtain ⟨ys, cert, _⟩ := candidate
  change source = ys
  induction cert with
  | nil => rfl
  | cons h _ ih => rw [derivation_sound h, ih]

/-- Relabeling outputs leaves legal candidates and prices unchanged.
Any downstream encoder, including sign extraction and once-only rounding,
sees the same strict result for every position. The first minimum wins. -/
theorem selected_plan_correct {α β : Type} (source : List (Result ε))
    (referenceCost : Nat) (alternatives : List (Choice source))
    (labels : List α) (encode : Result ε → β) :
    let head := referencePlan source referenceCost
    let winner := cheapest Choice.work head alternatives
    winner.outputs = source ∧
    labels.zip (winner.outputs.map encode) = labels.zip (source.map encode) ∧
    ∃ pre post : List (Choice source), head :: alternatives = pre ++ winner :: post ∧
      (∀ c ∈ pre, winner.work < c.work) ∧ (∀ c ∈ post, winner.work ≤ c.work) := by
  intro head winner
  have good := (roots_sound winner).symm
  exact ⟨good, by rw [good], first_minimum Choice.work head alternatives⟩

end Portable.Certification.Planning
