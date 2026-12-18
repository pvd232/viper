import Portable.Certification.RationalReplay

/-!
Replay the closed array program independently of Python's expression builder.
Python supplies the resolved, occurrence-ordered calls after checking the actual
framework trace. The checker consumes the unnormalized argument spellings.
A slot is a parameter or a previous result. There is no instruction for
an implicit cast, a broadcast or an eager floating-point intermediate.
-/

namespace Portable.Certification.Translation
open Lean (Json FromJson ToJson toJson fromJson?)
open Portable.Rational (observe)
open Portable.Rational.Tree (Operations named)
open Portable.Certification.Rational (expanded report readExactWith collection_expansions)

inductive Operand where
  | ref (slot : Nat)
  | integer (value : Int)
  | fraction (num : Int) (den : Nat) (negativeZero : Bool)
  | flag (value : Bool)
  deriving FromJson, ToJson, DecidableEq

structure Call where
  op : String
  args : List Operand
  options : List (String × Operand)
  deriving FromJson, ToJson, DecidableEq

structure Program where
  named : Bool
  specialization : String
  framework : String
  axis : List String
  inputs : List (String × List Nat)
  calls : List Call
  outputs : List (String × Nat)
  deriving FromJson, ToJson, DecidableEq

/-- The actual request supplies bindings and rows, independently of the calls. -/
structure Bindings where
  framework : String
  names : List String
  scalars : List String
  axis : List String
  rows : List (List Nat)
  deriving FromJson, ToJson, DecidableEq

private def node (op : String) (fields : List (String × Json)) : Json :=
  Json.mkObj (("op", toJson op) :: fields)

private def binary (op : String) (a b : Json) : Json :=
  node op [("left", a), ("right", b)]

private def reduce (op : String) (x : Json) : Json := node op [("source", x)]

/-- Vector intermediates use ordered scalar series. Preserve direct vector
operands until we know whether dot or squared distance applies. -/
private inductive Value where
  | scalar (term : Json)
  | vector (term : Json)
  | series (term : Json)
  | matrix (term : Json)
  | difference (left right : Json)
  | squares (left right : Json)

private def input (axis : List String) (rows : List Nat)
    (name : String) (shape : List Nat) : Option Value := do
  guard (!name.isEmpty && !rows.isEmpty)
  guard rows.Nodup
  let width := axis.length
  let binding := ("binding", toJson name)
  match shape with
  | [] =>
    guard (width = 1 ∧ rows.length = 1)
    return .scalar (node "scalarInput" [binding])
  | [n] =>
    guard (width = n ∧ rows.length = 1)
    return .vector (node "vectorInput" [binding, ("axis", toJson axis)])
  | [m,n] =>
    guard (width = n ∧ rows.length = m)
    return .matrix (node "select" [binding, ("positions", toJson rows)])
  | _ => none

private def literal (n : Int) (d : Nat) : Option Value := do
  guard (0 < d ∧ n.natAbs.Coprime d)
  let q := Json.mkObj [("numerator", toJson n), ("denominator", toJson d)]
  return .scalar (node "literal" [("value", q)])

private def resolve (slots : Array Value) : Operand → Option Value
  | .ref i => slots[i]?
  | .integer n => literal n 1
  | .fraction n d z => if z && n != 0 then none else literal n d
  | .flag _ => none

/-- A mathematical program uses one vocabulary for all three libraries.
Keep parameter shapes, row positions, operand occurrences and root order. -/
structure Normal where
  axis : List String
  inputs : List (String × List Nat)
  rows : List (List Nat)
  calls : List Call
  outputs : List (String × Nat)
  deriving DecidableEq

private def reductionOptions (framework op : String) (args : List Operand)
    (options : List (String × Operand)) : Option Bool := do
  let torch := framework == "PyTorch"
  let axis := if torch then "dim" else "axis"
  let keep := if torch then "keepdim" else "keepdims"
  let mut hasAxis := args == [.integer 0]
  guard (args.isEmpty || hasAxis)
  let mut corrected := false
  guard (options.map Prod.fst).Nodup
  for (key, v) in options do
    if key == axis then
      guard (!hasAxis && v == .integer 0)
      hasAxis := true
    else if key == keep then
      guard (v = .flag false)
    else
      guard (op == "var" && !corrected && v == .integer 0)
      guard (key == "correction" && framework != "NumPy" || key == "ddof" && !torch)
      corrected := true
  guard (op != "var" || !torch || corrected)
  return hasAxis

/-- Check defaults before erasing spelling differences. Only a parameter
can be a matrix. Every other admitted reduction is one dimensional. -/
def canonical (p : Program) (c : Call) : Option Call := do
  guard (!(c.op.startsWith "@") || p.framework != "NumPy")
  let op := if c.op.startsWith "." || c.op.startsWith "@" then
      (c.op.drop 1).toString else c.op
  if c.op.startsWith "." then guard (op ∈ ["mean", "sum", "prod", "var"])
  let first :: rest := c.args | none
  if op ∈ ["mean", "sum", "prod", "var"] then
    let .ref i := first | none
    let explicit ← reductionOptions p.framework op rest c.options
    if let some (_, [_, _]) := p.inputs[i]? then guard (explicit && op != "var")
    return ⟨op, [first], []⟩
  guard c.options.isEmpty
  if op == "square" then
    guard rest.isEmpty
    return ⟨"power", [first, .integer 2], []⟩
  return ⟨if op == "matmul" then "dot" else op, c.args, []⟩

private def coordinates (v : Json) : Json := node "coordinates" [("vector", v)]

private def localScalar (name : String) : Json :=
  node "scalarInput" [("binding", toJson name)]

private def pointwise (op : String) (a b : Json) : Json :=
  node "zipWith" [("left", a), ("right", b),
    ("body", binary op (localScalar "x") (localScalar "y"))]

private def exponent (term : Json) (k : Int) : Json :=
  node "power" [("base", term), ("exponent", toJson k)]

private def powers (xs : Json) (k : Int) : Json :=
  node "map" [("source", xs), ("body", exponent (localScalar "x") k)]

/-- Each body binds only its own slots. Source parameters remain outside the body. -/
private def elements : Value → Option Json
  | .vector row => some (coordinates row)
  | .series xs => some xs
  | .difference a b => some (pointwise "sub" (coordinates a) (coordinates b))
  | .squares a b => some (powers (pointwise "sub" (coordinates a) (coordinates b)) 2)
  | _ => none

private def reduction (op : String) (x : Value) : Option Value := do
  let tag := if op == "var" then "populationVariance" else if op == "prod" then "product" else op
  if let .matrix rows := x then
    guard (op ∈ ["mean", "sum", "prod"])
    return .vector (reduce tag rows)
  if let .squares a b := x then
    if op == "sum" then return .scalar (binary "squaredDistance" a b)
  return .scalar (reduce tag (← elements x))

private def power (x : Value) (k : Int) : Option Value := do
  if let .scalar a := x then return .scalar (exponent a k)
  if let .difference a b := x then
    if k == 2 then return .squares a b
  return .series (powers (← elements x) k)

private def combine (op : String) (a b : Value) : Option Value := do
  if let .vector l := a then
    if let .vector r := b then
      if op == "subtract" then return .difference l r
      if op == "dot" then return .scalar (binary "dot" l r)
  if op == "dot" then
    return .scalar (reduce "sum" (pointwise "mul" (← elements a) (← elements b)))
  let tag ← [("add","add"), ("subtract","sub"), ("multiply","mul"),
    ("divide","div")].lookup op
  if let .scalar l := a then
    let .scalar r := b | none
    return .scalar (binary tag l r)
  return .series (pointwise tag (← elements a) (← elements b))

private def step (p : Normal) (slots : Array Value) (c : Call) : Option Value := do
  let op := c.op
  let first :: rest := c.args | none
  let a ← resolve slots first
  if op ∈ ["mean", "sum", "prod", "var"] then return ← reduction op a
  match op, rest with
  | "index", [.integer (.ofNat i)] =>
    let name ← p.axis[i]?
    if let .vector v := a then
      return .scalar (node "coordinate" [("vector", v), ("name", toJson name)])
    return .scalar (node "index" [("source", ← elements a), ("index", toJson i)])
  | "power", [.integer k] => power a k
  | _, [y] => combine op a (← resolve slots y)
  | _, _ => none

/-- Keep operands in order. Each slot reference is a separate edge. -/
private def refs (c : Call) : List Nat :=
  c.args.filterMap fun arg => match arg with | .ref i => some i | _ => none

abbrev Fields := List (String × String)

/-- Reconstruct the ordered V2 roots without reading the proposed trees. -/
def normalize (p : Program) (b : Bindings) : Option Normal := do
  guard (p.framework = b.framework ∧ p.framework ∈ ["NumPy","PyTorch","JAX"])
  guard (p.axis = b.axis ∧ p.axis.Nodup)
  guard (p.inputs.map Prod.fst = b.names ∧ b.names.Nodup ∧ b.rows.length = p.inputs.length)
  guard ((p.inputs.filter fun i => i.2.isEmpty).map Prod.fst = b.scalars)
  guard (!p.outputs.isEmpty)
  guard (p.outputs.map Prod.fst).Nodup
  if !p.named then guard (p.outputs.map Prod.fst = ["value"])
  return ⟨p.axis, p.inputs, b.rows, ← p.calls.mapM (canonical p), p.outputs⟩

def lower (p : Normal) : Option Fields := do
  let mut slots := #[]
  for (name, shape) in p.inputs, rows in p.rows do
    slots := slots.push (← input p.axis rows name shape)
  for c in p.calls do
    guard (!(refs c).isEmpty)
    slots := slots.push (← step p slots c)
  p.outputs.mapM fun (label, i) => do
    guard (!label.isEmpty)
    let .scalar term ← slots[i]? | none
    return (label, term.compress)

def reconstruct (p : Program) (b : Bindings) : Option Fields :=
  (normalize p b).bind lower

/-- Each slot either supplies a field or feeds a strictly later operation.
The strict inequality rules out cycles masquerading as mutual use. -/
private def consumed (p : Program) (i : Nat) : Bool :=
  (p.outputs.any fun root => root.2 == i) ||
    p.calls.zipIdx.any fun (c, j) =>
      decide (j < p.calls.length ∧ i < p.inputs.length + j ∧ i ∈ refs c)

def covered (p : Program) : Bool :=
  (List.range (p.inputs.length + p.calls.length)).all (consumed p)

inductive ReachesOutput (p : Program) : Nat → Prop where
  | root (label : String) (i : Nat) (present : (label, i) ∈ p.outputs) :
      ReachesOutput p i
  | through (i j : Nat) (c : Call) (present : (c, j) ∈ p.calls.zipIdx)
      (edge : i ∈ refs c) (later : i < p.inputs.length + j)
      (path : ReachesOutput p (p.inputs.length + j)) : ReachesOutput p i

def accepts (p : Program) (b : Bindings) (fields : Fields) : Bool :=
  covered p && decide (reconstruct p b = some fields)

/-- A successful comparison identifies every root, including position and name. -/
theorem accepted_iff (p : Program) (b : Bindings) (fields : Fields) :
    accepts p b fields = true ↔ covered p = true ∧ reconstruct p b = some fields := by
  simp [accepts]

/-- Every parameter and intermediate occurrence reaches a requested output.
In particular, discarding an unused partial operation cannot erase a failure. -/
theorem all_occurrences (p : Program) (b : Bindings) (fields : Fields)
    (ok : accepts p b fields = true) (i : Nat) (bound : i < p.inputs.length + p.calls.length) :
    ReachesOutput p i := by
  have all := ((accepted_iff p b fields).mp ok).1
  have used := (List.all_eq_true.mp all) i (List.mem_range.mpr bound)
  simp only [consumed, Bool.or_eq_true, List.any_eq_true, beq_iff_eq, decide_eq_true_eq] at used
  rcases used with ⟨⟨label, k⟩, present, same⟩ | ⟨⟨c,j⟩, present, inRange, later, edge⟩
  · change k = i at same
    subst k
    exact .root label i present
  · exact .through i j c present edge later
      (all_occurrences p b fields ok (p.inputs.length + j) (by omega))
termination_by p.inputs.length + p.calls.length - i
decreasing_by omega

theorem reject_changed (p : Program) (b : Bindings) (x y : Fields)
    (ok : accepts p b x = true) (changed : x ≠ y) : accepts p b y = false := by
  simp [accepts, ((accepted_iff p b x).mp ok).2, changed]

/-- Interpret each canonical root with its authenticated binding document.
The document builder supplies the selected rows and first-use binding order.
This keeps exceptions, undefined values, exact rationals, signs and encodings. -/
def interpret (ops : Operations) (document : String → Json → Json) (fields : Fields) :=
  fields.map fun (label, text) => (label, report observe (do
    let expr ← Json.parse text
    readExactWith ops (document label expr)))

/-- The trusted boundary is the resolved program, the binding environment and
the decoding of their wire representation. The theorem starts at reconstruction.
It covers all inputs, including domain failures and final binary64 overflow. -/
theorem checked_lowering (p : Program) (b : Bindings) (fields : Fields)
    (document : String → Json → Json) (ok : accepts p b fields = true) :
    (reconstruct p b).map (interpret expanded document) =
      some (interpret named document fields) := by
  rw [((accepted_iff p b fields).mp ok).2, collection_expansions.1]
  rfl

/-- Read closed, typed instructions. Reject extra fields or lossy coercions. -/
def decode {α : Type} [FromJson α] [ToJson α] (raw : Json) : Except String α := do
  let parsed : α ← fromJson? raw
  if (toJson parsed).compress != raw.compress then throw "invalid source encoding"
  return parsed

end Portable.Certification.Translation
