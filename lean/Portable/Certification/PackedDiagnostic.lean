import Portable.Certification.Radix

/-! Packed diagnostics. The model uses arbitrary integer numerators, a common
positive scale, arbitrary lists of coefficients and any group predicate.
A source occurrence may carry its own index, so repeated values are allowed.
The native ABI, compiler and snapshot admission are outside this model. -/
namespace Portable.Certification.PackedDiagnostic
open Portable.Certification.Prepared Portable.Certification.Accumulation Portable.Certification.Radix

def read (d : Rat) (x : Int) : Rat := (x : Rat) / d

theorem order (x y : Int) {d : Rat} (hd : 0 < d) :
    read d x < read d y ↔ x < y := by
  simp only [read, Rat.div_def, Rat.mul_lt_mul_right (Rat.inv_pos.mpr hd),
    Rat.intCast_lt_intCast]

theorem ties (x y : Int) {d : Rat} (hd : 0 < d) :
    read d x = read d y ↔ x = y := by
  have a := order x y hd
  have b := order y x hd
  grind

theorem decisions (x : Int) {d : Rat} (hd : 0 < d) :
    (read d x < 0 ↔ x < 0) ∧ (read d x = 0 ↔ x = 0) := by
  simpa [read,Rat.div_def] using And.intro (order x 0 hd) (ties x 0 hd)

theorem stable_order (x y : Int) (i j : Nat) {d : Rat} (hd : 0 < d) :
    (read d x < read d y ∨ read d x = read d y ∧ i < j) ↔
     x < y ∨ x = y ∧ i < j := by rw [order x y hd, ties x y hd]

/-- An arbitrary gathered row of (coefficient, numerator) pairs. -/
theorem linear (xs : Terms) (d k : Rat) :
    read (d*k) (dotZ xs) =
      (xs.map fun t => (t.1 : Rat) * read d t.2).sum / k := by
  induction xs with
  | nil => simp [read, dotZ, Rat.div_def]
  | cons t ts ih =>
    simp only [dotZ, read, List.map_cons, List.sum_cons, Rat.intCast_add,
      Rat.intCast_mul, Rat.div_def, Rat.inv_mul_rev] at *
    grind

theorem projection (xs : Terms) (d k : Rat) (w : Nat) (hw : 0 < w)
    (lo : -(2^(w-1) : Int) ≤ dotZ xs) (hi : dotZ xs < (2:Int)^(w-1)) :
    read (d*k) (combine w xs).toInt =
      (xs.map fun t => (t.1 : Rat) * read d t.2).sum / k := by
  rw [packed w xs hw lo hi, linear]

/-- A single lemma for eligible, negative, tied, sum and sum-of-squares.
    The key determines exclusion, even if two numerators coincide. -/
theorem complement {α : Type} (xs : List α) (drop : α → Bool) (f : α → Int) :
    (xs.map f).sum - ((xs.filter drop).map f).sum =
      ((xs.filter fun x => !drop x).map f).sum := by
  induction xs with
  | nil => simp
  | cons x xs ih =>
    cases h : drop x <;> simp [h] <;> omega

def squares (xs : List Int) := (xs.map fun x => x*x).sum

theorem moments (xs : List Int) (d : Rat) :
    (xs.map (read d)).sum = read d xs.sum ∧
    (xs.map fun x => read d x * read d x).sum = read (d*d) (squares xs) := by
  induction xs with
  | nil => simp [squares,read,Rat.div_def]
  | cons x xs ih =>
    simp only [List.map_cons,List.sum_cons,ih.1,ih.2]
    simp only [squares,List.map_cons,List.sum_cons,read,Rat.div_def,
      Rat.intCast_add,Rat.intCast_mul,Rat.inv_mul_rev]
    constructor <;> grind

theorem mean (xs : List Int) (d : Rat) :
    read ((xs.length : Rat)*d) xs.sum =
      (xs.map (read d)).sum / (xs.length : Rat) := by
  rw [(moments xs d).1]
  simp only [read,Rat.div_def,Rat.inv_mul_rev]
  grind

/-- Two group means can have different row counts. Multiply the two row
denominators once, retaining the original paired coordinates. -/
theorem scaled_dot (xs : Terms) (d e : Rat) :
    read (d * e) (dotZ xs) =
      (xs.map fun p => read d p.1 * read e p.2).sum := by
  induction xs with
  | nil => simp [dotZ, read, Rat.div_def]
  | cons p xs ih =>
    simp only [dotZ, read, List.map_cons, List.sum_cons, Rat.intCast_add,
      Rat.intCast_mul, Rat.div_def, Rat.inv_mul_rev] at *
    grind

/-- Cross-multiply before subtraction. Nonzero denominators are mandatory
here, since a collapsed denominator would also erase the other operand. -/
theorem scaled_distance (xs : Terms) (d e : Int) (hd : 0 < d) (he : 0 < e) :
    let scale := (d : Rat) * e
    read (scale * scale) (squares (xs.map fun p => p.1 * e - p.2 * d)) =
      (xs.map fun p => (read d p.1 - read e p.2)^2).sum := by
  intro scale
  have nz₁ : (d : Rat) ≠ 0 := by simp; omega
  have nz₂ : (e : Rat) ≠ 0 := by simp; omega
  have diff (x y : Int) : read scale (x * e - y * d) = read d x - read e y := by
    have c₁ := Rat.mul_inv_cancel _ nz₁
    have c₂ := Rat.mul_inv_cancel _ nz₂
    simp only [scale, read, Rat.intCast_sub, Rat.intCast_mul, Rat.div_def, Rat.inv_mul_rev]
    grind
  rw [← (moments _ scale).2, List.map_map]
  simp only [Function.comp_def, diff, Rat.pow_succ, Rat.pow_zero, Rat.one_mul]

/-- The graph planner counts a visit once, even when several fields share it.
Prices are estimates of work, independent of the accepted numeric result. -/
structure GraphWork where
  visits : Nat
  fractions : Nat
  integers : Nat
  columns : Nat
  launches : Nat

def GraphWork.price (w : GraphWork) : Nat :=
  w.visits + 8 * w.fractions + w.integers + w.columns + 256 * w.launches

/-- Selection among already admitted implementations preserves the complete
ordered answer (including failures). The first candidate wins a price tie. -/
theorem graph_selection {Plan Error : Type} (work : Plan → GraphWork)
    (run : Plan → List (String × Except Error Rat))
    (reference : Plan) (alternatives : List Plan)
    (admitted : ∀ p ∈ alternatives, run p = run reference) :
    let price := fun p => (work p).price
    let best := Planning.cheapest price reference alternatives
    run best = run reference ∧
    ∃ before after, reference :: alternatives = before ++ best :: after ∧
      (∀ p ∈ before, price best < price p) ∧ (∀ p ∈ after, price best ≤ price p) := by
  intro price best
  refine ⟨?_, Planning.first_minimum price reference alternatives⟩
  apply Planning.selection_preserves price (fun p => run p = run reference)
  intro p hp
  rcases List.mem_cons.mp hp with rfl | rest
  · rfl
  · exact admitted p rest

theorem variance (xs : List Int) (d : Rat) (n : Int) (hn : 0 < (n : Rat)) :
    read (((n : Rat)*d)*((n : Rat)*d)) (n*squares xs - xs.sum*xs.sum) =
      (xs.map fun x => read d x * read d x).sum / (n : Rat) -
      ((xs.map (read d)).sum / (n : Rat)) * ((xs.map (read d)).sum / (n : Rat)) := by
  rw [(moments xs d).2, (moments xs d).1]
  have nonzero : (n : Rat) ≠ 0 := by grind
  have cancel := Rat.mul_inv_cancel _ nonzero
  simp only [read,Rat.div_def,Rat.inv_mul_rev,Rat.intCast_sub,Rat.intCast_mul]
  grind

/-- Empty groups are represented by an absent summary, never an invented zero. -/
def summary (n neg : Nat) (s : Int) (d : Rat) : Option (Rat × Rat) :=
  if n = 0 then none else some (read ((n : Rat)*d) s, (neg : Rat) / n)

theorem report (xs : List Int) {d : Rat} (hd : 0 < d) :
    summary xs.length (xs.filter fun x => decide (x < 0)).length xs.sum d =
    if xs.length = 0 then none else
      some ((xs.map (read d)).sum / (xs.length : Rat),
        (((xs.filter fun x => decide (read d x < 0)).length : Rat) / xs.length)) := by
  simp [summary, mean, (decisions _ hd).1]

/-- Sum of absolute coefficients times the largest magnitude suffices,
    including mixed signs, repeated references and cancellation. -/
def mass (xs : Terms) := (xs.map fun p => p.1.natAbs).sum

theorem envelope (xs : Terms) (b : Nat) (hb : ∀ p ∈ xs, p.2.natAbs ≤ b) :
    (dotZ xs).natAbs ≤ mass xs * b := by
  induction xs with
  | nil => simp [mass,dotZ]
  | cons p xs ih =>
    have head := hb p (by simp)
    have tail := ih (fun q h => hb q (List.mem_cons_of_mem p h))
    change (p.1*p.2 + dotZ xs).natAbs ≤ (p.1.natAbs + mass xs) * b
    rw [Nat.add_mul]
    apply Nat.le_trans (Int.natAbs_add_le _ _)
    rw [Int.natAbs_mul]
    exact Nat.add_le_add (Nat.mul_le_mul_left _ head) tail

theorem bounded_projection (xs : Terms) (b w : Nat)
    (hb : ∀ p ∈ xs, p.2.natAbs ≤ b) (hw : 0 < w) (h : mass xs * b < 2^(w-1)) :
    (combine w xs).toInt = dotZ xs := by
  have ht := Nat.lt_of_le_of_lt (envelope xs b hb) h
  have hi : (dotZ xs).natAbs < (2:Int)^(w-1) := by
    exact_mod_cast ht
  exact packed w xs hw (by omega) (by omega)

theorem sum_bound (xs : List Int) (b : Nat) (hb : ∀ p ∈ xs, p.natAbs ≤ b) :
    xs.sum.natAbs ≤ xs.length * b := by
  induction xs with
  | nil => simp
  | cons x xs ih =>
    have h := ih (fun q h => hb q (List.mem_cons_of_mem x h))
    rw [List.sum_cons,List.length_cons,Nat.succ_mul,Nat.add_comm]
    exact Nat.le_trans (Int.natAbs_add_le _ _) (Nat.add_le_add (hb x (by simp)) h)

def centered (xs : List Int) := (xs.length:Int)*squares xs - xs.sum*xs.sum

theorem centered_bound (xs : List Int) (b : Nat) (hb : ∀ p ∈ xs, p.natAbs ≤ b) :
    (centered xs).natAbs ≤ 2 * (xs.length*b) * (xs.length*b) := by
  have hs := sum_bound xs b hb
  have hq : (squares xs).natAbs ≤ xs.length * (b*b) := by
    unfold squares
    have h := sum_bound (xs.map fun x => x*x) (b*b) (by
      intro y hy
      obtain ⟨x,hx,rfl⟩ := List.mem_map.mp hy
      rw [Int.natAbs_mul]
      exact Nat.mul_le_mul (hb x hx) (hb x hx))
    simpa using h
  unfold centered
  apply Nat.le_trans (Int.natAbs_sub_le _ _)
  rw [Int.natAbs_mul, Int.natAbs_mul, Int.natAbs_natCast]
  exact Nat.le_trans (Nat.add_le_add (Nat.mul_le_mul_left _ hq) (Nat.mul_le_mul hs hs)) (by
    apply Nat.le_of_eq
    grind)

theorem store (z : Int) (w : Nat) (hw : 0 < w) (hz : z.natAbs < 2^(w-1)) :
    (BitVec.ofInt w z).toInt = z := by
  have h : z.natAbs < (2:Int)^(w-1) := by exact_mod_cast hz
  exact BitVec.toInt_ofInt_eq_self hw (by omega) (by omega)

theorem stored_stats (xs : List Int) (b w : Nat) (hb : ∀ p ∈ xs, p.natAbs ≤ b)
    (hw : 0 < w) (hs : xs.length*b < 2^(w-1)) :
    (BitVec.ofInt w xs.sum).toInt = xs.sum ∧
      (BitVec.ofInt (2*w) (centered xs)).toInt = centered xs := by
  constructor
  · exact store _ _ hw (Nat.lt_of_le_of_lt (sum_bound xs b hb) hs)
  · apply store _ _ (by omega)
    apply Nat.lt_of_le_of_lt (centered_bound xs b hb)
    have hm := Nat.mul_self_lt_mul_self hs
    rw [Nat.mul_assoc, show 2*w-1 = 1+((w-1)+(w-1)) by omega,
      Nat.pow_add, Nat.pow_one, Nat.pow_add]
    exact Nat.mul_lt_mul_of_pos_left hm (by decide)

/-- If a signed source uses t+1 bits and the count is below 2^k, then k
    additional bits suffice for the sum. In the CPU layout k is 64. -/
theorem extend (xs : List Int) (t k : Nat)
    (hb : ∀ p ∈ xs, p.natAbs ≤ 2^t) (hl : xs.length < 2^k) :
    (BitVec.ofInt (t+k+1) xs.sum).toInt = xs.sum ∧
      (BitVec.ofInt (2*(t+k+1)) (centered xs)).toInt = centered xs := by
  apply stored_stats xs (2^t) _ hb (by omega)
  rw [Nat.add_sub_cancel, Nat.add_comm t k, Nat.pow_add]
  exact Nat.mul_lt_mul_of_pos_right hl (Nat.pow_pos (by decide))

/-- Reuse assumes a trusted admission and an immutable private plan. The token
    includes the authorized worker and the dynamic session. Each request is fresh. -/
def guarded {K Q V : Type} [DecidableEq K] (saved before after : K)
    (live : Bool) (run : Q → V) (q : Q) : Option V :=
  if live && decide (saved = before) && decide (saved = after)
  then some (run q) else none

theorem reuse {K Q V : Type} [DecidableEq K] (saved before after : K)
    (live : Bool) (run spec : Q → V) (admitted : ∀ q, run q = spec q) (q : Q) (v : V) :
    guarded saved before after live run q = some v ↔
      live = true ∧ saved = before ∧ saved = after ∧ spec q = v := by
  unfold guarded
  split <;> simp_all [and_assoc] <;> grind

/-- Distinct signed leading words decide the order for any lower 64 bits. -/
theorem high_order (a b lo hi : Int) (h : a < b)
    (ll : 0 ≤ hi) (ul : lo < 2^64) :
    a * 2^64 + lo < b * 2^64 + hi := by
  omega

end Portable.Certification.PackedDiagnostic
