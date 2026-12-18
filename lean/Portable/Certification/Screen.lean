import Portable.Binary32
import Portable.Rounding
import Portable.Certification.Moments

/-! An executable postcondition for floating moment reductions.

The producer is arbitrary. Its two binary64 endpoint words, its binary32
answer and its branch flag are evidence, never hypotheses about a reduction.
All comparisons below are integer comparisons in common units.
-/
namespace Portable.Certification.Screen

/-- The first excluded word also names the virtual successor 2^128. -/
abbrev limit32 : Nat := 0x7f800000

/-- Positive binary32 lattice in units of 2^-149, extended through overflow. -/
def grid (u : Nat) : Nat :=
  let e := u / 2^23
  let f := u % 2^23
  if e = 0 then f else (2^23 + f) * 2^(e - 1)

theorem grid_decode (u : Nat) (h : u ≤ limit32) : (grid u : Int) = units32 u := by
  have h₁ : u < 2^31 := by unfold limit32 at h; omega
  have h₂ : u / 2^23 < 256 := by omega
  simp [units32, grid, h₁, Nat.mod_eq_of_lt h₂]

set_option exponentiation.threshold 300 in
theorem virtual_successor : grid limit32 = 2^277 := by decide

theorem grid_strict {a b : Nat} (h : a < b) : grid a < grid b := by
  unfold grid
  dsimp only
  have ordered := Nat.div_le_div_right (c := 2^23) (Nat.le_of_lt h)
  by_cases same : a / 2^23 = b / 2^23
  · rw [same]
    have frac : a % 2^23 < b % 2^23 := by omega
    split
    · exact frac
    · exact Nat.mul_lt_mul_of_pos_right (Nat.add_lt_add_left frac _) (Nat.pow_pos (by decide))
  have positive : b / 2^23 ≠ 0 := by omega
  rw [ite_eq_right positive]
  have bound : 2^23 * 2^(a / 2^23) ≤ (2^23 + b % 2^23) * 2^(b / 2^23 - 1) :=
    Nat.mul_le_mul (Nat.le_add_right ..) (Nat.pow_le_pow_right (by decide) (by omega))
  apply Nat.lt_of_lt_of_le _ bound
  split
  · rename_i hzero
    rw [hzero, Nat.pow_zero, Nat.mul_one]
    exact Nat.mod_lt _ (by decide)
  · rename_i hpos
    calc
      _ < (2^23 * 2) * 2^(a / 2^23 - 1) :=
        Nat.mul_lt_mul_of_pos_right (by omega) (Nat.pow_pos (by decide))
      _ = _ := by
        have hs : Nat.succ (a / 2^23 - 1) = a / 2^23 := by omega
        rw [Nat.mul_assoc, Nat.mul_comm 2 _, ← Nat.pow_succ, hs]



/-- Compare twice the target with the sum of two scaled neighbors.
Equality belongs to an even low bit. Zero has no lower neighbor. -/
def cell (x b k : Nat) : Bool :=
  decide (k < limit32 ∧
    (k = 0 ∨ b*grid (k-1) + b*grid k < 2*x ∨
       (b*grid (k-1) + b*grid k = 2*x ∧ k%2 = 0)) ∧
    (2*x < b*grid k + b*grid (k+1) ∨
       (2*x = b*grid k + b*grid (k+1) ∧ k%2 = 0)))

theorem cell_between {l x h b k : Nat} (left : l ≤ x) (right : x ≤ h)
    (lo : cell l b k = true) (hi : cell h b k = true) : cell x b k = true := by
  simp only [cell, decide_eq_true_eq] at *
  omega

/-- This global specification compares distances with *every* competing
code, including the virtual successor. An equal rival must be odd. -/
def error (x b k : Nat) : Nat := ((x : Int) - (↑(b*grid k) : Int)).natAbs

def NearestEven (x b k : Nat) : Prop :=
  k < limit32 ∧ ∀ j ≤ limit32, j ≠ k →
    error x b k < error x b j ∨
    (error x b k = error x b j ∧ k%2 = 0 ∧ j%2 = 1)

theorem global_nearest {x b k : Nat} (pos : 0 < b) (hc : cell x b k = true) :
    NearestEven x b k := by
  simp only [cell, decide_eq_true_eq] at hc
  refine ⟨hc.1, ?_⟩
  intro j _ different
  have inc : ∀ {a c : Nat}, a < c → b*grid a < b*grid c :=
    fun h => Nat.mul_lt_mul_of_pos_left (grid_strict h) pos
  unfold error
  rcases Nat.lt_or_gt_of_ne different with hj | hj
  · have closer := inc hj
    by_cases adj : j = k-1
    · subst j; omega
    · have := inc (show j < k-1 by omega)
      omega
  · have closer := inc hj
    by_cases adj : j = k+1
    · subst j; omega
    · have := inc (show k+1 < j by omega)
      omega

theorem unique {x b k j : Nat} (a : NearestEven x b k) (c : NearestEven x b j) :
    k = j := by
  apply Classical.byContradiction
  intro h
  have := a.2 j (Nat.le_of_lt c.1) (Ne.symm h)
  have := c.2 k (Nat.le_of_lt a.1) h
  omega

/-- A moment is n/d multiples of 2^-298. Lift everything into units
of 2^-1074/d. A binary32 step thus spans 2^925*d of these units. -/
structure Trace where
  lo : Nat
  hi : Nat
  word : Nat
  branch : Nat

def traceOK (n : Int) (d : Nat) (t : Trace) : Bool :=
  let x := n.toNat * 2^776
  let b := d * 2^925
  decide (0 ≤ n ∧ 0 < d) &&
  if t.branch = 0 then cell x b t.word
  else
    let l := units64 t.lo * d
    let h := units64 t.hi * d
    decide (t.branch = 1 ∧ t.lo < 0x7ff0000000000000 ∧ t.hi < 0x7ff0000000000000) &&
    decide (l ≤ x ∧ x ≤ h) && cell l b t.word && cell h b t.word

def Sound (n : Int) (d : Nat) (t : Trace) : Prop :=
  0 ≤ n ∧ 0 < d ∧ NearestEven (n.toNat * 2^776) (d * 2^925) t.word ∧
  (t.branch = 0 ∨
   (t.branch = 1 ∧ t.lo < 0x7ff0000000000000 ∧ t.hi < 0x7ff0000000000000 ∧
    units64 t.lo * d ≤ n.toNat * 2^776 ∧ n.toNat * 2^776 ≤ units64 t.hi * d ∧
    NearestEven (units64 t.lo*d) (d*2^925) t.word ∧
    NearestEven (units64 t.hi*d) (d*2^925) t.word))

set_option exponentiation.threshold 1000 in
theorem trace_sound {n : Int} {d : Nat} {t : Trace} (ok : traceOK n d t = true) :
    Sound n d t := by
  simp only [traceOK, Bool.and_eq_true, decide_eq_true_eq] at ok
  have pos := Nat.mul_pos ok.1.2 (show 0 < 2^925 from Nat.pow_pos (by decide))
  refine ⟨ok.1.1, ok.1.2, ?_⟩
  have proof := ok.2
  split at proof
  · rename_i h
    exact ⟨global_nearest pos proof, Or.inl h⟩
  · simp only [Bool.and_eq_true, decide_eq_true_eq] at proof
    obtain ⟨⟨⟨⟨br, lo, hi⟩, left, right⟩, a⟩, c⟩ := proof
    exact ⟨global_nearest pos (cell_between left right a c),
      Or.inr ⟨br, lo, hi, left, right, global_nearest pos a, global_nearest pos c⟩⟩

/-- Each input row is read in source order. In distance mode subtract
before squaring. In variance mode retain the original numerator. -/
def numerator (dist : Bool) (xs : List Int) : Int :=
  let q := (xs.map fun x => x*x).sum
  if dist then q else (xs.length : Int)*q - xs.sum*xs.sum

def divisor (dist : Bool) (width : Nat) : Nat :=
  if dist then 1 else width*width

def checkRow (dist : Bool) (xs : List Int) (t : Trace) : Bool :=
  let (s,q) := xs.foldl (fun a x => (a.1+x, a.2+x*x)) (0,0)
  traceOK (if dist then q else (xs.length : Int)*q - s*s) (divisor dist xs.length) t

theorem row_sound {dist : Bool} {xs : List Int} {t : Trace}
    (ok : checkRow dist xs t = true) :
    Sound (numerator dist xs) (divisor dist xs.length) t := by
  simp only [checkRow, Prepared.fold_moments, Int.zero_add] at ok
  exact trace_sound ok

/-- Restore the exact rational value named by the certified integer pair. -/
def value (dist : Bool) (xs : List Int) (s : Rat) : Rat :=
  (numerator dist xs : Rat) / ((divisor dist xs.length : Rat) * (s*s))

theorem variance_value (xs : List Int) (s : Rat) (hs : s ≠ 0) (hx : xs ≠ []) :
    Portable.Rational.populationVariance ((xs.map fun (x : Int) => (x : Rat)/s).map some) =
      some (value false xs s) := by
  rw [Prepared.shared_variance xs s hs hx]
  simp only [value, numerator, divisor, Bool.false_eq_true, ite_false, Rat.intCast_sub,
    Rat.intCast_mul, Rat.intCast_natCast, Rat.natCast_mul]
  grind

theorem distance_value (xs : List Int) (s : Rat) (hs : s ≠ 0) :
    (xs.map fun (x : Int) => ((x : Rat)/s)^2).sum = value true xs s := by
  have cancel := Rat.mul_inv_cancel s hs
  have nz : s*s ≠ 0 := by intro h; grind
  have inv : (s*s)⁻¹ = s⁻¹*s⁻¹ := by
    have := Rat.mul_inv_cancel (s*s) nz
    grind
  simp only [value, numerator, divisor, ite_true, show ((1 : Nat) : Rat) = 1 by rfl, Rat.one_mul]
  induction xs with
  | nil => simp [Rat.div_def]
  | cons a xs ih =>
    simp only [List.map_cons, List.sum_cons, Rat.intCast_add, Rat.intCast_mul, ih]
    simp only [Rat.div_def, Rat.pow_succ, Rat.pow_zero, inv]
    grind

/-! VSC2 little-endian format. Header is magic, opcode, rows, width, each
a uint32. One or two row-major binary32 matrices precede four arrays of
lower bounds, upper bounds, outputs and flags. Exact length is mandatory.
A short read returns zero. The shape guard rejects incomplete packets.
-/
def byte (a : ByteArray) (p : Nat) : Nat := (a[p]?.getD 0).toNat

def u32 (a : ByteArray) (p : Nat) : Nat :=
  byte a p + 256*byte a (p+1) + 65536*byte a (p+2) + 16777216*byte a (p+3)

def u64 (a : ByteArray) (p : Nat) : Nat :=
  u32 a p + 2^32*u32 a (p+4)

def rows (a : ByteArray) := u32 a 8
def width (a : ByteArray) := u32 a 12
def dist (a : ByteArray) := u32 a 4 == 1
def spanBytes (a : ByteArray) := 4 * rows a * width a
def start (a : ByteArray) := 16 + (if dist a then 2 else 1) * spanBytes a

def shape (a : ByteArray) : Prop :=
  a.size ≥ 16 ∧ u32 a 0 = 0x32435356 ∧ u32 a 4 ≤ 1 ∧
  0 < rows a ∧ 0 < width a ∧ a.size = start a + 21*rows a

instance (a : ByteArray) : Decidable (shape a) := by unfold shape; infer_instance

def traceAt (a : ByteArray) (i : Nat) : Trace :=
  let p := start a
  let m := rows a
  ⟨u64 a (p+8*i), u64 a (p+8*m+8*i), u32 a (p+16*m+4*i), byte a (p+20*m+i)⟩

def pairs (a : ByteArray) (i : Nat) : List (Nat × Nat) :=
  let w := width a
  let offset := 16+4*i*w
  let shift := spanBytes a
  let two := dist a
  (List.range w).map fun j =>
    let p := offset+4*j
    (u32 a p, if two then u32 a (p+shift) else 0)

def finite (u : Nat) : Bool := decide (u < 2^32 ∧ (u / 2^23) % 256 ≠ 255)

theorem source_decode {u : Nat} (ok : finite u = true) :
    Exact.decodeWord u = some (Rat.divInt (units32 u) (2^149)) := by
  simp only [finite, decide_eq_true_eq] at ok
  simp [Exact.decodeWord, ok.1, ok.2, guard]

def coordinates (a : ByteArray) (i : Nat) : List Int :=
  (pairs a i).map fun p => units32 p.1 - units32 p.2

theorem width_eq (a : ByteArray) (i : Nat) : (coordinates a i).length = width a := by
  simp [coordinates, pairs]

def validRow (a : ByteArray) (i : Nat) : Bool :=
  let ws := pairs a i
  ws.all (fun p => finite p.1 && finite p.2) &&
    checkRow (dist a) (ws.map fun p => units32 p.1 - units32 p.2) (traceAt a i)

def verify (a : ByteArray) : Bool :=
  decide (shape a) && (List.range (rows a)).all (validRow a)

/-- The only success criterion of the executable. No assumptions on the
order, accuracy, rounding mode, or even the honesty of the producer. -/
theorem packet_sound {a : ByteArray} (ok : verify a = true) :
    shape a ∧ ∀ i < rows a,
    (∀ p ∈ pairs a i, finite p.1 = true ∧ finite p.2 = true) ∧
    Sound (numerator (dist a) (coordinates a i)) (divisor (dist a) (width a)) (traceAt a i) := by
  simp only [verify, Bool.and_eq_true, decide_eq_true_eq, List.all_eq_true, List.mem_range] at ok
  refine ⟨ok.1, ?_⟩
  intro i hi
  have r := ok.2 i hi
  simp only [validRow, Bool.and_eq_true, List.all_eq_true] at r
  refine ⟨r.1, ?_⟩
  rw [← width_eq a i]
  exact row_sound r.2

/-- Even when the endpoint bits or the chosen branch change, verified
executions of the same mathematical row have identical output bits. -/
theorem stable {a b : ByteArray} {i j : Nat}
    (ha : verify a = true) (hb : verify b = true) (ia : i < rows a) (jb : j < rows b)
    (mode : dist a = dist b) (equal : coordinates a i = coordinates b j) :
    (traceAt a i).word = (traceAt b j).word := by
  have hw : width a = width b := by rw [← width_eq a i, equal, width_eq]
  have left := ((packet_sound ha).2 i ia).2.2.2.1
  have right := ((packet_sound hb).2 j jb).2.2.2.1
  rw [mode, equal, hw] at left
  exact unique left right

/-- Numerator of the absolute error after clearing the common positive
denominator d * 2^298. The grid includes the virtual overflow neighbor. -/
def miss (n : Int) (d k : Nat) : Nat :=
  (n - (d : Int) * 2^149 * units32 k).natAbs

set_option exponentiation.threshold 1100 in
theorem clear_scale (n : Int) (d k : Nat) (hn : 0 ≤ n) (hk : k ≤ limit32) :
    error (n.toNat * 2^776) (d * 2^925) k = 2^776 * miss n d k := by
  have ex : (2 : Nat)^925 = 2^776 * 2^149 := by rw [← Nat.pow_add]
  have he : ((n.toNat * 2^776 : Nat) : Int) - ((d * 2^925 * grid k : Nat) : Int) =
      ((2^776 : Nat) : Int) * (n - (d : Int) * 2^149 * units32 k) := by
    rw [ex]
    simp only [Int.natCast_mul, Int.toNat_of_nonneg hn, grid_decode k hk]
    have coe : ((2^149 : Nat) : Int) = 2^149 := by decide
    rw [coe]
    grind
  unfold error miss
  rw [he, Int.natAbs_mul, Int.natAbs_natCast]

set_option exponentiation.threshold 1100 in
/-- Interpret the global comparison directly against the source moment,
independent of both binary64 endpoints and the execution strategy. -/
theorem word_correct {n : Int} {d : Nat} {t : Trace} (cert : Sound n d t) :
    t.word < limit32 ∧ ∀ j ≤ limit32, j ≠ t.word →
      miss n d t.word < miss n d j ∨
      (miss n d t.word = miss n d j ∧ t.word%2 = 0 ∧ j%2 = 1) := by
  have h := cert.2.2.1
  refine ⟨h.1, ?_⟩
  intro j hj diff
  have v := h.2 j hj diff
  rw [clear_scale n d t.word cert.1 (Nat.le_of_lt h.1), clear_scale n d j cert.1 hj] at v
  rcases v with l | ⟨e, tie⟩
  · exact Or.inl (Nat.lt_of_mul_lt_mul_left l)
  · exact Or.inr ⟨Nat.eq_of_mul_eq_mul_left (Nat.pow_pos (by decide)) e, tie⟩

theorem packet_rounding {a : ByteArray} (ok : verify a = true) (i : Nat) (hi : i < rows a) :
    let n := numerator (dist a) (coordinates a i)
    let d := divisor (dist a) (width a)
    let k := (traceAt a i).word
    k < limit32 ∧ ∀ j ≤ limit32, j ≠ k →
      miss n d k < miss n d j ∨ (miss n d k = miss n d j ∧ k%2 = 0 ∧ j%2 = 1) :=
  word_correct (((packet_sound ok).2 i hi).2)

end Portable.Certification.Screen
