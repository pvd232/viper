import Portable.Certification.Projection
import Portable.GeometryDecoder
import Portable.Mapping
import Portable.Statistics
import Portable.Selection

/-! Decode a v2 expression once. Local variables are supplied only on application. -/
namespace Portable.Rational.Tree

open Lean (Json)
open Portable.Certification.Projection (Member)

/-- A binding supplies either an exact scalar or an authenticated source group. -/
abbrev Input := Sum Rat (List Member)
inductive Kind where
  | scalar
  | vector (axis : Axis)

def Kind.Value : Kind → Type
  | .scalar => Rat
  | .vector a => Row a

/-- The environment contains only enclosing map and zip arguments. -/
inductive Term (E : Type) where
  | one (k : Kind) (run : E → Option k.Value)
  | many (k : Kind) (labels : Option Axis) (size : Nat) (run : E → Option (Series k.Value))

abbrev Scope (E : Type) := String → Option (Term E)
abbrev Read := StateT (List String) (Except String)

/-- Enter a local scope while retaining access to enclosing arguments. -/
private def outer {E F : Type} (env : Scope E) (get : F → E) (name : String) :
    Option (Term F) := do
  let .one k f ← env name | none
  return .one k (f ∘ get)

/-- Record source references in traversal order, including repeated uses. -/
private def external (inputs : List (String × Input)) (name : String) : Read Input := do
  if name.isEmpty then throw "empty binding"
  let some value := inputs.lookup name | throw "invalid scalar bindings"
  modify (name :: ·)
  return value

/-- The scalar decoder validates this payload as a reduced rational. -/
abbrev EncodedRat := Json

/-- One wire layer. Children remain JSON until read with their own scope and budget. -/
inductive Layer where
  | literal (value : EncodedRat)
  | scalarInput (binding : String)
  | add (left right : Json)
  | sub (left right : Json)
  | mul (left right : Json)
  | div (left right : Json)
  | dot (left right : Json)
  | squaredDistance (left right : Json)
  | power (base : Json) (exponent : Int)
  | select (binding : String) (positions : List Nat)
  | index (source : Json) (index : Nat)
  | vectorInput (axis : List String) (binding : String)
  | tabulate (axis : List String) (cells : List Json)
  | coordinate (vector : Json) (name : String)
  | coordinates (vector : Json)
  | map (source body : Json)
  | zipWith (left right body : Json)
  | sum (source : Json)
  | product (source : Json)
  | count (source : Json)
  | mean (source : Json)
  | populationVariance (source : Json)
  deriving Lean.FromJson, Lean.ToJson

/-- Adapt the flat v2 tag to Lean's derived constructor codec. The reader
requires all named fields. Comparing widths also rejects extra fields. -/
def readLayer (node : Json) : Except String Layer := do
  let tag ← (← node.getObjVal? "op").getStr?
  let fields := (← node.getObj?).erase "op"
  let layer : Layer ← Lean.fromJson? (Json.mkObj [(tag, .obj fields)])
  let expected ← (Lean.toJson layer).getObjVal? tag
  if fields.size != (← expected.getObj?).size then throw "unexpected expression fields"
  return layer

private def scalar {E : Type} : Term E → Except String (E → Option Rat)
  | .one .scalar f => return f
  | _ => throw "expected scalar"

/-- Operations on already typed operands. The reader supplies the same scopes,
strict arguments and source lookups to either interpretation. -/
structure Operations where
  select : {α : Type} → (Nat → Option α) → List Nat → Option (List (Occurrence α))
  index : {α : Type} → Option (List α) → Nat → Option α
  tabulate : (a : Axis) → List (Option Rat) → Option (Row a)
  coordinate : {a : Axis} → Row a → String → Option Rat
  map : {α β : Type} → Option (α → Option β) → Series α → Option (Series β)
  zip : {α β γ : Type} → Option (α × β → Option γ) → Series α → Series β → Option (Series γ)
  count : {α : Type} → List α → Rat
  fold : Reduction → List Rat → Rat
  columns : (a : Axis) → Reduction → List (Row a) → Row a
  mean : List (Option Rat) → Option Rat
  meanRows : {a : Axis} → List (Option (Row a)) → Option (Row a)
  variance : List (Option Rat) → Option Rat
  power : Option Rat → Int → Option Rat
  dot : {a : Axis} → Row a → Row a → Rat
  distance : {a : Axis} → Row a → Row a → Rat

/-- The production entry point fixes these implementations internally. -/
def named : Operations where
  select := @select
  index := @index
  tabulate := tabulate
  coordinate := @coordinate
  map := @mapChecked
  zip := @zipWithChecked
  count := fun xs => xs.length
  fold := Reduction.apply
  columns := columns
  mean := mean
  meanRows := @meanRows
  variance := populationVariance
  power := power
  dot := @dot
  distance := @Portable.Rational.squaredDistance

/-- The two axes must agree by name and order before any arithmetic. -/
private def binary {E : Type} (ops : Operations) (op : Layer) (left right : Term E) : Except String (Term E) := do
  match left, right with
  | .one .scalar x, .one .scalar y =>
    let f : Rat → Rat → Option Rat ← match op with
      | .add .. => pure fun a b => some (a + b)
      | .sub .. => pure fun a b => some (a - b)
      | .mul .. => pure fun a b => some (a * b)
      | .div .. => pure quotient
      | _ => throw "expected vectors"
    return .one .scalar fun e => do f (← x e) (← y e)
  | .one (.vector a) u, .one (.vector b) v =>
    if h : a.names = b.names then
      let f : Row a → Row a → Rat ← match op with
        | .dot .. => pure ops.dot
        | .squaredDistance .. => pure ops.distance
        | _ => throw "expected scalars"
      return .one .scalar fun e => do
        let x ← u e
        let y ← v e
        return f x ⟨y.values.cast (congrArg List.length h.symm)⟩
    throw "different coordinate order"
  | _, _ => throw "incompatible operands"

/-- Counting still evaluates the sequence. The result axis survives an empty sum. -/
private def reduce {E : Type} (ops : Operations) (op : Layer) (source : Term E) : Except String (Term E) := do
  let .many k _ _ run := source | throw "expected sequence"
  if let .count _ := op then
    return .one .scalar fun e => do return ops.count (← run e).values
  match k, run with
  | .scalar, run =>
    return .one .scalar fun e => do
      let xs : List Rat := (← run e).values
      match op with
      | .sum _ => return ops.fold .sum xs
      | .product _ => return ops.fold .product xs
      | .mean _ => ops.mean (xs.map some)
      | .populationVariance _ => ops.variance (xs.map some)
      | _ => none
  | .vector a, run =>
    let f : List (Row a) → Option (Row a) ← match op with
      | .sum _ => pure (some ∘ ops.columns a .sum)
      | .product _ => pure (some ∘ ops.columns a .product)
      | .mean _ => pure fun rows => ops.meanRows (rows.map some)
      | _ => throw "expected scalar sequence"
    return .one (.vector a) fun e => do f (← run e).values

/-- Every child, including a body, inherits the remaining depth. -/
def read (axis : Axis) (inputs : List (String × Input)) (depth : Nat) {E : Type}
    (env : Scope E) (node : Json) (ops : Operations := named) : Read (Term E) := do
  match depth with
  | 0 => throw "expression exceeds depth limit"
  | n + 1 =>
    let layer ← readLayer node
    let child := fun item => read axis inputs n env item ops
    let row := fun (m : Member) => ops.tabulate axis (m.words.toList.map Portable.Exact.decodeWord)
    match layer with
    | .literal _ =>
      let .literal q ← readNode 1 node | throw "invalid literal"
      return .one .scalar fun _ => some q
    | .scalarInput name =>
      if let some t := env name then return .one .scalar (← scalar t)
      let .inl q ← external inputs name | throw "expected scalar binding"
      return .one .scalar fun _ => some q
    | .vectorInput names name =>
      if let some t := env name then
        let .one (.vector a) _ := t | throw "expected local vector"
        if a.names != names then throw "different coordinate order"
        return t
      if names != axis.names then throw "different coordinate order"
      let .inr group ← external inputs name | throw "expected source group"
      let [m] := group | throw "expected singleton"
      return .one (.vector axis) fun _ => row m
    | .select name ps =>
      if (env name).isSome then throw "expected external source"
      let .inr group ← external inputs name | throw "expected source group"
      let some items := ops.select (fun p => group.find? (·.column == p)) ps
        | throw "invalid selection"
      let some rows := items.mapM (fun x => row x.value) | throw "invalid row"
      return .many (.vector axis) none ps.length fun _ => some ⟨none, rows⟩
    | .add l r | .sub l r | .mul l r | .div l r | .dot l r | .squaredDistance l r =>
      binary ops layer (← child l) (← child r)
    | .power base k =>
      let f ← scalar (← child base)
      return .one .scalar fun e => ops.power (f e) k
    | .tabulate names cells =>
      let some a := Axis.fromNames names | throw "duplicate coordinate"
      if cells.length != a.names.length then throw "wrong tabulation width"
      let fs ← cells.mapM fun cell => do scalar (← child cell)
      return .one (.vector a) fun e => ops.tabulate a (fs.map (· e))
    | .coordinates v =>
      let .one (.vector a) f ← child v | throw "expected vector"
      return .many .scalar (some a) a.names.length fun e => do
        return ⟨some a, (← f e).values.toList⟩
    | .coordinate v name =>
      let .one (.vector a) f ← child v | throw "expected vector"
      if name ∉ a.names then throw "unknown coordinate"
      return .one .scalar fun e => (f e).bind (ops.coordinate · name)
    | .index source i =>
      let .many k _ size f ← child source | throw "expected sequence"
      if i ≥ size then throw "invalid index"
      return .one k fun e => ops.index ((f e).map Series.values) i
    | .sum xs | .product xs | .mean xs | .count xs | .populationVariance xs =>
      reduce ops layer (← child xs)
    | .map source bodyNode =>
      let .many k a size f ← child source | throw "expected sequence"
      let scope : Scope (E × k.Value) := fun key =>
        if key == "x" then some (.one k (some ∘ Prod.snd)) else outer env Prod.fst key
      let .one out body ← read axis inputs n scope bodyNode ops
        | throw "expected element body"
      return .many out a size fun e => do
        ops.map (some fun x => body (e, x)) (← f e)
    | .zipWith left right bodyNode =>
      let .many k a size f ← child left | throw "expected sequence"
      let .many l b width g ← child right | throw "expected sequence"
      if size != width || a.map Axis.names != b.map Axis.names then throw "unaligned zip"
      let scope : Scope (E × k.Value × l.Value) := fun key => match key with
        | "x" => some (.one k fun p => some p.2.1)
        | "y" => some (.one l fun p => some p.2.2)
        | _ => outer env Prod.fst key
      let .one out body ← read axis inputs n scope bodyNode ops
        | throw "expected element body"
      return .many out a size fun e => do
        ops.zip (some fun xy => body (e, xy)) (← f e) (← g e)

/-- Start with no local variables and one depth budget for the entire tree. -/
def parse (formula : Json) (axis : Axis) (inputs : List (String × Input))
    (ops : Operations := named) : Except String (Term Unit × List String) := do
  (read axis inputs 64 (fun _ => none) (← readV2Root formula) ops).run []

/-- The report boundary consumes a single exact scalar. -/
def runWith (ops : Operations) (formula : Json) (axis : Axis) (inputs : List (String × Input)) :
    Except String (Option Rat) := do
  let (term, names) ← parse formula axis inputs ops
  if names.reverse.eraseDups = inputs.map Prod.fst then
    return (← scalar term) ()
  else throw "invalid scalar bindings"

/-- A request cannot choose its own arithmetic. -/
def run := runWith named

/-- Successful evaluation requires a scalar root, the exact first-use binding
order and a defined result. A vector can only be an intermediate value. -/
theorem run_iff (formula : Json) (axis : Axis) (inputs : List (String × Input)) (q : Rat) :
    run formula axis inputs = .ok (some q) ↔
      ∃ p f, parse formula axis inputs = .ok p ∧
        p.2.reverse.eraseDups = inputs.map Prod.fst ∧ scalar p.1 = .ok f ∧ f () = some q := by
  unfold run runWith
  generalize parse formula axis inputs = result
  cases result with
  | error => simp [Bind.bind, Except.bind]
  | ok pair =>
    obtain ⟨t, names⟩ := pair
    simp only [Bind.bind, Except.bind, Except.ok.injEq]
    by_cases h : names.reverse.eraseDups = inputs.map Prod.fst
    · rw [ite_eq_left h]
      cases hs : scalar t <;> simp [hs, h, pure, Except.pure]
    · rw [ite_eq_right h]
      simp [h, throw]

end Portable.Rational.Tree
