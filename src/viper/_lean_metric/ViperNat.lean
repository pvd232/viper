import Lean

/- Kernel replay preserves Nat.brecOn, while Lean's ordinary compiler expects
   an executable recursor. Express the same computation through Nat.rec.
   The definitional equality below applies to every motive and step function. -/
universe u
def viperBrec {motive : Nat → Sort u} (t : Nat)
    (f : (n : Nat) → Nat.below (motive := motive) n → motive n) : motive t :=
  (Nat.rec (motive := fun n => PProd (motive n) (Nat.below (motive := motive) n))
    ⟨f 0 PUnit.unit, PUnit.unit⟩
    (fun n prev => ⟨f n.succ prev, prev⟩) t).1

@[csimp] theorem viperBrec_eq : @Nat.brecOn = @viperBrec := by rfl
