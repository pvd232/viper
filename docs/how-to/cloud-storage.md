# Publish, restore, and retain cloud-backed runs

Cloud publication is optional. Local execution works with local storage alone.
Configure and authenticate to an existing cloud repository before selecting a
cloud destination. Provision any required machine or bucket separately.

## Choose a repository and destination

VIPER installs the GCS client as a base dependency. In your activated Python
environment, install the matching [VIPER checkout](../../README.md#install-viper)
and authenticate:

```bash
gcloud auth application-default login
```

The GCS client uses [Application Default Credentials](https://cloud.google.com/docs/authentication/set-up-adc-local-dev-environment).
Select a bucket your account can access. Replace the bucket and destination
below with your own values:

```toml
[storage]
destination = "viper://researcher/model_runs"
offload = false

[viper_cloud]
provider = "gcs"
bucket = "your-existing-bucket"
prefix = "viper"
```

For Hugging Face, [authenticate with the installed Hub client](https://huggingface.co/docs/huggingface_hub/en/guides/cli#hf-auth-login)
and select an existing repository you can write:

```bash
hf auth login
```

```toml
[storage]
destination = "viper://researcher/model_runs"
offload = false

[viper_cloud]
provider = "huggingface"
repository = "your-account/your-evidence-repository"
repo_type = "dataset"
```

`repo_type` also accepts `model` and `space`. Keep credentials outside committed
configuration. Set `destination = "local"` to keep ordinary runs local even
with a cloud repository configured.

## Execute with cloud publication

After saving `viper.toml`, run your existing experiment as usual. From the VIPER
repository, you can also run the complete [CPU quickstart](../../examples/cpu_quickstart.py):

```bash
python -m examples.cpu_quickstart
```

Native `plan()` and `execution.run()` calls keep their existing invocation.
Completed outputs are registered at their original paths and queued for publication.
Small protocol records use the immutable store. The runner returns after local
verification and durable admission; network transfer and cloud verification continue
in a separate process. References, file hashes and run-record bytes stay unchanged.
Native runs keep their original references and publish verified backing copies.
Retries retain the destination recorded by the original run.

Set `storage.offload = true` to permit automatic removal of managed payloads.
The default `false` retains produced and accessed files. Neither setting downloads
historical artifacts proactively. Cloud destinations control publication independently.

Keep related calls inside one driver lifetime:

```python
from viper import execution
from viper.storage import publication_status, workflow

with workflow(root) as storage_work:
    candidate = execution.run(draft, repository_root=root)
    comparison = execution.benchmark(root, candidate.path, benchmark_spec)

print(publication_status(storage_work.operation_path).status)
```

`draft` is an existing `RunPlanDraft`; `benchmark_spec` is its saved benchmark path.
Native child calls borrow the driver lifetime. Training, evaluation, diagnostics
and confirmation can use the same local bytes between calls. Group related calls
explicitly in the driver scope. A registered whole-driver scope covers its reads.

The result's `publication_path` locates pending, complete or failed publication.
Use `publication_status(path, wait=True, timeout_seconds=...)` only after the outer
scope closes when completion is required. `retry_publication(path)` retries saved
failed uploads using the saved publication work. `publication_copies(path, source,
wait=True)` observes one enrolled snapshot while the outer scope remains open.
Existing explicit APIs promising a verified cloud reference continue to wait.

Upload failure preserves the local sources and the successful scientific result.
Scope failure prevents automatic deletion. Keep pending bytes and their disk
available until verification completes. A queued upload requires a surviving
source or verified backing.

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

`artifact_reference(root, run_ref, selection, member=...)` returns an expected
immutable file reference. `artifact_path(...)` resolves a verified path and
requires the enclosing `workflow`, which protects the file through its
consumer's use. Ordinary native stages already have that protection. Physical paths may
change after restoration; serialized references remain unchanged.


### Download, infer, and release

The training driver prints the saved run path. With a PyTorch model whose
architecture matches the saved estimator and an inference batch, read that
run's `resolved.yaml`:

```python
import torch

from viper.artifacts import artifact

with artifact(result.path).open() as stream:
    model.load_state_dict(torch.load(stream, map_location="cpu", weights_only=True))
    with torch.inference_mode():
        predictions = model.eval()(batch)
```

In a separate process, replace `result.path` with the saved YAML path. To
discover an artifact instead, search the workspace catalog:

```python
from viper.artifacts import artifact
from viper.catalog import ArtifactQuery, catalog

page = catalog().artifacts(ArtifactQuery(experiment_id="cpu_quickstart"))
for index, candidate in enumerate(page.items):
    print(index, candidate.run_id, candidate.stage_id, candidate.artifact_name)

selected = page.items[int(input("Select artifact: "))]
value = artifact(selected)
```

The catalog record supplies the immutable run reference and both names. The
saved YAML selects the estimator declared in its frozen run plan. Supply a
stage ID and artifact name to select a different output.

The artifact accessor discovers the current workspace; pass
`repository_root=root` to select another workspace. A single file returns a
`FileObject` with its byte count and SHA-256. A bundle returns a read-only
mapping of relative names to file objects. Opening a file restores missing
bytes from verified cloud backing and protects the seekable read-only stream.
The stream context owns the read scope. With `storage.offload = true`, successful
exit queues eligible local copies for removal. Verified backing, retention and
active-reader checks govern deletion. Use an enclosing `workflow(root)` to keep
shared files available across several reads or to publish inference outputs.
PyTorch manages the loaded model's memory.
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
The existing offload configuration and safety gates remain unchanged.

### Restore on another machine

`publication_receipt(path)` returns the completed portable receipt after all required
cloud proofs verify. Copy that small receipt to the new workspace and call
`import_publication_receipt(root, receipt, targets=...)`. The importer independently
verifies each new supplied remote copy and retains downloaded bytes for reuse;
The importer reuses registered verified proofs. Reimporting a known proof
registers or checks its evidence; the resolver restores evicted payloads on demand.
The complete inventory remains separate from resident files, including inventories
whose bytes share another snapshot's backing. Imports use the receiving workspace's
store. Register original local snapshot inventories through publication or verified
import; directory contents alone are insufficient evidence of membership.

For a selected set of snapshot proofs use `import_publication_copies(...)`. These are
verified per-snapshot copies. Whole-workflow completion requires a final receipt.
Explicit imports are restoration operations and can transfer the complete supplied
snapshots. Use only the proofs needed for the restoration.

Applications requiring an attached GCP identity can pass explicit `PublicationTarget`
records to the outer `workflow`. `google_project_id` and `gcp_service_account` select
the named attached credentials exclusively; nested default scopes inherit those
targets. Keep credential secrets outside records and configuration.

## Publish files from an application

An application can use the same workflow for completed files outside an
experiment. The example assumes the configured cloud destination above and an
existing `results/diagnostics.json` whose writer has finished and closed it:

```python
from pathlib import Path

from viper.storage import (
    load_storage_settings,
    publication_status,
    publish_resolved_files,
    workflow,
)

root = Path.cwd()
settings = load_storage_settings(root)
with workflow(root) as storage_work:
    references = publish_resolved_files(
        root,
        settings.destination,
        {"results/diagnostics.json": root / "results/diagnostics.json"},
    )

print(references["results/diagnostics.json"].model_dump_json())
print(publication_status(storage_work.operation_path).status)
```

This call enrolls the supplied completed files as managed outputs. With offload
enabled, VIPER can remove them after the workflow and publication conditions
pass. Keep the source available and unchanged until publication verifies.
The returned references identify exact bytes. Wait for verified publication when
you need a completed cloud reference. Use VIPER's existing status and recovery
operations for queued work.

## Promote a saved local run

Keep `destination = "local"` and configure either repository above. In the
[inspection program's](../../examples/inspect_results.py) `main()`, after `left`
has been produced, use:

```python
from viper import execution
from viper.restoration import ArtifactRestoreSelector
from viper.storage import ViperCloudDestination

promoted = execution.promote_run_to_cloud(
    root,
    left.reference,
    ViperCloudDestination(owner="researcher", workspace="model_runs"),
)
restored = execution.restore(
    root,
    promoted,
    artifacts=(ArtifactRestoreSelector(stage_id="train", artifact_name="model"),),
    output=root / "restored" / f"{left.reference.sha256}_cloud.json",
)
print(promoted.model_dump_json())
print(restored.artifacts[0].files[0].path)
```

Replace the owner and workspace names. The returned `RunResultRef` locates
an exact cloud copy of the original run record, with the same SHA-256 and size.
Promotion preserves the original provenance documents and copies existing output bytes.
Keep the matching `receipt.json` and `receipt.ref.json` from
`.viper/promotion/<operation-digest>/`. To restore on another machine, import the
portable receipt with `storage.import_publication_receipt()` as described above,
then use either the original or the returned run reference. The receipt preserves
the original snapshot inventories and pinned Git membership evidence.

## Explicit cleanup of older cloud-backed runs

`retention.evict_cloud_backed_run_files(root, result)` remains the explicit compatibility
API for older runs whose terminal records already contain verified cloud references.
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
