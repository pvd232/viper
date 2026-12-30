import Ontology.Reduction
import Ontology.Derived

/-! Transport records are observed at their declared slots. Check the old
ordered observations against the actual declarations used for Python.
A field inherited from a carrier is distinct from a column computed on read. -/
namespace Ontology.Passive

open Mapping

abbrev Layout := Qualified × List String

/-- The 259-source audit starts after the first round of reductions.
SearchResult was introduced during that round. -/
def owner (key : Qualified) : Qualified :=
  if key == ("api.py", "SearchResult") then ("api.py", "Response")
  else if key == ("api.py", "Search") then ("_ontology.py", "Application")
  else Reduction.destination key

/-- A single-payload response is distinguished by its operation. Only a
fixed, named operation can supply the interpretation of its payload. -/
def direct (source : Layout) : List String :=
  match source.1 with
  | ("verification.py", "_StageContext") => ["run_id", "attempt_id", "stage"]
  | ("catalog.py", "ArtifactQuery") => ["stage_ids", "artifact_names", "data_roles", "sha256", "path", "kind", "source_commit"]
  | ("catalog.py", "CatalogBenchmarkSource") => ["result", "run", "benchmark_id", "status", "metrics"]
  | ("experiments.py", "ReplicateSpec") => ["schema_version", "experiment_id", "factors", "variant_ids", "replicates", "metrics"]
  | ("http.py", "HttpResult") => ["body", "response"]
  | ("_diagnostic.py", "DiagnosticReceipt") => ["authorization", "record_sha256", "bitwise_anchor"]
  | ("http.py", "ResolvedExternalExecutable") => ["spec", "executable_paths"]
  | ("http.py", "RuntimeHttpCredential") => ["request", "credential", "workspace", "destination", "policy", "config", "executables"]
  | ("metrics.py", "MetricDefinition") => ["metric_id", "mode", "joint", "specification", "requires", "same_result"]
  | ("keys.py", "Train") => ["kind", "metric_ids", "objective", "config"]
  | ("keys.py", "Eval") => ["kind", "eval_id", "metric_ids", "objective", "split_inputs", "config"]
  | ("knowledge.py", "JournalEncoderFile") => ["model_id", "revision", "pooling", "normalization", "prompt", "truncation", "max_tokens", "dimensions", "device", "dtype", "attention", "threads", "transformers_version", "torch_version", "python_version", "platform", "tokenizers_version", "safetensors_version", "files"]
  | ("stages.py", "StageDependencyRef") => ["dependencies"]
  | ("stages.py", "BuildApplication") => ["kind", "config"]
  | ("stages.py", "DiagnosticApplication") => ["kind", "config"]
  | ("execution/_attempt.py", "_AttemptAllocation") => ["plan", "stages", "previous_reference", "verified_previous", "previous_attempts", "established_downloads", "attempt_id", "workspace", "journal"]
  | ("journals.py", "JournalPassage") => ["text", "byte_start", "section", "fields"]
  | ("_portable_plan.py", "Argument") => ["version", "rounding", "source", "inventory", "checker", "fields", "keys"]
  | ("_portable_planning.py", "Factor") => ["nodes", "roots", "factors"]
  | ("_portable_planning.py", "Candidate") => ["nodes", "roots", "factors"]
  | ("_portable_planning.py", "Guard") => ["op", "children"]
  | ("_portable_scheduling.py", "Slot") => ["graph", "tiles", "factors", "prices"]
  | ("_portable_plan.py", "Plan") => ["version", "rounding", "source", "inventory", "checker", "fields", "keys"]
  | ("_portable_planning.py", "Program") => ["nodes", "roots", "factors"]
  | ("_ontology.py", "Recording") => ["run_id", "attempt_id", "stage_id", "measured_at", "epoch", "step", "evidence"]
  | ("_portable_execution.py", "Record") => ["plan", "measurement", "numerical", "verification"]
  | ("_portable_execution.py", "_Execution") => ["result", "exact", "trace", "trace_sha256"]
  | ("_portable_energy.py", "Energy") => ["count", "batch", "digit", "bound", "costs", "run"]
  | ("_portable_energy.py", "PairMean") => ["costs", "run"]
  | ("_portable_radix.py", "Layout") => ["mode", "shift", "bulk", "bits", "digits", "bound", "workspace", "nnz", "visits"]
  | ("_portable_scalar_inputs.py", "SourceBinding") => ["version", "bindings", "source", "checker", "expression"]
  | ("_portable_scalar_inputs.py", "IndexedBinding") => ["sources", "expression"]
  | ("_portable_scalar_inputs.py", "VectorReduction") => ["sources", "expression"]
  | ("_portable_scalar_inputs.py", "GeometryBinding") => ["sources", "expression"]
  | ("_portable_scalar_inputs.py", "ReducedBinding") => ["sources", "expression"]
  | ("_portable_sharing.py", "KeyedSource") => ["origin", "members"]
  | ("_portable_scalar_inputs.py", "Binding") => ["sources", "expression"]
  | ("_portable_sharing.py", "Source") => ["origin", "members"]
  | ("_portable_sharing.py", "Op") => ["tag", "axis", "source", "factor", "positions"]
  | ("_portable_sharing.py", "Use") => ["address", "path", "role", "op"]
  | ("_portable_sharing.py", "Graph") => ["uses", "links", "nodes", "sharing"]
  | ("references.py", "LocalFileRef") => ["snapshot", "path"]
  | ("references.py", "HuggingFaceFileRef") => ["snapshot", "path"]
  | ("references.py", "GcsFileRef") => ["snapshot", "path"]
  | ("storage.py", "RunPromotionPolicy") | ("execution/_promotion.py", "CopyRequest") => ["schema_version", "repository_root", "inventory", "hosts", "destination", "limits", "trusted_source_repositories"]
  | ("references.py", "ResolvedGitFileRef") => ["stored_at"]
  | ("artifact_values.py", "ResolvedBundleMember") => ["kind", "relative_path", "file"]
  | ("inputs.py", "LocalSource") => ["kind", "source", "data_role"]
  | ("inputs.py", "FutureInputRef") => ["stage_id", "artifact_name"]
  | ("storage.py", "LocalStorageDestination") => ["destination", "repository", "offload"]
  | ("_offload.py", "_Location") => ["id", "root", "store", "targets", "status", "refs", "locations", "jobs", "terminals", "published", "cleaned", "attempts", "ready_at", "error"]
  | ("_storage_registry.py", "_ArtifactVersion") => []
  | ("execution/_reuse.py", "ReuseStageResult") =>
    ["kind", "completion", "inputs", "download_source_closure"]
  | ("execution/_stage.py", "StageProcessResult") =>
    ["command", "artifacts", "publication_sources", "execution_context", "python_env", "startup", "invocation", "stdout", "stderr"]
  | ("reuse.py", "StageReuseReceipt") =>
    ["schema_version", "key", "source_run", "source_attempt", "source_stage", "files", "metrics", "completed_at"]
  | ("evidence.py", "VerifiedInput") =>
    ["artifact", "files", "data_role", "references"]
  | ("evidence.py", "VerifiedRunResult") =>
    ["measurements", "measurement_references", "inputs", "reuse", "attempt_stages", "attempt_inputs", "attempt_reuse"]
  | ("randomness.py", "PCG64InternalState") =>
    ["state", "inc", "has_uint32", "uinteger"]
  | ("randomness.py", "PCG64GeneratorState") =>
    ["state", "inc", "has_uint32", "uinteger"]
  | ("randomness.py", "LegacyNumPyRNGState") =>
    ["keys", "position", "has_gaussian", "cached_gaussian"]
  | ("randomness.py", "NumPyRNGState") =>
    ["python", "numpy_generators", "numpy_legacy", "torch_cpu", "torch_cuda", "jax_keys"]
  | ("runtime.py", "PythonDistributionSpec") =>
    ["python_version", "distributions"]
  | ("runtime.py", "PythonDistributionConflict") =>
    ["interpreter", "python_version", "search_paths", "distributions"]
  | ("runtime.py", "CPUComputeSpec") =>
    ["kind", "compute", "lockfile", "python_env"]
  | ("runtime.py", "CUDAComputeSpec") =>
    ["model", "count"]
  | ("runtime.py", "NumPyRuntimeControlsReceipt") =>
    ["env", "observed_controls", "reproducibility", "generators"]
  | ("runtime.py", "CPUBackendContext") =>
    ["host", "cpu", "backend", "numerical_runtime"]
  | ("_portable_results.py", "Finding") | ("_portable_results.py", "Cell") =>
    ["digest", "selector"]
  | ("_offload.py", "PublicationStatus") =>
    ["operation_path", "status", "completed", "total", "cleaned", "error"]
  | ("_offload.py", "PublicationJob") =>
    ["inventory", "source_copy_digest", "status", "attempts", "ready_at", "copies", "error"]
  | ("_portable_gram.py", "Decision") => ["options", "costs", "winner"]
  | ("api.py", _) =>
    match (owner source.1).2 with
    | "Application" => ["definition", "arguments"]
    | "Response" => ["operation", "result"]
    | "RunCompletion" => ["operation", "run_id", "attempt_id", "resolved_run",
                           "journal", "reference", "publication_path"]
    | _ => source.2
  | _ => source.2

def layouts (modules : List Module) : List Layout :=
  modules.flatMap fun m => m.declarations.map fun d =>
    ((m.path, d.name), fields d)

def target (source : Layout) : Layout := (owner source.1, direct source)

def inherited : List Layout := [
  (("preflight.py", "PreflightReport"), ["run_id", "checks"]),
  (("inspection.py", "AttemptJournalStatus"),
    ["path", "entry_count", "state", "event", "recorded_at", "details"]),
  (("inspection.py", "Comparison"), ["left_run_id", "right_run_id", "changes"])
]

def accepts (sources emitted : List Layout) : Bool :=
  sources.length == 259 && decide (sources.map Prod.fst).Nodup &&
    (sources.map target ++ inherited).all (fun x => emitted.contains x)

/-- Every original row maps to a real declaration with exactly the
required ordered columns. The source list also has unique qualified names. -/
theorem coverage (sources emitted : List Layout)
    (ok : accepts sources emitted = true) :
    sources.length = 259 ∧ (sources.map Prod.fst).Nodup ∧
      (∀ s ∈ sources, target s ∈ emitted) ∧ (∀ d ∈ inherited, d ∈ emitted) := by
  simpa [accepts, List.all_eq_true, and_assoc] using ok

/-- The authoritative checks determine readiness. Storing the answer as
an independent input would admit inconsistent states. -/
theorem readiness_minimal {Check : Type} (failed : Check → Bool) :
    Minimal.Minimal (fun checks : List Check =>
      (checks, checks.all fun c => !(failed c))) id :=
  Minimal.derived _

/-- A pinned transition table and state determine all allowed continuations. -/
theorem status_minimal {State : Type} (terminal : State → Bool)
    (next : State → List State) :
    Minimal.Minimal (fun s => (s, terminal s, next s)) id :=
  Minimal.derived _

end Ontology.Passive
