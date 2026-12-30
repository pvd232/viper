import Ontology.Mapping

/-!
Each entry isolates an observable decision at a boundary. The two inputs
are the relevant projection of possible records, with all other arguments
of that decision fixed. Necessity concerns information and the consuming
operation. Products can be reassociated and implementations can share code.
-/
namespace Ontology.Runtime
open Mapping Lean

/-- Two inputs to the same typed observation must give different decisions. -/
structure Contrast where
  Input : Type
  first : Input
  second : Input
  observe : Input → Bool
  display : Input → String
  separates : observe first ≠ observe second

def test {α : Type} [ToJson α] (a b : α) (use : α → Bool)
    (distinct : use a ≠ use b := by decide) : Contrast :=
  ⟨α, a, b, use, fun x => (toJson x).compress, distinct⟩

/-- Any encoding sufficient for this consumer must separate its two inputs,
even with an arbitrary fixed remainder of the application in scope. -/
theorem necessary (c : Contrast) {Other Wire : Type} (rest : Other)
    (encode : Other → c.Input → Wire) (read : Wire → Bool)
    (sound : ∀ x, read (encode rest x) = c.observe x) :
    encode rest c.first ≠ encode rest c.second := by
  intro same
  apply c.separates
  rw [← sound, ← sound, same]

theorem cannot_erase (c : Contrast) {Other : Type} (rest : Other) :
    ¬ ∃ read : Other → Bool, ∀ x, read rest = c.observe x := by
  rintro ⟨read, h⟩
  exact necessary c rest (fun r _ => r) read h rfl

/-- The CPU cases and NumPy reading have one possible payload each. -/
theorem singleton_erasure {α : Type} [Subsingleton α] (fixed : α)
    {β : Type} (x : Sum α β) :
    Sum.map (fun _ : Unit => fixed) id (Sum.map (fun _ => ()) id x) = x := by
  cases x with
  | inl a => exact congrArg Sum.inl (Subsingleton.elim fixed a)
  | inr b => rfl

/-- A different backend has to remain detectable after removing the wrappers. -/
def matchesBackend (request : Option (String × Nat)) (devices : Option (List String)) : Bool :=
  match request, devices with
  | none, none => true
  | some (model, count), some found =>
    found.length == count && found.all (fun name => name == model)
  | _, _ => false

theorem backend_distinction :
    matchesBackend none none ∧ ¬ matchesBackend none (some ["L4"]) ∧
    ¬ matchesBackend (some ("L4", 1)) none ∧
    ¬ matchesBackend (some ("L4", 1)) (some ["A100"]) := by decide

/-- Conflicts, violation codes and health are functions of installations.
Discarding those outputs loses no decision for coherent diagnoses. -/
theorem derived_diagnosis {Inst Conflict Violation : Type}
    (group : List Inst → List Conflict)
    (violations : List Inst → List Conflict → List Violation)
    (rows : List Inst) (c : List Conflict) (v : List Violation) (healthy : Bool)
    (hc : c = group rows) (hv : v = violations rows c) (hh : healthy = v.isEmpty) :
    (c, v, healthy) = (group rows, violations rows (group rows),
      (violations rows (group rows)).isEmpty) := by
  subst c v healthy
  rfl

theorem autocast_erasure {DType : Type} (dtype : Option DType) (enabled : Bool)
    (consistent : enabled = dtype.isSome) :
    (dtype.isSome, dtype) = (enabled, dtype) := by rw [consistent]

/-- The two nesting boundaries are bijective, including the buffered word. -/
theorem pcg_roundtrip {S I Flag Word : Type} (raw : (S × I) × Flag × Word) :
    let flat := (raw.1.1, raw.1.2, raw.2.1, raw.2.2)
    ((flat.1, flat.2.1), flat.2.2) = raw := rfl

theorem checkpoint_roundtrip {P G L Rest : Type} (raw : P × (G × Option L) × Rest) :
    let flat := (raw.1, raw.2.1.1, raw.2.1.2, raw.2.2)
    (flat.1, (flat.2.1, flat.2.2.1), flat.2.2.2) = raw := rfl

/-- An input path has already been checked. Reuse and dependency resolution
are functions of the input name and authenticated artifact. -/
theorem binding_erasure {Path Name Artifact Answer : Type}
    (read : Name → Artifact → Answer) (name : Name)
    (binding : Path × Artifact) (renamed : Path) :
    read name binding.2 = read name (renamed, binding.2).2 := rfl

theorem structure_projection {Structure Payload : Type} (s : Structure)
    (a b : Payload) (different : a ≠ b) :
    (s, a).1 = (s, b).1 ∧ (s, a) ≠ (s, b) :=
  ⟨rfl, fun h => different (congrArg Prod.snd h)⟩

/-- Reuse has a single stage selector, checked against the target. -/
theorem reuse_stage_id {Key Stage : Type} (select : Key → Stage)
    (key : Key) (stage : Stage) (consistent : stage = select key) :
    (select key, key) = (stage, key) := by rw [consistent]

/-- The caller can authenticate the exact bytes captured by the publisher
without serializing the same result a second time. -/
theorem reuse_reference {Value Bytes Snapshot Ref : Type} (serialize : Value → Bytes)
    (capture : Bytes → Snapshot) (cite : Snapshot → Bytes → Ref) (value : Value) :
    (let bytes := serialize value
     (cite (capture bytes) bytes, value)) =
    (cite (capture (serialize value)) (serialize value), value) := rfl

/-- With the other bundle members in place, can this member
    be reused directly?

    Absolute paths are represented by normalized components.
    The declared member path is relative to the bundle root. -/
private def canReuseMember
    (root candidate relative localPath : List String) : Bool :=
  root.isPrefixOf candidate &&
    localPath == candidate ++ relative


structure Boundary where
  path : String
  record : String
  slot : String
  consumer : String
  contrast : Contrast

/-- Projected inputs are values at the named boundary. For compound slots
the question specifies which part of the slot is visible to the consumer. -/
def boundaries : List Boundary := [
  ⟨"runtime.py", "GCEProvisioningRef", "kind", "Resolve an image name in the boot image namespace",
    test "boot_image" "machine_image" (· == "boot_image")⟩,
  ⟨"runtime.py", "PythonDistributionObservation", "root", "Locate the installed distribution at the interpreter root",
    test "/venv" "/system" (· == "/venv")⟩,
  ⟨"runtime.py", "PythonEnvironmentDiagnosis", "distributions", "Detect conflicting versions of one normalized package",
    test ["1", "2"] ["1", "1"] (fun xs => decide (xs.eraseDups.length > 1))⟩,
  ⟨"runtime.py", "PythonEnvironmentError", "__init__", "Handle an ambiguous interpreter as a diagnosed failure",
    test "ambiguous" "unrelated" (· == "ambiguous")⟩,
  ⟨"runtime.py", "CUDAComputeSpec", "count", "Can one observed L4 satisfy the request",
    test 1 2 (fun n => matchesBackend (some ("L4", n)) (some ["L4"]))⟩,
  ⟨"runtime.py", "NumPyRandomnessSpec", "capture_legacy_global", "Initialize the global MT19937 stream alongside named generators",
    test true false id⟩,
  ⟨"runtime.py", "TorchDeterminismSpec", "deterministic_warn_only", "Raise on an unsupported deterministic operation",
    test false true (!·)⟩,
  ⟨"runtime.py", "TorchPrecisionSpec", "autocast_dtype", "Enter a mixed precision region",
    test (some "bfloat16") none Option.isSome⟩,
  ⟨"runtime.py", "ParallelismSpec", "torch_interop_threads", "Match a worker with one inter-op thread",
    test 1 2 (· == 1)⟩,
  ⟨"runtime.py", "ReproducibilitySpec", "jax_keys", "Initialize an explicit JAX key in a Torch run",
    test ["sampling"] [] (·.contains "sampling")⟩,
  ⟨"runtime.py", "NumPyReproducibilitySpec", "threads", "Require one BLAS thread in a NumPy worker",
    test 1 4 (fun n => toString n == "1")⟩,
  ⟨"runtime.py", "JaxReproducibilitySpec", "enable_x64", "Enable double precision in JAX before compilation",
    test true false id⟩,
  ⟨"runtime.py", "GeneratorInitializationReceipt", "seed", "Match the planned seed for this generator",
    test 7 8 (· == 7)⟩,
  ⟨"runtime.py", "PythonEnvSpec", "distributions", "Match the planned NumPy version",
    test [("numpy", "2.5.5")] [("numpy", "2.5.4")] (·.contains ("numpy", "2.5.5"))⟩,
  ⟨"runtime.py", "GCEEnvironment", "machine_type", "Match the provisioned machine type",
    test "n2-standard-2" "n2-standard-4" (· == "n2-standard-2")⟩,
  ⟨"runtime.py", "LocalEnvironment", "compute", "Select a local CPU worker with a fixed lock",
    test (none : Option (String × Nat)) (some ("L4", 1)) (matchesBackend · none)⟩,
  ⟨"runtime.py", "TorchCUDAControls", "nvidia_tf32_override", "Detect an external override disabling TF32",
    test (some "0") none (· == some "0")⟩,
  ⟨"runtime.py", "RuntimeControlsReceipt", "autocast_enabled", "Compare actual autocast mode with a disabled request",
    test false true (!·)⟩,
  ⟨"runtime.py", "JaxRuntimeControlsReceipt", "random_seed_offset", "Reject a nonzero JAX seed offset at invocation",
    test 0 1 (· == 0)⟩,
  ⟨"runtime.py", "ProcessStartupReceipt", "env", "Check the child process hash seed",
    test [("PYTHONHASHSEED", "7")] [("PYTHONHASHSEED", "8")] (·.contains ("PYTHONHASHSEED", "7"))⟩,
  ⟨"runtime.py", "GCEHostContext", "zone", "Locate an observed machine in the requested audit zone",
    test "asia-east1-a" "asia-east1-b" (· == "asia-east1-a")⟩,
  ⟨"runtime.py", "LocalHostContext", "operating_system", "Identify a local Linux host",
    test "Linux" "Darwin" (· == "Linux")⟩,
  ⟨"runtime.py", "CPUContext", "instruction_features", "Determine availability of AVX2 at dispatch",
    test ["avx", "avx2"] ["avx"] (·.contains "avx2")⟩,
  ⟨"runtime.py", "CUDADeviceContext", "ordinal", "Detect a repeated device ordinal when appending to device zero",
    test 1 0 (fun n => !( [0].contains n))⟩,
  ⟨"runtime.py", "CUDABackendContext", "gpu_devices", "Check observed device multiplicity for a two-device request",
    test ["L4", "L4"] ["L4"] (fun xs => matchesBackend (some ("L4", 2)) (some xs))⟩,
  ⟨"runtime.py", "NativeLibraryContext", "version", "Compare BLAS builds independently of thread count",
    test "0.3.28" "0.3.29" (· == "0.3.28")⟩,
  ⟨"runtime.py", "NativeThreadPoolContext", "threads", "Identify oversubscription at a fixed BLAS version",
    test 4 1 (fun n => decide (n > 1))⟩,
  ⟨"runtime.py", "NumericalRuntimeContext", "numpy_version", "Verify the imported NumPy build against the package lock",
    test "2.5.5" "2.5.4" (· == "2.5.5")⟩,
  ⟨"runtime.py", "ExecutionContext", "backend", "Compare the observed backend with a CPU request",
    test (none : Option (List String)) (some ["L4"]) (matchesBackend none)⟩,
  ⟨"runtime.py", "RuntimeInitialization", "numpy_generators", "Bind a live generator for a stage parameter",
    test ["training"] [] (·.contains "training")⟩,
  ⟨"randomness.py", "PythonRNGState", "gaussian_cache", "Return a cached Python Gaussian without advancing the stream",
    test (some 0) none Option.isSome⟩,
  ⟨"randomness.py", "PCG64GeneratorState", "uinteger", "Read the buffered low bit with a pending 32-bit draw",
    test 7 8 (fun n => n % 2 == 1)⟩,
  ⟨"randomness.py", "LegacyNumPyRNGState", "position", "Twist the MT19937 array before the next draw",
    test 624 623 (· == 624)⟩,
  ⟨"randomness.py", "JaxKeyState", "implementation", "Restore a four-word key under the requested RBG algorithm",
    test "rbg" "unsafe_rbg" (· == "rbg")⟩,
  ⟨"randomness.py", "MainProcessRNGState", "numpy_generators", "Check the complete set of named checkpoint streams",
    test ["training"] ["training", "sampling"] (· == ["training"])⟩,
  ⟨"evidence.py", "VerificationError", "raise", "Route invalid evidence separately from an unrelated value error",
    test "invalid_evidence" "unrelated" (· == "invalid_evidence")⟩,
  ⟨"evidence.py", "VerificationPolicy", "trusted_source_repositories", "Permit execution for the canonical source repository",
    test ["example/model"] [] (·.contains "example/model")⟩,
  ⟨"evidence.py", "MetricExecutionReceipt", "purpose", "Admit only a production worker in the measurement position",
    test "measurement" "verification" (· == "measurement")⟩,
  ⟨"evidence.py", "MetricVerificationReceipt", "recomputation", "Compare an independent result to zero under exact equality",
    test 0 1 (· == 0)⟩,
  ⟨"evidence.py", "VerifiedSnapshotFile", "local_path",
  "Reuse a bundle only when its last member is in place under the workspace root",
  test
    ["project", "model", "weights.bin"]
    ["project", "cache", "weights.bin"]
    (canReuseMember ["project"] ["project", "model"] ["weights.bin"])⟩,
  ⟨"evidence.py", "VerifiedArtifact", "data_role", "Match a training dependency on identical bytes",
    test "train" "test" (· == "train")⟩,
  ⟨"evidence.py", "VerifiedRunPlan", "stages", "Resolve a planned stage before any attempt",
    test ["train"] ["evaluate"] (·.contains "train")⟩,
  ⟨"evidence.py", "VerifiedProducerRun", "resolved_stages", "Resolve a completed producer in a run with two planned stages",
    test ["train", "evaluate"] ["evaluate"] (·.contains "train")⟩,
  ⟨"evidence.py", "VerifiedRunResult", "measurements", "Locate the measured loss after payload verification",
    test ["loss"] [] (·.contains "loss")⟩,
  ⟨"evidence.py", "VerifiedBenchmarkResult", "confirmation_measurements", "Compare the independent confirmation with a primary value of seven",
    test [7] [8] (· == [7])⟩,
  ⟨"reuse.py", "ReuseFileIdentity", "relative_path", "Distinguish bundle membership from a single unnamed blob",
    test (some "weights.bin") none Option.isSome⟩,
  ⟨"reuse.py", "ReuseInputIdentity", "input_name", "Match an artifact to the correct argument of a computation",
    test "training" "validation" (· == "training")⟩,
  ⟨"reuse.py", "StageReuseKey", "seed", "Permit reuse only for the requested seed",
    test 7 8 (· == 7)⟩,
  ⟨"reuse.py", "ReusedStageFile", "target", "Match the destination path after verifying equal byte identities",
    test "outputs/model" "outputs/resume_state" (· == "outputs/model")⟩,
  ⟨"reuse.py", "ReusedMetricEvidence", "verification", "Check whether a recomputed metric has its independent verification file",
    test (some "check.json") none Option.isSome⟩,
  ⟨"reuse.py", "StageReuseReceipt", "metrics", "Require complete ordered coverage of the two planned metrics",
    test ["loss", "score"] ["score", "loss"] (· == ["loss", "score"])⟩,
  ⟨"reuse.py", "ExecutedStageCompletion", "invocation", "Locate this worker invocation for a fresh completion",
    test "attempt/1" "attempt/2" (· == "attempt/1")⟩,
  ⟨"reuse.py", "ReusedStageCompletion", "receipt", "Follow the verified remapping for a reused completion",
    test "stage/reuse.yaml" "other/reuse.yaml" (· == "stage/reuse.yaml")⟩,
  ⟨"reuse.py", "StageReuseCandidate", "attempt_id", "Resolve a candidate against the selected source attempt before publication",
    test 1 2 (· == 1)⟩,
  ⟨"execution/_stage.py", "StageExecutionError", "__init__", "Preserve available invocation evidence on failure",
    test (some "failed") none Option.isSome⟩,
  ⟨"execution/_stage.py", "StageProcessInterrupted", "__init__", "Distinguish preemption from explicit cancellation",
    test "preempted" "cancelled" (· == "preempted")⟩,
  ⟨"execution/_stage.py", "StageWorkerContext", "input_identities", "Verify the materialized input set at worker admission",
    test ["dataset"] [] (·.contains "dataset")⟩,
  ⟨"execution/_stage.py", "StageWorkerResult", "error", "Decide whether the worker returned a failure",
    test (some "missing output") none Option.isSome⟩,
  ⟨"execution/_stage.py", "StageProcessResult", "stderr", "Retain diagnostics emitted independently of the worker result",
    test "warning" "" (fun s => !s.isEmpty)⟩,
  ⟨"references.py", "StageResultRef", "snapshot", "Authenticate the snapshot of the published computation",
    test "commit-a" "commit-b" (· == "commit-a")⟩,
  ⟨"stages.py", "StageInvocationReceipt", "outcome", "Admit only a successful invocation as evidence of execution",
    test "succeeded" "failed" (· == "succeeded")⟩,
  ⟨"stages.py", "ComputationResult", "completion", "Select the execution or reuse verification procedure",
    test "executed" "reused" (· == "executed")⟩
]

def key (b : Boundary) := (b.path, b.record)

set_option maxHeartbeats 5000000 in
theorem unique : (boundaries.map key).Nodup := by decide +kernel

def matchesDecl (b : Boundary) (m : String) (d : Declaration) : Bool :=
  key b == (m, d.name) &&
    ((fields d).contains b.slot || d.methods.contains b.slot ||
     (b.slot == "raise" && d.bases == ["ValueError"] && d.concept == .failure))

def scope (lib : List Mapping.Module) : List (String × Declaration) :=
  lib.flatMap fun m =>
    let whole := ["runtime.py", "randomness.py", "evidence.py", "reuse.py",
                  "execution/_stage.py", "execution/_reuse.py"].contains m.path
    (m.declarations.filter fun d =>
      whole || (m.path == "references.py" && d.name == "StageResultRef") ||
      (m.path == "stages.py" && ["StageInvocationReceipt", "ComputationResult"].contains d.name)
    ).map fun d => (m.path, d)

/-- Compare the available fields, including inherited columns. The four
exceptions expose constructor arguments instead of persisted fields. -/
def surface (lib : List Mapping.Module) (d : Declaration) : List String :=
  match d.name with
  | "PythonEnvironmentError" => ["diagnosis"]
  | "VerificationError" => ["args"]
  | "StageExecutionError" => ["message", "invocation", "stdout", "stderr"]
  | "StageProcessInterrupted" => ["outcome"]
  | _ =>
    let parents := ["VerifiedProducerRun", "NativeLibraryContext", "_FileIdentity", "StageResult"]
    let inherited := if d.bases.any (parents.contains ·) then
      (lib.flatMap Mapping.Module.declarations).filterMap fun base =>
        if d.bases.contains base.name then some (fields base) else none
      else []
    (inherited.flatten ++ fields d).eraseDups

abbrev Interface := (String × String) × List String

def interfaces (lib : List Mapping.Module) : List Interface :=
  (scope lib).map fun (m,d) => ((m,d.name), surface lib d)

/-- Use a named field query, independent of declaration order, type names
and the number of fields. A common representation must preserve all
answers for each variant, including whether the field is available. -/
def apart (a b : Interface) : Bool :=
  (a.2 ++ b.2).any fun k => a.2.contains k != b.2.contains k

def separated (ds : List Interface) : Bool :=
  ds.all fun a => ds.all fun b => a.1 == b.1 || apart a b

theorem independent_interfaces {ds : List Interface}
    (h : separated ds = true) {a b : Interface} (ha : a ∈ ds) (hb : b ∈ ds)
    (hne : a.1 ≠ b.1) :
    ∃ k, a.2.contains k ≠ b.2.contains k := by
  have choice := List.all_eq_true.mp (List.all_eq_true.mp h a ha) b hb
  have sep : apart a b = true := by simpa [hne] using choice
  obtain ⟨k, _, hk⟩ := List.any_eq_true.mp sep
  exact ⟨k, by simpa using hk⟩

theorem no_untagged_merge {ds : List Interface}
    (h : separated ds = true) {a b : Interface} (ha : a ∈ ds) (hb : b ∈ ds)
    (hne : a.1 ≠ b.1) {Wire : Type}
    (encode : Interface → Wire) (available : Wire → String → Bool)
    (sound : ∀ i ∈ ds, ∀ k, available (encode i) k = i.2.contains k) :
    encode a ≠ encode b := by
  intro same
  obtain ⟨k, diff⟩ := independent_interfaces h ha hb hne
  apply diff
  rw [← sound a ha, ← sound b hb, same]

def accepts (lib : List Mapping.Module) : Bool :=
  let ds := scope lib
  ds.all (fun d => boundaries.any (fun b => matchesDecl b d.1 d.2)) &&
    boundaries.all (fun b => ds.any (fun d => matchesDecl b d.1 d.2))

/-- Quantify over every generated declaration in this round. -/
theorem coverage {lib : List Mapping.Module} (h : accepts lib = true)
    (m : String) (d : Declaration) (mem : (m,d) ∈ scope lib) :
    ∃ b ∈ boundaries, matchesDecl b m d = true ∧
      ∀ {R : Type} (r : R), ¬ ∃ f : R → Bool, ∀ x, f r = b.contrast.observe x := by
  have all := (Bool.and_eq_true_iff.mp h).1
  obtain ⟨b, hb, hit⟩ := List.any_eq_true.mp ((List.all_eq_true.mp all) (m,d) mem)
  exact ⟨b, hb, hit, fun r => cannot_erase b.contrast r⟩

def witnesses : List (Array Json) := boundaries.map fun b =>
  let c := b.contrast
  #[toJson b.path, toJson b.record, toJson b.slot, toJson b.consumer,
    toJson (c.display c.first), toJson (c.display c.second),
    toJson (c.observe c.first), toJson (c.observe c.second)]

end Ontology.Runtime
