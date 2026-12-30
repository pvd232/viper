# CLI reference

The installed `viper` command maps each subcommand to one typed operation.

## Output mode

Run `viper` or `viper help` for grouped commands and examples. Use
`viper help COMMAND` for options, including nested commands. `viper catalog`
and `viper catalog help` show the catalog command guide; use `viper catalog artifacts`
to browse artifacts. Run `viper --version`
to print the installed package version.
Human-readable receipts group related counters under headings, one field per
line; list commands retain their tabular layout. JSON output is unchanged.

`viper catalog results` groups a verified run's output artifacts, latest recorded
metric per stage and metric ID, and benchmark evidence. Use `catalog measurements`
for the full measurement history. An output file with scores is an artifact, not
a native metric observation.
The normal results table displays numeric fields from small, locally available,
checksum-verified JSON artifacts under ARTIFACT VALUES. METRICS shows the last
recorded native value per stage and metric; the measurements collection shows
the full history. Empty evidence columns and JSON receipt fields already represented by an exact
matching named metric are omitted. Use `--details` for the
original JSON. These values are not converted into native measurements, and the
preview never downloads remote payloads.

To cite results for a paper, export the selected cohort with
`viper catalog results --since 24h --output paper/evidence`.

This writes `paper/evidence/results.json` with every matching indexed run,
its native metric observations and benchmark references, and an `ArtifactPointer`
for each output. `evidence.bib` is derived from the immutable metric references
in this ledger; no separate citation ledger is required. A result citation must select
one finite numerical observation field, exactly matching the authenticated
record; metric-definition citations identify the producing definition without
a value. `viper.publication.ResultCitation` and `MetricCitation` are frozen
schema views of `ArtifactRef`, `Result` and `Definition`, with `model_dump_json`,
`bibtex()` and registry verification. Native recorded values are not promoted to
certified computations. Raw artifact values and run metadata alone are not
result citations. Use the generated key in `\cite{KEY}`. Small (up to 8 KiB) checksum-verified local JSON
members are included verbatim; unavailable or oversized members are explicitly labeled.
No payload is downloaded, no retention policy changes, and different existing
ledger bytes are never overwritten. Citations identify evidence; named benchmark
selections additionally retain the history of selection decisions.

Date bounds refer to **run completion**. `--date today` or `--date 2026-12-23`
selects a local calendar day; `--since yesterday` starts at the previous local
midnight; `--until` excludes its cutoff. Multiple date and tag filters intersect.

```bash
viper catalog results --date yesterday --tag paper-prep
viper catalog results --since 24h --tag paper-prep --tag hopfield
viper catalog tags
viper catalog tag create paper-prep --since 2026-12-22T17:00:00-05:00
viper catalog tag add paper-prep RUN_ID
viper catalog tag remove paper-prep RUN_ID
viper catalog tag rename paper-prep paper-v1
viper catalog tag delete paper-v1
```

Tags are mutable workspace metadata in `.viper/tags.json`, not verified run
facts. They survive rebuilding or deleting the catalog index. Explicit run IDs
can label pending runs before completion. Tag mutations never delete runs or
artifacts. Tags are workspace-local, not automatically published or merged
across machines.

The catalog searches and `catalog locate` print compact tables. Add `--paths`
to `catalog locate` for labeled local and recorded cloud locations. `save`,
`status`, `env check` and the single-run execution and publication commands print
concise summaries. Structured evidence tools retain indented JSON. Add
`--json` before or after the command for its typed success or failure document.

```bash
viper --json verify run path/to/resolved.yaml \
  --root . \
  --trust https://github.com/example/workspace
```

## Save the workspace

```bash
viper workspace summary
viper save --plan
viper save
viper save --timeout 600
```

Programmatic callers can pass `expected_target` to `viper.api.save` to require the configured publication destination before publication begins. Recovery tooling can use `ArtifactStore.discover_ontology_copies()` to list ontology packs, import those copies with normal integrity checks, then call `ArtifactStore.restore_ontology(copies=...)` to merge the exact verified inventory without rediscovery or redundant downloads.


`workspace summary` summarizes registered snapshots and recorded publication operations.
It performs no cloud transfers. `run progress RUN_ID` inspects one run.

`save` scans registered immutable snapshots and publication journals in the
current workspace. It resumes unfinished cloud operations at their original
targets and admits unqueued, unbacked local snapshots to the configured
`storage.destination`. It reuses recorded verified copies and does not hash
or upload their payloads again. Cloud references are already resident.
Once the operation completes, the usual publication worker has verified the
new copies and indexed their discovery metadata. Existing retention settings
continue to apply; save does not change them.

`--plan` previews the work without uploading. The optional timeout bounds the
foreground wait; pending work remains recoverable. An active workflow or a
failed or timed-out publication causes an incomplete result and nonzero exit
status. Run save again after fixing the failure or closing the workflow.
Use `publication progress` for details about an individual operation.

The scan covers the immutable file and run snapshots tracked in the storage
registry, including sealed measurement evidence. It also publishes standalone scientific
records, including metric producers, results, histories, and their ordered
bindings, as immutable content-addressed ontology packs. Each pack has a small
verified index, so subsequent saves transmit only new identities. A preview
counts records and bindings absent from locally known pack indexes; an actual
save also checks cloud discovery before packing an uncovered delta.

A fresh workspace with the same cloud destination can recover missing owners
through `metrics.load(ref)` or `ArtifactStore.read_record(ref, expected)` using
the original reference. `ArtifactStore.restore_ontology()` explicitly merges
missing records across all published packs, including newly added audit bindings.
The restore authenticates pack bytes, merges the original bindings atomically,
and rejects conflicting histories.
Save neither copies arbitrary untracked files nor claims a fresh remote
availability check for previously verified copies.

## Follow a run

Interactive Python execution and the CLI show elapsed time, stage number,
stage name and work in progress on stderr. A typical transfer looks like this.

    [00:00]  1/3  atlas  ·  Downloading
    [00:10]  1/3  atlas  ·  100.0 MiB / 200.0 MiB  50.0%  ·  10.0 MiB/s  ·  ETA 00:10
    [00:21]  2/3  select_cells  ·  Running

Stage changes print immediately. Changing counters refresh every ten seconds.
Quiet work gets a heartbeat every 25 seconds, then every minute after two
minutes. Transfer times are estimates. A complete download still needs its
integrity check. A verified run can still have pending cloud uploads.
During `viper save`, the display counts completed snapshots
and verified payload bytes. A pending snapshot shows its largest file and
size. The verified count advances only after the snapshot passes its checks.

Use `VIPER_PROGRESS=0` to silence the display or `VIPER_PROGRESS=1` to
include it in redirected logs. The default follows stderr's terminal status.
`--json` suppresses these updates. Use `viper run progress RUN_ID` in
another terminal to see the last recorded transition. That timestamp describes
the journal, so a quiet stage can continue to run after the last event.

## Command groups

| Goal | Commands |
| --- | --- |
| Create and inspect a workspace | `init`, `workspace summary`, `env check`, `capabilities`, `schema` |
| Author, validate or execute plans | `validate stage`, `validate resolved-stage`, `validate run`, `plan check`, `stage freeze`, `stage`, `run`, `run many`, `retry` |
| Verify evidence | `verify run`, `verify benchmark`, `verify pointer`, `benchmark execute` |
| [Select a verified result](../how-to/benchmark-selections.md) | `benchmarks publish`, `benchmarks pin`, `benchmarks current`, `benchmarks history`, `benchmarks verify` |
| Inspect and recover runs | `run progress RUN_ID`, `run finalize`, `save`, `plan diff`, `run compare`, `run trace`, `catalog restore`, `catalog retention`, `catalog locate`, `export pointer`, `run export`, `publication progress`, `publication retry` |
| Build and query the catalog | `catalog pull`, `catalog scan`, `catalog rebuild`, `catalog runs`, `catalog results`, `catalog artifacts`, `catalog measurements`, `catalog benchmarks` |
| Publish and query knowledge | `knowledge rebuild`, `knowledge journal`, `knowledge publish`, `knowledge search` |
| Serve agent clients | `mcp` |

## Common arguments and defaults

Use `-h` or `--help` on any command to see its operands, option effects,
defaults, and selection rules. Required operands have no implicit value.

| Argument | Default and effect |
| --- | --- |
| `--json` | Off. Place it before or after the command for one typed result or failure on stdout; diagnostics use stderr. |
| `--root` | Discover the workspace from the selected record, or from the current directory for catalog commands and selections by run ID. An explicit value selects that workspace. |
| `--left-root`, `--right-root` | Discover each comparison record's workspace independently; override either side explicitly when needed. |
| `--trust URL` | Repeat for each approved executable source repository. Verification commands require explicit approval; execution commands already trust their current workspace and accept additional approvals. |
| `--timeout N` | Unset. A positive value bounds each stage or metric worker invocation. |
| `run many --workers N` | `1`. Bounds simultaneous runs; accepts values of at least one. |
| `run many --failfast` | Off. Enable it to stop scheduling further runs after a failure. |

Specific commands describe their remaining options in `--help`, including
restore destinations, authoring inputs, knowledge records, and MCP access.

## Discover exact arguments

```bash
viper
viper help run
viper help knowledge search
viper catalog atlas --limit 10
viper catalog runs --experiment experiment_id --status succeeded
viper catalog measurements loss --run RUN_ID
```

**Catalog naming rule:** a collection command lists that resource; its positional
operands identify the resource itself. Omit them to list all matching records.
Do not introduce a separate list verb or a redundant identifier flag.

- `viper catalog runs RUN_ID` and `viper catalog results RUN_ID` select runs by ID.
- `viper catalog artifacts MODEL_NAME` selects artifacts by name.
- `viper catalog measurements METRIC_NAME` selects measurements by metric ID.
- `viper catalog benchmarks BENCHMARK_ID` selects benchmark records.

Use `--run ID` only to restrict artifacts, measurements, or benchmarks to a
producer run. Other selectors are named filters: experiment, variant, status,
tag, date, and collection-specific attributes. Multiple positional identities
are alternatives; different filters intersect. Separate tag filters also
intersect. Bare `viper catalog` shows the command guide.
The parser in [`viper.cli`](../../src/viper/cli.py) defines the arguments and defaults.

## Source trust

`verify run`, `verify benchmark`, `verify pointer`, `run trace`, `run compare`, and
`catalog rebuild` require `--trust`. Pass the source repository URL recorded by
the run; repeat the option when more than one repository supplies code. Verification can
load executable workspace code, including artifact loaders. Select repositories whose
code you have reviewed.

Plan commands `plan check`, `stage freeze`, `run`, `stage`, `retry`, `run many`,
`run finalize` and `benchmark execute` accept repeated `--trust` flags for additional
approved producer repositories. The current workspace source remains the default.

Use `stage freeze STAGE_SPEC --input NAME RUN_PATH` to select a
prior-run artifact during authoring. Repeat the option for multiple inputs.
Append `STAGE_ID ARTIFACT_NAME` for a named output and use `--output NAME`
if the new plan needs an explicit result selection. The command returns
the frozen stage and run paths; it does not execute either.

Run `viper benchmark execute RESOLVED_RUN` from the workspace to confirm
the benchmark selected by that saved run's plan. Replace `RESOLVED_RUN`
with the actual path to its `resolved.yaml`. The result remains in the
experiment run directory; `catalog benchmarks` queries results by benchmark ID.

Use `viper --json run progress RUN_ID --root .` to find a run's latest journal.
For a returned publication path, use `viper --json publication progress PATH --root .`.
After a failed upload, `viper --json publication retry PATH --root .` requests
recovery of the existing upload operation.

## Artifact discovery and storage

Search by output name, producer stage, full run ID, or scientific data role.
Use the full ID directly with `catalog restore`, `verify run`, `run trace`, `run compare`
and `run export`; these commands also accept a manifest path or a ViperCloud run URI.
For a selected restore, use `viper catalog restore RUN_ID STAGE.ARTIFACT`.

```bash
viper catalog atlas cell_qc
viper catalog artifacts --stage prepare --role train --limit 10
viper catalog locate atlas cell_qc
viper catalog locate atlas --run 01ARZ3NDEKTSV4RRFFQ69G5FAV --paths
viper --json catalog locate prepare.atlas --run 01ARZ3NDEKTSV4RRFFQ69G5FAV
```

Use a full run ID from the table in place of the example ID. Filters use exact
recorded values. Repeated values within one filter are alternatives; different
filters intersect. The catalog preserves every matching run and earlier version.

| Option | Default and effect |
| --- | --- |
| `NAME ...` | All output names when omitted; positional names are alternatives. |
| `--stage ID` | All producer stages. Repeat for several exact stage IDs. |
| `--run ID` | All runs. Each value must be a full run ID; repeat to query several runs. |
| `--role ROLE` | All roles. Choose `train`, `tune`, `test`, or `benchmark`; repeat as needed. |
| `--limit N` | `20` per page; accepts `1` through `500`. |
| `--offset N` | Zero by default; skip N matching results with the same filters. The next-page command preserves filters and freezes relative date cutoffs. JSON retains the query-bound cursor. |
| `--query JSON` | `{}`. Supply the typed query fields as one JSON object. Assign each field through JSON or its flag, once; overlap is an error. |
| `catalog locate --paths` | Off. Expand each member's local states, absolute local paths, and full recorded remote addresses. `--json` continues to return the typed JSON document. |

Locate always returns a page of matching artifacts. Use a single `STAGE.ARTIFACT` operand to qualify a name, or `--stage` as an additional filter for bare names. The table includes the recorded workspace-relative experiment path.

The status table's **PREFERENCE** is the saved choice. **POLICY** resolves that
artifact's own choice against the current workspace default. With a default of
keep, both `inherit` and `keep` display `POLICY keep`. Shared-byte protection is
separate: an artifact with `POLICY offload` can still show `LOCAL 1/1 shared`
when another reference requires those same bytes. One keep subscriber protects
shared content; changing one artifact's preference preserves the others' choices.

**LOCAL** counts members with an unchanged registered copy using file metadata;
it gives no fresh hash verification. **REMOTE (RECORDED)** summarizes historically verified
backing recorded locally. Inspection reads the catalog, registry and local file
metadata while leaving payloads and remote storage alone. Current remote
availability stays unknown. Missing registry evidence is reported as unknown;
bundles can have partial local coverage or mixed per-member permission.

Use `--paths` for each member's offload permission and locations, or `--json`
for `preference`, `default_offload`, and the complete `members` observations.
Policy permission still leaves publication, active-reader, and ownership checks
to cleanup. These meanings follow the [storage observations](../../src/viper/artifacts.py)
and [CLI renderer](../../src/viper/_cli_render.py). See also
[artifact storage inspection](../how-to/catalog-knowledge-mcp.md#inspect-artifact-storage).

## Export an artifact pointer

```bash
viper export pointer RUN_ID train.model > config/model.json
```

Use a full run ID, manifest path or ViperCloud URI. Omit the output name to
select the estimator, or use a unique name without the stage prefix. The
command calls the same verified artifact selector as Python's `artifact()`
and emits its native `ArtifactPointer` as JSON. Use `--trust URL` for additional
approved source repositories, and `--json` for the typed response envelope.
The exported pointer designates existing evidence. Publication and retention
remain separate operations. Choose a cloud run reference for portable recovery.

Reload the file with `artifact(ArtifactPointer.model_validate_json(path.read_text()))`.
Verify the exported pointer and its payload with:

```bash
viper verify pointer config/model.json --trust https://github.com/example/workspace
```

See [artifact selection](api.md#reopen-a-run-or-select-a-saved-output).

## Set artifact policy

Start with `catalog artifacts`, copy the desired full run ID, inspect it, and
choose exactly one policy. Replace `RUN_ID` below with that ID:

```bash
viper catalog retention RUN_ID atlas keep
viper catalog retention RUN_ID download.atlas offload
viper catalog retention RUN_ID atlas inherit
viper --json catalog locate atlas --run RUN_ID
```

Retention takes three required positional arguments: the full run ID or saved run YAML path, the output name (qualified by stage when ambiguous), and the preference. Each policy covers the artifact's complete membership.

| Choice | Saved effect and work performed |
| --- | --- |
| `keep` | Save keep, then resolve and verify every member synchronously. Missing payloads can be restored before the command returns. A later resolution error leaves keep saved. |
| `offload` | Save permission for eligible managed copies to be removed and wake the existing publication/cleanup worker. Shared keep subscribers and pending readers still protect bytes. |
| `inherit` | Follow the current `storage.offload` setting and wake that worker. Its default `false` means keep; `true` permits eligible offload. |

There is no implicit preference. Every policy command first
verifies producer evidence, so even offload/inherit can wait for synchronous
reads or verification. The CLI prints its result after this local operation
finishes. Large keep/restore calls and local hashing can remain quiet; the
current CLI provides no per-byte progress meter. Existing GCS progress hooks
report operation boundaries when a caller supplies a sink; the CLI policy path
creates its storage clients without that sink.

Uploads and later eligible cleanup use the existing detached publication worker.
Inspect an existing saved publication operation with `publication progress`;
`publication retry` requests recovery of an existing failed operation. Offload permission alone
promises neither an immediate deletion nor a new upload. Cleanup also requires
successful whole-driver completion, closed publication collection, verified
backing/discovery records, released readers, and an unchanged managed copy.
The [policy implementation](../../src/viper/retention.py) and
[publication worker launcher](../../src/viper/_offload.py) define those phases;
see the [retention guide](../how-to/cloud-storage.md#local-availability-and-retention)
for restoration and shared-byte details.

## Knowledge commands

Knowledge operations use nested commands:

```bash
viper knowledge rebuild --root .
viper --json knowledge search '{"kind":"assertions","limit":20}'
viper knowledge publish --help
```

The final argument to `knowledge search` selects the typed API operation. For example,
use `knowledge search JSON` with a typed query kind.
See [catalog and knowledge](../how-to/catalog-knowledge-mcp.md) for indexing and
publication.

`knowledge journal RESOLVED_RUN --trust URL` parses and encodes that
run's current scientific journal from saved evidence. It honors
`[journals].enabled`; see the [complete journal example](../how-to/journals.md).

## Exit status

Typed command failures return exit status 1. A preflight result with failed checks also
returns 1. Successful dispatch returns 0, including a completed batch whose individual
runs failed; inspect the batch result for those outcomes.

By default failures go to standard error. With `--json`, the compact result or
failure document goes to standard output. The `mcp` command starts a stdio protocol server and
returns the server's exit status.
