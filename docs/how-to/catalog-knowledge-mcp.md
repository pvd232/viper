# Search runs and publish observations

The [complete Python example](../tutorials/inspect-results.md) runs the CPU
experiment twice, verifies both runs, searches their measurements, and publishes
an observation. Run it from the repository root with:

```bash
python -m examples.inspect_results
```

The following sections explain its catalog and knowledge operations. Each
excerpt belongs in that program's entry-point block; keep its imports at module scope.

## Browse and trace from the command line

Run these commands from the workspace, or supply `--root /path/to/workspace`.
The catalog is the verified local index; browsing does not fetch artifact payloads.

```bash
viper catalog                         # collections, commands and filters
viper catalog artifacts
viper catalog --since 24h
viper catalog control_programs
viper catalog runs --since 7d
viper catalog measurements training_mse
viper catalog artifacts --kind bundle --limit 50
viper catalog RUN_ID
viper catalog path/to/resolved.yaml
viper catalog path/to/artifact.npz
viper catalog SHA256
viper run trace RUN_ID STAGE.ARTIFACT --trust REPOSITORY_URL
viper run trace path/to/artifact.npz --trust REPOSITORY_URL
```

Replace the example selectors with paths or identifiers from your own catalog.
Paths can refer to offloaded members; a local payload need not exist.
A repeated digest or path can return several occurrences. Tracing a member
requires exactly one occurrence; otherwise select its run and qualified output.
Tracing re-verifies the run with the explicitly approved source repository and
shows the frozen function, source hash, inputs, and upstream edges within that
run. Promoted inputs and reused runs identify their recorded external references.
Following those references to other runs requires a separate trace.

Time windows use the terminal **run completion** timestamp, including for
artifacts and metrics. Durations accept minutes (`m`), hours (`h`), days
(`d`), and weeks (`w`). For a paginated relative window, repeat the query
with the absolute `--since` and `--until` bounds printed on the first page,
retaining the same other filters and offset. `--date today` selects a local
calendar day; `--since yesterday` starts at the previous local midnight.
For machine pagination use absolute timestamps from the start.
Add `--details` for paths and hashes, or `--json` for the full typed API
response. `--query` accepts all the existing advanced query fields.

`viper catalog results` lists verified runs with their output artifacts, latest
measurements and benchmark evidence. It is a projection of the existing catalog;
use `catalog measurements` for complete metric histories and `--json` for full references.

The same management operations are available under `viper catalog pull`,
`catalog scan`, `catalog rebuild`, `catalog locate`, `catalog retention`, and `catalog restore`.
These are the catalog management commands. Run `viper help catalog` for the browser options.

## Build the local catalog

Successful execution also captures an experiment's `JOURNAL.md` by default.
The [journal guide](journals.md) shows the structured fields, pinned learned
encoder, opt-out, and explicit publication of historical or edited notes.
`knowledge_refresh` preserves runs and reuse candidates; `catalog_rebuild`
below deliberately rebuilds the complete index.

Successful verified runs automatically enter their workspace's catalog after
their immutable terminal result is saved. Registration preserves the catalog's
other runs and knowledge records. Workspace stages default to `reuse="verified"`;
an exact verified match can skip computation. Set `reuse="never"` to force fresh
computation in a new run.

Use a refresh to index older or imported runs, rebuild a deleted catalog, or
recover from a registration warning. `runs` contains the two results returned by
`execution.run()`. `trusted` contains the source repository URL you approve
for these runs. Verify and index the selected runs before querying them.

```python
from viper import api
from viper.catalog import catalog

refresh = api.catalog_rebuild(
    run_paths=tuple(result.path for result in runs),
    trusted_source_repositories=trusted,
)
index = catalog()
print(refresh.accepted)
```

Refresh rebuilds `.viper/catalog.sqlite3` in a SQLite write transaction.
Supply all runs you want to search. Verification checks each run before it enters
the index; transaction failures retain the previous catalog. Registration and
refresh wait up to five seconds for SQLite locks. Readers keep a consistent
view; an update that exceeds the wait rolls back and can be retried. Full refresh
recreates a corrupt database or unsupported catalog schema automatically.

## Index existing local runs

Run `viper catalog scan` (or `catalog().scan()`) to verify terminal references
from closed local publication journals and add missing results to the catalog.
Existing records remain. Verification may retrieve missing dependencies; scan
does not publish results. The scan reports distinct journal references, existing
indexed sources, local canonical terminal files, and files without matching
registered inventories or journal references. Use `--details` to list paths.

## Pull published results

Configure the receiving workspace with the same cloud repository and destination
as the producer. See the [cloud guide](cloud-storage.md#restore-on-another-machine).
In that workspace:

```python
from viper.catalog import catalog

index = catalog()
trusted = frozenset({input("Approved source repository URL: ").strip()})
sync = index.pull(trusted_source_repositories=trusted)
print(sync.accepted)
```

If a workspace was moved after completing local-only workflows, `viper save`
can read their closed publication receipts to publish the original terminal
references. It preserves their original snapshot coordinates, checks backing
evidence through the current registry, and never resumes or cleans up those
foreign workflows. Relocated active or cloud-targeted journals require recovery
from their original workspace. Git push alone does not populate the cloud path
index.

The sync verifies new run and benchmark results from the cloud path index.
It retains existing catalog entries, including local runs and knowledge.
The same immutable reference is indexed once; subsequent syncs can discover
results published at any path. In a configuration-only workspace,
pass `trusted_source_repositories` containing approved source URLs. Full verification
requires access to the pinned Git commits for executable loaders.

Use `viper catalog pull --trust <approved-source-url>` from the command line, or `catalog_pull` in MCP
execute mode. Queries remain local. Use `catalog_rebuild` when you want to
replace the local catalog with an explicitly selected set of results.

## Search and paginate

Query objects select records by their fields. Each response contains `items`
and `next_cursor`. Cursors are bound to the query kind and filters; page size
can change. Keep the filters unchanged when requesting the next page:

```python
from viper.catalog import MeasurementQuery

query = MeasurementQuery(metric_ids=("training_mse",), limit=7)
while True:
    page = index.measurements(query)
    for measurement in page.items:
        print(measurement.value)
    if page.next_cursor is None:
        break
    query = query.model_copy(update={"cursor": page.next_cursor})
```

Use `index.runs(RunQuery(...))`, `index.artifacts(ArtifactQuery(...))`, and
`index.benchmarks(BenchmarkQuery(...))` for the other record types. The complete
example demonstrates run and artifact filters alongside measurement pagination.
Each artifact row contains the immutable run reference, stage ID, output name,
and data role. The [catalog inference program](cloud-storage.md#discover-a-model-in-the-catalog)
shows how to pass a selected row directly to `viper.artifact()`.

## Inspect artifact storage

The Python functions below accept the same run key (`viper.references.RunKey`).
Pass the manifest path, full indexed run ID, cloud URI or saved reference directly.
Import `runs` with `from viper import runs`. For a completed run named `result`, both
`runs.resolve(result.path)` and
`runs.resolve(result.run_id)` select the same immutable
reference when the run has a single indexed publication. Use the manifest
path when the ID identifies multiple publications or the catalog is unavailable.

Import `artifact` from `viper`. Pass a run key to `artifact(result.run_id)`
to select the estimator or use `artifact(result.run_id, "model", stage="train")`
to select an exact output. Read the selected artifact with `.open()` or
pass it directly as a stage input.

From a nested directory, VIPER resolves `experiments/…` paths
from the workspace root. An absolute manifest path also works outside the
workspace. A local saved reference carries its original workspace when none
is active. For ID lookup from elsewhere, supply `root=workspace`.
See the [artifact reader](cloud-storage.md#execute-with-cloud-publication)
for file and bundle access.

Inspect several outputs by name, or filter by a full run ID.
The ID below belongs to the small documentation fixture; replace it with your
selected run ID in your workspace.

```bash
viper catalog atlas cell_qc
viper catalog locate atlas cell_qc
viper catalog locate atlas --run 01ARZ3NDEKTSV4RRFFQ69G5FAV --paths
viper --json catalog locate atlas --run 01ARZ3NDEKTSV4RRFFQ69G5FAV
```

The default table shows each run, retention policy, local coverage, and recorded
cloud location. `PREFERENCE` is the saved setting; `POLICY` resolves `inherit`
against the workspace default. `LOCAL` counts available members and adds `shared`
when another artifact keeps any of those local files despite this artifact's
offload policy. `--paths` switches to literal absolute local paths and full
recorded remote addresses.
Repeat filters to include several values, and use `--limit` and `--offset` for paging.

The same observation is available through the typed API:

```python
from viper.api import artifact_status
from viper.artifacts import ArtifactStorageStatus

status = artifact_status(
    run_id="01ARZ3NDEKTSV4RRFFQ69G5FAV", artifact="atlas"
)
assert isinstance(status, ArtifactStorageStatus)
print(status.preference)
```

The write operation `viper.api.artifact_policy()`
accepts the same `run_id` and `artifact`, plus a `preference` of `keep`, `offload`,
or `inherit`. See [the matching CLI commands](cloud-storage.md#local-availability-and-retention).

`viper.artifacts.artifact_storage()` accepts a `CatalogArtifact` directly and
returns the same `ArtifactStorageStatus` value. For batches,
`artifact_storage_many()` shares copy observations across the supplied catalog
rows. `artifact_status(query=ArtifactQuery(...))` returns a
`CatalogPage[ArtifactStorageStatus]`. Pass either a query or the pair
`run_id` and `artifact`. Inspection reads the local
catalog, storage registry, and recorded backing proofs, then observes filesystem
metadata. It runs outside the publication and restoration workflows.

| Observation | Meaning |
| --- | --- |
| Saved preference | `keep`, `offload`, or `inherit` for this artifact; unknown when its registry record is absent. |
| Workspace offload | The current workspace default used by `inherit`. |
| Artifact retention policy | `retention_policy` resolves the saved preference against that default; absent registration remains `unknown`. |
| Offload permission for each member | Whether all artifacts sharing those bytes permit offload; another artifact's `keep` can protect a member. `effective_policy` summarizes these shared-file permissions. |
| Local copy | A registered path is unchanged, changed, missing, or unreadable according to its current filesystem metadata. Unchanged metadata preserves the recorded observation; it is separate from a fresh content hash. |
| Recorded verified backing | A locally recorded proof of an earlier verified remote copy. Its current remote availability requires a separate retrieval. |

A bundle can have partial local coverage and mixed member policies. Permission
to offload differs from readiness for deletion: publication, active readers,
ownership, and file observations also govern cleanup. The command reports the
current evidence without repairing missing metadata. Change the saved preference
through [`viper catalog retention`](cloud-storage.md#local-availability-and-retention).

## Publish an observation

`knowledge()` opens the knowledge store. In the complete example,
`left` is one completed run and `weight` is read from its restored model:

```python
from datetime import UTC, datetime
from viper.knowledge import AssertionQuery, JournalAssertion, JournalEvidence, knowledge

store = knowledge()
publication = store.publish(
    JournalAssertion(
        assertion_id="fitted_slope",
        kind="observation",
        text=f"Fitted slope: {weight:.6f} for the simulated y = 2x data.",
        evidence=(JournalEvidence(kind="run", reference=left.reference),),
        status="proposed",
        authored_by="experiment_author",
        created_at=datetime.now(UTC),
    )
)
index.refresh_knowledge((publication.manifest,))
observations = index.assertions(AssertionQuery(statuses=("proposed",)))
print(len(observations.items))
```

Publication returns immutable `record` and `manifest` references. The manifest
links this publication to its predecessors. The refresh above replaces the
knowledge index while preserving indexed runs, benchmarks, measurements, and
stage-reuse candidates. Use `refresh(runs=..., knowledge=...)` for a deliberate
full-catalog rebuild with verified `CatalogRunSource` objects.
The Python API, CLI, and MCP `knowledge_refresh` operation use this preserving
path. A failed knowledge rebuild leaves the existing catalog intact.

Use your author identity in `authored_by`. A reviewed assertion also requires
`reviewed_by` and `reviewed_at`. Publication records an interpretation; the
referenced run supplies the experimental evidence supporting it.

## Choose a knowledge record

Use the record that matches the claim you are storing. The models and their
validators are defined in [`viper.knowledge`](../../src/viper/knowledge.py).
Publish any of these records with `store.publish(value)`.

| Claim or definition | Model |
| --- | --- |
| A structured diagnostic observation | `DiagnosticSignature` |
| An observation, hypothesis, decision, or exclusion | `JournalAssertion` |
| A vector for finding related records | `KnowledgeVector` |

For similarity search, publish vectors under a `DiagnosticVectorView` or
`JournalVectorView`, then query that exact view and version with `SimilarityQuery`.
The query vector must have the view's dimensions. Exact filters are applied
before cosine-distance ranking; similarity expresses proximity in the selected
view. Assess scientific agreement separately.

The [complete measured-vector tutorial](../tutorials/knowledge-search.md) reads
actual measurements, publishes their signature and vector, searches that exact
view, and proves the run remains indexed after refresh. Its diagnostic coordinates
are separate from learned journal embeddings. The [journal guide](journals.md)
demonstrates automatic exact-source capture, pinned Qwen vectors, opt-out, and
publication of historical or edited notes from saved runs.

## Query knowledge through MCP

Start the server with execute access as shown in the
[agent reference](../reference/agents.md#connect-a-client). Call `knowledge_refresh`
with `{}` to project the local knowledge head while preserving indexed runs and
reuse candidates. Then call `search_knowledge` with:

```json
{"query": {"kind": "assertions", "kinds": ["observation"], "statuses": ["proposed"], "limit": 20}}
```

Each item returns `reference` and `record`; `record.value` contains the assertion
and its evidence. For another page, copy `page.next_cursor` into `query.cursor`
and retain the filters. Select assertions by kind, status or evidence kind, then inspect their returned IDs.

After the knowledge-search example, call `search_knowledge` with:

```json
{"query": {"kind": "diagnostics", "metric_ids": ["training_mse", "slope_error"], "limit": 20}}
```

Copy the two actual `record.value.components[].value` values in their recorded
order into `search_knowledge`'s `query.values`, with `kind="similar"`, with `view_id="training_errors"`
and `view_version="1"`. `get_schema` with `{"name":"SimilarityQuery"}` returns
the exact fields. The same operations are available through CLI and Python;
MCP requests omit root fields because the server owns the workspace.


## Give an agent access

Use [the agent interface reference](../reference/agents.md) to connect an MCP
client, discover its tools, and select read or execute access. The server queries
the catalog created above and exposes the same typed operations used by Python.

## Check in an external execution

An execution that did not emit a VIPER attempt receipt can still be retained
and searched. Use `viper.runs.ExternalRun` to record its original identifier,
available source and configuration, reported outcome, and the file identities
that support the record. Missing metadata stays unknown. Reported metrics
are not verified metric observations.

Make the evidence a declared input of an ordinary build stage. Call
`record.verify_files(context.input_dir("evidence"))` to check the exact
members, or supply the members of a declared archive through the same
`Readable` interface. Publish the checked record as an output. The stage
goes through the existing execution, verification, publication and catalog
path. It is a check-in of the historical execution, not a claim that VIPER
executed the historical training. Recompute metrics from the retained inputs
and predictions when a certified result is required.
