import Portable.RationalDecoder

/-! The single-return fragment of Python used by RationalSpec.
Inputs arrive as fractions, including integer-valued arguments. Python integer
literals stay integers until an operation encounters a fraction. -/

namespace Portable.Certification.Specification
open Portable.Rational (Scalar quotient)

/-- Exact partial operators for the proof emitted by the scalar compiler. -/
def plus (x y : Option Rat) : Option Rat := do return (← x) + (← y)
def minus (x y : Option Rat) : Option Rat := do return (← x) - (← y)
def times (x y : Option Rat) : Option Rat := do return (← x) * (← y)
def over (x y : Option Rat) : Option Rat := do quotient (← x) (← y)

/-- Interpret the existing rational IR using strict optional inputs. -/
def interpret (get : String → Option Rat) : Scalar → Option Rat
  | .literal q => some q
  | .scalarInput name => if name = "" then none else get name
  | .add a b => plus (interpret get a) (interpret get b)
  | .sub a b => minus (interpret get a) (interpret get b)
  | .mul a b => times (interpret get a) (interpret get b)
  | .div a b => over (interpret get a) (interpret get b)

/-- The semantics used for specifications agree with VIPER on binary32 inputs. -/
theorem interpret_agrees (env : Portable.Rational.Inputs) (term : Scalar) :
    interpret (fun name => (env name).bind Portable.Exact.decodeWord) term =
      Portable.Rational.evaluate env term := by
  induction term <;> simp only [interpret, Portable.Rational.evaluate, plus, minus,
    times, over, *]

namespace PythonScalar
open Lean (Json)

/-- Syntax after projecting a Python return expression. Negative literals
are unary operations. There is no Python operator dispatch in the IR. -/
inductive Expr where
  | name (id : String)
  | literal (n : Nat)
  | neg (x : Expr)
  | add (x y : Expr)
  | sub (x y : Expr)
  | mul (x y : Expr)
  | div (x y : Expr)
  deriving Repr

/-- Model the two runtime types independently of the target's Rat arithmetic. -/
inductive Value where
  | integer (i : Int)
  | fraction (q : Rat)

def Value.rat : Value → Rat
  | .integer i => i
  | .fraction q => q

def Value.isFraction : Value → Bool
  | .integer _ => false
  | .fraction _ => true

def Value.neg : Value → Value
  | .integer i => .integer (-i)
  | .fraction q => .fraction (-q)

def Value.binary (iop : Int → Int → Int) (qop : Rat → Rat → Rat)
    (a b : Value) : Value :=
  match a, b with
  | .integer x, .integer y => .integer (iop x y)
  | _, _ => .fraction (qop a.rat b.rat)

/-- Integer true division leaves the fragment. A zero denominator is undefined. -/
def Value.divide (a b : Value) : Option Value :=
  if !(a.isFraction || b.isFraction) || b.rat == 0 then none
  else some (.fraction (a.rat / b.rat))

/-- Strict evaluation in the source language. The proof below relates the
result after forgetting only the distinction between equal ints and fractions. -/
def eval (get : String → Option Rat) : Expr → Option Value
  | .name id => (get id).map Value.fraction
  | .literal n => some (.integer n)
  | .neg x => (eval get x).map Value.neg
  | .add x y => do return Value.binary (· + ·) (· + ·) (← eval get x) (← eval get y)
  | .sub x y => do return Value.binary (· - ·) (· - ·) (← eval get x) (← eval get y)
  | .mul x y => do return Value.binary (· * ·) (· * ·) (← eval get x) (← eval get y)
  | .div x y => do Value.divide (← eval get x) (← eval get y)

/-- Predict the runtime type on success, even when a fraction has denominator one. -/
def fractional : Expr → Bool
  | .name _ | .div .. => true
  | .literal _ => false
  | .neg x => fractional x
  | .add x y | .sub x y | .mul x y => fractional x || fractional y

/-- Every division must dispatch to Fraction, including nested subexpressions. -/
def valid (names : List String) : Expr → Bool
  | .name id => id != "" && names.contains id
  | .literal _ => true
  | .neg x => valid names x
  | .add x y | .sub x y | .mul x y => valid names x && valid names y
  | .div x y => valid names x && (valid names y && (fractional x || fractional y))

def lower : Expr → Scalar
  | .name id => .scalarInput id
  | .literal n => .literal n
  | .neg x => .sub (.literal 0) (lower x)
  | .add x y => .add (lower x) (lower y)
  | .sub x y => .sub (lower x) (lower y)
  | .mul x y => .mul (lower x) (lower y)
  | .div x y => .div (lower x) (lower y)

/-- The invariant needed by a parent division includes the child's runtime type. -/
private def Agrees (kind : Bool) (v : Option Value) (result : Option Rat) : Prop :=
  v.map Value.rat = result ∧ ∀ a, v = some a → a.isFraction = kind

private theorem binary_agrees {a b : Option Value} {x y : Option Rat} {f g : Bool}
    (ha : Agrees f a x) (hb : Agrees g b y)
    (iop : Int → Int → Int) (qop : Rat → Rat → Rat)
    (cast : ∀ i j, (iop i j : Rat) = qop i j) :
    Agrees (f || g) (do return Value.binary iop qop (← a) (← b))
      (do return qop (← x) (← y)) := by
  obtain ⟨rfl, ta⟩ := ha
  obtain ⟨rfl, tb⟩ := hb
  cases a with
  | none => simp [Agrees]
  | some a =>
    cases b with
    | none => simp [Agrees]
    | some b =>
      rw [← ta a rfl, ← tb b rfl]
      cases a <;> cases b <;> simp [Agrees, Value.binary, Value.rat, Value.isFraction, cast]

private theorem agrees (get : String → Option Rat) (names : List String) (e : Expr)
    (h : valid names e = true) :
    Agrees (fractional e) (eval get e) (interpret get (lower e)) := by
  induction e with
  | name id =>
    simp only [valid, Bool.and_eq_true, bne_iff_ne] at h
    cases hg : get id <;> simp [Agrees, eval, lower, interpret, fractional, h.1, hg,
      Value.rat, Value.isFraction]
  | literal n => simp [Agrees, eval, lower, fractional, interpret, Value.rat, Value.isFraction] <;> rfl
  | neg e ih =>
    obtain ⟨eq, ty⟩ := ih h
    simp only [fractional, eval, lower, interpret, minus, ← eq]
    cases he : eval get e with
    | none => simp [Agrees]
    | some v =>
      rw [← ty v he]
      cases v <;> simp [Agrees, Value.neg, Value.rat, Value.isFraction, Rat.sub_eq_add_neg, Rat.zero_add]
  | add a b ia ib =>
    simp only [valid, Bool.and_eq_true] at h
    exact binary_agrees (ia h.1) (ib h.2) _ _ Rat.intCast_add
  | sub a b ia ib =>
    simp only [valid, Bool.and_eq_true] at h
    exact binary_agrees (ia h.1) (ib h.2) _ _ Rat.intCast_sub
  | mul a b ia ib =>
    simp only [valid, Bool.and_eq_true] at h
    exact binary_agrees (ia h.1) (ib h.2) _ _ Rat.intCast_mul
  | div a b ia ib =>
    simp only [valid, Bool.and_eq_true] at h
    obtain ⟨ea, ta⟩ := ia h.1
    obtain ⟨eb, tb⟩ := ib h.2.1
    simp only [fractional, eval, lower, interpret, over, ← ea, ← eb]
    cases ha : eval get a with
    | none => simp [Agrees]
    | some x =>
      cases hb : eval get b with
      | none => simp [Agrees]
      | some y =>
        have frac := h.2.2
        rw [← ta x ha, ← tb y hb] at frac
        have dv : Value.divide x y =
            if y.rat = 0 then none else some (.fraction (x.rat / y.rat)) := by
          unfold Value.divide
          rw [frac]
          simp
        by_cases zero : y.rat = 0 <;> simp [Agrees, dv, zero, quotient] <;> exact ⟨rfl, rfl⟩

/-- Equality includes definedness, for every environment and every admitted tree. -/
theorem lower_correct (get : String → Option Rat) (names : List String) (e : Expr)
    (h : valid names e = true) :
    (eval get e).map Value.rat = interpret get (lower e) :=
  (agrees get names e h).1

/-- Recheck the emitted source against the original syntax in the project proof. -/
def encode : Expr → Json
  | .name id => .arr #[.str "Name", .str id]
  | .literal n => .arr #[.str "Constant", .str (toString n)]
  | .neg x => .arr #[.str "UnaryOp", .str "USub", encode x]
  | .add x y => .arr #[.str "BinOp", .str "Add", encode x, encode y]
  | .sub x y => .arr #[.str "BinOp", .str "Sub", encode x, encode y]
  | .mul x y => .arr #[.str "BinOp", .str "Mult", encode x, encode y]
  | .div x y => .arr #[.str "BinOp", .str "Div", encode x, encode y]

/-- Every accepted tree carries a proof that its encoding is exactly the
submitted syntax, down to the operand order and spelling of each integer. -/
def read : Nat → (doc : Json) → Except String {e : Expr // encode e = doc}
  | 0, _ => throw "scalar formula exceeds the depth limit"
  | _ + 1, .arr #[.str "Name", .str id] => return ⟨.name id, rfl⟩
  | _ + 1, .arr #[.str "Constant", .str digits] => do
    let some n := digits.toNat? | throw "invalid Python integer"
    if h : toString n = digits then
      return ⟨.literal n, by simp only [encode, h]⟩
    else throw "noncanonical Python integer"
  | d + 1, .arr #[.str "UnaryOp", .str "USub", x] => do
    let ⟨a, ha⟩ ← read d x
    return ⟨.neg a, by simp only [encode, ha]⟩
  | d + 1, .arr #[.str "BinOp", .str op, x, y] => do
    let ⟨a, ha⟩ ← read d x
    let ⟨b, hb⟩ ← read d y
    match tag : op with
    | "Add" => return ⟨.add a b, by simp only [encode, ha, hb, tag]⟩
    | "Sub" => return ⟨.sub a b, by simp only [encode, ha, hb, tag]⟩
    | "Mult" => return ⟨.mul a b, by simp only [encode, ha, hb, tag]⟩
    | "Div" => return ⟨.div a b, by simp only [encode, ha, hb, tag]⟩
    | _ => throw "unsupported rational syntax"
  | _ + 1, _ => throw "unsupported rational syntax"

/-- Link the emitted wire to the semantics used by the exact evaluator. -/
theorem replay_correct (get : String → Option Rat) (names : List String) (e : Expr)
    (h : valid names e = true) (term : Scalar)
    (decoded : Portable.Rational.readScalar (Portable.Rational.encodeScalar (lower e)) =
      .ok term) :
    (eval get e).map Value.rat = interpret get term := by
  rw [lower_correct get names e h, ((Portable.Rational.scalar_roundtrip _ _ _).mp decoded).2]

end PythonScalar
end Portable.Certification.Specification
