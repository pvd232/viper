# CLI reference

The installed `viper` command maps each subcommand to one typed operation.

## Output mode

`search-artifacts` and `artifact-status` print compact tables. Add `--paths` to
`artifact-status` for labeled local and recorded cloud locations. Other commands print indented JSON. Put `--json` before any subcommand
for its typed success or failure document in compact JSON:

```bash
viper --json verify-run path/to/resolved.yaml \
  --root . \
  --trust-source https://github.com/example/workspace
```

## Command groups

| Goal | Commands |
| --- | --- |
| Create and inspect a workspace | `init`, `capabilities`, `schema`, `env doctor` |
| Author, validate or execute plans | `validate-stage`, `validate-resolved-stage`, `validate-run`, `preflight`, `freeze-stage-plan`, `stage`, `run`, `run-many`, `retry` |
| Verify evidence | `verify-run`, `verify-benchmark`, `verify-pointer`, `execute-benchmark` |
| Inspect and recover runs | `status`, `plan-diff`, `compare-runs`, `lineage`, `restore`, `artifact-policy`, `artifact-status`, `export-run`, `publication-status`, `retry-publication` |
| Build and query the catalog | `catalog-refresh`, `search-runs`, `search-artifacts`, `search-measurements`, `search-benchmarks` |
| Publish and query knowledge | `knowledge refresh`, `knowledge journal`, `knowledge publish`, `knowledge search` |
| Serve agent clients | `mcp` |

## Discover exact arguments

```bash
viper --help
viper run --help
viper knowledge search --help
```

The parser in [`viper.cli`](../../src/viper/cli.py) is authoritative for command names,
positional arguments, defaults, and option placement.

## Source trust

`verify-run`, `verify-benchmark`, `verify-pointer`, `lineage`, `compare-runs`, and
`catalog-refresh` require `--trust-source`. Pass the source repository URL recorded by
the run; repeat the option when more than one repository supplies code. Verification can
load executable workspace code, including artifact loaders. Select repositories whose
code you have reviewed.

Plan commands `preflight`, `freeze-stage-plan`, `run`, `stage`, `retry`, `run-many` and
`execute-benchmark` accept repeated `--trust-source` flags for additional
approved producer repositories. The current workspace source remains the default.

Use `freeze-stage-plan STAGE_SPEC --input NAME RUN_PATH` to select a
prior-run artifact during authoring. Repeat the option for multiple inputs.
Append `STAGE_ID ARTIFACT_NAME` for a named output and use `--output NAME`
if the new plan needs an explicit result selection. The command returns
the frozen stage and run paths; it does not execute either.

Run `viper execute-benchmark RESOLVED_RUN` from the workspace to confirm
the benchmark selected by that saved run's plan. Replace `RESOLVED_RUN`
with the actual path to its `resolved.yaml`. The result remains in the
experiment run directory; `search-benchmarks` queries results by benchmark ID.

Use `viper --json status --run-id RUN_ID --root .` to find a run's latest journal.
For a returned publication path, use `viper --json publication-status PATH --root .`.
After a failed upload, `viper --json retry-publication PATH --root .` requests
recovery of the existing upload operation.

## Artifact discovery and storage

Search by output name, producer stage, full run ID, or scientific data role:

```bash
viper search-artifacts --artifact atlas --artifact cell_qc
viper search-artifacts --stage prepare --role train --limit 10
viper artifact-status --artifact atlas --artifact cell_qc
viper artifact-status --run 01ARZ3NDEKTSV4RRFFQ69G5FAV --artifact atlas --paths
viper --json artifact-status --run 01ARZ3NDEKTSV4RRFFQ69G5FAV --artifact prepare.atlas
```

Use a full run ID from the table in place of the example ID. Both discovery and status accept repeated `--artifact`,
`--stage`, `--run`, or `--role` filters. Status name filters include every matching
run; they preserve earlier versions rather than selecting the latest implicitly.
Different filters intersect. `--query` accepts the existing JSON query fields;
assign each field through either a flag or JSON to avoid conflicting definitions.
Continue either paged command with its printed `--cursor` and the same filters.

`artifact-status --run ID --artifact NAME` and `artifact-policy --run` share the same
exact catalog selection. A status query uses `--limit` and `--cursor` to page
through several selections. Supply `STAGE.ARTIFACT` when several stages use the same output name.
Use `artifact-policy` with `--keep`, `--offload`, or `--inherit` to change that selection's
preference; see [the retention examples](../how-to/cloud-storage.md#local-availability-and-retention).
The status summary separates the saved
preference, workspace default, shared-file policy, local copies, and recorded
verified backing. The summary identifies cloud buckets; `--paths` expands local
paths and complete cloud addresses, including shared backing under another
filename. Missing registry evidence is reported as unknown. For the
meaning of these observations, see [artifact storage inspection](../how-to/catalog-knowledge-mcp.md#inspect-artifact-storage).

## Knowledge commands

Knowledge operations use nested commands:

```bash
viper knowledge refresh --root .
viper --json knowledge search --root . --query '{"kind":"assertions","limit":20}'
viper knowledge publish --help
```

The final argument to `knowledge search` selects the typed API operation. For example,
use `knowledge search --query JSON` with a typed query kind.
See [catalog and knowledge](../how-to/catalog-knowledge-mcp.md) for indexing and
publication.

`knowledge journal RESOLVED_RUN --trust-source URL` parses and encodes that
run's current scientific journal from saved evidence. It honors
`[journals].enabled`; see the [complete journal example](../how-to/journals.md).

## Exit status

Typed command failures return exit status 1. A preflight result with failed checks also
returns 1. Successful dispatch returns 0, including a completed batch whose individual
runs failed; inspect the batch result for those outcomes.

By default failures go to standard error. With `--json`, the compact result or
failure document goes to standard output. The `mcp` command starts a stdio protocol server and
returns the server's exit status.
