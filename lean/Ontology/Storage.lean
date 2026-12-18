import Ontology.Runtime
import Ontology.Passive

/-!
A pin denotes the exact authenticated run document. Addresses belong to
retrieval. Equal member bytes alone cannot authenticate an occurrence.
The caller verifies a provider's evidence and canonical member path before
returning a claim. SHA-256 collision resistance and provider I/O are outside
this model. A new serialization requires a new authentication.
-/
namespace Ontology.Storage
open Mapping Lean
open _root_.Ontology.Runtime (Boundary test)

/-- A mixed file slot can infer no terminal role from payload fields.
A stage receipt has a separate shape and is validated independently. -/
def supportingFile : Option Wire.DocumentKind → Option Qualified
  | none => some ("references.py", "ResolvedFileRef")
  | some .resolved_run => some (Reduction.slot .resolved_run)
  | some .benchmark_result => some (Reduction.slot .benchmark_result)
  | some _ => none

theorem terminal_tag (role : Option Wire.DocumentKind) (k : Wire.DocumentKind) :
    supportingFile role = some (Reduction.slot k) ↔
      role = some k ∧ (k = .resolved_run ∨ k = .benchmark_result) := by
  cases role with
  | none => cases k <;> decide
  | some role => cases role <;> cases k <;> decide

theorem plain_file (role : Option Wire.DocumentKind) :
    supportingFile role = some ("references.py", "ResolvedFileRef") ↔ role = none := by
  cases role with
  | none => decide
  | some k => cases k <;> decide

inductive Selection where
  | output (stage name : String)
  | input (path : String)
  | position (index : Nat)
  deriving DecidableEq

structure Claim where
  owner : String
  selection : Selection
  memberPath : String
  digest : String
  size : Nat
  deriving DecidableEq

def occurrence (c : Claim) := (c.owner, c.selection)

/-- Failure of authentication yields none even if the file contents match. -/
def resolve (wanted : Claim) (verified : Option Claim) : Option (String × Selection) :=
  if verified = some wanted then some (occurrence wanted) else none

theorem exact_resolution (c : Claim) (proof : Option Claim) (x : String × Selection) :
    resolve c proof = some x ↔ proof = some c ∧ occurrence c = x := by
  unfold resolve
  split <;> simp_all

theorem rejects (c d : Claim) (changed : c ≠ d) : resolve c (some d) = none := by
  simp [resolve, Ne.symm changed]

theorem unverified (c : Claim) : resolve c none = none := by simp [resolve]

theorem original_position (c : Claim) {i j : Nat} (diff : i ≠ j) :
    resolve {c with selection := .position i}
      (some {c with selection := .position j}) = none := by
  apply rejects
  simp [diff]

theorem output_substitution (c : Claim) (stage : String) {a b : String} (diff : a ≠ b) :
    resolve {c with selection := .output stage a}
      (some {c with selection := .output stage b}) = none := by
  apply rejects
  simp [diff]

theorem owner_substitution (c d : Claim) (changed : c.owner ≠ d.owner) :
    resolve c (some d) = none :=
  rejects c d (fun h => changed (congrArg Claim.owner h))

/-- Each retirement supplies a typed decoder on its valid image. Use types
for the provider and the enclosing protocol slot to rule out coercions. -/
structure ReductionProof where
  old : Qualified
  target : Qualified
  Before : Type
  After : Type
  encode : Before → After
  decode : After → Before
  preserve : ∀ a, decode (encode a) = a
  canonical : ∀ b, encode (decode b) = b

theorem injective (r : ReductionProof) {x y : r.Before} (h : r.encode x = r.encode y) :
    x = y := by
  rw [← r.preserve x, ← r.preserve y, h]

/-- Any consumer of the decoded record sees exactly the same answer.
Authentication may fail and can use arbitrary evidence from the store. -/
def lookup (r : ReductionProof) (a : r.After)
    (expect : r.Before → Claim) (verify : r.Before → Option Claim) :=
  resolve (expect (r.decode a)) (verify (r.decode a))

theorem commutes (r : ReductionProof) (a : r.Before)
    (expect : r.Before → Claim) (verify : r.Before → Option Claim) :
    lookup r (r.encode a) expect verify = resolve (expect a) (verify a) := by
  simp [lookup, r.preserve]

theorem authenticated (r : ReductionProof) (a : r.Before)
    (expect : r.Before → Claim) (verify : r.Before → Option Claim) (x : String × Selection) :
    lookup r (r.encode a) expect verify = some x ↔
      verify a = some (expect a) ∧ occurrence (expect a) = x := by
  rw [commutes, exact_resolution]

theorem relocation (r : ReductionProof) (a b : r.Before)
    (expect : r.Before → Claim) (verify : r.Before → Option Claim)
    (same : expect a = expect b) (ha : verify a = some (expect a))
    (hb : verify b = some (expect b)) :
    lookup r (r.encode a) expect verify = lookup r (r.encode b) expect verify ∧
    lookup r (r.encode b) expect verify = some (occurrence (expect a)) := by
  simp [commutes, ha, hb, same, resolve]

theorem substitution (r : ReductionProof) (a : r.Before)
    (expect : r.Before → Claim) (verify : r.Before → Option Claim)
    (wrong : verify a ≠ some (expect a)) :
    lookup r (r.encode a) expect verify = none := by
  simp [commutes, resolve, wrong]

/-- A registry preference is scoped to a particular copy. -/
theorem distinct_retention {Address : Type} {a b : Address} (h : a ≠ b) (s : Selection) :
    (a, s) ≠ (b, s) := fun e => h (congrArg Prod.fst e)

/-- Provider-specific coordinates remain typed. Reassociate the revision
with the provider and leave the member path outside the snapshot. -/
def member (name : String) (Coordinates Revision : Type) : ReductionProof :=
  ⟨("references.py", name), ("references.py", "StoredFile"),
    Coordinates × Revision × String, (Coordinates × Revision) × String,
    fun (a, rev, path) => ((a, rev), path),
    fun ((a, rev), path) => (a, rev, path),
    fun _ => rfl, fun _ => rfl⟩

structure Named (α β : Type) where
  first : α
  second : β

def pair (src dst : Qualified) (α β : Type) : ReductionProof :=
  ⟨src, dst, Named α β, α × β, fun x => (x.first,x.second),
    fun (a,b) => ⟨a,b⟩, fun _ => rfl, fun _ => rfl⟩

structure Pinned (Address : Type) where
  sha256 : String
  bytes : Nat
  storedAt : Address

abbrev Git := String × String × String
abbrev File := String × String × Nat

/-- The Git specialization admits only a pinned repository, revision and path.
The containing bundle supplies the interpretation of each relative path. -/
def reductions : List ReductionProof := [
  member "LocalFileRef" (String × String) String,
  member "GcsFileRef" (String × String × String × String) String,
  member "HuggingFaceFileRef" String (String × String),
  ⟨("references.py", "ResolvedGitFileRef"), ("references.py", "ResolvedFileRef"),
    (String × Nat) × Git, Pinned Git,
    fun ((digest,size),git) => ⟨digest,size,git⟩,
    fun f => ((f.sha256,f.bytes),f.storedAt), fun _ => rfl, fun _ => rfl⟩,
  ⟨("artifact_values.py", "ResolvedBundleMember"), ("artifact_values.py", "ResolvedSingleFileArtifact"),
    String × File, Unit × String × File,
    fun m => ((),m), Prod.snd, fun _ => rfl, by rintro ⟨⟨⟩,_⟩; rfl⟩,
  ⟨("inputs.py", "LocalSource"), ("inputs.py", "ExternalInputRef"),
    Unit × String, String, Prod.snd, fun p => ((),p),
    by rintro ⟨⟨⟩,_⟩; rfl, fun _ => rfl⟩,
  ⟨("inputs.py", "FutureInputRef"), ("artifact_values.py", "StageArtifactRef"),
    Unit × Named String String, String × String,
    fun x => (x.2.first,x.2.second), fun (a,b) => ((),⟨a,b⟩),
    by rintro ⟨⟨⟩,_⟩; rfl, fun _ => rfl⟩,
  ⟨("storage.py", "LocalStorageDestination"), ("storage.py", "StorageSettings"),
    Unit ⊕ (String × String), Option (String × String),
    fun | .inl _ => none | .inr cloud => some cloud,
    fun | none => .inl () | some cloud => .inr cloud,
    by rintro (⟨⟩|_ ) <;> rfl, by rintro (_|_) <;> rfl⟩,
  ⟨("storage.py", "RunPromotionPolicy"), ("execution/_promotion.py", "CopyRequest"),
    {xs : List String // xs ≠ []}, String × List String,
    fun xs => match xs with
      | ⟨[], h⟩ => False.elim (h rfl)
      | ⟨x::rest, _⟩ => (x,rest),
    fun (x,rest) => ⟨x::rest, by simp⟩,
    by rintro ⟨(_|_),h⟩; exact (h rfl).elim; rfl, fun _ => rfl⟩,
  pair ("_offload.py", "_Location") ("_offload.py", "Operation")
    (Pinned (String × String)) (String × List Nat × String × Bool),
  pair ("_storage_registry.py", "_ArtifactVersion") ("_storage_registry.py", "StorageRegistry")
    String (String ⊕ (String × String))
]

/-- Encoding ordered members pointwise preserves duplicate occurrences
and the exact index of every original file, including out-of-bounds misses. -/
theorem ordered (r : ReductionProof) (xs : List r.Before) (i : Nat) :
    ((xs.map r.encode)[i]?).map r.decode = xs[i]? := by
  rw [List.getElem?_map, Option.map_map]
  cases xs[i]? <;> simp [r.preserve, Function.comp_def]

theorem coverage (src : Qualified) (h : src ∈ reductions.map ReductionProof.old) :
    ∃ r ∈ reductions, r.old = src ∧
      ∀ a expect verify x, lookup r (r.encode a) expect verify = some x ↔
        verify a = some (expect a) ∧ occurrence (expect a) = x := by
  obtain ⟨r, hr, eq⟩ := List.mem_map.mp h
  exact ⟨r,hr,eq,authenticated r⟩

def boundaries : List Boundary := [
  ⟨"references.py", "LocalStageResultSnapshotRef", "workspace", "Find the registered local inventory beneath the selected root",
    test "/a" "/b" (· == "/a")⟩,
  ⟨"references.py", "HuggingFaceStageResultSnapshotRef", "repo_type", "Choose the dataset namespace even when repository and commit agree",
    test "dataset" "model" (· == "dataset")⟩,
  ⟨"references.py", "GcsStageResultSnapshotRef", "revision", "Require the sealed object generation in the selected workspace",
    test "sealed" "other" (· == "sealed")⟩,
  ⟨"references.py", "StoredFile", "path", "Select the original member even if two files have the same digest",
    test "a/model" "b/model" (· == "a/model")⟩,
  ⟨"references.py", "CallableRef", "symbol", "Resolve the requested callable from a single pinned module",
    test "fit" "evaluate" (· == "fit")⟩,
  ⟨"references.py", "SnapshotFileRef", "path", "Check inventory membership before trusting the payload",
    test "data/x" "data/y" (· == "data/x")⟩,
  ⟨"references.py", "ResolvedFileRef", "stored_at", "Require Git origin evidence for an executable source",
    test "git" "local" (· == "git")⟩,
  ⟨"artifact_values.py", "StageArtifactRef", "artifact_name", "Check the checkpoint output within its producing stage",
    test "model" "resume_state" (· == "model")⟩,
  ⟨"artifact_values.py", "ArtifactPointer", "run", "Require both checkpoint components to belong to one immutable run",
    test "run1" "run2" (· == "run1")⟩,
  ⟨"artifact_values.py", "ResolvedSingleFileArtifact", "relative_path", "Prevent two members from materializing at overlapping paths",
    test ["a","b"] ["a","a"] (fun xs => xs.eraseDups.length == xs.length)⟩,
  ⟨"inputs.py", "ExternalInputRef", "source", "Open the declared external path under the repository root",
    test "raw/a" "raw/b" (· == "raw/a")⟩,
  ⟨"inputs.py", "ResolvedExternalInputRef", "file", "Match the captured member to its verified digest and byte count",
    test ("abc",3) ("abc",4) (· == ("abc",3))⟩,
  ⟨"inputs.py", "ResolvedProducerInputRef", "producer", "Require the recorded producer to match the completed stage",
    test ("fit","r1") ("fit","r2") (· == ("fit","r1"))⟩,
  ⟨"inputs.py", "DownloadSourceNode", "kind", "Follow a pointer through its document verifier",
    test "pointer" "reuse" (· == "pointer")⟩,
  ⟨"inputs.py", "DownloadSourceEdge", "relation", "Check that the selected edge denotes a producer dependency",
    test "produced_from" "selects" (· == "produced_from")⟩,
  ⟨"authoring.py", "StageDraftOutputRef", "producer", "Schedule the live producer before its draft consumer",
    test "draft1" "draft2" (· == "draft1")⟩,
  ⟨"storage.py", "StorageSettings", "destination", "Require a configured repository for cloud publication",
    test "viper_cloud" "local" (· == "viper_cloud")⟩,
  ⟨"storage.py", "TransferLimits", "connections", "Allow a second simultaneous transfer only within the configured limit",
    test 2 1 (fun n => decide (2 ≤ n))⟩,
  ⟨"_cloud.py", "ViperCloudDestination", "workspace", "Route the run to the requested logical workspace",
    test "models" "data" (· == "models")⟩,
  ⟨"_cloud.py", "GcsRepository", "bucket", "Select the configured bucket before constructing a cloud key",
    test "science" "archive" (· == "science")⟩,
  ⟨"_cloud.py", "HuggingFaceRepository", "repository", "Select the destination repository for a new commit",
    test "owner/a" "owner/b" (· == "owner/a")⟩,
  ⟨"_cloud.py", "SnapshotCopy", "expected", "Require every manifest member before accepting publication",
    test ["x","y"] ["x"] (· == ["x","y"])⟩,
  ⟨"_storage_registry.py", "StorageRegistry", "register_artifact", "Apply a retention preference only to the addressed copy",
    test ("local","model") ("remote","model") (· == ("local","model"))⟩,
  ⟨"_offload.py", "PublicationStatus", "status", "Tell the caller whether publication finished successfully",
    test "complete" "failed" (· == "complete")⟩,
  ⟨"_offload.py", "Operation", "locations", "Retire a local copy only when its observed file still matches",
    test ("x",7) ("x",8) (· == ("x",7))⟩,
  ⟨"_offload.py", "PublicationJob", "ready_at", "Retry the individual snapshot once its backoff expires",
    test 4 6 (fun t => decide (t ≤ 5))⟩,
  ⟨"_graph.py", "PromotionInventory", "required_files", "Ensure all dependencies are present at publication",
    test ["model","config"] ["model"] (·.contains "config")⟩,
  ⟨"execution/_promotion.py", "CopyRequest", "hosts", "Include every requested repository in the publication fanout",
    test ["a","b"] ["a"] (·.contains "b")⟩,
  ⟨"execution/_promotion_journal.py", "_Progress", "operation_sha256", "Resume a journal only for its original copy request",
    test "a" "b" (· == "a")⟩,
  ⟨"_gcs_progress.py", "GcsProgressEvent", "phase", "Count a transfer once when its upload finishes",
    test "upload_done" "upload_start" (· == "upload_done")⟩,
  ⟨"restoration.py", "RestoredFile", "status", "Report whether this call wrote the file",
    test "restored" "already_present" (· == "restored")⟩,
  ⟨"restoration.py", "RestoredArtifact", "selector", "Group the returned paths under the requested stage output",
    test ("fit","model") ("fit","state") (· == ("fit","model"))⟩,
  ⟨"restoration.py", "RestoreResult", "run", "Attribute the restored selection to its sealed run",
    test "run1" "run2" (· == "run1")⟩
]

set_option maxHeartbeats 5000000 in
theorem unique : (boundaries.map Runtime.key).Nodup ∧
    (reductions.map ReductionProof.old).Nodup := by decide +kernel

/-- Validate the crosswalk against the catalog and actual linked slots.
The pinned audit contains both the retired sources and existing survivors. -/
def accepts (lib : List Mapping.Module) (sources : List Passive.Layout) : Bool :=
  let keys := boundaries.map Runtime.key
  let audited := sources.filter fun src => keys.contains (Passive.owner src.1)
  audited.length == 40 &&
    reductions.all (fun r => audited.any (fun a => a.1 == r.old) &&
      Reduction.destination r.old == r.target && keys.contains r.target) &&
    boundaries.all (fun b =>
      audited.any (fun a => Passive.owner a.1 == Runtime.key b) &&
      lib.any (fun m => m.declarations.any (Runtime.matchesDecl b m.path)))

def witnesses : List (Array Json) := boundaries.map fun b =>
  let c := b.contrast
  #[toJson b.path, toJson b.record, toJson b.slot, toJson b.consumer,
    toJson (c.display c.first), toJson (c.display c.second),
    toJson (c.observe c.first), toJson (c.observe c.second)]

end Ontology.Storage
