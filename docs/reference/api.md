# VIPER Python API

VIPER provides two ways to use Python:

- workspace authors use domain modules to declare and execute experiments;
- tools and agents use typed request and result models from `viper.api`.

Import each public object from the module that defines it.

## Author and execute an experiment

From a workspace with a committed `uv.lock`, this example reuses the complete
experiment in [the CPU quickstart](../../examples/cpu_quickstart.py). The
[repository setup](../tutorials/getting-started.md#install-the-repository) installs
its locked dependencies:

```python
from examples.cpu_quickstart import study

from viper import execution
from viper.authoring import plan


if __name__ == "__main__":
    draft = plan(experiment=study)
    resolved_run = execution.run(draft)
    print(resolved_run.status)
    print(resolved_run.path)
```

`plan()` selects the sole variant and replicate when each has one choice.
When there are several, pass their names with `variant=` and `replicate=`;
omitting an ambiguous selection raises `ValueError`.

`viper.authoring.plan()` returns an isolated `RunPlanDraft`. `viper.execution.run()`
compiles a draft into protocol files, executes the selected stages, checks the
completed run, and returns `RunExecutionResult`. Read `.status` and `.path` directly;
`.record` contains the saved run record and `.reference` identifies its
immutable bytes. See [execution results](../how-to/execution.md).

Omit `source=` in `plan()` or `expand()` to capture the current workspace's
Git repository and HEAD during authoring. An explicit `GitSource` overrides
this default; execution still verifies the pinned source history. Expansion
uses one source identity for the entire batch.
Omit `env=` to infer a local environment using the selected commit's root
`uv.lock` and the observed Python environment. The lockfile must be a committed
regular file. CPU is the default. Pass `compute=CUDAComputeSpec(model="NVIDIA L4",
count=1)` from `viper.runtime` to select a local CUDA device. Supply `env=`
explicitly for other lockfile paths or remote environments; choose either
`env=` or `compute=`. All inferred values are saved
in the existing plan schema. With a committed `uv.lock` and the dependencies
required by the selected execution policy, run a standalone download with
`execution.run(plan(stage=download_stage))`.

`read_source()` finds the workspace from the current directory and returns its
checked-out commit and normalized repository identity of `origin`. Select
another remote with
`read_source(remote="mirror")` or another workspace with `read_source(root)`.
`execution.run(draft)` uses the same discovery; supply `root=root`
to execute elsewhere. Missing workspace, commit, or remote information raises
`RootError`. Invalid source URLs fail `GitSource` validation.
Standard `git@host:owner/repository.git` and `ssh://git@host/owner/repository.git`
remotes for GitHub, GitLab, and Bitbucket resolve to the same HTTPS identity as
their HTTPS counterparts (including an optional `.git` suffix). SSH usernames,
ports, or hosts outside those conventions require an explicit supported URL.
VIPER retains existing frozen Git coordinates and leaves Git remote settings
and authentication unchanged.

The [policy example](../../examples/execution_policies.py) runs the training
experiment with reproducible, relaxed, or custom settings. Saved plans retain the
selection and its complete settings. Verification compares the workers' recorded
controls with those settings. Comparing output bytes between runs is separate.

For saved plans, retries, batch outcomes, and benchmark execution, see
[Execute a plan](../how-to/execution.md). For artifact retrieval, see
[Restore from Python](../how-to/retry-restore-compare.md#restore-verified-artifacts).

## Scientific journals

Scientific journal parsing and encoding belong to
[`viper.journals`](../../src/viper/journals.py). `parse_journal(raw)` returns
exact-source `JournalPassage` records. `encode_journal(texts)` returns vectors
and a pinned `JournalEncoderSpec`. `publish_run_journal(resolved_run,
trusted_source_repositories=...)` verifies a saved run and publishes its current
notes from the completed result. Run completion invokes capture automatically;
`JournalSettings.enabled=False` disables it. The
[journal guide](../how-to/journals.md) shows complete Python, CLI, and MCP usage.

## Authoring constructors

| Constructor | Returns | Purpose |
| --- | --- | --- |
| `input()` | `ExternalInputDraft` or `InputBinding` | Name a local file with `path=`, or an upstream artifact with `source=`. |
| `download()` | `StageDraft` | Declare a runner-owned HTTP retrieval stage. |
| `run_artifact()` | `RunArtifactDraft` | Select a saved run's terminal or named artifact by path. |
| `stage()` | `StageDraft` | Connect a decorated function to config, inputs, outputs, metrics, an objective, and an optional input-root policy. |
| `factor()` | `FactorDraft` | Declare the permitted levels of one experimental factor. |
| `FactorDraft.level()` | `FactorLevel` | Select a permitted level while retaining its factor's name. |
| `matrix()` | `tuple[VariantDraft, ...]` | Build one variant for every factor-level combination. |
| `variant()` | `VariantDraft` | Declare one reusable stage graph and estimator artifact. |
| `replicate()` | `ReplicateDraft` | Declare one reproducible seed. |
| `experiment()` | `ExperimentDraft` | Group factors, variants, and replicates. |
| `plan()` | `RunPlanDraft` | Select one variant-replicate pair or author a complete single-stage run. |
| `freeze_stage_plan()` | `FrozenPlanFiles` | Freeze a saved stage with explicit authored inputs and output selection. |
| `expand()` | `tuple[RunPlanDraft, ...]` | Generate plans for selected variant-replicate pairs. |

These constructors are defined in [`viper.authoring`](../../src/viper/authoring.py).
`plan()` and `expand()` assign new run IDs. `expand()` also accepts a `run_ids`
mapping when callers already have IDs for the selected pairs; see
[batch execution](../how-to/variants-and-replicates.md).

`plan()` and `expand()` default to `reproducibility="reproducible"`. Pass
`reproducibility="relaxed"` to permit nondeterministic algorithms while preserving
precision, or pass a `ReproducibilitySpec` for custom settings. Either preset
accepts a separate `parallelism=ParallelismSpec(...)`; custom settings already
contain their parallelism. Both types are defined in
[`viper.runtime`](../../src/viper/runtime.py).

The returned draft stores the selected mode in `execution_policy` and concrete
settings in `reproducibility`. Expansion resolves defaults once for the batch.
For independent JAX execution, install `viper-provenance[jax]` and pass
`JaxReproducibilitySpec(jax_keys={"training": "threefry2x32"})` as
`reproducibility`. This selects JAX without importing PyTorch. The default
settings use highest matmul precision and deterministic GPU compiler options.
For CUDA, install the matching JAX CUDA dependencies and select one device in
the environment. Named keys remain available in `ReproducibilitySpec.jax_keys`
for ordinary mixed-framework workloads. Benchmarks with declared JAX keys
require `JaxReproducibilitySpec`. Stage workers supply the initialized keys
through `StageContext.jax_keys` and record each key name, implementation, seed,
and initial-state digest.
Saved `RunPlan` records require both fields. The verifier checks that the
selected policy agrees with the saved settings and the worker observations.

## Named declarations

`variant("baseline", stages=(training,), estimator=training.outputs["model"])`
collects stages whose `stage_id` values identify them in that variant. The
decorator determines the stage kind; several stages may share a kind, and
their IDs must be distinct within the variant. Output names are scoped to
their stage. An exact artifact selection combines the immutable run reference,
stage ID, and output name. Omit
`levels` when the experiment’s factor set is empty. Pass variants as a tuple to
`experiment(variants=...)`.

`replicate(seed=7)` creates the name `seed_7`. Use
`replicate("trial_a", seed=7)` when a separate label is useful. Pass replicates
as a tuple to `experiment(replicates=...)`. Duplicate names are rejected.
Mappings are also accepted; their keys must agree with explicitly named
objects. See [the complete declarations](../how-to/variants-and-replicates.md).

For a complete factorial experiment, pass the factors and a variant factory to
`matrix()`. It calls the factory once per Cartesian-product cell in factor and
level declaration order. The factory must return a named variant whose levels
match that cell; omitted cells and duplicate variant IDs are rejected.

## Naming conventions

| Name | Meaning | Example |
| --- | --- | --- |
| `Config` | Values consumed by a stage, metric, or HTTP implementation. | `TrainConfig` |
| `Draft` | A Python declaration that may contain callables and references to other drafts. | `StageDraft` |
| `Application` | A frozen stage request with concrete configuration, inputs and outputs. | `TrainApplication` |
| `Spec` | A specification of requirements or contracts. | `EnvSpec`, `OutputSpec` |
| `Plan` | A frozen graph of planned applications and requirements. | `RunPlan` |
| `Resolved` | An identity or observation obtained during execution or retrieval. | `ResolvedFileRef` |
| `Ref` | A reference to another object or file. | `GitFileRef` |
| `Context` | Values and paths supplied to a running function. | `StageContext`, `MetricContext` |
| `Receipt` | A stored record of an operation. | `StageInvocationReceipt` |
| `Result` | The outcome of an operation. Execution wrappers also expose local paths. | `RunResult`, `RunExecutionResult` |

`plan()` and `expand()` deep-copy their declarations, so later changes to the
originals do not alter existing drafts. Model fields, including the run ID,
remain read-only, but nested draft mappings and lists may be edited before
execution. Compilation validates and saves the protocol graph; those saved
bytes are immutable and conflicting writes are rejected. In
`viper.stages`, `StageApplicationUnion` selects the concrete stage application and
`StageResultUnion` selects `DownloadResult` or `ComputationResult`.
A stage result references its exact frozen specification through `application`
(a `ResolvedFileRef`) and records the artifacts and execution evidence.
The application reference replaces the embedded specification.
`validate_resolved_stage` validates the result record at the schema boundary.
Full run verification checks
the reference against the frozen plan and verifies the result's relationships
to the declared stage. Both `FutureInputRef` and `StoredInputRef` resolve to
`ResolvedProducerInputRef` in `viper.inputs`, with the exact producer receipt
and output name; prior-run selection also carries its immutable pointer.
The planned input types and authoring API retain their separate meanings.

Experiment, variant, factor, level, replicate, stage, input, output, metric, and
evaluation IDs use lowercase letters, digits, and underscores, beginning with a letter.
For example, use `optimizer_study`. Hyphens are rejected. Run IDs use a separate
26-character format; `plan()` generates them.

## Stage decorators and context

[Compose stages](../how-to/stages.md) covers each stage kind and its required
inputs and outputs.

`build`, `embed`, `train`, `eval`, and `diagnostic` bind a top-level workspace function
to one stage kind and config class.

The complete [`@train(config=TrainConfig)` implementation](../tutorials/getting-started.md#2-train-the-model-and-write-its-outputs)
reads `context.inputs`, computes predictions and gradients, records mean squared
error, and writes both files through `context.outputs`.

VIPER constructs `StageContext` and passes it to the stage function. The
[context attribute reference](../how-to/stages.md#use-the-stage-context)
lists each field, its value, and the declaration that supplies it.

`stage()` and parsed workspace stage specifications default to `reuse="verified"`.
An exact matching result can replace worker execution after source verification.
Set `reuse="never"` to force fresh computation in a new run. Benchmark confirmation
executes independently of this setting. See
[Reuse a verified stage result](../how-to/stages.md#reuse-a-verified-stage-result).

## Stage configuration and input roots

`stage()` uses the decorated config class's defaults when `config` is omitted.
A custom config with required fields still requires an instance supplying them.
Set `input_roots="download"` when every transitive input must originate in a VIPER
Download stage. Execution calls `verify_download_source_closure()` before stage reuse
or process startup and retains its `DownloadSourceClosureReceipt` in the resolved stage
record. The walk reads the immutable provenance receipts; payload checks belong
to artifact verification.

The [download-and-training program](../../examples/download_training.py) enables
this policy. [Declared file access](../how-to/stages.md#enforce-declared-file-access)
is a separate stage setting that observes supported Python open calls.
Input-root verification establishes provenance origin.

## Metrics and benchmarks

`measure()` defaults to `MetricConfig()`; supply a custom instance when the
calculation has settings.

`metric()` declares a `stateful` or `stateless` metric. `measure()` supplies its config
values and optional recomputation dependencies. `min()` and `max()` select an objective
direction. `benchmark()`, `at_least()`, and `at_most()` declare independent benchmark
confirmation and criteria.

Version 2 of [MetricSpec](../../src/viper/metrics.py) requires a signature.
Existing context functions and stateful classes retain their distinct calling
conventions. Plans require an explicit signature. VIPER rejects earlier records
that omit it.

The first diagnostic profile admits a synchronous function such as
`cosine_similarity(left: GeneProgram, right: GeneProgram) -> float`. Use
one concrete workspace class, defined beside the function or imported
directly by name. All roles are required positional parameters. The plan
retains the names in order, the positional-only prefix, the pinned class
source and the binary64 result type.

The [Lean signature checker](../../lean/MetricSignature.lean) uses keys
from one source. Distinct keys may have identical values.

| Argument to `metric()` | Accepted assignment |
|---|---|
| `joint="allow_aliases"` (default for entity inputs) | A key may fill several roles. |
| `joint="distinct_keys"` | Each role needs a different key. |
| `joint="increasing_keys"` | Keys must increase strictly in parameter order. |

### Verified diagnostic calls

Use [viper.diagnostics](../../src/viper/diagnostics.py) for a typed diagnostic.
The existing context worker continues to reject entity signatures. This
opt-in path runs on one authenticated file in an immutable local snapshot.

1. Call `diagnostics.source` with the original run, attempt, stage, output,
   file identity and a typed output declaration. Authenticate the saved
   inventory and its association with this producer before supplying it.
2. Call `diagnostics.plan` with that source, the inventory identity, a
   `measure(...)` draft, the expected checker identity and named calls.
   An `Invocation(field="similarity", request=(("left", 13), ("right", 15)))`
   assigns keys in signature order. A repeated assignment gets a new field.
3. Pass `diagnostics.new_origin(stage)` to `diagnostics.execute`. Two fresh
   interpreters independently read, verify and score. The parent reserves
   the occurrence file before dispatch. Retry an interrupted attempt with
   a fresh origin. Preserve the returned reference in trusted storage.
4. Use `diagnostics.reload(plan, reference, ...).select("similarity")` to
   recover the exact original field, producer, policy and both observations.
   Reload verifies the record and its bindings without running the metric.
   The plan pins the installed VIPER library version. Run and reload it with
   that version. Use the checker binary identified by the plan. Wrap
   execution and reload in `with diagnostics.session():` to reuse the
   checker digest within this scope. Each child opens the pinned file
   independently. A change in device, inode or file clocks forces hashing
   again. Each worker still authenticates its input and certifies its own
   bank.
5. Pass the reloaded record to
   [`viper.visualization.diagnostic_svg`](../../src/viper/visualization.py).
   The SVG displays each original measurement, including undefined outcomes.
   Regenerate it from the authenticated record whenever needed.

```python
from pathlib import Path
from viper.visualization import diagnostic_svg

Path("diagnostic.svg").write_text(diagnostic_svg(record), encoding="utf-8")
```

For repeated execution of the same plan, create a tuple of distinct owners
with `diagnostics.new_origin(stage)`. Pass that tuple as `origins` to
`diagnostics.execute_many(plan, origins=owners, **paths)`. The path arguments
are `root`, `artifact`, `binary` and `store`. Each isolated worker prepares once
for this group and preserves call order within each owner. The verification
worker scores the first owner last to expose order-dependent metric state.
Both results return in the supplied owner order. Use
`diagnostics.reload_many(plan, references, **paths)` to authenticate the files
and compare their outcomes together. Each reference also works individually.

Every owner is reserved before dispatch. A failed verification prevents
publication of the entire group. A filesystem failure during publication
can leave a subset of verified files. Treat reserved owners as consumed.
Keep groups small enough for one worker response in memory and the
300-second worker timeout. By default both workers exit after the group.

### Keep workers for successive requests

Use this form when owners arrive one at a time for the same stateless plan.
It starts two isolated processes on first use. Each process authenticates the
source and prepares the arguments independently. Later messages contain only
fresh authorizations. Both metrics run again for every observation.

```python
import viper.diagnostics as diagnostics

with diagnostics.session(reuse_workers=True):
    for stage in ("first", "second"):
        owner = diagnostics.new_origin(stage)
        ref = diagnostics.execute(plan, origin=owner, **paths)
        result = diagnostics.reload(plan, ref, **paths)
        print(result.select(plan.calls[0].field).measurement.outcome)
```

Keep one caller, plan, input paths and store per session. Start a new session
if any of these changes or after a worker fails. Every request rechecks the
runtime, implementation, source identity and ordered bindings. In a bitwise
session each sweep must also match the first sweep at each ordinal. Its
trusted reference records that first execution ID and a digest of the ordered
outcomes. Retain each reference separately from the measurement file.
Absolute and attribution policies keep their own numerical rules.

Both session forms remember the last successful Lean comparison. A hit
requires the same verified executable observation, plan digest, bindings,
zero flags and actual outcome words. Changed inputs require fresh verification.
All owners retain their own measurements and verification executions.
With worker reuse enabled, the parent also retains the latest published
group and its encoded bytes. Workers continue to return complete replies.
Identical bodies can share immutable observations after the fresh owner and
execution checks. Reload authenticates the files even on a cache hit. Keep
groups small enough for the previous and current groups to coexist in memory.
The context manager clears the group and reaps the workers on exit.

`record.fields` derives its scores from the original measurement. The
`address` on a selected field identifies the run, attempt, stage, file and
zero-based ordinal. Preserve the original reference to authenticate those
coordinates. See the [Lean guarantees](../explanation/lean-provenance.md).

The first profile uses a frozen slotted value with immutable byte and string
tuple fields, a fresh array header, one shared axis, natural keys and a
stateless synchronous callable. It accepts the default metric configuration.
A missing source, invalid row or failed execution produces no measurement.
With `domain="zero_norm"`, a verified zero vector requires the metric to raise
`diagnostics.ZeroNorm` at entry. Both workers must return that reason alone.

| Policy | Required agreement after all bindings pass |
|---|---|
| `bitwise` (default) | The two finite binary64 words match, including signed zero. |
| `portable_cosine` | Lean accepts both words against the exact cosine of the bound binary32 inputs, or verifies a zero norm. |
| `absolute` | Their exact absolute distance is at most 10⁻¹². |
| `attribution` | Both outcomes are eligible. This carries no numerical equivalence claim. |

### Portable cosine

Choose `policy="portable_cosine"` and `domain="zero_norm"` for a two-argument
metric over the control-fit profile. Both workers must propose the nearest
binary64 cosine, with ties to even and exact zero represented by +0.0.
A zero norm requires `diagnostics.ZeroNorm`. Ordinary BLAS reductions can
miss the required word. A disagreement fails the entire group before
publication, even if both workers proposed the same wrong word.

Independent reload checks the original source and the recorded words again.
Within a session VIPER can reuse a numerical decision for identical inputs
and outcomes. Every occurrence still passes ownership and binding checks.
The guarantee concerns scores. Runtime identities, record bytes and plots
can vary across machines.

### Diagnostic proof boundaries

[Delivery](../../lean/Delivery.lean) and the [wire bridge](../../lean/Bridge.lean)
define entry. [CertifiedEntry](../../lean/CertifiedEntry.lean) and
[Diagnostic](../../lean/Diagnostic.lean) establish the following limits.

* Each worker starts one private Lean process. It checks every distinct
  ordered assignment as a batch and certifies the complete immutable bank
  once via the [packed codec](../../lean/FrameCodec.lean). The worker
  closes the checker before metric entry, keeps the exact objects and
  calls the metric for every occurrence. Changing the plan or worker starts
  over. The maximum checker message body is 8 MiB. Oversized frames fail
  before entry.
* `repeat_eq` assumes the same operations on immutable inputs.
  `replacement_iff` states the additional requirement for another kernel.
  Logging the environment alone gives no floating-point equivalence theorem.
* `first_iff` permits one comparison for identical outcomes. The verifier
  checks the ownership and witnesses of every occurrence first. Distinct
  bindings or outcome words require separate decisions. The exact integer
  comparison uses units of 2⁻¹⁰⁷⁴ after decoding the binary64 words.
* The model assumes faithful decoding, trusted worker isolation, stable
  arguments and correspondence between actual execution and its receipts.
  The tests exercise those Python obligations. Trust the approved plan,
  checker digest and owner reference independently of the returned record.

See [Define metrics and benchmarks](../how-to/metrics-and-benchmarks.md).

## Inputs, artifacts, and HTTP

For a single file, use `output(relative_path="values.npz", data_role=DataRole.TRAIN)`
from [viper.outputs](../../src/viper/outputs.py). VIPER verifies the byte count
and SHA-256. The path names the output within its run. Downstream stages read
the verified content through `context.input_file(name).open()`.

Supply `loader=` for format-specific checks. Bundles and `resume_state` require
an explicit loader. VIPER records its source and runs it in an isolated worker.
Saved runs retain their original loader declarations.
`viper.authoring.input()` selects local bytes. `viper.authoring.download()` combines
`HttpRequestSpec`, outputs, and an optional workspace HTTP implementation.
Omit `policy` to derive a frozen, single-origin `HttpRetrievalPolicy` from the
requests. Public HTTPS retrievals may follow HTTPS cross-host redirects; public
downloads default to a six-hour transfer deadline and 60-second inactivity
limit. Supply a policy explicitly for multiple initial origins or other limits.

Import `DataRole` from `viper.roles`. Its four values serialize as `train`,
`tune`, `test`, and `benchmark`. The enum supplies the Python
members `TRAIN`, `VALIDATION`, `TEST`, and `BENCHMARK`. The roles form
an ordered restriction hierarchy; output roles preserve at least the
restrictions of their inputs.

Import `artifact` from `viper.artifacts`:

| Selection | Source of the identity |
| --- | --- |
| `artifact(result.path)` | The run result returned by `execution.run()`. |
| `artifact(saved_yaml_path)` | The printed path to the run's canonical `resolved.yaml`. |
| `artifact(selected_catalog_row)` | An item returned by `catalog().artifacts(ArtifactQuery(...))`. |
| `artifact(run_ref, stage_id, artifact_name)` | An exact named output in the selected run. |

The run forms select the frozen estimator when both names are omitted. A
benchmarked estimator requires passed benchmark evidence. The accessor discovers the
registered canonical result when available; otherwise supply its exact reference. Open a
file with `.open()`; bundle members use their exact relative names. Immutable
value types live in `viper.artifact_values`. The advanced `artifact_reference()`
and `artifact_path()` helpers live in `viper.artifacts`. The path helper requires
an active storage workflow. Stage contexts and metric readers use the same
file values; output sinks remain paths.

See the [complete training, publication, and inference programs](../how-to/cloud-storage.md#execute-with-cloud-publication)
for the source of every input and the storage lifetime.

See [Load local and HTTP inputs](../how-to/inputs.md).

## Catalog and knowledge

`viper.catalog.catalog()` opens the derived local catalog. Its `runs()`, `artifacts()`,
`measurements()`, and `benchmarks()` methods accept typed query models.
Successful execution automatically registers its verified result with
`Catalog.register_run(CatalogRunSource(...))`, preserving other indexed records.
`Catalog.refresh()` rebuilds the index from the explicitly supplied sources.
See [automatic registration and refresh](../how-to/catalog-knowledge-mcp.md#build-the-local-catalog).
A catalog measurement and a bound diagnostic expose the same
[`MeasurementAddress`](../../src/viper/metrics.py). The ordinal counts
nonblank measurement records in the original file before filtering or
pagination. Reuse preserves the producer address. Use `catalog-refresh`
to rebuild a derived index from a previous release.
All run-backed queries accept exact `run_ids`.
`viper.artifacts.artifact_storage(artifact, root=None)` observes a selected
`CatalogArtifact` through local metadata and returns `ArtifactStorageStatus`.
The typed `api.artifact_status()` operation selects it by full run ID and optional
artifact name, or accepts an `ArtifactQuery` and returns a
`CatalogPage[ArtifactStorageStatus]`. `artifact_storage_many()` observes catalog
rows together, sharing copy reads by byte identity. Each status carries the
inspection workspace used to interpret registered local paths. See [storage observations](../how-to/catalog-knowledge-mcp.md#inspect-artifact-storage)
for per-member policy, local-copy states, and historical backing evidence.
`viper.knowledge.knowledge()` opens the immutable knowledge publisher;
`catalog().knowledge` opens exact and similarity queries over indexed knowledge records.
`catalog().refresh_knowledge()` replaces knowledge rows and retains the execution
and stage-reuse indexes. The `knowledge_refresh` API operation uses this path.

See the [measured-vector program](../tutorials/knowledge-search.md) for complete
publication and retrieval. [Scientific Markdown journals](../how-to/journals.md)
are captured after successful runs by default; `publish_run_journal` captures
edited notes explicitly. `knowledge_refresh` indexes the already published
knowledge records. Journal parsing and encoding belong to publication.

## Public modules

| Module | Owns |
| --- | --- |
| `viper.api` | Typed operations, dispatch, discovery, and JSON encoding |
| `viper.authoring` | Experiment, variant, stage, input, and immutable plan construction |
| `viper.config` | Built-in extensible stage and metric config classes |
| `viper.outputs` | Typed output declarations and required output names |
| `viper.inputs` | Local, same-run, and stored input references |
| `viper.ids` | Validated run IDs and user-assigned names |
| `viper.repository` | Workspace initialization, source identification, and path resolution |
| `viper.stages` | Stage specifications, decorators, contexts, and invocation evidence |
| `viper.experiments` | Frozen experiments, variants, factors, levels, and replicates |
| `viper.runs` | Run plans, attempts, and terminal run records |
| `viper.artifacts` | Saved-run artifact selection, storage observation, and managed retrieval |
| `viper.artifact_values` | Immutable file values, resolved artifacts, and pointers |
| `viper.roles` | Scientific data-use roles |
| `viper.references` | Hash-bound references to separately stored values |
| `viper.metrics` | Metric decorators, specifications, measurements, and receipts |
| `viper.benchmark` | Benchmark specifications, criteria, comparisons, and results |
| `viper.http` | Requests, policies, implementations, retrievals, and HTTP context |
| `viper.runtime` | Environments, startup controls, and observed runtime context |
| `viper.randomness` | Python, NumPy, PyTorch, and optional JAX randomness state |
| `viper.resume` | Optimizer, DataLoader, and combined resume-state records |
| `viper.execution` | Run, retry, batch, benchmark, and restore operations |
| `viper.execution.results` | Returned records, paths, and per-run batch outcomes |
| `viper.execution.errors` | Run, benchmark, and restore exceptions |
| `viper.restoration` | Artifact restore selectors and results |
| `viper.catalog` | Verified-run indexing and exact evidence queries |
| `viper.knowledge` | Typed scientific knowledge publication and models |
| `viper.journals` | Exact scientific Markdown passages, pinned encoding, and saved-run publication |
| `viper.inspection` | Plan diff, run comparison, status, and lineage models |
| `viper.evidence` | Verified files, artifacts, runs, and source acceptance policy |
| `viper.verification` | Run, artifact, pointer, and benchmark verification |
| `viper.serialization` | Canonical YAML and JSON encoding and parsing |
| `viper.storage` | Immutable publication and retrieval |
| `viper.cloud` | Provider-neutral cloud publication, restore, and verification |
| `viper.retention` | Verified release of local copies of cloud-backed run artifacts |
| `viper.test_impact` | Repository-neutral selection from source declarations to observing tests |
| `viper.gcs` | Google Cloud Storage provider and publish-restore probing |
| `viper.huggingface` | Hugging Face repository provider |

## ViperCloud

Select the repository once in `viper.toml`. VIPER constructs `ViperCloud` internally
and keeps provider construction out of run, retry, restore, benchmark, export,
authoring, preflight, and retention calls. Repository configuration leaves publication
local. Setting `[storage].destination` to a `viper://` workspace selects cloud
publication.

```toml
[storage]
destination = "viper://machina/weekend_models"

[viper_cloud]
provider = "gcs"
bucket = "mantra-mlfg-prod-uscentral1-8e7a"
prefix = "viper"
```

For Hugging Face, set `provider = "huggingface"`, `repository = "owner/repo"`, and
`repo_type = "dataset"` (or `model`/`space`). Both adapters implement the internal
`ViperCloudProvider` contract. Consumers receive provider-specific immutable refs,
while `ViperCloud` owns publication, materialization, listing, and verification.

Cloud interface consolidation uses these existing owners:

| Retired helper | Replacement |
| --- | --- |
| `ViperCloud.resolved_files(destination, sources)` | `publish(destination, sources)` returns a snapshot and its members; `references.resolve_snapshot_file_ref(snapshot, member)` constructs each exact reference. |
| `ViperCloud.for_snapshot(root, snapshot)` | `ViperCloud.for_reference(root, snapshot)` accepts either a cloud file or snapshot reference. |
| `ViperCloud.file_ref(snapshot, path)` and provider `file_ref()` | `references.snapshot_location(snapshot, path)` constructs the provider-specific location. |

`ViperCloud.verify_copy()` checks a complete copy's destination, exact inventory,
and payload bytes. Publication and later copy rechecks share this owner.
`verify_file()` checks one exact file without requiring a materialized output path.
`storage.import_publication_copies()` additionally restores files and registers
backing proofs for future access.

Native cloud runs durably queue original snapshots and return locally verified,
unchanged references. `publication_path` in freeze/run/retry/benchmark results locates
pending, complete or failed publication. `storage.workflow(root)` owns related actions;
native children borrow it. `storage.offload` controls automatic local retention and
defaults to false, independently of publication destinations. The shared resolver uses
resident originals or cache before restoring missing bytes from verified backing.

Older synchronous cloud publications may retain `resolved.ref.yaml` beside their
terminal record. The `execution.promote_run_to_cloud()` function copies a
completed graph while preserving its original documents and outputs. The
returned cloud run reference has the original byte count and SHA-256. The promotion journal is saved under `.viper/promotion/<operation-digest>/`.
The destination discovery namespace contains verified copy records and original
dependency evidence. A receiving workspace configured for that destination
resolves missing original references automatically, including Git membership
proofs. Publication independently verifies the graph in a temporary workspace;
it preserves the source workspace and retention settings. To verify and import
complete copies explicitly, use `storage.import_publication_copies()`.

`artifact()` accepts a discoverable canonical result path or an exact original
run reference. `catalog().sync()` verifies and indexes newly discovered runs
and benchmarks, preserving existing entries. The CLI equivalent is
`catalog-sync`; MCP exposes `catalog_sync` in execute mode.
New native cloud-managed runs use direct queued publication.

For standalone files, `ArtifactStore().write(files)` publishes the mapping's
exact logical keys and returns immutable references. Use `read(reference)`,
`read("inputs/file.ref.json")`, or `read("datasets/file.bin")` to retrieve bytes.
`reference()` accepts the same selectors without retrieving the payload.
Logical keys are exact workspace-scoped matches; multiple distinct original
references require explicit selection. `resolve()` returns a verified local path.


`execution.promote_run_to_cloud()` also accepts `policy=RunPromotionPolicy(...)`
and `limits=TransferLimits(...)`. Both types are defined in `viper.storage`.
The policy's `hosts` tuple names the additional repositories. The limits supply
`staging_bytes`, `cache_bytes`, and `connections`. This form accepts one source
run or a tuple of source runs and returns a tuple of additional `RunResultRef`
objects, ordered by host and then by source run, preserving each original byte
count and SHA-256. Both forms use the same snapshot publisher and discovery
records. `required_files` names exact files that discovery must reach.
`trusted_source_repositories` permits additional pinned code used by the verifier.
A separate process owns its caches, connection pool, and durable progress. It
verifies the source graph and the exact bytes and complete membership of each
destination copy. Cold recovery through ordinary readers is exercised by
separate acceptance tests. Existing publications and default settings remain
unchanged. See the
[additional-host guide](../how-to/cloud-storage.md#publish-to-additional-hosts).

Use `ArtifactStore.write()` and `read()` to check the configured cloud destination. See
[Workspace and cloud paths](protocol.md#workspace-and-cloud-paths) for the object-key
contract. Native cleanup is queued after successful whole-workflow completion and
verified publication. The worker rechecks current retention, readers and exact ownership.

The [cloud guide](../how-to/cloud-storage.md) shows provider setup, ordinary
publication, promotion, restoration, and explicitly requested local eviction.
The [portable export program](../../examples/export_run.py) demonstrates
the local `export_run()` and `verify_run_bundle()` workflow.

## Select observing tests

`viper.test_impact.select_tests()` follows application-supplied declaration
relationships and returns `TestSelection.tests` and `TestSelection.unresolved`.
The [test-selection guide](../how-to/test-selection.md) includes a complete
accepted and unresolved example and distinguishes the wheel API from the
checkout-owned CodeQL adapters.

## Typed operations

`viper.api` defines each operation name, request model, success model, failure model,
schema registry, handler registry, and JSON encoder. The CLI maps onto the same
operations.

| Operation | Request | Success | CLI |
| --- | --- | --- | --- |
| `validate_stage` | `ValidateStageRequest` | `ValidateStageSuccess` | `validate-stage` |
| `validate_resolved_stage` | `ValidateResolvedStageRequest` | `ValidateResolvedStageSuccess` | `validate-resolved-stage` |
| `validate_run_spec` | `ValidateRunSpecRequest` | `ValidateRunSpecSuccess` | `validate-run` |
| `preflight` | `PreflightRequest` | `PreflightSuccess` | `preflight` |
| `freeze_stage_plan` | `FreezeStagePlanRequest` | `FreezeStagePlanSuccess` | `freeze-stage-plan` |
| `execute_stage` | `ExecuteStageRequest` | `ExecuteStageSuccess` | `stage` |
| `run` | `RunRequest` | `RunSuccess` | `run` |
| `run_many` | `RunManyRequest` | `RunManySuccess` | `run-many` |
| `retry` | `RetryRequest` | `RetrySuccess` | `retry` |
| `execute_benchmark` | `ExecuteBenchmarkRequest` | `ExecuteBenchmarkSuccess` | `execute-benchmark` |
| `export_run` | `ExportRunRequest` | `ExportRunSuccess` | `export-run` |
| `env_doctor` | `EnvDoctorRequest` | `EnvDoctorSuccess` | `env doctor` |
| `restore` | `RestoreRequest` | `RestoreSuccess` | `restore` |
| `artifact_policy` | `ArtifactPolicyRequest` | `ArtifactPolicySuccess` | `artifact-policy` |
| `artifact_status` | `ArtifactStatusRequest` | `ArtifactStatusSuccess` | `artifact-status` |
| `plan_diff` | `PlanDiffRequest` | `PlanDiffSuccess` | `plan-diff` |
| `lineage` | `LineageRequest` | `LineageSuccess` | `lineage` |
| `status` | `StatusRequest` | `StatusSuccess` | `status` |
| `publication_status` | `PublicationRequest` | `PublicationStatusSuccess` | `publication-status` |
| `retry_publication` | `PublicationRequest` | `RetryPublicationSuccess` | `retry-publication` |
| `compare_runs` | `CompareRunsRequest` | `CompareRunsSuccess` | `compare-runs` |
| `verify_run` | `VerifyRunRequest` | `VerifyRunSuccess` | `verify-run` |
| `verify_benchmark` | `VerifyBenchmarkRequest` | `VerifyBenchmarkSuccess` | `verify-benchmark` |
| `verify_pointer` | `VerifyPointerRequest` | `VerifyPointerSuccess` | `verify-pointer` |
| `get_schema` | `SchemaRequest` | `SchemaSuccess` | `schema` |
| `get_capabilities` | `CapabilitiesRequest` | `CapabilitiesSuccess` | `capabilities` |
| `init_workspace` | `InitWorkspaceRequest` | `InitWorkspaceSuccess` | `init` |
| `catalog_refresh` | `CatalogRefreshRequest` | `CatalogRefreshSuccess` | `catalog-refresh` |
| `catalog_sync` | `CatalogSyncRequest` | `CatalogSyncSuccess` | `catalog-sync` |
| `search_runs` | `SearchRunsRequest` | `SearchRunsSuccess` | `search-runs` |
| `search_artifacts` | `SearchArtifactsRequest` | `SearchArtifactsSuccess` | `search-artifacts` |
| `search_measurements` | `SearchMeasurementsRequest` | `SearchMeasurementsSuccess` | `search-measurements` |
| `search_benchmarks` | `SearchBenchmarksRequest` | `SearchBenchmarksSuccess` | `search-benchmarks` |
| `knowledge_refresh` | `KnowledgeRefreshRequest` | `KnowledgeRefreshSuccess` | `knowledge refresh` |
| `publish_run_journal` | `PublishRunJournalRequest` | `PublishRunJournalSuccess` | `knowledge journal` |
| `search_knowledge` | `KnowledgeSearchRequest` | `KnowledgeSearchSuccess` | `knowledge search` |
| `publish_knowledge` | `PublishKnowledgeRequest` | `PublishKnowledgeSuccess` | `knowledge publish` |

Python callers may invoke an operation directly or send untyped input through
`dispatch()`:

```python
from viper.api import ValidateStageRequest, dispatch, validate_stage

result = validate_stage(ValidateStageRequest(path="stage/spec.yaml"))
discovery = dispatch("get_capabilities", {})
```

`dispatch()` validates the input through `REQUEST_REGISTRY`, invokes the registered
handler, and returns one typed success or `ViperFailure`.

## Failures and discovery

Every success contains `status="ok"`, its operation name, and warnings. Expected
operation failures use `ViperFailure` with an origin, stable code, public message,
redacted details, and warnings.

Expected failures share one classification across operations. Missing files use
`not_found`; input/output errors use `io_failed`; malformed documents
use `invalid_document`; verification and publication failures retain their own
codes. This replaces earlier endpoint-specific classifications that sometimes
reported file access errors as verification or publication failures. Public messages
are safe descriptions, not a stable sentence-level interface: callers should use
`operation`, `code`, and structured details. Execution failures still retain durable
run, attempt, journal, and publication identities. Unexpected exceptions propagate
to direct Python callers; `dispatch()` returns a redacted `internal_error` result.

Use the CLI to list installed operations and inspect a schema:

```bash
viper --json capabilities
viper --json schema RunPlan
```

See the [CLI reference](cli.md) for command groups and the [formal
protocol](protocol.md) for serialized records.

For MCP setup and connection-specific schemas, see [the agent interface](agents.md).
