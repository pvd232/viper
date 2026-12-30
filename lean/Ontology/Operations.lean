import Ontology.Mapping
import Ontology.Minimal

/-! A request is a call of a declared operation with named operands.
Field validation precedes invocation. Local dependencies cannot appear in the
transport schema. The Python adapter checks concrete refinements and defaults. -/
namespace Ontology.Operations
open Ontology.Mapping

structure Operand where
  name : String
  annotation : String
  initial : Option String
  deriving Lean.ToJson

structure Endpoint where
  operation : String
  handler : String
  effect : String
  inputs : List Operand
  result : String
  deriving Lean.ToJson


private def validate_stageInputs : List Operand := [
  ⟨"path", "Path", none⟩
]

private def preflightInputs : List Operand := [
  ⟨"trusted_source_repositories", "Annotated[frozenset[str], Field(description='Additional repository URLs approved to supply code.')]", (some "frozenset()")⟩,
  ⟨"run_spec", "Path", none⟩,
  ⟨"root", "Path | None", (some "None")⟩
]

private def freeze_stage_planInputs : List Operand := [
  ⟨"trusted_source_repositories", "Annotated[frozenset[str], Field(description='Additional repository URLs approved to supply code.')]", (some "frozenset()")⟩,
  ⟨"stage_spec", "Path", none⟩,
  ⟨"root", "Path | None", (some "None")⟩,
  ⟨"inputs", "tuple[StageInputSelection, ...]", (some "()")⟩,
  ⟨"output", "OutputName | None", (some "None")⟩
]

private def execute_stageInputs : List Operand := [
  ⟨"trusted_source_repositories", "Annotated[frozenset[str], Field(description='Additional repository URLs approved to supply code.')]", (some "frozenset()")⟩,
  ⟨"path", "Path", none⟩,
  ⟨"root", "Path | None", (some "None")⟩,
  ⟨"timeout_seconds", "Annotated[float | None, Field(gt=0)]", (some "None")⟩
]

private def run_manyInputs : List Operand := [
  ⟨"trusted_source_repositories", "Annotated[frozenset[str], Field(description='Additional repository URLs approved to supply code.')]", (some "frozenset()")⟩,
  ⟨"run_specs", "Annotated[tuple[Path, ...], Field(min_length=1)]", none⟩,
  ⟨"root", "Path | None", (some "None")⟩,
  ⟨"max_concurrency", "Annotated[int, Field(ge=1)]", (some "1")⟩,
  ⟨"timeout_seconds", "Annotated[float | None, Field(gt=0)]", (some "None")⟩,
  ⟨"stop_on_failure", "bool", (some "False")⟩
]

private def export_runInputs : List Operand := [
  ⟨"resolved_run", "Path", none⟩,
  ⟨"output", "Path", none⟩,
  ⟨"root", "Path | None", (some "None")⟩,
  ⟨"trusted_source_repositories", "Annotated[frozenset[str], Field(min_length=1)]", none⟩
]

private def paperInputs : List Operand := [
  ⟨"bindings", "Path", (some "Path('paper/bindings.py')")⟩,
  ⟨"root", "Path | None", (some "None")⟩
]

private def restore_artifactsInputs : List Operand := [
  ⟨"run_reference", "RestoreRequestReference", none⟩,
  ⟨"repository_root", "Path | None", (some "None")⟩,
  ⟨"artifacts", "tuple[StageArtifactRef, ...]", (some "()")⟩,
  ⟨"output", "Path | None", (some "None")⟩
]

private def artifact_policyInputs : List Operand := [
  ⟨"path", "Path | None", (some "None")⟩,
  ⟨"run_id", "RunId | None", (some "None")⟩,
  ⟨"preference", "RetentionPreference", none⟩,
  ⟨"artifact", "StageArtifactRef | ArtifactName | None", (some "None")⟩,
  ⟨"root", "Path | None", (some "None")⟩
]

private def artifact_statusInputs : List Operand := [
  ⟨"run_id", "Annotated[RunId | None, Field(description='Exact producer run for a unique artifact selection.')]", (some "None")⟩,
  ⟨"artifact", "Annotated[StageArtifactRef | ArtifactName | None, Field(description='Output within run_id; a bare name must identify one stage.')]", (some "None")⟩,
  ⟨"query", "Annotated[ArtifactQuery | None, Field(description='Catalog filters and paging for matching artifacts.')]", (some "None")⟩,
  ⟨"root", "Annotated[Path | None, Field(description='Inspection workspace, inferred from the current directory.')]", (some "None")⟩
]

private def plan_diffInputs : List Operand := [
  ⟨"left_run_spec", "Path", none⟩,
  ⟨"right_run_spec", "Path", none⟩,
  ⟨"left_root", "Path | None", (some "None")⟩,
  ⟨"right_root", "Path | None", (some "None")⟩
]

private def lineageInputs : List Operand := [
  ⟨"path", "Path", none⟩,
  ⟨"root", "Path | None", (some "None")⟩,
  ⟨"trusted_source_repositories", "Annotated[frozenset[str], Field(min_length=1)]", none⟩
]

private def statusInputs : List Operand := [
  ⟨"path", "Annotated[Path | None, Field(description='Path to the attempt journal.')]", (some "None")⟩,
  ⟨"run_id", "Annotated[RunId | None, Field(description='Run whose latest attempt journal is requested.')]", (some "None")⟩,
  ⟨"root", "Path | None", (some "None")⟩
]

private def publication_statusInputs : List Operand := [
  ⟨"root", "Path | None", (some "None")⟩,
  ⟨"operation_path", "Annotated[Path, Field(description='Publication operation path returned by execution.')]", none⟩
]

private def compare_runsInputs : List Operand := [
  ⟨"left_path", "Path", none⟩,
  ⟨"right_path", "Path", none⟩,
  ⟨"left_root", "Path | None", (some "None")⟩,
  ⟨"right_root", "Path | None", (some "None")⟩,
  ⟨"trusted_source_repositories", "Annotated[frozenset[str], Field(min_length=1)]", none⟩
]

private def get_schemaInputs : List Operand := [
  ⟨"name", "Annotated[str, Field(min_length=1)]", none⟩
]

private def init_workspaceInputs : List Operand := [
  ⟨"path", "Path", (some "Path('.')")⟩,
  ⟨"package", "Annotated[str | None, Field(pattern='^[a-z][a-z0-9_]*$', description='Import package; defaults to the normalized directory name.')]", (some "None")⟩
]

private def catalog_rebuildInputs : List Operand := [
  ⟨"root", "Path | None", (some "None")⟩,
  ⟨"run_paths", "tuple[Path, ...]", none⟩,
  ⟨"benchmark_paths", "Annotated[tuple[Path, ...], Field(description='Benchmark result files to index with their candidate runs.')]", (some "()")⟩,
  ⟨"trusted_source_repositories", "Annotated[frozenset[str], Field(min_length=1)]", none⟩
]

private def catalog_pullInputs : List Operand := [
  ⟨"root", "Path | None", (some "None")⟩,
  ⟨"trusted_source_repositories", "frozenset[str]", (some "frozenset()")⟩
]

private def catalog_tagInputs : List Operand := [
  ⟨"root", "Path | None", (some "None")⟩,
  ⟨"action", "TagAction", none⟩,
  ⟨"name", "Tag", none⟩,
  ⟨"run_ids", "tuple[RunId, ...]", (some "()")⟩,
  ⟨"new_name", "Tag | None", (some "None")⟩,
  ⟨"query", "RunQuery | None", (some "None")⟩
]

private def search_runsInputs : List Operand := [
  ⟨"root", "Path | None", (some "None")⟩,
  ⟨"query", "RunQuery | None", (some "None")⟩
]

private def search_artifactsInputs : List Operand := [
  ⟨"root", "Path | None", (some "None")⟩,
  ⟨"query", "ArtifactQuery | None", (some "None")⟩
]

private def search_measurementsInputs : List Operand := [
  ⟨"root", "Path | None", (some "None")⟩,
  ⟨"query", "MeasurementQuery | None", (some "None")⟩
]

private def search_benchmarksInputs : List Operand := [
  ⟨"root", "Path | None", (some "None")⟩,
  ⟨"query", "BenchmarkQuery | None", (some "None")⟩
]

private def knowledge_refreshInputs : List Operand := [
  ⟨"root", "Path | None", (some "None")⟩,
  ⟨"heads", "tuple[ResolvedFileRef, ...]", (some "()")⟩
]

private def publish_run_journalInputs : List Operand := [
  ⟨"root", "Path | None", (some "None")⟩,
  ⟨"resolved_run", "Annotated[Path, Field(description='Saved terminal result, absolute or relative to the workspace.')]", none⟩,
  ⟨"trusted_source_repositories", "Annotated[frozenset[str], Field(min_length=1, description='Trusted repositories whose saved artifact loaders may run.')]", none⟩
]

private def search_knowledgeInputs : List Operand := [
  ⟨"root", "Path | None", (some "None")⟩,
  ⟨"query", "KnowledgeQuery", none⟩
]

private def publish_knowledgeInputs : List Operand := [
  ⟨"root", "Path | None", (some "None")⟩,
  ⟨"record", "KnowledgeRecordEnvelope", none⟩
]

private def finalize_runInputs : List Operand := [
  ⟨"attempts", "Annotated[tuple[AttemptFile, ...], Field(min_length=1, description='Complete ordered immutable attempt history.')]", none⟩,
  ⟨"root", "Path | None", (some "None")⟩,
  ⟨"trusted_source_repositories", "Annotated[frozenset[str], Field(description='Additional repository URLs approved to supply code.')]", (some "frozenset()")⟩
]

private def workspace_statusInputs : List Operand := [
  ⟨"root", "Path | None", (some "None")⟩
]

private def saveInputs : List Operand := [
  ⟨"root", "Path | None", (some "None")⟩,
  ⟨"plan", "Annotated[bool, Field(description='Preview without uploading.')]", (some "False")⟩,
  ⟨"handoff", "Annotated[bool, Field(description='Close registration and queue verified GCS data for HF.')]", (some "False")⟩,
  ⟨"timeout_seconds", "Annotated[float | None, Field(gt=0, description='Maximum publication wait in seconds.')]", (some "None")⟩,
  ⟨"expected_target", "Annotated[PublicationTarget | None, Field(description='Require the configured save target to match this target.')]", (some "None")⟩
]

private def export_pointerInputs : List Operand := [
  ⟨"run", "RunKey", none⟩,
  ⟨"name", "ArtifactName | None", (some "None")⟩,
  ⟨"stage", "StageId | None", (some "None")⟩,
  ⟨"root", "Path | None", (some "None")⟩,
  ⟨"trusted_source_repositories", "frozenset[str]", (some "frozenset()")⟩
]

private def build_paperInputs : List Operand := [
  ⟨"bindings", "Path", (some "Path('paper/bindings.py')")⟩,
  ⟨"root", "Path | None", (some "None")⟩,
  ⟨"logo", "bool", (some "False")⟩
]

def endpoints : List Endpoint := [
  ⟨"validate_stage", "validate_stage", "excluded", validate_stageInputs, "ValidateStageSuccess"⟩,
  ⟨"validate_resolved_stage", "validate_resolved_stage", "excluded", validate_stageInputs, "ValidateResolvedStageSuccess"⟩,
  ⟨"validate_run_spec", "validate_run_spec", "excluded", validate_stageInputs, "ValidateRunSpecSuccess"⟩,
  ⟨"preflight", "preflight", "execute", preflightInputs, "PreflightSuccess"⟩,
  ⟨"freeze_stage_plan", "freeze_stage_plan", "execute", freeze_stage_planInputs, "FreezeStagePlanSuccess"⟩,
  ⟨"execute_stage", "execute_stage", "execute", execute_stageInputs, "ExecuteStageSuccess"⟩,
  ⟨"run", "run_request", "execute", execute_stageInputs, "RunSuccess"⟩,
  ⟨"run_many", "run_many", "execute", run_manyInputs, "RunManySuccess"⟩,
  ⟨"retry", "retry_request", "execute", execute_stageInputs, "RetrySuccess"⟩,
  ⟨"finalize_run", "finalize_run", "execute", finalize_runInputs, "FinalizeRunSuccess"⟩,
  ⟨"execute_benchmark", "execute_benchmark", "execute", execute_stageInputs, "ExecuteBenchmarkSuccess"⟩,
  ⟨"export_run", "export_run", "excluded", export_runInputs, "ExportRunSuccess"⟩,
  ⟨"build_paper", "build_paper", "excluded", build_paperInputs, "BuildPaperSuccess"⟩,
  ⟨"verify_paper", "verify_paper", "excluded", paperInputs, "VerifyPaperSuccess"⟩,
  ⟨"env_doctor", "env_doctor", "excluded", [], "EnvDoctorSuccess"⟩,
  ⟨"restore", "restore_artifacts", "execute", restore_artifactsInputs, "RestoreSuccess"⟩,
  ⟨"artifact_policy", "artifact_policy", "execute", artifact_policyInputs, "ArtifactPolicySuccess"⟩,
  ⟨"artifact_status", "artifact_status", "observe", artifact_statusInputs, "ArtifactStatusSuccess"⟩,
  ⟨"plan_diff", "plan_diff", "observe", plan_diffInputs, "PlanDiffSuccess"⟩,
  ⟨"lineage", "lineage", "read_effect", lineageInputs, "LineageSuccess"⟩,
  ⟨"status", "status", "observe", statusInputs, "StatusSuccess"⟩,
  ⟨"publication_status", "publication_status", "observe", publication_statusInputs, "PublicationStatusSuccess"⟩,
  ⟨"retry_publication", "retry_publication", "execute", publication_statusInputs, "RetryPublicationSuccess"⟩,
  ⟨"workspace_status", "workspace_status", "observe", workspace_statusInputs, "WorkspaceStatusSuccess"⟩,
  ⟨"save", "save", "execute", saveInputs, "SaveSuccess"⟩,
  ⟨"export_pointer", "export_pointer", "read_effect", export_pointerInputs, "ExportPointerSuccess"⟩,
  ⟨"compare_runs", "compare_runs", "read_effect", compare_runsInputs, "CompareRunsSuccess"⟩,
  ⟨"verify_run", "verify_run", "read_effect", lineageInputs, "VerifyRunSuccess"⟩,
  ⟨"verify_benchmark", "verify_benchmark", "read_effect", lineageInputs, "VerifyBenchmarkSuccess"⟩,
  ⟨"verify_pointer", "verify_pointer", "read_effect", lineageInputs, "VerifyPointerSuccess"⟩,
  ⟨"get_schema", "get_schema", "observe", get_schemaInputs, "SchemaSuccess"⟩,
  ⟨"get_capabilities", "get_capabilities", "observe", [], "CapabilitiesSuccess"⟩,
  ⟨"init_workspace", "init_workspace", "excluded", init_workspaceInputs, "InitWorkspaceSuccess"⟩,
  ⟨"catalog_rebuild", "catalog_rebuild", "execute", catalog_rebuildInputs, "CatalogRebuildSuccess"⟩,
  ⟨"catalog_pull", "catalog_pull", "execute", catalog_pullInputs, "CatalogPullSuccess"⟩,
  ⟨"catalog_scan", "catalog_scan", "execute", catalog_pullInputs, "CatalogScanSuccess"⟩,
  ⟨"catalog_tags", "catalog_tags", "observe", [⟨"root", "Path | None", (some "None")⟩], "CatalogTagsSuccess"⟩,
  ⟨"catalog_tag", "catalog_tag", "execute", catalog_tagInputs, "CatalogTagSuccess"⟩,
  ⟨"search_runs", "search_runs", "observe", search_runsInputs, "SearchRunsSuccess"⟩,
  ⟨"search_results", "search_results", "observe", search_runsInputs, "SearchResultsSuccess"⟩,
  ⟨"search_artifacts", "search_artifacts", "observe", search_artifactsInputs, "SearchArtifactsSuccess"⟩,
  ⟨"search_measurements", "search_measurements", "observe", search_measurementsInputs, "SearchMeasurementsSuccess"⟩,
  ⟨"search_benchmarks", "search_benchmarks", "observe", search_benchmarksInputs, "SearchBenchmarksSuccess"⟩,
  ⟨"knowledge_refresh", "knowledge_refresh", "execute", knowledge_refreshInputs, "KnowledgeRefreshSuccess"⟩,
  ⟨"publish_run_journal", "publish_run_journal", "execute", publish_run_journalInputs, "PublishRunJournalSuccess"⟩,
  ⟨"search_knowledge", "search_knowledge", "observe", search_knowledgeInputs, "KnowledgeSearchSuccess"⟩,
  ⟨"publish_knowledge", "publish_knowledge", "execute", publish_knowledgeInputs, "PublishKnowledgeSuccess"⟩
]

/-- Interpret validation failures as well as successful calls. Forgetting
the wrapper name preserves both, for every interpreter on this signature. -/
theorem request_erasure {Tag Operation Args Error Value : Type}
    (validate : Operation → Args → Except Error Value) :
    Minimal.Sufficient (fun x : Tag × Operation × Args => validate x.2.1 x.2.2)
      Prod.snd := by
  intro x y h
  exact congrArg (fun p : Operation × Args => validate p.1 p.2) h

/-- Atomic payloads preserve both the operation and every domain answer. -/
theorem response_erasure {Op Payload Warning : Type} (x y : Op × Payload × List Warning) :
    (x.1, x.2.2, x.2.1) = (y.1, y.2.2, y.2.1) ↔ x = y := by
  cases x with | mk o p =>
    cases p
    cases y with | mk o' q =>
      cases q
      simp [and_comm]

/-- A retained projection has an observable slot. Two different values at
that slot are indistinguishable on the entire remaining product. This is
necessity for the named answer, independent of its Python representation. -/
theorem projection_required {V : Type} (keys : List String) (k : String)
    (member : k ∈ keys) (a b : V) (different : a ≠ b) :
    ∃ x y : String → V, (∀ j ∈ keys, j ≠ k → x j = y j) ∧
      (keys.map x ≠ keys.map y) := by
  refine ⟨fun _ => a, fun j => if j = k then b else a, ?_, ?_⟩
  · intro j _ hj
    simp [hj]
  · intro eq
    have same := List.map_inj_left.mp eq k member
    exact different (by simpa using same)

def allowedAttempt (retry : Bool) (n : Nat) : Bool :=
  decide (n ≥ if retry then 2 else 1)

theorem retry_distinction : allowedAttempt false 1 ∧
    ¬ allowedAttempt true 1 ∧ allowedAttempt true 2 := by decide

theorem attempt_path_derived {Path : Type} (locate : Path → Nat → Path) :
    Minimal.Minimal (fun x : Path × Nat => (x,locate x.1 x.2)) id :=
  Minimal.derived _

/-- Each surviving API view has a consumer, a field and two responses at
that field. The examples exercise distinctions at the transport boundary. -/
structure Witness where
  view : String
  field : String
  consumer : String
  first : String
  second : String
  deriving Lean.ToJson

def witnesses : List Witness := [
  ⟨"SuccessModel","warnings","Display a partial publication warning on success","[]","[publication pending]"⟩,
  ⟨"Response","operation","Choose observation or retry of the same publication","publication_status","retry_publication"⟩,
  ⟨"StageValidation","stage_kind","Select the validated stage interpreter","download","train"⟩,
  ⟨"ValidateRunSpecSuccess","stage_ids","Read order of execution","[a,b]","[b,a]"⟩,
  ⟨"FreezeStagePlanSuccess","stage_spec","Locate the authored stage separately from its plan","left.yaml","right.yaml"⟩,
  ⟨"RunCompletion","attempt_id","Locate the attempt within one run","1","2"⟩,
  ⟨"ExecuteBenchmarkSuccess","result_path","Locate a persisted benchmark independently of publication","a.yaml","b.yaml"⟩,
  ⟨"VerifyRunSuccess","measurement_count","Count verified measurements across the stages","1","2"⟩,
  ⟨"VerifyBenchmarkSuccess","confirmation_attempt_id","Identify which attempt confirmed the candidate","2","3"⟩,
  ⟨"SchemaSuccess","json_schema","Read the selected validation contract","{type:string}","{type:integer}"⟩,
  ⟨"CapabilitiesSuccess","operations","Read capabilities granted to this connection","[status]","[status,run]"⟩,
  ⟨"InitWorkspaceSuccess","files","Identify files actually initialized","[a.py]","[a.py,b.py]"⟩,
  ⟨"IndexedRunReference","run_id","Resolve one indexed run","01ARZ3NDEKTSV4RRFFQ69G5FAV","01ARZ3NDEKTSV4RRFFQ69G5FAW"⟩,
  ⟨"LocalRunPath","path","Confine a local run under the workspace","left.yaml","right.yaml"⟩,
  ⟨"ViperCloudRunReference","uri","Resolve a sealed remote document","viper://a/b@0000000000000000000000000000000000000000000000000000000000000000/left.yaml","viper://a/b@0000000000000000000000000000000000000000000000000000000000000000/right.yaml"⟩,
  ⟨"ArtifactPolicySuccess","preference","Recover the chosen policy for an exact artifact","keep","offload"⟩
]

def validWitness (ds : List Declaration) (w : Witness) :=
  w.first != w.second && !w.consumer.isEmpty &&
    ds.any fun d => d.name == w.view && (fields d).contains w.field

/-- Compare the public projections without using their nominal identifiers.
A second declaration with the same argument slots fails generation. -/
def shapes (ds : List Declaration) : List (List String) :=
  (ds.filter fun d => witnesses.any fun w => w.view == d.name).map fields

def accepts (ds : List Declaration) : Bool :=
  decide (witnesses.map Witness.view).Nodup &&
    decide (shapes ds).Nodup && witnesses.all (validWitness ds)

theorem distinct_shapes (ds : List Declaration) (ok : accepts ds = true) :
    (shapes ds).Nodup := by
  simp only [accepts, Bool.and_eq_true, decide_eq_true_eq] at ok
  exact ok.1.2

theorem witnessed (ds : List Declaration) (ok : accepts ds = true)
    (w : Witness) (hw : w ∈ witnesses) :
    ∃ d ∈ ds, d.name = w.view ∧
      ∃ x y : String → String, (∀ j ∈ fields d, j ≠ w.field → x j = y j) ∧
        (fields d).map x ≠ (fields d).map y := by
  simp only [accepts, Bool.and_eq_true] at ok
  have h := List.all_eq_true.mp ok.2 w hw
  simp only [validWitness, Bool.and_eq_true, bne_iff_ne, List.any_eq_true,
    beq_iff_eq, List.contains_iff_mem] at h
  obtain ⟨⟨ne,_⟩,d,mem,name,slot⟩ := h
  exact ⟨d,mem,name,projection_required _ _ slot _ _ ne⟩

/-- A completed run has one Python key type. Keep the transport operands
and their trust requirements independent of local checkout discovery. -/
private def pythonOperand (op : String) (p : Operand) : Operand :=
  match op, p.name with
  | "verify_run", "path" | "lineage", "path" | "export_run", "resolved_run"
  | "restore", "run_reference" => ⟨"run", "RunKey", none⟩
  | "restore", "repository_root" => {p with name := "root"}
  | "compare_runs", "left_path" => ⟨"left", "RunKey", none⟩
  | "compare_runs", "right_path" => ⟨"right", "RunKey", none⟩
  | "verify_run", "trusted_source_repositories"
  | "lineage", "trusted_source_repositories"
  | "export_run", "trusted_source_repositories"
  | "compare_runs", "trusted_source_repositories" =>
      ⟨p.name, "frozenset[str] | None", some "None"⟩
  | _, _ => p

def pythonEndpoint (e : Endpoint) : Endpoint :=
  { e with inputs := e.inputs.map (pythonOperand e.operation) }

/-- Each local parameter corresponds to exactly one wire slot in order. -/
theorem operand_order (e : Endpoint) :
    (pythonEndpoint e).inputs.length = e.inputs.length := by
  simp [pythonEndpoint]

private def closedInputs (e : Endpoint) : Bool :=
  decide (e.inputs.map Operand.name).Nodup &&
    e.inputs.all fun p => !(["fetcher","left_fetcher","right_fetcher"].contains p.name)

def validSignatures : Bool :=
  decide (endpoints.map Endpoint.operation).Nodup &&
  decide (endpoints.map Endpoint.handler).Nodup &&
  endpoints.all fun e => closedInputs e && closedInputs (pythonEndpoint e)

theorem signatures_closed : validSignatures = true := by decide +kernel

end Ontology.Operations

