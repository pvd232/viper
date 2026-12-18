import Portable.Certification.ScalarInputs
import Portable.Certification.Mapping

/-! Compare the named operations with their explicit list and rational expansions.
The production decoder owns syntax, scope, strict child order and the depth budget. -/
namespace Portable.Certification.Rational

open Portable.Rational
open Portable.Certification.Projection (Source Selection Reply accept Valid members)

/-- Traverse actual members only. Even an empty series needs a bound body. -/
private def traverseSeries {α β : Type} (body : Option (α → Option β)) (xs : Series α) :
    Option (Series β) := do
  guard (xs.axis.all fun a => a.names.length == xs.values.length)
  let f ← body
  (xs.values.mapM f).map (Series.mk xs.axis)

/-- Division by the number of observations requires a nonempty, defined sample. -/
private def sample {α : Type} (xs : List (Option α)) : Option (List α) := do
  let values ← xs.mapM id
  guard (values ≠ [])
  return values

private def foldValues : Reduction → List Rat → Rat
  | .sum => List.foldr (· + ·) 0
  | .product => List.foldr (· * ·) 1

/-- A second interpretation of the same typed calls, using elementary operations. -/
def expanded : Tree.Operations where
  select := fun resolve ps => do
    guard ps.Nodup
    ps.mapM fun p => (resolve p).map (Occurrence.mk p)
  index := fun xs i => do (← xs)[i]?
  tabulate := fun a cells => do
    let xs ← cells.mapM id
    if h : xs.length = a.names.length then
      return ⟨⟨xs.toArray, by simpa using h⟩⟩
    else none
  coordinate := fun {a} row name => row.values.toList[a.names.idxOf name]?
  map := @traverseSeries
  zip := fun body xs ys => do
    guard (xs.values.length = ys.values.length)
    guard (xs.axis.map Axis.names = ys.axis.map Axis.names)
    traverseSeries body ⟨xs.axis, xs.values.zip ys.values⟩
  count := fun xs => ((xs.foldr (fun _ n => n + 1) 0 : Nat) : Rat)
  fold := foldValues
  columns := fun a op rows =>
    ⟨Vector.ofFn fun i => foldValues op (rows.map fun r => r.values[i])⟩
  mean := fun xs => do
    let ys ← sample xs
    return ys.sum / (ys.length : Rat)
  meanRows := fun rows => do
    let ys ← sample rows
    return ⟨Vector.ofFn fun i => (ys.map fun r => r.values[i]).sum / (ys.length : Rat)⟩
  variance := fun xs => do
    let ys ← sample xs
    let n := (ys.length : Rat)
    return (ys.map fun x => (x - ys.sum / n) ^ 2).sum / n
  power := fun base k => do
    let x ← base
    guard (k < 0 → x ≠ 0)
    let p := (List.replicate k.natAbs x).prod
    return if k < 0 then 1 / p else p
  dot := fun {a} u v =>
    (List.ofFn fun i : Fin a.names.length => u.values[i] * v.values[i]).sum
  distance := fun {a} u v =>
    (List.ofFn fun i : Fin a.names.length => (u.values[i] - v.values[i]) ^ 2).sum

private theorem sample_iff {α : Type} (xs : List (Option α)) (ys : List α) :
    sample xs = some ys ↔ xs = ys.map some ∧ ys ≠ [] := by
  have checked (zs : List α) : xs.mapM id = some zs ↔ xs = zs.map some := by
    simpa [reduceChecked] using reduction_iff id xs zs
  simp [sample, guard, Option.bind_eq_some_iff, checked]

private theorem traverse_eq : @mapChecked = @traverseSeries := by
  funext α β body xs
  simp [mapChecked, traverseSeries, reduceChecked, List.mapM_map, Function.comp_def]

private theorem fold_eq : Reduction.apply = foldValues := by
  funext op xs
  cases op <;> simp [Reduction.apply, foldValues, List.sum_eq_foldr, List.prod_eq_foldr]

/-- Function equality includes every failure and allows substitution under a body. -/
private theorem operations_eq : Tree.named = expanded := by
  unfold Tree.named expanded
  rw [Tree.Operations.mk.injEq]
  refine ⟨?_, ?_, ?_, ?_, traverse_eq, ?_, ?_, fold_eq, ?_, ?_, ?_, ?_, ?_, ?_, ?_⟩
  · funext α resolve ps
    by_cases h : ps.Nodup <;>
      simp [select, reduceChecked, guard, h, Alternative.failure, List.mapM_map, Function.comp_def]
  · funext α xs i
    cases xs <;> simp [index]
  · funext a cells
    simp [tabulate, bindRow, guard]
  · funext a row name
    simp [coordinate]
  · funext α β γ body xs ys
    unfold zipWithChecked
    rw [traverse_eq]
  · funext α xs
    have h : xs.foldr (fun _ n => n + 1) 0 = xs.length := by
      induction xs <;> simp_all
    rw [h]
  · funext a op rows
    unfold columns
    rw [fold_eq]
  · funext xs
    apply Option.ext
    intro y
    simp [mean_iff, Option.bind_eq_some_iff, sample_iff, and_assoc]
  · funext a xs
    apply Option.ext
    intro y
    cases y
    simp [meanRows_iff, Option.bind_eq_some_iff, sample_iff, and_assoc,
      Vector.ext_iff, Fin.forall_iff]
  · funext xs
    apply Option.ext
    intro y
    simp [variance_iff, Option.bind_eq_some_iff, sample_iff, and_assoc]
  · funext base k
    apply Option.ext
    intro y
    simp [power_iff, Option.bind_eq_some_iff, guard]
  · rfl
  · funext a u v
    symm
    simpa using (squaredDistance_iff (some u) (some v)
      (Portable.Rational.squaredDistance u v)).mp rfl

/-- RAT-02. Equality before and after rounding, including failure, for every
formula. An accepted source must provide exactly the authorized occurrences. -/
theorem collection_expansions :
    Tree.named = expanded ∧
    (∀ {E : Type} axis inputs depth (scope : Tree.Scope E) node,
      Tree.read axis inputs depth scope node = Tree.read axis inputs depth scope node expanded) ∧
    (∀ formula axis inputs, Tree.run formula axis inputs =
      Tree.runWith expanded formula axis inputs) ∧
    (∀ document, readCalculation document = readCalculationWith expanded document) ∧
    ∀ (source : Source) (qs : List Selection) (reply : Reply) formula bindings result,
      (accept source qs reply = true ∧
        calculateWith Tree.named formula bindings reply.axis reply.groups = result) ↔
      (Valid source qs ∧ reply.identity = source.identity ∧ reply.axis = source.axis ∧
        reply.selection = qs ∧ reply.groups = qs.map (members source) ∧
        calculateWith expanded formula bindings source.axis (qs.map (members source)) = result) := by
  refine ⟨operations_eq, ?_, ?_, ?_, ?_⟩
  · intros
    rw [operations_eq]
  · intros
    rw [Tree.run, operations_eq]
  · intro document
    rw [readCalculation, operations_eq]
  · intro source qs reply formula bindings result
    rw [Projection.projection_preserves_occurrences, operations_eq]
    constructor
    · rintro ⟨⟨valid, ident, axis, sel, groups, _⟩, verdict⟩
      exact ⟨valid, ident, axis, sel, groups, by rwa [axis, groups] at verdict⟩
    · rintro ⟨valid, ident, axis, sel, groups, verdict⟩
      exact ⟨⟨valid, ident, axis, sel, groups, by
        simp [Projection.read, groups, List.getElem?_map, Option.bind_map, Function.comp_def]⟩,
        by rwa [axis, groups]⟩

/-- Concrete boundary cases distinguish checking a body from applying it. -/
theorem collection_boundaries :
    let empty : Series Rat := ⟨none, []⟩
    let one : Series Rat := ⟨none, [1]⟩
    let bad : Option (Rat → Option Rat) := some fun _ => quotient 1 0
    let countMap := fun (body : Option (Rat → Option Rat)) (xs : Series Rat) => (mapChecked body xs).map fun ys => Tree.named.count ys.values
    countMap bad empty = some 0 ∧ countMap bad one = none ∧
    countMap (none : Option (Rat → Option Rat)) empty = none ∧
    (zipWithChecked (some fun p => some (p.1 + p.2)) empty one).isSome = false ∧
    (Axis.fromNames ["x", "x"]).isSome = false ∧
    (select (some : Nat → Option Nat) [0, 0]).isSome = false ∧
    index (some [7]) 1 = none ∧
    Tree.named.fold .sum [] = 0 ∧ Tree.named.fold .product [] = 1 ∧
    mean [] = none ∧ populationVariance [] = none ∧
    populationVariance [some 3] = some 0 ∧
    power (some 0) 0 = some 1 ∧ power (some 0) (-1) = none ∧ power none 0 = none := by
  decide +kernel

end Portable.Certification.Rational
