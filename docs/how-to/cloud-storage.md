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

VIPER installs the GCS client as a base dependency. In your activated Python
environment, install the matching [VIPER checkout](../../README.md#install-viper)
and authenticate:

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
training stage named `train`. Its `TrainOutputs.model` declaration saves
`model.json`, and its variant selects that output as the estimator.
The experiment ID is `cpu_quickstart`, the variant ID is `baseline`,
and VIPER assigns a new run ID when `plan()` is called.

Save this complete training driver as `train_cloud.py` at the workspace root.
It imports the existing committed experiment, executes it, and waits for the
verified cloud publication.

```python
from examples.cpu_quickstart import study
from viper import execution
from viper.authoring import plan
from viper.references import GitFileRef
from viper.repository import read_source
from viper.runtime import LocalEnvSpec, observe_python_env
from viper.storage import publication_status

source = read_source()
environment = LocalEnvSpec(
    lockfile=GitFileRef(
        repository=source.repository,
        commit=source.commit,
        path="pyproject.toml",
    ),
    python_env=observe_python_env(),
)
draft = plan(experiment=study, source=source, env=environment)
result = execution.run(draft)

print("Run ID:", result.run_id)
print("Run YAML:", result.path)
assert result.publication_path is not None
print("Publication operation:", result.publication_path)

status = publication_status(
    result.publication_path, wait=True, timeout_seconds=600
)
if status.status != "complete":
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
cloud copies. `publication_status(..., wait=True)` waits for that publication.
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

from viper.artifacts import artifact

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

The catalog is a derived index in the training workspace. Use it when the
run path is unknown. This complete alternative program searches for models
from the quickstart's declared experiment and output name, prints their run
IDs, stage IDs, and artifact names, and lets the user choose one.

```python
import json

from viper.artifacts import artifact
from viper.catalog import ArtifactQuery, catalog
from viper.roles import DataRole

index = catalog()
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
For another output, call `artifact(run_path, stage_id, artifact_name)` with
both declared names. A benchmarked estimator requires passed benchmark evidence.
The accessor discovers its registered canonical result when available; supply
`benchmark_result` explicitly for separately available evidence. See
[benchmark confirmation](metrics-and-benchmarks.md).
Use `trusted_source_repositories` for additional approved source repositories.

### Follow an artifact through the workflow

| Point in the workflow | Local payload | Cloud publication |
| --- | --- | --- |
| Training finishes writing an output | VIPER registers the completed original in place. | The durable worker can begin uploading while later computation continues. |
| Inference, evaluation or diagnostics still use it | Readers use the available local bytes. | Upload and verification continue independently. |
| The whole driver succeeds | Current readers and keep preferences still protect required bytes. | Collection closes; required objects and final receipts must verify. |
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
`retention.set_artifact_retention(root, snapshot, selection, preference)` for an
explicit override. A bundle preference covers its complete membership. `keep` saves
the preference before resolving every member and returns only after local availability.
One keep subscriber preserves shared bytes. Reads add temporary reader holds.

Automatic cleanup runs in the same worker after successful whole-driver completion,
closed publication collection, verified required copies and final receipts. It also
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
`repository_root=root` to select another workspace. A single file returns a
`FileObject` with its byte count and SHA-256. A bundle returns a read-only
mapping of relative names to file objects. Opening a file restores missing
bytes from verified cloud backing and protects the seekable read-only stream.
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

The catalog and storage registry are workspace-local. To carry a completed
cloud-backed run to another machine, export its original reference and
portable publication receipt. Run this program in the training workspace,
using the two actual paths printed by `train_cloud.py`.

```python
from pathlib import Path

from viper import execution
from viper.repository import resolve_root
from viper.storage import publication_receipt

root = resolve_root()
run_path = Path(input("Run YAML path: ").strip())
operation_path = Path(input("Publication operation path: ").strip())
run_ref = execution.resolve_run_reference(root, run_path)
receipt = publication_receipt(operation_path)

handoff = root / "cloud-handoff"
handoff.mkdir(exist_ok=True)
(handoff / "run-reference.json").write_text(run_ref.model_dump_json())
(handoff / "publication.json").write_text(receipt.model_dump_json())
print(handoff)
```

Copy the printed `cloud-handoff` directory to the receiving workspace.
Use the matching source checkout and an authenticated environment with access
to the published copies. From that workspace, run:

```python
import json
from pathlib import Path

from viper.artifacts import artifact
from viper.cloud import PublicationReceipt
from viper.references import RunResultRef
from viper.repository import resolve_root
from viper.storage import import_publication_receipt

root = resolve_root()
handoff = Path(input("Copied handoff directory: ").strip())
receipt = PublicationReceipt.model_validate_json(
    (handoff / "publication.json").read_text()
)
run_ref = RunResultRef.model_validate_json(
    (handoff / "run-reference.json").read_text()
)
import_publication_receipt(root, receipt)

with artifact(run_ref, repository_root=root).open() as stream:
    weight = json.load(stream)["weight"]
    predictions = [weight * x for x in [4.0, 5.0, 6.0]]
print(predictions)
```

The importer verifies newly supplied remote copies and registers their original
inventories and backing proofs. It can download entire supplied snapshots.
Reimporting known proofs reuses their verified records; later file access
restores evicted payloads on demand. The import preserves original references.

For selected snapshot proofs, use `import_publication_copies()`. Whole-workflow
completion requires a final receipt. Imported run records can be indexed using
[the catalog refresh workflow](catalog-knowledge-mcp.md#build-the-local-catalog).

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

from viper.artifacts import artifact
from viper.repository import resolve_root
from viper.storage import (
    load_storage_settings,
    publication_status,
    publish_resolved_files,
    workflow,
)

root = resolve_root()
run_path = Path(input("Run YAML path: ").strip())
settings = load_storage_settings(root)
with workflow(root) as storage_work:
    with artifact(run_path).open() as stream:
        weight = json.load(stream)["weight"]
        predictions = [weight * x for x in [4.0, 5.0, 6.0]]

    path = root / "results/predictions.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(predictions))
    references = publish_resolved_files(
        root,
        settings.destination,
        {"results/predictions.json": path},
    )

status = publication_status(
    storage_work.operation_path, wait=True, timeout_seconds=600
)
if status.status != "complete":
    raise RuntimeError(status.error or status.status)
print(references["results/predictions.json"].model_dump_json())
print(status.status)
```

Publication enrolls the completed prediction file as a managed output. Its
reference survives offload. The outer workflow retains reader protection until
it closes, and upload failure preserves the local source. Keep the disk
available until publication completes. A queued upload requires a surviving
source or verified backing. Use `retry_publication()` with the existing operation
path after resolving a publication failure.

## Promote a saved local run

Use this explicit operation for a quickstart run created with
`destination = "local"`. Configure the cloud repository and retain that local
destination. Supply the path of the existing run's canonical YAML.

```python
import json
from pathlib import Path

from viper import execution
from viper.artifacts import artifact
from viper.repository import resolve_root
from viper.storage import ViperCloudDestination

root = resolve_root()
run_path = Path(input("Run YAML path: ").strip())
run_ref = execution.resolve_run_reference(root, run_path)
promoted = execution.promote_run_to_cloud(
    root,
    run_ref,
    ViperCloudDestination(owner="researcher", workspace="model_runs"),
)
print(promoted.model_dump_json())
with artifact(promoted, repository_root=root).open() as stream:
    print(json.load(stream))
```

Replace the owner and workspace names with your own. The returned reference
locates an exact cloud copy of the original run record, retaining its SHA-256
and size. Promotion copies the existing evidence. Keep the matching
`receipt.json` and `receipt.ref.json` from
`.viper/promotion/<operation-digest>/`. Use the portable receipt to register
original inventory and pinned Git membership in another workspace.

## Explicit cleanup of older cloud-backed runs

`retention.evict_cloud_backed_run_files()` accepts a run with an exact cloud
terminal reference. Native cloud-managed runs use the automatic policy above.
It uses the same current policy, reader and exact-file deletion checks as automatic
cleanup. An explicit keep still vetoes removal. Inherited preferences honor this
explicit cleanup request even if the automatic global default is keep.

Native runs retain their original local references and use their finalized publication
operation for automatic cleanup. A promoted reference identifies a separate copy
of the original local terminal record. Explicit promotion remains useful for migrating existing
local runs; new cloud-managed runs use direct queued publication.

## Plan an additional cloud publication

`RunPromotionPolicy` in `viper.storage` names the target repositories in its
`hosts` tuple. Each entry uses the existing GCS or Hugging Face repository type.
The source workspace and existing saved references stay unchanged.

Graph discovery reads saved plans, run records, stage records, and cloud
manifests. A Hugging Face record can lead to a GCS input. Discovery follows
that link, lists the input, and keeps the dependency order for publication.
A separate required-file inventory detects missing application inputs.
Additional local files are listed with their sizes; their hashes are checked
when publication prepares the snapshot.

### Publish to additional hosts

Pass `policy=RunPromotionPolicy(hosts=(host, ...))` and `limits=TransferLimits(...)`
to `execution.promote_run_to_cloud(root, source, destination, ...)`. A host is an
existing `GcsRepository` or `HuggingFaceRepository`. `destination` supplies its
logical owner and workspace. Each target repository must already be accessible.

The policy form accepts one run reference or a tuple of run references. It
returns a tuple ordered by host, then by the supplied runs. `required_files`
can name exact input or output references that must appear in the discovered
graph. `trusted_source_repositories` permits additional pinned code repositories
during ordinary verification. The original publications, run pointers, and
workspace configuration remain unchanged.

`TransferLimits`, defined in `viper.storage`, has `staging_bytes`, `cache_bytes`,
and `connections`. Choose disk limits from the discovered graph and the available
working disk. The copy process checks space before loading source artifacts.
It uses a task-owned cache, serial file transfers, and a shared HTTP pool.
Hub 0.x uses a bounded requests pool per origin; Hub 1.x and 2.x use their
respective HTTPX transport.
The dedicated process sets `HF_HUB_DISABLE_XET=1` to keep transfer connections
under that pool's control. Source file paths and shared caches remain intact.

Progress is saved under `.viper/promotion/<request-digest>/`. Repeating the exact
request checks saved publication intents and reuses completed destination
commits. An uncertain upload stays recorded until its outcome can be verified.
Each host has its own journal, `receipt.json`, cloud `receipt.ref.json`, and
`verified.json`. `result.json` records the completed additional publications and
their cloud receipt references. The receipt restores original snapshot identities
and pinned Git membership, and every copied file must retain its exact bytes.
A temporary isolated import verifies the complete selected graph, including
supporting benchmark results, before reporting success. Keep both the returned
cloud run references and the receipt references.

The three-argument call retains its single-reference result and workspace-selected
destination. The additional-host path is opt-in.
