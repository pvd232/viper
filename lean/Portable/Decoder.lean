import Lean.Data.Json
import Portable.Output

/-!
# Read a portable metric from Python

The caller sends a version number and a formula. We rebuild the formula
one operation at a time. Reading it needs the column names, but the actual
weights can arrive later.
-/

namespace Portable.Decoder
open Lean (Json)

/-- Read a required field. Its expected Lean type determines how to parse it. -/
private def field {α : Type} [Lean.FromJson α]
    (obj : Json) (name : String) : Except String α := do
  Lean.fromJson? (← obj.getObjVal? name)

/-- Reject extra fields. The calls to field check every required name. -/
private def checkSize (obj : Json) (count : Nat) : Except String Unit := do
  let fields ← obj.getObj?
  if fields.size != count then
    throw s!"expected {count} fields, received {fields.size}"

/-! ## What a correct translation must preserve

Read each rule from the Lean expression on the left to the JSON fields on
the right. A subtraction must keep both children in order, even when they
evaluate to the same number. A mean must keep every row number in order.
-/

/-- The numerator and denominator in the file must be the two stored integers. -/
def SameFraction (obj : Json) (factor : Rat) : Prop :=
  field obj "numerator" = .ok factor.num ∧
  field obj "denominator" = .ok factor.den

/-- Compare an expression with its source, one operation at a time. -/
def Matches : {s : Shape} → Expr s → Json → Prop
  | _, .input name columns, obj =>
    field obj "op" = .ok "input" ∧
    field obj "role" = .ok name ∧ field obj "axis" = .ok columns
  | _, .mean name columns rows, obj =>
    field obj "op" = .ok "mean" ∧
    field obj "collection_name" = .ok name ∧
    field obj "axis" = .ok columns ∧ field obj "expected_positions" = .ok rows
  | _, .vsub left right, obj =>
    field obj "op" = .ok "vsub" ∧
    Matches left (obj.getObjValD "left") ∧ Matches right (obj.getObjValD "right")
  | _, .dot left right, obj =>
    field obj "op" = .ok "dot" ∧
    Matches left (obj.getObjValD "left") ∧ Matches right (obj.getObjValD "right")
  | _, .add left right, obj =>
    field obj "op" = .ok "add" ∧
    Matches left (obj.getObjValD "left") ∧ Matches right (obj.getObjValD "right")
  | _, .sub left right, obj =>
    field obj "op" = .ok "sub" ∧
    Matches left (obj.getObjValD "left") ∧ Matches right (obj.getObjValD "right")
  | _, .scale factor operand, obj =>
    field obj "op" = .ok "scale" ∧ SameFraction (obj.getObjValD "factor") factor ∧
    Matches operand (obj.getObjValD "operand")

/-- Keep the equality from a successful read. Lean erases the proof at runtime. -/
private def observed {α : Type} (action : Except String α) :
    Except String { value : α // action = .ok value } :=
  match action with
  | .ok value => .ok ⟨value, rfl⟩
  | .error message => .error message

/-- Build the exact fraction directly from its two checked integers. -/
private def fraction (obj : Json) :
    Except String { factor : Rat // SameFraction obj factor } := do
  checkSize obj 2
  let ⟨num, hNum⟩ ← observed (field obj "numerator" : Except String Int)
  let ⟨den, hDen⟩ ← observed (field obj "denominator" : Except String Nat)
  if positive : den ≠ 0 then
    if reduced : num.natAbs.Coprime den then
      return ⟨Rat.mk' num den positive reduced, hNum, hDen⟩
    else
      throw "the fraction must be in lowest terms"
  else
    throw "the denominator must be positive"

/-- A vector carries the column names read from its source and the proof for that source. -/
private structure VectorTerm (obj : Json) where
  /-- Column names in their original order. -/
  columns : List String
  /-- The formula that produces weights in that order. -/
  expr : Expr (.vector columns)
  /-- This formula describes the JSON object that supplied it. -/
  correct : Matches expr obj

/-- Give the right vector the left vector's type after checking their column names. -/
private def align {obj : Json} (columns : List String) (right : VectorTerm obj) :
    Except String { expr : Expr (.vector columns) // Matches expr obj } := do
  let ⟨names, expr, correct⟩ := right
  if same : names = columns then
    return same ▸ (⟨expr, correct⟩ : { e : Expr (.vector names) // Matches e obj })
  else
    throw "the vectors have different column names or column order"

/-- Each child consumes one level of the depth limit. -/
private def vector (depth : Nat) (obj : Json) : Except String (VectorTerm obj) := do
  match depth with
  | 0 => throw "vector formula exceeds the depth limit"
  | remaining + 1 =>
    match tag : (field obj "op" : Except String String) with
    | .error message => throw message
    | .ok "input" =>
      checkSize obj 3
      let ⟨name, role⟩ ← observed (field obj "role" : Except String String)
      let ⟨columns, axis⟩ ← observed (field obj "axis" : Except String (List String))
      if name.isEmpty then throw "missing input name"
      return ⟨columns, .input name columns, tag, role, axis⟩
    | .ok "mean" =>
      checkSize obj 4
      let ⟨name, source⟩ ← observed (field obj "collection_name" : Except String String)
      let ⟨columns, axis⟩ ← observed (field obj "axis" : Except String (List String))
      let ⟨rows, positions⟩ ← observed (field obj "expected_positions" : Except String (List Nat))
      if name.isEmpty then throw "missing collection name"
      if rows.isEmpty then throw "a mean needs at least one row"
      if rows.eraseDups != rows then throw "a mean lists a row twice"
      return ⟨columns, .mean name columns rows, tag, source, axis, positions⟩
    | .ok "vsub" =>
      checkSize obj 3
      let left ← vector remaining (obj.getObjValD "left")
      let right ← vector remaining (obj.getObjValD "right")
      let ⟨aligned, correct⟩ ← align left.columns right
      return ⟨left.columns, .vsub left.expr aligned, tag, left.correct, correct⟩
    | .ok op => throw s!"expected a vector operation, received {op}"

/-- A scalar comes with a proof about the precise JSON subtree we just read. -/
private def scalar (depth : Nat) (obj : Json) :
    Except String { expr : Expr .scalar // Matches expr obj } := do
  match depth with
  | 0 => throw "scalar formula exceeds the depth limit"
  | remaining + 1 =>
    checkSize obj 3
    match tag : (field obj "op" : Except String String) with
    | .error message => throw message
    | .ok "dot" =>
      let left ← vector remaining (obj.getObjValD "left")
      let right ← vector remaining (obj.getObjValD "right")
      let ⟨aligned, correct⟩ ← align left.columns right
      return ⟨.dot left.expr aligned, tag, left.correct, correct⟩
    | .ok "add" =>
      let ⟨left, lhs⟩ ← scalar remaining (obj.getObjValD "left")
      let ⟨right, rhs⟩ ← scalar remaining (obj.getObjValD "right")
      return ⟨.add left right, tag, lhs, rhs⟩
    | .ok "sub" =>
      let ⟨left, lhs⟩ ← scalar remaining (obj.getObjValD "left")
      let ⟨right, rhs⟩ ← scalar remaining (obj.getObjValD "right")
      return ⟨.sub left right, tag, lhs, rhs⟩
    | .ok "scale" =>
      let ⟨factor, exactFactor⟩ ← fraction (obj.getObjValD "factor")
      let ⟨operand, child⟩ ← scalar remaining (obj.getObjValD "operand")
      return ⟨.scale factor operand, tag, exactFactor, child⟩
    | .ok op => throw s!"expected a scalar operation, received {op}"

/-- The file must declare the operation vocabulary this reader implements. -/
def VersionOne (obj : Json) : Prop :=
  (field obj "version" : Except String Nat) = .ok 1

/-- Keep the version check available to both correctness proofs. -/
private def checkVersion (obj : Json) : Except String {_unit : Unit // VersionOne obj} := do
  match h : (field obj "version" : Except String Nat) with
  | .ok 1 => return ⟨(), h⟩
  | .ok version => throw s!"unsupported formula version {version}"
  | .error message => throw message

/-- The version and the entire scalar formula agree with the parsed document. -/
def Describes (text : String) (expr : Expr .scalar) : Prop :=
  ∃ obj, Json.parse text = .ok obj ∧ VersionOne obj ∧
    Matches expr (obj.getObjValD "expression")

/-- Build the expression and its proof together so every recursive step is checked. -/
private def readFormula (text : String) (maxDepth : Nat) :
    Except String { e : Expr .scalar // Describes text e } := do
  let ⟨obj, parsed⟩ ← observed (Json.parse text)
  checkSize obj 2
  let ⟨_, version⟩ ← checkVersion obj
  let ⟨expr, correct⟩ ← scalar maxDepth (obj.getObjValD "expression")
  return ⟨expr, obj, parsed, version, correct⟩

/-- Project the value for callers that only need the expression. -/
def decode (text : String) (maxDepth : Nat) : Except String (Expr .scalar) :=
  (readFormula text maxDepth).map Subtype.val

/-- If the caller received a value, the proof built with it applies to that value. -/
private theorem projected {α : Type} {P : α → Prop}
    (read : Except String { value : α // P value }) (value : α)
    (success : read.map Subtype.val = .ok value) : P value := by
  cases read with
  | error message => contradiction
  | ok result =>
    change Except.ok result.val = (Except.ok value : Except String _) at success
    rw [← Except.ok.inj success]
    exact result.property

/-- A successful standalone read preserves the complete formula from the JSON. -/
theorem decode_correct (text : String) (maxDepth : Nat) (expr : Expr .scalar)
    (success : decode text maxDepth = .ok expr) : Describes text expr := by
  exact projected (readFormula text maxDepth) expr success

/-- Read the binary32 weights for one vector or one row of a collection. -/
private def binding (obj : Json) : Except String Exact.Binding := do
  checkSize obj 4
  let name : String ← field obj "role"
  let position : Option Nat ← field obj "position"
  let columns : List String ← field obj "axis"
  let words : Array Nat ← field obj "words"
  let role :=
    match position with
    | none => Exact.InputRole.single name
    | some row => Exact.InputRole.member name row
  return Exact.Binding.mk role columns words

/-- Each name and formula must match its own position in the JSON list. -/
def MatchesFields : List Json → Optimization.Request → Prop
  | [], [] => True
  | obj :: rest, (name, expr) :: tail =>
    field obj "name" = .ok name ∧ Matches expr (obj.getObjValD "expression") ∧
    MatchesFields rest tail
  | _, _ => False

/-- Reading the head and tail separately preserves order, including equal scores. -/
private def formulas (depth : Nat) : (fields : List Json) →
    Except String { request : Optimization.Request // MatchesFields fields request }
  | [] => .ok ⟨[], True.intro⟩
  | obj :: rest => do
    checkSize obj 2
    let ⟨name, label⟩ ← observed (field obj "name" : Except String String)
    if name.isEmpty then throw "missing output name"
    let ⟨expr, correct⟩ ← scalar depth (obj.getObjValD "expression")
    let ⟨tail, later⟩ ← formulas depth rest
    return ⟨(name, expr) :: tail, label, correct, later⟩

/-- The caller supplies the formulas and data independently of the proposed answers. -/
structure Job where
  /-- Named results in the order the caller expects. -/
  request : Optimization.Request
  /-- Original input rows, including the bits of every weight. -/
  inputs : List Exact.Binding

/-- The exact version, field names, order and formulas in the request file. -/
def DescribesRequest (text : String) (request : Optimization.Request) : Prop :=
  ∃ obj fields, Json.parse text = .ok obj ∧ VersionOne obj ∧
    field obj "fields" = .ok fields ∧ MatchesFields fields request

/-- Retain the proof until the whole request and all its input rows have been read. -/
private def checkedJob (text : String) (maxDepth : Nat) :
    Except String { job : Job // DescribesRequest text job.request } := do
  let ⟨obj, parsed⟩ ← observed (Json.parse text)
  checkSize obj 3
  let ⟨_, version⟩ ← checkVersion obj
  let ⟨fields, listed⟩ ← observed (field obj "fields" : Except String (List Json))
  let rows : List Json ← field obj "inputs"
  if fields.isEmpty then throw "a request needs at least one result"
  let ⟨request, correct⟩ ← formulas maxDepth fields
  let names := request.map Prod.fst
  if names.eraseDups != names then throw "duplicate output name"
  let inputs ← rows.mapM binding
  return ⟨Job.mk request inputs, obj, fields, parsed, version, listed, correct⟩

/-- Read a version 1 request and the inputs used to evaluate it. -/
def readJob (text : String) (maxDepth : Nat) : Except String Job :=
  (checkedJob text maxDepth).map Subtype.val

/-- Every formula used by the verifier has the same structure as its JSON source. -/
theorem readJob_correct (text : String) (maxDepth : Nat) (job : Job)
    (success : readJob text maxDepth = .ok job) : DescribesRequest text job.request := by
  exact projected (checkedJob text maxDepth) job success

/-- Read exactly two entries per answer, matching the original restart result. -/
private def answer (obj : Json) : Except String (String × Output.Outcome) := do
  let pair ← obj.getArr?
  match pair.toList with
  | [label, value] =>
    let name ← label.getStr?
    let bits ← value.getNat?
    if bits >= 2^64 then throw "result exceeds 64 bits"
    return (name, Output.Outcome.binary64 bits)
  | _ => throw "expected a result name and its binary64 bits"

/-- Preserve field order. The verifier detects omitted, extra and swapped answers. -/
def readMetricResult (text : String) : Except String Output.MetricResult := do
  let fields ← (← Json.parse text).getArr?
  fields.toList.mapM answer

/-- A malformed file raises an error. A well-formed, incorrect result returns false. -/
def verify (request result : String) (maxDepth : Nat) : Except String Bool := do
  let job ← readJob request maxDepth
  let answers ← readMetricResult result
  return Output.verify job.request job.inputs answers

/--
After decoding, the checker accepts exactly the ordered, correctly rounded result.
This proof concerns the values Lean read. The caller must still supply the right files.
-/
theorem verify_iff (request result : String) (maxDepth : Nat)
    (job : Job) (answers : Output.MetricResult)
    (hJob : readJob request maxDepth = .ok job)
    (hResult : readMetricResult result = .ok answers) :
    verify request result maxDepth = .ok true ↔
      Output.canonical job.request job.inputs = some answers := by
  unfold verify
  rw [hJob, hResult]
  change (Except.ok (Output.verify job.request job.inputs answers) :
    Except String Bool) = .ok true ↔ _
  rw [Except.ok.injEq]
  exact Output.verify_iff job.request job.inputs answers

end Portable.Decoder
