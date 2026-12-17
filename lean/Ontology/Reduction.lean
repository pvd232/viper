import Ontology.Minimal
import Ontology.Mapping

/-! Build-time evidence only. Source names are absent from the runtime.
The operation, tag or selection in the last column distinguishes uses of a
shared destination. Retained layouts can still shed derived fields. -/
namespace Ontology.Reduction
open Mapping

inductive Rule where
  | derived | shared_input | role_required | citation_minimal
  | registered_context | group_address_derived
  deriving Lean.ToJson

abbrev Reduction := Qualified × Qualified × Rule × String

def changes : List Reduction := [
  (("knowledge.py", "DiagnosticComponent"), ("_ontology.py", "ArtifactRef"), .citation_minimal, "Select the named metric on its original occurrence"),
  (("_diagnostic.py", "Observation"), ("_occurrence.py", "ObservationModel"), .derived, "ObservationModel[Outcome]"),
  (("_diagnostic.py", "FieldValue"), ("_occurrence.py", "ObservationModel"), .derived, "Worker execution and original observation"),
  (("_diagnostic.py", "BoundMeasurement"), ("_ontology.py", "ArtifactRef"), .citation_minimal, "history.select(index).select(field)"),
  (("_portable_expression.py", "Add"), ("_portable_expression.py", "Binary"), .role_required, "op=add"),
  (("_portable_expression.py", "Sub"), ("_portable_expression.py", "Binary"), .role_required, "op=sub"),
  (("_portable_results.py", "Metric"), ("_portable_plan.py", "Plan"), .derived, "Plan.measure"),
  (("_portable_scalar.py", "Constant"), ("_portable_tree.py", "Constant"), .role_required, "Constant"),
  (("_portable_scalar.py", "ScalarInput"), ("_portable_tree.py", "ScalarInput"), .role_required, "ScalarInput"),
  (("_portable_scalar.py", "Add"), ("_portable_tree.py", "Binary"), .role_required, "op=add"),
  (("_portable_scalar.py", "Sub"), ("_portable_tree.py", "Binary"), .role_required, "op=sub"),
  (("_portable_scalar.py", "Mul"), ("_portable_tree.py", "Binary"), .role_required, "op=mul"),
  (("_portable_scalar.py", "Div"), ("_portable_tree.py", "Binary"), .role_required, "op=div"),
  (("_portable_scalar_inputs.py", "_Plan"), ("_portable_scalar_inputs.py", "ExpressionPlan"), .derived, "One tree with scalar result checked by Lean"),
  (("_portable_scalar_inputs.py", "ScalarPlan"), ("_portable_scalar_inputs.py", "ExpressionPlan"), .derived, "One tree with scalar result checked by Lean"),
  (("_portable_summary.py", "Member"), ("_portable_summary.py", "SummaryPlan"), .group_address_derived, "Ordered observation and classification"),
  (("api.py", "ValidateStageRequest"), ("api.py", "PathRequest"), .shared_input, "PathRequest"),
  (("api.py", "ValidateStageSuccess"), ("api.py", "StageValidation"), .role_required, "StageValidation[Literal['validate_stage']]"),
  (("api.py", "ValidateResolvedStageRequest"), ("api.py", "PathRequest"), .shared_input, "PathRequest"),
  (("api.py", "ValidateResolvedStageSuccess"), ("api.py", "StageValidation"), .role_required, "StageValidation[Literal['validate_resolved_stage']]"),
  (("api.py", "ValidateRunSpecRequest"), ("api.py", "PathRequest"), .shared_input, "PathRequest"),
  (("api.py", "RunSuccess"), ("api.py", "RunCompletion"), .role_required, "RunCompletion[Literal['run']]"),
  (("api.py", "ExecuteStageSuccess"), ("api.py", "RunCompletion"), .role_required, "RunCompletion[Literal['execute_stage']]"),
  (("api.py", "RetryRequest"), ("api.py", "RunRequest"), .shared_input, "RunRequest"),
  (("api.py", "ExportRunSuccess"), ("api.py", "Response"), .role_required, "Response[Literal['export_run'], RunExportResult]"),
  (("api.py", "PublicationStatusSuccess"), ("api.py", "Response"), .role_required, "Response[Literal['publication_status'], PublicationStatus]"),
  (("api.py", "RetryPublicationSuccess"), ("api.py", "Response"), .role_required, "Response[Literal['retry_publication'], PublicationStatus]"),
  (("api.py", "VerifyRunRequest"), ("api.py", "VerificationRequest"), .shared_input, "VerificationRequest"),
  (("api.py", "LineageRequest"), ("api.py", "VerificationRequest"), .shared_input, "VerificationRequest"),
  (("api.py", "VerifyBenchmarkRequest"), ("api.py", "VerificationRequest"), .shared_input, "VerificationRequest"),
  (("api.py", "VerifyPointerRequest"), ("api.py", "VerificationRequest"), .shared_input, "VerificationRequest"),
  (("api.py", "EnvDoctorRequest"), ("api.py", "APIModel"), .shared_input, "APIModel"),
  (("api.py", "CapabilitiesRequest"), ("api.py", "APIModel"), .shared_input, "APIModel"),
  (("api.py", "RestoreSuccess"), ("api.py", "Response"), .role_required, "Response[Literal['restore'], RestoreResult]"),
  (("api.py", "ArtifactStatusSuccess"), ("api.py", "Response"), .role_required, "Response[Literal['artifact_status'], ArtifactStorageStatus | CatalogPage[ArtifactStorageStatus]]"),
  (("api.py", "RunManySuccess"), ("api.py", "Response"), .role_required, "Response[Literal['run_many'], ExperimentExecutionResult]"),
  (("api.py", "CatalogRefreshSuccess"), ("api.py", "Response"), .role_required, "Response[Literal['catalog_refresh'], CatalogRefreshResult]"),
  (("api.py", "CatalogSyncSuccess"), ("api.py", "Response"), .role_required, "Response[Literal['catalog_sync'], CatalogRefreshResult]"),
  (("api.py", "SearchRunsRequest"), ("api.py", "Search"), .shared_input, "Search[RunQuery]"),
  (("api.py", "SearchRunsSuccess"), ("api.py", "SearchResult"), .role_required, "SearchResult[Literal['search_runs'], CatalogPage[CatalogRun]]"),
  (("api.py", "SearchArtifactsRequest"), ("api.py", "Search"), .shared_input, "Search[ArtifactQuery]"),
  (("api.py", "SearchArtifactsSuccess"), ("api.py", "SearchResult"), .role_required, "SearchResult[Literal['search_artifacts'], CatalogPage[CatalogArtifact]]"),
  (("api.py", "SearchMeasurementsRequest"), ("api.py", "Search"), .shared_input, "Search[MeasurementQuery]"),
  (("api.py", "SearchMeasurementsSuccess"), ("api.py", "SearchResult"), .role_required, "SearchResult[Literal['search_measurements'], CatalogPage[CatalogMeasurement]]"),
  (("api.py", "SearchBenchmarksRequest"), ("api.py", "Search"), .shared_input, "Search[BenchmarkQuery]"),
  (("api.py", "SearchBenchmarksSuccess"), ("api.py", "SearchResult"), .role_required, "SearchResult[Literal['search_benchmarks'], CatalogPage[CatalogBenchmark]]"),
  (("api.py", "PublishRunJournalSuccess"), ("api.py", "Response"), .role_required, "Response[Literal['publish_run_journal'], JournalPublicationResult]"),
  (("api.py", "KnowledgeRefreshSuccess"), ("api.py", "Response"), .role_required, "Response[Literal['knowledge_refresh'], CatalogRefreshResult]"),
  (("api.py", "KnowledgeSearchSuccess"), ("api.py", "SearchResult"), .role_required, "SearchResult[Literal['search_knowledge'], CatalogPage[CatalogKnowledgeRecord] | CatalogPage[SimilarityMatch]]"),
  (("catalog.py", "RunPage"), ("catalog.py", "CatalogPage"), .derived, "CatalogRun"),
  (("catalog.py", "ArtifactPage"), ("catalog.py", "CatalogPage"), .derived, "CatalogArtifact"),
  (("catalog.py", "MeasurementPage"), ("catalog.py", "CatalogPage"), .derived, "CatalogMeasurement"),
  (("catalog.py", "BenchmarkPage"), ("catalog.py", "CatalogPage"), .derived, "CatalogBenchmark"),
  (("inspection.py", "RunChange"), ("inspection.py", "PlanChange"), .derived, "Same path, kind and compared values"),
  (("inspection.py", "RunComparison"), ("inspection.py", "PlanDiff"), .derived, "Same two run identifiers and ordered changes"),
  (("knowledge.py", "KnowledgePage"), ("catalog.py", "CatalogPage"), .derived, "CatalogKnowledgeRecord"),
  (("knowledge.py", "SimilarityPage"), ("catalog.py", "CatalogPage"), .derived, "SimilarityMatch"),
  (("metrics.py", "MeasurementAddress"), ("_ontology.py", "ArtifactRef"), .citation_minimal, "Registered producer and original selector"),
  (("metrics.py", "Measurement"), ("_ontology.py", "Result"), .registered_context, "Result[Recording, one finite named binary64]"),
  (("references.py", "ArtifactPointerRef"), ("references.py", "Document"), .role_required, "PointerFile with required digest and length"),
  (("references.py", "ResolvedStageInvocationRef"), ("references.py", "Document"), .role_required, "InvocationFile"),
  (("references.py", "ResolvedArtifactPointerRef"), ("references.py", "Document"), .role_required, "PointerFile"),
  (("references.py", "RunPlanRef"), ("references.py", "Document"), .role_required, "PlanFile"),
  (("references.py", "RunResultRef"), ("references.py", "Document"), .role_required, "RunFile"),
  (("references.py", "ResolvedBenchmarkSpecRef"), ("references.py", "Document"), .role_required, "BenchmarkSpecFile"),
  (("references.py", "ResolvedBenchmarkResultRef"), ("references.py", "Document"), .role_required, "BenchmarkFile"),
  (("restoration.py", "ArtifactRestoreSelector"), ("artifact_values.py", "StageArtifactRef"), .derived, "Stage identifier and output name"),
  (("reuse.py", "ResolvedStageReuseRef"), ("references.py", "Document"), .role_required, "ReuseFile"),
  (("runs.py", "AttemptJournalRef"), ("references.py", "Document"), .role_required, "JournalFile"),
  (("runs.py", "ResolvedAttemptRef"), ("references.py", "Document"), .role_required, "AttemptFile"),
  (("runtime.py", "GCEBootImageRef"), ("runtime.py", "GCEProvisioningRef"), .role_required, "kind=boot_image"),
  (("runtime.py", "GCEMachineImageRef"), ("runtime.py", "GCEProvisioningRef"), .role_required, "kind=machine_image"),
  (("runtime.py", "ExecutionPolicyRef"), ("runs.py", "RunPlan"), .derived, "execution_policy uses the active ExecutionMode")
]

/-- Independently enumerate post-baseline compiler types. The original 624
declarations and their mandatory reductions remain fixed. -/
def compiler : List Qualified := [
  ("_metric_call.py", "NativeObservation"),
  ("_metric_call.py", "Arithmetic"),
  ("_metric_call.py", "PortableObservation"),
  ("_metric_call.py", "Group"),
  ("_metric_call.py", "BoundPlan"),
  ("_metric_call.py", "Result"),
  ("_metric_numpy.py", "_Request"),
  ("_metric_numpy.py", "Admission"),
  ("_metric_numpy.py", "_Job"),
  ("_metric_numpy.py", "_Reply"),
  ("_metric_numpy.py", "_Call"),
  ("_metric_signature.py", "ArraySignature"),
  ("_portable_columns.py", "Column"),
  ("_portable_columns.py", "Exact"),
  ("_portable_columns.py", "Program"),
  ("_portable_columns.py", "_Node"),
  ("_portable_columns.py", "_Ratio"),
  ("_portable_columns.py", "_Builder"),
  ("_portable_numpy.py", "Unsupported"),
  ("_portable_numpy.py", "Ref"),
  ("_portable_numpy.py", "Call"),
  ("_portable_numpy.py", "Event"),
  ("_portable_numpy.py", "Observed"),
  ("_portable_numpy.py", "Capture"),
  ("_portable_numpy.py", "_Array"),
  ("_portable_numpy.py", "_Difference"),
  ("_portable_numpy.py", "_Squares"),
  ("_portable_rational_graph.py", "_Row"),
  ("_portable_rational_graph.py", "_Series"),
  ("_portable_rational_graph.py", "Graph"),
  ("_portable_rational_replay.py", "Request"),
  ("_portable_rational_replay.py", "Files"),
  ("_portable_rational_replay.py", "_Job"),
  ("_portable_rational_replay.py", "Result"),
  ("_portable_rational_replay.py", "_Reply"),
  ("_portable_rational_replay.py", "Record"),
  ("_portable_screen.py", "Attempt"),
  ("_portable_screen.py", "Device"),
  ("_portable_screen.py", "Witness"),
  ("_portable_tensors.py", "SymbolicOnly"),
  ("_portable_trace.py", "Rewrite"),
  ("_portable_trace.py", "Selection")
]

theorem compiler_distinct : compiler.Nodup := by decide +kernel

def destination (x : Qualified) : Qualified :=
  match changes.find? (fun r => r.1 == x) with
  | some r => r.2.1
  | none => x

set_option maxHeartbeats 10000000 in
theorem deterministic : (changes.map Prod.fst).Nodup := by decide +kernel

def covers (baseline emitted : List Qualified) : Bool :=
  baseline.all (fun x => emitted.contains (destination x)) &&
  changes.all (fun r => baseline.contains r.1 && !emitted.contains r.1 && emitted.contains r.2.1)

theorem total (baseline emitted : List Qualified) (ok : covers baseline emitted = true) :
    ∀ x ∈ baseline, destination x ∈ emitted := by
  simp [covers] at ok
  rintro ⟨m,n⟩ h
  exact ok.1 m n h

theorem retired (baseline emitted : List Qualified) (ok : covers baseline emitted = true) :
    ∀ r ∈ changes, r.1 ∉ emitted ∧ r.2.1 ∈ emitted := by
  simp [covers] at ok
  rintro ⟨⟨p,n⟩,⟨q,m⟩,rule,info⟩ hr
  exact ⟨(ok.2 p n q m rule info hr).1.2, (ok.2 p n q m rule info hr).2⟩

/-- A native measurement factors into a producer context and the common
result. Other declarations each contribute one primary layout. -/
def layouts (source : Qualified) : List Qualified :=
  if source == ("metrics.py", "Measurement") then
    [destination source, ("_ontology.py", "Recording")]
  else [destination source]

/-- Compare both directions so an unaccounted wrapper fails the build. -/
def closed (baseline emitted : List Qualified) : Bool :=
  let required := baseline.flatMap layouts
  required.all (fun x => emitted.contains x) && emitted.all (fun x => required.contains x)

theorem exact_inventory (baseline emitted : List Qualified)
    (ok : closed baseline emitted = true) (x : Qualified) :
    x ∈ emitted ↔ ∃ source ∈ baseline, x ∈ layouts source := by
  rw [← List.mem_flatMap]
  have both : (∀ y ∈ baseline.flatMap layouts, y ∈ emitted) ∧
      (∀ y ∈ emitted, y ∈ baseline.flatMap layouts) := by
    simpa only [closed, Bool.and_eq_true, List.all_eq_true, List.contains_iff_mem] using ok
  exact ⟨both.2 x, both.1 x⟩

/-- A discriminator selects an operation on the same operand layout. -/
theorem indexed_binary {K A B : Type} (eval : K → A → A → B) :
    Minimal.Minimal (fun x : K × A × A => (x, eval x.1 x.2.1 x.2.2)) id :=
  Minimal.derived _

/-- Typed slots are specializations, never additional inhabitants of the
artifact identity type. The wire constructors determine the tag vocabulary. -/
def slot : Wire.DocumentKind → Qualified
  | .stage_invocation => ("references.py", "InvocationFile")
  | .artifact_pointer => ("references.py", "PointerFile")
  | .run_spec => ("references.py", "PlanFile")
  | .resolved_run => ("references.py", "RunFile")
  | .benchmark_spec => ("references.py", "BenchmarkSpecFile")
  | .benchmark_result => ("references.py", "BenchmarkFile")
  | .attempt_journal => ("runs.py", "JournalFile")
  | .resolved_attempt => ("runs.py", "AttemptFile")
  | .stage_reuse => ("reuse.py", "ReuseFile")

theorem slot_injective (a b : Wire.DocumentKind) (h : slot a = slot b) : a = b := by
  cases a <;> cases b <;> simp [slot] at *

def roles : List Wire.DocumentKind :=
  [.stage_invocation, .artifact_pointer, .run_spec, .resolved_run, .benchmark_spec,
   .benchmark_result, .attempt_journal, .resolved_attempt, .stage_reuse]

theorem exhaustive (r : Wire.DocumentKind) : r ∈ roles := by
  cases r <;> decide

def bindings : List (Qualified × Term) :=
  (roles.map fun k =>
    (slot k, .specialize "Document" [.specialize "Literal" [.name (Lean.toJson k).compress]])) ++
  [(("_diagnostic.py","Observation"), .specialize "ObservationModel" [.name "Outcome"]),
   (("metrics.py","RecordedMetric"), .specialize "Result"
      [.name "Recording", .specialize "tuple" [.specialize "tuple" [.name "MetricId", .name "FiniteBinary64"]]]),
   (("_ontology.py","MetricResult"), .specialize "Result" [.name "ArtifactRef", .name "MetricFields"]),
   (("_ontology.py","ReferenceResult"), .specialize "Result" [.name "ArtifactRef", .name "ReferenceFields"]),
   (("_ontology.py","VerificationResult"), .specialize "Result" [.name "ArtifactRef", .name "Verdict"])]

end Ontology.Reduction
