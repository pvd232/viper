# Train, publish, retrieve, and offload cloud-backed artifacts

This guide trains the CPU quickstart, publishes its output, and opens that
same model for inference in a separate Python process. VIPER manages cloud
transfers, verification, reader protection, and local file removal.

```text
Train (execution.run)
    -> saved resolved.yaml + local catalog + queued publication
    -> verified cloud copy
    -> artifact(run_path).open()
    -> inference
    -> automatic local offload
```

Work from the root of the [installed source checkout](../../README.md#install-viper).
Use an existing cloud bucket or repository and authenticate before training.

## Choose a repository and destination

Every workspace must declare a destination. If an existing `viper.toml` omits
it, add `destination = "local"` under `[storage]` to keep results on disk, or
configure a cloud destination as shown below.

Install the selected cloud integration in your activated environment
(`viper-provenance[torch,gcs]` or `viper-provenance[torch,hf]`).
For GCS, authenticate:

```bash
gcloud auth application-default login
```

The GCS client uses [Application Default Credentials](https://cloud.google.com/docs/authentication/set-up-adc-local-dev-environment).
Select a bucket your account can access. Save the following as `viper.toml`
at the workspace root, replacing the bucket and destination with your own values:

```toml
[workspace]
schema_version = 2

[storage]
destination = "viper://researcher/model_runs"
offload = true

[viper_cloud]
provider = "gcs"
bucket = "your-existing-bucket"
prefix = "viper"
```

For Hugging Face, [authenticate with the installed Hub client](https://huggingface.co/docs/huggingface_hub/en/guides/cli#hf-auth-login)
and select an existing repository you can write. Use this `viper.toml` instead:

```bash
hf auth login
```

```toml
[workspace]
schema_version = 2

[storage]
destination = "viper://researcher/model_runs"
offload = true

[viper_cloud]
provider = "huggingface"
repository = "your-account/your-evidence-repository"
repo_type = "dataset"
```

`repo_type` also accepts `model` and `space`. Keep credentials outside committed
configuration. Set `destination = "local"` to keep ordinary runs local even
with a cloud repository configured.

## Execute with cloud publication

The existing [CPU quickstart](../../examples/cpu_quickstart.py) defines a
training stage named `train`. Its output mapping's `model` declaration saves
`model.json`, and its variant selects that output as the estimator.
The experiment ID is `cpu_quickstart`, the variant ID is `baseline`,
and VIPER assigns a new run ID when `plan()` is called.

Save this complete training driver as `train_cloud.py` at the workspace root.
It executes the committed experiment and reports the current publication state. Use the [locked repository environment](../tutorials/getting-started.md#install-the-repository);
`plan()` captures its source and local environment.

```python
from examples.cpu_quickstart import study
from viper import execution
from viper.authoring import plan
from viper.storage import publication_status

if __name__ == "__main__":
    draft = plan(experiment=study)
    result = execution.run(draft)

    print("Run ID:", result.run_id)
    print("Run YAML:", result.path)
    assert result.publication_path is not None
    print("Publication operation:", result.publication_path)

    status = publication_status(result.publication_path)
    if status.status == "failed":
        raise RuntimeError(status.error or status.status)
    print("Publication:", status.status)
```

```bash
python train_cloud.py
```

Copy the actual path printed after `Run YAML:`. It has the following layout:

```text
experiments/cpu_quickstart/runs/baseline/<run-id>/resolved.yaml
```

`execution.run()` saves the frozen plan, runs and verifies the computation,
registers the result in the local catalog, and admits publication to the
durable worker. The worker uploads the completed outputs and verifies their
cloud copies. `publication_status(path)` returns the current state immediately.
`publication_copies(path, source)` returns an empty tuple while a snapshot
is pending. The worker continues after the driver exits. Before removing
the workspace or retiring its VM, run `viper save` and require `complete`.
A pending publication can still fail after the experiment exits.
Physical cleanup can finish afterward. The run's canonical YAML, immutable
references, and catalog entries remain available.

## Download, infer, and release

Save the following as `infer_cloud.py` in the workspace root. Paste the
actual YAML path printed by the training driver when prompted. The quickstart
saves a JSON object with the fitted coefficient `weight`. The input values
are defined in this program.

```python
import json
from pathlib import Path

from viper import artifact

run_path = Path(input("Run YAML path: ").strip())
batch = [4.0, 5.0, 6.0]

with artifact(run_path).open() as stream:
    weight = json.load(stream)["weight"]
    predictions = [weight * x for x in batch]

print(predictions)
```

```bash
python infer_cloud.py
```

The predictions are approximately `[8.0, 10.0, 12.0]`. The same code works
whether the model bytes are already local or must be retrieved from cloud
storage. The context protects the file while inference uses it. With offload
enabled, successful exit makes the local payload eligible for removal once
the worker's verification, retention, and reader checks pass.

### Discover a model in the catalog

The catalog is a local index. Use it when the run path is unknown.
In a different workspace, synchronize published results first with
`catalog().pull()`. This complete alternative program searches for models
from the quickstart's declared experiment and output name, prints their run
IDs, stage IDs, and artifact names, and lets the user choose one.

```python
import json

from viper import artifact
from viper.catalog import ArtifactQuery, catalog
from viper.roles import DataRole

index = catalog()
index.pull()
query = ArtifactQuery(
    experiment_id="cpu_quickstart",
    artifact_names=("model",),
    data_roles=(DataRole.TRAIN,),
)
models = []
while True:
    page = index.artifacts(query)
    models.extend(page.items)
    if page.next_cursor is None:
        break
    query = query.model_copy(update={"cursor": page.next_cursor})

if not models:
    raise RuntimeError("Train and index a quickstart model first")
for number, candidate in enumerate(models):
    print(number, candidate.run_id, candidate.stage_id, candidate.artifact_name)

selection = int(input("Model number: "))
if not 0 <= selection < len(models):
    raise ValueError("Model number is outside the displayed range")

batch = [4.0, 5.0, 6.0]
with artifact(models[selection]).open() as stream:
    weight = json.load(stream)["weight"]
    predictions = [weight * x for x in batch]
print(predictions)
```

A catalog artifact supplies its immutable run reference and exact stage and
output names. The saved YAML form instead selects the frozen plan's estimator.
For another output, call `artifact(run_path, name)`. If several stages
use the same name, supply `artifact(run_path, name, stage=stage_id)`.
To reuse a benchmarked estimator, supply confirmation for the same run.
VIPER accepts `verified` when the benchmark checks reproducibility alone and
`passed` when the benchmark also specifies performance criteria.
Missing or failed confirmation prevents reuse.
The accessor discovers its registered canonical result when available; supply
`benchmark_result` explicitly for separately available evidence. See
[benchmark confirmation](metrics-and-benchmarks.md).
Use `trusted_source_repositories` for additional approved source repositories.

### Follow an artifact through the workflow

| Point in the workflow | Local payload | Cloud publication |
| --- | --- | --- |
| Training finishes writing an output | VIPER registers the completed original in place. | The durable worker can begin uploading while later computation continues. |
| Inference, evaluation or diagnostics still use it | Readers use the available local bytes. | Upload and verification continue independently. |
| The whole driver succeeds | Current readers and keep preferences still protect required bytes. | Collection closes; required copies and discovery records must be available. |
| Offload becomes eligible | The worker may delete the exact managed local copy. Inventory and references remain. | Verified backing supplies future restoration. |
| A later workflow requests an absent payload | The resolver downloads, verifies and installs it in the store before returning a path. | The existing published artifact is reused. |

The worker queues cleanup for reconsideration; it checks current policy and
readers when removing a file. Cleanup requires successful closure of the whole
driver and all publication and reader conditions. Keep related calls in the same
outer workflow when their local files should remain available between calls.

### Local availability and retention

Viper returns a verified resident original or shared store payload first. Only a
missing payload needs restoration. Exact-artifact preferences are `inherit`, `keep`
and `offload`; `inherit` follows the current global setting. Use
`retention.set_artifact_policy(run_path, "keep", artifact="atlas")` for a saved run, or
`retention.set_artifact_retention(snapshot, selection, preference)` for an exact
snapshot. The CLI uses the same run ID and artifact selector as inspection:

```bash
viper catalog retention RUN_PATH atlas keep
viper catalog retention RUN_ID atlas keep
viper catalog retention RUN_ID download.atlas offload
viper catalog retention RUN_ID atlas inherit
viper --json catalog locate atlas --run RUN_ID
```

Use a full run ID from `viper catalog artifacts`. A bare output name must be unique
across the run; a stage-qualified name selects one exact output. Both the run ID and saved run path forms require an explicit artifact name. These commands
change local retention policy. A bundle preference covers its complete membership.

- `keep` saves the preference before resolving every member and returns only
  after verified local availability. A subsequent resolution failure leaves
  keep saved, so inspect local coverage separately.
- `offload` permits eligible managed copies to be removed; it leaves shared keep
  subscribers and temporary reader holds in force.
- `inherit` follows the current `storage.offload` setting. The workspace default
  is `false`, meaning keep; changing that setting changes inherited policy.

The status table separates saved **PREFERENCE** from the artifact's own resolved
**POLICY**. Shared-byte permission is a further check: one keep subscriber can
preserve bytes for an artifact whose own policy allows offload. That artifact
can show `LOCAL 1/1 shared`; `--paths` and JSON expose per-member permission.
With the keep workspace default, `inherit` and `keep` both resolve to
`POLICY keep`, even though their saved choices differ.

Policy selection and producer verification run synchronously. Keep then resolves
and verifies all members; restore also waits for its selected copies. Large local
hash checks and copies can remain quiet until the final result. The current CLI
has no per-byte progress meter. GCS clients support optional operation-boundary
callbacks, while the CLI policy resolver creates clients without a progress sink.
The [policy operation](../../src/viper/retention.py),
[storage resolver](../../src/viper/storage.py), and
[CLI dispatch](../../src/viper/cli.py) define this behavior.

Offload and inherit wake the existing detached worker after saving the preference.
Uploads and eligible cleanup continue there. During `viper save`, progress shows
the number of complete snapshots and their verified bytes on interactive stderr.
When custom metadata is absent, a retry
checks the actual generation against the expected SHA-256 and size. Conflicting
metadata or different bytes still fail verification. Use `publication progress` for the
saved operation, and `publication retry` for an existing failed operation.
The [CLI guide](../reference/cli.md#set-artifact-policy) connects discovery,
inspection, policy changes, and output modes.

Automatic cleanup runs in the same worker after successful whole-driver completion,
closed publication collection, verified required copies and completed discovery registration. It also
requires current offload permission, completed readers and an unchanged owned file.
Busy or retained files remain local. Cleanup requires an exact owned file binding.
Inventory, reference and recovery metadata survive removal.

The advanced helpers in `viper.artifacts` expose immutable references through
`artifact_reference()` and verified paths through `artifact_path()`. The path helper
requires the enclosing `workflow`, which protects the file through its
consumer's use. Ordinary native stages already have that protection. Physical paths may
change after restoration; serialized references remain unchanged.


For a saved YAML path, the accessor discovers its containing workspace.
For a reference or catalog row, it discovers the current workspace; pass
`root=root` to select another workspace. The selector returns an `Artifact`.
Open a single file with `.open()` or a bundle member with
`.members["weights.bin"].open()`. Opening a file restores missing bytes from
verified cloud backing and protects the seekable read-only stream.
The stream context owns the read scope. With `storage.offload = true`, successful
exit queues eligible local copies for removal. Verified backing, retention and
active-reader checks govern deletion. Use an enclosing `workflow(root)` to keep
shared files available across several reads or to publish inference outputs.
The application manages the loaded model's memory.
Open each bundle member independently through its relative name. The resolver
materializes the selected file on demand. Producer and benchmark evidence
verification still performs its required payload checks.

Unrestricted stages bind same-run producer inputs from their sealed snapshot
inventories and resolve payloads when the scientific function opens them.
Declared-file observation, external input capture and prior-run evidence
preflight can still require eager access. Recomputed metrics receive exact
immutable dependency references and relative member names; their independent
workers verify every dependency before measurement using the shared resolver.
Full-run verification may check unused payloads independently of stage access.

### Restore on another machine

The catalog and storage registry are workspace-local. Cloud publication writes
individual snapshot copies, original inventories, verified file references and
Git membership locators in the configured workspace's discovery namespace.
Canonical run and benchmark paths point to their original immutable references.
The publication worker registers these records before reporting completion.

Copy the producer's `viper.toml` cloud settings to the receiving workspace,
and authenticate to the same repository. A receiving machine can start with only this configuration. Use the
workspace-relative result path printed by the training driver. A fresh Git
checkout may already contain the terminal YAML files. VIPER recovers the original
cloud-backed references and inventories and verifies those local bytes against
them; copying the producer's local registry or synchronizing the catalog is
unnecessary for individual artifact access. For the quickstart:

```python
import json

from viper import artifact

run_path = input("Published relative run path: ").strip()
trusted = frozenset({input("Approved source repository URL: ").strip()})
with artifact(run_path, trusted_source_repositories=trusted).open() as stream:
    weight = json.load(stream)["weight"]
    predictions = [weight * x for x in [4.0, 5.0, 6.0]]
print(predictions)
```

To check the run in a fresh workspace while the producer is offline, use
`from viper import api, metrics, runs`. Resolve the published path with
`run = runs.resolve(run_path)`, then call
`api.verify_run(run=run, trusted_source_repositories=trusted)`.
VIPER authenticates each recorded metric and restores its original reference
in the receiving workspace. You can then use `metrics.load(measurement_ref)` with
the original measurement reference, even after closing the cloud reader. The snapshot
includes checks available at publication time. Later audits stay in the
workspace where they ran. Older snapshots that omit the metric evidence
cannot restore those records on their own.

A saved immutable run reference works as well. Discovery preserves its original
workspace, snapshot, and file identity. When several original references share
a result path, select the exact reference.
Git owns executable source. The run plan pins a repository and commit when it
is frozen. VIPER reads executable source from that commit in the approved local
Git history or retrieves it from the approved Git remote. Freezing and local
admission reject commits outside HEAD ancestry and origin-tracking history.
Cloud membership proofs
establish file identity for evidence recovery; they cannot authorize execution.
Artifact retrieval and local catalog queries require no checkout. Full verification
that executes loaders requires Git access to their pinned commit.

To verify and index published runs, call
`catalog().pull(trusted_source_repositories=trusted)` or
`viper catalog pull --trust <approved-source-url>`. Existing catalog queries
use the local index.

The resolver checks an original inventory before accessing an individual
file. It verifies the selected cloud member's size and digest before using
its bytes. Local eviction requires verified backing and current retention permission.
The existing `storage.import_publication_copies()` helper verifies and
imports complete copies when explicitly requested.

Applications requiring an attached GCP identity can pass explicit `PublicationTarget`
records to the outer `workflow`. `google_project_id` and `gcp_service_account` select
the named attached credentials exclusively; nested default scopes inherit those
targets. Keep credential secrets outside records and configuration.

## Publish files from an application

An outer workflow protects related reads and publishes completed files from
application code. This program uses the saved quickstart model to produce a
prediction file and publish it under the configured cloud destination.

```python
import json
from pathlib import Path

from viper import artifact
from viper.storage import (
    publication_status,
    ArtifactStore,
    workflow,
)

run_path = Path(input("Run YAML path: ").strip())
with workflow() as storage_work:
    with artifact(run_path).open() as stream:
        weight = json.load(stream)["weight"]
        predictions = [weight * x for x in [4.0, 5.0, 6.0]]

    path = storage_work.root / "results/predictions.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(predictions))
    references = ArtifactStore().write(
        {"results/predictions.json": path},
    )

status = publication_status(storage_work.operation_path)
if status.status == "failed":
    raise RuntimeError(status.error or status.status)
print(references["results/predictions.json"].model_dump_json())
print(status.status)
```

The nearest enclosing `viper.toml` defines the workspace. Use
`workflow(root=other_workspace)` to select it explicitly. The active workflow
owns the complete publication target set; `destination=` on a new workflow
overrides the configured storage destination. Calls without a workflow infer
the root and publish synchronously. Inside a workflow, omit the destination
to inherit its targets; a conflicting explicit destination is rejected.

Publication enrolls the completed prediction file as a managed output. Its
reference survives offload. The outer workflow retains reader protection until
it closes, and upload failure preserves the local source. Keep the disk
available until publication completes. A queued upload requires a surviving
source or verified backing. Use `retry_publication()` with the existing operation
path after resolving a publication failure.

Read a standalone publication by its exact key in the configured workspace:

```python
from viper.storage import ArtifactStore

data = ArtifactStore().read("results/predictions.json")
```

A saved reference document (such as `inputs/embeddings.ref.json`) or an
explicit immutable reference pins a particular version. If the logical key
matches several original references, select an exact one instead. Discovery
reads snapshot metadata, not unrelated file payloads.

## Register a saved run for publication

Use `from viper import runs` and call
`registration = runs.register_for_publication(run)` to include a saved run
in the workspace publication workflow. Pass the same key you would use with
`runs.resolve(run)`, such as a manifest path, an indexed run ID, a cloud URI
or a saved reference.

VIPER verifies the run and registers the snapshots it needs. An active
`storage.workflow()` supplies the destinations. Outside a workflow, VIPER
opens one with the workspace settings. The returned `RunRegistration` lists
the snapshots in `registration.sources`. Use `registration.operation_path` to
track publication. Registration alone does not confirm a completed upload.

## Publish a copy of a saved run

Use `cloud.publish()` to choose a destination and wait for a verified cloud
copy. For a quickstart run created with `destination = "local"`, configure
the cloud repository and keep that local default. Supply the path of the
existing run's canonical YAML.

```python
import json
from pathlib import Path

from viper import artifact, cloud
from viper.storage import ViperCloudDestination

run_path = Path(input("Run YAML path: ").strip())
promoted = cloud.publish(
    run_path,
    ViperCloudDestination(owner="researcher", workspace="model_runs"),
)
print(promoted.model_dump_json())
with artifact(promoted).open() as stream:
    print(json.load(stream))
```

Replace the owner and workspace names with your own. The returned reference
locates an exact cloud copy of the original run record, retaining its SHA-256
and size. VIPER preserves the existing evidence and publishes individual discovery
records for the original inventory and pinned Git membership.

## Plan an additional cloud publication

Supply the target repositories in a nonempty `hosts` tuple. Each entry
uses the GCS or Hugging Face repository type.
The source workspace and existing saved references stay unchanged.

Graph discovery reads saved plans, run records, stage records, and cloud
manifests. A Hugging Face record can lead to a GCS input. Discovery follows
that link and lists the input. Snapshots are copied unchanged, so publication
uses discovery order; document cycles and conflicting identities are still
rejected. A separate required-file inventory detects missing application inputs.
Additional local files are listed with their sizes; their hashes are checked
when publication prepares the snapshot.

### Publish to additional hosts

Pass `hosts=(host, ...)` and `limits=TransferLimits(...)`
to `cloud.publish(source, destination, ...)`. A host is an
existing `GcsRepository` or `HuggingFaceRepository`. `destination` supplies its
logical owner and workspace. Each target repository must already be accessible.

The multi-host form accepts one run key or a tuple of run references. It
returns a tuple ordered by host, then by the supplied runs. `required_files`
can name exact input or output references that must appear in the discovered
graph. `trusted_source_repositories` permits additional pinned code repositories
during ordinary verification. The original publications, run pointers, and
workspace configuration remain unchanged.

`TransferLimits`, defined in `viper.storage`, has `staging_bytes`, `cache_bytes`,
and `connections`. Choose disk limits from the discovered graph and the available
working disk. The copy process checks space before loading source artifacts.
It uses a task-owned cache, serial file transfers, and a shared HTTP pool.
For Hugging Face Hub 2.x, `connections` limits both the total number of
connections and the number of idle connections the client keeps open.
The dedicated process sets `HF_HUB_DISABLE_XET=1` to keep transfer connections
under that pool's control. Source file paths and shared caches remain intact.

Progress is saved under `.viper/promotion/<request-digest>/`. Repeating the exact
request checks saved publication intents and reuses completed destination
commits. An uncertain upload stays recorded until its outcome can be verified.
Each host has its own journal and `verified.json`. `result.json` records the
completed additional publications. The cloud discovery namespace contains
individual original snapshot identities, copy proofs and Git membership locators.
Every copied file retains its exact bytes. All snapshot and Git copies are
uploaded and verified before discovery registration. Backing records are
registered before terminal run and benchmark paths. Individual exact-path file
reads can succeed during registration; complete-run acceptance requires the
registered closure and its verification.

VIPER verifies the original selected graph, including supporting benchmark
results, and checks each destination snapshot's membership and bytes. It does
not import the full graph and repeat scientific verification after an exact
copy. An explicit fresh restore remains the end-to-end recovery test.
Keep the returned cloud run references.

The three-argument call retains its single-reference result and workspace-selected
destination. The additional-host path is opt-in.

## Hand off a regional run to a public dataset

Use this path only when **every registered file and its metadata are approved
for public distribution**. Check filenames, contents and licensing before the
run. Keep private projects on their existing destination.

1. Launch with VP's regional handoff settings. Use an empty private GCS bucket
   in the GPU region and a retained workspace disk. The launcher binds
   `VIPER_STAGING_BUCKET` and the approved `VIPER_HF_REPOSITORY` (owner/dataset).
   The workspace needs a cloud destination and GCS as its provider.
2. Finish all writers. On normal release VP calls `viper.api.save(handoff=True)`.
   This closes registration, verifies the GCS copies and records the public
   operation on disk. A retry returns the same `handoff_operation` for that
   inventory and target. This result alone does not confirm public publication.
3. The CPU mounts that disk at the same path. Its trusted VIPER installation
   needs both GCS and Hugging Face support. Only the CPU identity should be
   able to access the dataset-scoped write token. Set `VIPER_HF_TOKEN_SECRET`
   to its Secret Manager version resource. Never place the token itself in
   the launch configuration, repository or disk.
4. On the CPU, VP runs
   `python -Im viper.execution._offload_worker ROOT --regional OPERATION_ID`.
   The ID is the parent directory name of `handoff_operation`. Exit 75
   requests a retry from the same disk. Keep the disk and bucket on failure.
   Inspect VIPER's publication status for completion and the separate
   `cleaned` flag for retirement of the staged payload generations.
   The bucket, discovery records and unrelated objects remain.

Existing GCS archives require a separate frozen migration plan. The live
handoff does not enroll prior runs or authorize deleting an archive.
