import Ontology.Expressions
import Ontology.Wire
import Lean.Elab.Term
import Lean.Data.Json
import Occurrence
import Portable.Expression
import Portable.Rational
import Portable.ExpressionTree

/-!
Reflect the declarations used by the proofs. Emit data for the development
tool only. Runtime checkers never import the elaborator or the generator.

There are two different uses of Expr in this file. Lean.Expr is a term
that the elaborator can inspect. Portable.Expr is the metric language
described by some of those terms. The renderer receives plain data about
the latter, including which arguments refer to the same axis.
-/

namespace Schema
open Lean Meta

/-- Keep the exact domain type, including aliases such as Diagnostic.Roles. -/
private def observation : MetaM Json := do
  let name := ``Diagnostic.Observation
  let fields ← getStructureFields (← getEnv) name |>.mapM fun field => do
    let info ← getConstInfo (name ++ field)
    let type := info.type.bindingBody!
    let .const typeName _ := type
      | throwError "unsupported observation field {field} of type {type}"
    return toJson (field.toString, typeName.toString)
  return .arr fields

/-- Read closed wire aliases and the one generic result binder. -/
private def ontology : MetaM Json := do
  let records := #[``Ontology.Wire.ArtifactRef, ``Ontology.Wire.Definition,
    ``Ontology.Wire.Application, ``Ontology.Wire.Assignment, ``Ontology.Wire.Execution,
    ``Ontology.Wire.Data, ``Ontology.Wire.Verdict, ``Ontology.Wire.Recording, ``Ontology.Wire.Result, ``Ontology.Wire.History]
  let rows ← records.mapM fun name => do
    let fields ← getStructureFields (← getEnv) name |>.mapM fun field => do
      let info ← getConstInfo (name ++ field)
      forallTelescope info.type fun _ ty => do
        let binder ← if ty.isFVar then pure (← ty.fvarId!.getDecl).userName.getString!
          else if ty.isConst then pure ty.constName!.getString!
          else throwError "unsupported ontology expression {ty}"
        return (field.toString, binder)
    return (name.getString!, fields)
  let tags ← #[``Ontology.Wire.Purpose, ``Ontology.Wire.Decision, ``Ontology.Wire.DocumentKind, ``Ontology.Wire.ExecutionMode].mapM fun name => do
    return (name.getString!, (← getConstInfoInduct name).ctors.map Name.getString!)
  return Json.mkObj [("records", toJson rows), ("tags", toJson tags)]

/-- Recognize the two indices of Expr. A vector must use the declared axis
itself, including when it occurs under another vector operation. -/
private def shape (type : Expr) (axis : Option Expr) : MetaM String := do
  if type.isConstOf ``Portable.Rational.Scalar then return "scalar"
  unless type.isAppOfArity ``Portable.Expr 1 do
    throwError "expected a portable expression, got {type}"
  let index := type.appArg!
  if index.isConstOf ``Portable.Shape.scalar then
    return "scalar"
  if index.isAppOfArity ``Portable.Shape.vector 1 && axis == some index.appArg! then
    return "vector"
  throwError "unsupported or mismatched shape index {index}"

/-- Only the data types with an exact host representation may cross the boundary. -/
private def fieldType (type : Expr) (axis : Option Expr) : MetaM String := do
  if type.isConstOf ``String then return "String"
  if type.isConstOf ``Rat then return "Rat"
  if type.isAppOfArity ``List 1 then
    if type.appArg!.isConstOf ``String then return "List String"
    if type.appArg!.isConstOf ``Nat then return "List Nat"
  shape type axis

/-- Reflect one shallow decoder constructor. A child is decoded later, so its
result type depends on the enclosing expression and local bindings. -/
private def layerField (type : Expr) : MetaM String := do
  if type.isConstOf ``Portable.Rational.Tree.EncodedRat then return "Rat"
  if type.isConstOf ``Json then return "Node"
  if type.isConstOf ``Int then return "Int"
  if type.isConstOf ``Nat then return "Nat"
  if type.isAppOfArity ``List 1 && type.appArg!.isConstOf ``Json then return "List Node"
  fieldType type none

/-- An explicit axis is data. An implicit axis is an equality constraint on
the operands and must never become a caller-supplied field. -/
private def operation (name : Name) : MetaM Json := do
  let info ← getConstInfoCtor name
  forallTelescope info.type fun args result => do
    let layer := result.isConstOf ``Portable.Rational.Tree.Layer
    let mut axis := none
    let mut shared := false
    let mut fields := #[]
    for arg in args do
      let decl ← arg.fvarId!.getDecl
      let key := decl.userName
      unless key.isAtomic && !key.hasMacroScopes do
        throwError "{name}: every argument needs a stable name, got {key}"
      if layer && decl.binderInfo != .default then
        throwError "{name}: expected explicit wire fields"
      let kind ← if layer then layerField decl.type else fieldType decl.type axis
      if key == `axis then
        unless axis.isNone && kind == "List String" do
          throwError "{name}: expected one ordered coordinate axis"
        axis := some arg
      if decl.binderInfo == .implicit && key == `axis then
        shared := true
      else if decl.binderInfo == .default then
        fields := fields.push (key.toString, kind)
      else
        throwError "{name}: unsupported implicit parameter {key}"
    if layer then
      return Json.mkObj [("op", toJson name.getString!), ("fields", toJson fields)]
    let output ← shape result axis
    if shared && fields.countP (fun field => field.2 == "vector") < 2 then
      throwError "{name}: a shared axis requires vector operands"
    return Json.mkObj [
      ("op", toJson name.getString!),
      ("fields", toJson fields),
      ("sharedAxis", toJson shared),
      ("result", toJson output)
    ]

/-- Enumerate every constructor so adding an operation cannot skip generation. -/
elab "reflectedSchemas" : term => do
  let family ← getConstInfoInduct ``Portable.Expr
  let ops ← liftMetaM (family.ctors.mapM operation)
  let scalars ← getConstInfoInduct ``Portable.Rational.Scalar
  let scalarOps ← liftMetaM (scalars.ctors.mapM operation)
  let layers ← getConstInfoInduct ``Portable.Rational.Tree.Layer
  let nodes ← liftMetaM (layers.ctors.mapM operation)
  let signatures ← nodes.mapM fun node => do
    let .ok tag := node.getObjValAs? String "op" | throwError "missing tree operation"
    let .ok shape := node.getObjValAs? Ontology.Expressions.Shape "fields"
      | throwError "missing tree operands"
    pure (tag, shape)
  let schemas := Json.mkObj [
    ("treeFamilies", toJson (Ontology.Expressions.families signatures)),
    ("ontology", ← liftMetaM ontology),
    ("tree", Json.mkObj [("version", toJson 2), ("operations", toJson nodes)]),
    ("scalar", Json.mkObj [("version", toJson 2), ("operations", toJson scalarOps)]),
    ("observation", ← observation),
    ("expression", Json.mkObj [("version", toJson 1), ("operations", toJson ops)])
  ]
  return mkStrLit schemas.compress

end Schema

/-- Write one JSON document to standard output for the Python renderer. -/
def main : IO Unit := IO.println reflectedSchemas
