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
  let required := #[
    ``Portable.Certification.Interface.ordinary_entry_preserved,
    ``Portable.Certification.Interface.standalone_matches_managed,
    ``Portable.Certification.Routing.native_once
  ]
  for target in required do
    unless (claims.filter (· == target)).size == 1 do
      throwError "expected exactly one axiom audit for {target}"
  for claim in claims do
    let .thmInfo _ ← getConstInfo claim
      | throwError "{claim} must be a theorem"
    for dependency in ← collectAxioms claim do
      unless allowed.contains dependency do
        throwError "{claim} depends on forbidden axiom {dependency}"

-- A theorem name and its dependency list alone cannot rule out a weaker type.
-- Keep these signatures independent of the implementation declarations.
-- Ignore bound names, including syntax hygiene. Preserve every binder mode,
-- including quantifiers below applications, lambda terms and local definitions.
private def entryStatement : Lean.Expr → Lean.Expr
  | .forallE _ t b i => .forallE .anonymous (entryStatement t) (entryStatement b) i
  | .lam _ t b i => .lam .anonymous (entryStatement t) (entryStatement b) i
  | .letE _ t v b i =>
    .letE .anonymous (entryStatement t) (entryStatement v) (entryStatement b) i
  | .app f a => .app (entryStatement f) (entryStatement a)
  | .proj n i e => .proj n i (entryStatement e)
  | .mdata m e => .mdata m (entryStatement e)
  | e => e

-- Compare declaration types before Lean can insert implicit arguments.
open Lean Elab Command Portable.Certification.Interface in
run_cmd do
  let target := ``Portable.Certification.Interface.ordinary_entry_preserved
  let expected ← `(∀ (e : Entry) (f : List Nat → Outcome) (metadata : String) (args : List Nat),
      decorate f metadata = f ∧ decorate f metadata args = f args ∧
      (∀ k, selectCall e = some k ↔ Valid e k) ∧
      (∀ k, Valid e k → record e (decorate f metadata) =
        some (k, e.epoch, e.step, f (if k = .context then e.context :: e.arguments else e.arguments))) ∧
      (record e f = none ↔ ¬ ∃ k, Valid e k))
  liftTermElabM do
    let ty ← Term.elabType expected
    Term.synthesizeSyntheticMVarsNoPostponing
    let ty ← instantiateMVars ty
    let actual ← getConstInfo target
    unless !ty.hasMVar && actual.levelParams.isEmpty &&
        (entryStatement actual.type).equal (entryStatement ty) do
      throwError "{target} type changed: {actual.type}"

open Lean Elab Command Portable.Certification.Interface in
run_cmd do
  let target := ``Portable.Certification.Interface.standalone_matches_managed
  let expected ← `(∀ (planner : List String → Option Plan) (run : Plan → Except String Evidence)
      (inputs : List String) (saved : Option Plan) (a b : Nat) (replace : Bool),
      inspectPlan planner inputs = planner inputs ∧
      (evaluate run a saved (planner inputs) replace = none ↔
        saved = none ∨ replace = true ∨ saved ≠ planner inputs) ∧
      (∀ p, saved = some p → planner inputs = some p →
        evaluate run a saved (planner inputs) false = some (a, p.route, run p) ∧
        evaluate run b (inspectPlan planner inputs) (planner inputs) false =
          some (b, p.route, run p) ∧
        (a ≠ b → (a, p.route, run p) ≠ (b, p.route, run p))))
  liftTermElabM do
    let ty ← Term.elabType expected
    Term.synthesizeSyntheticMVarsNoPostponing
    let ty ← instantiateMVars ty
    let actual ← getConstInfo target
    unless !ty.hasMVar && actual.levelParams.isEmpty &&
        (entryStatement actual.type).equal (entryStatement ty) do
      throwError "{target} type changed: {actual.type}"

open Lean Elab Command Portable.Certification.Routing in
run_cmd do
  let target := ``Portable.Certification.Routing.native_once
  let expected ← `(∀ (runtime : Runtime) (s : Nat) (c : Call) (cs : List Call),
      (∀ r op, classify c = .native r op →
        schedule runtime s (c :: cs) =
          have answer := runtime s c
          have rest := schedule runtime answer.1 cs
          (rest.1, (c,r,op,answer.2) :: rest.2)) ∧
      ((classify c = .reject ∨ classify c = .portable) →
        schedule runtime s (c :: cs) = schedule runtime s cs) ∧
      (c :: cs).map classify = classify c :: cs.map classify)
  liftTermElabM do
    let ty ← Term.elabType expected
    Term.synthesizeSyntheticMVarsNoPostponing
    let ty ← instantiateMVars ty
    let actual ← getConstInfo target
    unless !ty.hasMVar && actual.levelParams.isEmpty &&
        (entryStatement actual.type).equal (entryStatement ty) do
      throwError "{target} type changed: {actual.type}"
