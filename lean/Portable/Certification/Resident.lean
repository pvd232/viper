import Portable.Certification.Direct
import Portable.Certification.Bank

/-! Arithmetic after a worker has resolved its authorized inputs and means.
The same private integer bank can serve any sequence of new fields. -/
namespace Portable.Certification.Resident

open Prepared

/-- Removing the shared exponent and then a common power of two
preserves every original signed unit, even for subnormals. -/
theorem decode (w base cancel : Nat) (v : Int)
    (span : base ≤ (w / 2^23) % 256 - 1 ∨
      ((w / 2^23) % 256 = 0 ∧ w % 2^23 = 0))
    (divides : directUnits w base = v * (2:Int)^cancel) :
    units32 w = v * (2:Int)^(cancel+base) := by
  rw [direct_units w base span, divides, Int.mul_assoc, Int.pow_add]

/-- The vectorized decoder uses at most 24 significand bits plus 38 shifts. -/
theorem magnitude (m d : Nat) (mantissa : m < 2^24) (shift : d ≤ 38) :
    m * 2^d < 2^62 := by
  have h : 2^d ≤ 2^38 := Nat.pow_le_pow_right (by decide) shift
  exact Nat.lt_of_le_of_lt (Nat.mul_le_mul_left m h) (by omega)

variable {n : Nat}
abbrev ZRow (n : Nat) := Fin n → Int
abbrev QRow (n : Nat) := Fin n → Rat

def unpack (u : Rat) (a : ZRow n) : QRow n := fun i => (a i : Rat) * u

/-- Leaves include both checked singletons and complete checked means. -/
inductive Vec where
  | role (r : Nat)
  | sub (x y : Vec)

inductive Field where
  | dot (x y : Vec)
  | scale (k : Rat) (x : Field)
  | add (x y : Field)
  | sub (x y : Field)

def vector {A : Type} [Sub A] (lookup : Nat → Option (Fin n → A)) :
    Vec → Option (Fin n → A)
  | .role r => lookup r
  | .sub a b => do
      let x ← vector lookup a
      let y ← vector lookup b
      return fun i => x i - y i

def scalar {A : Type} [Sub A] (lookup : Nat → Option (Fin n → A))
    (product : (Fin n → A) → (Fin n → A) → Rat) : Field → Option Rat
  | .dot a b => do return product (← vector lookup a) (← vector lookup b)
  | .scale k x => do return k * (← scalar lookup product x)
  | .add x y => do return (← scalar lookup product x) + (← scalar lookup product y)
  | .sub x y => do return (← scalar lookup product x) - (← scalar lookup product y)

def exact (a b : QRow n) : Rat := (List.ofFn fun i => a i * b i).sum
def packed (u : Rat) (a b : ZRow n) : Rat :=
  (dotZ (List.ofFn fun i => (a i,b i)) : Rat) * (u*u)

theorem product_eq (u : Rat) (a b : ZRow n) :
    exact (unpack u a) (unpack u b) = packed u a b := by
  unfold packed
  rw [← restore_scale]
  simp [exact,unpack,List.map_ofFn,Function.comp_def]

variable (u : Rat) (rows : Nat → Option (ZRow n))

def source (i : Nat) := (rows i).map (unpack u)

theorem vector_eq (v : Vec) :
    vector (source u rows) v = (vector rows v).map (unpack u) := by
  induction v with
  | role => rfl
  | sub a b ia ib =>
    simp only [vector,ia,ib]
    cases vector rows a <;> cases vector rows b <;> simp [unpack]
    funext i
    simp only [unpack, Rat.intCast_sub]
    grind

/-- A change of formula needs no hypothesis about a previous answer.
A missing role still fails under cancellation or a zero multiplier. -/
theorem field_eq (f : Field) :
    scalar (source u rows) exact f = scalar rows (packed u) f := by
  induction f with
  | dot a b =>
    simp only [scalar,vector_eq]
    cases vector rows a <;> cases vector rows b <;> simp [product_eq]
  | scale k x ix => simp only [scalar,ix]
  | add x y ix iy | sub x y ix iy => simp only [scalar,ix,iy]

/-- Check every field in order and reject the whole list if any field fails. -/
theorem batch_eq (fs : List Field) :
    fs.mapM (scalar (source u rows) exact) = fs.mapM (scalar rows (packed u)) := by
  rw [show scalar (source u rows) exact = scalar rows (packed u) from funext (field_eq u rows)]

/-- Remapping an arbitrary subset into a compact panel preserves dot positions,
including repeated, reversed and diagonal pairs. -/
theorem gather {α β : Type} (bank : α → ZRow n) (localRows : β → ZRow n)
    (index : β → α) (bound : ∀ j, localRows j = bank (index j))
    (pairs : List (β × β)) :
    pairs.map (fun p => packed u (localRows p.1) (localRows p.2)) =
    pairs.map (fun p => packed u (bank (index p.1)) (bank (index p.2))) := by
  simp only [bound]

end Portable.Certification.Resident
