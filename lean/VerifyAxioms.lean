import Lean
import Batch
import Probe
import Portable.Correctness
import Portable.Collection
import Portable.Encoder
import Portable.Optimization
import Portable.Output

/-! Audit the transitive axiom dependencies of VIPER's certification theorems.
Run `lake -q lean VerifyAxioms.lean` from the Lean project directory. -/

open Lean in
run_cmd do
  let allowed := #[``propext, ``Classical.choice, ``Quot.sound]
  let claims := #[
    ``ViperResolution.contract_iff,
    ``ViperResolution.rows_unique,
    ``ViperResolution.projection_correct,
    ``Delivery.Call.entryFromBank_eq,
    ``Delivery.Call.prepared_score_eq,
    ``Delivery.Call.frozen_score_eq,
    ``Delivery.Call.freeze_rejects_iff,
    ``Delivery.Call.entry_iff_wire,
    ``Profiles.ControlFit.batch_source,
    ``Artifact.Checker.covers_iff_contract,
    ``Bami.entry_exact_source,
    ``Diagnostic.repeat_eq,
    ``Diagnostic.replacement_iff,
    ``Diagnostic.compareAll_iff,
    ``Diagnostic.compare_representatives_iff,
    ``Diagnostic.first_iff,
    ``Diagnostic.accept_iff,
    ``Diagnostic.two_wrong_rejected,
    ``Diagnostic.Batch.accept_iff,
    ``Diagnostic.Batch.reuse_eq,
    ``Diagnostic.Batch.decode_reuse,
    ``Diagnostic.Batch.reuse_observation,
    ``Diagnostic.Batch.prediction_iff,
    ``Diagnostic.Batch.body_reuse_iff,
    ``Probe.bound,
    ``MetricSignature.checkAll_iff,
    ``PackedFit.Codec.encoded_ER01,
    ``Probe.header_roundtrip,
    ``Probe.dispatch_iff,
    ``Probe.packed_entry_eq,
    ``Probe.portable_sound,
    ``Portable.Binary64.magnitude_exists,
    ``Portable.Binary64.magnitude_unique,
    ``Portable.Binary64.accepts_iff,
    ``Portable.Binary64.acceptedWord_unique,
    ``Portable.Binary64.roundedMagnitude_correct,
    ``Portable.Binary64.encode_correct,
    ``Portable.Binary64.encode_overflow_iff,
    ``Portable.Collection.mean_accepts_iff,
    ``Portable.Collection.mean_correct,
    ``Portable.Exact.resolveMembers_correct,
    ``Portable.Exact.prepareMean_correct,
    ``Portable.Exact.certifies,
    ``Portable.Exact.vectorSub_correct,
    ``Portable.Exact.dotProduct_correct,
    ``Portable.Exact.input_correct,
    ``Portable.Exact.bindExpr_correct,
    ``Portable.Exact.evaluate_correct,
    ``Portable.Optimization.four_dot,
    ``Portable.Optimization.factored_correct,
    ``Portable.Optimization.evaluate_factored,
    ``Portable.Optimization.execute_correct,
    ``Portable.Optimization.restart_plans_correct,
    ``Portable.Output.checkFields_iff,
    ``Portable.Output.cosine_zeroNorm_iff,
    ``Portable.Output.produce_correct,
    ``Portable.Output.verify_iff,
    ``Portable.Output.plan_parity,
    ``Portable.Output.accepted_unique,
    ``Portable.Output.verifyPair_iff,
    ``Portable.Output.accepted_exists,
    ``Portable.certified_parity,
    ``Portable.numerical_iff,
    ``Portable.total
  ]
  for claim in claims do
    let .thmInfo _ ← getConstInfo claim
      | throwError "{claim} must be a theorem"
    for dependency in ← collectAxioms claim do
      unless allowed.contains dependency do
        throwError "{claim} depends on forbidden axiom {dependency}"
