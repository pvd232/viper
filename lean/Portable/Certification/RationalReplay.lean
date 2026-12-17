import Portable.Certification.Expansions

/-! One source interpretation, isolated replies and a fresh audit. -/
namespace Portable.Certification.Rational
open Portable.Rational

/-- A cache key includes the local environment. Each entry stores an
already computed value with its correspondence to that computation. -/
structure Entry {K V : Type} (f : K → V) where
  key : K
  value : V
  checked : f key = value

def memo {K V : Type} [DecidableEq K] (f : K → V) (seen : List (Entry f)) :
    List K → List V
  | [] => []
  | k :: rest =>
    match seen.find? (fun e => decide (e.key = k)) with
    | some e => e.value :: memo f seen rest
    | none =>
      let v := f k
      v :: memo f (⟨k, v, rfl⟩ :: seen) rest

theorem memo_occurrences {K V : Type} [DecidableEq K] (f : K → V)
    (seen : List (Entry f)) (requests : List K) : memo f seen requests = requests.map f := by
  induction requests generalizing seen with
  | nil => rfl
  | cons x xs ih =>
    simp only [memo, List.map_cons]
    split
    · rename_i e h
      have found := List.find?_some h
      have same : e.key = x := of_decide_eq_true found
      rw [ih, ← e.checked, same]
    · rw [ih]

def report (encode : Rat → Option Observation) (result : Except String (Option Rat)) : Except String (Option (Rat × Observation)) := do
  return (← result).bind fun q => (encode q).map (q, ·)

private theorem accepted (encode : Rat → Option Observation) (r : Except String (Option Rat)) (q : Rat) (out : Observation) :
    report encode r = .ok (some (q, out)) ↔ r = .ok (some q) ∧ encode q = some out := by
  cases r with
  | error => simp [report, Bind.bind, Except.bind]
  | ok v =>
    cases v with
    | none => simp [report, Bind.bind, Except.bind, pure, Except.pure]
    | some p =>
      change Except.ok (Option.map (fun o => (p, o)) (encode p)) = _ ↔ _
      simp only [Except.ok.injEq, Option.some.injEq, Option.map_eq_some_iff, Prod.mk.injEq]
      constructor
      · rintro ⟨a, h, rfl, rfl⟩
        exact ⟨rfl, h⟩
      · rintro ⟨rfl, h⟩
        exact ⟨_, h, rfl, rfl⟩

/-- A saved pair is publishable exactly when each field agrees with the
freshly expanded formula, including the exact value before rounding. -/
theorem version_two_replay (document : Lean.Json) (left right : Rat × Observation) :
    (report observe (readExactWith Tree.named document) = .ok (some left) ∧
     report observe (readExactWith Tree.named document) = .ok (some right)) ↔
    left = right ∧ readExactWith expanded document = .ok (some left.1) ∧
      observe left.1 = some left.2 := by
  rw [collection_expansions.1]
  generalize readExactWith expanded document = r
  constructor
  · rintro ⟨h, j⟩
    exact ⟨Option.some.inj (Except.ok.inj (h.symm.trans j)), (accepted observe r _ _).mp h⟩
  · rintro ⟨rfl, h⟩
    have ok := (accepted observe r _ _).mpr h
    exact ⟨ok, ok⟩

end Portable.Certification.Rational
