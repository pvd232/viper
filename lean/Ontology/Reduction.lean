import Ontology.Minimal
import Ontology.Mapping

/-! Build-time evidence only. Source names are absent from the runtime.
The operation, tag or selection in the last column distinguishes uses of a
shared destination. Retained layouts can still shed derived fields. -/
namespace Ontology.Reduction
open Mapping

inductive Rule where
  | derived | shared_input | role_required | citation_minimal
  | registered_context | group_address_derived | diagnostic_erasure | report_erasure
  | summary_plan_erasure | classification_erasure | question_erasure
  | observation_erasure | statistics_erasure | request_erasure | response_erasure | attempt_path_derived
  deriving Lean.ToJson

abbrev Reduction := Qualified × Qualified × Rule × String

def changes : List Reduction := [
  (("benchmark.py", "RunArtifactDraft"), ("benchmark.py", "_SavedInput"), .derived, "Bind the verified output from the artifact view with its producer, role, path and benchmark evidence"),
  (("execution/results.py", "EnrolledRun"), ("execution/results.py", "RunRegistration"), .derived, "Keep the publication operation and admitted snapshots together as the run registration"),
  (("metrics.py", "MetricContext"), ("metrics.py", "_MetricInputs"), .registered_context, "Bind config and named dependencies internally before invoking the declared callable"),
  (("artifact_values.py", "FileObject"), ("artifact_values.py", "_FileObject"), .derived, "Resolve a read-only input through its private verified file opener"),
  (("references.py", "FileIdentity"), ("references.py", "_FileIdentity"), .derived, "Keep authenticated byte count and SHA-256 at the storage boundary"),
  (("catalog.py", "KnowledgeCatalog"), ("catalog.py", "Catalog"), .derived, "Read knowledge through the same derived database as other indexed observations"),
  (("ontology.py", "Catalog"), ("ontology.py", "Records"), .derived, "Open the registry transaction on Records and keep its cache scoped to that connection"),
  (("_packed_diagnostics.py", "Source"), ("_portable_radix.py", "Batch"), .derived, "Supply the denominator and producer directly to the shared projection. Only planned batches can narrow the bound"),
  (("execution/_restore.py", "_IndexedFile"), ("execution/_restore.py", "_PlannedFile"), .derived, "Resolve each ordered pair of file reference and declared path once before destination checks"),
  (("execution/_metric.py", "MetricWorkerResult"), ("worker.py", "WorkerOutcome"), .derived, "Decode the payload type selected by the channel and require exclusive success or failure"),
  (("artifact_loaders.py", "ArtifactValidationResult"), ("worker.py", "WorkerOutcome"), .derived, "Decode the payload type selected by the channel and require exclusive success or failure"),
  (("artifact_loaders.py", "ArtifactLoaderWorkerResult"), ("worker.py", "WorkerOutcome"), .derived, "Decode the payload type selected by the channel and require exclusive success or failure"),
  (("worker.py", "ExecutionPolicy"), ("worker.py", "WorkerRequest"), .derived, "Store only the positive timeout on the trusted local request"),
  (("serialization.py", "_UniqueKeyCSafeLoader"), ("serialization.py", "UniqueKeySafeLoader"), .derived, "Select the safe parser backend before installing one unique-key constructor"),
  (("authoring.py", "_CompiledPlan"), ("authoring.py", "FrozenPlanFiles"), .derived, "Pass the run and serialized files together and reconstruct its canonical path"),
  (("authoring.py", "ReplicateDraft"), ("authoring.py", "ExperimentDraft"), .derived, "Validate sequence and mapping identifiers once and retain the seed by name"),
  (("authoring.py", "FactorLevel"), ("authoring.py", "VariantDraft"), .derived, "Keep the ordered factor and level pair until validating unique keys"),
  (("benchmark.py", "MetricCriterionResult"), ("benchmark.py", "BenchmarkMetricResult"), .derived, "Evaluate the threshold on both authenticated values"),
  (("catalog.py", "CatalogBenchmarkSource"), ("catalog.py", "CatalogBenchmark"), .derived, "Register the pair of terminal reference and verified result directly and project the accepted benchmark"),
  (("experiments.py", "ReplicateSpec"), ("experiments.py", "ExperimentSpec"), .derived, "Keep seed assignments in an ordered sequence of unique ID and seed pairs"),
  (("http.py", "ResolvedExternalExecutable"), ("http.py", "ResolvedHttpImplementation"), .derived, "Zip verified host paths with the original ordered executable specifications"),
  (("http.py", "RuntimeHttpCredential"), ("http.py", "HttpContext"), .derived, "Use the frozen request for header, prefix and allowed origins. Keep the transient value private"),
  (("keys.py", "Train"), ("stages.py", "TrainApplication"), .derived, "Select the fixed model and resume_state names by training role"),
  (("keys.py", "Eval"), ("stages.py", "EvalApplication"), .derived, "Select the fixed model, test and predictions names by evaluation role"),
  (("knowledge.py", "JournalEncoderFile"), ("knowledge.py", "JournalEncoderSpec"), .derived, "Pin the inventory with SnapshotFileRef and validate its member paths"),
  (("stages.py", "StageDependencyRef"), ("stages.py", "StageImplementationRef"), .derived, "Use SnapshotFileRef under nonempty Python source constraints"),
  (("stages.py", "BuildApplication"), ("stages.py", "_BuildOrDiagnosticApplication"), .role_required, "Select build configuration with the required kind"),
  (("stages.py", "DiagnosticApplication"), ("stages.py", "_BuildOrDiagnosticApplication"), .role_required, "Select diagnostic configuration and terminal-only use with the required kind"),
  (("_portable_plan.py", "Argument"), ("_portable_plan.py", "Plan"), .derived, "Zip first-use formula requirements with the ordered keys"),
  (("_portable_planning.py", "Factor"), ("_portable_planning.py", "Program"), .derived, "Reconstruct permitted coefficients and operand order at the original graph node"),
  (("_portable_planning.py", "Candidate"), ("_portable_planning.py", "Program"), .derived, "Record the reachable source nodes on the lowered program"),
  (("_portable_planning.py", "Guard"), ("_portable_sharing.py", "Node"), .derived, "Use an ordered guard instruction with the result as the last child"),
  (("_portable_scheduling.py", "Slot"), ("_portable_scheduling.py", "Schedule"), .derived, "Index the authenticated caller table and preserve padding separately"),
  (("_portable_scalar_inputs.py", "SourceBinding"), ("_portable_scalar_inputs.py", "ExpressionPlan"), .derived, "Assign the raw selection directly to the outer name"),
  (("_portable_scalar_inputs.py", "IndexedBinding"), ("_portable_scalar_inputs.py", "Binding"), .derived, "Index in the selected order before reading the coordinate"),
  (("_portable_scalar_inputs.py", "VectorReduction"), ("_portable_scalar_inputs.py", "Binding"), .derived, "Reduce rows selected from the named authenticated group"),
  (("_portable_scalar_inputs.py", "GeometryBinding"), ("_portable_scalar_inputs.py", "Binding"), .derived, "Compare two complete vector reductions in one eager expression"),
  (("_portable_scalar_inputs.py", "ReducedBinding"), ("_portable_scalar_inputs.py", "Binding"), .derived, "Read a named coordinate of the reduced vector"),
  (("_portable_sharing.py", "KeyedSource"), ("_portable_sharing.py", "Source"), .derived, "Use the authenticated plan key as the origin of the ordered members"),
  (("references.py", "LocalFileRef"), ("references.py", "StoredFile"), .derived, "Pair the pinned local snapshot with the original member path"),
  (("references.py", "HuggingFaceFileRef"), ("references.py", "StoredFile"), .derived, "Pair the pinned Hugging Face snapshot with the original member path"),
  (("references.py", "GcsFileRef"), ("references.py", "StoredFile"), .derived, "Pair the pinned GCS snapshot with the original member path"),
  (("storage.py", "RunPromotionPolicy"), ("execution/_promotion.py", "CopyRequest"), .derived, "Store the ordered nonempty destination sequence in the copy request"),
  (("references.py", "ResolvedGitFileRef"), ("references.py", "ResolvedFileRef"), .derived, "Specialize the verified file to GitFileRef at every Git-only boundary"),
  (("artifact_values.py", "ResolvedBundleMember"), ("artifact_values.py", "ResolvedSingleFileArtifact"), .derived, "A bundle retains a nonempty ordered collection of distinct named files under its root"),
  (("inputs.py", "LocalSource"), ("inputs.py", "ExternalInputRef"), .derived, "Use the validated repository path in the external input and its capture"),
  (("inputs.py", "FutureInputRef"), ("artifact_values.py", "StageArtifactRef"), .derived, "Select the stage and output within the current run plan"),
  (("storage.py", "LocalStorageDestination"), ("storage.py", "StorageSettings"), .derived, "Use the local tag of the destination alternative"),
  (("_offload.py", "_Location"), ("_offload.py", "Operation"), .derived, "Keep observed copies paired with the exact reference until cleanup"),
  (("_storage_registry.py", "_ArtifactVersion"), ("_storage_registry.py", "StorageRegistry"), .derived, "Derive the retention index from snapshot address and typed selection at lookup"),
  (("execution/_reuse.py", "ReuseStageResult"), ("stages.py", "ComputationResult"), .derived,
    "Return the existing resolved result and its authenticated StageResultRef after capture"),
  (("runtime.py", "PythonDistributionSpec"), ("runtime.py", "PythonEnvSpec"), .derived, "Store the sorted unique name and version pairs directly"),
  (("runtime.py", "PythonDistributionConflict"), ("runtime.py", "PythonEnvironmentDiagnosis"), .derived, "Group observed roots by name and filter for unequal versions"),
  (("runtime.py", "CPUComputeSpec"), ("runtime.py", "LocalEnvironment"), .derived, "The cpu alternative of ComputeSpec in both local and GCE requests"),
  (("runtime.py", "CPUBackendContext"), ("runtime.py", "ExecutionContext"), .derived, "The cpu alternative of observed backend"),
  (("runtime.py", "NumPyRuntimeControlsReceipt"), ("runtime.py", "ProcessStartupReceipt"), .derived, "Use the numpy alternative of observed controls and check the CPU independently"),
  (("randomness.py", "PCG64InternalState"), ("randomness.py", "PCG64GeneratorState"), .derived, "State and increment belong to the same generator as the cached word"),
  (("randomness.py", "NumPyRNGState"), ("randomness.py", "MainProcessRNGState"), .derived, "Use the process checkpoint for named generators and the optional global stream"),
  (("evidence.py", "VerifiedInput"), ("evidence.py", "VerifiedArtifact"), .derived, "Read the checked artifact from the input binding after validating the path"),
  (("api.py", "PathRequest"), ("_ontology.py", "Application"), .request_erasure, "Bind validated keyword operands to validate_stage, validate_resolved_stage, validate_run_spec"),
  (("api.py", "ValidateStageRequest"), ("_ontology.py", "Application"), .request_erasure, "Bind validated keyword operands to validate_stage"),
  (("api.py", "ValidateStageSuccess"), ("api.py", "StageValidation"), .role_required, "StageValidation[Literal['validate_stage']]"),
  (("api.py", "ValidateResolvedStageRequest"), ("_ontology.py", "Application"), .request_erasure, "Bind validated keyword operands to validate_resolved_stage"),
  (("api.py", "ValidateResolvedStageSuccess"), ("api.py", "StageValidation"), .role_required, "StageValidation[Literal['validate_resolved_stage']]"),
  (("api.py", "ValidateRunSpecRequest"), ("_ontology.py", "Application"), .request_erasure, "Bind validated keyword operands to validate_run_spec"),
  (("api.py", "_OptionalSourceTrust"), ("_ontology.py", "Application"), .request_erasure, "Bind validated keyword operands to preflight, freeze_stage_plan, run, retry, execute_stage, execute_benchmark, run_many"),
  (("api.py", "PreflightRequest"), ("_ontology.py", "Application"), .request_erasure, "Bind validated keyword operands to preflight"),
  (("api.py", "PreflightSuccess"), ("api.py", "Response"), .response_erasure, "Response[Literal['preflight'], PreflightReport]"),
  (("api.py", "FreezeStagePlanRequest"), ("_ontology.py", "Application"), .request_erasure, "Bind validated keyword operands to freeze_stage_plan"),
  (("api.py", "ExecuteStageRequest"), ("_ontology.py", "Application"), .request_erasure, "Bind validated keyword operands to execute_stage"),
  (("api.py", "RunRequest"), ("_ontology.py", "Application"), .request_erasure, "Bind validated keyword operands to run"),
  (("api.py", "_RunCompletion"), ("api.py", "RunCompletion"), .attempt_path_derived, "Compute the attempt path from resolved_run and attempt_id"),
  (("api.py", "RunSuccess"), ("api.py", "RunCompletion"), .role_required, "RunCompletion[Literal['run']]"),
  (("api.py", "ExecuteStageSuccess"), ("api.py", "RunCompletion"), .role_required, "RunCompletion[Literal['execute_stage']]"),
  (("api.py", "RetryRequest"), ("_ontology.py", "Application"), .request_erasure, "Bind validated keyword operands to retry"),
  (("api.py", "RetrySuccess"), ("api.py", "RunCompletion"), .role_required, "RunCompletion[Literal['retry']]"),
  (("api.py", "ExecuteBenchmarkRequest"), ("_ontology.py", "Application"), .request_erasure, "Bind validated keyword operands to execute_benchmark"),
  (("api.py", "ExportRunRequest"), ("_ontology.py", "Application"), .request_erasure, "Bind validated keyword operands to export_run"),
  (("api.py", "ExportRunSuccess"), ("api.py", "Response"), .response_erasure, "Response[Literal['export_run'], RunExportResult]"),
  (("api.py", "PlanDiffRequest"), ("_ontology.py", "Application"), .request_erasure, "Bind validated keyword operands to plan_diff"),
  (("api.py", "PlanDiffSuccess"), ("api.py", "Response"), .response_erasure, "Response[Literal['plan_diff'], Comparison]"),
  (("api.py", "StatusRequest"), ("_ontology.py", "Application"), .request_erasure, "Bind validated keyword operands to status"),
  (("api.py", "StatusSuccess"), ("api.py", "Response"), .response_erasure, "Response[Literal['status'], AttemptJournalStatus]"),
  (("api.py", "PublicationRequest"), ("_ontology.py", "Application"), .request_erasure, "Bind validated keyword operands to publication_status, retry_publication"),
  (("api.py", "PublicationStatusSuccess"), ("api.py", "Response"), .response_erasure, "Response[Literal['publication_status'], PublicationStatus]"),
  (("api.py", "RetryPublicationSuccess"), ("api.py", "Response"), .response_erasure, "Response[Literal['retry_publication'], PublicationStatus]"),
  (("api.py", "VerificationRequest"), ("_ontology.py", "Application"), .request_erasure, "Bind validated keyword operands to verify_run, lineage, verify_benchmark, verify_pointer"),
  (("api.py", "VerifyRunRequest"), ("_ontology.py", "Application"), .request_erasure, "Bind validated keyword operands to verify_run"),
  (("api.py", "LineageRequest"), ("_ontology.py", "Application"), .request_erasure, "Bind validated keyword operands to lineage"),
  (("api.py", "LineageSuccess"), ("api.py", "Response"), .response_erasure, "Response[Literal['lineage'], RunLineage]"),
  (("api.py", "CompareRunsRequest"), ("_ontology.py", "Application"), .request_erasure, "Bind validated keyword operands to compare_runs"),
  (("api.py", "CompareRunsSuccess"), ("api.py", "Response"), .response_erasure, "Response[Literal['compare_runs'], Comparison]"),
  (("api.py", "VerifyBenchmarkRequest"), ("_ontology.py", "Application"), .request_erasure, "Bind validated keyword operands to verify_benchmark"),
  (("api.py", "VerifyPointerRequest"), ("_ontology.py", "Application"), .request_erasure, "Bind validated keyword operands to verify_pointer"),
  (("api.py", "VerifyPointerSuccess"), ("api.py", "Response"), .response_erasure, "Response[Literal['verify_pointer'], int]"),
  (("api.py", "SchemaRequest"), ("_ontology.py", "Application"), .request_erasure, "Bind validated keyword operands to get_schema"),
  (("api.py", "EnvDoctorRequest"), ("_ontology.py", "Application"), .request_erasure, "Bind validated keyword operands to env_doctor"),
  (("api.py", "EnvDoctorSuccess"), ("api.py", "Response"), .response_erasure, "Response[Literal['env_doctor'], PythonEnvironmentDiagnosis]"),
  (("api.py", "CapabilitiesRequest"), ("_ontology.py", "Application"), .request_erasure, "Bind validated keyword operands to get_capabilities"),
  (("api.py", "InitWorkspaceRequest"), ("_ontology.py", "Application"), .request_erasure, "Bind validated keyword operands to init_workspace"),
  (("api.py", "RestoreRequest"), ("_ontology.py", "Application"), .request_erasure, "Bind validated keyword operands to restore"),
  (("api.py", "RestoreSuccess"), ("api.py", "Response"), .response_erasure, "Response[Literal['restore'], RestoreResult]"),
  (("api.py", "ArtifactPolicyRequest"), ("_ontology.py", "Application"), .request_erasure, "Bind validated keyword operands to artifact_policy"),
  (("api.py", "ArtifactStatusRequest"), ("_ontology.py", "Application"), .request_erasure, "Bind validated keyword operands to artifact_status"),
  (("api.py", "ArtifactStatusSuccess"), ("api.py", "Response"), .response_erasure, "Response[Literal['artifact_status'], ArtifactStorageStatus | CatalogPage[ArtifactStorageStatus]]"),
  (("api.py", "RunManyRequest"), ("_ontology.py", "Application"), .request_erasure, "Bind validated keyword operands to run_many"),
  (("api.py", "RunManySuccess"), ("api.py", "Response"), .response_erasure, "Response[Literal['run_many'], ExperimentExecutionResult]"),
  (("api.py", "CatalogRefreshRequest"), ("_ontology.py", "Application"), .request_erasure, "Bind validated keyword operands to catalog_rebuild"),
  (("api.py", "CatalogRefreshSuccess"), ("api.py", "Response"), .response_erasure, "Response[Literal['catalog_rebuild'], CatalogRefreshResult]"),
  (("api.py", "CatalogSyncRequest"), ("_ontology.py", "Application"), .request_erasure, "Bind validated keyword operands to catalog_pull"),
  (("api.py", "CatalogSyncSuccess"), ("api.py", "Response"), .response_erasure, "Response[Literal['catalog_pull'], CatalogRefreshResult]"),
  (("api.py", "SearchRunsRequest"), ("_ontology.py", "Application"), .request_erasure, "Bind validated keyword operands to search_runs"),
  (("api.py", "SearchRunsSuccess"), ("api.py", "Response"), .response_erasure, "Response[Literal['search_runs'], CatalogPage[CatalogRun]]"),
  (("api.py", "SearchArtifactsRequest"), ("_ontology.py", "Application"), .request_erasure, "Bind validated keyword operands to search_artifacts"),
  (("api.py", "SearchArtifactsSuccess"), ("api.py", "Response"), .response_erasure, "Response[Literal['search_artifacts'], CatalogPage[CatalogArtifact]]"),
  (("api.py", "SearchMeasurementsRequest"), ("_ontology.py", "Application"), .request_erasure, "Bind validated keyword operands to search_measurements"),
  (("api.py", "SearchMeasurementsSuccess"), ("api.py", "Response"), .response_erasure, "Response[Literal['search_measurements'], CatalogPage[CatalogMeasurement]]"),
  (("api.py", "SearchBenchmarksRequest"), ("_ontology.py", "Application"), .request_erasure, "Bind validated keyword operands to search_benchmarks"),
  (("api.py", "SearchBenchmarksSuccess"), ("api.py", "Response"), .response_erasure, "Response[Literal['search_benchmarks'], CatalogPage[CatalogBenchmark]]"),
  (("api.py", "KnowledgeRefreshRequest"), ("_ontology.py", "Application"), .request_erasure, "Bind validated keyword operands to knowledge_refresh"),
  (("api.py", "PublishRunJournalRequest"), ("_ontology.py", "Application"), .request_erasure, "Bind validated keyword operands to publish_run_journal"),
  (("api.py", "PublishRunJournalSuccess"), ("api.py", "Response"), .response_erasure, "Response[Literal['publish_run_journal'], JournalPublicationResult]"),
  (("api.py", "KnowledgeRefreshSuccess"), ("api.py", "Response"), .response_erasure, "Response[Literal['knowledge_refresh'], CatalogRefreshResult]"),
  (("api.py", "KnowledgeSearchRequest"), ("_ontology.py", "Application"), .request_erasure, "Bind validated keyword operands to search_knowledge"),
  (("api.py", "KnowledgeSearchSuccess"), ("api.py", "Response"), .response_erasure, "Response[Literal['search_knowledge'], CatalogPage[CatalogKnowledgeRecord] | CatalogPage[SimilarityMatch]]"),
  (("api.py", "PublishKnowledgeRequest"), ("_ontology.py", "Application"), .request_erasure, "Bind validated keyword operands to publish_knowledge"),
  (("api.py", "PublishKnowledgeSuccess"), ("api.py", "Response"), .response_erasure, "Response[Literal['publish_knowledge'], KnowledgePublicationResult]"),
  (("_portable_results.py", "DiagnosticResult"), ("_ontology.py", "_Result"), .diagnostic_erasure, "A producer and ordered group references recover the authorized selections"),
  (("_portable_results.py", "Report"), ("_ontology.py", "Application"), .report_erasure, "Bind title, kind, field and ordered diagnostic references once. Project fields on demand"),
  (("_portable_results.py", "Finding"), ("_ontology.py", "ArtifactRef"), .registered_context, "An ordered summary reference resolves the issued plan and exact statistics"),
  (("_portable_results.py", "Cell"), ("_ontology.py", "ArtifactRef"), .group_address_derived, "Select the field at the original diagnostic and group positions"),
  (("_portable_gram.py", "Decision"), ("_portable_planning.py", "Decision"), .shared_input, "Ordered alternatives with block layouts"),
  (("_portable_radix.py", "Decision"), ("_portable_planning.py", "Decision"), .shared_input, "Ordered alternatives with radix layouts"),
  (("inspection.py", "PlanChange"), ("inspection.py", "Change"), .derived, "One changed leaf in a plan or a verified run"),
  (("inspection.py", "PlanDiff"), ("inspection.py", "Comparison"), .derived, "Read identical from emptiness of the ordered changes"),
  (("runtime.py", "GCEEnvSpec"), ("runtime.py", "GCEEnvironment"), .role_required, "GCEEnvironment[GitFileRef]"),
  (("runtime.py", "ResolvedGCEEnv"), ("runtime.py", "GCEEnvironment"), .role_required, "GCEEnvironment[ResolvedFileRef[GitFileRef]]"),
  (("runtime.py", "LocalEnvSpec"), ("runtime.py", "LocalEnvironment"), .role_required, "LocalEnvironment[GitFileRef]"),
  (("runtime.py", "ResolvedLocalEnv"), ("runtime.py", "LocalEnvironment"), .role_required, "LocalEnvironment[ResolvedFileRef[GitFileRef]]"),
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
  (("_portable_summary.py", "Diagnostic"), ("_ontology.py", "Definition"), .question_erasure, "Exact aggregate behavior with metadata and selected fields bound by the application"),
  (("_portable_summary.py", "Observation"), ("_ontology.py", "Application"), .observation_erasure, "The group and ordered subject bindings retain the original value and local exclusion"),
  (("_portable_summary.py", "Statistics"), ("_ontology.py", "_Result"), .statistics_erasure, "Four selectable metric fields with exact evidence and two nullable ratios"),
  (("_portable_summary.py", "Member"), ("_ontology.py", "Application"), .classification_erasure, "Derive the decision from exclusion and the exact selected operand"),
  (("_portable_summary.py", "SummaryPlan"), ("_ontology.py", "Application"), .summary_plan_erasure, "Bind metadata, partition key and ordered occurrences to the metric definition"),
  (("catalog.py", "RunPage"), ("catalog.py", "CatalogPage"), .derived, "CatalogRun"),
  (("catalog.py", "ArtifactPage"), ("catalog.py", "CatalogPage"), .derived, "CatalogArtifact"),
  (("catalog.py", "MeasurementPage"), ("catalog.py", "CatalogPage"), .derived, "CatalogMeasurement"),
  (("catalog.py", "BenchmarkPage"), ("catalog.py", "CatalogPage"), .derived, "CatalogBenchmark"),
  (("inspection.py", "RunChange"), ("inspection.py", "Change"), .derived, "Same path, kind and compared values"),
  (("inspection.py", "RunComparison"), ("inspection.py", "Comparison"), .derived, "Same two run identifiers and ordered changes"),
  (("knowledge.py", "KnowledgePage"), ("catalog.py", "CatalogPage"), .derived, "CatalogKnowledgeRecord"),
  (("knowledge.py", "SimilarityPage"), ("catalog.py", "CatalogPage"), .derived, "SimilarityMatch"),
  (("metrics.py", "MeasurementAddress"), ("_ontology.py", "ArtifactRef"), .citation_minimal, "Registered producer and original selector"),
  (("metrics.py", "Measurement"), ("_ontology.py", "_Result"), .registered_context, "_Result[Recording, ordered finite binary64 fields] and the original stage occurrence when issued"),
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

/-- Independently enumerate compiler and API additions since the baseline. The original 624
declarations and their mandatory reductions remain fixed. -/
def compiler : List Qualified := [
  ("_verification/metrics.py", "_BenchmarkMeasurement"),
  ("_verification/attempt.py", "_StageSnapshot"),
  ("authoring.py", "_Resolved"),
  ("authoring.py", "Draft"),
  ("authoring.py", "Factor"),
  ("authoring.py", "_ParamSchema"),
  ("authoring.py", "Param"),
  ("authoring.py", "FactorConfig"),
  ("_cli_render.py", "CliFormatter"),
  ("publication.py", "MetricCitation"),
  ("publication.py", "ResultCitation"),
  ("runs.py", "ExternalRun"),
  ("catalog.py", "CatalogScanResult"),
  ("catalog.py", "CatalogResult"),
  ("api.py", "_Operation"),
  ("_array_formula.py", "_Formula"),
  ("_batch_publication.py", "Publication"),
  ("_metric_access.py", "MetricAccess"),
  ("_metric_access.py", "VerificationAccess"),
  ("_metric_call.py", "WorkerTrace"),
  ("_metric_call.py", "_Preview"),
  ("_metric_call.py", "_Rows"),
  ("_metric_numpy.py", "CheckerUnavailable"),
  ("_modules.py", "_SourceLoader"),
  ("_modules.py", "_WorkspaceImports"),
  ("artifact_values.py", "ReadInputs"),
  ("artifact_values.py", "Readable"),
  ("artifact_values.py", "_Reader"),
  ("metrics.py", "_StageRecording"),
  ("stages.py", "_StageMetrics"),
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
  ("_portable_trace.py", "Selection"),
  ("_metric_call.py", "SpecificationObservation"),
  ("_metric_numpy.py", "_RationalCall"),
  ("_metric_numpy.py", "_RationalReply"),
  ("_metric_signature.py", "SpecificationBinding"),
  ("_rate_compiler.py", "RatePlan"),
  ("_rational_spec.py", "RationalPlan"),
  ("publication.py", "_Claim"),
  ("publication.py", "Paper"),
  ("specifications.py", "BooleanRates"),
  ("specifications.py", "_Contract"),
  ("specifications.py", "RationalSpec"),
  ("_methods.py", "Computation"),
  ("_result.py", "Clustering"),
  ("_result.py", "Bounded"),
  ("_result.py", "Selected"),
  ("_metric_numpy.py", "_RegisteredCall"),
  ("_metric_numpy.py", "_RegisteredReply"),
  ("_registered.py", "RegisteredPlan")
]

theorem compiler_distinct : compiler.Nodup := by decide +kernel

/-- The original generic result moves to a private carrier. Its old spelling is
now a distinct public specialization, so it is not a retired source name. -/
def reductions : List Reduction := changes ++ [
  (("_ontology.py", "Result"), ("_ontology.py", "_Result"), .derived,
    "Keep the generic producer and fields carrier private")
]

def destination (x : Qualified) : Qualified :=
  match reductions.find? (fun r => r.1 == x) with
  | some r => r.2.1
  | none => x

set_option maxHeartbeats 10000000 in
theorem deterministic : (reductions.map Prod.fst).Nodup := by decide +kernel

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
  if source == ("knowledge.py", "JournalEncoderFile") || source == ("stages.py", "StageDependencyRef") then
    [destination source, ("references.py", "SnapshotFileRef")]
  else if source == ("catalog.py", "CatalogBenchmarkSource") then
    [destination source, ("evidence.py", "VerifiedBenchmarkResult"), ("references.py", "Document")]
  else if source == ("_portable_scalar_inputs.py", "IndexedBinding") then
    [destination source, ("_portable_tree.py", "Select"), ("_portable_tree.py", "Index"), ("_portable_tree.py", "Coordinate")]
  else if source == ("_portable_scalar_inputs.py", "VectorReduction") then
    [destination source, ("_portable_tree.py", "Select"), ("_portable_tree.py", "Reduce")]
  else if source == ("_portable_scalar_inputs.py", "GeometryBinding") then
    [destination source, ("_portable_tree.py", "Select"), ("_portable_tree.py", "Reduce"), ("_portable_tree.py", "Binary")]
  else if source == ("_portable_scalar_inputs.py", "ReducedBinding") then
    [destination source, ("_portable_tree.py", "Select"), ("_portable_tree.py", "Reduce"), ("_portable_tree.py", "Coordinate")]
  else if source == ("inputs.py", "LocalSource") then
    [destination source, ("inputs.py", "ResolvedExternalInputRef")]
  else if source == ("execution/_reuse.py", "ReuseStageResult") then
    [destination source, ("references.py", "StageResultRef")]
  else if source == ("runtime.py", "CPUComputeSpec") then
    [destination source, ("runtime.py", "GCEEnvironment")]
  else if source == ("evidence.py", "VerifiedRunResult") then
    [destination source, ("evidence.py", "VerifiedProducerRun")]
  else if source == ("benchmark.py", "RunArtifactDraft") then
    [destination source, ("artifact_values.py", "Artifact")]
  else if source == ("execution/results.py", "RunExecutionResult") then
    [destination source, ("execution/results.py", "_RunOutputs")]
  else if source == ("metrics.py", "Measurement") then
    [destination source, ("_ontology.py", "Recording"), ("_ontology.py", "Result"), ("_ontology.py", "VerificationResult")]
  else if source == ("_portable_summary.py", "Diagnostic") then
    [destination source, ("_ontology.py", "Application"), ("_ontology.py", "Data")]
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

/-- Only typed applications have an additional public binding. Requests are
operation signatures and have no public class binding. -/
def specializations : List (Qualified × Term) :=
  changes.filterMap fun (source, _, _, expression) =>
    if (source.1 == "api.py" || source.1 == "runtime.py") && expression.contains '[' then
      let name := if source == ("api.py", "CatalogRefreshSuccess") then
        ("api.py", "CatalogRebuildSuccess")
      else if source == ("api.py", "CatalogSyncSuccess") then
        ("api.py", "CatalogPullSuccess")
      else source
      some (name, .name expression)
    else none

def bindings : List (Qualified × Term) :=
  [(("artifact_loaders.py","ArtifactGuarantee"), .specialize "Literal"
    [.name "'artifact.loadability'", .name "'artifact.semantic.resume_state'"])] ++
  specializations ++
  [(("api.py", "CatalogScanSuccess"), .name "Response[Literal['catalog_scan'], CatalogScanResult]"),
    (("api.py", "SearchResultsSuccess"), .name "Response[Literal['search_results'], CatalogPage[CatalogResult]]"),
    (("api.py", "CatalogTagsSuccess"), .name "Response[Literal['catalog_tags'], Tags]"),
    (("api.py", "CatalogTagSuccess"), .name "Response[Literal['catalog_tag'], Tags]")] ++
  (roles.map fun k =>
    (slot k, .specialize "Document" [.specialize "Literal" [.name (Lean.toJson k).compress]])) ++
  [(("references.py","TerminalFile"), .specialize "Annotated" [
      .either (.name (slot .resolved_run).2) (.name (slot .benchmark_result).2),
      .name "Field(discriminator='kind')"]),
   (("references.py","CloudStageResultSnapshotRef"),
      .either (.name "GcsStageResultSnapshotRef") (.name "HuggingFaceStageResultSnapshotRef")),
   (("references.py","CloudFileRef"), .specialize "StoredFile" [.name "CloudStageResultSnapshotRef"]),
   (("references.py","StorageRef"),
      .either (.name "GitFileRef") (.specialize "StoredFile" [.name "StageResultSnapshotRef"])),
   (("inputs.py","InputRef"), .either
      (.either (.name "ExternalInputRef") (.name "StoredInputRef")) (.name "StageArtifactRef")),
   (("storage.py","StorageDestination"),
      .either (.specialize "Literal" [.name "'local'"]) (.name "ViperCloudDestination")),
   (("_diagnostic.py","Observation"), .specialize "ObservationModel" [.name "Outcome"]),
   (("metrics.py","RecordedMetric"), .specialize "_Result"
     [.name "Recording", .specialize "Annotated" [
        .specialize "tuple" [.specialize "tuple" [.name "str", .name "FiniteBinary64"], .name "..."],
        .name "Field(min_length=1)"]]),
   (("_ontology.py","ReferenceResult"), .specialize "_Result" [.name "ArtifactRef", .name "ReferenceFields"])]

end Ontology.Reduction
