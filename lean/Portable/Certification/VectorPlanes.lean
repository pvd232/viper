import Portable.Certification.Radix
import Portable.Encoder
open Portable.Certification.Accumulation Portable.Certification.Prepared
open Portable.Certification.Radix
open Portable.Binary64
/-! Preserve order through fusion and prove exact reduction across integer grids.
The machine assumptions are a nearest grid split, exact dyadic scaling in range,
and the final binary64 encoder. Native instruction selection remains trusted. -/
namespace Portable.Certification.VectorPlanes

theorem orderedFusion {A B C E : Type} (groups : List (List A)) (xs : List A)
    (order : groups.flatten = xs)
    (f : A → Except E B) (g : B → Except E C) :
    (groups.map (List.map (fun x => Except.bind (f x) g))).flatten =
      (xs.map f).map (fun t => Except.bind t g) := by
  rw [← List.map_flatten, order, List.map_map]
  rfl

theorem plane {p a : Nat} {q : Int → Int} (near : Nearest p q)
    (t : Tree) (xs : List Int)
    (safe : Fits (p+1) a 1 (xs.map fun x => (x,1)))
    (layout : (xs.map fun x => (x,1)).Perm (terms t)) :
    run q t = xs.sum := by
  have sub := partial_safe safe layout (List.Sublist.refl _)
  rw [tree_exact near _ sub, ← exact_dot (by omega) sub, permuted (by omega) safe layout]
  simp [dotZ, Function.comp_def]

def restore (h l : Int) (u v : Rat) : Rat := (h : Rat)*u + (l : Rat)*v

theorem reconstruct (xs : List (Int × Int)) (u v : Rat) :
    restore (xs.map Prod.fst).sum (xs.map Prod.snd).sum u v =
      (xs.map fun z => restore z.1 z.2 u v).sum := by
  induction xs with
  | nil => simp [restore, Rat.zero_add]
  | cons z tail ih =>
    simp only [List.map_cons, List.sum_cons]
    rw [← ih]
    simp only [restore, Rat.intCast_add]
    grind

theorem reduceAndRound {p a b : Nat} {q : Int → Int} (near : Nearest p q)
    (t₁ t₂ : Tree) (xs : List (Int × Int)) (u v : Rat)
    (safe₁ : Fits (p+1) a 1 ((xs.map Prod.fst).map fun x => (x,1)))
    (safe₂ : Fits (p+1) b 1 ((xs.map Prod.snd).map fun x => (x,1)))
    (order₁ : ((xs.map Prod.fst).map fun x => (x,1)).Perm (terms t₁))
    (order₂ : ((xs.map Prod.snd).map fun x => (x,1)).Perm (terms t₂))
    (finish : Rat → Rat) (word : Nat) :
    encode (finish (restore (run q t₁) (run q t₂) u v)) = some word ↔
      accepts (finish (xs.map fun z => restore z.1 z.2 u v).sum) word = true := by
  rw [plane near t₁ _ safe₁ order₁, plane near t₂ _ safe₂ order₂,
    reconstruct, encode_correct]

structure Piece where
  unit : Rat
  values : List Int
  schedule : Tree
  cap : Nat

def Admitted (p : Nat) (d : Piece) : Prop :=
  Fits (p+1) d.cap 1 (d.values.map fun x => (x,1)) ∧
  (d.values.map fun x => (x,1)).Perm (terms d.schedule)

def exactPart (d : Piece) : Rat := (d.values.sum : Rat)*d.unit
def plannedPart (q : Int → Int) (d : Piece) : Rat := (run q d.schedule : Rat)*d.unit

theorem anyPlanes {p : Nat} {q : Int → Int} (near : Nearest p q)
    (pieces : List Piece) (guarded : ∀ d ∈ pieces, Admitted p d)
    (target : Rat) (represented : (pieces.map exactPart).sum = target)
    (finish : Rat → Rat) (word : Nat) :
    encode (finish (pieces.map (plannedPart q)).sum) = some word ↔
      accepts (finish target) word = true := by
  have h : pieces.map (plannedPart q) = pieces.map exactPart := by
    apply List.map_congr_left
    intro d hd
    obtain ⟨safe,layout⟩ := guarded d hd
    unfold plannedPart exactPart
    rw [plane near d.schedule d.values safe layout]
  rw [h, represented, encode_correct]

/-- Allow every parenthesization, even if all coordinates have the same sign.
    The high part uses units 2^(top+s-52), the low part uses 2^(emin-53). -/
theorem planeLimits (n s span : Nat) (size : n ≤ 2^s) (guard : span+2*s ≤ 52) :
    n * 2^(52-s) ≤ 2^52 ∧ n * 2^(span+s) ≤ 2^52 := by
  constructor <;> apply Nat.le_trans (Nat.mul_le_mul_right _ size) <;>
    rw [← Nat.pow_add] <;> exact Nat.pow_le_pow_right (by decide) (by omega)

/-- A nearest high digit cannot exceed the enclosing signed grid endpoints.
    In low units the closest high digit leaves at most half a step. -/
theorem splitBounds (x h half cap : Int) (positive : 0 < half)
    (range : -cap*(2*half) ≤ x ∧ x ≤ cap*(2*half))
    (near : ∀ k : Int, (x-h*(2*half)).natAbs ≤ (x-k*(2*half)).natAbs) :
    h.natAbs ≤ cap.toNat ∧ (x-h*(2*half)).natAbs ≤ half.toNat := by
  have a := near (h-1)
  have b := near (h+1)
  rw [Int.sub_mul, Int.one_mul] at a
  rw [Int.add_mul, Int.one_mul] at b
  have low : (x-h*(2*half)).natAbs ≤ half.toNat := by omega
  have pos : 0 < 2*half := by omega
  have hi : h ≤ cap := by
    apply Classical.byContradiction
    intro bad
    have t := Int.mul_le_mul_of_nonneg_right (show cap+1 ≤ h by omega) (Int.le_of_lt pos)
    rw [Int.add_mul, Int.one_mul] at t
    omega
  have lo : -cap ≤ h := by
    apply Classical.byContradiction
    intro bad
    have t := Int.mul_le_mul_of_nonneg_right (show h ≤ -cap-1 by omega) (Int.le_of_lt pos)
    rw [Int.sub_mul, Int.one_mul] at t
    omega
  omega

theorem admitted64 (xs : List Int) (a : Nat)
    (entry : ∀ x ∈ xs, x.natAbs ≤ a) (budget : xs.length*a ≤ 2^52) :
    Fits 54 a 1 (xs.map fun x => (x,1)) := by
  constructor
  · intro p hp
    obtain ⟨x,hx,rfl⟩ := List.mem_map.mp hp
    exact ⟨entry x hx, by change (1:Int).natAbs ≤ 1; decide⟩
  · simp only [List.length_map, Nat.mul_one]
    exact Nat.le_trans budget (by decide)

/-- A scaled final add reconstructs the desired rational before the only rounding. -/
theorem scaleOnce (xs : List (Int × Int)) (u v scale : Rat) :
    restore (xs.map Prod.fst).sum (xs.map Prod.snd).sum (u*scale) (v*scale) =
    (xs.map fun z => restore z.1 z.2 u v).sum * scale := by
  rw [← reconstruct]
  unfold restore
  grind

/-- Subtracting an aligned bias after nearest-grid rounding preserves
    nearest distance. Either choice of midpoint is valid. -/
theorem unbias (x m step j : Int)
    (near : ∀ k : Int, (x + m*step - j*step).natAbs ≤
      (x + m*step - k*step).natAbs) :
    ∀ k : Int, (x - (j-m)*step).natAbs ≤ (x - k*step).natAbs := by
  intro k
  have h := near (k+m)
  rw [Int.add_mul] at h
  rw [Int.sub_mul]
  omega

/-- Interpreting shared instructions over columns agrees lane by lane with
    each scalar register state. Instructions may also carry a failure flag. -/
theorem vectorProgram {I S Lane : Type} (step : S → I → S) (code : List I)
    (initial : Lane → S) (lane : Lane) :
    code.foldl (fun regs op j => step (regs j) op) initial lane =
      code.foldl step (initial lane) := by
  induction code generalizing initial with
  | nil => rfl
  | cons op tail ih => exact ih (fun j => step (initial j) op)

/-- A rejected speculative quotient cannot become observable. This equivalence
    also covers an accepted zero, whose sign is canonicalized by the caller. -/
theorem maskedProjection {A : Type} (valid zero exactZero inside : Bool)
    (fallback z result : A) :
    (if valid && ((zero && exactZero) || (!zero && inside)) then
      (if zero then z else result) else fallback) =
    (if valid then
       (if zero then (if exactZero then z else fallback)
        else if inside then result else fallback)
     else fallback) := by
  cases valid <;> cases zero <;> cases exactZero <;> cases inside <;> rfl

/-- Combine the actual capacity test and arbitrary reduction trees for one row.
    The caller supplies the per-digit bounds established by splitBounds. -/
theorem checkedReduction {q : Int → Int} (near : Nearest 53 q)
    (s span : Nat) (xs : List (Int × Int)) (u v scale : Rat)
    (size : xs.length ≤ 2^s) (guard : span+2*s ≤ 52)
    (digits : ∀ d ∈ xs, d.1.natAbs ≤ 2^(52-s) ∧ d.2.natAbs ≤ 2^(span+s))
    (t₁ t₂ : Tree)
    (hi : ((xs.map Prod.fst).map fun x => (x,1)).Perm (terms t₁))
    (lo : ((xs.map Prod.snd).map fun x => (x,1)).Perm (terms t₂))
    (word : Nat) :
    encode (restore (run q t₁) (run q t₂) (u*scale) (v*scale)) = some word ↔
      accepts ((xs.map fun d => restore d.1 d.2 u v).sum * scale) word = true := by
  obtain ⟨capH,capL⟩ := planeLimits xs.length s span size guard
  have h := admitted64 (xs.map Prod.fst) (2^(52-s)) (by
    intro x hx
    obtain ⟨d, hd, rfl⟩ := List.mem_map.mp hx
    exact (digits d hd).1) (by simpa only [List.length_map] using capH)
  have l := admitted64 (xs.map Prod.snd) (2^(span+s)) (by
    intro x hx
    obtain ⟨d, hd, rfl⟩ := List.mem_map.mp hx
    exact (digits d hd).2) (by simpa only [List.length_map] using capL)
  rw [plane near t₁ _ h hi, plane near t₂ _ l lo, scaleOnce, encode_correct]

end Portable.Certification.VectorPlanes
