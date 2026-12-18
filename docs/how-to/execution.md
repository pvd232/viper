# Execute a plan and read its result

Use `execution.run()` for one plan. Use `execution.run_many()` when you want
per-run outcomes for a batch.

## Run a Python draft

Continue in the entry-point block of the [CPU tutorial](../tutorials/getting-started.md#4-run-the-declared-experiment),
after its `draft = plan(...)` declaration:

```python
from viper import execution

resolved_run = execution.run(draft)
print(resolved_run.status)
print(resolved_run.path)
```

VIPER first saves the plan, then checks it and runs its stages. The call
returns after the completed run passes verification. The
[CPU tutorial](../tutorials/getting-started.md) supplies the complete setup.

Execution hashes a payload when it enters immutable storage and then uses its
sealed byte count and SHA-256 receipt during ordinary run closure and retry.
Call `verify_run` when you need an independent pass that retrieves and hashes
the stored payload bytes again.

## Saved run files

`execution.run(draft)` saves the plan and runs it. Each run directory contains
`spec.yaml` for the plan and `resolved.yaml` for the result. Keep the plan path
when a run fails; [retry](retry-restore-compare.md#retry-a-failed-run) uses it to
start another attempt.

To execute an existing plan by path, VIPER uses its registered frozen snapshot
when available, or its committed Git records. Python and CLI infer the
workspace from the supplied path. MCP confines execution to the server's
workspace. A Python draft passed to `execution.run()` is frozen by the call;
retry uses the same immutable plan reference.

`timeout_seconds` limits each stage or metric worker invocation. A run with
several stages can take longer than that limit in total. HTTP requests also
have the timeout declared by their retrieval policy.

Use `trusted_source_repositories` with preflight, run, retry, batch or benchmark
when a verified producer comes from another approved source repository.
VIPER uses that approval when registering the run, checking its plan and verifying its results.

## Execute one stage independently

Pass the canonical stage specification to the same execution lifecycle:

```python
result = execution.stage(stage_spec_path)
print(result.path)
```

The corresponding CLI command is `viper stage STAGE_SPEC`; the MCP tool is
`execute_stage`, with a `stage_spec` argument.

If the stage already belongs to a one-stage run, VIPER executes that run.
Otherwise, if its inputs already refer to available external or stored
inputs, it freezes a new one-stage plan with a new run identity and a
separate experiment definition. The new plan preserves the selected stage's
configuration, source, runtime requirements, replicate and metrics. It does
not change the parent run or publish a partial parent result.

Author former same-run inputs before execution. For example, after
independently executing a preparation stage:

```python
from viper.authoring import freeze_stage_plan, input

frozen = freeze_stage_plan(
    embed_spec_path,
    inputs=(input("features", source=prepared.output),),
)
result = execution.stage(frozen.stage_path)
```

Here `prepared` is the completed preparation run. `prepared.output` selects
its declared estimator, including its role and immutable identity.
Use `prepared.outputs["features"]` to select a specific output by name. If the
stage has several outputs and no clear default, choose `output` during authoring.

For CLI use, freeze the stage first and execute the returned `stage_spec`:

```bash
viper --json freeze-stage-plan EMBED_SPEC --input features PREPARED_RESULT
viper stage FROZEN_STAGE_SPEC
```

Repeat `--input NAME RUN_PATH` for each former same-run input. Append the
stage and artifact names to select a nonterminal output, as in
`--input features PREPARED_RESULT prepare features`.

In execute-mode MCP, call `freeze_stage_plan` with:

```json
{
  "stage_spec": "EMBED_SPEC",
  "inputs": [{"name": "features", "run_path": "PREPARED_RESULT"}]
}
```

Replace the placeholders with saved workspace paths. Add `stage_id` and
`artifact_name` together for a named output. Pass the returned `stage_spec`
to `execute_stage` in a separate call. The authoring operation only saves
the plan; it does not allocate an execution attempt.

Execution accepts only the saved stage path and runtime options. It never
replaces frozen inputs. Retry a failure using its new run's `spec.yaml`.

The selected output of an ordinary run is stored in the existing `estimator`
field. A diagnostic report can be that terminal output but cannot feed another
stage. Independent evaluation preserves the input data roles; it does not
attest that a benchmark passed. Formal benchmark confirmation still requires
the frozen benchmark contract and its model selection.

## Inspect the returned object

Runs and benchmarks expose the same result attributes:

| Attribute | Meaning |
| --- | --- |
| `status` | Outcome recorded by the completed operation. |
| `path` | Local path of the saved record. |
| `record` | The parsed `RunResult` or `BenchmarkResult`. |
| `reference` | Immutable location, byte count, and digest of the saved record. |
| `publication_path` | Existing background publication operation, or `None` for a local run. |

For a completed run, `resolved_run.output` selects the declared estimator.
`resolved_run.outputs["model"]` selects the unique output called `model`.
Both return an [artifact](../reference/api.md#reopen-a-run-or-select-a-saved-output).

A run also exposes `journal_path`, the attempt's state-change log. For example:

```python
print(resolved_run.record.successful_attempt_id)
print(resolved_run.reference.sha256)
print(resolved_run.journal_path)
```

The local `path` belongs to the Python result wrapper. Keep the printed
`resolved.yaml` path for later artifact access. The persisted record references
the frozen plan and attempts, and the plan identifies the estimator.
The [cloud training and inference guide](cloud-storage.md#download-infer-and-release)
opens that estimator directly from its saved YAML path. The catalog also
retains named artifact selections. See
[`viper.execution.results`](../../src/viper/execution/results.py) for the return
models and [the protocol reference](../reference/protocol.md) for stored records.

## Handle a failed operation

A single-run call raises when execution or verification fails. Inspect the
attempt journal and use the [troubleshooting guide](troubleshooting.md) to locate
the cause. A transient host failure can be retried with the same plan. A source
or config change requires a new plan.

Applications that need stable error codes can use the
[typed API](../reference/api.md#typed-operations). Direct execution functions
raise exceptions. Direct typed operations raise `ViperError` on expected failures;
`api.dispatch()` converts those exceptions to a `ViperFailure` result.

## Handle partial batch failure

The [variants example](../../examples/variants.py) constructs `root` and
`drafts` for its four variant-replicate pairs. Replace its batch call and result loop with:

```python
batch = execution.run_many(drafts, root=root, max_concurrency=2, stop_on_failure=True)
for entry in batch.runs:
    if entry.status == "succeeded":
        assert entry.result is not None
        print(entry.run_id, entry.result.path)
    elif entry.status == "failed":
        assert entry.failure is not None
        print(entry.run_id, entry.failure.message)
    else:
        print(entry.run_id, entry.skip_reason)
```

Results retain input order. With `stop_on_failure=True`, VIPER stops scheduling
new runs after a failure; already-started runs finish. Drafts are saved and validated before scheduling begins. The
[variants guide](variants-and-replicates.md) shows how to construct the drafts.

## Read a benchmark outcome

The [evaluation example](../../examples/evaluation.py) creates a benchmark
named `holdout_v1` and includes it in the plan before execution. Executing that
plan writes `benchmarks/holdout_v1/spec.yaml`. The confirmation selects the
benchmark from the saved candidate's frozen plan:

```python
confirmation = execution.benchmark(resolved_run.path)
print(confirmation.status)
print(confirmation.path)
```

`verified` means the comparison matched and the benchmark omitted thresholds.
`passed` means the comparisons and declared thresholds passed. `failed` means
an artifact or metric comparison or a threshold failed. An execution or
verification error raises an exception. See
[metrics and benchmarks](metrics-and-benchmarks.md) for the benchmark declaration.
