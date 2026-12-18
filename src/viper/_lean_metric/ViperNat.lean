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

-- The trusted adapter receives only validated rows. A scalar occupies one
-- element, and vectors retain their original order and length.
abbrev ViperInputs := Array (List Int)

def viperInt (xs : ViperInputs) (i : Nat) : Int := xs[i]!.head!
def viperNat (xs : ViperInputs) (i : Nat) : Nat := (viperInt xs i).toNat
def viperInts (xs : ViperInputs) (i : Nat) : List Int := xs[i]!
def viperNats (xs : ViperInputs) (i : Nat) : List Nat := xs[i]!.map Int.toNat

-- Structural recursion yields the same table of prior results as List.brecOn.
universe v
variable {α : Type v} {motive : List α → Sort u}

def viperListGo (step : (ys : List α) → List.below (motive := motive) ys → motive ys) :
    (xs : List α) → PProd (motive xs) (List.below (motive := motive) xs)
  | [] => ⟨step [] PUnit.unit, PUnit.unit⟩
  | x :: xs => let prev := viperListGo step xs; ⟨step (x :: xs) prev, prev⟩

def viperListBrec (xs : List α)
    (step : (ys : List α) → List.below (motive := motive) ys → motive ys) : motive xs :=
  (viperListGo step xs).1

@[csimp] theorem viperListBrec_eq : @List.brecOn = @viperListBrec := by
  funext α motive xs step
  unfold List.brecOn viperListBrec
  apply congrArg PProd.fst
  induction xs with
  | nil => rfl
  | cons x xs ih =>
    rw [viperListGo, ← ih]
