import Portable.Certification.Frontends

/-! Interpret the restricted source as a straight-line array computation.
No V2 constructors, expression decoder, planner or optimized kernels participate
in this interpreter. Read each occurrence in order and round at the roots only. -/
namespace Portable.Certification.Translation
open Lean (Json toJson fromJson?)
open Portable.Certification.Projection (Member)
open Portable.Rational (observe Observation)
open Portable.Certification.Rational (exactWith)

abbrev Groups := List (List Member)
abbrev Answers := List (String × Rat)
abbrev Roots := List (String × Json)

private inductive ArrayValue where
  | scalar (x : Rat)
  | vector (xs : List Rat)
  | matrix (rows : List (List Rat))

private def readArray (shape : List Nat) (rows : List Member) : Option ArrayValue := do
  let values ← rows.mapM fun m => m.words.toList.mapM Portable.Exact.decodeWord
  match shape, values with
  | [], [[x]] => return .scalar x
  | [n], [xs] =>
    guard (xs.length = n)
    return .vector xs
  | [m,n], xs =>
    guard (xs.length = m ∧ xs.all (fun row => row.length == n))
    return .matrix xs
  | _, _ => none

private def takeArg (env : Array ArrayValue) : Operand → Option ArrayValue
  | .ref i => env[i]?
  | .integer n => some (.scalar n)
  | .fraction n d _ => if d = 0 then none else some (.scalar ((n : Rat) / d))
  | .flag _ => none

private def avg (xs : List Rat) : Option Rat := do
  guard (!xs.isEmpty)
  return xs.sum / (xs.length : Rat)

private def scalarOp (op : String) (a b : Rat) : Option Rat := do
  match op with
  | "add" => return a + b
  | "subtract" => return a - b
  | "multiply" => return a * b
  | "divide" =>
    guard (b ≠ 0)
    return a / b
  | _ => none

private def powerOf (x : Rat) (k : Int) : Option Rat := do
  guard (k < 0 → x ≠ 0)
  let y := x ^ k.natAbs
  return if k < 0 then 1 / y else y

private def aggregate (op : String) (xs : List Rat) : Option Rat := do
  match op with
  | "mean" => avg xs
  | "sum" => return xs.sum
  | "prod" => return xs.prod
  | "var" =>
    let center ← avg xs
    avg (xs.map fun q => (q - center)^2)
  | _ => none

private def operation (width : Nat) (env : Array ArrayValue) (c : Call) :
    Option ArrayValue := do
  let get := takeArg env
  match c.op, c.args with
  | "index", [x, .integer (.ofNat i)] =>
    let .vector xs ← get x | none
    return .scalar (← xs[i]?)
  | "power", [x, .integer k] =>
    match ← get x with
    | .scalar a => return .scalar (← powerOf a k)
    | .vector xs => return .vector (← xs.mapM (powerOf · k))
    | _ => none
  | op, [x, y] =>
    match ← get x, ← get y with
    | .vector a, .vector b =>
      guard (a.length = b.length)
      match op with
      | "dot" => return .scalar (a.zipWith (· * ·) b).sum
      | _ => return .vector (← (a.zip b).mapM fun (x,y) => scalarOp op x y)
    | .scalar a, .scalar b => return .scalar (← scalarOp op a b)
    | _, _ => none
  | op, [x] =>
    match ← get x with
    | .matrix rows =>
      guard (!rows.isEmpty && op != "var")
      return .vector (← (List.range width).mapM fun i => do
        aggregate op (← rows.mapM fun row => row[i]?))
    | .vector xs => return .scalar (← aggregate op xs)
    | _ => none
  | _, _ => none

/-- No dead-code elimination or fusion. A failed slot invalidates the call. -/
def source (p : Normal) (groups : Groups) : Option Answers := do
  guard (p.inputs.length = groups.length)
  let mut slots := #[]
  for (_, shape) in p.inputs, rows in groups do
    slots := slots.push (← readArray shape rows)
  for c in p.calls do
    slots := slots.push (← operation p.axis.length slots c)
  p.outputs.mapM fun (label, i) => do
    let .scalar value ← slots[i]? | none
    return (label, value)

/-- Decode the actual proposed V2 roots through the production interpreter.
The decoder independently checks the supplied first-use sequence. -/
def target (b : Bindings) (groups : Groups) (roots : Roots)
    (uses : List (List String)) : Option Answers := do
  guard (roots.length = uses.length ∧ b.names.length = groups.length)
  let table := b.names.zip groups
  (roots.zip uses).mapM fun ((label, expr), names) => do
    let args ← names.mapM fun name => do
      if name ∈ b.scalars then
        -- A rank-zero input occupies the single coordinate of its selected row.
        -- Resolve it through the same eager binding as the exact plan reader.
        let [labelName] := b.axis | none
        let row := Json.mkObj [("op", toJson "vectorInput"), ("binding", toJson name),
          ("axis", toJson b.axis)]
        let cell := Json.mkObj [("op", toJson "coordinate"), ("vector", row),
          ("name", toJson labelName)]
        let definition := Json.mkObj [("version", toJson 2), ("expression", cell)]
        return toJson [toJson name, toJson [name], definition]
      else return toJson [name]
    let picked ← names.mapM fun name => table.lookup name
    let formula := Json.mkObj [("version", toJson 2), ("expression", expr)]
    let value ← (exactWith Portable.Rational.Tree.named formula args b.axis picked).toOption.join
    return (label, value)

/-- Compare exact fractions with their labels, before any binary64 encoding. -/
def reconcile : Answers → Answers → Bool
  | [], [] => true
  | a :: xs, b :: ys => decide (a = b) && reconcile xs ys
  | _, _ => false

theorem reconcile_iff (xs ys : Answers) : reconcile xs ys = true ↔ xs = ys := by
  induction xs generalizing ys with
  | nil => cases ys <;> simp [reconcile]
  | cons a xs ih => cases ys <;> simp [reconcile, ih]

def agree : Option Answers → Option Answers → Bool
  | none, none => true
  | some xs, some ys => reconcile xs ys
  | _, _ => false

theorem agree_iff (x y : Option Answers) : agree x y = true ↔ x = y := by
  cases x <;> cases y <;> simp [agree, reconcile_iff]

def encode (xs : Answers) : Option (List (String × Rat × Observation)) :=
  xs.mapM fun (name, q) => do return (name, q, ← observe q)

def fieldsOf (roots : Roots) : Fields := roots.map fun (k, v) => (k, v.compress)

def consistent (p : Program) (b : Bindings) (t : Trace) (g : Groups)
    (roots : Roots) (uses : List (List String)) : Bool :=
  validate p b t (fieldsOf roots) &&
    decide (g.map (List.map Member.column) = b.rows) &&
    agree ((normalize p b).bind (source · g)) (target b g roots uses)

/-- For every checked binding the restricted source and actual V2 decoder
agree on the entire domain, ordered fractions, signs and once-rounded words.
Agreement on an undefined result authorizes no observation. -/
theorem source_equivalence (p : Program) (b : Bindings) (t : Trace) (g : Groups)
    (roots : Roots) (uses : List (List String))
    (ok : consistent p b t g roots uses = true) :
    validate p b t (fieldsOf roots) = true ∧
    g.map (List.map Member.column) = b.rows ∧
    (normalize p b).bind (source · g) = target b g roots uses ∧
    ((normalize p b).bind (source · g)).bind encode = (target b g roots uses).bind encode := by
  simp only [consistent, Bool.and_eq_true, decide_eq_true_eq, agree_iff] at ok
  exact ⟨ok.1.1, ok.1.2, ok.2, congrArg (·.bind encode) ok.2⟩

def release (p : Program) (b : Bindings) (t : Trace) (g : Groups)
    (roots : Roots) (uses : List (List String)) : Option (List (String × Rat × Observation)) :=
  if validate p b t (fieldsOf roots) && decide (g.map (List.map Member.column) = b.rows) then
    let actual := target b g roots uses
    if agree ((normalize p b).bind (source · g)) actual then actual.bind encode else none
  else none

theorem release_iff (p : Program) (b : Bindings) (t : Trace) (g : Groups)
    (roots : Roots) (uses : List (List String)) (xs : List (String × Rat × Observation)) :
    release p b t g roots uses = some xs ↔
      consistent p b t g roots uses = true ∧
      ((normalize p b).bind (source · g)).bind encode = some xs := by
  have decision : release p b t g roots uses =
      if consistent p b t g roots uses then (target b g roots uses).bind encode else none := by
    unfold release consistent
    split <;> rename_i h <;> simp [h]
  rw [decision]
  cases h : consistent p b t g roots uses with
  | false => simp
  | true =>
    rw [(source_equivalence _ _ _ _ _ _ h).2.2.2]
    simp

def checkSource (raw : Json) : Except String (Option Json) := do
  let [program, bindings, fields, values, names] := (← raw.getArr?).toList
    | throw "expected source packet"
  let [src, observed] := (← (← Json.parse (← program.getStr?)).getArr?).toList
    | throw "expected source and observed trace"
  let p : Program ← decode src
  let t : Trace ← decode observed
  let b : Bindings ← decode bindings
  let g : Groups ← fromJson? values
  let roots : Roots ← fromJson? fields
  let uses : List (List String) ← fromJson? names
  let some xs := release p b t g roots uses | return none
  return some (toJson (xs.map fun (key, q, o) =>
    Json.arr #[toJson key, toJson (o.bits, o.negative), toJson q.num, toJson q.den]))

end Portable.Certification.Translation
