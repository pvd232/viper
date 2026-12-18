import Portable.Certification.Projection
import Portable.Certification.Rational
import Portable.RationalDecoder
import Portable.Certification.Selection
import Portable.Certification.Coordinates
import Portable.Certification.Statistics
import Portable.Mapping
import Portable.ExpressionTree
import Portable.Certification.Geometry

/-! Bind scalar names to exact coordinates of authenticated rows and reductions. -/

namespace Portable.Certification.Rational

open Portable.Rational
open Portable.Certification.Projection

/-- Keep repeated uses in the formula. Bind each name once, in first-use order. -/
def uses : Scalar → List String
  | .literal _ => []
  | .scalarInput name => [name]
  | .add x y | .sub x y | .mul x y | .div x y => uses x ++ uses y

/-- Each (name, coordinate) pair selects one binary32 word from one member.
An empty or ambiguous group cannot supply a scalar. -/
def resolveInputs (term : Scalar) (bindings : List (String × String))
    (axis : List String) (groups : List (List Member)) : Option Inputs := do
  guard (bindings.map Prod.fst = (uses term).eraseDups)
  guard (bindings.length = groups.length)
  guard axis.Nodup

  let values ← (bindings.zip groups).mapM fun ((name, coordinate), group) => do
    let [member] := group | none
    guard (coordinate ∈ axis)
    let bits ← member.words[axis.idxOf coordinate]?
    return (name, bits)

  return fun name => values.lookup name

/-- Once projection replay succeeds, every scalar comes from the original
source selection. The exact arithmetic theorem then applies to those inputs. -/
theorem projected_scalar_iff
    (source : Source) (selections : List Selection) (reply : Reply)
    (checked : accept source selections reply = true)
    (term : Scalar) (bindings : List (String × String)) (value : Rat) :
    (resolveInputs term bindings reply.axis reply.groups).bind
      (fun inputs => evaluate inputs term) = some value ↔
    ∃ inputs,
      resolveInputs term bindings source.axis (selections.map (members source)) =
        some inputs ∧ denotes inputs term value := by
  obtain ⟨_, _, axis, _, groups, _⟩ :=
    (projection_preserves_occurrences source selections reply).mp checked
  rw [axis, groups, Option.bind_eq_some_iff]
  simp only [evaluate_iff]

/-- Resolve an original column within one authorized restart and key group. -/
def byColumn (group : List Member) (position : Nat) : Option Member :=
  group.find? fun member => member.column == position

/-- Validate every requested column before reading a zero-based local index. -/
def indexedMember (group : List Member) (positions : List Nat) (i : Nat) : Option Member :=
  (index (select (byColumn group) positions) i).map Occurrence.value

/-- An accepted projection gives exactly the member in the original source.
Even an unobserved bad position invalidates the entire selection. -/
theorem projected_index_iff
    (source : Source) (qs : List Selection) (reply : Reply)
    (checked : accept source qs reply = true)
    (useIndex : Nat) (q : Selection) (atUse : qs[useIndex]? = some q)
    (positions : List Nat) (i : Nat) (member : Member) :
    (reply.groups[useIndex]?.bind fun group => indexedMember group positions i) =
        some member ↔
      positions.Nodup ∧
      (∀ p ∈ positions, (byColumn (members source q) p).isSome = true) ∧
      positions[i]?.bind (byColumn (members source q)) = some member := by
  obtain ⟨_, _, _, _, groups, _⟩ :=
    (projection_preserves_occurrences source qs reply).mp checked
  rw [groups, List.getElem?_map, atUse]
  let resolve := byColumn (members source q)
  change (index (select resolve positions) i).map Occurrence.value = some member ↔
    positions.Nodup ∧ (∀ p ∈ positions, (resolve p).isSome = true) ∧
    positions[i]?.bind resolve = some member
  rw [← and_assoc, ← selection_domain]
  cases h : select resolve positions with
  | none => simp [index]
  | some rows =>
    have read := index_selection resolve positions rows h i
    rw [h] at read
    rw [read]
    cases positions[i]? <;> simp [Function.comp_def]

/-- The vector stays on its original axis until the scalar consumer reads it. -/
inductive RowOp where
  | sum | product | mean

/-- Decode every word of a selected observation, including unused coordinates. -/
def sourceRow (axis : Axis) (item : Occurrence Member) : Option (Row axis) :=
  tabulate axis (item.value.words.toList.map Portable.Exact.decodeWord)

/-- Validate the ordered selection before applying the existing row operations. -/
def reduceSource (axis : Axis) (group : List Member) (positions : List Nat)
    (op : RowOp) : Option (Row axis) := do
  let items ← select (byColumn group) positions
  let rows := items.map (sourceRow axis)
  match op with
  | .sum => reduceChecked (columns axis .sum) rows
  | .product => reduceChecked (columns axis .product) rows
  | .mean => meanRows rows

/-- Each output coordinate uses precisely the requested original observations.
Only mean needs a nonempty selection. All three operations require valid rows. -/
theorem projected_reduction_iff
    (source : Source) (qs : List Selection) (reply : Reply)
    (checked : accept source qs reply = true)
    (useIndex : Nat) (q : Selection) (atUse : qs[useIndex]? = some q)
    (axis : Axis) (labels : axis.names = reply.axis)
    (positions : List Nat) (op : RowOp) (out : Row axis) :
    (reply.groups[useIndex]?.bind fun g => reduceSource axis g positions op) = some out ↔
      axis.names = source.axis ∧ ∃ items rows,
        select (byColumn (members source q)) positions = some items ∧
        items.map (sourceRow axis) = rows.map some ∧
        (op = .mean → rows ≠ []) ∧
        ∀ i : Fin axis.names.length,
          let xs := rows.map fun row => row.values[i]
          (match op with
           | .sum => xs.sum
           | .product => xs.prod
           | .mean => xs.sum / (rows.length : Rat)) = out.values[i] := by
  obtain ⟨_, _, names, _, groups, _⟩ :=
    (projection_preserves_occurrences source qs reply).mp checked
  rw [groups, List.getElem?_map, atUse, and_iff_right (labels.trans names)]
  cases op <;>
    simp [reduceSource, Option.bind_eq_some_iff, reduction_iff, meanRows_iff,
      ← exists_and_left]
  all_goals
    cases out
    simp [columns, Reduction.apply, Vector.ext_iff, Fin.forall_iff]

/-- Each operand selects its own columns. Both rows share the authenticated axis. -/
def sourceGeometry (axis : Axis) (op : GeometryOp)
    (left : List Member) (lp : List Nat) (lo : RowOp)
    (right : List Member) (rp : List Nat) (ro : RowOp) : Option Rat :=
  let u := reduceSource axis left lp lo
  let v := reduceSource axis right rp ro
  match op with
  | .dot => onRows dot u v
  | .squaredDistance => onRows Portable.Rational.squaredDistance u v

/-- Adjacent projection uses give precisely the two original reductions.
Both must exist, even for a dot product with an all-zero row. -/
theorem projected_geometry_iff
    (source : Source) (qs : List Selection) (reply : Reply)
    (checked : accept source qs reply = true)
    (i : Nat) (lq rq : Selection)
    (atLeft : qs[i]? = some lq) (atRight : qs[i+1]? = some rq)
    (axis : Axis) (labels : axis.names = reply.axis) (op : GeometryOp)
    (lp rp : List Nat) (lo ro : RowOp) (y : Rat) :
    (do
      let left ← reply.groups[i]?
      let right ← reply.groups[i+1]?
      sourceGeometry axis op left lp lo right rp ro) = some y ↔
      axis.names = source.axis ∧ ∃ u v,
        reduceSource axis (members source lq) lp lo = some u ∧
        reduceSource axis (members source rq) rp ro = some v ∧
        (match op with
         | .dot => (List.ofFn fun j : Fin axis.names.length =>
             u.values[j] * v.values[j]).sum
         | .squaredDistance => (List.ofFn fun j : Fin axis.names.length =>
             (u.values[j] - v.values[j]) ^ 2).sum) = y := by
  obtain ⟨_, _, names, _, groups, _⟩ :=
    (projection_preserves_occurrences source qs reply).mp checked
  simp only [groups, List.getElem?_map, atLeft, atRight, and_iff_right (labels.trans names)]
  cases op
  · exact dot_iff _ _ _
  · exact squaredDistance_iff _ _ _

/-- Assign source names in the same order as the authenticated projection.
No expression or client can provide a scalar value. -/
def sourceInputs (names : List String) (groups : List (List Member)) :
    List (String × Tree.Input) :=
  names.zip (groups.map Sum.inr)

/-- Exact evaluation precedes the enclosing expression. In particular an
empty map or multiplication by zero cannot suppress a failed definition. -/
def scalarValue (ops : Tree.Operations) (axis : Axis) (formula : Lean.Json)
    (names : List String) (groups : List (List Member)) : Except String Rat := do
  unless !names.isEmpty && names.length == groups.length do
    throw "invalid scalar sources"
  let some q ← Tree.runWith ops formula axis (sourceInputs names groups)
    | throw "undefined scalar binding"
  return q

/-- A group consumes one projection. An eager scalar consumes exactly its
declared nonempty prefix. Both arms preserve order and repeated groups. -/
private def readValues (ops : Tree.Operations) (axis : Axis) :
    List Lean.Json → List (List Member) → Except String (List (String × Tree.Input))
  | [], [] => return []
  | raw :: rest, groups => do
    match (← raw.getArr?).toList with
    | [name] =>
      let group :: tail := groups | throw "missing source group"
      return (← name.getStr?, .inr group) :: (← readValues ops axis rest tail)
    | [name, sources, formula] =>
      let names : List String ← Lean.fromJson? sources
      let q ← scalarValue ops axis formula names (groups.take names.length)
      return (← name.getStr?, .inl q) :: (← readValues ops axis rest (groups.drop names.length))
    | _ => throw "invalid scalar definition"
  | [], _ :: _ => throw "surplus source groups"

/-- Check every binding before evaluating the formula, including on empty input. -/
def exactWith (ops : Tree.Operations) (formula : Lean.Json) (bindings : List Lean.Json)
    (axis : List String) (groups : List (List Member)) : Except String (Option Rat) := do
  let some labels := Axis.fromNames axis | throw "invalid scalar bindings"
  let values ← readValues ops labels bindings groups
  Tree.runWith ops formula labels values

/-- All consumers use the same decoder and one final rounding operation. -/
def calculateWith (ops : Tree.Operations) (formula : Lean.Json) (bindings : List Lean.Json)
    (axis : List String) (groups : List (List Member)) : Except String (Option Observation) := do
  return (← exactWith ops formula bindings axis groups).bind observe

/-- Python supplies the checked projection separately from the formula.
A constant-only request has no external coordinates. -/
def readExactWith (ops : Tree.Operations) (document : Lean.Json) : Except String (Option Rat) := do
  let [formula, names, projected] := (← document.getArr?).toList
    | throw "expected a formula, bindings and projection"
  let bindings := (← names.getArr?).toList
  let reply : Option Reply ← Lean.fromJson? projected
  let (axis, groups) := match reply with
    | some p => (p.axis, p.groups)
    | none => ([], [])
  exactWith ops formula bindings axis groups

/-- The ordinary scalar interface projects only the observable fields. -/
def readCalculationWith (ops : Tree.Operations) (document : Lean.Json) :
    Except String (Option Observation) := do
  return (← readExactWith ops document).bind observe

/-- The executable always uses the named operations. -/
def readCalculation := readCalculationWith Tree.named

end Portable.Certification.Rational
