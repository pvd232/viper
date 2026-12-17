import Std

/-!
A final-rounding certificate for exact rational trees. "small a e" means |a| ≤ e.
The trace supplies local arithmetic facts (for example an FMA error bound).
The proofs propagate those facts through any tree, including failed divisions.
No floating-point operation or native binary is assumed to be verified by Lean.
-/
namespace Portable.Certification.AdaptivePrecision
def small (a e : Rat) : Prop := -e ≤ a ∧ a ≤ e

theorem small.plus {a b e f : Rat} (ha : small a e) (hb : small b f) :
    small (a+b) (e+f) := by unfold small at *; grind

theorem small.flip {a e : Rat} (ha : small a e) : small (-a) e := by
  unfold small at *; grind

theorem small.widen {a e f : Rat} (ha : small a e) (h : e ≤ f) : small a f := by
  unfold small at *; grind

theorem small.times {a b e f : Rat} (ha : small a e) (hb : small b f) :
    small (a*b) (e*f) := by
  unfold small at *
  have hp : 0 ≤ e := by grind
  have l := Rat.mul_le_mul_of_nonneg_left hb.1 hp
  have u := Rat.mul_le_mul_of_nonneg_left hb.2 hp
  by_cases s : 0 ≤ b
  · have := Rat.mul_le_mul_of_nonneg_right ha.1 s
    have := Rat.mul_le_mul_of_nonneg_right ha.2 s
    grind
  · have n : 0 ≤ -b := by grind
    have := Rat.mul_le_mul_of_nonneg_right ha.1 n
    have := Rat.mul_le_mul_of_nonneg_right ha.2 n
    grind

theorem residual {x y a b c e f m g d : Rat}
    (hx : small (x-a) e) (hy : small (y-b) f)
    (hc : small c m) (hr : small (a-c*b) g)
    (hd : d ≤ b-f) (pos : 0 < d) :
    small (x/y-c) ((e + m*f + g)/d) := by
  have t := (hx.plus (hc.times hy).flip).plus hr
  have he : 0 ≤ e + m*f + g := by unfold small at t; grind
  have yl : d ≤ y := by unfold small at hy; grind
  have yp : 0 < y := by grind
  have hn : y ≠ 0 := by grind
  let w := (e + m*f + g)/d
  have hw : w*d = e + m*f + g := Rat.div_mul_cancel (by grind)
  have wp : 0 ≤ w := by
    apply Rat.le_of_mul_le_mul_left _ pos
    grind
  have ww := Rat.mul_le_mul_of_nonneg_right yl wp
  have id : (x/y-c)*y = x-c*y := by have := Rat.div_mul_cancel (a := x) hn; grind
  unfold small at t ⊢
  change -w ≤ _ ∧ _ ≤ w
  constructor <;> apply Rat.le_of_mul_le_mul_left _ yp <;> grind

inductive Expr where
| lit (x : Rat)
| add (l r : Expr)
| sub (l r : Expr)
| mul (l r : Expr)
| div (l r : Expr)

def eval : Expr → Option Rat
| .lit x => some x
| .add l r => do return (← eval l) + (← eval r)
| .sub l r => do return (← eval l) - (← eval r)
| .mul l r => do return (← eval l) * (← eval r)
| .div l r => do
    let x ← eval l
    let y ← eval r
    if y = 0 then none else some (x/y)

/-- A derivation carries just the approximations, local checks and static budgets.
    For a negative divisor, negate both operands before the positive rule. -/
inductive Cert : Expr → Rat → Rat → Prop where
| leaf {x a e} : small (x-a) e → Cert (.lit x) a e
| add {l r a b e f c g} : Cert l a e → Cert r b f → small (a+b-c) g →
    Cert (.add l r) c (e+f+g)
| sub {l r a b e f c g} : Cert l a e → Cert r b f → small (a-b-c) g →
    Cert (.sub l r) c (e+f+g)
| mul {l r a b e f c g m n} : Cert l a e → Cert r b f → small a m → small b n →
    small (a*b-c) g → Cert (.mul l r) c (e*n + m*f + e*f + g)
| div {l r a b e f c g m d} : Cert l a e → Cert r b f → small c m →
    small (a-c*b) g → d ≤ b-f → 0 < d → Cert (.div l r) c ((e + m*f + g)/d)

theorem sound {t a e} (cert : Cert t a e) :
    ∃ x, eval t = some x ∧ small (x-a) e := by
  induction cert with
  | leaf h => exact ⟨_, rfl, h⟩
  | add _ _ h il ir =>
    obtain ⟨x,l,hx⟩ := il
    obtain ⟨y,r,hy⟩ := ir
    refine ⟨x+y, by simp [eval,l,r], ?_⟩
    have := (hx.plus hy).plus h
    unfold small at *; grind
  | sub _ _ h il ir =>
    obtain ⟨x,l,hx⟩ := il
    obtain ⟨y,r,hy⟩ := ir
    refine ⟨x-y, by simp [eval,l,r], ?_⟩
    have := (hx.plus hy.flip).plus h
    unfold small at *; grind
  | mul _ _ ma mb h il ir =>
    obtain ⟨x,l,hx⟩ := il
    obtain ⟨y,r,hy⟩ := ir
    refine ⟨x*y, by simp [eval,l,r], ?_⟩
    have := (((hx.times mb).plus (ma.times hy)).plus (hx.times hy)).plus h
    unfold small at *; grind
  | div _ _ m h hd pos il ir =>
    obtain ⟨x,l,hx⟩ := il
    obtain ⟨y,r,hy⟩ := ir
    have yn : y ≠ 0 := by unfold small at hy; grind
    exact ⟨x/y, by simp [eval,l,r,yn], residual hx hy m h hd pos⟩

/-- Monotone rounding into numerically ordered codes, including midpoint ties. -/
theorem endpoints (rn : Rat → Int) (mono : ∀ x y, x ≤ y → rn x ≤ rn y)
    {x l h : Rat} (lo : l ≤ x) (hi : x ≤ h) (same : rn l = rn h) :
    rn x = rn l := by have := mono l x lo; have := mono x h hi; omega

theorem adaptive (rn : Rat → Int) (mono : ∀ x y, x ≤ y → rn x ≤ rn y)
    {t a e} (cert : Cert t a e) :
    (if rn (a-e) = rn (a+e) then some (rn (a-e)) else (eval t).map rn)
        = (eval t).map rn := by
  split
  · rename_i same
    obtain ⟨x,ev,h⟩ := sound cert
    rw [ev, Option.map_some]
    unfold small at h
    rw [endpoints rn mono (x:=x) (by grind) (by grind) same]
  · rfl

theorem rejectUndefined {t} (bad : eval t = none) (a e : Rat) : ¬ Cert t a e := by
  intro c
  obtain ⟨_,ok,_⟩ := sound c
  simp [bad] at ok
end Portable.Certification.AdaptivePrecision

/-! Exact unsigned short-by-long multiplication, little endian.
    The top limb, sign, binary scale and zero are handled separately. -/
namespace Portable.Certification.AdaptivePrecision.Limbs

def value (b : Nat) : List Nat → Nat
| [] => 0
| a::as => a + b * value b as

def step (b m c : Nat) : List Nat → List Nat
| [] => [c]
| a::as => (a*m+c)%b :: step b m ((a*m+c)/b) as

/-- One complete multiplicative pass with carry, arbitrary radix and length. -/
theorem exactPass (b m c : Nat) (xs : List Nat) :
    value b (step b m c xs) = value b xs * m + c := by
  induction xs generalizing c with
  | nil => simp [value,step]
  | cons x xs ih =>
    simp only [value,step,ih]
    have := Nat.mod_add_div (x*m+c) b
    grind

theorem carry {b a m c : Nat} (ha : a < b) (hc : c < m) (hm : m < b) :
    a*m+c < b*m ∧ (a*m+c)/b < m := by
  have := Nat.mul_le_mul_right m (show a+1 ≤ b by omega)
  rw [Nat.add_mul,Nat.one_mul] at this
  exact ⟨by omega, (Nat.div_lt_iff_lt_mul (by omega)).mpr (by rw [Nat.mul_comm m b]; omega)⟩

/-- A whole pass respects the machine limits including its last carry. -/
theorem bounded {b m c : Nat} (xs : List Nat)
    (hx : ∀ x ∈ xs, x < b) (hc : c < m) (hm : m < b) :
    ∀ y ∈ step b m c xs, y < b := by
  induction xs generalizing c with
  | nil => simp only [step,List.mem_singleton]; intro y hy; omega
  | cons x xs ih =>
    intro y hy
    simp only [step,List.mem_cons] at hy
    rcases hy with h|h
    · exact h ▸ Nat.mod_lt _ (by omega)
    · exact ih (fun a ha => hx a (by simp [ha]))
        (carry (hx x (by simp)) hc hm).2 y h

theorem machineStep {a m c : Nat} (ha : a < 2^64) (hm : m < 2^53) (hc : c < m) :
    a*m+c < 2^117 ∧ a*m+c < 2^128 ∧ (a*m+c)/2^64 < m ∧
    (UInt64.ofNat (a*m+c)).toNat = (a*m+c)%2^64 := by
  have h := carry ha hc (by omega)
  have i := Nat.mul_le_mul_left (2^64) (Nat.le_of_lt hm)
  exact ⟨by omega, by omega, h.2, by simp⟩

theorem capacity {p n : Nat} (ms : List Nat) (len : ms.length = n)
    (caps : ∀ m ∈ ms, m < 2^p) (ne : ms ≠ []) :
    ms.prod < 2^(n*p) := by
  subst n
  induction ms with
  | nil => contradiction
  | cons x xs ih =>
    have lt := caps x (by simp)
    have le : xs.prod ≤ 2^(xs.length*p) := by
      by_cases h : xs = []
      · simp [h]
      · exact Nat.le_of_lt (ih (fun a ha => caps a (by simp [ha])) h)
    rw [List.prod_cons,List.length_cons,Nat.succ_mul,Nat.pow_add,Nat.mul_comm _ (2^p)]
    exact Nat.lt_of_le_of_lt (Nat.mul_le_mul_left x le)
      (Nat.mul_lt_mul_of_pos_right lt (Nat.pow_pos (by decide)))

/-- Dropping higher zero limbs preserves the full integer. -/
theorem trim {x b k : Nat} (h : x < b^k) : x % (b^k) = x := Nat.mod_eq_of_lt h

/-- Guard and sticky implement nearest with an even low bit at equality. -/
theorem nearest {q r h : Nat} (_pos : 0 < h) (rem : r < 2*h) :
    let up := (h ≤ r ∧ (r > h ∨ q%2=1))
    (up ↔ 2*h-r < r ∨ (2*h-r = r ∧ (q+1)%2=0)) ∧
    (¬up ↔ r < 2*h-r ∨ (2*h-r = r ∧ q%2=0)) := by
  dsimp; omega
end Portable.Certification.AdaptivePrecision.Limbs

/-! Bounds for two accumulators on normalized inputs (|x| ≤ 1).
    U = 2⁻⁵³ in the experiment. All quantities below are mathematical rationals.
    A local RN contract covers the needed normal range. The EXPONENT is stored
    separately, so these absolute budgets do not depend on the source scale. -/
namespace Portable.Certification.AdaptivePrecision
def U : Rat := 1 / 9007199254740992

structure RN (r : Rat → Rat) : Prop where
  unit : ∀ x, small x 1 → small (x-r x) U
  range : ∀ x, small x 1 → small (r x) 1
  tiny : ∀ x, small x U → small (x-r x) (U*U)
  tail : ∀ x, small x (64*U) → small (x-r x) (64*(U*U))

structure Good (p h l k : Rat) : Prop where
  top : small h 1
  low : small l (3*k*U)
  err : small (p-(h+l)) (65*k*(U*U))

theorem init {x : Rat} (h : small x 1) : Good x x 0 0 := by
  refine ⟨h, ?_, ?_⟩ <;> unfold small <;> grind

/-- High multiplication and two fused operations. Even the first residual
    is allowed a rounding error, so exactness of a two-product is unnecessary. -/
theorem next {r : Rat → Rat} (machine : RN r)
    {p h l k x : Rat} (old : Good p h l k) (size : k ≤ 15) (input : small x 1) :
    let z := r (h*x)
    let u := r (h*x-z)
    Good (p*x) z (r (l*x+u)) (k+1) := by
  let z := r (h*x)
  let u := r (h*x-z)
  have one : small (h*x) 1 := by simpa using old.top.times input
  have a : small (h*x-z) U := machine.unit _ one
  have b : small (h*x-z-u) (U*U) := machine.tiny _ a
  have uv : small u (2*U) := by
    have := a.plus b.flip
    have le : U+U*U ≤ 2*U := by decide +kernel
    unfold small at *; grind
  have lv := (old.low.times input).plus uv
  have raw : small (l*x+u) (64*U) := by
    apply lv.widen
    have := Rat.mul_le_mul_of_nonneg_right size (show 0 ≤ U by decide +kernel)
    have := (show 0 ≤ U by decide +kernel)
    grind
  have w := machine.tail _ raw
  have finalBound := ((old.err.times input).plus b).plus w
  have finalTail := lv.plus w.flip
  refine ⟨machine.range _ one, ?_, ?_⟩
  · have := (show 64*(U*U) ≤ U by decide +kernel)
    change small (r (l*x+u)) _
    unfold small at finalTail ⊢; grind
  · change small (p*x-(z+r (l*x+u))) _
    unfold small at finalBound ⊢; grind

def scan (r : Rat → Rat) (h l : Rat) : List Rat → Rat × Rat
| [] => (h,l)
| x::xs =>
  let z := r (h*x)
  let u := r (h*x-z)
  scan r z (r (l*x+u)) xs

theorem chain {r : Rat → Rat} (machine : RN r)
    (xs : List Rat) (inputs : ∀ x ∈ xs, small x 1)
    {p h l k : Rat} (old : Good p h l k) (budget : k + (xs.length : Rat) ≤ 16) :
    Good (p*xs.prod) (scan r h l xs).1 (scan r h l xs).2 (k+xs.length) := by
  induction xs generalizing p h l k with
  | nil => simpa [scan, Rat.add_zero] using old
  | cons x xs ih =>
    have nonneg : (0:Rat) ≤ (xs.length : Rat) := by exact_mod_cast Nat.zero_le _
    simp only [List.length_cons] at budget ⊢
    have t := ih (fun y hy => inputs y (by simp [hy]))
      (next machine old (by grind) (inputs x (by simp))) (by grind)
    rw [List.prod_cons, ← Rat.mul_assoc, show k+↑(xs.length+1) = k+1+↑xs.length by grind]
    exact t

theorem screenedProduct {r : Rat → Rat} (machine : RN r) (xs : List Rat)
    (inputs : ∀ x ∈ xs, small x 1) (budget : xs.length ≤ 16) :
    let z := scan r 1 0 xs
    small (xs.prod-(z.1+z.2)) (1040*(U*U)) ∧ small z.2 (48*U) := by
  have cap : (xs.length : Rat) ≤ 16 := by exact_mod_cast budget
  have h := chain machine xs inputs (init (x:=1) (by unfold small; grind)) (by grind)
  simp only [Rat.one_mul,Rat.zero_add] at h
  have e := Rat.mul_le_mul_of_nonneg_right cap (show 0 ≤ U*U by decide +kernel)
  have l := Rat.mul_le_mul_of_nonneg_right cap (show 0 ≤ U by decide +kernel)
  exact ⟨h.err.widen (by grind), h.low.widen (by grind)⟩

/-- Reserving 8192 error units for the endpoints covers the final addition
    to the low word. The outer addition is RN, not another error bound. -/
theorem productWindow {r : Rat → Rat} (machine : RN r) {x h l : Rat}
    (err : small (x-(h+l)) (1040*(U*U))) (low : small l (48*U)) :
    h+r (l-8192*(U*U)) ≤ x ∧ x ≤ h+r (l+8192*(U*U)) := by
  have le : 8192*(U*U) ≤ 16*U := by decide +kernel
  have nn : 0 ≤ U*U := by decide +kernel
  have lower := machine.tail (l-8192*(U*U)) (by unfold small at *; grind)
  have upper := machine.tail (l+8192*(U*U)) (by unfold small at *; grind)
  unfold small at *; grind

/-- Local projection for any fused quotient. A residual interval, an upper
    bound on the proposed correction and a positive denominator margin suffice. -/
theorem corrected {x y q t a b w f m d : Rat}
    (n : small ((x-q*y)-a) w) (den : small (y-b) f)
    (hc : small t m) (res : small (a-t*b) w) (margin : d ≤ b-f) (pos : 0 < d) :
    small (x/y-(q+t)) ((w+m*f+w)/d) := by
  have yn : y ≠ 0 := by unfold small at den; grind
  have e := residual n den hc res margin pos
  have eq : (x-q*y)/y-t = x/y-(q+t) := by grind
  rw [eq] at e; exact e
end Portable.Certification.AdaptivePrecision

namespace Portable.Certification.AdaptivePrecision
/-- Nearest representable value. Ties may go either way, consistently.
    Only the coarse binary grids near the three error budgets are needed. -/
structure Near (G : Rat → Prop) (r : Rat → Rat) : Prop where
  best : ∀ (x y e : Rat), G y → small (x-y) e → small (x-r x) e
  mono : ∀ x y, x ≤ y → r x ≤ r y
  neg : G (-1)
  pos : G 1
  grid : ∀ b, b = 1 ∨ b = U ∨ b = 64*U →
    ∀ i : Int, small (i:Rat) 4503599627370496 → G ((i:Rat)*(2*(b*U)))

theorem fromGrid {G r} (h : Near G r) {b x : Rat} (scale : b = 1 ∨ b = U ∨ b = 64*U)
    (hx : small x b) : small (x-r x) (b*U) := by
  let s := 2*(b*U)
  have pos : 0 < s := by
    unfold s
    rcases scale with h|h|h <;> rw [h] <;> decide +kernel
  have span : 4503599627370496*s = b := by
    unfold s
    rcases scale with h|h|h <;> rw [h] <;> decide +kernel
  let i := (x/s).floor
  have le := Rat.mul_le_mul_of_nonneg_right (Rat.floor_le (x/s)) (Rat.le_of_lt pos)
  have lt := Rat.mul_lt_mul_of_pos_right (Rat.lt_floor_add_one (x/s)) pos
  rw [Rat.div_mul_cancel (by grind)] at le lt
  change (i:Rat)*s ≤ x at le
  change x < ((i+1:Int):Rat)*s at lt
  have plus : ((i+1:Int):Rat) = (i:Rat)+1 := by rw [Rat.intCast_add]; rfl
  have point (j : Int) (hj : small (x-(j:Rat)*s) (b*U)) :
      small (x-r x) (b*U) := by
    apply h.best x _ _ _ hj
    apply h.grid b scale
    have bounds : (-4503599627370497:Rat) < j ∧ (j:Rat) < 4503599627370497 := by
      unfold small at hx hj
      have eq : s = 2*(b*U) := rfl
      constructor
      · apply Rat.lt_of_mul_lt_mul_right _ (Rat.le_of_lt pos)
        grind
      · apply Rat.lt_of_mul_lt_mul_right _ (Rat.le_of_lt pos)
        grind
    have a : -4503599627370497 < j := Rat.intCast_lt_intCast.mp bounds.1
    have c : j < 4503599627370497 := Rat.intCast_lt_intCast.mp bounds.2
    exact ⟨Rat.intCast_le_intCast.mpr (by omega : -4503599627370496 ≤ j),
           Rat.intCast_le_intCast.mpr (by omega : j ≤ 4503599627370496)⟩
  have eq : s = 2*(b*U) := rfl
  by_cases left : x-(i:Rat)*s ≤ b*U
  · apply point i; unfold small; grind
  · apply point (i+1); unfold small; grind

theorem contract {G r} (h : Near G r) : RN r := by
  refine ⟨fun _ x => ?_, fun x hx => ?_, fun _ x => ?_, fun _ x => ?_⟩
  · simpa using fromGrid h (Or.inl rfl) x
  · have a := h.best (-1) (-1) 0 h.neg (by unfold small; grind)
    have b := h.best 1 1 0 h.pos (by unfold small; grind)
    have := h.mono _ _ hx.1
    have := h.mono _ _ hx.2
    unfold small at *; grind
  · exact fromGrid h (Or.inr (Or.inl rfl)) x
  · rw [← Rat.mul_assoc]; exact fromGrid h (Or.inr (Or.inr rfl)) x
end Portable.Certification.AdaptivePrecision

/-! If the exact answers avoid every rounding boundary by more than the
    approximation error, every lane of an admitted batch may skip the retry mask. -/
namespace Portable.Certification.AdaptivePrecision

/-- If q does not divide p*T, adding p/q to X/T cannot hit *any* M/T.
    This is a sufficient test. Dyadic p/q simply uses a different route. -/
theorem lattice (X M p q T : Int) (miss : ¬ q ∣ p*T) :
    let n := (X-M)*q+p*T
    n ≤ -1 ∨ 1 ≤ n := by
  dsimp
  have ne : (X-M)*q+p*T ≠ 0 := by
    intro zero
    exact miss ⟨M-X, by grind⟩
  omega

/-- The scaled difference is an integer. Its nonzero magnitude exceeds any
    certified error less than one scaled unit. -/
theorem apart (X M p q T : Int) (miss : ¬ q ∣ p*T)
    (v mid err : Rat) (pos : 0 < (q:Rat)*T)
    (scale : (v-mid)*((q:Rat)*T) = (((X-M)*q+p*T:Int):Rat))
    (tiny : err*((q:Rat)*T) < 1) : ¬ small (v-mid) err := by
  intro close
  have a := Rat.mul_le_mul_of_nonneg_right close.1 (Rat.le_of_lt pos)
  have b := Rat.mul_le_mul_of_nonneg_right close.2 (Rat.le_of_lt pos)
  rcases lattice X M p q T miss with lt|gt
  · have hi : (((X-M)*q+p*T:Int):Rat) ≤ -1 := Rat.intCast_le_intCast.mpr lt
    grind
  · have lo : (1:Rat) ≤ (((X-M)*q+p*T:Int):Rat) := Rat.intCast_le_intCast.mpr gt
    grind

theorem translation {x c m : Rat} {X M p q T : Int}
    (input : x*T = (X:Rat)) (midpoint : m*T = (M:Rat)) (literal : c*q = (p:Rat)) :
    (x+c-m)*((q:Rat)*T) = (((X-M)*q+p*T:Int):Rat) := by
  rw [Rat.intCast_add,Rat.intCast_mul,Rat.intCast_sub,Rat.intCast_mul]
  grind

/-- 'boundary' is a local specification of the rounding map on this interval.
    It covers ties at either endpoint, regardless of the tie-breaking direction. -/
theorem skipScreen {A : Type} (rn : Rat → A) {x c estimate err : Rat} {X p q T : Int}
    (input : x*T = (X:Rat)) (literal : c*q = (p:Rat))
    (miss : ¬ q ∣ p*T) (pos : 0 < (q:Rat)*T) (tiny : err*((q:Rat)*T) < 1)
    (close : small (x+c-estimate) err)
    (boundary : rn (x+c) ≠ rn estimate → ∃ m : Rat, ∃ M : Int,
      m*T = (M:Rat) ∧ ((x+c ≤ m ∧ m ≤ estimate) ∨ (estimate ≤ m ∧ m ≤ x+c))) :
    rn estimate = rn (x+c) := by
  apply Classical.byContradiction
  intro diff
  obtain ⟨m,M,grid,between⟩ := boundary (Ne.symm diff)
  exact apart X M p q T miss _ m err pos (translation input grid literal) tiny
    (by unfold small at close ⊢; grind)

/-- Split-constant kernel with an error-free high sum and rounded tail. -/
theorem shift {x c h l s v e : Rat}
    (split : small (c-(h+l)) (8*(U*U))) (sum : x+h = s+e)
    (low : small (e+l-v) (64*(U*U))) :
    small (x+c-(s+v)) (1040*(U*U)) := by
  have := (show 0 ≤ U*U by decide +kernel)
  unfold small at *; grind
end Portable.Certification.AdaptivePrecision

namespace Portable.Certification.AdaptivePrecision

/-- Negative divisors admit the same rule after a simultaneous sign change.
    The residual and both operand radii are unchanged. -/
theorem negativeResidual {x y a b c e f m g d : Rat}
    (hx : small (x-a) e) (hy : small (y-b) f)
    (hc : small c m) (hr : small (a-c*b) g)
    (hd : d ≤ -b-f) (pos : 0 < d) :
    small (x/y-c) ((e + m*f + g)/d) := by
  have h := residual (x:=-x) (a:=-a) (y:=-y) (b:=-b) (e:=e) (f:=f) (g:=g)
    (by unfold small at hx ⊢; grind) (by unfold small at hy ⊢; grind) hc
    (by unfold small at hr ⊢; grind) hd pos
  have yn : y ≠ 0 := by unfold small at hy; grind
  have id : -x / -y = x/y := by grind
  rwa [id] at h

/-- Product recurrence for narrowing to binary32. The double precision
    accumulator stays in [-1,1], with one absolute unit per multiply. -/
theorem plain {r : Rat → Rat} (machine : RN r) (xs : List Rat)
    (inputs : ∀ x ∈ xs, small x 1) (h : Rat) (admit : small h 1) :
    small (h*xs.prod - xs.foldl (fun a x => r (a*x)) h) (xs.length*U) := by
  induction xs generalizing h with
  | nil => simp only [List.prod_nil,List.foldl_nil,List.length_nil]; unfold small; grind
  | cons x xs ih =>
    have bound : small (h*x) 1 := by simpa using admit.times (inputs x (by simp))
    have step := machine.unit _ bound
    have tail := ih (fun y hy => inputs y (by simp [hy])) _ (machine.range _ bound)
    have cap : small xs.prod 1 := by
      clear tail ih
      have sub : ∀ y ∈ xs, small y 1 := fun y hy => inputs y (by simp [hy])
      clear inputs
      induction xs with
      | nil => simp [small]; grind
      | cons a ys hl =>
        have t := (sub a (by simp)).times (hl (fun y hy => sub y (by simp [hy])))
        simpa using t
    have := (step.times cap).plus tail
    simp only [List.prod_cons,List.foldl_cons,List.length_cons]
    unfold small at *; grind

/-- End-to-end arithmetic for the compensated positive product in SIMD.
    Scaling back to the original binade is exact when no exponent limit is hit.
    The unresolved arm denotes a correct independent final round. -/
theorem selected {G r} (near : Near G r)
    (x : Rat) (first : small x 1) (xs : List Rat)
    (inputs : ∀ y ∈ xs, small y 1) (width : xs.length ≤ 15) :
    let z := scan r x 0 xs
    let lo := r (z.1+r (z.2-8192*(U*U)))
    let hi := r (z.1+r (z.2+8192*(U*U)))
    (if lo = hi then lo else r (x*xs.prod)) = r (x*xs.prod) := by
  have cap : (xs.length : Rat) ≤ 15 := by exact_mod_cast width
  have machine := contract near
  have h := chain machine xs inputs (init first) (by grind)
  have e := Rat.mul_le_mul_of_nonneg_right cap (show 0 ≤ U*U by decide +kernel)
  have l := Rat.mul_le_mul_of_nonneg_right cap (show 0 ≤ U by decide +kernel)
  simp only [Rat.zero_add] at h
  have uz := (show 0 ≤ U by decide +kernel)
  have uu := (show 0 ≤ U*U by decide +kernel)

  have pair := productWindow machine (h.err.widen (by grind)) (h.low.widen (by grind))
  have := near.mono _ _ pair.1
  have := near.mono _ _ pair.2
  dsimp only
  split <;> grind

/-- Bound of the residual r=RN(RN(nh-q*dh)+RN(RN(nl+pe)-q*dl)).
    Inputs are the exact decompositions from TwoSum and TwoProduct.
    Local rounding allowances in units of U² suffice for both denominator signs. -/
theorem quotientTrace {x y q nh nl pe dh dl a b c v : Rat}
    (top : x = nh+nl+pe) (den : y = dh+dl)
    (first : small (nh-q*dh-a) (512*(U*U)))
    (second : small (nl+pe-b) (256*(U*U)))
    (third : small (b-q*dl-c) (512*(U*U)))
    (last : small (a+c-v) (1024*(U*U))) :
    small ((x-q*y)-v) (2304*(U*U)) := by
  have := ((first.plus second).plus third).plus last
  unfold small at *; grind

/-- A single reciprocal supplies both corrections and the scale for the
    endpoint padding. No assumption about the sign of y or q is needed. -/
theorem quotientWindow {x y q v inv m t left right : Rat}
    (nz : y ≠ 0) (res : small ((x-q*y)-v) (2304*(U*U)))
    (cap : small v (1024*U)) (recip : small (1/y) (2*m))
    (rel : small (1-inv*y) (4*U))
    (tail : small (v*inv-t) (2048*(m*(U*U))))
    (lo : small ((t-65536*(m*(U*U)))-left) (2048*(m*(U*U))))
    (hi : small ((t+65536*(m*(U*U)))-right) (2048*(m*(U*U)))) :
    q+left ≤ x/y ∧ x/y ≤ q+right := by
  have k := ((res.plus (cap.times rel)).times recip).plus tail
  have eq : (x-q*y-v + v*(1-inv*y))*(1/y) + (v*inv-t) = x/y-q-t := by grind
  rw [eq] at k
  have nonneg : 0 ≤ m := by unfold small at recip; grind
  have := Rat.mul_nonneg nonneg (show 0 ≤ U*U by decide +kernel)
  unfold small at k lo hi
  grind
end Portable.Certification.AdaptivePrecision
