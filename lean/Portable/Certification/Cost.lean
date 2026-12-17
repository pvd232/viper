import Std

/-! The candidate list is fixed before any price is consulted. -/
namespace Portable.Certification.Planning

variable {α : Type} (price : α → Nat)

/-- A reference head makes the search nonempty. Earlier entries win ties. -/
def cheapest (head : α) : List α → α
  | [] => head
  | x :: xs =>
    let best := cheapest x xs
    if price head ≤ price best then head else best

/-- The winner came from the list, every earlier entry costs strictly more,
and no later entry costs less. This also covers repeated equal prices. -/
theorem first_minimum (head : α) (rest : List α) :
    let winner := cheapest price head rest
    ∃ before after : List α, head :: rest = before ++ winner :: after ∧
      (∀ x ∈ before, price winner < price x) ∧
      (∀ x ∈ after, price winner ≤ price x) := by
  induction rest generalizing head with
  | nil => exact ⟨[], [], rfl, by simp, by simp⟩
  | cons x xs ih =>
    obtain ⟨pre, post, split, earlier, later⟩ := ih x
    simp only [cheapest]
    split
    · rename_i h
      refine ⟨[], x :: xs, rfl, by simp, ?_⟩
      intro y hy
      rw [split] at hy
      rcases List.mem_append.mp hy with hp | hp
      · exact Nat.le_trans h (Nat.le_of_lt (earlier y hp))
      rcases List.mem_cons.mp hp with rfl | ht
      · exact h
      · exact Nat.le_trans h (later y ht)
    · rename_i h
      refine ⟨head :: pre, post, congrArg (List.cons head) split, ?_, later⟩
      intro y hy
      rcases List.mem_cons.mp hy with rfl | ht
      · exact Nat.lt_of_not_ge h
      · exact earlier y ht

/-- Any semantic obligation proved for every candidate survives repricing. -/
theorem selection_preserves (valid : α → Prop) (head : α) (rest : List α)
    (checked : ∀ x ∈ head :: rest, valid x) :
    valid (cheapest price head rest) := by
  obtain ⟨pre, post, split, _, _⟩ := first_minimum price head rest
  apply checked
  rw [split]
  exact List.mem_append_right _ (by simp)

end Portable.Certification.Planning
