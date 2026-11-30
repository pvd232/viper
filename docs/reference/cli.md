# CLI reference

The installed `viper` command maps each subcommand to one typed operation.

## Output mode

Human-readable output is the default. Put `--json` before the subcommand to receive one
typed success or failure document:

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
| Inspect and recover runs | `status`, `plan-diff`, `compare-runs`, `lineage`, `restore`, `export-run`, `publication-status`, `retry-publication` |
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

## Knowledge commands

Knowledge operations use nested commands:

```bash
viper knowledge refresh --root .
viper --json knowledge search search_assertions --root . --query '{"limit":20}'
viper knowledge publish --help
```

The final argument to `knowledge search` selects the typed API operation. For example,
use `knowledge search search_assertions` to select the `search_assertions` operation.
See [catalog and knowledge](../how-to/catalog-knowledge-mcp.md) for indexing and
publication.

`knowledge journal RESOLVED_RUN --trust-source URL` parses and encodes that
run's current scientific journal from saved evidence. It honors
`[journals].enabled`; see the [complete journal example](../how-to/journals.md).

## Exit status

Typed command failures return exit status 1. A preflight result with failed checks also
returns 1. Successful dispatch returns 0, including a completed batch whose individual
runs failed; inspect the batch result for those outcomes.

Human-readable failures go to standard error. In JSON mode, the result or failure
document goes to standard output. The `mcp` command starts a stdio protocol server and
returns the server's exit status.
