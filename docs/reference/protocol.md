# VIPER protocol reference

VIPER stores the request for a run separately from the evidence produced while executing
it. This page is a map of those records. Use the installed schemas for their exact
fields.

## Record map

| Record | Purpose |
| --- | --- |
| `ExperimentSpec` | Defines factors, variants, replicates, and metrics. |
| `VariantSpec` (v3) | Selects factor levels and binds each computation stage to its configuration digest. The frozen stage specifications own the configuration values. |
| `RunPlan` | Selects one variant and replicate, the source revision, runtime, reproducibility settings, estimator, optional benchmark, and ordered stages. Optional named JAX keys bind their PRNG implementations to the run. |
| `StageApplication` | Declares one stage's function, config, inputs, outputs, metrics, objective, runtime override, reuse policy, file-access mode, and input-root policy. |
| `StageResult` | Records the artifacts of one completed stage and an immutable `application` reference to its frozen `StageApplication`. `DownloadResult` retains retrieval evidence; `ComputationResult` retains execution or reuse evidence and resolved inputs. |
| `StageInvocationReceipt` | Records the executed callable, bound context, timing, outcome, and any governed workspace file accesses. |
| `RunAttempt` | Records status, timing, completed stages, measurements, logs, and failure evidence for one attempt. |
| `RunResult` | Records a run's terminal status and the attempt that supports it. |

The model definitions live in [`viper.experiments`](../../src/viper/experiments.py),
[`viper.runs`](../../src/viper/runs.py), and
[`viper.stages`](../../src/viper/stages.py).

## Terms that mark different lifecycle states

| Before execution | After execution |
| --- | --- |
| An **output** declares where a stage must write. | An **artifact** identifies the files written for that output. |
| A `StageApplication` declares the requested operation. | A `StageResult` records the completed operation. |
| A `RunPlan` fixes the requested run. | A `RunResult` records its terminal result. |

Workspace functions therefore write through `context.outputs`. Verification, restore,
and catalog queries consume artifact records.

Stage results use schema version 4. They are validated independently of their
applications; full verification joins the application reference to the already
verified run plan, then checks the declared output and input contracts. Restore
checks the referenced application against the frozen plan before materializing
artifact bytes. Use the producing release for historical embedded specifications
and version-3 split producer bindings.

## Numerical startup evidence

The plan records its numerical mode and resolved settings. Each PyTorch stage and independent
metric worker sets `OMP_NUM_THREADS`, `MKL_NUM_THREADS`, `OPENBLAS_NUM_THREADS`,
`VECLIB_MAXIMUM_THREADS`, and `BLIS_NUM_THREADS` before Python starts. Verification
compares the values read at invocation with the plan's `torch_intraop_threads`.
Reuse keys use schema version 6 and reject prior startup contracts.

For PyTorch CUDA workers, `startup.observed_controls.cuda` records the preferred
linear algebra and BLAS libraries and the values of `NVIDIA_TF32_OVERRIDE` and
`TORCH_ALLOW_TF32_CUBLAS_OVERRIDE` at invocation. A null override means the
variable was absent. PyTorch can choose a different library for an individual
operation. The snapshot covers the instant before the scientific call. A reused stage retains
its producer’s observations.
See the [runtime policy and receipts](../../src/viper/runtime.py).

## Artifact identity and retrieval

An `ArtifactPointer` points to a pinned run and a stage output. Authenticate
the run at its canonical path, check the successful attempt and verify the
producer binding before using `occurrence()`. Its `ArtifactRef` uses the
original run document digest and the selector `(stage_id, artifact_name)`.
An exact copy can move. A different encoding needs an independently verified pin.
Two outputs can have identical bytes and still have different selectors.

A `StoredFile` pairs a local, GCS or Hugging Face snapshot with a member
path. The registry scopes each retention preference to the physical snapshot
and selection. Verified copies may supply the bytes while the receipt retains
its original reference. Git sources keep their repository and commit constraints.
See the [storage proofs](../../lean/Ontology/Storage.lean).

## Input references

| Type | Selects |
| --- | --- |
| `ExternalInputRef` | A relative repository path captured for the current run. |
| `StageArtifactRef` | An output from an earlier stage in the same run. |
| `StoredInputRef` | An artifact from a verified earlier run. |

Once resolved, both planned producer inputs become a
[`ResolvedProducerInputRef`](../../src/viper/inputs.py). Its `producer`
identifies the exact immutable stage-result receipt and snapshot, and `name`
selects the output in that result. A prior-run binding also retains the exact
resolved pointer; a same-run binding uses its completed producer receipt.
The verifier joins the binding to the earlier completed stage or to the verified
pointer's selected run, attempt, stage, and artifact. Equal bytes establish
content identity; producer identity requires the exact receipt. Captured local files remain
`ResolvedExternalInputRef` records. Parsing neither retrieves the producer
nor hydrates its application.

Download stages use `HttpRequestSpec` instead. The request may store either expected response size or SHA-256 digest, or both.
The resolved retrieval always records the observed body identity and response;
that identity is sealed in its artifact receipt. An observed digest identifies
content, not independent source authenticity. Subsequent attempts of the same
plan must enforce the previously sealed identity.

A computation stage may set `input_roots="download"`. Before VIPER reuses or starts that
stage, `verify_download_source_closure()` follows same-run `StageArtifactRef` producers,
prior-run `StoredInputRef` producers, and exact stage-reuse sources. It rejects
`ExternalInputRef` leaves and accepts the stage only when every terminal leaf is a
`DownloadResult` receipt whose request, body reference, and artifact reference
agree. The walk reads the selected receipt branch. Payload and unrelated-stage
verification belong to their own checks. The retained `DownloadSourceClosureReceipt` records
every visited node and edge plus the Download roots for each direct consumer input.
Intermediate edges share the input node identified by the producing stage's
receipt digest. Only the stage being checked uses `receipt:current`.
Terminal verification rebuilds the full graph. It also accepts the exact earlier
v1 encoding, where an intermediate input had separate nodes for incoming and
outgoing edges. Combining the two encodings in one receipt fails verification.

## File references

A source reference such as `GitFileRef` selects a repository, revision, and path. A
resolved file reference adds the byte count and SHA-256 digest, which VIPER checks when
retrieving the file. A local storage reference identifies its producer workspace,
store directory, content-derived revision, and path. This lets another local
workspace locate the correct producer store and retrieve the referenced bytes. Git and Hugging Face references use repository commits. GCS references
include the bucket and prefix; provider-neutral legacy cloud addresses are
rejected. Each GCS address carries its own storage identity. See
[`viper.references`](../../src/viper/references.py).

## Automatic reuse discovery

After verification and immutable terminal publication, successful run execution
registers its stages with `Catalog.index_run()`. The catalog
retains earlier runs and knowledge. Reused stages remain indexed as run evidence;
automatic registration retains an existing reuse target. A stage recovered from
a failed attempt can enter the catalog through the successful retry when the
catalog is missing that key.

Workspace stages default to `reuse="verified"`, which permits skipping computation
in a new run. An explicit `reuse="never"` forces computation in that run.
For every direct input that exposes a certified computation via `context.result()`,
both the producer and consumer must execute in this attempt. The catalog omits
these stages from reuse candidates. The verifier checks the source and target
plans independently, including for older receipts.

Lookup uses the complete version-6 `StageReuseKey`, and the verifier checks the
selected source again before publishing a reuse receipt. Bound computation
identity includes the verified lockfile, code, configuration, scientific
inputs (content and exact bundle membership), requirements and metric definitions.
Stage, run and attempt identifiers belong to execution evidence. The stage-scoped lookup and reuse receipt
preserve the producing occurrence. Reused completion requires its target
lockfile reference, which must agree with the plan and verified bytes. Earlier reuse
keys and invocation context versions require their producing releases. Scientific
readers receive immutable file objects; VIPER manages their physical storage.
Benchmark confirmation invokes stages independently.

The catalog is a derived index. A registration failure emits a warning and
preserves the successful run. `catalog_rebuild` can index that saved result or
rebuild the catalog. Registration and refresh share SQLite write transactions,
including rollback on failure and a five-second wait for locks. Full refresh
recreates a corrupt database or unsupported catalog schema. The [reuse guide](../how-to/stages.md#reuse-a-verified-stage-result)
states the default, recomputation, and recovery behavior.

## Workspace and cloud paths

Scientific journals use `JournalSource` for immutable Markdown revisions and
byte spans, and `JournalEncoding`/`JournalEncoderSpec` for exact text and learned
encoder identities. `JournalAssertion.source` and `KnowledgeVector.encoding`
are optional for older manually authored records. Learned journal views include
the complete encoder/runtime digest in their version. See the
[journal guide](../how-to/journals.md) for the writer and reader operations.

`viper.repository.init_workspace()` creates the starter files returned by
[`workspace_files()`](../../src/viper/repository.py). A run then writes its records and
logical artifact addresses under the same workspace root:

```text
<workspace>/
├── src/<package>/                 # workspace-owned stage code
├── tests/                         # workspace-owned tests
├── benchmarks/<benchmark_id>/
│   └── spec.yaml                  # shared evaluation contract
├── experiments/<experiment_id>/
│   ├── spec.yaml                  # experiment definition
│   ├── JOURNAL.md                 # optional researcher-authored journal
│   ├── variants/<variant_id>/
│   │   └── spec.yaml
│   └── runs/<variant_id>/<run_id>/
│       ├── spec.yaml
│       ├── resolved.yaml
│       ├── benchmark.result.yaml  # when confirmation completes
│       ├── stages/<stage_id>/
│       │   └── spec.yaml
│       ├── artifacts/<stage_id>/<output_name>/<relative_path>  # logical address
│       └── attempts/<attempt_id>/
│           ├── resolved.yaml
│           └── measurements/
└── .viper/
    ├── store/                     # immutable inventories and shared payloads
    ├── workspaces/<run_id>/attempt-<n>/stages/<stage>/<output>/  # physical outputs
    ├── pointers/                  # retained artifact pointers
    └── catalog.sqlite3
```

A benchmark specifies the test inputs, splits, metrics, and acceptance
criteria shared across candidate experiments. It owns a single specification
at `benchmarks/<benchmark_id>/spec.yaml`. The experiment owns each candidate's
execution and confirmation evidence. The frozen run plan selects the benchmark
by ID; the independent confirmation writes one authoritative
`benchmark.result.yaml` beside the candidate's `resolved.yaml`.
The catalog indexes verified results by benchmark ID, experiment, and variant.
Use the catalog to compare candidates under the same evaluation contract.

Author experiments and benchmarks in Python. VIPER writes the specification
files at these canonical paths when it freezes a plan. Create `JOURNAL.md`
yourself to retain scientific notes. Physical artifact copies are managed by
VIPER's storage resolver.

The artifact address in a snapshot reference is logical. Use Viper resolution for
an actual path; native original outputs live under the attempt-owned directory above,
and restored bytes normally live under `.viper/store/objects`. Independent
stage execution produces a complete run record with the same logical artifact
identities as ordinary run execution.

The GCS client stores one sealed content revision at:

```text
gs://<bucket>/<prefix>/<owner>/<workspace>/blobs/<sha256>
gs://<bucket>/<prefix>/<owner>/<workspace>/<content-revision>/manifest.json
```

The manifest binds each logical path to a byte count and SHA-256 digest.
Within one workspace, equal bytes share a blob across paths and revisions.
Publication probes unique digests in bounded parallel batches, conditionally
creates missing blobs and checks their bytes before sealing the manifest.
A racing writer must supply the same bytes. Restores check the selected member
against the manifest and hash downloaded bytes. Historical GCS payloads stored
under revision-specific paths require republication into the new layout.
Hugging Face still stores `manifest.json` and `files/` in an immutable commit.

VIPER caches verified GCS payload generations in the current user's private
`~/.viper-gcs-v1` directory outside the project. A hit requires the same
endpoint, bucket, object key, generation, digest and byte count. The local
user controls this cache. Removing it forces a fresh process to verify the
bytes again. Missing or damaged records fall back to a generation-pinned read.
A background publisher holding a payload lock can reuse a managed file's
registered identity when its device, inode, size, modification time and
change time still match. External files require a fresh check in each new scope.

The cloud providers also support immutable discovery records under a logical
workspace's `discovery/` directory. GCS uses conditional object creation.
Hugging Face uses conditional commits against the current repository head.
Publication registers individual verified copies under
`snapshots/<source-digest>/copies/<copy-digest>.json` within that namespace.
Original inventories and shared-file locators are indexed under the original
snapshot digest. Git membership locators are indexed under `git/<address-digest>/`.
Canonical run and benchmark references are indexed under
`paths/<relative-path>/<reference-digest>.json`.
A receiving store uses these indexes to recover original inventory and
location metadata. Each downloaded member must belong to a sealed cloud
revision and match its recorded byte identity. A discovery record alone is
insufficient evidence for eviction. Complete-copy verification is a separate
operation. Catalog synchronization enumerates the same terminal-path index
and verifies new results before adding them to the local catalog.

### Disk retention boundary

Immutable references identify exact bytes and snapshot membership. The registry keeps
complete inventory, current local bindings and retention preferences separately.
A reference's embedded workspace is its original address; the current workspace's
registered bindings and verified cloud copies take precedence after relocation.
Serialized `<commit>/<path>` addressing identifies an original member independently
of its current physical location. Original files and equal-content store payloads can satisfy the same identity.

Native cloud publication is durably queued before acceptance. Cloud completion is
separate from local scientific success. The original references and records
remain unchanged when publication completes. Completed jobs establish all-target
copy coverage. The worker registers individual discovery records and canonical
terminal references before marking the operation published. Existing explicit cloud-return APIs still verify before
returning. Older direct-cloud terminal references may retain `resolved.ref.yaml`.

With `storage.offload = true`, successful outer workflow completion requests cleanup.
The worker requires verified backing, complete required publication, unanimous current
retention permission, finished readers and the exact owned physical copy. It rechecks
permission under reader exclusion and a short registry transaction. Network
transfer and full-file hashing occur outside the final transaction. Shared-reader protection covers
admitted later actions and queued inputs, including gaps between child calls.

Cleanup preserves inventory, preferences, references and recovery records. It removes
only selected owned payloads; unknown files and external outputs remain protected.
Explicit keep saves its preference before restoring complete bundle availability.
Download and upload failures retain the recoverable local sources. Later cleanup reuses
the existing verified proof.

The shared resolver prefers resident verified originals and payloads. Restores verify
size and SHA-256 in a temporary file before atomic installation. Full snapshot import
verifies and materializes its supplied copies into the current store. Individually
verified file proofs certify the selected files; a bundle requires full membership
verification.

For a saved run, `runs.register_for_publication(run)` registers required
snapshots with the active or configured workspace workflow.
`cloud.publish(run, destination)` waits for a verified copy and returns
its cloud reference.

## Attempt and terminal states

`retry()` creates another numbered attempt against the same `RunPlan`. Earlier attempts
and the run plan remain unchanged.

An attempt ends as `succeeded`, `failed`, `preempted`, or `cancelled`. A `RunResult`
ends as `succeeded`, `failed`, or `cancelled`. A successful `RunResult` identifies
exactly one successful attempt.

## Inspect exact fields

Query the schemas installed with the current package:

```bash
viper --json schema RunPlan
viper --json schema RunResult
viper --json schema StageApplicationUnion
```

List every available schema and operation:

```bash
viper --json capabilities
```

See [How VIPER works](../explanation/how-viper-works.md) for the execution walkthrough
and [What VIPER guarantees](../explanation/guarantees.md) for the verification boundary.
