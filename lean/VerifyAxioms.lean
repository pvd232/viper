import Lean
import Portable.Certification.Routing
import Batch
import StageProvenance
import MetricAddress
import Probe
import Portable.Decoder

/-! Audit the transitive axiom dependencies of VIPER's certification theorems.
Run `lake -q lean VerifyAxioms.lean` from the Lean project directory. -/

open Lean in
run_cmd do
  let allowed := #[``propext, ``Classical.choice, ``Quot.sound]
  let claims := #[
    ``Portable.Certification.Interface.select_iff,
    ``Portable.Certification.Interface.ordinary_entry_preserved,
    ``Portable.Certification.Interface.standalone_matches_managed,
    ``Portable.Certification.Interface.boundaries,
    ``Portable.Certification.Routing.classify_iff,
    ``Portable.Certification.Routing.native_once,
    ``Portable.Certification.Routing.event_count,
    ``Portable.Certification.Routing.routing_boundaries,
    ``Portable.Certification.Interface.invocation_witnesses,
    ``Portable.Certification.Interface.legacy_witnesses,
    ``Portable.Certification.Routing.event_order,
    ``Portable.Certification.Routing.rejection_iff,
    ``Portable.Certification.Routing.portable_iff,
    ``Portable.Certification.Routing.repeated_failure,
    -- Reconstruct formulas before checking the reported bits.
    ``Portable.Decoder.decode_correct,
    ``Portable.Decoder.readJob_correct,
    ``Portable.Decoder.verify_iff,
    -- Resolution, function entry and the origin of delivered values.
    ``ViperResolution.contract_iff,
    ``ViperResolution.rows_unique,
    ``ViperResolution.projection_correct,
    ``Delivery.Call.entryFromBank_eq,
    ``Delivery.Call.prepared_score_eq,
    ``Delivery.Call.frozen_score_eq,
    ``Delivery.Call.freeze_rejects_iff,
    ``Delivery.Call.entry_iff_wire,
    ``Profiles.ControlFit.batch_source,
    ``Artifact.Checker.bindings_iff,
    ``Artifact.Checker.covers_iff_contract,
    ``Bami.entry_exact_source,
    -- Reuse a prepared call while keeping every authorized occurrence.
    ``StageProvenance.invocations_iff,
    ``Diagnostic.repeat_eq,
    ``Diagnostic.replacement_iff,
    ``Diagnostic.compareAll_iff,
    ``Diagnostic.compare_representatives_iff,
    ``Diagnostic.first_iff,
    ``Diagnostic.accept_iff,
    ``Diagnostic.two_wrong_rejected,
    ``Diagnostic.project_iff,
    ``Diagnostic.group_compare_iff,
    ``MetricAddress.indexed_iff,
    ``Diagnostic.Batch.accept_iff,
    ``Diagnostic.Batch.reuse_eq,
    ``Diagnostic.Batch.decode_reuse,
    ``Diagnostic.Batch.reuse_observation,
    ``Diagnostic.Batch.prediction_iff,
    ``Diagnostic.Batch.body_reuse_iff,
    -- Connect wire messages to the checks selected by dispatch.
    ``Probe.bound,
    ``MetricSignature.checkAll_iff,
    ``PackedFit.Codec.encoded_ER01,
    ``Probe.header_roundtrip,
    ``Probe.dispatch_iff,
    ``Probe.packed_entry_eq,
    ``Probe.portable_sound,
    -- Numerical grid, signed encoding and overflow.
    ``Portable.Binary64.magnitude_exists,
    ``Portable.Binary64.magnitude_unique,
    ``Portable.Binary64.accepts_iff,
    ``Portable.Binary64.acceptedWord_unique,
    ``Portable.Binary64.roundedMagnitude_correct,
    ``Portable.Binary64.encode_correct,
    ``Portable.Binary64.encode_overflow_iff,
    -- Exact interpretation, plan equivalence and complete reports.
    ``Portable.Collection.mean_accepts_iff,
    ``Portable.Collection.mean_correct,
    ``Portable.Exact.resolveMembers_correct,
    ``Portable.Exact.prepareMean_correct,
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
    -- Source-bound cosine, including the undefined case.
    ``Portable.Exact.certifies,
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
