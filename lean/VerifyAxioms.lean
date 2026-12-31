import Methods.CheckDependency
import Portable.Certification.Specification
import Ontology.Behavior
import Ontology.Lifecycle
import Ontology.Computation
import Ontology.Expressions
import Ontology.Storage
import Ontology.Runtime
import Ontology.Operations
import Ontology.Erasure
import Ontology.Passive
import Portable.Certification.PlanReplay
import Portable.Certification.WorkerReplay
import Portable.Certification.Arithmetic
import Ontology.Correspondence
import Ontology.Reduction
import Ontology.Replay
import Ontology.Inventory
import Ontology.Relations
import Ontology.Wire
import Ontology
import Portable.Certification.DeviceBounds
import Portable.Certification.Admission
import Portable.Certification.Source
import Portable.Certification.Fallback
import Portable.Certification.ColumnAudit
import Portable.Certification.Screen
import Portable.Certification.ColumnPlans
import Portable.Certification.Scientific
import Portable.Certification.RationalReplay
import Portable.Certification.VectorPlanes
import Portable.Certification.ExactColumns
import Portable.Certification.AdaptivePrecision
import Portable.Certification.Planning
import Portable.Certification.Radix
import Portable.Certification.PackedDiagnostic
import Portable.Certification.SparseResidual
import Portable.Certification.Compact
import Portable.Certification.Resident
import Portable.Certification.Bank
import Portable.Certification.Reuse
import Portable.Certification.Direct
import Portable.Certification.Energy
import Portable.Certification.Adaptive
import Portable.Certification.Moments
import Portable.Certification.Gram
import Portable.Certification.Wide
import Portable.Certification.Prepared
import Portable.Certification.Cost
import Portable.Certification.Bilinear
import Portable.Certification.Reductions
import Portable.Certification.Selection
import Portable.Certification.Coordinates
import Portable.Certification.Mapping
import Portable.Certification.Statistics
import Portable.Certification.Geometry
import Portable.Certification.GeometryDecoder
import Portable.Certification.SeriesDecoder
import Portable.Certification.Versioned
import Portable.Certification.ScalarInputs
import Portable.Certification.Expansions
import Portable.Certification.Rational
import Portable.Certification.Replay
import Portable.Certification.Scheduling
import Portable.Certification.Sharing
import Portable.Certification.Projection
import Portable.Certification.Batch
import Lean
import Batch
import StageProvenance
import MetricAddress
import BenchmarkSelection
import Probe
import Portable.Decoder

/-! Audit the transitive axiom dependencies of VIPER's certification theorems.
Run `lake -q lean VerifyAxioms.lean` from the Lean project directory. -/

open Lean in
run_cmd do
  let allowed := #[``propext, ``Classical.choice, ``Quot.sound]
  let claims := Methods.CheckDependency.fieldClaims ++ #[
    ``BenchmarkSelection.admit_iff,
    ``BenchmarkSelection.reject_unverified,
    ``BenchmarkSelection.reject_incompatible,
    ``BenchmarkSelection.aggregate_members,
    ``BenchmarkSelection.mean_exact,
    ``BenchmarkSelection.publication_preserves,
    ``BenchmarkSelection.publish_new,
    ``BenchmarkSelection.initial_sound,
    ``BenchmarkSelection.published_stays_valid,
    ``BenchmarkSelection.promote_requires_published,
    ``BenchmarkSelection.preserves_history,
    ``BenchmarkSelection.independent_name,
    ``BenchmarkSelection.promoted_head,
    ``BenchmarkSelection.unique_current,
    ``BenchmarkSelection.referential_integrity,
    ``BenchmarkSelection.resolve_default,
    ``BenchmarkSelection.resolve_override,
    ``BenchmarkSelection.recheck_valid,
    ``BenchmarkSelection.verified_history,
    ``BenchmarkSelection.checked_pin_valid,
    ``BenchmarkSelection.dispatch_matches,
    ``BenchmarkSelection.dispatch_sound,
    ``BenchmarkSelection.resolved_selection,
    ``BenchmarkSelection.refused_substitution,
    ``BenchmarkSelection.interrupted_promotion,
    ``BenchmarkSelection.layout_defaults,
    ``BenchmarkSelection.layout_overrides,
    ``Ontology.Basis.rejects_erasure,
    ``Ontology.Basis.separation_required,
    ``Ontology.Basis.complete,
    ``Ontology.Basis.unique,
    ``Ontology.Basis.size,
    ``Ontology.Basis.distinguish,
    ``Ontology.Basis.necessary,
    ``Ontology.Basis.choices_minimal,
    ``Ontology.Publication.routes_exact,
    ``Ontology.Publication.route_keys_unique,
    ``Ontology.Publication.output_minimal,
    ``Ontology.Publication.unique_tests,
    ``Ontology.Publication.coverage,
    ``Ontology.Publication.Test.distinct,
    ``Ontology.Publication.Test.insufficient,
    ``Ontology.Erasure.omit_name_iff,
    ``Ontology.Erasure.shared_request,
    ``Ontology.Erasure.operation_required,
    ``Ontology.Erasure.shared_decision,
    ``Ontology.Erasure.winner_required,
    ``Ontology.Erasure.finding_erasure,
    ``Ontology.Erasure.cell_erasure,
    ``Ontology.Erasure.position_required,
    ``Ontology.Erasure.numbered_roundtrip,
    ``Ontology.Erasure.diagnostic_erasure,
    ``Ontology.Erasure.report_echo,
    ``Ontology.Erasure.report_erasure,
    ``Ontology.Erasure.field_required,
    ``Ontology.Erasure.question_erasure,
    ``Ontology.Erasure.summary_plan_erasure,
    ``Ontology.Erasure.membership_injective,
    ``Ontology.Erasure.operand_selector_faithful,
    ``Ontology.Erasure.classification_erasure,
    ``Ontology.Erasure.exclusion_required,
    ``Ontology.Expressions.covered,
    ``Ontology.Expressions.member_iff,
    ``Ontology.Expressions.minimal,
    ``Ontology.Expressions.scalar_iff,
    ``Ontology.Expressions.authenticated_scalar,
    ``Ontology.Expressions.first_use,
    ``Ontology.Expressions.split_groups,
    ``Ontology.Expressions.ordered_reads,
    ``Ontology.Expressions.roots_append,
    ``Ontology.Expressions.rooted_use,
    ``Ontology.Expressions.source_origin,
    ``Ontology.Expressions.source_substitution,
    ``Ontology.Expressions.fixed_policy,
    ``Ontology.Expressions.unique,
    ``Ontology.Expressions.coverage,
    ``Ontology.Lifecycle.catalog_pair,
    ``Ontology.Lifecycle.member_iff,
    ``Ontology.Lifecycle.member_relocation,
    ``Ontology.Lifecycle.member_substitution,
    ``Ontology.Lifecycle.replace_iff,
    ``Ontology.Lifecycle.attach_iff,
    ``Ontology.Lifecycle.executable_erasure,
    ``Ontology.Lifecycle.ordered_substitution,
    ``Ontology.Lifecycle.credential_erasure,
    ``Ontology.Lifecycle.outside_origin,
    ``Ontology.Lifecycle.credential_minimal,
    ``Ontology.Lifecycle.dispatch,
    ``Ontology.Lifecycle.tagged_minimal,
    ``Ontology.Lifecycle.terminal_role_required,
    ``Ontology.Lifecycle.fixed_names,
    ``Ontology.Lifecycle.distinct_outputs,
    ``Ontology.Lifecycle.span_end,
    ``Ontology.Lifecycle.passage_projection,
    ``Ontology.Lifecycle.digest_comparison,
    ``Ontology.Lifecycle.criterion_projection,
    ``Ontology.Lifecycle.at_least,
    ``Ontology.Lifecycle.at_most,
    ``Ontology.Lifecycle.unique,
    ``Ontology.Behavior.compiler_inventory,
    ``Ontology.Behavior.justified,
    ``Ontology.Behavior.tagged_unit,
    ``Ontology.Behavior.assignment_iff,
    ``Ontology.Behavior.duplicate_rejected,
    ``Ontology.Behavior.seed_iff,
    ``Ontology.Behavior.path_erasure,
    ``Ontology.Behavior.backend_independent,
    ``Ontology.Behavior.outcome_exact,
    ``Ontology.Behavior.outcome_rejection,
    ``Ontology.Behavior.outcome_minimal,
    ``Ontology.Behavior.local_timeout,
    ``Ontology.Behavior.manifest_location,
    ``Ontology.Behavior.restoration,
    ``Ontology.Behavior.require_both_names,
    ``Ontology.Behavior.batch_exact,
    ``Ontology.Behavior.batch_order,
    ``Ontology.Behavior.count_exact,
    ``Ontology.Behavior.count_erasure,
    ``Ontology.Behavior.map_preserved,
    ``Ontology.Behavior.map_defined,
    ``Ontology.Behavior.handle_exact,
    ``Ontology.Behavior.cycle_first,
    ``Ontology.Behavior.cache_iff,
    ``Ontology.Behavior.retry_after_failure,
    ``Ontology.Behavior.transaction_change,
    ``Ontology.Behavior.registry_scope,
    ``Ontology.Behavior.queries_factor,
    ``Ontology.Behavior.workspace_paths,
    ``Ontology.Behavior.snapshot_columns,
    ``Ontology.Behavior.snapshot_lossless,
    ``Ontology.Behavior.coverage,
    ``Ontology.Lifecycle.coverage,
    ``Ontology.Computation.bindings_iff,
    ``Ontology.Computation.key_substitution,
    ``Ontology.Computation.ordered_visits,
    ``Ontology.Computation.visit_count,
    ``Ontology.Computation.duplicate_rejected,
    ``Ontology.Computation.proposals_unique,
    ``Ontology.Computation.fuse_program,
    ``Ontology.Computation.prices_preserve,
    ``Ontology.Computation.guard_prefix,
    ``Ontology.Computation.guard_value,
    ``Ontology.Computation.guarded_dot,
    ``Ontology.Computation.tile_roundtrip,
    ``Ontology.Computation.placement_preserves,
    ``Ontology.Computation.invalid_placement,
    ``Ontology.Computation.worker_inputs,
    ``Ontology.Computation.repeated_inputs,
    ``Ontology.Computation.lowering_iff,
    ``Ontology.Computation.matrix_planes,
    ``Ontology.Computation.product_planes,
    ``Ontology.Computation.mode_order,
    ``Ontology.Computation.reported_winner_required,
    ``Ontology.Computation.flush_observable,
    ``Ontology.Computation.prepared_exact,
    ``Ontology.Computation.unique,
    ``Ontology.Computation.coverage,
    ``Ontology.Storage.terminal_tag,
    ``Ontology.Storage.plain_file,
    ``Ontology.Storage.exact_resolution,
    ``Ontology.Storage.rejects,
    ``Ontology.Storage.unverified,
    ``Ontology.Storage.original_position,
    ``Ontology.Storage.output_substitution,
    ``Ontology.Storage.owner_substitution,
    ``Ontology.Storage.injective,
    ``Ontology.Storage.commutes,
    ``Ontology.Storage.authenticated,
    ``Ontology.Storage.relocation,
    ``Ontology.Storage.substitution,
    ``Ontology.Storage.distinct_retention,
    ``Ontology.Storage.ordered,
    ``Ontology.Storage.coverage,
    ``Ontology.Storage.unique,
    ``Ontology.Runtime.necessary,
    ``Ontology.Runtime.cannot_erase,
    ``Ontology.Runtime.singleton_erasure,
    ``Ontology.Runtime.backend_distinction,
    ``Ontology.Runtime.derived_diagnosis,
    ``Ontology.Runtime.autocast_erasure,
    ``Ontology.Runtime.pcg_roundtrip,
    ``Ontology.Runtime.checkpoint_roundtrip,
    ``Ontology.Runtime.binding_erasure,
    ``Ontology.Runtime.structure_projection,
    ``Ontology.Runtime.reuse_stage_id,
    ``Ontology.Runtime.reuse_reference,
    ``Ontology.Runtime.independent_interfaces,
    ``Ontology.Runtime.no_untagged_merge,
    ``Ontology.Runtime.unique,
    ``Ontology.Runtime.coverage,
    ``Ontology.Operations.request_erasure,
    ``Ontology.Operations.response_erasure,
    ``Ontology.Operations.projection_required,
    ``Ontology.Operations.retry_distinction,
    ``Ontology.Operations.attempt_path_derived,
    ``Ontology.Operations.witnessed,
    ``Ontology.Operations.distinct_shapes,
    ``Ontology.Operations.signatures_closed,
    ``Ontology.Erasure.observation_erasure,
    ``Ontology.Erasure.reason_required,
    ``Ontology.Erasure.missing_field_required,
    ``Ontology.Erasure.anonymous_product,
    ``Ontology.Erasure.adapter_coverage,
    ``Ontology.Passive.coverage,
    ``Ontology.Passive.readiness_minimal,
    ``Ontology.Passive.status_minimal,
    ``Ontology.Derived.projection_minimal,
    ``Ontology.Derived.omit_iff,
    ``Ontology.Derived.comparison_minimal,
    ``Ontology.Derived.equalRuns_iff,
    ``Ontology.Derived.response_minimal,
    ``Ontology.Derived.recover_environment,
    ``Ontology.Derived.environment_minimal,
    ``Ontology.Derived.lock_required,
    ``Ontology.Derived.present_iff,
    ``Ontology.Reduction.compiler_distinct,
    ``Portable.Certification.PlanReplay.rename_roles,
    ``Portable.Certification.PlanReplay.rename_outputs,
    ``Portable.Certification.PlanReplay.original_iff,
    ``Portable.Certification.PlanReplay.matches_iff,
    ``Portable.Certification.PlanReplay.weighted_correct,
    ``Portable.Certification.PlanReplay.strict_product,
    ``Portable.Certification.PlanReplay.acceptance_iff,
    ``Portable.Certification.PlanReplay.reject_omission,
    ``Portable.Certification.WorkerReplay.covers_iff,
    ``Portable.Certification.WorkerReplay.faithful_iff,
    ``Portable.Certification.WorkerReplay.acceptance_iff,
    ``Portable.Certification.WorkerReplay.reject_omission,
    ``Portable.Certification.OutputCheck.cell_complete,
    ``Portable.Certification.Arithmetic.signed_block,
    ``Portable.Certification.Arithmetic.singleton,
    ``Portable.Certification.Arithmetic.signed_product,
    ``Portable.Certification.Arithmetic.sum_range,
    ``Portable.Certification.Arithmetic.guarded_mean,
    ``Portable.Certification.Arithmetic.checked_iff,
    ``Portable.Certification.Arithmetic.decisions_iff,
    ``Portable.Certification.Arithmetic.independent_acceptance_iff,
    ``Portable.Certification.Arithmetic.original_correct,
    ``Portable.Certification.OutputCheck.word_iff,
    ``Portable.Certification.OutputCheck.field_iff,
    ``Portable.Certification.OutputCheck.ordered_iff,
    ``Portable.Certification.OutputCheck.verify_iff,
    ``Portable.Certification.OutputCheck.reject_undefined,
    ``Portable.Certification.OutputCheck.minimum_iff,
    ``Ontology.Replay.ordered,
    ``Ontology.Replay.recover_words,
    ``Ontology.Replay.words_injective,
    ``Ontology.Replay.pinned_replay,
    ``Ontology.Replay.unique_result,
    ``Ontology.Relations.unique_names,
    ``Ontology.Relations.emitted,
    ``Ontology.Minimal.quotient_minimal,
    ``Ontology.Minimal.factor_correct,
    ``Ontology.Minimal.cannot_merge,
    ``Ontology.Minimal.derived,
    ``Ontology.Minimal.role_required,
    ``Ontology.Minimal.citation_minimal,
    ``Ontology.Minimal.selected_field_minimal,
    ``Ontology.Minimal.signature_minimal,
    ``Ontology.Minimal.rebind_injective,
    ``Ontology.Minimal.projection_parity,
    ``Ontology.Minimal.owner_required,
    ``Ontology.Minimal.selector_required,
    ``Ontology.Minimal.group_address_derived,
    ``Ontology.Minimal.result_minimal,
    ``Ontology.Minimal.producer_required,
    ``Ontology.Minimal.fields_required,
    ``Ontology.Reduction.deterministic,
    ``Ontology.Reduction.total,
    ``Ontology.Reduction.exact_inventory,
    ``Ontology.Reduction.retired,
    ``Ontology.Reduction.indexed_binary,
    ``Ontology.Reduction.slot_injective,
    ``Ontology.Reduction.exhaustive,
    ``Ontology.Minimal.shared_input,
    ``Ontology.Minimal.registered_context,
    ``Ontology.Minimal.receipt_projection,
    ``Ontology.Mapping.formal_unique,
    ``Ontology.Mapping.checked,
    ``Ontology.Mapping.module_names,
    ``Ontology.Mapping.class_names,
    ``Ontology.Mapping.field_names,
    ``Ontology.Mapping.check_iff,
    ``Ontology.Mapping.recover_projection,
    ``Ontology.Mapping.projection_injective,
    ``Ontology.Mapping.same_definition,
    ``Ontology.Wire.retain_iff,
    ``Ontology.Wire.retain_order,
    ``Ontology.Wire.published_unique,
    ``Ontology.Wire.admit_iff,
    ``Ontology.Wire.field_order,
    ``Ontology.Wire.field_unique,
    ``Ontology.Wire.bind_iff,
    ``Ontology.Wire.bind_once,
    ``Ontology.Wire.canonical_iff,
    ``Ontology.address_eq_iff,
    ``Ontology.resolve_reference,
    ``Ontology.collision_rejected,
    ``Ontology.selection_preserves_address,
    ``Ontology.resolve_whole,
    ``Ontology.distinct_executions,
    ``Ontology.resolve_whole_iff,
    ``Ontology.forget_injective_iff,
    ``Ontology.position_bijective_iff,
    ``Ontology.lookup_suffices,
    ``Ontology.reference_suffices,
    ``Ontology.address_survives_append,
    ``Ontology.entry_ref_iff,
    ``Ontology.resolve_entry,
    ``Ontology.report_is_function,
    ``Ontology.at_position,
    ``Ontology.replay_iff,
    ``Ontology.result_is_observation,
    ``Ontology.result_at_producer,
    ``Ontology.recover_old,
    ``Ontology.recover_new,
    ``Ontology.Verification.verifier_is_computation,
    ``Ontology.Verification.passed_sound,
    ``Ontology.Verification.failed_sound,
    ``Ontology.Verification.no_conflict,
    ``Ontology.Verification.decisive,
    ``Ontology.Diagnostic.diagnostic_is_result,
    ``Ontology.Diagnostic.coverage_iff,
    ``Ontology.Diagnostic.pinned_iff,
    ``Ontology.Citation.selection_criterion,
    ``Ontology.Citation.extra_identifier,
    ``Ontology.Citation.target_recovers_slot,
    ``Ontology.Citation.two_uses,
    ``Portable.Certification.Translation.reconcile_iff,
    ``Portable.Certification.Translation.agree_iff,
    ``Portable.Certification.Translation.source_equivalence,
    ``Portable.Certification.Translation.release_iff,
    ``Portable.Certification.Translation.accepted_iff,
    ``Portable.Certification.Translation.admission_before_capture,
    ``Portable.Certification.Translation.literal_nearest,
    ``Portable.Certification.Translation.unroll_iff,
    ``Portable.Certification.Translation.numpy_translation_correct,
    ``Portable.Certification.Translation.fx_translation_correct,
    ``Portable.Certification.Translation.jax_translation_correct,
    ``Portable.Certification.Translation.frontend_agreement,
    ``Portable.Certification.Translation.all_occurrences,
    ``Portable.Certification.Translation.reject_changed,
    ``Portable.Certification.Translation.checked_lowering,
    ``Portable.Certification.Interface.select_iff,
    ``Portable.Certification.Interface.ordinary_entry_preserved,
    ``Portable.Certification.Interface.standalone_matches_managed,
    ``Portable.Certification.Interface.boundaries,
    ``Portable.Certification.Routing.retry_authorized,
    ``Portable.Certification.Routing.safe_step,
    ``Portable.Certification.Routing.no_downgrade,
    ``Portable.Certification.Routing.fail_closed,
    ``Portable.Certification.Routing.fallback_only_before_launch,
    ``Portable.Certification.Routing.ambiguous_requires_exact,
    ``Portable.Certification.Routing.only_checked,
    ``Portable.Certification.Routing.zero_native_events,
    ``Portable.Certification.Routing.classify_iff,
    ``Portable.Certification.Routing.native_once,
    ``Portable.Certification.Routing.event_count,
    ``Portable.Certification.Routing.routing_boundaries,
    ``Portable.Certification.Interface.invocation_witnesses,
    ``Portable.Certification.Interface.lifecycle_witnesses,
    ``Portable.Certification.Routing.event_order,
    ``Portable.Certification.Routing.rejection_iff,
    ``Portable.Certification.Routing.portable_iff,
    ``Portable.Certification.Routing.repeated_failure,
    ``Portable.Certification.Screen.grid_decode,
    ``Portable.Certification.Screen.virtual_successor,
    ``Portable.Certification.Screen.grid_strict,
    ``Portable.Certification.VectorPlanes.orderedFusion,
    ``Portable.Certification.VectorPlanes.plane,
    ``Portable.Certification.VectorPlanes.reconstruct,
    ``Portable.Certification.VectorPlanes.reduceAndRound,
    ``Portable.Certification.VectorPlanes.anyPlanes,
    ``Portable.Certification.VectorPlanes.planeLimits,
    ``Portable.Certification.VectorPlanes.splitBounds,
    ``Portable.Certification.VectorPlanes.admitted64,
    ``Portable.Certification.VectorPlanes.scaleOnce,
    ``Portable.Certification.VectorPlanes.unbias,
    ``Portable.Certification.VectorPlanes.vectorProgram,
    ``Portable.Certification.VectorPlanes.maskedProjection,
    ``Portable.Certification.VectorPlanes.checkedReduction,
    ``Portable.Certification.ExactColumns.affine,
    ``Portable.Certification.ExactColumns.cancel,
    ``Portable.Certification.ExactColumns.guardPreserved,
    ``Portable.Certification.ExactColumns.enclosure,
    ``Portable.Certification.ExactColumns.screened,
    ``Portable.Certification.ExactColumns.budget,
    ``Portable.Certification.ExactColumns.diagonal,
    ``Portable.Certification.ExactColumns.cell,
    ``Portable.Certification.ExactColumns.mirror,
    ``Portable.Certification.ExactColumns.reconstruct,
    ``Portable.Certification.ExactColumns.diagonalWeight,
    ``Portable.Certification.ExactColumns.outer,
    ``Portable.Certification.ExactColumns.fused,
    ``Portable.Certification.ExactColumns.compose,
    ``Portable.Certification.AdaptivePrecision.small.plus,
    ``Portable.Certification.AdaptivePrecision.small.flip,
    ``Portable.Certification.AdaptivePrecision.small.widen,
    ``Portable.Certification.AdaptivePrecision.small.times,
    ``Portable.Certification.AdaptivePrecision.residual,
    ``Portable.Certification.AdaptivePrecision.sound,
    ``Portable.Certification.AdaptivePrecision.endpoints,
    ``Portable.Certification.AdaptivePrecision.adaptive,
    ``Portable.Certification.AdaptivePrecision.rejectUndefined,
    ``Portable.Certification.AdaptivePrecision.Limbs.exactPass,
    ``Portable.Certification.AdaptivePrecision.Limbs.carry,
    ``Portable.Certification.AdaptivePrecision.Limbs.bounded,
    ``Portable.Certification.AdaptivePrecision.Limbs.machineStep,
    ``Portable.Certification.AdaptivePrecision.Limbs.capacity,
    ``Portable.Certification.AdaptivePrecision.Limbs.trim,
    ``Portable.Certification.AdaptivePrecision.Limbs.nearest,
    ``Portable.Certification.AdaptivePrecision.init,
    ``Portable.Certification.AdaptivePrecision.next,
    ``Portable.Certification.AdaptivePrecision.chain,
    ``Portable.Certification.AdaptivePrecision.screenedProduct,
    ``Portable.Certification.AdaptivePrecision.productWindow,
    ``Portable.Certification.AdaptivePrecision.corrected,
    ``Portable.Certification.AdaptivePrecision.fromGrid,
    ``Portable.Certification.AdaptivePrecision.contract,
    ``Portable.Certification.AdaptivePrecision.lattice,
    ``Portable.Certification.AdaptivePrecision.apart,
    ``Portable.Certification.AdaptivePrecision.translation,
    ``Portable.Certification.AdaptivePrecision.skipScreen,
    ``Portable.Certification.AdaptivePrecision.shift,
    ``Portable.Certification.AdaptivePrecision.negativeResidual,
    ``Portable.Certification.AdaptivePrecision.plain,
    ``Portable.Certification.AdaptivePrecision.selected,
    ``Portable.Certification.AdaptivePrecision.quotientTrace,
    ``Portable.Certification.AdaptivePrecision.quotientWindow,
    ``Portable.Certification.Screen.cell_between,
    ``Portable.Certification.Screen.global_nearest,
    ``Portable.Certification.Screen.unique,
    ``Portable.Certification.Screen.trace_sound,
    ``Portable.Certification.Screen.bounds_sound,
    ``Portable.Certification.Screen.proposal_sound,
    ``Portable.Certification.Screen.row_sound,
    ``Portable.Certification.Screen.variance_value,
    ``Portable.Certification.Screen.distance_value,
    ``Portable.Certification.Screen.source_decode,
    ``Portable.Certification.ColumnAudit.accept_sound,
    ``Portable.Certification.ColumnAudit.packet_correct,
    ``Portable.Certification.Screen.width_eq,
    ``Portable.Certification.Screen.packet_sound,
    ``Portable.Certification.Screen.stable,
    ``Portable.Certification.Screen.clear_scale,
    ``Portable.Certification.Screen.word_correct,
    ``Portable.Certification.Screen.packet_rounding,
    ``Portable.Certification.ColumnPlans.square,
    ``Portable.Certification.ColumnPlans.positiveProduct,
    ``Portable.Certification.ColumnPlans.normalize,
    ``Portable.Certification.ColumnPlans.distanceDigits,
    ``Portable.Certification.ColumnPlans.zipDot,
    ``Portable.Certification.ColumnPlans.mapSquare,
    ``Portable.Certification.ColumnPlans.sumShift,
    ``Portable.Certification.ColumnPlans.rowBound,
    ``Portable.Certification.ColumnPlans.moment,
    ``Portable.Certification.ColumnPlans.stepBound,
    ``Portable.Certification.ColumnPlans.roundInterval,
    ``Portable.Certification.ColumnPlans.digitTree,
    ``Portable.Certification.ColumnPlans.triangularExact,
    ``Portable.Certification.ColumnPlans.positiveSum,
    ``Portable.Certification.ColumnPlans.scaledVariance,
    ``Portable.Certification.ColumnPlans.diffBound,
    ``Portable.Certification.Specification.matchesRows_iff,
    ``Portable.Certification.Specification.all_rows,
    ``Portable.Certification.Specification.interpret_agrees,
    ``Portable.Certification.Specification.PythonScalar.lower_correct,
    ``Portable.Certification.Specification.PythonScalar.replay_correct,
    ``Portable.Certification.Scientific.certified_iff,
    ``Portable.Certification.Scientific.ambiguous,
    ``Portable.Certification.Scientific.selected_member,
    ``Portable.Certification.Scientific.undefined_iff,
    ``Portable.Certification.Scientific.exact_summary,
    ``Portable.Certification.Scientific.report_lineage,
    ``Portable.Certification.Scientific.ordered_identity,
    ``Portable.Certification.Scientific.group_spec,
    ``Portable.Certification.Scientific.projection_iff,
    ``Portable.Certification.Rational.memo_occurrences,
    ``Portable.Certification.Rational.version_two_replay,
    ``Portable.Certification.SparseResidual.support_mono,
    ``Portable.Certification.SparseResidual.shift_guard,
    ``Portable.Certification.SparseResidual.minimal_shift,
    ``Portable.Certification.SparseResidual.split_bits,
    ``Portable.Certification.SparseResidual.survey,
    ``Portable.Certification.SparseResidual.parts,
    ``Portable.Certification.SparseResidual.trim_exact,
    ``Portable.Certification.SparseResidual.disjoint,
    ``Portable.Certification.SparseResidual.reconstruct,
    ``Portable.Certification.SparseResidual.shorter_side,
    ``Portable.Certification.SparseResidual.guards,
    ``Portable.Certification.SparseResidual.exact,
    ``Portable.Certification.SparseResidual.ordered,
    ``Portable.Certification.PackedDiagnostic.high_order,
    ``Portable.Certification.PackedDiagnostic.order,
    ``Portable.Certification.PackedDiagnostic.ties,
    ``Portable.Certification.PackedDiagnostic.decisions,
    ``Portable.Certification.PackedDiagnostic.stable_order,
    ``Portable.Certification.PackedDiagnostic.linear,
    ``Portable.Certification.PackedDiagnostic.projection,
    ``Portable.Certification.PackedDiagnostic.complement,
    ``Portable.Certification.PackedDiagnostic.moments,
    ``Portable.Certification.PackedDiagnostic.mean,
    ``Portable.Certification.PackedDiagnostic.variance,
    ``Portable.Certification.PackedDiagnostic.report,
    ``Portable.Certification.PackedDiagnostic.envelope,
    ``Portable.Certification.PackedDiagnostic.bounded_projection,
    ``Portable.Certification.PackedDiagnostic.sum_bound,
    ``Portable.Certification.PackedDiagnostic.centered_bound,
    ``Portable.Certification.PackedDiagnostic.store,
    ``Portable.Certification.PackedDiagnostic.stored_stats,
    ``Portable.Certification.PackedDiagnostic.extend,
    ``Portable.Certification.PackedDiagnostic.reuse,
    ``Portable.Certification.Radix.simd,
    ``Portable.Certification.Radix.gemm,
    ``Portable.Certification.Radix.scaled_columns,
    ``Portable.Certification.Radix.toom3,
    ``Portable.Certification.Radix.matrix_digits,
    ``Portable.Certification.Radix.balance,
    ``Portable.Certification.Radix.partition,
    ``Portable.Certification.Radix.vectorize,
    ``Portable.Certification.Radix.mean_difference,
    ``Portable.Certification.Radix.packed,
    ``Portable.Certification.Radix.automatic,
    ``Portable.Certification.Radix.Two.three,
    ``Portable.Certification.Radix.Two.three_machine,
    ``Portable.Certification.Radix.Two.combined_fits,
    ``Portable.Certification.Radix.Two.subtraction_safe,
    ``Portable.Certification.Radix.Two.two_insufficient,
    ``Portable.Certification.Compact.correct,
    ``Portable.Certification.Compact.ordered,
    ``Portable.Certification.Compact.reverse,
    ``Portable.Certification.Compact.restore,
    ``Portable.Certification.Compact.bound,
    ``Portable.Certification.Compact.safe,
    ``Portable.Certification.Resident.decode,
    ``Portable.Certification.Resident.magnitude,
    ``Portable.Certification.Resident.product_eq,
    ``Portable.Certification.Resident.vector_eq,
    ``Portable.Certification.Resident.field_eq,
    ``Portable.Certification.Resident.batch_eq,
    ``Portable.Certification.Resident.gather,
    ``Portable.Certification.Bank.keyed_eq,
    ``Portable.Certification.Bank.keyed_accepted,
    ``Portable.Certification.Bank.root_sound,
    ``Portable.Certification.Bank.achievable,
    ``Portable.Certification.Bank.minimum,
    ``Portable.Certification.Bank.join_count,
    ``Portable.Certification.Reuse.reuse_exact,
    ``Portable.Certification.Reuse.reject_changed,
    ``Portable.Certification.Reuse.run_again,
    ``Portable.Certification.Reuse.endpoints,
    ``Portable.Certification.Reuse.delivery,
    ``Portable.Certification.Reuse.derive_eq,
    ``Portable.Certification.Reuse.new_fields,
    ``Portable.Certification.Prepared.direct_units,
    ``Portable.Certification.Prepared.prefix_products,
    ``Portable.Certification.Prepared.prefix_panel,
    ``Portable.Certification.Prepared.prefix_bound,
    ``Portable.Certification.Prepared.magnitude_energy,
    ``Portable.Certification.Prepared.scaled_energy,
    ``Portable.Certification.Prepared.fused_energy,
    ``Portable.Certification.Prepared.energy_bound,
    ``Portable.Certification.Prepared.energy_limbs,
    ``Portable.Certification.Prepared.digit_step,
    ``Portable.Certification.Prepared.digit_product,
    ``Portable.Certification.Prepared.digit_norm,
    ``Portable.Certification.Prepared.grouped_dot,
    ``Portable.Certification.Prepared.sum_planes,
    ``Portable.Certification.Prepared.plane_safe,
    ``Portable.Certification.Prepared.pair_identity,
    ``Portable.Certification.Prepared.panel_total,
    ``Portable.Certification.Prepared.fold_moments,
    ``Portable.Certification.Prepared.shared_total,
    ``Portable.Certification.Prepared.shared_mean,
    ``Portable.Certification.Prepared.shared_variance,
    ``Portable.Certification.Prepared.gram_bound,
    ``Portable.Certification.Prepared.gram_partial,
    ``Portable.Certification.Prepared.gram_split,
    ``Portable.Certification.Prepared.gram_recombine,
    ``Portable.Certification.Planning.factor_left_correct,
    ``Portable.Certification.Planning.factor_right_correct,
    ``Portable.Certification.Planning.first_error,
    ``Portable.Certification.Planning.scaled_correct,
    ``Portable.Certification.Prepared.dot_residue,
    ``Portable.Certification.Prepared.product_error,
    ``Portable.Certification.Prepared.recover_dot,
    ``Portable.Certification.Prepared.wide_exact,
    ``Portable.Certification.Prepared.block_iff,
    ``Portable.Certification.Prepared.sub_exact,
    ``Portable.Certification.Prepared.dot_exact,
    ``Portable.Certification.Prepared.restore_scale,
    ``Portable.Certification.Planning.derivation_sound,
    ``Portable.Certification.Planning.roots_sound,
    ``Portable.Certification.Planning.selected_plan_correct,
    ``Portable.Certification.Planning.first_minimum,
    ``Portable.Certification.Planning.selection_preserves,
    ``Portable.Certification.Rational.power_iff,
    ``Portable.Certification.Rational.mean_iff,
    ``Portable.Certification.Rational.meanRows_iff,
    ``Portable.Certification.Rational.variance_iff,
    ``Portable.Certification.Rational.variance_singleton,
    ``Portable.Certification.Rational.vsub_coordinate,
    ``Portable.Certification.Rational.dot_iff,
    ``Portable.Certification.Rational.squaredDistance_iff,
    ``Portable.Certification.Rational.bind_tabulation_iff,
    ``Portable.Certification.Rational.geometry_defined,
    ``Portable.Certification.Rational.series_shape,
    ``Portable.Certification.Rational.series_count,
    ``Portable.Certification.Rational.body_iff,
    ``Portable.Certification.Rational.map_iff,
    ``Portable.Certification.Rational.zipWith_iff,
    ``Portable.Certification.Rational.axis_iff,
    ``Portable.Certification.Rational.coordinate_at,
    ``Portable.Certification.Rational.coordinate_missing,
    ``Portable.Certification.Rational.tabulate_iff,
    ``Portable.Certification.Rational.selection_iff,
    ``Portable.Certification.Rational.selection_domain,
    ``Portable.Certification.Rational.index_selection,
    ``Portable.Certification.Rational.reduction_iff,
    ``Portable.Certification.Rational.reduction_coordinate,
    ``Portable.Rational.scalar_roundtrip,
    ``Portable.Rational.scalar_sound,
    ``Portable.Certification.Rational.versioned_scalar_semantics,
    ``Portable.Certification.Rational.projected_scalar_iff,
    ``Portable.Certification.Rational.projected_index_iff,
    ``Portable.Certification.Rational.projected_reduction_iff,
    ``Portable.Certification.Rational.projected_geometry_iff,
    ``Portable.Rational.Tree.run_iff,
    ``Portable.Certification.Rational.collection_expansions,
    ``Portable.Certification.Rational.collection_boundaries,
    ``Portable.Certification.Rational.quotient_iff,
    ``Portable.Certification.Rational.evaluate_iff,
    ``Portable.Certification.Rational.zero_preserves_failure,
    ``Portable.Certification.Rational.exact_sign,
    ``Portable.Certification.Scientific.summary_signature,
    ``Portable.Certification.Scientific.summary_empty,
    ``Portable.Certification.Scientific.statistics_erasure,
    ``Portable.Certification.Scientific.summary_minimal,
    ``Portable.Certification.Sharing.matching_results_iff,
    ``Portable.Certification.Sharing.metric_result_reuse_iff,
    ``Portable.Certification.Sharing.load_preserves_verified_result,
    ``Portable.Certification.Sharing.retained_metric_reuse,
    ``Portable.Certification.Sharing.checked_worker_faithful,
    ``Portable.Certification.Sharing.isolated_replay,
    ``Portable.Certification.Sharing.resident_mem,
    ``Portable.Certification.Sharing.resident_unique,
    ``Portable.Certification.Sharing.discovery_precedes_partition,
    ``Portable.Certification.Batch.failure_iff,
    ``Portable.Certification.Batch.shared_failure,
    ``Portable.Certification.Batch.lookup_order,
    ``Portable.Certification.Batch.schedule_preserves_batch,
    ``Portable.Certification.Batch.invalid_schedule,
    ``Portable.Certification.Batch.live_once,
    ``Portable.Certification.Batch.visit_coverage,
    ``Portable.Certification.Batch.independent_success,
    ``Portable.Certification.Batch.scatter_batch_failure,
    ``Portable.Certification.Batch.schedule_witnesses,
    ``Portable.Certification.Sharing.path_order,
    ``Portable.Certification.Sharing.unique_paths,
    ``Portable.Certification.Sharing.trace_iff,
    ``Portable.Certification.Sharing.bad_use,
    ``Portable.Certification.Sharing.bucket_iff,
    ``Portable.Certification.Sharing.step_ok,
    ``Portable.Certification.Sharing.run_ok,
    ``Portable.Certification.Sharing.gather_ok,
    ``Portable.Certification.Sharing.execution_eq,
    ``Portable.Certification.Sharing.decode_iff,
    ``Portable.Certification.Sharing.graph_witnesses,
    ``Portable.Certification.Sharing.P.member_origin,
    ``Portable.Certification.Sharing.uses_preserved,
    ``Portable.Certification.Sharing.annotated_trace,
    ``Portable.Certification.Sharing.occurrence_order,
    ``Portable.Certification.Sharing.discovery_complete,
    ``Portable.Certification.Sharing.table_exact,
    ``Portable.Certification.Sharing.interning_iff,
    ``Portable.Certification.Sharing.conflicting_declarations,
    ``Portable.Certification.Sharing.restore_roles,
    ``Portable.Certification.Sharing.restore_fields,
    ``Portable.Certification.Sharing.lower_exact,
    ``Portable.Certification.Sharing.complete_results,
    ``Portable.Certification.Sharing.typed_iff,
    ``Portable.Certification.Sharing.lower_typed,
    ``Portable.Certification.Sharing.ordinal_conflict,
    ``Portable.Certification.Sharing.ordinal_after_projection,
    ``Portable.Certification.Sharing.projection_first,
    ``Portable.Certification.Sharing.projected_success_iff,
    ``Portable.Certification.Sharing.projected_key_iff,
    ``Portable.Certification.Sharing.projected_expansion,
    ``Portable.Certification.Sharing.projected_partition,
    ``Portable.Certification.Sharing.projected_witnesses,
    ``Portable.Certification.Sharing.classes_iff,
    ``Portable.Certification.Sharing.expansion_preserves_request,
    ``Portable.Certification.Sharing.index_iff,
    ``Portable.Certification.Sharing.field_witnesses,
    ``Portable.Certification.Sharing.audit_witnesses,
    ``Portable.Certification.Sharing.discovery_witnesses,
    ``Portable.Certification.Sharing.malformed_witnesses,
    ``Portable.Certification.Projection.projection_preserves_occurrences,
    ``Portable.Certification.Projection.invalid_rejected,
    ``Portable.Certification.Projection.source_order,
    ``Portable.Certification.Projection.repeated_use_witness,
    ``Portable.Certification.Projection.original_index,
    ``Portable.Certification.Projection.replay_iff,
    ``Portable.Certification.Projection.boundary_witnesses,
    ``Portable.Certification.Batch.evaluateEach_iff,
    ``Portable.Certification.Batch.evaluateBatch_iff,
    ``Portable.Certification.Batch.overflow_witness,
    ``Portable.Certification.Projection.complete_index,
    ``Portable.Certification.Projection.binding_correct,
    ``Portable.Certification.Batch.compatible_iff,
    ``Portable.Certification.Batch.check_iff,
    ``Portable.Certification.Batch.batch_acceptance_iff,
    ``Portable.Certification.Batch.invalid_rejected,
    ``Portable.Certification.Batch.failed_call_rejected,
    ``Portable.Certification.Batch.replay_iff,
    ``Portable.Certification.Batch.boundary_witnesses,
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
    ``StageProvenance.different_attempt_results,
    ``StageProvenance.required_sound,
    ``StageProvenance.required_complete,
    ``StageProvenance.required_rename,
    ``StageProvenance.resultPair_correct,
    ``StageProvenance.native_required_iff,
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
    -- Exact interpretation, plan equivalence and complete metric results.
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
    ``Methods.CheckResult.asRat_iff,
    ``Methods.CheckResult.select_iff,
    ``Methods.CheckResult.unique_selection,
    ``Methods.CheckResult.exclude_verdict,
    ``Methods.CheckResult.exclude_links,
    ``Methods.CheckResult.accepts_iff,
    ``Methods.CheckResult.unique_result,
    ``Methods.CheckDependency.accepts_iff,
    ``Methods.CheckDependency.same_result,
    ``Methods.CheckDependency.scalar_iff,
    ``Methods.CheckDependency.labels_iff,
    ``Methods.CheckDependency.matrix_iff,
    ``Methods.CheckDependency.iterations_iff,
    ``Methods.CheckDependency.vector_iff,
    ``Methods.CheckDependency.selected_source,
    ``Methods.CheckDependency.required_source,
    ``Methods.CheckDependency.checked_iff,
    ``Methods.CheckDependency.closure,
    ``Methods.CheckDependency.strict_descent,
    ``Ontology.Reduction.compiler_distinct,
    ``Portable.Certification.PlanReplay.rename_roles,
    ``Portable.Certification.PlanReplay.rename_outputs,
    ``Portable.Certification.PlanReplay.original_iff,
    ``Portable.Certification.PlanReplay.matches_iff,
    ``Portable.Certification.PlanReplay.weighted_correct,
    ``Portable.Certification.PlanReplay.strict_product,
    ``Portable.Certification.PlanReplay.acceptance_iff,
    ``Portable.Certification.PlanReplay.reject_omission,
    ``Portable.Certification.WorkerReplay.covers_iff,
    ``Portable.Certification.WorkerReplay.faithful_iff,
    ``Portable.Certification.WorkerReplay.acceptance_iff,
    ``Portable.Certification.WorkerReplay.reject_omission,
    ``Portable.Certification.OutputCheck.cell_complete,
    ``Portable.Certification.Arithmetic.signed_block,
    ``Portable.Certification.Arithmetic.singleton,
    ``Portable.Certification.Arithmetic.signed_product,
    ``Portable.Certification.Arithmetic.sum_range,
    ``Portable.Certification.Arithmetic.guarded_mean,
    ``Portable.Certification.Arithmetic.checked_iff,
    ``Portable.Certification.Arithmetic.decisions_iff,
    ``Portable.Certification.Arithmetic.independent_acceptance_iff,
    ``Portable.Certification.Arithmetic.original_correct,
    ``Portable.Certification.OutputCheck.word_iff,
    ``Portable.Certification.OutputCheck.field_iff,
    ``Portable.Certification.OutputCheck.ordered_iff,
    ``Portable.Certification.OutputCheck.verify_iff,
    ``Portable.Certification.OutputCheck.reject_undefined,
    ``Portable.Certification.OutputCheck.minimum_iff,
    ``Portable.Certification.Translation.reconcile_iff,
    ``Portable.Certification.Translation.agree_iff,
    ``Portable.Certification.Translation.source_equivalence,
    ``Portable.Certification.Translation.release_iff,
    ``Portable.Certification.Translation.accepted_iff,
    ``Portable.Certification.Translation.admission_before_capture,
    ``Portable.Certification.Translation.literal_nearest,
    ``Portable.Certification.Translation.unroll_iff,
    ``Portable.Certification.Translation.numpy_translation_correct,
    ``Portable.Certification.Translation.fx_translation_correct,
    ``Portable.Certification.Translation.jax_translation_correct,
    ``Portable.Certification.Translation.frontend_agreement,
    ``Portable.Certification.Translation.all_occurrences,
    ``Portable.Certification.Translation.reject_changed,
    ``Portable.Certification.Translation.checked_lowering,
    ``Portable.Certification.Routing.retry_authorized,
    ``Portable.Certification.Routing.safe_step,
    ``Portable.Certification.Routing.no_downgrade,
    ``Portable.Certification.Routing.fail_closed,
    ``Portable.Certification.Routing.fallback_only_before_launch,
    ``Portable.Certification.Routing.ambiguous_requires_exact,
    ``Portable.Certification.Routing.only_checked,
    ``Portable.Certification.Routing.zero_native_events,
    ``Portable.Certification.Routing.classify_iff,
    ``Portable.Certification.Routing.event_count,
    ``Portable.Certification.Routing.routing_boundaries,
    ``Portable.Certification.Routing.event_order,
    ``Portable.Certification.Routing.rejection_iff,
    ``Portable.Certification.Routing.portable_iff,
    ``Portable.Certification.Routing.repeated_failure,
    ``Portable.Certification.Specification.matchesRows_iff,
    ``Portable.Certification.Specification.all_rows,
    ``Portable.Certification.Specification.interpret_agrees,
    ``Portable.Certification.Specification.PythonScalar.lower_correct,
    ``Portable.Certification.Specification.PythonScalar.replay_correct,
    ``Portable.Certification.Scientific.certified_iff,
    ``Portable.Certification.Scientific.ambiguous,
    ``Portable.Certification.Scientific.selected_member,
    ``Portable.Certification.Scientific.undefined_iff,
    ``Portable.Certification.Scientific.exact_summary,
    ``Portable.Certification.Scientific.report_lineage,
    ``Portable.Certification.Scientific.ordered_identity,
    ``Portable.Certification.Scientific.group_spec,
    ``Portable.Certification.Scientific.projection_iff,
    ``Portable.Certification.Rational.version_two_replay,
    ``Portable.Certification.Planning.factor_left_correct,
    ``Portable.Certification.Planning.factor_right_correct,
    ``Portable.Certification.Planning.first_error,
    ``Portable.Certification.Planning.scaled_correct,
    ``Portable.Certification.Planning.derivation_sound,
    ``Portable.Certification.Planning.roots_sound,
    ``Portable.Certification.Planning.selected_plan_correct,
    ``Portable.Certification.Planning.first_minimum,
    ``Portable.Certification.Planning.selection_preserves,
    ``Portable.Certification.Sharing.isolated_replay,
    ``Portable.Certification.Interface.ordinary_entry_preserved,
    ``Portable.Certification.Interface.standalone_matches_managed,
    ``Portable.Certification.Routing.native_once,
    ``Portable.Certification.Screen.grid_decode,
    ``Portable.Certification.Screen.virtual_successor,
    ``Portable.Certification.Screen.grid_strict,
    ``Portable.Certification.VectorPlanes.orderedFusion,
    ``Portable.Certification.VectorPlanes.plane,
    ``Portable.Certification.VectorPlanes.reconstruct,
    ``Portable.Certification.VectorPlanes.reduceAndRound,
    ``Portable.Certification.VectorPlanes.anyPlanes,
    ``Portable.Certification.VectorPlanes.planeLimits,
    ``Portable.Certification.VectorPlanes.splitBounds,
    ``Portable.Certification.VectorPlanes.admitted64,
    ``Portable.Certification.VectorPlanes.scaleOnce,
    ``Portable.Certification.VectorPlanes.unbias,
    ``Portable.Certification.VectorPlanes.vectorProgram,
    ``Portable.Certification.VectorPlanes.maskedProjection,
    ``Portable.Certification.VectorPlanes.checkedReduction,
    ``Portable.Certification.ExactColumns.affine,
    ``Portable.Certification.ExactColumns.cancel,
    ``Portable.Certification.ExactColumns.guardPreserved,
    ``Portable.Certification.ExactColumns.enclosure,
    ``Portable.Certification.ExactColumns.screened,
    ``Portable.Certification.ExactColumns.budget,
    ``Portable.Certification.ExactColumns.diagonal,
    ``Portable.Certification.ExactColumns.cell,
    ``Portable.Certification.ExactColumns.mirror,
    ``Portable.Certification.ExactColumns.reconstruct,
    ``Portable.Certification.ExactColumns.diagonalWeight,
    ``Portable.Certification.ExactColumns.outer,
    ``Portable.Certification.ExactColumns.fused,
    ``Portable.Certification.ExactColumns.compose,
    ``Portable.Certification.AdaptivePrecision.small.plus,
    ``Portable.Certification.AdaptivePrecision.small.flip,
    ``Portable.Certification.AdaptivePrecision.small.widen,
    ``Portable.Certification.AdaptivePrecision.small.times,
    ``Portable.Certification.AdaptivePrecision.residual,
    ``Portable.Certification.AdaptivePrecision.sound,
    ``Portable.Certification.AdaptivePrecision.endpoints,
    ``Portable.Certification.AdaptivePrecision.adaptive,
    ``Portable.Certification.AdaptivePrecision.rejectUndefined,
    ``Portable.Certification.AdaptivePrecision.Limbs.exactPass,
    ``Portable.Certification.AdaptivePrecision.Limbs.carry,
    ``Portable.Certification.AdaptivePrecision.Limbs.bounded,
    ``Portable.Certification.AdaptivePrecision.Limbs.machineStep,
    ``Portable.Certification.AdaptivePrecision.Limbs.capacity,
    ``Portable.Certification.AdaptivePrecision.Limbs.trim,
    ``Portable.Certification.AdaptivePrecision.Limbs.nearest,
    ``Portable.Certification.AdaptivePrecision.init,
    ``Portable.Certification.AdaptivePrecision.next,
    ``Portable.Certification.AdaptivePrecision.chain,
    ``Portable.Certification.AdaptivePrecision.screenedProduct,
    ``Portable.Certification.AdaptivePrecision.productWindow,
    ``Portable.Certification.AdaptivePrecision.corrected,
    ``Portable.Certification.AdaptivePrecision.fromGrid,
    ``Portable.Certification.AdaptivePrecision.contract,
    ``Portable.Certification.AdaptivePrecision.lattice,
    ``Portable.Certification.AdaptivePrecision.apart,
    ``Portable.Certification.AdaptivePrecision.translation,
    ``Portable.Certification.AdaptivePrecision.skipScreen,
    ``Portable.Certification.AdaptivePrecision.shift,
    ``Portable.Certification.AdaptivePrecision.negativeResidual,
    ``Portable.Certification.AdaptivePrecision.plain,
    ``Portable.Certification.AdaptivePrecision.selected,
    ``Portable.Certification.AdaptivePrecision.quotientTrace,
    ``Portable.Certification.AdaptivePrecision.quotientWindow,
    ``Portable.Certification.Screen.cell_between,
    ``Portable.Certification.Screen.global_nearest,
    ``Portable.Certification.Screen.unique,
    ``Portable.Certification.Screen.trace_sound,
    ``Portable.Certification.Screen.bounds_sound,
    ``Portable.Certification.Screen.proposal_sound,
    ``Portable.Certification.Screen.row_sound,
    ``Portable.Certification.Screen.variance_value,
    ``Portable.Certification.Screen.distance_value,
    ``Portable.Certification.Screen.source_decode,
    ``Portable.Certification.ColumnAudit.accept_sound,
    ``Portable.Certification.ColumnAudit.packet_correct,
    ``Portable.Certification.Screen.width_eq,
    ``Portable.Certification.Screen.packet_sound,
    ``Portable.Certification.Screen.stable,
    ``Portable.Certification.Screen.clear_scale,
    ``Portable.Certification.Screen.word_correct,
    ``Portable.Certification.Screen.packet_rounding,
    ``Portable.Certification.ColumnPlans.square,
    ``Portable.Certification.ColumnPlans.positiveProduct,
    ``Portable.Certification.ColumnPlans.normalize,
    ``Portable.Certification.ColumnPlans.distanceDigits,
    ``Portable.Certification.ColumnPlans.zipDot,
    ``Portable.Certification.ColumnPlans.mapSquare,
    ``Portable.Certification.ColumnPlans.sumShift,
    ``Portable.Certification.ColumnPlans.rowBound,
    ``Portable.Certification.ColumnPlans.moment,
    ``Portable.Certification.ColumnPlans.stepBound,
    ``Portable.Certification.ColumnPlans.roundInterval,
    ``Portable.Certification.ColumnPlans.digitTree,
    ``Portable.Certification.ColumnPlans.triangularExact,
    ``Portable.Certification.ColumnPlans.positiveSum,
    ``Portable.Certification.ColumnPlans.scaledVariance,
    ``Portable.Certification.ColumnPlans.diffBound,
    ``Portable.Certification.Rational.power_iff,
    ``Portable.Certification.Rational.mean_iff,
    ``Portable.Certification.Rational.meanRows_iff,
    ``Portable.Certification.Rational.variance_iff,
    ``Portable.Certification.Rational.variance_singleton,
    ``Portable.Certification.Rational.vsub_coordinate,
    ``Portable.Certification.Rational.dot_iff,
    ``Portable.Certification.Rational.squaredDistance_iff,
    ``Portable.Certification.Rational.bind_tabulation_iff,
    ``Portable.Certification.Rational.geometry_defined,
    ``Portable.Certification.Rational.series_shape,
    ``Portable.Certification.Rational.series_count,
    ``Portable.Certification.Rational.body_iff,
    ``Portable.Certification.Rational.map_iff,
    ``Portable.Certification.Rational.zipWith_iff,
    ``Portable.Certification.Rational.axis_iff,
    ``Portable.Certification.Rational.coordinate_at,
    ``Portable.Certification.Rational.coordinate_missing,
    ``Portable.Certification.Rational.tabulate_iff,
    ``Portable.Certification.Rational.selection_iff,
    ``Portable.Certification.Rational.selection_domain,
    ``Portable.Certification.Rational.index_selection,
    ``Portable.Rational.scalar_roundtrip,
    ``Portable.Rational.scalar_sound,
    ``Portable.Certification.Rational.versioned_scalar_semantics,
    ``Portable.Certification.Rational.projected_scalar_iff,
    ``Portable.Certification.Rational.projected_index_iff,
    ``Portable.Certification.Rational.projected_reduction_iff,
    ``Portable.Certification.Rational.projected_geometry_iff,
    ``Portable.Rational.Tree.run_iff,
    ``Portable.Certification.Rational.collection_expansions,
    ``Portable.Certification.Rational.collection_boundaries,
    ``Portable.Certification.Rational.quotient_iff,
    ``Portable.Certification.Rational.evaluate_iff,
    ``Portable.Certification.Rational.zero_preserves_failure,
    ``Portable.Certification.Rational.exact_sign,
    ``Portable.Certification.Sharing.discovery_precedes_partition,
    ``Portable.Certification.Batch.schedule_preserves_batch,
    ``Portable.Certification.Sharing.uses_preserved,
    ``Portable.Certification.Sharing.interning_iff,
    ``Portable.Certification.Sharing.expansion_preserves_request,
    ``Portable.Certification.Batch.batch_acceptance_iff,
    ``Portable.Certification.Projection.projection_preserves_occurrences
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

-- Pin the full types separately from the name and dependency audit above.
-- Ignore bound names, including syntax hygiene. Preserve every binder mode,
-- including quantifiers below applications, lambda terms and local definitions.
private def batchStatement : Lean.Expr → Lean.Expr
  | .forallE _ t b i => .forallE .anonymous (batchStatement t) (batchStatement b) i
  | .lam _ t b i => .lam .anonymous (batchStatement t) (batchStatement b) i
  | .letE _ t v b i =>
    .letE .anonymous (batchStatement t) (batchStatement v) (batchStatement b) i
  | .app f a => .app (batchStatement f) (batchStatement a)
  | .proj n i e => .proj n i (batchStatement e)
  | .mdata m e => .mdata m (batchStatement e)
  | e => e

-- Compare declaration types before Lean can insert implicit arguments.
open Lean Elab Command Portable.Certification.Batch in
run_cmd do
  let target := ``Portable.Certification.Batch.batch_acceptance_iff
  let expected ← `(∀ (cs : List Call) (rs : Replies),
      accept cs rs = true ↔ Valid cs ∧ Separate cs rs)
  liftTermElabM do
    let ty ← Term.elabType expected
    Term.synthesizeSyntheticMVarsNoPostponing
    let ty ← instantiateMVars ty
    let actual ← getConstInfo target
    unless !ty.hasMVar && actual.levelParams.isEmpty &&
        (batchStatement actual.type).equal (batchStatement ty) do
      throwError "{target} type changed: {actual.type}"

open Lean Elab Command Portable.Certification.Projection in
run_cmd do
  let target := ``Portable.Certification.Projection.projection_preserves_occurrences
  let expected ← `(∀ (s : Source) (qs : List Selection) (p : Reply),
      accept s qs p = true ↔
      Valid s qs ∧ p.identity = s.identity ∧ p.axis = s.axis ∧ p.selection = qs ∧
      p.groups = qs.map (members s) ∧
      ∀ i j, read p i j = (qs[i]?.bind fun q => (members s q)[j]?))
  liftTermElabM do
    let ty ← Term.elabType expected
    Term.synthesizeSyntheticMVarsNoPostponing
    let ty ← instantiateMVars ty
    let actual ← getConstInfo target
    unless !ty.hasMVar && actual.levelParams.isEmpty &&
        (batchStatement actual.type).equal (batchStatement ty) do
      throwError "{target} type changed: {actual.type}"

open Lean Elab Command Portable.Certification.Sharing Portable.Certification.Sharing.P in
run_cmd do
  let target := ``Portable.Certification.Sharing.uses_preserved
  let expected ← `(∀ (env : Env) (x : Tree Label) (us : List (Use Label)),
      authenticate (bound env) x = some us ↔ us = trace x ∧
        us.map Prod.fst = paths x ∧ (us.map Prod.fst).Nodup ∧
        ∀ u ∈ us, bound env u = true)
  liftTermElabM do
    let ty ← Term.elabType expected
    Term.synthesizeSyntheticMVarsNoPostponing
    let ty ← instantiateMVars ty
    let actual ← getConstInfo target
    unless !ty.hasMVar && actual.levelParams.isEmpty &&
        (batchStatement actual.type).equal (batchStatement ty) do
      throwError "{target} type changed: {actual.type}"


open Lean Elab Command Portable.Certification.Sharing Portable.Certification.Sharing.P in
run_cmd do
  let target := ``Portable.Certification.Sharing.interning_iff
  let expected ← `(∀ (hash : Tree Key → Nat) (env : Envs) (fs : Fields) (x y : Occ),
      (∃ out i, discover hash env fs = some out ∧ (x,i) ∈ out ∧ (y,i) ∈ out) ↔
        (∀ f ∈ fs, ordered env fs f.1.call = true) ∧
        (∀ r ∈ records fs, bound (env r.1.call) r.2 = true) ∧
        ordinalsAgree fs ∧ distinctNames fs ∧ (∀ f ∈ fs, typed f.2 .scalar = true) ∧
        x ∈ occurrences fs ∧ y ∈ occurrences fs ∧
        scope x.1 = scope y.1 ∧ erase x.2.2 = erase y.2.2)
  liftTermElabM do
    let ty ← Term.elabType expected
    Term.synthesizeSyntheticMVarsNoPostponing
    let ty ← instantiateMVars ty
    let actual ← getConstInfo target
    unless !ty.hasMVar && actual.levelParams.isEmpty &&
        (batchStatement actual.type).equal (batchStatement ty) do
      throwError "{target} type changed: {actual.type}"


open Lean Elab Command Portable.Certification.Sharing Portable.Certification.Sharing.P in
run_cmd do
  let target := ``Portable.Certification.Sharing.discovery_complete
  let expected ← `(∀ (hash : Tree Key → Nat) (env : Envs) (fs : Fields),
      (discover hash env fs).map (List.map Prod.fst) =
        if ready env fs then some (occurrences fs) else none)
  liftTermElabM do
    let ty ← Term.elabType expected
    Term.synthesizeSyntheticMVarsNoPostponing
    let ty ← instantiateMVars ty
    let actual ← getConstInfo target
    unless !ty.hasMVar && actual.levelParams.isEmpty &&
        (batchStatement actual.type).equal (batchStatement ty) do
      throwError "{target} type changed: {actual.type}"


open Lean Elab Command Portable.Certification.Sharing Portable.Certification.Sharing.P in
run_cmd do
  let target := ``Portable.Certification.Sharing.conflicting_declarations
  let expected ← `(∀ (hash : Tree Key → Nat) (env : Envs) (fs : Fields)
        (a b : Address) (p q : Path) (n : String) (ax ay : List String)
        (o v : Origin) (ps : List Nat) (sameCall : a.call = b.call)
        (hx : (a,p,some n,⟨1,"exact/binary64-nearest-even",.input ax o⟩) ∈ records fs)
        (hy : (b,q,some n,⟨1,"exact/binary64-nearest-even",.mean ay ps v⟩) ∈ records fs),
      discover hash env fs = none)
  liftTermElabM do
    let ty ← Term.elabType expected
    Term.synthesizeSyntheticMVarsNoPostponing
    let ty ← instantiateMVars ty
    let actual ← getConstInfo target
    unless !ty.hasMVar && actual.levelParams.isEmpty &&
        (batchStatement actual.type).equal (batchStatement ty) do
      throwError "{target} type changed: {actual.type}"


open Lean Elab Command Portable.Certification.Sharing Portable.Certification.Sharing.P in
run_cmd do
  let target := ``Portable.Certification.Sharing.expansion_preserves_request
  let expected ← `(∀ {V : Type} (a : Algebra Key V) (env : Envs) (fs : Fields)
        (code : List (Instr Key)) (roots : Roots) (us : List Record) (links : List Nat),
      audit env fs code roots us links = true ↔
        fs ≠ [] ∧ (fs.map Prod.fst).Nodup ∧
        (fs.map fun f => scope f.1).Pairwise Eq ∧
        (∀ f ∈ fs, ordered env fs f.1.call = true) ∧
        (∀ r ∈ records fs, bound (env r.1.call) r.2 = true) ∧
        ordinalsAgree fs ∧ distinctNames fs ∧ (∀ f ∈ fs, HasShape f.2 .scalar) ∧
        us = records fs ∧ roots.map Prod.fst = fs.map Prod.fst ∧
        references code roots fs = links.map some ∧
        (∀ i < code.length, i ∈ links) ∧
        (∃ ts, run build [] code = some ts ∧ ts.Nodup) ∧
        decode code (roots.map Prod.snd) = some (fs.map fun f => erase f.2) ∧
        reconstruct code roots us = some (fs.map Prod.snd) ∧
        execute a code (roots.map Prod.snd) = some (fs.map fun f => eval a (erase f.2)))
  liftTermElabM do
    let ty ← Term.elabType expected
    Term.synthesizeSyntheticMVarsNoPostponing
    let ty ← instantiateMVars ty
    let actual ← getConstInfo target
    unless !ty.hasMVar && actual.levelParams.isEmpty &&
        (batchStatement actual.type).equal (batchStatement ty) do
      throwError "{target} type changed: {actual.type}"


open Lean Elab Command Portable.Certification.Sharing Portable.Certification.Sharing.P in
run_cmd do
  let target := ``Portable.Certification.Sharing.typed_iff
  let expected ← `(∀ (x : Tree Label) (s : Portable.Shape), typed x s = true ↔ HasShape x s)
  liftTermElabM do
    let ty ← Term.elabType expected
    Term.synthesizeSyntheticMVarsNoPostponing
    let ty ← instantiateMVars ty
    let actual ← getConstInfo target
    unless !ty.hasMVar && actual.levelParams.isEmpty &&
        (batchStatement actual.type).equal (batchStatement ty) do
      throwError "{target} type changed: {actual.type}"


open Lean Elab Command Portable.Certification.Sharing Portable.Certification.Sharing.P in
run_cmd do
  let target := ``Portable.Certification.Sharing.lower_typed
  let expected ← `(∀ (o : String → Origin) {s : Portable.Shape} (x : Portable.Expr s), HasShape (lower o x) s)
  liftTermElabM do
    let ty ← Term.elabType expected
    Term.synthesizeSyntheticMVarsNoPostponing
    let ty ← instantiateMVars ty
    let actual ← getConstInfo target
    unless !ty.hasMVar && actual.levelParams.isEmpty &&
        (batchStatement actual.type).equal (batchStatement ty) do
      throwError "{target} type changed: {actual.type}"


open Lean Elab Command Portable.Certification.Sharing Portable.Certification.Sharing.P in
run_cmd do
  let target := ``Portable.Certification.Sharing.lower_exact
  let expected ← `(∀ (o : String → Origin) {s : Portable.Shape} (x : Portable.Expr s),
      eval exactOps (erase (lower o x)) = (meaning o x).map (pack s))
  liftTermElabM do
    let ty ← Term.elabType expected
    Term.synthesizeSyntheticMVarsNoPostponing
    let ty ← instantiateMVars ty
    let actual ← getConstInfo target
    unless !ty.hasMVar && actual.levelParams.isEmpty &&
        (batchStatement actual.type).equal (batchStatement ty) do
      throwError "{target} type changed: {actual.type}"


open Lean Elab Command Portable.Certification.Sharing Portable.Certification.Sharing.P in
run_cmd do
  let target := ``Portable.Certification.Sharing.complete_results
  let expected ← `(∀ {V : Type} (a : Algebra Key V) (code : List (Instr Key)) (ids : List Nat)
        (ts : List (Tree Key)) (_ : check code ids ts = true),
      results a code ids = ts.mapM (eval a))
  liftTermElabM do
    let ty ← Term.elabType expected
    Term.synthesizeSyntheticMVarsNoPostponing
    let ty ← instantiateMVars ty
    let actual ← getConstInfo target
    unless !ty.hasMVar && actual.levelParams.isEmpty &&
        (batchStatement actual.type).equal (batchStatement ty) do
      throwError "{target} type changed: {actual.type}"

open Lean Elab Command Portable.Certification.Sharing Portable.Certification.Sharing.P in
run_cmd do
  let target := ``Portable.Certification.Sharing.discovery_precedes_partition
  let expected ← `(∀ (hash : Tree Key → Nat) (env : Envs)
    (fs : Fields) (visits : List Occ) (ok : ready env fs = true)
    (p : visits.Perm (occurrences fs)),
    (∃ out, discover hash env fs = some out ∧
      (visits.map fun x => (x, assign hash fs x)).Perm out) ∧
    (∀ x ∈ visits, ∀ y ∈ visits,
      assign hash fs x = assign hash fs y ↔
        scope x.1 = scope y.1 ∧ erase x.2.2 = erase y.2.2) ∧
    (∀ x ∈ visits, (resident (visits.map (assign hash fs))).count
      (assign hash fs x) = 1) ∧
    (visits.map (assign hash fs)).length = (occurrences fs).length)
  liftTermElabM do
    let ty ← Term.elabType expected
    Term.synthesizeSyntheticMVarsNoPostponing
    let ty ← instantiateMVars ty
    let actual ← getConstInfo target
    unless !ty.hasMVar && actual.levelParams.isEmpty &&
        (batchStatement actual.type).equal (batchStatement ty) do
      throwError "{target} type changed: {actual.type}"

open Lean Elab Command Portable.Certification.Batch in
run_cmd do
  let target := ``Portable.Certification.Batch.schedule_preserves_batch
  let expected ← `(∀ (r : Inputs) (xs : List Ticket) (ts : Tiles)
    (out : List (Ticket × Option (List Nat × Option (List Rat)))),
    scatter r xs ts = some out ↔
      Covers xs ts ∧ out = xs.map (fun x => (x,some (outcome r xs x))))
  liftTermElabM do
    let ty ← Term.elabType expected
    Term.synthesizeSyntheticMVarsNoPostponing
    let ty ← instantiateMVars ty
    let actual ← getConstInfo target
    unless !ty.hasMVar && actual.levelParams.isEmpty &&
        (batchStatement actual.type).equal (batchStatement ty) do
      throwError "{target} type changed: {actual.type}"

open Lean Elab Command Portable.Certification.Batch in
run_cmd do
  let target := ``Portable.Certification.Batch.failure_iff
  let expected ← `(∀ (r : Inputs) (xs : List Ticket) (x : Ticket) (hx : x ∈ xs),
    (outcome r xs x).2 = none ↔
    ∃ y ∈ xs, y.batch = x.batch ∧
      (r.value y = none ∨ ∃ k ∈ r.uses y, r.failed k = true))
  liftTermElabM do
    let ty ← Term.elabType expected
    Term.synthesizeSyntheticMVarsNoPostponing
    let ty ← instantiateMVars ty
    let actual ← getConstInfo target
    unless !ty.hasMVar && actual.levelParams.isEmpty &&
        (batchStatement actual.type).equal (batchStatement ty) do
      throwError "{target} type changed: {actual.type}"

open Lean Elab Command Portable.Rational Portable.Certification.Rational
    Portable.Certification.Projection in
run_cmd do
  let target := ``Portable.Certification.Rational.collection_expansions
  let expected ← `(Tree.named = expanded ∧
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
        calculateWith expanded formula bindings source.axis (qs.map (members source)) = result))
  liftTermElabM do
    let ty ← Term.elabType expected
    Term.synthesizeSyntheticMVarsNoPostponing
    let ty ← instantiateMVars ty
    let actual ← getConstInfo target
    unless !ty.hasMVar && actual.levelParams.isEmpty &&
        (batchStatement actual.type).equal (batchStatement ty) do
      throwError "{target} type changed: {actual.type}"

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
  let expected ← `(∀ (e : Entry) (f : Arguments → Outcome) (metadata : String) (args : Arguments),
      decorate f metadata = f ∧ decorate f metadata args = f args ∧
      (∀ k, selectCall e = some k ↔ Valid e k) ∧
      (∀ k, Valid e k → record e (decorate f metadata) =
        some (k, e.epoch, e.step, f e.arguments)) ∧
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


-- Reject weakened release predicates, including omission of a whole tape.
open Lean Elab Command Portable.Certification.PlanReplay in
run_cmd do
  let target := ``Portable.Certification.PlanReplay.original_iff
  let expected ← `(∀ (bs : Bindings) (fs : Portable.Optimization.Request)
      (ps : List Program) (cs : List Nat) (i : Nat),
      verify bs fs ps cs i = true ↔
      (∃ nodes roots, original bs fs = some (nodes,roots) ∧ inventory nodes roots = some ps) ∧
      cs = costs ps ∧ ∃ c, cs[i]? = some c ∧ (∀ p ∈ cs.take i, c < p) ∧
        (∀ p ∈ cs.drop (i+1), c ≤ p))
  liftTermElabM do
    let ty ← Term.elabType expected
    Term.synthesizeSyntheticMVarsNoPostponing
    let ty ← instantiateMVars ty
    let actual ← getConstInfo target
    unless !ty.hasMVar && actual.levelParams.isEmpty &&
        (batchStatement actual.type).equal (batchStatement ty) do
      throwError "{target} type changed: {actual.type}"

open Lean Elab Command Portable.Certification.WorkerReplay in
run_cmd do
  let target := ``Portable.Certification.WorkerReplay.acceptance_iff
  let expected ← `(∀ (doc : Lean.Json) (shared : Bool) (a b : Reply),
      accept doc shared a b = true ↔
        (∃ t, reconstruct doc shared = .ok t ∧ faithful a.2 t ∧ faithful b.2 t) ∧
        a.1 = b.1 ∧ Portable.Certification.OutputCheck.valid ("value",64,true,doc) a.1)
  liftTermElabM do
    let ty ← Term.elabType expected
    Term.synthesizeSyntheticMVarsNoPostponing
    let ty ← instantiateMVars ty
    let actual ← getConstInfo target
    unless !ty.hasMVar && actual.levelParams.isEmpty &&
        (batchStatement actual.type).equal (batchStatement ty) do
      throwError "{target} type changed: {actual.type}"
