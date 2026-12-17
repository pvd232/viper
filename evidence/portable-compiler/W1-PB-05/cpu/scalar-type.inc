
-- Pin the four claims separately from the implementation and its proof.
namespace Portable.Certification.Rational
open Portable.Rational
open Lean Elab Command in
run_cmd do
  let target := ``Portable.Certification.Rational.versioned_scalar_semantics
  let expected ← `(
    (∀ text depth term, Decoder.decode text depth = .ok term →
      Decoder.Describes text term ∧
      ∀ inputs, Exact.evaluate term inputs = (do
        guard (inputs.map Exact.Binding.role).Nodup
        let rows ← inputs.mapM Exact.decodeBinding
        Exact.denote rows term)) ∧
    (∀ request result depth job answers,
      Decoder.readJob request depth = .ok job →
      Decoder.readMetricResult result = .ok answers →
      Decoder.DescribesRequest request job.request ∧
      (Decoder.verify request result depth = .ok true ↔
        Output.canonical job.request job.inputs = some answers)) ∧
    (∀ doc depth term, readScalar doc depth = .ok term →
      describesScalar doc term ∧ fits depth term ∧
      ∀ inputs value, evaluate inputs term = some value ↔ denotes inputs term value) ∧
    (∀ term depth inputs value,
      (readScalar (encodeScalar term) depth).toOption.bind
        (evaluate inputs) = some value ↔
      fits depth term ∧ denotes inputs term value))
  liftTermElabM do
    let ty ← Term.elabType expected
    Term.synthesizeSyntheticMVarsNoPostponing
    let ty ← instantiateMVars ty
    let actual ← getConstInfo target
    unless !ty.hasMVar && actual.levelParams.isEmpty &&
        (batchStatement actual.type).equal (batchStatement ty) do
      throwError "{target} type changed: {actual.type}"
end Portable.Certification.Rational
