import Ontology.Runtime
import Ontology.Reduction

/-!
Observations are projections at a specified consumer. Each row states its fixed
context and varies an input to that consumer. The two outcomes are calculated
by Lean. Types, exception tags, and explicitly declared slots are checked
against the generated library. Host execution is tested separately.
-/
namespace Ontology.Behavior
open Mapping Lean
open _root_.Ontology.Runtime (Boundary test)

set_option maxRecDepth 8192
set_option maxHeartbeats 4000000

/-- The consumer can recover its Boolean decision from the equivalence class,
and every sufficient representation must distinguish the two concrete trials. -/
theorem justified (b : Boundary) :
    Minimal.Minimal b.contrast.observe (Minimal.classify b.contrast.observe) ∧
    ∀ {Code : Type} (encode : b.contrast.Input → Code),
      Minimal.Sufficient b.contrast.observe encode →
        encode b.contrast.first ≠ encode b.contrast.second := by
  refine ⟨Minimal.quotient_minimal _, ?_⟩
  intro Code encode enough eq
  exact b.contrast.separates (enough _ _ eq)

/-- A type marker has meaning at the dispatcher. The empty payload
of an exception or config contributes no additional discrimination. -/
theorem tagged_unit {K : Type} :
    Minimal.Minimal (id : K × Unit → K × Unit) Prod.fst := by
  constructor
  · rintro ⟨k,⟨⟩⟩ ⟨j,⟨⟩⟩ h
    simpa using h
  · intro x y h
    exact congrArg Prod.fst h

/-- Assignments are kept in traversal order until duplicate detection.
A conflicting duplicate can disappear if a map is built too early. -/
def collect {K V : Type} [DecidableEq K] (xs : List (K × V)) :=
  if (xs.map Prod.fst).Nodup then some xs else none

theorem assignment_iff {K V : Type} [DecidableEq K] (xs ys : List (K × V)) :
    collect xs = some ys ↔ (xs.map Prod.fst).Nodup ∧ xs = ys := by
  simp [collect]

theorem duplicate_rejected {K V : Type} [DecidableEq K] (k : K) (a b : V)
    (rest : List (K × V)) :
    collect ((k,a) :: (k,b) :: rest) = none := by simp [collect]

def bindSeed (key declared : String) (seed : Nat) :=
  if key == declared then some (key,seed) else none

theorem seed_iff (key declared : String) (seed : Nat) :
    bindSeed key declared seed = some (key,seed) ↔ key = declared := by
  by_cases h : key = declared <;> simp [bindSeed,h]

/-- Compilation uses the canonical path function at construction and lookup. -/
theorem path_erasure {R P F : Type} (path : R → P) :
    Minimal.Minimal (fun rf : R × F => (rf,path rf.1)) id := Minimal.derived _

theorem backend_independent {Raw K V : Type} [DecidableEq K]
    (left right : Raw → List (K × V)) (input : Raw) (same : left input = right input) :
    collect (left input) = collect (right input) := congrArg collect same

def pairPresent (a b : Bool) := a == b
def unique (keys : List String) := decide keys.Nodup
def allowed (required supplied : List String) := required.all supplied.contains
def exactKey (k : String) (v : String) := v == k



/-- Both worker channels use this sum. A caller chooses A, so opening
a reply never grants permission to interpret it under a different schema. -/
def outcome {A E : Type} : Option A × Option E → Option (Sum A E)
  | (some v,none) => some (.inl v)
  | (none,some e) => some (.inr e)
  | _ => none

def emit {A E : Type} : Sum A E → Option A × Option E
  | .inl v => (some v,none)
  | .inr e => (none,some e)

theorem outcome_exact {A E : Type} (raw : Option A × Option E) (v : Sum A E) :
    outcome raw = some v ↔ raw = emit v := by
  rcases raw with ⟨_|a,_|e⟩ <;> cases v <;> simp [outcome,emit]

theorem outcome_rejection {A E : Type} (a : Option A) (e : Option E) :
    outcome (a,e) = none ↔ a.isSome = e.isSome := by
  cases a <;> cases e <;> simp [outcome]

theorem outcome_minimal {A E : Type} :
    Minimal.Minimal (id : Sum A E → _) emit := by
  constructor
  · intro a b h
    have x := (outcome_exact (emit a) a).mpr rfl
    rw [h,(outcome_exact (emit b) b).mpr rfl] at x
    exact (Option.some.inj x).symm
  · intro a b h
    exact congrArg emit h

theorem local_timeout {A : Type} :
    Minimal.Minimal (fun t : Option A => ("trusted_local",t)) id := by
  constructor
  · intro x y h
    exact congrArg (fun t => ("trusted_local",t)) h
  · intro x y h
    exact congrArg Prod.snd h

theorem manifest_location {A : Type} (join : A → String → A) :
    Minimal.Minimal (fun p => (p,join p "manifest.json")) id :=
  Minimal.derived _

/-- Each original selector fixes the scope of its ordered member list.
Neither a digest nor a local destination is an index into this list. -/
theorem restoration {S R P D : Type} (s : S) (xs : List (R × P))
    (resolve : R → P → D) :
    (xs.map fun x => (s,x.1,resolve x.1 x.2)).map (fun y => (y.1,y.2.1)) =
      xs.map (fun x => (s,x.1)) := by simp [List.map_map, Function.comp_def]

namespace SavedOutput

/-- One authenticated producer supplies the declared estimator and the ordered
(stage, output) inventory. A stage alone cannot designate an output. -/
abbrev Key := String × String

def acceptsKey (terminal : Key) (name stage : Option String) (key : Key) : Bool :=
  match name, stage with
  | none, none => key == terminal
  | none, some _ => false
  | some n, none => key.2 == n
  | some n, some s => key == (s, n)

/-- Keep the producer, including any benchmark evidence, on the selected
stage and output. No tie breaking depends on declaration order. -/
def resolve {Run : Type} (producer : Run) (inventory : List Key)
    (terminal : Key) (name stage : Option String) : Option (Run × Key) :=
  match inventory.filter (acceptsKey terminal name stage) with
  | [key] => some (producer, key)
  | _ => none

variable {Run : Type} {producer source : Run} {inventory : List Key}
    {terminal key : Key} {name stage : Option String}

theorem selected :
    resolve producer inventory terminal name stage = some (source,key) ↔
      producer = source ∧ inventory.filter (acceptsKey terminal name stage) = [key] := by
  unfold resolve
  generalize inventory.filter _ = hits
  match hits with
  | [] | _ :: _ :: _ => simp
  | [_] => simp

/-- Reject missing and ambiguous selections, even a repeated identical pair. -/
theorem rejected :
    resolve producer inventory terminal name stage = none ↔
      (inventory.filter (acceptsKey terminal name stage)).length ≠ 1 := by
  unfold resolve
  generalize inventory.filter _ = hits
  match hits with
  | [] | [_] | _ :: _ :: _ => simp

private theorem singleton (p : Key → Bool) (distinct : inventory.Nodup) :
    inventory.filter p = [key] ↔
      key ∈ inventory ∧ p key = true ∧ ∀ k ∈ inventory, p k = true → k = key := by
  constructor
  · intro h
    have incl : key ∈ inventory.filter p := h ▸ by simp
    obtain ⟨mem, sat⟩ := List.mem_filter.mp incl
    refine ⟨mem, sat, ?_⟩
    intro k hk ok
    have hit := List.mem_filter.mpr ⟨hk,ok⟩
    rwa [h,List.mem_singleton] at hit
  · rintro ⟨mem, sat, only⟩
    induction inventory with
    | nil => contradiction
    | cons head tail ih =>
      obtain ⟨fresh, nodup⟩ := List.nodup_cons.mp distinct
      rw [List.filter_cons]
      split
      · next hit =>
        have h := only head (by simp) hit
        have empty : tail.filter p = [] := by
          apply List.filter_eq_nil_iff.mpr
          intro k hk ok
          have same := only k (by simp [hk]) ok
          exact fresh ((same.trans h.symm) ▸ hk)
        rw [h,empty]
      · next miss =>
        apply ih nodup _ (fun k hk => only k (by simp [hk]))
        exact (List.mem_cons.mp mem).resolve_left fun eq => miss (eq ▸ sat)

theorem by_name (distinct : inventory.Nodup) (n : String) :
    resolve producer inventory terminal (some n) none = some (source,key) ↔
      producer = source ∧ key ∈ inventory ∧ key.2 = n ∧
        ∀ k ∈ inventory, k.2 = n → k = key := by
  rw [selected,singleton _ distinct]
  simp [acceptsKey]

theorem by_stage (distinct : inventory.Nodup) (s n : String) :
    resolve producer inventory terminal (some n) (some s) = some (source,key) ↔
      producer = source ∧ key ∈ inventory ∧ key = (s,n) := by
  rw [selected,singleton _ distinct]
  simp [acceptsKey]
  grind

theorem by_default (distinct : inventory.Nodup) :
    resolve producer inventory terminal none none = some (source,key) ↔
      producer = source ∧ key ∈ inventory ∧ key = terminal := by
  rw [selected,singleton _ distinct]
  simp [acceptsKey]
  grind

/-- Reading and binding a resolved output cannot disagree on origin or stage. -/
theorem same_identity {source' : Run} {key' : Key} {name' stage' : Option String}
    (read : resolve producer inventory terminal name stage = some (source, key))
    (bind : resolve producer inventory terminal name' stage' = some (source', key'))
    (matchesRead : acceptsKey terminal name stage key' = true) :
    source = source' ∧ key = key' := by
  obtain ⟨rfl,onlyRead⟩ := selected.mp read
  obtain ⟨rfl,onlyBind⟩ := selected.mp bind
  have hit : key' ∈ inventory.filter (acceptsKey terminal name' stage') := by simp [onlyBind]
  have same := List.mem_filter.mpr ⟨(List.mem_filter.mp hit).1,matchesRead⟩
  rw [onlyRead,List.mem_singleton] at same
  exact ⟨rfl,same.symm⟩

end SavedOutput

theorem require_both_names {k a : Bool} : pairPresent k a = true ↔ k = a := by
  simp [pairPresent]

/-- A mixed lifetime of one-shot and resident workers uses the same
nonempty batch. The head and tail recover the original representation. -/
def splitBatch {A : Type} : List A → Option (A × List A)
  | [] => none
  | a :: as => some (a,as)

theorem batch_exact {A : Type} (xs : List A) (a : A) (as : List A) :
    splitBatch xs = some (a,as) ↔ xs = a :: as := by
  cases xs <;> simp [splitBatch]

theorem batch_order {A : Type} {B : Type} (a : A) (as : List A) (score : A → B) :
    ((as ++ [a]).map score).getLast? :: ((as ++ [a]).map score).dropLast.map some =
      ((a :: as).map score).map some := by simp

/-- The head count is always compared after validating the shape,
including the case of a bank with zero subsets. -/
def checkCount (n k : Nat) (counts : List Nat) :=
  decide (counts.length = k + 1) && (counts.head? == some n)

theorem count_exact (n k : Nat) (counts : List Nat) :
    checkCount n k counts = true ↔ ∃ rest, counts = n :: rest ∧ rest.length = k := by
  cases counts with
  | nil => simp [checkCount]
  | cons h t =>
    simp [checkCount]
    exact ⟨fun ⟨len,eq⟩ => ⟨t,⟨eq,rfl⟩,len⟩,
      fun ⟨_,⟨eq,rfl⟩,len⟩ => ⟨len,eq⟩⟩

theorem count_erasure :
    Minimal.Minimal (id : Nat × List Nat → _) (fun x => x.1 :: x.2) := by
  constructor
  · rintro ⟨n,xs⟩ ⟨m,ys⟩ h
    simpa using h
  · intro x y h
    exact congrArg (fun x : Nat × List Nat => x.1 :: x.2) h

/-- With equal decoded numerators the rational map is independent of
the supplying object. Selections can repeat. The consumer sees the same
out-of-range failure and the same scale, including negative coefficients. -/
def projectRow (xs : List Int) : List (Nat × Int) → Option Int
  | [] => some 0
  | (i,c) :: rest => do
      let v ← xs[i]?
      return c * v + (← projectRow xs rest)

theorem map_preserved {Buffer : Type} (decode : Buffer → List Int)
    (produce : Unit → Buffer) (xs : List Int) (h : decode (produce ()) = xs)
    (d divisor : Nat) (rows : List (List (Nat × Int))) :
    (d * divisor, rows.map (projectRow (decode (produce ())))) =
    (d * divisor, rows.map (projectRow xs)) := by rw [h]

theorem map_defined (xs : List Int) (row : List (Nat × Int)) :
    (projectRow xs row).isSome = true ↔ ∀ e ∈ row, e.1 < xs.length := by
  induction row with
  | nil => simp [projectRow]
  | cons e rest ih =>
    obtain ⟨i,c⟩ := e
    by_cases hi : i < xs.length
    · simp [projectRow, hi]
      cases h : projectRow xs rest <;> simp [h] at ih ⊢ <;> exact ih
    · simp [projectRow, hi]

theorem handle_exact {State Fn Ctx : Type} (b : Sum State (Fn × Ctx)) :
    outcome (emit b) = some b := (outcome_exact _ _).mpr rfl

/-- The proof key and the owner used to reject cycles may differ. An active
owner takes precedence even on a hit. A failed proof installs no entry. -/
inductive Walk (Proof : Type)
  | cycle | failed | ready (value : Proof)

def finish {P : Type} (active : Bool) (cached attempt : Option P) : Walk P × Option P :=
  if active then (.cycle, cached)
  else match cached, attempt with
    | some p, _ => (.ready p, some p)
    | none, some p => (.ready p, some p)
    | none, none => (.failed, none)

theorem cycle_first {P : Type} (cached attempt : Option P) :
    finish true cached attempt = (.cycle,cached) := rfl

theorem cache_iff {P : Type} (cached attempt : Option P) (p : P) :
    finish false cached attempt = (.ready p, some p) ↔
    cached = some p ∨ (cached = none ∧ attempt = some p) := by
  cases cached <;> cases attempt <;> simp [finish]

theorem retry_after_failure {P : Type} (p : P) :
    finish false (finish false (none : Option P) none).2 (some p) =
      (.ready p, some p) := rfl

/-- Abstract transaction boundary. Scope includes the registry, access
mode and the database snapshot. Aborting leaves the original snapshot. -/
def settle {Db E : Type} (before : Db) (write : Bool) (result : Except E Db) : Db :=
  match write, result with
  | true, .ok after => after
  | _, _ => before

theorem transaction_change {Db E : Type} (before : Db) (write : Bool)
    (result : Except E Db) :
    settle before write result ≠ before ↔
    write = true ∧ ∃ after, result = .ok after ∧ after ≠ before := by
  cases write <;> cases result <;> simp [settle]

theorem registry_scope {Store : Type} :
    Minimal.Minimal (id : Store × Bool → Store × Bool)
      (fun x => ((x.1,()), x.2)) := by
  constructor
  · rintro ⟨a,b⟩ ⟨c,d⟩ h
    simpa using h
  · intro x y h
    cases (show x = y from h)
    rfl

/-- The old knowledge view bound the very same database path. Its complete
read interface factors through that path, including filtered searches. -/
theorem queries_factor {Path Question Answer : Type} (query : Path → Question → Answer)
    (db : Path) (qs : List Question) :
    qs.map (fun q => query (db,()).1 q) = qs.map (query db) := rfl

theorem workspace_paths {Path : Type} (join : Path → String → Path) :
    Minimal.Minimal (fun root => (root, ["control","source","inputs","stages",
      "measurements","logs","resolved.yaml"].map (join root))) id := Minimal.derived _

/-- Pairing before committing snapshot membership preserves both outputs,
including their order and duplicates. -/
theorem snapshot_columns {Path Key : Type} (xs : List (Path × Key)) :
    List.zip (xs.map Prod.fst) (xs.map Prod.snd) = xs := by
  induction xs with
  | nil => rfl
  | cons x xs ih => simp [ih]

theorem snapshot_lossless {Path Key : Type} :
    Minimal.Minimal (fun xs : List (Path × Key) =>
      (xs.map Prod.fst, xs.map Prod.snd)) id := by
  constructor
  · intro x y h
    rw [show x = y from h]
  · intro x y h
    have eq := congrArg (fun z : List Path × List Key => List.zip z.1 z.2) h
    simpa only [snapshot_columns, id_eq] using eq

def group1 : List Boundary := [
  ⟨"_cloud.py", "ViperCloudError", "@exception", "Handle a provider failure separately from invalid local input",
    test "cloud failure" "invalid document" (exactKey "cloud failure")⟩,
  ⟨"_cloud.py", "CloudRateLimitError", "__init__", "Permit the first retry at five seconds when the provider delay has elapsed",
    test 5 6 (fun n => decide (n ≤ 5))⟩,
  ⟨"_config/validation.py", "ConfigValidationError", "@exception", "Reject a malformed workspace config before admitting training",
    test "bad config" "worker failure" (exactKey "bad config")⟩,
  ⟨"_diagnostic.py", "ZeroNorm", "@exception", "Classify undefined cosine separately from invalid input",
    test "zero norm" "bad shape" (exactKey "zero norm")⟩,
  ⟨"_discovery.py", "MissingDiscoveryBacking", "__init__", "Select the missing backing that publication must supply",
    test "weights" "manifest" (exactKey "weights")⟩,
  ⟨"_entity_probe.py", "ResolutionError", "__init__", "Attribute a failure to input resolution before scoring",
    test "resolution" "outcome" (exactKey "resolution")⟩,
  ⟨"_offload.py", "PublicationError", "@exception", "Map failed publication to the publication error code",
    test "publication_failed" "io_failed" (exactKey "publication_failed")⟩,
  ⟨"_offload.py", "PublicationRetryError", "@exception", "Classify rejected retries before the broader publication handler",
    test "invalid_request" "publication_failed" (exactKey "invalid_request")⟩,
  ⟨"_schema.py", "ProtocolModel", "@base", "Reject an unexpected protocol field",
    test ["extra"] ([] : List String) List.isEmpty⟩,
  ⟨"_storage_registry.py", "StorageRegistryError", "@exception", "Classify invalid registry evidence separately from I/O failure",
    test "invalid_document" "io_failed" (exactKey "invalid_document")⟩,
  ⟨"_terminal.py", "RestoreError", "@exception", "Map restoration verification failure before reporting success",
    test "verification_failed" "io_failed" (exactKey "verification_failed")⟩,
  ⟨"_workers/file_access.py", "StageFileAccessError", "@exception", "Abort a worker for access outside the authorized stage files",
    test "unauthorized file" "metric failure" (exactKey "unauthorized file")⟩,
  ⟨"api.py", "APIModel", "@base", "Encode response bytes using the API base64 policy",
    test "base64" "utf8" (exactKey "base64")⟩,
  ⟨"api.py", "ViperFailure", "redact_details", "Suppress secret values while retaining public identifiers",
    test "token" "run_id" (· == "token")⟩,
  ⟨"api.py", "ViperError", "__init__", "Propagate an API error carrying its original failure code",
    test "invalid_request" "not_found" (exactKey "invalid_request")⟩,
  ⟨"api.py", "StageInputSelection", "validate_selection", "An explicit stage requires a matching output selection",
    test true false (pairPresent true)⟩,
  ⟨"artifact_loaders.py", "ArtifactLoaderError", "@exception", "Report loader failure separately from a source lookup miss",
    test "loader failed" "source absent" (exactKey "loader failed")⟩,
  ⟨"artifacts.py", "ArtifactLocalCopy", "state", "Decide whether stat metadata remains unchanged",
    test "unchanged" "changed" (exactKey "unchanged")⟩,
  ⟨"artifacts.py", "ArtifactMemberStorage", "offload_allowed_by_policy", "Distinguish absent policy from explicit permission",
    test (some true) (none : Option Bool) (· == some true)⟩,
  ⟨"artifacts.py", "ArtifactStorageStatus", "effective_policy", "Select whether this version should be retained locally",
    test "keep" "offload" (exactKey "keep")⟩,
  ⟨"authoring.py", "ExternalInputDraft", "data_role", "Exclude a held-out dataset from a training input",
    test "train" "test" (exactKey "train")⟩,
  ⟨"authoring.py", "InputBinding", "name", "Resolve the named input slot for a shared source",
    test "features" "labels" (exactKey "features")⟩,
  ⟨"authoring.py", "BaseSpecDraft", "validate_output_names", "Require both checkpoint names for training",
    test ["model","resume_state"] ["model"] (allowed ["model","resume_state"])⟩,
  ⟨"authoring.py", "DownloadSpecDraft", "inputs", "Require a request for each authored download",
    test ["x"] ([] : List String) (fun xs => !xs.isEmpty)⟩,
  ⟨"authoring.py", "ComputationDraft", "validate_config", "Choose the config decoder by stage kind before parsing",
    test "train" "eval" (exactKey "train")⟩,
  ⟨"authoring.py", "StageDraft", "outputs", "Select the intended artifact produced by a stage",
    test "model" "resume_state" (exactKey "model")⟩,
  ⟨"authoring.py", "FactorDraft", "level", "Reject a level absent from the declared factor",
    test "wide" "other" (fun k => ["wide","small"].contains k)⟩,
  ⟨"authoring.py", "VariantDraft", "levels", "Assign a factor to its original variant cell",
    test [("size","wide")] [("size","small")] (fun xs => xs.lookup "size" == some "wide")⟩,
  ⟨"authoring.py", "ExperimentDraft", "validate_variants", "Require a declared size axis on every variant",
    test ["size"] ["shape"] (allowed ["size"])⟩,
  ⟨"authoring.py", "RunPlanDraft", "replicate", "Select the replicate whose seed will enter the run",
    test "rep1" "rep2" (exactKey "rep1")⟩,
  ⟨"authoring.py", "FrozenPlanFiles", "stage_path", "Expose a single application path only for one stage",
    test 1 2 (· == 1)⟩,
  ⟨"authoring.py", "StageSelectionError", "@exception", "Reject an incomplete stage selection at the API boundary",
    test "invalid_request" "invalid_document" (exactKey "invalid_request")⟩,
  ⟨"benchmark.py", "_SavedInput", "artifact", "Retain the selected stage and output when binding a saved input",
    test "train" "eval" (fun s =>
      (SavedOutput.resolve "run" [("train","model"),("eval","model")]
        ("train","model") (some "model") (some s)) == some ("run","train","model"))⟩,
  ⟨"artifact_values.py", "Artifact", "run_id", "Identify the producer of a same-named output",
    test "run-A" "run-B" (fun r =>
      (SavedOutput.resolve r [("train","model")] ("train","model") none none) ==
        some ("run-A","train","model"))⟩,
  ⟨"execution/results.py", "_RunOutputs", "__getitem__", "Require one producer stage for an unqualified output name",
    test [("train","model")] [("train","model"),("eval","model")] (fun xs =>
      (SavedOutput.resolve "run" xs ("train","model") (some "model") none).isSome)⟩,
  ⟨"benchmark.py", "BenchmarkDraft", "validate_metrics", "Reject duplicate metric bindings in a benchmark",
    test ["a","b"] ["a","a"] unique⟩,
  ⟨"benchmark.py", "BenchmarkSpec", "validate_unique_metrics", "Require one frozen definition per metric identifier",
    test ["x","y"] ["x","x"] unique⟩,
  ⟨"benchmark.py", "BenchmarkResult", "validate_receipt_sets", "Check that the frozen metric has a matching receipt",
    test ["loss"] ["accuracy"] (allowed ["loss"])⟩,
  ⟨"catalog.py", "CatalogRun", "replicate_id", "Filter catalog hits by replicate",
    test "rep1" "rep2" (exactKey "rep1")⟩,
  ⟨"catalog.py", "CatalogFile", "snapshot", "Resolve an identically named file in the pinned revision",
    test "revision-a" "revision-b" (exactKey "revision-a")⟩,
  ⟨"catalog.py", "CatalogArtifact", "artifact_name", "Return the requested stage output",
    test "model" "predictions" (exactKey "model")⟩,
  ⟨"catalog.py", "CatalogMeasurement", "citation", "Keep equal metric values at distinct history positions",
    test 2 3 (· == 2)⟩,
  ⟨"catalog.py", "_RunQueryContext", "limit", "Admit the twentieth returned row at an inclusive page limit",
    test 20 19 (fun n => decide (20 ≤ n))⟩,
  ⟨"catalog.py", "CatalogPage", "next_cursor", "Determine whether a page has a successor",
    test (some "next") (none : Option String) Option.isSome⟩,
  ⟨"catalog.py", "CatalogRefreshResult", "rejected", "Expose a rejected catalog import even with the same accepted count",
    test 0 1 (· == 0)⟩,
  ⟨"catalog.py", "CatalogRunSource", "from_verified", "Register the terminal reference belonging to the verified run",
    test "digest-a" "digest-b" (exactKey "digest-a")⟩,
  ⟨"catalog.py", "_InvalidCatalog", "@exception", "Rebuild an invalid catalog separately from a transient database error",
    test "invalid catalog" "busy database" (exactKey "invalid catalog")⟩,
  ⟨"cli.py", "CliParseError", "@exception", "Report CLI usage errors separately from execution failures",
    test "parse" "execution" (exactKey "parse")⟩,
  ⟨"cli.py", "ViperArgumentParser", "error", "Return a CLI parse error to a caller instead of terminating its process",
    test "raise" "exit" (exactKey "raise")⟩,
  ⟨"cli.py", "_StageInputAction", "__call__", "Accept input name and path with either zero or two selector fields",
    test 4 3 (fun n => n == 2 || n == 4)⟩,
  ⟨"config.py", "Config", "validate_extra_values", "Admit a JSON value as an extension and reject opaque host objects",
    test "JSON" "opaque" (exactKey "JSON")⟩,
  ⟨"config.py", "BuildConfig", "@base", "Validate build config ownership when freezing a workspace subclass",
    test "build" "train" (exactKey "build")⟩,
  ⟨"config.py", "EmbedConfig", "@base", "Bind an embedding implementation to the embed config family",
    test "embed" "build" (exactKey "embed")⟩,
  ⟨"config.py", "TrainConfig", "@base", "Check a training callable against its expected config base",
    test "train" "eval" (exactKey "train")⟩,
  ⟨"config.py", "EvalConfig", "exclude_shared_fields", "Keep split names on the application outside eval config",
    test ["width"] ["split_inputs"] (fun ks => !(ks.contains "split_inputs" || ks.contains "metric_ids"))⟩,
  ⟨"config.py", "MetricConfig", "@base", "Require a metric config for metric registration",
    test "metric" "train" (exactKey "metric")⟩,
  ⟨"config.py", "HttpConfig", "@base", "Route a custom HTTP callable to its own config type",
    test "http" "metric" (exactKey "http")⟩,
  ⟨"config.py", "DiagnosticConfig", "@base", "Select diagnostic config even for an empty mapping",
    test "diagnostic" "build" (exactKey "diagnostic")⟩,
  ⟨"execution/_metric.py", "MetricExecutionError", "@exception", "Identify recomputation failure independently of plan decoding",
    test "metric execution" "plan parsing" (exactKey "metric execution")⟩,
  ⟨"execution/errors.py", "RunError", "__init__", "Expose the terminal result of a failed attempt if available",
    test (some 1) (none : Option Nat) Option.isSome⟩,
  ⟨"execution/errors.py", "RunAdmissionError", "__init__", "Distinguish an active owner from absent retry history",
    test "active_owner" "no_history" (exactKey "active_owner")⟩,
  ⟨"execution/errors.py", "RunPromotionError", "@exception", "Report promotion failure independently of an export failure",
    test "promote" "export" (exactKey "promote")⟩,
  ⟨"execution/errors.py", "BenchmarkExecutionError", "@exception", "Map a benchmark execution failure to verification failure",
    test "verification_failed" "invalid_request" (exactKey "verification_failed")⟩,
  ⟨"execution/errors.py", "RunExportError", "@exception", "Classify unverifiable exported data separately from an I/O exception",
    test "verification_failed" "io_failed" (exactKey "verification_failed")⟩,
  ⟨"execution/results.py", "ExperimentRunFailure", "code", "Report the failure category in an experiment result",
    test "verification_failed" "io_failed" (exactKey "verification_failed")⟩,
  ⟨"experiments.py", "FactorSpec", "validate_unique_levels", "Reject a repeated level name in a frozen factor",
    test ["a","b"] ["b","b"] unique⟩,
  ⟨"http.py", "HttpRetrievalError", "@exception", "Distinguish HTTP retrieval from local configuration failure",
    test "retrieval" "configuration" (exactKey "retrieval")⟩,
  ⟨"http.py", "CustomHttpDraft", "executables", "Freeze the external tool requested by the custom transport",
    test ["curl"] ([] : List String) (allowed ["curl"])⟩,
  ⟨"inspection.py", "InspectionError", "@exception", "Classify a failed inspection as an invalid document",
    test "invalid_document" "not_found" (exactKey "invalid_document")⟩,
  ⟨"inspection.py", "Change", "path", "Identify the changed field when values agree across several paths",
    test "run.seed" "run.run_id" (exactKey "run.seed")⟩,
  ⟨"inspection.py", "Comparison", "identical", "Report identity exactly when the change set is empty",
    test ([] : List String) ["run.seed"] List.isEmpty⟩,
  ⟨"inspection.py", "AttemptJournalStatus", "next_states", "Choose whether another transition is possible after the current state",
    test "allocated" "succeeded" (exactKey "allocated")⟩,
  ⟨"inspection.py", "LineageNode", "node_id", "Address a specific producing node in the lineage graph",
    test "train" "eval" (exactKey "train")⟩,
  ⟨"inspection.py", "LineageEdge", "target", "Preserve directed lineage for two different downstream nodes",
    test "eval" "test" (exactKey "eval")⟩,
  ⟨"inspection.py", "RunLineage", "run_id", "Select the root run of a lineage walk",
    test "r1" "r2" (exactKey "r1")⟩,
  ⟨"journal.py", "JournalEntry", "sequence", "Require the next journal ordinal after two entries",
    test 3 2 (· == 3)⟩,
  ⟨"journals.py", "JournalPublicationResult", "skipped", "Report the number of omitted journal items",
    test 0 1 (· == 0)⟩,
  ⟨"knowledge.py", "DiagnosticSignature", "metric_ids", "Preserve field order in a diagnostic signature",
    test ["loss","accuracy"] ["accuracy","loss"] (fun xs => xs.head? == some "loss")⟩,
  ⟨"knowledge.py", "JournalEvidence", "require_occurrence", "Require the original occurrence for measurement evidence",
    test (some 7) (none : Option Nat) Option.isSome⟩,
  ⟨"knowledge.py", "JournalSource", "validate_span", "Admit only a nonempty span starting at byte four",
    test 5 4 (fun n => decide (4 < n))⟩,
  ⟨"knowledge.py", "JournalAssertion", "validate_source_text", "Bind the exact assertion text to its recorded source digest",
    test "digest-a" "digest-b" (exactKey "digest-a")⟩,
  ⟨"knowledge.py", "DiagnosticVectorView", "validate_metrics", "Check the first named coordinate of a diagnostic vector",
    test ["x","y"] ["y","x"] (fun xs => xs.head? == some "x")⟩,
  ⟨"knowledge.py", "KnowledgeVector", "validate_values", "Match the dimensionality of a two-coordinate view",
    test [2,4] [2] (fun vs => vs.length == 2)⟩,
  ⟨"knowledge.py", "KnowledgeRecordEnvelope", "validate_kind", "Require the tag to agree with an assertion payload",
    test "assertion" "diagnostic" (exactKey "assertion")⟩,
  ⟨"knowledge.py", "KnowledgePublicationResult", "manifest", "Select the manifest created by this publication",
    test "head-a" "head-b" (exactKey "head-a")⟩,
  ⟨"knowledge.py", "DiagnosticQuery", "stage_ids", "Retrieve diagnostics belonging to a selected stage",
    test ["train"] ["eval"] (allowed ["train"])⟩,
  ⟨"knowledge.py", "AssertionQuery", "statuses", "Include a reviewed assertion in the requested status filter",
    test ["reviewed"] ["rejected"] (allowed ["reviewed"])⟩,
  ⟨"knowledge.py", "SimilarityQuery", "validate_values", "Reject a vector containing a nonfinite coordinate",
    test [true,true] [true,false] (fun xs => xs.all id)⟩,
  ⟨"knowledge.py", "CatalogKnowledgeRecord", "reference", "Find the immutable record selected by a knowledge hit",
    test "record-a" "record-b" (exactKey "record-a")⟩,
  ⟨"knowledge.py", "SimilarityMatch", "distance", "Rank a closer candidate ahead of one at distance three",
    test 2 4 (fun n => decide (n < 3))⟩,
  ⟨"mcp.py", "MCPAdapter", "call_tool", "Permit execution calls only under the execution access policy",
    test "execute" "read" (exactKey "execute")⟩,
  ⟨"metrics.py", "MetricSpec", "validate_lifecycle", "Match a stateful metric signature to its implementation mode",
    test "stateful" "stateless" (exactKey "stateful")⟩,
  ⟨"metrics.py", "MetricError", "@exception", "Separate metric contract failures from storage errors",
    test "metric contract" "storage" (exactKey "metric contract")⟩,
  ⟨"metrics.py", "MetricDraft", "comparator", "Select tolerance checking when configured",
    test (some 1) (none : Option Nat) Option.isSome⟩,
  ⟨"metrics.py", "MetricObjectiveDraft", "direction", "Choose the winning score when lower values are preferred",
    test "minimize" "maximize" (exactKey "minimize")⟩,
  ⟨"metrics.py", "MetricCriterionDraft", "comparison", "Apply an inclusive lower bound of three to a score of four",
    test "ge" "le" (fun op => if op == "ge" then decide (4 ≥ 3) else decide (4 ≤ 3))⟩,
  ⟨"ontology.py", "PublicationError", "@exception", "Reject a second inconsistent result for one issued position",
    test "inconsistent publication" "missing source" (exactKey "inconsistent publication")⟩,
  ⟨"outputs.py", "EntitySpec", "validate_fields", "Separate the row field from the key and shared fields",
    test ["ids","axis","rows"] ["ids","axis","axis"] unique⟩,
  ⟨"outputs.py", "OutputDraft", "validate_loader", "Require a loader for a structured bundle",
    test true false id⟩,
  ⟨"outputs.py", "OutputSpec", "path", "Pin the output to its declared storage member",
    test "model.bin" "test.bin" (exactKey "model.bin")⟩,
  ⟨"preflight.py", "PreflightCheck", "status", "Classify a blocking preflight failure",
    test "failure" "warning" (exactKey "failure")⟩,
  ⟨"preflight.py", "PreflightReport", "ready", "Admit the plan only when every blocking check passed",
    test ["pass"] ["pass","failure"] (fun xs => !xs.contains "failure")⟩,
  ⟨"repository.py", "InitError", "@exception", "Return I/O failure for a failed scaffold write",
    test "io_failed" "write_conflict" (exactKey "io_failed")⟩,
  ⟨"repository.py", "InitConflict", "@exception", "Handle an existing conflicting file before the general init error",
    test "write_conflict" "io_failed" (exactKey "write_conflict")⟩,
  ⟨"repository.py", "RootError", "@exception", "Reject an invalid workspace root before opening its files",
    test "workspace invalid" "unknown input" (exactKey "workspace invalid")⟩,
  ⟨"repository.py", "PathError", "@exception", "Reject a path escaping an otherwise valid root",
    test "path escape" "root absent" (exactKey "path escape")⟩,
  ⟨"retention.py", "RunFileEvictionError", "@exception", "Report an eviction failure separately from a missing object",
    test "eviction failed" "file absent" (exactKey "eviction failed")⟩,
  ⟨"roles.py", "DataRole", "@base", "Exclude benchmark data from the training role",
    test "train" "benchmark" (exactKey "train")⟩,
  ⟨"serialization.py", "UniqueKeySafeLoader", "@base", "Reject repeated YAML keys for either safe backend",
    test ["a","b"] ["a","a"] unique⟩,
  ⟨"stages.py", "StageDefinitionError", "@exception", "Distinguish an invalid stage definition from a failed worker",
    test "stage declaration" "worker" (exactKey "stage declaration")⟩,
  ⟨"storage.py", "LocalStoreError", "@exception", "Map a local store inconsistency to invalid document",
    test "invalid_document" "io_failed" (exactKey "invalid_document")⟩,
  ⟨"storage.py", "StorageConfigurationError", "@exception", "Map invalid storage configuration before contacting the provider",
    test "invalid_document" "publication_failed" (exactKey "invalid_document")⟩,
  ⟨"worker.py", "WorkerError", "@exception", "Distinguish a failed worker protocol from a successful result",
    test "worker failure" "success" (exactKey "worker failure")⟩,
  ⟨"workspace.py", "WorkspaceError", "@exception", "Reject an invalid attempt workspace at the API boundary",
    test "invalid_document" "not_found" (exactKey "invalid_document")⟩
]


def group2 : List Boundary := [
  ⟨"_cloud.py", "RevisionManifest", "require_revision_identity", "Admit membership only under the digest of this sorted inventory",
    test "hash-a" "hash-b" (exactKey "hash-a")⟩,
  ⟨"_cloud.py", "SnapshotInventory", "require_original_inventory", "Reject duplicate snapshot paths",
    test ["a","b"] ["a","a"] unique⟩,
  ⟨"_cloud.py", "LocalSource", "observed_stat", "Reject a replaced inode at an unchanged path",
    test (3,7) (3,8) (· == (3,7))⟩,
  ⟨"_cloud.py", "SnapshotSources", "require_known_members", "Accept local sources only for members present in the inventory",
    test ["model"] ["unknown"] (fun names => names.all (["model","state"].contains ·))⟩,
  ⟨"_git_proof.py", "GitFileProof", "tree_objects", "Require the next Git directory object on a two-component path",
    test ["root","sub"] ["root"] (fun xs => xs[1]? == some "sub")⟩,
  ⟨"_graph.py", "_ReadBudget", "check", "Fail discovery once the read budget is exceeded",
    test 10 11 (fun used => decide (used ≤ 10))⟩,
  ⟨"_verification/storage.py", "_FileReader", "read", "Choose a verified byte read for a caller which consumes bytes",
    test "bytes" "path" (exactKey "bytes")⟩,
  ⟨"_verification/storage.py", "_ExecutableSourceReader", "read_executable_source", "Reject code from an unapproved repository even with matching file bytes",
    test "trusted repository" "other repository" (exactKey "trusted repository")⟩,
  ⟨"_verification/storage.py", "_FilePathReader", "path", "Select the member accessible through a local filesystem path",
    test "model.bin" "state.bin" (exactKey "model.bin")⟩,
  ⟨"artifact_loaders.py", "ArtifactLoaderWorkerContext", "validate_paths", "Confine the result path to the disposable worker root",
    test ["work","out"] ["else","out"] (fun path => path.head? == some "work")⟩,
  ⟨"artifact_values.py", "ResolvedBundleArtifact", "validate_member_paths", "Reject colliding bundle member names",
    test ["a","b"] ["a","a"] unique⟩,
  ⟨"artifact_values.py", "_FileObject", "identity", "Compare exact content independently of the occurrence that opened it",
    test "digest-a" "digest-b" (exactKey "digest-a")⟩,
  ⟨"cloud.py", "PublicationTarget", "require_attached_identity_configuration", "Require a matching service identity for the configured cloud target",
    test "account-a" "account-b" (exactKey "account-a")⟩,
  ⟨"execution/_metric.py", "MetricWorkerContext", "purpose", "Prevent a verifier reply from filling the measurement slot",
    test "measurement" "verification" (exactKey "measurement")⟩,
  ⟨"execution/_restore.py", "_PlannedFile", "destination", "Check two selected artifacts for overlapping destinations before writes",
    test ["a","b"] ["a","a"] unique⟩,
  ⟨"execution/results.py", "RunExecutionResult", "failed_stage_id", "Expose the stage responsible for a failed attempt",
    test "train" "eval" (exactKey "train")⟩,
  ⟨"execution/results.py", "RunBundleEntry", "source", "Identify the root entry separately from an ordinary member",
    test "root_run" "member" (exactKey "root_run")⟩,
  ⟨"execution/results.py", "RunBundleSnapshot", "validate_members", "Admit only unique members of the selected stage snapshot",
    test ["a","b"] ["b","b"] unique⟩,
  ⟨"execution/results.py", "RunBundleManifest", "validate_manifest", "Require exactly one root entry",
    test ["root","member"] ["root","root"] (fun ks => (ks.filter (· == "root")).length == 1)⟩,
  ⟨"execution/results.py", "RunExportResult", "manifest_path", "Open the canonical manifest under the selected bundle",
    test "bundle1" "bundle2" (fun p => p ++ "/manifest.json" == "bundle1/manifest.json")⟩,
  ⟨"execution/results.py", "ConfirmationRunResult", "attempt_reference", "Resolve the independently executed confirmation attempt",
    test "attempt2" "attempt1" (exactKey "attempt2")⟩,
  ⟨"execution/results.py", "BenchmarkExecutionResult", "status", "Report an unsuccessful comparison separately from verification alone",
    test "verified" "failed" (exactKey "verified")⟩,
  ⟨"execution/results.py", "ExperimentRunResult", "validate_status", "Require a result for an entry that succeeded",
    test (some "ok") (none : Option String) Option.isSome⟩,
  ⟨"execution/results.py", "ExperimentExecutionResult", "runs", "Keep original experiment order even with identical results",
    test ["rep2","rep1"] ["rep1","rep2"] (fun xs => xs.head? == some "rep2")⟩,
  ⟨"http.py", "HttpOrigin", "validate_normalized_host", "Match a canonical host without accepting uppercase spellings",
    test "example.org" "EXAMPLE.ORG" (exactKey "example.org")⟩,
  ⟨"http.py", "EnvSecretRef", "variable", "Resolve only the requested environment variable",
    test "DATA_TOKEN" "OTHER_TOKEN" (exactKey "DATA_TOKEN")⟩,
  ⟨"http.py", "HttpRequestSpec", "validate_public_headers_and_credential_origin", "Limit a credential to the authorized origin",
    test "a" "b" (fun host => ["a"].contains host)⟩,
  ⟨"http.py", "HttpRetrievalPolicy", "accepted_statuses", "Apply the declared response code policy at 200",
    test [200] [201] (fun codes => codes.contains 200)⟩,
  ⟨"http.py", "BuiltinHttpImplementationSpec", "validate_executables", "Require the frozen aria2c command for the aria2 backend",
    test ["aria2c"] ([] : List String) (· == ["aria2c"])⟩,
  ⟨"http.py", "WorkspaceHttpImplementationSpec", "validate_unique_executables", "Prevent two executables from shadowing the same ID",
    test ["x","y"] ["x","x"] unique⟩,
  ⟨"http.py", "ObservedHttpResponse", "validate_persisted_headers", "Only retain response metadata approved for publication",
    test "etag" "set-cookie" (fun k => ["etag","content-length"].contains k)⟩,
  ⟨"http.py", "ResolvedHttpRetrieval", "validate_timing_and_content", "Require completion strictly after start at instant five",
    test 6 5 (fun t => decide (5 < t))⟩,
  ⟨"http.py", "HttpCallable", "__call__", "Require the selected implementation to return its assigned body",
    test "/work/body" "/work/other" (exactKey "/work/body")⟩,
  ⟨"inputs.py", "StoredInputRef", "validate_materialization_path", "Keep materialization separate from the pointer location",
    test "inputs/a" "pointer/a" (· != "pointer/a")⟩,
  ⟨"inputs.py", "VerifiedDownloadSource", "validate_stage_receipt", "Bind receipt to the stage that produced this request",
    test "download-a" "download-b" (exactKey "download-a")⟩,
  ⟨"inputs.py", "DownloadSourceClosureReceipt", "roots", "Check the terminal download root for the original input name",
    test [("x",1)] [("x",2)] (fun xs => xs.lookup "x" == some 1)⟩,
  ⟨"references.py", "GitSource", "normalize_ssh_repository", "Identify the authenticated upstream repository for a workspace",
    test "owner/a" "owner/b" (exactKey "owner/a")⟩,
  ⟨"references.py", "GitFileRef", "path", "Select an exact member at a fixed commit",
    test "train.py" "eval.py" (exactKey "train.py")⟩,
  ⟨"references.py", "_FileIdentity", "bytes", "Reject a length mismatch against the expected identity",
    test 3 4 (· == 3)⟩,
  ⟨"references.py", "Document", "kind", "Reject a substituted terminal role at the run slot",
    test "resolved_run" "benchmark_result" (exactKey "resolved_run")⟩,
  ⟨"resume.py", "DataLoaderConfiguration", "validate_worker_configuration", "Require at least one worker when prefetch is requested",
    test 1 0 (fun n => decide (0 < n))⟩,
  ⟨"resume.py", "ResumeState", "validate_resume_state", "Accept exactly one of a loader position and application-owned data",
    test (true,false) (true,true) (fun p => p.1 != p.2)⟩,
  ⟨"runs.py", "RunAttempt", "attempt_id", "Associate an invocation with the exact numbered attempt",
    test 2 3 (· == 2)⟩,
  ⟨"runs.py", "RunStageRef", "resolve", "Resolve a stage under its frozen spec path",
    test "stages/a/spec.yaml" "stages/b/spec.yaml" (exactKey "stages/a/spec.yaml")⟩,
  ⟨"runs.py", "RunPlan", "stages", "Keep the declared order of stage invocations",
    test ["train","eval"] ["eval","train"] (fun xs => xs.head? == some "train")⟩,
  ⟨"runs.py", "RunResult", "successful_attempt_id", "Require a selected terminal attempt after success",
    test (some 2) (none : Option Nat) Option.isSome⟩,
  ⟨"stages.py", "StageContext", "input_file", "Permit a file read for a single file rather than an artifact directory",
    test "file" "bundle" (exactKey "file")⟩,
  ⟨"stages.py", "StageFileAccessReceipt", "reads", "Track whether the stage actually read a declared input",
    test ["file"] ([] : List String) (allowed ["file"])⟩,
  ⟨"stages.py", "StageApplication", "validate_output_paths", "Reject two outputs assigned to the same path",
    test ["a","b"] ["a","a"] unique⟩,
  ⟨"stages.py", "DownloadApplication", "validate_download_outputs", "Require a single file named for the request",
    test ["raw"] ["other"] (· == ["raw"])⟩,
  ⟨"stages.py", "ComputationApplication", "validate_local_path_collisions", "Prevent an output from overwriting a materialized input",
    test "result" "input" (· != "input")⟩,
  ⟨"stages.py", "EmbedApplication", "validate_objective", "Require the objective to occur among the declared embedding metrics",
    test ["loss"] ["accuracy"] (allowed ["loss"])⟩,
  ⟨"stages.py", "DownloadResult", "validate_download_retrievals", "Bind the observed response to the original request name",
    test "raw" "other" (exactKey "raw")⟩,
  ⟨"verification.py", "_VerifiedProducerCache", "read_verified_producer", "Reuse a producer only for the recorded verification key",
    test "key-a" "key-b" (exactKey "key-a")⟩,
  ⟨"worker.py", "WorkerRequest", "timeout_seconds", "Reject a nonpositive timeout when a bound is supplied",
    test 3 0 (fun n => decide (0 < n))⟩,
  ⟨"worker.py", "WorkerResult", "returncode", "Admit a worker process that exited successfully",
    test 0 1 (· == 0)⟩,
  ⟨"worker.py", "WorkerOutcome", "validate_outcome", "Reject a reply containing both a success and an error",
    test (true,false) (true,true) (fun p => p.1 != p.2)⟩
]


def group3 : List Boundary := [
  ⟨"_diagnostic.py", "Runtime", "current", "Require the recorded thread limit during replay",
    test 1 2 (· == 1)⟩,
  ⟨"_diagnostic.py", "DiagnosticPlan", "validate_profile", "Require a binary signature for portable cosine",
    test ["x","y"] ["x"] (fun names => names.length == 2)⟩,
  ⟨"_diagnostic.py", "Origin", "owned_path", "Compare the attempt component against the owning attempt",
    test 2 3 (· == 2)⟩,
  ⟨"_diagnostic.py", "Authorization", "separate", "Reject coincident measurement and verification tokens",
    test ("m","v") ("m","m") (fun t => t.1 != t.2)⟩,
  ⟨"_diagnostic.py", "Outcome", "exclusive", "Rule out a value paired with an undefined reason",
    test (true,false) (true,true) (fun t => t.1 != t.2)⟩,
  ⟨"_diagnostic.py", "DiagnosticRecord", "select", "Resolve a named field at its original history position",
    test ["a","b"] ["b","a"] (fun fields => fields[1]? == some "b")⟩,
  ⟨"_diagnostic.py", "Job", "check", "Reject a repeated execution ID anywhere in a batch",
    test ["m","v","x","y"] ["m","v","x","m"] unique⟩,
  ⟨"_diagnostic_session.py", "Session", "__init__", "Choose whether this scope retains a worker pair",
    test true false id⟩,
  ⟨"_diagnostic_session.py", "Workers", "reserve", "Reject an authorization already consumed by a live worker pair",
    test ["x","y"] ["x","m"] (fun xs => !(xs.contains "m"))⟩,
  ⟨"_entity_probe.py", "Probe", "_guard", "Block a second request on a still pending checker exchange",
    test false true (!·)⟩,
  ⟨"_entity_resolution.py", "EntitySource", "scope", "Look up the source in the same producer output and attempt",
    test ("fit",2) ("fit",3) (· == ("fit",2))⟩,
  ⟨"_entity_resolution.py", "_Table", "packed", "Check original row bytes in column order",
    test [0,128] [128,0] (· == [0,128])⟩,
  ⟨"_entity_resolution.py", "_Index", "read_metric_input", "Require the observed key at the witness row independently of the requested key",
    test [7,13] [13,7] (fun ks => ks[1]? == some 13)⟩,
  ⟨"_entity_resolution.py", "EntityWorker", "resolve", "Resolve the requested key only in the current authenticated index",
    test [13,19] [3,19] (fun ks => ks.contains 13)⟩,
  ⟨"_metric_signature.py", "MetricSignature", "validate_roles", "Reject a positional prefix longer than the declared argument list",
    test 2 3 (fun k => decide (k ≤ 2))⟩,
  ⟨"_packed_diagnostics.py", "Grouping", "__init__", "Use a complement for a strict majority of four observations",
    test 3 2 (fun n => decide (2 < n))⟩,
  ⟨"_portable_energy.py", "_Job", "owners", "Retain both operand arrays and the common scales through a native call",
    test ["left","right","scale"] ["left","right"] (allowed ["left","right","scale"])⟩,
  ⟨"_portable_expression.py", "VectorSub", "_aligned", "Subtract only vectors in the same coordinate order",
    test ["a","b"] ["b","a"] (· == ["a","b"])⟩,
  ⟨"_portable_expression.py", "Dot", "_aligned", "Require identical dot axes even when one axis is a prefix",
    test ["a","b"] ["a"] (· == ["a","b"])⟩,
  ⟨"_portable_gram.py", "Prices", "__post_init__", "Reject negative panel launch prices",
    test (0 : Int) (-1) (fun v => decide (0 ≤ v))⟩,
  ⟨"_portable_gram.py", "Moments", "population_variance", "Decide whether a two-value population with sum four has zero variance",
    test 8 10 (fun s => 2*s == 4*4)⟩,
  ⟨"_portable_gram.py", "_Kernel", "__call__", "Extract individual numerators even when the totals agree",
    test [2,2] [1,3] (fun ns => ns.head? == some 2)⟩,
  ⟨"_portable_gram.py", "Gram", "mean", "Preserve duplicate addresses in the divisor for total six and mean two",
    test 3 2 (fun n => 2*n == 6)⟩,
  ⟨"_portable_gram.py", "Ordered", "evaluate", "Apply the weight at the selected occurrence to its own numerator",
    test [1,2] [2,1] (fun ws => ws[1]? == some 2)⟩,
  ⟨"_portable_planning.py", "Prices", "work", "Charge three coordinates at the dot unit cost before comparing against six",
    test 2 3 (fun price => decide (3 * price ≤ 6))⟩,
  ⟨"_portable_projection.py", "Pin", "from_producer", "Bind the ordered label bytes even if value bytes are unchanged",
    test "labels-A" "labels-B" (exactKey "labels-A")⟩,
  ⟨"_portable_projection.py", "Selection", "tensor", "Distinguish identical tensor labels in different restarts",
    test (1,13) (0,13) (· == (1,13))⟩,
  ⟨"_portable_projection.py", "Projection", "read", "Retrieve the requested member at the second use in original order",
    test [[3],[7]] [[7],[3]] (fun gs => gs[1]? == some [7])⟩,
  ⟨"_portable_radix.py", "Batch", "values", "Apply the common denominator to a numerator of twelve for a target value of three",
    test 4 6 (fun d => 3*d == 12)⟩,
  ⟨"_portable_results.py", "_Session", "binary", "Reuse a private checker only under its pinned identity in this session",
    test ["a"] ["b"] (fun ids => ids.contains "a")⟩,
  ⟨"_portable_run.py", "MetricEvidence", "scalar", "Require a unique field when a scalar is requested without a name",
    test ["a"] ["a","b"] (fun fs => fs.length == 1)⟩,
  ⟨"_portable_trace.py", "Operation", "children", "Reconstruct the original ordered operands of subtraction",
    test [4,9] [9,4] (· == [4,9])⟩,
  ⟨"_portable_trace.py", "Trace", "visits", "Check ordered visits against independent replay even when the roots agree",
    test [0,2,1] [0,1,2] (· == [0,2,1])⟩,
  ⟨"_portable_types.py", "Rational", "_reduced", "Require the unique reduced representation of zero",
    test 1 2 (fun d => Nat.gcd 0 d == 1)⟩,
  ⟨"_portable_types.py", "Expression", "__bool__", "Permit host branching only on concrete truth values",
    test "concrete boolean" "deferred expression" (exactKey "concrete boolean")⟩,
  ⟨"_portable_wide.py", "Dot", "calls", "Charge a second reduction for a split residual above the direct tail limit",
    test 4 3 (fun k => decide (3 < k))⟩,
  ⟨"_workers/diagnostic.py", "_Call", "invoke", "Reuse a previous zero outcome only when the binary64 sign agrees",
    test 0 9223372036854775808 (· == 0)⟩,
  ⟨"metrics.py", "FloatComparator", "validate_tolerance", "Require zero tolerance in exact mode",
    test 0 1 (· == 0)⟩,
  ⟨"metrics.py", "StatefulMetric", "update", "A summing implementation must account for every update before compute",
    test [1,2] [1] (fun xs => xs.sum == 3)⟩,
  ⟨"metrics.py", "MetricHandle", "evaluate", "Reject new positional values when evaluating accumulated state",
    test ([] : List Nat) [2] List.isEmpty⟩,
  ⟨"metrics.py", "MeasurementSink", "append", "Keep two otherwise equal measurements tied to their own training steps",
    test 8 9 (· == 8)⟩
]


def group4 : List Boundary := [
  ⟨"_cloud.py", "ViperCloudProvider", "publish", "Require a positive attempt budget before publishing a revision",
    test 1 0 (fun n => decide (0 < n))⟩,
  ⟨"_graph.py", "RunGraphReader", "_record_file", "Reject a second identity for a previously discovered file of the same size",
    test (64,"a") (64,"b") (· == (64,"a"))⟩,
  ⟨"_offload.py", "PublicationSession", "has_verified_copies", "Require verified backing on every requested target",
    test ["x","y"] ["x"] (allowed ["x","y"])⟩,
  ⟨"_offload.py", "_PublicationWait", "pause", "Stop waiting when the deadline is reached",
    test 9 10 (fun now => decide (now < 10))⟩,
  ⟨"_progress.py", "Reporter", "tick", "With changing detail emit after ten elapsed seconds",
    test 10 9 (fun elapsed => decide (10 ≤ elapsed))⟩,
  ⟨"_source.py", "RunFetcher", "_route", "Route local reads without invoking the cloud service",
    test "local" "remote" (exactKey "local")⟩,
  ⟨"_storage_locks.py", "PayloadLocks", "exclusive", "Deny exclusive cleanup when a reader retains the payload",
    test 0 1 (· == 0)⟩,
  ⟨"_storage_locks.py", "WorkflowReaders", "hold", "Acquire a second reader only for an identity outside the held set",
    test ["a"] ["b"] (fun ids => !(ids.contains "b"))⟩,
  ⟨"_subprocess.py", "Popen", "__init__", "Reject shell execution on the spawn bridge",
    test false true (!·)⟩,
  ⟨"_torch_runtime.py", "TorchRuntime", "select_cuda_device", "Choose ordinal zero only when its model matches the request",
    test ["A","B"] ["B","A"] (fun models => models.head? == some "A")⟩,
  ⟨"_verification/storage.py", "RecordResolver", "resolve", "Memoize decoding under the reference and decoder together",
    test ("r","plan") ("r","result") (· == ("r","plan"))⟩,
  ⟨"_verified_cache.py", "VerifiedObjectCache", "adopt_verified_path", "Reject a different byte count before adoption",
    test 16 17 (· == 16)⟩,
  ⟨"_workers/file_access.py", "StageFileAccessObserver", "require_every_input", "Require every declared input to have a successful read-open",
    test ["train","eval"] ["train"] (allowed ["train","eval"])⟩,
  ⟨"_workers/objects.py", "LiveOutputObjects", "__getitem__", "Observe current output bytes when the metric selects them",
    test [8,1] [8,2] (fun history => history.getLast? == some 1)⟩,
  ⟨"catalog.py", "Catalog", "assertions", "Keep the requested assertion status in the knowledge page",
    test "proposed" "withdrawn" (exactKey "proposed")⟩,
  ⟨"cloud.py", "ViperCloud", "matches_copy_version", "Compare version evidence against the trusted digest for a published copy",
    test "version-a" "version-b" (exactKey "version-a")⟩,
  ⟨"execution/_export.py", "_RecordingFetcher", "observe_snapshot", "Require the referenced member during snapshot capture",
    test ["a","b"] ["b"] (fun paths => paths.contains "a")⟩,
  ⟨"execution/_export.py", "_BundleFetcher", "list_snapshot_files", "Reject a retained member whose storage reference binds another snapshot",
    test ("s","a") ("t","a") (fun r => r.1 == "s")⟩,
  ⟨"execution/_promotion_journal.py", "PublicationJournal", "publish", "Resume publication only with the saved inventory for that source",
    test ["a","b"] ["a","c"] (· == ["a","b"])⟩,
  ⟨"execution/_promotion_transfer.py", "TransferSpace", "check", "Reserve space for the snapshot and its largest file under a ten byte budget",
    test (7,3) (7,4) (fun z => decide (z.1 + z.2 ≤ 10))⟩,
  ⟨"gcs.py", "_DigestWriter", "write", "Accumulate every streamed chunk in the reported byte count",
    test [2,3] [2] (fun sizes => sizes.sum == 5)⟩,
  ⟨"gcs.py", "GcsProvider", "_verified_generation", "Bind verified cloud bytes to an unchanged object generation",
    test ("file",8) ("file",9) (· == ("file",8))⟩,
  ⟨"http.py", "_BorrowedTransport", "handle_request", "Forward requests through the stage pool while retaining closure authority at the stage",
    test "stage owned" "request owned" (exactKey "stage owned")⟩,
  ⟨"huggingface.py", "HuggingFaceProvider", "recover_publication", "Require the previous head in the observed commit history after an interrupted publish",
    test ["now","old"] ["now","other"] (fun xs => xs.contains "old")⟩,
  ⟨"journal.py", "DurableJournal", "latest", "Recover the latest complete entry in journal order",
    test ["start","end"] ["start"] (fun xs => xs.getLast? == some "end")⟩,
  ⟨"knowledge.py", "KnowledgeStore", "_previous", "Extend the saved manifest when a previous head exists",
    test true false id⟩,
  ⟨"ontology.py", "Records", "transaction", "Expose staged changes to the next transaction only after a successful write",
    test (true,true) (true,false) (fun t => t.1 && t.2)⟩,
  ⟨"storage.py", "ArtifactStore", "_matches_committed_version", "Require a committed digest before trusting a discovered remote copy",
    test true false id⟩,
  ⟨"verification.py", "_ProofWalk", "walk", "Reject reentry on an active owner even with an available proof",
    test true false (fun a => match finish a (some 3) none with | (.cycle,_) => false | _ => true)⟩,
  ⟨"verification.py", "VerificationSession", "verify_producer", "Keep structural producer proofs separate from execution results",
    test "structural proof" "execution proof" (exactKey "structural proof")⟩,
  ⟨"workspace.py", "RunWorkspaceLock", "acquire", "Prevent simultaneous run ownership across different attempts",
    test false true (!·)⟩,
  ⟨"workspace.py", "AttemptWorkspace", "resolve", "Reject a resolved path outside this attempt even if its name matches",
    test ["attempt-1","logs"] ["attempt-2","logs"] (fun parts => parts.head? == some "attempt-1")⟩
]


/-- Compiler and API additions retain a separate, ordered inventory. The original
four cohorts keep their own decision coverage and their original digest. -/
def compiler : List Boundary := [
  ⟨"_verification/metrics.py", "_BenchmarkMeasurement", "passed", "Reject a failed recomputation even when the benchmark values match",
    test true false id⟩,
  ⟨"_verification/attempt.py", "_StageSnapshot", "stage_id", "Reject a captured input from a different stage in the same snapshot",
    test "train" "other" (fun stage => "inputs/" ++ stage ++ "/dataset.bin" == "inputs/train/dataset.bin")⟩,
  ⟨"authoring.py", "_Resolved", "@base", "Require concrete values in the default configuration phase",
    test "resolved" "draft" (· == "resolved")⟩,
  ⟨"authoring.py", "Draft", "@marker", "Permit a factor binding only in a draft configuration",
    test "draft" "resolved" (· == "draft")⟩,
  ⟨"authoring.py", "Factor", "select", "Select the value bound to a named level independently of level order",
    test [("wide",256),("narrow",64)] [("wide",64),("narrow",256)]
      (fun levels => levels.lookup "wide" == some 256)⟩,
  ⟨"authoring.py", "_ParamSchema", "__get_pydantic_core_schema__", "Reject an invalid level before any cell is selected",
    test [64,128] [64,0] (fun widths => widths.all (· > 0))⟩,
  ⟨"authoring.py", "Param", "__class_getitem__", "Carry the declared value type into validation of a factor binding",
    test "bool" "int" (· == "bool")⟩,
  ⟨"authoring.py", "FactorConfig", "factors", "Count a shared factor once and distinct factors independently",
    test ["width","width"] ["width","depth"] (fun ids => ids.eraseDups.length == 1)⟩,
  ⟨"_cli_render.py", "CliFormatter", "page", "Offer a continuation only when another page is available",
    test "cursor" "" (fun cursor => !cursor.isEmpty)⟩,
  ⟨"publication.py", "MetricCitation", "definition", "Require a metric definition rather than an unrelated producer",
    test "metric" "train" (· == "metric")⟩,
  ⟨"publication.py", "ResultCitation", "field", "Select the cited field of a result with multiple measurements",
    test "hold" "tune" (exactKey "hold")⟩,
  ⟨"runs.py", "ExternalRun", "evidence", "Reject duplicate paths in the retained evidence",
    test ["trial.log","scores.json"] ["trial.log","trial.log"] unique⟩,
  ⟨"catalog.py", "CatalogScanResult", "unregistered", "Identify a local terminal missing matching snapshot inventory even when no new sources were indexed",
    test (["run/resolved.yaml"] : List String) [] (fun paths => decide (!paths.isEmpty))⟩,
  ⟨"catalog.py", "CatalogResult", "outputs", "Distinguish a run with a recorded output from one without an output",
    test (["output"] : List String) [] (fun paths => !paths.isEmpty)⟩,
  ⟨"api.py", "_Operation", "__call__", "Unwrap a single response payload for Python while preserving a structured success",
    test "Response" "RunCompletion" (· == "Response")⟩,
  ⟨"_array_formula.py", "_Formula", "_axis", "Reject elementwise operations on reordered coordinate axes",
    test ["x","y"] ["y","x"] (· == ["x","y"])⟩,
  ⟨"_batch_publication.py", "Publication", "verification", "Bind a summary to the verification of its own batch",
    test "batch-A" "batch-B" (· == "batch-A")⟩,
  ⟨"_metric_access.py", "MetricAccess", "exact", "Require authenticated exact evidence before exposing a rational value",
    test "certified" "native" (· == "certified")⟩,
  ⟨"_metric_access.py", "VerificationAccess", "subject", "Resolve the occurrence selected by the verification",
    test "first" "second" (· == "first")⟩,
  ⟨"_metric_call.py", "WorkerTrace", "visits", "Distinguish repeated evaluation from a single shared evaluation",
    test [1,1] [1,2] (fun counts => counts.all (· == 1))⟩,
  ⟨"_metric_call.py", "_Preview", "eligible", "Expose the eligibility decision before evaluation",
    test true false id⟩,
  ⟨"_metric_call.py", "_Rows", "_group", "Bind equal row bytes to the original selection within their source",
    test [0,1] [0,2] (· == [0,1])⟩,
  ⟨"_metric_numpy.py", "CheckerUnavailable", "@exception", "A missing required checker stops exact evaluation",
    test "available" "unavailable" (· == "available")⟩,
  ⟨"_modules.py", "_SourceLoader", "get_code", "Use current source bytes after a same-length edit at the same timestamp",
    test "x+1" "x-1" (· == "x+1")⟩,
  ⟨"_modules.py", "_WorkspaceImports", "find_spec", "Confine the source loader to modules in the selected workspace",
    test ["workspace","module"] ["other","module"] (fun parts => parts.head? == some "workspace")⟩,
  ⟨"artifact_values.py", "ReadInputs", "__getitem__", "Resolve the file belonging to the named input",
    test [("x",1)] [("x",2)] (fun args => args.lookup "x" == some 1)⟩,
  ⟨"artifact_values.py", "Readable", "read_text", "Use the declared decoding for the same bytes",
    test "utf-8" "latin-1" (· == "utf-8")⟩,
  ⟨"artifact_values.py", "_Reader", "open", "Require a scoped opener before reading the selected payload",
    test true false id⟩,
  ⟨"metrics.py", "_StageRecording", "position", "Preserve distinct occurrences when identical values share an epoch and step",
    test 0 1 (· == 0)⟩,
  ⟨"stages.py", "_StageMetrics", "__getitem__", "Reject a different callable registered under an equal metric ID",
    test ("loss",1) ("loss",2) (fun binding => binding.2 == 1)⟩,
  ⟨"_metric_call.py", "NativeObservation", "reason", "Distinguish an unsupported operator from an unsupported shape",
    test "unsupported_operation" "unsupported_shape" (· == "unsupported_operation")⟩,
  ⟨"_metric_call.py", "Arithmetic", "executions", "Require two different worker execution IDs",
    test ["m","v"] ["m","m"] (fun xs => xs.eraseDups.length == 2)⟩,
  ⟨"_metric_call.py", "PortableObservation", "receipt", "Check the claimed receipt against the recomputed checksum",
    test "matching" "changed" (· == "matching")⟩,
  ⟨"_metric_call.py", "Group", "rows", "Preserve selected row order under an unchanged file identity",
    test [3,1] [1,3] (fun xs => xs.head? == some 3)⟩,
  ⟨"_metric_call.py", "BoundPlan", "digest", "Reject a stale request when the callable is unchanged",
    test "current" "stale" (· == "current")⟩,
  ⟨"_metric_call.py", "Result", "fields", "Allow scalar extraction only from a single field",
    test ["a"] ["a","b"] (fun xs => xs.length == 1)⟩,
  ⟨"_metric_numpy.py", "_Request", "names", "Check the order of bindings against the callable parameters",
    test ["x","y"] ["y","x"] (· == ["x","y"])⟩,
  ⟨"_metric_numpy.py", "Admission", "fingerprint", "Match the admitted capture to the requested plan",
    test "admitted" "changed" (· == "admitted")⟩,
  ⟨"_metric_numpy.py", "_Job", "mode", "Choose sharing or independent occurrence evaluation",
    test "shared" "reference" (· == "shared")⟩,
  ⟨"_metric_numpy.py", "_Reply", "trace", "Bind a reply to the current worker execution",
    test "current" "previous" (· == "current")⟩,
  ⟨"_metric_numpy.py", "_Call", "program", "Require the second use of a repeated operand in the checked request",
    test [0,0] [0] (· == [0,0])⟩,
  ⟨"_metric_signature.py", "ArraySignature", "positional_only", "Determine whether the first argument can be supplied by keyword",
    test 0 1 (· == 0)⟩,
  ⟨"_portable_columns.py", "Column", "denominator", "Require a positive integral denominator for every prepared column",
    test 1 0 (· > 0)⟩,
  ⟨"_portable_columns.py", "Exact", "numerators", "Keep an exact residual visible after cancellation",
    test [1] [0] (fun xs => xs.head? == some 0)⟩,
  ⟨"_portable_columns.py", "Program", "output", "Select binary32 rounding versus the exact fraction",
    test "binary32" "exact" (· == "binary32")⟩,
  ⟨"_portable_columns.py", "_Node", "width", "Preserve the number of terms in a reduction",
    test 2 1 (· == 2)⟩,
  ⟨"_portable_columns.py", "_Ratio", "d", "Reject a zero divisor before simplifying the numerator",
    test 1 0 (· == 0)⟩,
  ⟨"_portable_columns.py", "_Builder", "require", "Retain a nested domain obligation even with a zero multiplier",
    test [1,0] [1] (fun ds => ds.contains 0)⟩,
  ⟨"_portable_numpy.py", "Unsupported", "@exception", "Only a recognized static unsupported case can choose native execution",
    test "unsupported" "fault" (· == "unsupported")⟩,
  ⟨"_portable_numpy.py", "Ref", "slot", "Select the original variable in a subtraction",
    test 0 1 (· == 0)⟩,
  ⟨"_portable_numpy.py", "Call", "args", "Preserve order when subtracting the two operands",
    test [0,1] [1,0] (· == [0,1])⟩,
  ⟨"_portable_numpy.py", "Event", "shape", "Check that a requested reduction actually returned a scalar",
    test ([] : List Nat) [1] (fun xs => xs.isEmpty)⟩,
  ⟨"_portable_numpy.py", "Observed", "eager", "Reject eager execution during symbolic capture",
    test 0 1 (· == 0)⟩,
  ⟨"_portable_numpy.py", "Capture", "outputs", "Preserve user field order after tracing",
    test ["b","a"] ["a","b"] (· == ["b","a"])⟩,
  ⟨"_portable_numpy.py", "_Array", "__array_ufunc__", "Distinguish multiplication from an unsupported transcendental",
    test "multiply" "log" (· == "multiply")⟩,
  ⟨"_portable_rational_graph.py", "_Row", "axis", "Reject a coordinate swap even when the stored cells agree",
    test ["p","q"] ["q","p"] (· == ["p","q"])⟩,
  ⟨"_portable_rational_graph.py", "_Series", "items", "Reject an out-of-range index into an empty series",
    test [0] [] (fun xs => xs.length > 0)⟩,
  ⟨"_portable_rational_graph.py", "Graph", "occurrences", "Keep both paths when an expression shares one node",
    test [0,1] [0] (fun xs => xs.length == 2)⟩,
  ⟨"_portable_rational_replay.py", "Request", "backend", "An explicit device request forbids a host-only plan",
    test "gpu" "gpu-or-host" (· == "gpu")⟩,
  ⟨"_portable_rational_replay.py", "Files", "binary", "Select the approved checker executable",
    test "approved" "replacement" (· == "approved")⟩,
  ⟨"_portable_rational_replay.py", "_Job", "purpose", "Separate a measurement from its independent verification",
    test "measurement" "verification" (· == "measurement")⟩,
  ⟨"_portable_rational_replay.py", "Result", "negative", "Preserve the sign of a value rounded to zero",
    test true false id⟩,
  ⟨"_portable_rational_replay.py", "_Reply", "execution", "Reject reuse of the other worker's reply",
    test "verify" "measure" (· == "verify")⟩,
  ⟨"_portable_rational_replay.py", "Record", "verification", "Require the independently verified word to equal the measured word",
    test 5 6 (· == 5)⟩,
  ⟨"_portable_screen.py", "Attempt", "rows", "Retry exactly the ordered ambiguous row positions",
    test [128] [0] (· == [128])⟩,
  ⟨"_portable_screen.py", "Device", "allow_cpu", "Check authority for exact refinement of an inconclusive proposal",
    test true false id⟩,
  ⟨"_portable_screen.py", "Witness", "propose", "Reject reversed endpoints before refinement",
    test [1,2] [2,1] (fun xs => xs == [1,2])⟩,
  ⟨"_portable_tensors.py", "SymbolicOnly", "__torch_dispatch__", "Reject tensor arithmetic during the symbolic probe",
    test 0 1 (· == 0)⟩,
  ⟨"_portable_trace.py", "Rewrite", "checks", "Preserve original guard visits when factoring a dot product",
    test [0,1,0,2] [0,1,0,1] (· == [0,1,0,2])⟩,
  ⟨"_portable_trace.py", "Selection", "winner", "Keep the selected occurrence when two plan costs tie",
    test 0 1 (· == 0)⟩,
  ⟨"_metric_call.py", "SpecificationObservation", "exact", "Keep distinct exact ratios even when their rounded words agree",
    test "1/1" "9007199254740993/9007199254740992" (· == "1/1")⟩,
  ⟨"_metric_numpy.py", "_RationalCall", "invocation", "Bind identical scalar inputs to distinct worker invocations",
    test "first" "second" (· == "first")⟩,
  ⟨"_metric_numpy.py", "_RationalReply", "job", "Reject a reply copied from another rational evaluation",
    test "expected" "other" (· == "expected")⟩,
  ⟨"_metric_signature.py", "SpecificationBinding", "plan", "Reject a changed compiled plan under the same Lean definition",
    test "bound" "changed" (· == "bound")⟩,
  ⟨"_rate_compiler.py", "RatePlan", "columns", "Replay both masks in input order even when their lengths agree",
    test [0,1] [1,0] (· == [0,1])⟩,
  ⟨"_rational_spec.py", "RationalPlan", "packet", "Preserve a denominator guard when a quotient simplifies to one",
    test "x/x" "1" (· == "x/x")⟩,
  ⟨"publication.py", "_Claim", "result", "Reject a different result reference with identical displayed numbers",
    test "expected" "other" (· == "expected")⟩,
  ⟨"publication.py", "Paper", "bind", "Keep a macro bound to its chosen field even when two fields display the same value",
    test ["Retention","retention","50%"] ["Retention","exclusion","50%"] (fun xs => xs[1]? == some "retention")⟩,
  ⟨"specifications.py", "BooleanRates", "definition", "Select the intended rate declaration in a module with several definitions",
    test "QC.retain" "QC.exclude" (· == "QC.retain")⟩,
  ⟨"specifications.py", "_Contract", "tables", "Detect disagreement on a single Boolean input combination",
    test [0,0,1,1] [0,1,1,1] (· == [0,0,1,1])⟩,
  ⟨"specifications.py", "RationalSpec", "inputs", "Preserve operand order for noncommutative expressions",
    test ["x","y"] ["y","x"] (· == ["x","y"])⟩,
  ⟨"_methods.py", "Computation", "sha256", "Reject a changed implementation of a registered computation",
    test "pinned" "changed" (· == "pinned")⟩,
  ⟨"_result.py", "Clustering", "assignments", "Recover the assigned cluster for each input in order",
    test [0,1] [1,0] (· == [0,1])⟩,
  ⟨"_result.py", "Bounded", "upper", "Require the entire certified interval to lie below the threshold",
    test 1 2 (· < 2)⟩,
  ⟨"_result.py", "Selected", "ref", "Retain the producing result when two selections agree in value",
    test "first" "second" (· == "first")⟩,
  ⟨"_metric_numpy.py", "_RegisteredCall", "name", "Select the intended registered method for the same input packet",
    test "mse" "silhouette" (· == "mse")⟩,
  ⟨"_metric_numpy.py", "_RegisteredReply", "job", "Reject a registered service reply from another invocation",
    test "expected" "other" (· == "expected")⟩,
  ⟨"_registered.py", "RegisteredPlan", "identity", "Bind a registered evaluator to the selected implementation",
    test "expected" "changed" (· == "expected")⟩
]

theorem compiler_inventory : compiler.map Runtime.key = Reduction.compiler := by
  decide +kernel

/-- Distinguishing inputs for cache reuse, publication recovery and workspace save. -/
def storageDecisions : List Boundary := [
  ⟨"_gcp_hf_migration.py", "Rate", "high_per_gib", "Keep the transfer estimate within the reviewed upper rate",
    test 2 4 (fun rate => decide (rate * 3 ≤ 9))⟩,
  ⟨"_gcp_hf_migration.py", "Generation", "generation", "Reject replacement bytes at the same object name",
    test 7 8 (· == 7)⟩,
  ⟨"_gcp_hf_migration.py", "Scope", "public_runs", "Restrict publication to the explicitly selected runs",
    test ["a","b"] ["a"] (·.contains "b")⟩,
  ⟨"_gcp_hf_migration.py", "Graph", "snapshots", "Require the registered inventory of every dependency",
    test ["run","input"] ["run"] (·.contains "input")⟩,
  ⟨"_gcp_hf_migration.py", "Plan", "graphs", "Preserve the approved canary before copying the remaining graphs",
    test ["a","b"] ["b","a"] (fun xs => xs.head? == some "a")⟩,
  ⟨"_gcp_hf_migration.py", "ParityRun", "mapping", "Require each cold parity replay to match its pinned rollout mapping",
    test "pinned" "changed" (exactKey "pinned")⟩,
  ⟨"_gcp_hf_migration.py", "Rollout", "plan_digest", "Bind the verified rollout to its reviewed plan",
    test "approved" "other" (exactKey "approved")⟩,
  ⟨"_gcp_hf_migration.py", "_LocalReader", "read", "Verify the restored graph without a remote fallback",
    test ["local"] ["remote"] (·.contains "local")⟩,
  ⟨"_cloud.py", "MissingGcsPayload", "@exception", "Restage missing payloads only on a recoverable miss",
    test "missing" "corrupt" (· == "missing")⟩,
  ⟨"_generation_cache.py", "GenerationProof", "matches", "Reuse a proof only for the observed generation",
    test 7 8 (· == 7)⟩,
  ⟨"_ontology_cloud.py", "Coverage", "bindings", "Reject a conflicting digest for an existing binding",
    test "previous" "changed" (· == "previous")⟩,
  ⟨"_ontology_pack.py", "PackIndex", "payload", "Authenticate the address of the indexed pack",
    test "expected" "other" (· == "expected")⟩,
  ⟨"_workspace_save.py", "SaveResult", "status", "Report whether workspace publication completed",
    test "complete" "incomplete" (· == "complete")⟩,
  ⟨"_workspace_save.py", "WorkspaceStatus", "unsaved", "Identify resident snapshots still awaiting publication",
    test 0 1 (· == 0)⟩,
  ⟨"_workspace_save.py", "_SavePlan", "pending", "Wait for an existing operation before finalizing save",
    test 1 0 (· != 0)⟩,
  ⟨"_benchmark_store.py", "PromotionDurabilityError", "@exception", "Reconcile a visible selection before retrying a failed sync",
    test "installed" "unchanged" (exactKey "installed")⟩,
  ⟨"_benchmark_store.py", "Settings", "current", "Resolve the configured filename for the default selection",
    test "current.json" "best.json" (· == "current.json")⟩,
  ⟨"_benchmark_store.py", "Store", "head", "Keep the default head separate from named selections",
    test "current" "alternate" (fun s => (if s == "current" then "current.json" else "selections/" ++ s ++ ".json") == "current.json")⟩,
  ⟨"benchmarks.py", "Member", "run_id", "Reject a duplicate run even when distinct receipts were supplied",
    test ["run1","run2"] ["run1","run1"] unique⟩,
  ⟨"benchmarks.py", "Result", "members", "Retain distinct contributing runs even when their means agree",
    test ["run1","run2"] ["run1","run3"] (fun runs => runs.contains "run2")⟩,
  ⟨"benchmarks.py", "Promotion", "previous", "Recover the preceding selection after a repeated pin",
    test "event1" "event2" (exactKey "event1")⟩,
  ⟨"benchmarks.py", "_Audit", "published", "Reject a specification that differs from the verified receipt",
    test "expected" "changed" (exactKey "expected")⟩
]

def boundaries : List Boundary :=
  group1 ++ group2 ++ group3 ++ group4 ++ compiler ++ storageDecisions

def linked (b : Boundary) (path : String) (d : Declaration) : Bool :=
  Runtime.key b == (path,d.name) &&
    ((fields d).contains b.slot || d.methods.contains b.slot ||
      (b.slot == "@exception" && d.concept == .failure && !d.bases.isEmpty) ||
      (b.slot == "@base" && !d.bases.isEmpty) ||
      -- An empty phase marker carries only its nominal identity.
      (b.slot == "@marker" && d.concept == .value && d.bases.isEmpty &&
        (fields d).isEmpty && d.methods.isEmpty))

def accepts (lib : List Mapping.Module) : Bool :=
  (boundaries.map Runtime.key).eraseDups.length == boundaries.length &&
  boundaries.all fun b => lib.any fun m => m.declarations.any (linked b m.path)

/-- The linkage checker rules out orphan, repeated and misspelled witnesses.
The generator additionally checks coverage of the frozen source cohort. -/
theorem coverage {lib : List Mapping.Module} (h : accepts lib = true) :
    ∀ b ∈ boundaries, (∃ m ∈ lib, ∃ d ∈ m.declarations, linked b m.path d = true) ∧
    ∀ {Code : Type} (enc : b.contrast.Input → Code),
      Minimal.Sufficient b.contrast.observe enc →
      enc b.contrast.first ≠ enc b.contrast.second := by
  simp only [accepts,Bool.and_eq_true,List.all_eq_true,List.any_eq_true] at h
  intro b hb
  exact ⟨h.2 b hb, (justified b).2⟩

def witnesses : List (Array Json) := boundaries.map fun b =>
  let c := b.contrast
  #[toJson b.path, toJson b.record, toJson b.slot, toJson b.consumer,
    toJson (c.display c.first), toJson (c.display c.second),
    toJson (c.observe c.first), toJson (c.observe c.second)]

end Ontology.Behavior
