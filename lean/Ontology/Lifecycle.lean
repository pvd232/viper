import Ontology.Storage

/-!
This is the last cohort of the frozen field-only audit. Its scope is by original
source, including names that share a target. A boundary experiment varies one
input at a fixed consumer. It establishes a distinction in the indicated
decision, leaving the choice of host representation open.
-/
namespace Ontology.Lifecycle
open Mapping Lean
open _root_.Ontology.Runtime (Boundary test)

variable {A B K V : Type}

/-- One immutable terminal pin and its authenticated result enter the catalog
together. Uncurrying the call preserves both successful and rejected writes. -/
theorem catalog_pair (write : A → B → V) (ref : A) (verified : B) :
    Function.uncurry write (ref, verified) = write ref verified := rfl

/-- Select a source or a model snapshot only after checking its refinements.
The location of the copy never enters the claim. -/
def member (allow : Storage.Claim → Bool) (wanted : Storage.Claim)
    (verified : Option Storage.Claim) :=
  if allow wanted then Storage.resolve wanted verified else none

theorem member_iff (allow : Storage.Claim → Bool) (wanted : Storage.Claim)
    (verified : Option Storage.Claim) (v : String × Storage.Selection) :
    member allow wanted verified = some v ↔
      allow wanted = true ∧ verified = some wanted ∧ Storage.occurrence wanted = v := by
  by_cases h : allow wanted = true <;> simp [member, h, Storage.exact_resolution]

theorem member_relocation (allow : Storage.Claim → Bool) (wanted : Storage.Claim)
    (fetch : A → Option Storage.Claim) (x y : A)
    (first : fetch x = some wanted) (second : fetch y = some wanted) :
    member allow wanted (fetch x) = member allow wanted (fetch y) := by
  rw [first, second]

theorem member_substitution (allow : Storage.Claim → Bool) (a b : Storage.Claim)
    (changed : a ≠ b) : member allow a (some b) = none := by
  simp [member, Storage.rejects a b changed]

/-- In a transaction, reading the previous terminal returns both pieces or
neither. Reconciled attempts can exist even when the terminal is absent. -/
theorem replace_iff (old : Option (A × B)) :
    (old.map Prod.fst).isSome = (old.map Prod.snd).isSome := by
  cases old <;> rfl

/-- A frozen ordered assignment admits a projection onto parallel sequences
only when both have the same length. This covers (replicate, seed) and
(executable requirement, verified path), including repeated paths. -/
def attach (ks : List K) (vs : List V) : Option (List (K × V)) :=
  if ks.length = vs.length then some (ks.zip vs) else none

theorem attach_iff (ks : List K) (vs : List V) (rows : List (K × V)) :
    attach ks vs = some rows ↔ rows.map Prod.fst = ks ∧ rows.map Prod.snd = vs := by
  constructor
  · unfold attach
    split
    · rename_i h
      rintro ⟨⟩
      constructor
      · simp [List.map_fst_zip, ← h]
      · simp [List.map_snd_zip, h]
    · simp
  · rintro ⟨rfl, rfl⟩
    simp [attach]
    induction rows with
    | nil => rfl
    | cons row rest ih => simp [ih]

theorem executable_erasure (ks : List K) (rows : List (K × V))
    (admitted : rows.map Prod.fst = ks) :
    attach ks (rows.map Prod.snd) = some rows :=
  (attach_iff ..).mpr ⟨admitted, rfl⟩

theorem ordered_substitution (ks : List K) (vs ws : List V)
    (rows : List (K × V)) (ok : attach ks vs = some rows) (diff : vs ≠ ws) :
    attach ks ws ≠ some rows := by
  intro bad
  exact diff (((attach_iff ..).mp ok).2.symm.trans ((attach_iff ..).mp bad).2)

/-- A request authorizes the header name and prefix. A secret alone never
widens the set of origins that receive it. -/
def header (allowed : Bool) (name pre : String) (value : Option String) :=
  if allowed then value.map (fun v => (name, pre ++ v)) else none

theorem credential_erasure (allowed : Bool) (name pre v : String) :
    header allowed name pre (some v) =
    (if allowed then some (name, pre ++ v) else none) := by
  cases allowed <;> rfl

theorem outside_origin (name pre : String) (secret : Option String) :
    header false name pre secret = none := rfl

/-- The only independent inputs to a credential header are the request and
the transient value. Storing the two request fields twice adds no information. -/
theorem credential_minimal (name pre : String) :
    Minimal.Minimal (fun v : String => (name, pre, v)) id := by
  constructor
  · intro x y h
    exact congrArg (fun v => (name, pre, v)) h
  · intro x y eq
    exact congrArg (fun p : String × String × String => p.2.2) eq

inductive Role where
  | build | diagnostic
  deriving DecidableEq

def decode (b : A → B) (d : A → B) (role : Role) (cfg : A) : B :=
  match role with
  | .build => b cfg
  | .diagnostic => d cfg

def pack : Sum A A → Role × A
  | .inl x => (.build, x)
  | .inr x => (.diagnostic, x)

theorem dispatch (b d : A → B) (x : Sum A A) :
    decode b d (pack x).1 (pack x).2 = Sum.elim b d x := by
  cases x <;> rfl

theorem tagged_minimal : Minimal.Minimal (id : Sum A A → Sum A A) pack := by
  constructor
  · intro x y h
    cases x <;> cases y <;> simp_all [pack]
  · intro x y h
    exact congrArg pack h

theorem terminal_role_required (cfg : A) :
    ¬ Minimal.Sufficient (fun r : Role × A => decide (r.1 = .build)) Prod.snd := by
  intro h
  have e := h (.build, cfg) (.diagnostic, cfg) rfl
  contradiction

/-- Names are fixed at each stage role. The shared model is one name,
while training checkpoints and predictions must remain different. -/
def modelName := "model"
def trainNames := (modelName, "resume_state")
def evalNames := (modelName, "test", "predictions")

theorem fixed_names (payload : Type) :
    Minimal.Minimal (fun a : payload => (a, trainNames, evalNames)) id :=
  Minimal.derived (fun _ => (trainNames, evalNames))

theorem distinct_outputs : trainNames.1 = evalNames.1 ∧ trainNames.2 ≠ evalNames.2.2 := by
  decide

/-- For exact source text use its UTF-8 byte length, including CRLF. -/
theorem span_end (start : Nat) (text : String) (stop : Nat)
    (valid : start ≤ stop) (observed : text.toUTF8.size = stop - start) :
    start + text.toUTF8.size = stop := by omega

theorem passage_projection (classify : A → B → V) :
    Minimal.Minimal (fun row : Nat × String × A × B =>
      (row, row.1 + row.2.1.toUTF8.size, classify row.2.2.1 row.2.2.2)) id :=
  Minimal.derived _

theorem digest_comparison :
    Minimal.Minimal (fun r : String × String => (r, decide (r.1 = r.2))) id :=
  Minimal.derived _

/-- Comparison is defined on finite decoded scores. Equality meets either
inclusive bound. All three flags follow from the rule and the two values. -/
theorem criterion_projection (accept : A → Bool) :
    Minimal.Minimal (fun pair : A × A =>
      (pair, accept pair.1, accept pair.2, accept pair.1 && accept pair.2)) id :=
  Minimal.derived _

theorem at_least (x y t : Rat) : t ≤ min x y ↔ t ≤ x ∧ t ≤ y := by
  rw [Rat.min_def]
  split <;> grind

theorem at_most (x y t : Rat) : max x y ≤ t ↔ x ≤ t ∧ y ≤ t := by
  rw [Rat.max_def]
  split <;> grind


/-- Sources at the previous checkpoint, before applying any redirects. -/
def cohort : List Qualified := [
  ("_diagnostic.py", "Invocation"),
  ("_diagnostic.py", "Execution"),
  ("_diagnostic.py", "DiagnosticReceipt"),
  ("_entity_resolution.py", "MetricInput"),
  ("_occurrence.py", "ObservationModel"),
  ("benchmark.py", "MetricCriterion"),
  ("benchmark.py", "BenchmarkMetricResult"),
  ("catalog.py", "RunQuery"),
  ("catalog.py", "ArtifactQuery"),
  ("catalog.py", "MeasurementQuery"),
  ("catalog.py", "BenchmarkQuery"),
  ("catalog.py", "CatalogBenchmarkSource"),
  ("config.py", "ConfigTypeRef"),
  ("execution/_attempt.py", "_AttemptAllocation"),
  ("execution/_recovery.py", "AbandonedAttempt"),
  ("execution/results.py", "EnrolledRun"),
  ("experiments.py", "ReplicateSpec"),
  ("experiments.py", "VariantSpec"),
  ("http.py", "ExternalExecutableSpec"),
  ("http.py", "ResolvedExternalExecutable"),
  ("http.py", "RuntimeHttpCredential"),
  ("http.py", "HttpContext"),
  ("http.py", "HttpResult"),
  ("http.py", "HttpDefinition"),
  ("journals.py", "JournalSettings"),
  ("journals.py", "JournalPassage"),
  ("journals.py", "JournalEncodingResult"),
  ("keys.py", "Train"),
  ("keys.py", "Eval"),
  ("knowledge.py", "JournalEncoderFile"),
  ("knowledge.py", "JournalEncoding"),
  ("knowledge.py", "JournalVectorView"),
  ("knowledge.py", "KnowledgeManifest"),
  ("metrics.py", "MetricDependency"),
  ("metrics.py", "ResolvedMetricDependency"),
  ("metrics.py", "MetricContext"),
  ("metrics.py", "MetricDefinition"),
  ("metrics.py", "MetricObjectiveSpec"),
  ("repository.py", "RepositorySettings"),
  ("resume.py", "DataLoaderResumeState"),
  ("runs.py", "AttemptFailure"),
  ("stages.py", "StageDependencyRef"),
  ("stages.py", "StageImplementationRef"),
  ("stages.py", "StageContextBinding"),
  ("stages.py", "BuildApplication"),
  ("stages.py", "DiagnosticApplication"),
  ("stages.py", "StageResult"),
  ("stages.py", "StageDefinition"),
  ("test_impact.py", "TestSelection"),
  ("verification.py", "_StageContext")
]

/-- Receipt comparison is also checked because the threshold refactor removes
an independent result flag outside the original fifty. -/
def boundaries : List Boundary := [
  ⟨"_diagnostic.py", "Invocation", "request", "Bind the left operand of a directional comparison to key 13",
    test [13,15] [15,13] (fun ks => ks.head? == some 13)⟩,
  ⟨"_diagnostic.py", "Execution", "purpose", "Accept a verification reply only in the verifier slot",
    test "verification" "measurement" (· == "verification")⟩,
  ⟨"_diagnostic.py", "DiagnosticReceipt", "record_sha256", "Authenticate the saved diagnostic before resolving a field",
    test "digest-a" "digest-b" (· == "digest-a")⟩,
  ⟨"_entity_resolution.py", "MetricInput", "row", "Check original row 7 even when two programs have identical weights",
    test 7 8 (· == 7)⟩,
  ⟨"_occurrence.py", "ObservationModel", "ordinal", "Bind the reply to the second requested occurrence of a repeated call",
    test 1 0 (· == 1)⟩,
  ⟨"benchmark.py", "MetricCriterion", "comparison", "Apply a threshold of 3 to a measured score of 4",
    test "ge" "le" (fun op => if op == "ge" then decide (4 ≥ 3) else decide (4 ≤ 3))⟩,
  ⟨"benchmark.py", "BenchmarkMetricResult", "confirmation_value", "Require both candidate 4 and confirmation to meet a lower bound of 3",
    test 3 2 (fun v => decide (3 ≤ min 4 v))⟩,
  ⟨"catalog.py", "RunQuery", "replicate_ids", "Select replicate r1 from the accepted run catalog",
    test ["r1"] ["r2"] (fun ids => ids.isEmpty || ids.contains "r1")⟩,
  ⟨"catalog.py", "ArtifactQuery", "artifact_names", "Select the model alongside a resume checkpoint from the same stage",
    test ["model"] ["resume_state"] (fun names => names.isEmpty || names.contains modelName)⟩,
  ⟨"catalog.py", "MeasurementQuery", "minimum", "Keep a measured value of 3 at an inclusive lower limit",
    test 3 4 (fun lo => decide (lo ≤ 3))⟩,
  ⟨"catalog.py", "BenchmarkQuery", "metric_ids", "Match a benchmark recording only loss",
    test ["loss"] ["accuracy"] (fun ids => ids.isEmpty || ids.contains "loss")⟩,
  ⟨"catalog.py", "CatalogBenchmark", "result", "Reject the wrong terminal pin for the same verified benchmark",
    test "terminal-a" "terminal-b" (· == "terminal-a")⟩,
  ⟨"config.py", "ConfigTypeRef", "symbol", "Load the declared configuration class when the source defines two",
    test "TrainConfig" "EvalConfig" (fun s => ["TrainConfig"].contains s)⟩,
  ⟨"execution/_attempt.py", "_AttemptAllocation", "previous_reference", "Decide whether a prior terminal can be replaced after recovery",
    test (some "terminal") (none : Option String) Option.isSome⟩,
  ⟨"execution/_recovery.py", "AbandonedAttempt", "raw", "Detect changed local evidence between discovery and reconciliation",
    test "allocated" "changed" (· == "allocated")⟩,
  ⟨"execution/results.py", "RunRegistration", "operation_path", "Follow publication progress for the selected operation",
    test "a.json" "b.json" (· == "a.json")⟩,
  ⟨"experiments.py", "ExperimentSpec", "replicates", "Verify seed 17 for r1 across two valid assignments",
    test [("r1",17),("r2",19)] [("r1",19),("r2",17)] (fun rows => rows.lookup "r1" == some 17)⟩,
  ⟨"experiments.py", "VariantSpec", "config_digests", "Check the selected stage configuration across replicates",
    test [("fit","digest-a")] [("fit","digest-b")] (fun table => table.lookup "fit" == some "digest-a")⟩,
  ⟨"http.py", "ExternalExecutableSpec", "sha256", "Accept only the executable bytes pinned at freeze time",
    test "digest-a" "digest-b" (· == "digest-a")⟩,
  ⟨"http.py", "ResolvedHttpImplementation", "executable_paths", "Use the first declared tool at its verified host location",
    test ["/a","/b"] ["/b","/a"] (fun paths => paths.head? == some "/a")⟩,
  ⟨"http.py", "HttpContext", "credential", "Supply the transient header on an authorized origin only when a value exists",
    test (some "example") (none : Option String) (fun v => (header true "Authorization" "Bearer " v).isSome)⟩,
  ⟨"http.py", "HttpResult", "body", "Reject a response written outside the assigned destination",
    test "/work/body" "/other/body" (· == "/work/body")⟩,
  ⟨"http.py", "HttpDefinition", "executables", "Require the pinned workspace downloader before invoking its callable",
    test ["fetch"] ([] : List String) (fun tools => tools.contains "fetch")⟩,
  ⟨"journals.py", "JournalSettings", "enabled", "Publish a journal only when the workspace enables it",
    test true false id⟩,
  ⟨"journals.py", "JournalPassage", "byte_start", "Distinguish the first of two identical paragraphs in the same file",
    test 0 12 (fun first => first + "é".toUTF8.size == 2)⟩,
  ⟨"journals.py", "JournalEncodingResult", "values", "Return the first vector in original passage order",
    test [[1,0],[0,1]] [[0,1],[1,0]] (fun vs => vs.head? == some [1,0])⟩,
  ⟨"stages.py", "TrainApplication", "validate_training_contract", "Require the model and resume checkpoint together when resuming training",
    test ["model","resume_state"] ["model"] (fun names => names.contains trainNames.1 == names.contains trainNames.2)⟩,
  ⟨"stages.py", "EvalApplication", "split_inputs", "Identify the declared evaluation split for the same model",
    test ["holdout"] ["validation"] (fun ids => ids.contains "holdout")⟩,
  ⟨"knowledge.py", "JournalEncoderSpec", "files", "Check the tokenizer bytes in the selected encoder snapshot",
    test [("tokenizer.json","digest-a")] [("tokenizer.json","digest-b")] (fun fs => fs.lookup "tokenizer.json" == some "digest-a")⟩,
  ⟨"knowledge.py", "JournalEncoding", "text_sha256", "Associate the vector with the passage actually encoded",
    test "digest-a" "digest-b" (· == "digest-a")⟩,
  ⟨"knowledge.py", "JournalVectorView", "dimensions", "Admit a two-coordinate vector in the selected embedding space",
    test 2 3 (fun n => [1,0].length == n)⟩,
  ⟨"knowledge.py", "KnowledgeManifest", "previous", "Follow the previous publication when reconstructing the record chain",
    test (some "parent") (none : Option String) Option.isSome⟩,
  ⟨"metrics.py", "MetricDependency", "source", "Choose between same-named stage input and output",
    test "input" "artifact" (fun source => (if source == "input" then 3 else 5) == 3)⟩,
  ⟨"metrics.py", "ResolvedMetricDependency", "files", "Authenticate the ordered files used to recompute the metric",
    test ["a","b"] ["b","a"] (fun fs => fs == ["a","b"])⟩,
  ⟨"metrics.py", "_MetricInputs", "inputs", "Deliver the named holdout input to its declared metric argument",
    test [("test",1)] [("test",2)] (fun xs => xs.lookup "test" == some 1)⟩,
  ⟨"metrics.py", "MetricDefinition", "mode", "Allow a file dependency with a comparator only for a stateless implementation",
    test "stateless" "stateful" (· == "stateless")⟩,
  ⟨"metrics.py", "MetricObjectiveSpec", "metric_id", "Require the selected objective in the stage metric IDs",
    test "loss" "accuracy" (fun m => ["loss"].contains m)⟩,
  ⟨"repository.py", "RepositorySettings", "schema_version", "Admit a workspace marker at the supported version and reject another version",
    test 2 3 (· == 2)⟩,
  ⟨"resume.py", "DataLoaderResumeState", "state_dict", "Restore the next sample after an interrupted data pass",
    test [("cursor",2)] [("cursor",3)] (fun state => state.lookup "cursor" == some 2)⟩,
  ⟨"runs.py", "AttemptFailure", "stage_id", "Attribute a failed attempt to the active stage",
    test (some "train") (some "eval") (· == some "train")⟩,
  ⟨"stages.py", "StageImplementationRef", "dependencies", "Verify a frozen transitive source file when the entry point is unchanged",
    test [("util.py","a")] [("util.py","b")] (fun fs => fs.lookup "util.py" == some "a")⟩,
  ⟨"stages.py", "StageContextBinding", "attempt_id", "Reject the same stage context replayed outside its attempt",
    test 1 2 (· == 1)⟩,
  ⟨"stages.py", "_BuildOrDiagnosticApplication", "kind", "Allow an intermediate output from build while reserving diagnostic outputs for terminal use",
    test "build" "diagnostic" (· == "build")⟩,
  ⟨"stages.py", "StageResult", "application", "Match a completed stage to the frozen application that produced it",
    test "application-a" "application-b" (· == "application-a")⟩,
  ⟨"stages.py", "StageDefinition", "config_type", "Require the loaded decorator to bind the expected config class",
    test "BuildConfig" "DiagnosticConfig" (· == "BuildConfig")⟩,
  ⟨"test_impact.py", "TestSelection", "unresolved", "Distinguish complete test coverage from a declaration with no known observer",
    test ([] : List String) ["unobserved"] List.isEmpty⟩,
  ⟨"verification.py", "_StageContext", "attempt_id", "Read the exact stage occurrence in the selected attempt",
    test 1 2 (fun i => [(1,"a"),(2,"b")].lookup i == some "a")⟩,
  ⟨"benchmark.py", "ArtifactComparisonReceipt", "confirmation_digest", "Detect a different confirmed artifact at the same stage and output",
    test "digest-a" "digest-b" (· == "digest-a")⟩
]

set_option maxHeartbeats 6000000 in
theorem unique : cohort.length = 50 ∧ cohort.Nodup ∧
    (boundaries.map Runtime.key).Nodup := by decide +kernel

def targets := (cohort.map Passive.owner) ++ [("benchmark.py", "ArtifactComparisonReceipt")]

def accepts (lib : List Mapping.Module) (sources : List Passive.Layout) : Bool :=
  cohort.all (fun key => (sources.map Prod.fst).contains key) &&
    targets.all (fun key => (boundaries.map Runtime.key).contains key) &&
    boundaries.all (fun b => targets.contains (Runtime.key b) &&
      lib.any (fun m => m.declarations.any (Runtime.matchesDecl b m.path)))

/-- At the exact linked slot, every encoding from which this decision can be
recovered distinguishes the two trials. This quantifies over arbitrary
encodings, including shared carriers and projections into existing records. -/
theorem coverage (lib : List Mapping.Module) (sources : List Passive.Layout)
    (ok : accepts lib sources = true) (key : Qualified) (mem : key ∈ cohort) :
    key ∈ sources.map Prod.fst ∧
    ∃ b ∈ boundaries, Runtime.key b = Passive.owner key ∧
      (∃ m ∈ lib, ∃ d ∈ m.declarations, Runtime.matchesDecl b m.path d = true) ∧
      ∀ {Code : Type} (encode : b.contrast.Input → Code) (read : Code → Bool),
        (∀ x, read (encode x) = b.contrast.observe x) →
        encode b.contrast.first ≠ encode b.contrast.second := by
  simp only [accepts, Bool.and_eq_true, List.all_eq_true, List.contains_iff_mem,
    List.any_eq_true] at ok
  have ht : Passive.owner key ∈ targets := by
    exact List.mem_append_left _ (List.mem_map.mpr ⟨key, mem, rfl⟩)
  obtain ⟨b, hb, eq⟩ := List.mem_map.mp (ok.1.2 _ ht)
  refine ⟨ok.1.1 key mem, b, hb, eq, (ok.2 b hb).2, ?_⟩
  intro Code encode read agree
  exact Runtime.necessary b.contrast () (fun _ => encode) read agree

def witnesses : List (Array Json) := boundaries.map fun b =>
  let c := b.contrast
  #[toJson b.path, toJson b.record, toJson b.slot, toJson b.consumer,
    toJson (c.display c.first), toJson (c.display c.second),
    toJson (c.observe c.first), toJson (c.observe c.second)]

end Ontology.Lifecycle
