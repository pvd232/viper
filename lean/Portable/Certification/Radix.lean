import Portable.Certification.Accumulation
import Portable.Certification.Cost

/-! Checked arithmetic for ordered dot batches. The bit-vector proof models integer
lanes. The matrix proof assumes nearest rounding of products, sums and FMAs.
The compiler, ISA and vendor BLAS are outside this model. -/
open Portable.Certification.Accumulation Portable.Certification.Prepared
namespace Portable.Certification.Radix

theorem simd (xs ys : Terms) (a b : Nat) (h : Fits 64 a b xs) (perm : xs.Perm ys) :
    (machine 64 ys).toInt = dotZ xs := permuted (by decide) h perm

/-- In the ordinary arithmetic model every representable integer is a fixed point.
    Here p counts significant bits and positive exponents need only reach zero. -/
def Grid (p : Nat) (x : Int) := ∃ m : Int, ∃ e : Nat, m.natAbs < 2^p ∧ e ≤ 971 ∧ x = m*2^e
def Nearest (p : Nat) (q : Int → Int) :=
  ∀ x z : Int, Grid p z → (q x - x).natAbs ≤ (z - x).natAbs

theorem fixed {p : Nat} {q : Int → Int} (near : Nearest p q) {x : Int}
    (small : x.natAbs < 2^p) : q x = x := by
  have h := near x x ⟨x,0,small,by decide,by simp⟩
  omega

inductive Tree where
  | empty
  | leaf (x y : Int)
  | plus (s t : Tree)
  | fma (x y : Int) (s : Tree)

def terms : Tree → Terms
  | .empty => []
  | .leaf x y => [(x,y)]
  | .plus s t => terms s ++ terms t
  | .fma x y t => (x,y) :: terms t

def run (q : Int → Int) : Tree → Int
  | .empty => 0
  | .leaf x y => q (x*y)
  | .plus s t => q (run q s + run q t)
  | .fma x y t => q (x*y + run q t)

theorem local_round {p a b : Nat} {q : Int → Int} (near : Nearest p q) (xs : Terms)
    (h : Fits (p+1) a b xs) : q (dotZ xs) = dotZ xs := by
  apply fixed near
  have v := Nat.le_trans (magnitude xs a b h.1) h.2
  have hp : 0 < 2^p := Nat.pow_pos (by decide)
  simp only [bound, Nat.add_sub_cancel] at v
  omega

theorem tree_exact {p a b : Nat} {q : Int → Int} (near : Nearest p q) (t : Tree)
    (h : Fits (p+1) a b (terms t)) : run q t = dotZ (terms t) := by
  induction t with
  | empty => rfl
  | leaf x y => simpa [run,dotZ,terms] using local_round near _ h
  | plus s t ih jh =>
    have l := partial_safe h (List.Perm.refl _) (List.sublist_append_left (terms s) (terms t))
    have r := partial_safe h (List.Perm.refl _) (List.sublist_append_right (terms s) (terms t))
    rw [run, ih l, jh r]
    simpa [terms, dotZ] using local_round near _ h
  | fma x y t ih =>
    have r := partial_safe h (List.Perm.refl _) (List.Sublist.cons (x,y) (List.Sublist.refl (terms t)))
    rw [run, ih r]
    simpa [terms, dotZ] using local_round near _ h

theorem gemm {ι κ : Type} {a b : Nat} (entry : ι → κ → Terms)
    (paths : ι → κ → Tree) (q : Int → Int) (near : Nearest 53 q)
    (safe : ∀ i j, Fits 54 a b (entry i j))
    (layout : ∀ i j, (entry i j).Perm (terms (paths i j))) :
    ∀ i j, run q (paths i j) = dotZ (entry i j) := by
  intro i j
  have hp := layout i j
  have hs := partial_safe (safe i j) hp (List.Sublist.refl _)
  rw [tree_exact near _ hs, ← exact_dot (by decide) hs]
  exact permuted (by decide) (safe i j) hp

theorem scaled_columns (u : Int) (xs rest : Terms) :
    dotZ ((xs.map fun t => (u*t.1,u*t.2)) ++ rest) = u*u*dotZ xs + dotZ rest := by
  induction xs with
  | nil => simp [dotZ]
  | cons t ts ih =>
    simp only [dotZ,List.map_cons,List.cons_append,List.sum_cons] at *
    grind

structure Term where
  a : Int
  b : Int
  c : Int
  x : Int
  y : Int
  z : Int

def vals (r : Int) (xs : List Term) := dotZ (xs.map fun t =>
  (t.a + r*t.b + r*r*t.c, t.x + r*t.y + r*r*t.z))
def top (xs : List Term) := dotZ (xs.map fun t => (t.c,t.z))
def c1 (xs : List Term) := (xs.map fun t => t.a*t.y+t.b*t.x).sum
def c2 (xs : List Term) := (xs.map fun t => t.a*t.z+t.b*t.y+t.c*t.x).sum
def c3 (xs : List Term) := (xs.map fun t => t.b*t.z+t.c*t.y).sum

theorem expand (xs : List Term) (r : Int) :
  vals r xs = vals 0 xs + r*c1 xs + r*r*c2 xs + r*r*r*c3 xs + r*r*r*r*top xs := by
  induction xs with
  | nil => simp [vals,dotZ,c1,c2,c3,top]
  | cons t ts ih =>
    simp only [vals,dotZ,c1,c2,c3,top,List.map_cons,List.sum_cons] at *
    grind

def interpolate (r A B C D E : Int) :=
  let even := (B+C)/2-A-E
  let odd := (B-C)/2
  let third := (D-A-4*even-16*E-2*odd)/6
  A+r*(odd-third)+r*r*even+r*r*r*third+r*r*r*r*E

/-- Evaluate at zero, one, minus one, two and infinity. Both interpolation
    divisions recover integer coefficients, even for negative coordinates. -/
theorem toom3 (xs : List Term) (r : Int) :
    interpolate r (vals 0 xs) (vals 1 xs) (vals (-1) xs) (vals 2 xs) (top xs) = vals r xs := by
  have p := expand xs 1
  have m := expand xs (-1)
  have q := expand xs 2
  have even : (vals 1 xs+vals (-1) xs)/2 - vals 0 xs - top xs = c2 xs := by omega
  have odd : (vals 1 xs-vals (-1) xs)/2 = c1 xs + c3 xs := by omega
  have third : (vals 2 xs-vals 0 xs-4*c2 xs-16*top xs-2*(c1 xs+c3 xs))/6 = c3 xs := by omega
  unfold interpolate
  simp only [even,odd,third,Int.add_sub_cancel]
  exact (expand xs r).symm

structure Digit where
  w : Int
  x : Int
  y : Int

def cross (a b : Digit) :=
  a.w*b.w*((a.x+b.x)*(a.y+b.y)-a.x*a.y-b.x*b.y)
def left (xs : List Digit) := (xs.map fun a => a.w*a.x).sum
def right (xs : List Digit) := (xs.map fun a => a.w*a.y).sum
def pairs : List Digit → Int
  | [] => 0
  | a :: xs => a.w*a.w*(a.x*a.y) + (xs.map (cross a)).sum + pairs xs

theorem crossTerms (a : Digit) (xs : List Digit) :
    (xs.map (cross a)).sum = a.w*a.x*right xs + a.w*a.y*left xs := by
  induction xs with
  | nil => simp [right,left]
  | cons b bs ih =>
    simp only [List.map_cons,List.sum_cons,right,left] at *
    rw [ih]; unfold cross; grind

/-- Polarization reconstructs all cross terms for arbitrary signed weights. -/
theorem any_digits (xs : List Digit) : pairs xs = left xs * right xs := by
  induction xs with
  | nil => simp [pairs,left,right]
  | cons t ts ih =>
    rw [pairs, crossTerms, ih]
    simp only [right,left,List.map_cons,List.sum_cons]
    grind

/-- C uses a masked low digit and an arithmetic right shift for powers of two. -/
theorem balance (v h : Int) (positive : 0 < h) :
    let lo := (v+h) % (2*h) - h
    let hi := (v+h) / (2*h)
    v = lo + (2*h)*hi ∧ -h ≤ lo ∧ lo < h := by
  have div := Int.emod_add_mul_ediv (v+h) (2*h)
  have lo := Int.emod_nonneg (v+h) (show 2*h ≠ 0 by omega)
  have hi := Int.emod_lt_of_pos (v+h) (show 0 < 2*h by omega)
  dsimp
  omega

theorem matrix_digits (xs : List (List Digit)) :
    (xs.map pairs).sum = dotZ (xs.map fun x => (left x,right x)) := by
  induction xs with
  | nil => rfl
  | cons a as ih =>
    simp only [dotZ,List.map_cons,List.sum_cons] at *
    rw [ih,any_digits]

theorem perm (xs ys : Terms) (p : xs.Perm ys) : dotZ xs = dotZ ys := by
  induction p with
  | nil => rfl
  | cons _ _ ih => simp only [dotZ,List.map_cons,List.sum_cons] at *; omega
  | swap => simp only [dotZ,List.map_cons,List.sum_cons]; omega
  | trans _ _ ih jh => exact ih.trans jh

theorem partition (s : Nat) (xs tail original : Terms)
    (route : original.Perm ((xs.map fun p => ((2:Int)^s*p.1,(2:Int)^s*p.2)) ++ tail)) :
    dotZ original = (2:Int)^s * 2^s * dotZ xs + dotZ tail :=
  (perm _ _ route).trans (scaled_columns _ _ _)

def lanes : List Terms → BitVec 64
  | [] => 0
  | block::blocks => machine 64 block + lanes blocks

theorem lanes_mod (blocks : List Terms) : lanes blocks = machine 64 blocks.flatten := by
  induction blocks with
  | nil => rfl
  | cons block rest ih =>
    rw [lanes,ih,machine_mod,machine_mod,machine_mod]
    simp only [List.flatten_cons,dotZ,List.map_append,List.sum_append,BitVec.ofInt_add]

/-- Blocks may be interleaved, permuted, empty or uneven. -/
theorem vectorize (xs : Terms) (blocks : List Terms) (a b : Nat) (safe : Fits 64 a b xs)
    (order : xs.Perm blocks.flatten) : (lanes blocks).toInt = dotZ xs := by
  rw [lanes_mod]
  exact simd _ _ a b safe order

/-- The numerator of a difference of means in a shared denominator.
    Each integer is the sum of already scaled source units. -/
theorem mean_difference (x y a b D L R : Int)
    (ha : a*L = D) (hb : b*R = D) :
    (x*L - y*R)*(a*b) = D*(x*b - y*a) := by
  grind

/-- Every native contribution is accumulated modulo the output width. A final
    signed envelope makes this wraparound invisible to the exact caller. -/
def combine (w : Nat) : Terms → BitVec w
  | [] => 0
  | (n,k)::rest => BitVec.ofInt w (n*k) + combine w rest

theorem packed (w : Nat) (xs : Terms) (hw : 0 < w)
    (lo : -(2^(w-1) : Int) ≤ dotZ xs) (hi : dotZ xs < (2:Int)^(w-1)) :
    (combine w xs).toInt = dotZ xs := by
  have h : ∀ ys, combine w ys = BitVec.ofInt w (dotZ ys) := by
    intro ys
    induction ys with
    | nil => simp [combine,dotZ]
    | cons t ys ih =>
      rcases t with ⟨n,k⟩
      change combine w ((n,k)::ys) = BitVec.ofInt w (n*k+dotZ ys)
      rw [combine,ih,BitVec.ofInt_add]
  rw [h,BitVec.toInt_ofInt_eq_self hw lo hi]

/-- Runtime pricing may change the winner. A checked inventory suffices for
    arbitrary nonnegative preparation and repeated-execution prices. -/
theorem automatic {α : Type} (prep runCost : α → Nat) (uses : Nat)
    (eval : α → List Int) (expected : List Int) (head : α) (tail : List α)
    (valid : ∀ x ∈ head :: tail, eval x = expected) :
    eval (Planning.cheapest (fun x => prep x + uses*runCost x) head tail) = expected :=
  Planning.selection_preserves _ (fun x => eval x = expected) head tail valid

end Portable.Certification.Radix

namespace Portable.Certification.Radix.Two
structure Row where
  a : Int
  b : Int
  c : Int
  d : Int

def linear (xs : List Row) (r : Int) : Terms :=
  xs.map fun t => (t.a + r*t.b, t.c + r*t.d)
def upper (xs : List Row) : Terms := xs.map fun t => (t.b,t.d)
def join (r lo top total : Int) := lo + r*(total - lo - top) + r*r*top

theorem three (xs : List Row) (r : Int) :
    dotZ (linear xs r) =
      join r (dotZ (linear xs 0)) (dotZ (upper xs)) (dotZ (linear xs 1)) := by
  induction xs with
  | nil => simp [dotZ, linear, upper, join]
  | cons t ts ih =>
    simp only [dotZ, linear, upper, join, List.map_cons, List.sum_cons] at *
    grind

theorem three_machine (xs : List Row) (r : Int) {w u a b : Nat}
    (hw : 0 < w) (hu : 0 < u)
    (low : Fits w a a (linear xs 0)) (high : Fits u b b (upper xs))
    (both : Fits w (a+b) (a+b) (linear xs 1)) :
    join r (machine w (linear xs 0)).toInt (machine u (upper xs)).toInt
      (machine w (linear xs 1)).toInt = dotZ (linear xs r) := by
  rw [exact_dot hw low, exact_dot hu high, exact_dot hw both]
  exact (three xs r).symm

theorem combined_fits (xs : List Row) {w a b : Nat}
    (low : Fits w a a (linear xs 0)) {u : Nat} (high : Fits u b b (upper xs))
    (cap : xs.length * ((a+b)*(a+b)) ≤ bound w) :
    Fits w (a+b) (a+b) (linear xs 1) := by
  refine ⟨?_, by simpa [linear] using cap⟩
  intro p hp
  obtain ⟨t,ht,rfl⟩ := List.mem_map.mp hp
  have l := low.1 (t.a + 0*t.b, t.c + 0*t.d) (List.mem_map.mpr ⟨t,ht,rfl⟩)
  have h := high.1 (t.b,t.d) (List.mem_map.mpr ⟨t,ht,rfl⟩)
  simp at l h ⊢
  exact ⟨Nat.le_trans (Int.natAbs_add_le _ _) (Nat.add_le_add l.1 h.1),
         Nat.le_trans (Int.natAbs_add_le _ _) (Nat.add_le_add l.2 h.2)⟩

def crossA (xs : List Row) : Terms := xs.map fun t => (t.a, t.d)
def crossB (xs : List Row) : Terms := xs.map fun t => (t.b, t.c)
theorem cross_formula (xs : List Row) :
    dotZ (linear xs 1) - dotZ (linear xs 0) =
    dotZ (crossA xs) + dotZ (crossB xs) + dotZ (upper xs) := by
  induction xs with
  | nil => simp [linear,crossA,crossB,upper,dotZ]
  | cons t ts ih =>
    simp only [linear,crossA,crossB,upper,dotZ,List.map_cons,List.sum_cons] at *
    grind

theorem subtraction_safe (xs : List Row) {w u a b : Nat}
    (low : Fits w a a (linear xs 0)) (high : Fits u b b (upper xs))
    (cap : xs.length * ((a+b)*(a+b)) ≤ bound w) :
    let delta := dotZ (linear xs 1) - dotZ (linear xs 0)
    delta.natAbs ≤ bound w ∧ (delta - dotZ (upper xs)).natAbs ≤ bound w := by
  have hl : ∀ t ∈ xs, t.a.natAbs ≤ a ∧ t.c.natAbs ≤ a := by
    intro t ht
    simpa using low.1 (t.a + 0*t.b, t.c + 0*t.d) (List.mem_map.mpr ⟨t,ht,rfl⟩)
  have hh : ∀ t ∈ xs, t.b.natAbs ≤ b ∧ t.d.natAbs ≤ b :=
    fun t ht => high.1 _ (List.mem_map.mpr ⟨t,ht,rfl⟩)
  have x := magnitude (crossA xs) a b (by
    intro p hp
    obtain ⟨t,ht,rfl⟩ := List.mem_map.mp hp
    exact ⟨(hl t ht).1,(hh t ht).2⟩)
  have y := magnitude (crossB xs) b a (by
    intro p hp
    obtain ⟨t,ht,rfl⟩ := List.mem_map.mp hp
    exact ⟨(hh t ht).1,(hl t ht).2⟩)
  have z := magnitude (upper xs) b b high.1
  have xy := Nat.le_trans (Int.natAbs_add_le _ _) (Nat.add_le_add x y)
  have xyz := Nat.le_trans (Int.natAbs_add_le _ _) (Nat.add_le_add xy z)
  simp only [crossA,crossB,upper,List.length_map] at xy xyz
  have id : xs.length*((a+b)*(a+b)) =
      xs.length*(a*b)+xs.length*(b*a)+xs.length*(b*b)+xs.length*(a*a) := by grind
  rw [id] at cap
  simp only [cross_formula, Int.add_sub_cancel, crossA,crossB,upper]
  omega

abbrev Triple := Rat × Rat × Rat
def mix (p q : Triple) (x y : Rat) : Triple :=
  (x*p.1 + y*q.1, x*p.2.1 + y*q.2.1, x*p.2.2 + y*q.2.2)
def volume (a b c : Triple) :=
  a.1*(b.2.1*c.2.2 - b.2.2*c.2.1) -
  a.2.1*(b.1*c.2.2 - b.2.2*c.1) +
  a.2.2*(b.1*c.2.1 - b.2.1*c.1)

set_option maxHeartbeats 1000000 in
theorem two_vectors (p q : Triple) (a b c d e f : Rat) :
    volume (mix p q a b) (mix p q c d) (mix p q e f) = 0 := by
  simp only [volume, mix]
  grind

def coeffs (a b c d : Rat) : Triple := (a*c, a*d+b*c, b*d)
theorem two_insufficient (p q : Triple) (x y : Rat → Rat → Rat → Rat → Rat) :
    ¬ (∀ a b c d, mix p q (x a b c d) (y a b c d) = coeffs a b c d) := by
  intro h
  have hv := two_vectors p q (x 1 0 1 0) (y 1 0 1 0) (x 1 0 0 1) (y 1 0 0 1)
    (x 0 1 0 1) (y 0 1 0 1)
  rw [h, h, h] at hv
  have nonzero : volume (coeffs 1 0 1 0) (coeffs 1 0 0 1) (coeffs 0 1 0 1) ≠ 0 := by
    simp only [volume, coeffs]
    grind
  exact nonzero hv

end Portable.Certification.Radix.Two
