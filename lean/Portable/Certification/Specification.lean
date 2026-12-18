import Portable.Certification.Translation
import Portable.RationalDecoder

/-! Compile a restricted array program independently of the Python frontend.
    Compare each named mean on its entire Boolean domain, before any measurement. -/
namespace Portable.Certification.Specification
open Lean (Json fromJson? toJson)
open Portable.Certification.Translation (Program Call Operand)

structure Table where
  ff : Bool
  ft : Bool
  tf : Bool
  tt : Bool
  deriving Lean.FromJson, Lean.ToJson, DecidableEq, Repr

def Table.get (t : Table) : Bool → Bool → Bool
  | false, false => t.ff
  | false, true => t.ft
  | true, false => t.tf
  | true, true => t.tt

structure Rates where
  inputs : List String
  fields : List String
  tables : List Table
  deriving Lean.FromJson

private inductive Slot where
  | column (b : Bool)
  | mean (b : Bool)

private def readColumn (env : Array Slot) (i : Nat) : Option Bool := do
  let some (.column b) := env[i]? | none
  return b

private def step (env : Array Slot) (call : Call) : Option Slot := do
  guard call.options.isEmpty
  match call.op, call.args with
  | "invert", [.ref i] => return .column (!(← readColumn env i))
  | "mean", [.ref i] => return .mean (← readColumn env i)
  | op, [.ref i, .ref j] =>
    let x ← readColumn env i
    let y ← readColumn env j
    match op with
    | "or" => return .column (x || y)
    | "and" => return .column (x && y)
    | "xor" => return .column (xor x y)
    | _ => none
  | _, _ => none

/-- The only admitted roots are means over pointwise Boolean operations. -/
def row (p : Program) (x y : Bool) : Option (List Bool) := do
  let mut env := #[Slot.column x, .column y]
  for call in p.calls do
    let value ← step env call
    env := env.push value
  p.outputs.mapM fun (_, i) => do
    let some (.mean b) := env[i]? | none
    return b

def target (s : Rates) (x y : Bool) := s.tables.map fun t => t.get x y

def states := [(false,false), (false,true), (true,false), (true,true)]

def matchesRows (p : Program) (s : Rates) : Bool :=
  states.all fun (x,y) => decide (row p x y = some (target s x y))

theorem matchesRows_iff (p : Program) (s : Rates) :
    matchesRows p s = true ↔ ∀ x y, row p x y = some (target s x y) := by
  simp only [matchesRows, List.all_eq_true, Prod.forall, decide_eq_true_eq]
  constructor
  · intro h x y
    exact h x y (by cases x <;> cases y <;> decide)
  · exact fun h x y _ => h x y

/-- A single accepted check covers lists of arbitrary size and order. -/
theorem all_rows (p : Program) (s : Rates) (h : matchesRows p s = true)
    (cells : List (Bool × Bool)) :
    cells.map (fun c => row p c.1 c.2) =
    cells.map (fun c => some (target s c.1 c.2)) := by
  simp only [(matchesRows_iff p s).mp h]

def checkRates (packet : Json) : Except String Json := do
  let p : Program ← fromJson? (← packet.getObjVal? "program")
  let s : Rates ← fromJson? (← packet.getObjVal? "specification")
  unless p.framework == "NumPy" && p.named && p.axis.isEmpty &&
      p.specialization == "boolean-means" && p.inputs == s.inputs.map (·, []) &&
      s.inputs.length == 2 && s.inputs.Nodup && s.fields.Nodup &&
      s.fields.length == 2 && s.tables.length == 2 && p.outputs.map Prod.fst == s.fields &&
      p.calls.length ≤ 1024 do throw "different rate signature"
  if matchesRows p s then return toJson true
  for (x,y) in states do
    let some actual := row p x y | throw "unsupported Boolean program"
    let expected := target s x y
    if actual != expected then
      return Json.mkObj [("inputs", toJson [x,y]), ("actual", toJson actual),
                         ("expected", toJson expected)]
  throw "inconsistent rate decision"

end Portable.Certification.Specification

namespace Portable.Certification.Specification
open Lean (Json fromJson? toJson)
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

-- The generated term contains only fixed constructors, integers and escaped variable names.
-- Its caller must submit the equality to Lean's kernel before admitting a plan.
private def emit (names : List String) : Scalar → Except String String
  | .literal q => return s!"(Scalar.literal (({q.num} : Rat) / {q.den}))"
  | .scalarInput name => do
    unless names.contains name do throw "unknown rational input"
    return s!"(Scalar.scalarInput {repr name})"
  | .add a b => do return s!"(Scalar.add {← emit names a} {← emit names b})"
  | .sub a b => do return s!"(Scalar.sub {← emit names a} {← emit names b})"
  | .mul a b => do return s!"(Scalar.mul {← emit names a} {← emit names b})"
  | .div a b => do return s!"(Scalar.div {← emit names a} {← emit names b})"

def compileRational (packet : Json) : Except String Json := do
  let names : List String ← fromJson? (← packet.getObjVal? "inputs")
  unless names.Nodup && names.length ≤ 32 && !names.isEmpty &&
      names.all (fun s => !s.isEmpty) do throw "invalid rational signature"
  let term ← Portable.Rational.readScalar (← packet.getObjVal? "scalar")
  let expression ← emit names term
  let some values := packet.getObjValAs? (List (String × String)) "values" |>.toOption
    | if packet.getObjVal? "values" |>.toOption |>.isSome then throw "invalid values"
      else return toJson expression
  unless values.length == names.length do throw "input count"
  let qs ← values.mapM fun (n,d) => do
    let some num := n.toInt? | throw "invalid numerator"
    let some den := d.toNat? | throw "invalid denominator"
    if den = 0 then throw "zero denominator"
    return Rat.divInt num den
  let args := names.zip qs
  let some q := interpret (fun name => args.lookup name) term | return Json.null
  let some observed := Portable.Rational.observe q | throw "binary64 overflow"
  return toJson [toString q.num, toString q.den, toString observed.bits]

end Portable.Certification.Specification
