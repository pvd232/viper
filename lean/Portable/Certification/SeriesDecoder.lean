import Portable.SeriesDecoder
import Portable.Certification.Mapping

/-! Prove that nested transformations preserve every coordinate position. -/

namespace Portable.Certification.Rational
open Portable.Rational

/-- A successful expression keeps its declared labels and exactly their width. -/
theorem series_shape {a : Axis} (term : SeriesExpr a) (inputs : Inputs)
    (out : Series Rat) (ok : term.run inputs = some out) :
    out.axis = some a ∧ out.values.length = a.names.length := by
  induction term generalizing out with
  | coordinates row =>
    simp [SeriesExpr.run, Option.bind_eq_some_iff] at ok
    obtain ⟨_, _, rfl⟩ := ok
    simp
  | map source body ih =>
    simp [SeriesExpr.run, Option.bind_eq_some_iff, map_iff] at ok
    obtain ⟨xs, hx, _, _, _, values, eq, rfl⟩ := ok
    obtain ⟨axis, width⟩ := ih xs hx
    exact ⟨axis, by simpa [width] using (congrArg List.length eq).symm⟩
  | zipWith left right body ih _ =>
    simp [SeriesExpr.run, Option.bind_eq_some_iff, zipWith_iff] at ok
    obtain ⟨xs, hx, ys, _, lengths, _, _, _, _, values, eq, rfl⟩ := ok
    obtain ⟨axis, width⟩ := ih xs hx
    have size := congrArg List.length eq
    simp [← lengths] at size
    exact ⟨axis, size.symm.trans width⟩

/-- Counting may use the declared width only after validating the entire source. -/
theorem series_count {a : Axis} (source : SeriesExpr a) (inputs : Inputs) :
    (SeriesFormula.mk .count a source).run inputs =
      (source.run inputs).map (fun _ => (a.names.length : Rat)) := by
  unfold SeriesFormula.run
  cases hx : source.run inputs with
  | none => rfl
  | some xs => simp [(series_shape source inputs xs hx).2]

end Portable.Certification.Rational
