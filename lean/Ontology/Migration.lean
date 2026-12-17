import Ontology.Mapping

/-! Compare the ordered declarations recovered from a Git archive with the
compiled library. Unchanged layouts and consolidations have distinct checks. -/
namespace Ontology.Mapping

abbrev Layout := Qualified × List String

def layouts (modules : List Module) : List Layout :=
  modules.flatMap fun m => m.declarations.map fun d =>
    ((m.path, d.name), fields d)

def restrict (original target : List String) :=
  target.filter fun name => original.contains name

def matchesLayout (original target : Layout) : Bool :=
  decide (translate renames original.1 = target.1 ∧
    restrict original.2 target.2 = original.2)

def covers (original target : List Layout) : Bool :=
  decide (original.map Prod.fst).Nodup &&
    original.all fun d => target.any (matchesLayout d)

/-- Reject ambiguity in the archive, dropped classes, lost or reordered fields.
New columns in the destination do not affect old selections. -/
theorem covers_iff (original target : List Layout) :
    covers original target = true ↔ (original.map Prod.fst).Nodup ∧
      ∀ prior ∈ original, ∃ current ∈ target,
        translate renames prior.1 = current.1 ∧
        restrict prior.2 current.2 = prior.2 := by
  simp [covers, matchesLayout]

theorem total (original : List Layout) (modules : List Module)
    (checked : covers original (layouts modules) = true)
    (prior : Layout) (included : prior ∈ original) :
    ∃ m ∈ modules, ∃ d ∈ m.declarations,
      translate renames prior.1 = (m.path, d.name) ∧
      restrict prior.2 (fields d) = prior.2 := by
  obtain ⟨_, h, names, ordered⟩ := (covers_iff _ _).mp checked |>.2 prior included
  obtain ⟨m, hm, rest⟩ := List.mem_flatMap.mp h
  obtain ⟨d, hd, eq⟩ := List.mem_map.mp rest
  subst_vars
  exact ⟨m, hm, d, hd, names, ordered⟩

/-- Reconstruction on an old layout commutes with projection. The equality
covers every choice of field values, including equal values at distinct keys. -/
theorem restore {α : Type} (prior : List String) (d : Declaration)
    (read : String → α) (aligned : restrict prior (fields d) = prior) :
    (recover (project d read)).filter (fun x => prior.contains x.1) =
      prior.map (fun name => (name, read name)) := by
  rw [recover_projection, List.filter_map]
  exact congrArg (List.map fun name => (name, read name)) aligned


/-- A consolidation names both complete declared layouts. The source is
module-qualified. The same destination may serve many distinct sources.
These rules describe ownership of declarations, not a saved-record decoder. -/
def consolidations : List (Layout × Layout) := [
  ((("api.py", "ValidateStageRequest"), []), (("api.py", "PathRequest"), ["path"])),
  ((("api.py", "ValidateResolvedStageRequest"), []), (("api.py", "PathRequest"), ["path"])),
  ((("api.py", "ValidateRunSpecRequest"), []), (("api.py", "PathRequest"), ["path"])),
  ((("api.py", "RetryRequest"), []), (("api.py", "RunRequest"), ["run_spec", "root", "timeout_seconds"])),
  ((("api.py", "LineageRequest"), []), (("api.py", "VerificationRequest"), ["root", "trusted_source_repositories"])),
  ((("api.py", "VerifyRunRequest"), []), (("api.py", "VerificationRequest"), ["root", "trusted_source_repositories"])),
  ((("api.py", "VerifyBenchmarkRequest"), []), (("api.py", "VerificationRequest"), ["root", "trusted_source_repositories"])),
  ((("api.py", "VerifyPointerRequest"), []), (("api.py", "VerificationRequest"), ["root", "trusted_source_repositories"])),
  ((("api.py", "CapabilitiesRequest"), []), (("api.py", "APIModel"), [])),
  ((("api.py", "EnvDoctorRequest"), []), (("api.py", "APIModel"), [])),
  ((("api.py", "ValidateStageSuccess"), ["operation", "path", "stage_kind"]), (("api.py", "ValidatedStage"), ["operation", "path", "stage_kind"])),
  ((("api.py", "ValidateResolvedStageSuccess"), ["operation", "path", "stage_kind"]), (("api.py", "ValidatedStage"), ["operation", "path", "stage_kind"])),
  ((("api.py", "RunSuccess"), ["operation", "resolved_attempt"]), (("api.py", "CompletedRun"), ["operation", "resolved_attempt"])),
  ((("api.py", "ExecuteStageSuccess"), ["operation", "resolved_attempt"]), (("api.py", "CompletedRun"), ["operation", "resolved_attempt"])),
  ((("api.py", "ExportRunSuccess"), ["operation", "result"]), (("api.py", "OperationResult"), ["operation", "result"])),
  ((("api.py", "PublicationStatusSuccess"), ["operation", "result"]), (("api.py", "OperationResult"), ["operation", "result"])),
  ((("api.py", "RetryPublicationSuccess"), ["operation", "result"]), (("api.py", "OperationResult"), ["operation", "result"])),
  ((("api.py", "RestoreSuccess"), ["operation", "result"]), (("api.py", "OperationResult"), ["operation", "result"])),
  ((("api.py", "ArtifactStatusSuccess"), ["operation", "result"]), (("api.py", "OperationResult"), ["operation", "result"])),
  ((("api.py", "RunManySuccess"), ["operation", "result"]), (("api.py", "OperationResult"), ["operation", "result"])),
  ((("api.py", "CatalogRefreshSuccess"), ["operation", "result"]), (("api.py", "OperationResult"), ["operation", "result"])),
  ((("api.py", "CatalogSyncSuccess"), ["operation", "result"]), (("api.py", "OperationResult"), ["operation", "result"])),
  ((("api.py", "SearchRunsSuccess"), ["operation", "page"]), (("api.py", "PageResult"), ["operation", "page"])),
  ((("api.py", "SearchArtifactsSuccess"), ["operation", "page"]), (("api.py", "PageResult"), ["operation", "page"])),
  ((("api.py", "SearchMeasurementsSuccess"), ["operation", "page"]), (("api.py", "PageResult"), ["operation", "page"])),
  ((("api.py", "SearchBenchmarksSuccess"), ["operation", "page"]), (("api.py", "PageResult"), ["operation", "page"])),
  ((("api.py", "PublishRunJournalSuccess"), ["operation", "result"]), (("api.py", "OperationResult"), ["operation", "result"])),
  ((("api.py", "KnowledgeRefreshSuccess"), ["operation", "result"]), (("api.py", "OperationResult"), ["operation", "result"])),
  ((("api.py", "KnowledgeSearchSuccess"), ["operation", "page"]), (("api.py", "PageResult"), ["operation", "page"])),
  ((("catalog.py", "RunPage"), []), (("_schema.py", "Page"), ["items", "next_cursor"])),
  ((("catalog.py", "MeasurementPage"), []), (("_schema.py", "Page"), ["items", "next_cursor"])),
  ((("catalog.py", "BenchmarkPage"), []), (("_schema.py", "Page"), ["items", "next_cursor"])),
  ((("catalog.py", "ArtifactPage"), []), (("_schema.py", "Page"), ["items", "next_cursor"])),
  ((("restoration.py", "ArtifactRestoreSelector"), ["stage_id", "artifact_name"]), (("artifact_values.py", "StageArtifactRef"), ["stage_id", "artifact_name"])),
  ((("inspection.py", "RunChange"), []), (("inspection.py", "Change"), ["path", "kind", "left", "right"])),
  ((("runtime.py", "GCEBootImageRef"), ["kind", "project", "name", "id"]), (("runtime.py", "GCEProvisioningRef"), ["kind", "project", "name", "id"])),
  ((("runtime.py", "GCEMachineImageRef"), ["kind", "project", "name", "id"]), (("runtime.py", "GCEProvisioningRef"), ["kind", "project", "name", "id"])),
  ((("runtime.py", "GCEEnvSpec"), ["kind", "provisioning", "machine_type", "compute", "lockfile", "python_env"]), (("runtime.py", "GCEEnvironment"), ["kind", "provisioning", "machine_type", "compute", "lockfile", "python_env"])),
  ((("runtime.py", "ResolvedGCEEnv"), ["kind", "provisioning", "machine_type", "compute", "lockfile", "python_env"]), (("runtime.py", "GCEEnvironment"), ["kind", "provisioning", "machine_type", "compute", "lockfile", "python_env"])),
  ((("runtime.py", "LocalEnvSpec"), ["kind", "compute", "lockfile", "python_env"]), (("runtime.py", "LocalEnvironment"), ["kind", "compute", "lockfile", "python_env"])),
  ((("runtime.py", "ResolvedLocalEnv"), ["kind", "compute", "lockfile", "python_env"]), (("runtime.py", "LocalEnvironment"), ["kind", "compute", "lockfile", "python_env"])),
  ((("references.py", "ResolvedStageInvocationRef"), ["kind"]), (("references.py", "DocumentRef"), ["kind"])),
  ((("references.py", "RunPlanRef"), ["kind"]), (("references.py", "DocumentRef"), ["kind"])),
  ((("references.py", "RunResultRef"), ["kind"]), (("references.py", "DocumentRef"), ["kind"])),
  ((("references.py", "ResolvedBenchmarkSpecRef"), ["kind"]), (("references.py", "DocumentRef"), ["kind"])),
  ((("references.py", "ResolvedBenchmarkResultRef"), ["kind"]), (("references.py", "DocumentRef"), ["kind"])),
  ((("runs.py", "ResolvedAttemptRef"), ["kind"]), (("references.py", "DocumentRef"), ["kind"])),
  ((("reuse.py", "ResolvedStageReuseRef"), ["kind"]), (("references.py", "DocumentRef"), ["kind"])),
  ((("_diagnostic.py", "Observation"), []), (("_occurrence.py", "ObservationModel"), ["ordinal", "field", "binding", "outcome"])),
  ((("_diagnostic.py", "FieldValue"), ["field", "execution", "ordinal", "outcome"]), (("_diagnostic.py", "DiagnosticRecord"), ["plan", "measurement", "verification", "citation"])),
  ((("_diagnostic.py", "BoundMeasurement"), ["origin", "field", "measurement", "verification", "verifier", "source", "metric", "policy"]), (("_diagnostic.py", "DiagnosticRecord"), ["plan", "measurement", "verification", "citation"])),
  ((("metrics.py", "MeasurementAddress"), ["run_id", "attempt_id", "stage_id", "file", "ordinal"]), (("_ontology.py", "ArtifactRef"), ["digest", "selector"])),
  ((("inspection.py", "PlanChange"), ["path", "kind", "left", "right"]), (("inspection.py", "Change"), ["path", "kind", "left", "right"])),
  ((("inspection.py", "RunComparison"), ["changes"]), (("inspection.py", "RunDiff"), ["left_run_id", "right_run_id", "identical", "changes"])),
  ((("inspection.py", "PlanDiff"), ["left_run_id", "right_run_id", "identical", "changes"]), (("inspection.py", "RunDiff"), ["left_run_id", "right_run_id", "identical", "changes"])),
  ((("runs.py", "AttemptJournalRef"), ["kind"]), (("references.py", "DocumentRef"), ["kind"])),
  ((("catalog.py", "CatalogPage"), ["items", "next_cursor"]), (("_schema.py", "Page"), ["items", "next_cursor"])),
  ((("knowledge.py", "KnowledgePage"), ["items", "next_cursor"]), (("_schema.py", "Page"), ["items", "next_cursor"]))
]

set_option maxRecDepth 20000 in
set_option maxHeartbeats 12000000 in
theorem one_destination_per_source :
    (consolidations.map fun rule => rule.1.1).Nodup := by
  decide +kernel

/-- A moved class must reach precisely its declared target. A retained class
still has to preserve the ordered projection of every original field. -/
def destination (prior : Layout) (available : List Layout) : Bool :=
  match consolidations.lookup prior with
  | some required => decide (required ∈ available)
  | none => available.any (matchesLayout prior)

def migrated (original available : List Layout) : Bool :=
  decide (original.map Prod.fst).Nodup && original.all fun prior =>
    destination prior available

/-- Every accepted source has a witness in the current inventory. The second
case retains the previous field-preservation guarantee for unchanged owners. -/
theorem migration_witness
    (original available : List Layout)
    (checked : migrated original available = true)
    (prior : Layout)
    (included : prior ∈ original) :
    ∃ current ∈ available,
      consolidations.lookup prior = some current ∨
      (consolidations.lookup prior = none ∧
        translate renames prior.1 = current.1 ∧
        restrict prior.2 current.2 = prior.2) := by
  have accepted := (Bool.and_eq_true _ _).mp checked
  have found : destination prior available = true :=
    List.all_eq_true.mp accepted.2 prior included
  unfold destination at found
  cases step : consolidations.lookup prior with
  | some current =>
    have present : current ∈ available := by
      simpa [step] using found
    exact ⟨current, present, Or.inl rfl⟩
  | none =>
    have preserved : available.any (matchesLayout prior) = true := by
      simpa [step] using found
    obtain ⟨current, present, same⟩ := List.any_eq_true.mp preserved
    exact ⟨current, present, Or.inr ⟨rfl, by simpa [matchesLayout] using same⟩⟩

end Ontology.Mapping
