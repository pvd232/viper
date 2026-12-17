import Ontology.Storage
import Ontology.Runtime
import Ontology.Operations
import Lean
import Ontology.Erasure

/-! Focused axiom check for the changed declarations. -/
open Lean in
run_cmd do
  let allowed := #[``propext, ``Classical.choice, ``Quot.sound]
  let claims := #[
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
  ]
  for theoremName in claims do
    let .thmInfo _ ← getConstInfo theoremName
      | throwError "expected theorem {theoremName}"
    let axioms ← collectAxioms theoremName
    unless axioms.all (allowed.contains ·) do
      throwError "unapproved axioms for {theoremName} {axioms}"
    logInfo m!"checked {theoremName} {axioms}"
