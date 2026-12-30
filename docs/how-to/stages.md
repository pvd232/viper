# Compose stages

A stage is a function with declared outputs and zero or more declared inputs.
Connect stages by passing an earlier stage's output to a later stage's input.
A source-and-config stage may omit inputs when its frozen workspace source and
configuration fully determine its outputs.

The [complete pipeline](../tutorials/stages.md) connects preparation, feature
computation, training, and diagnostics. The snippets below explain those stage
functions; the tutorial includes all imports, declarations, and the entry point.

## Use the stage context

When VIPER executes a stage, it constructs a `StageContext` and passes it as the
function's first argument. You declare the inputs, outputs, metrics, and config
with `stage()`; VIPER supplies their runtime values through that argument.
For example, `sort_rows(context: StageContext[BuildConfig])` below receives a
validated `BuildConfig` as `context.config`.

| Attribute | Value supplied to the stage |
| --- | --- |
| `config` | Validated settings from `stage(config=...)`, using the config class named in the decorator. |
| `inputs` | Read-only mapping from declared input names to `Readable` values or mappings of bundle-member names to `Readable` values. A source-and-config stage receives an empty mapping. |
| `outputs` | Mapping from the names in the stage's output declaration to destination `Path` objects. VIPER creates the parent directories; your function writes the files. |
| `metrics` | Select a metric by its decorated function or class. Use `context.evaluate(loss, values)` to compute a result or `context.metrics[loss].log(value)` for a scalar you already computed. Both return a `Result`. Metrics configured for recomputation run separately. |
| `numpy_generators` | Mapping from generator names in the run's reproducibility settings to initialized NumPy generators. Use these generators for random sampling and checkpoint their state when saving training progress. |
| `jax_keys` | Mapping from declared JAX key names to initialized typed PRNG keys. Copy or split keys in the stage and checkpoint the next unused keys. |

Run, attempt and stage identifiers remain in execution evidence. Use declared
config values when a setting must affect computation.

For a single-file input named `dataset`, read through its file value:

```python
value = context.input_file("dataset")
with value.open() as stream:
    dataset = stream.read()
```

For a directory input, use `context.input_dir("dataset")` to obtain the
read-only mapping of relative member names to file values. Both accessors
raise `TypeError` if the declared input has the other kind. The resolver
checks the bytes and supplies a seekable, read-only stream. Output sinks remain
writable paths. The file value's `identity` holds its SHA-256 and byte count.

The dictionary keys come from your declarations. In the build example below,
a file input named `source` supplies `context.input_file("source")`, and
`{'dataset': ...}` supplies `context.outputs["dataset"]`.
A lookup using an undeclared name raises `KeyError`.

## Enforce declared file access

Set `file_access="declared"` on `stage()` when the invocation receipt must show
that the workspace function successfully opened every declared input for reading
and confined its file writes to declared outputs and attached metric files. The
complete build-stage declaration below enables this mode.

The worker observes Python file-open events during the workspace function. It
rejects an undeclared read-open, an undeclared write-open, a working-directory
change, or a Python thread or child-process launch. A successful return requires
one successful Python read-open beneath every declared input path. The audit hook
rejects undeclared open attempts before the operation; temporary wrappers around
`builtins.open`, `io.open`, and `os.open` retain operations that return
successfully. The receipt proves successful access through those Python APIs.
Semantic use of particular bytes requires separate evidence.
`StageInvocationReceipt.file_access` stores the accepted repository-relative
read and write paths, and verification checks those paths against the frozen
stage specification.

This mode checks cooperative stage code. Hostile code requires an operating-system
sandbox because Python permits code to bypass hooks installed with
`sys.addaudithook()`. The recorded runtime environment covers interpreter-owned
files beneath `sys.prefix` and `sys.base_prefix`; the stage receipt omits them.
Native-library file access appears in the receipt only when the library emits a
Python audit event. Test the actual loader used by the stage before relying on
this mode for that file type. The default `file_access="unrestricted"` preserves
the ordinary stage execution path.

See Python's [`sys.addaudithook()` documentation](https://docs.python.org/3/library/sys.html#sys.addaudithook)
and [audit-event table](https://docs.python.org/3/library/audit_events.html).

Metric functions receive the values supplied to `evaluate()` or the files
selected for [recomputation](metrics-and-benchmarks.md#recompute-a-stateless-metric).

## Choose a stage kind

| Work | Declaration | Config | Outputs | Objective |
| --- | --- | --- | --- | --- |
| Retrieve files over HTTP | `download()` | HTTP policy and optional `HttpConfig` | One output for each request name | Omit |
| Prepare data or other inputs | `@build` | `BuildConfig` | Output mapping | Omit |
| Compute representations | `@embed` | `EmbedConfig` | Output mapping | Optional |
| Fit a model | `@train` | `TrainConfig` | Required: `model`, `resume_state` | Required |
| Evaluate a model | `@eval` | `EvalConfig` | Required: `predictions` | Required |
| Produce a diagnostic report | `@diagnostic` | `DiagnosticConfig` | Output mapping | Omit |

The decorators and stage models are defined in
[`viper.stages`](../../src/viper/stages.py). The constructors are in
[`viper.authoring`](../../src/viper/authoring.py). Download stages are executed
by VIPER; the other kinds invoke a workspace function.

The following examples belong in importable Python files in your workspace.
They demonstrate separate stage declarations. Commit the files before creating
a plan, and supply the source and runtime records shown in the
[CPU tutorial](../tutorials/getting-started.md).

## Build an input artifact

This build stage sorts the rows of a CSV file while preserving its header:

```python
from viper.roles import DataRole

from examples.workflow_functions import load_text

from viper.authoring import input, stage
from viper.config import BuildConfig
from viper.outputs import output
from viper.stages import StageContext, build


@build(config=BuildConfig)
def sort_rows(context: StageContext[BuildConfig]) -> None:
    header, *rows = load_text(context.inputs["source"]).splitlines()
    destination = context.outputs["dataset"]
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text("\n".join([header, *sorted(rows)]) + "\n", encoding="utf-8")


prepared = stage(
    sort_rows,
    stage_id="prepare",
    inputs=(input("source", path="examples/data/tiny.csv", data_role=DataRole.TRAIN),),
    outputs={
        'dataset': output(relative_path="sorted.csv", loader=load_text, data_role=DataRole.TRAIN)
    },
    file_access="declared",
)
```

The local input is captured for the run. The output loader describes how to
read the resulting artifact; the stage itself writes the file.

## Connect an embedding stage

This example imports the CSV preparation stage as `prepared` from the
[pipeline example](../../examples/stages.py). It turns each selected value into
two features: the value and its square.

```python
from viper.roles import DataRole

import json

from examples.stages import prepared
from examples.workflow_functions import load_text
from viper.authoring import stage
from viper.config import EmbedConfig
from viper.outputs import output
from viper.stages import StageContext, embed


@embed(config=EmbedConfig)
def polynomial_features(context: StageContext[EmbedConfig]) -> None:
    rows = load_text(context.inputs["dataset"]).splitlines()[1:]
    values = [float(row.split(",")[0]) for row in rows]
    features = [[value, value * value] for value in values]
    destination = context.outputs["features"]
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(features), encoding="utf-8")


embedded = stage(
    polynomial_features,
    stage_id="embed",
    inputs=(prepared.outputs["dataset"],),
    outputs={
        'features': output(relative_path="features.json", loader=load_text, data_role=DataRole.TRAIN)
    },
)
```

Include `prepared` before `embedded` in the variant's `stages` tuple. During
execution, VIPER supplies the prepared artifact through
`context.inputs["dataset"]`. The input name belongs to the receiving function;
it can differ from the producing output's name.

## Train and save a checkpoint

The [CPU example](../../examples/cpu_quickstart.py) contains a complete training
function and its output mapping. A training stage must declare a
metric objective and write both the model and resume state.

The model output stores learned model values. `ResumeState` stores the optimizer,
random generators, and data-loader state. These are separate files because
using a trained model for prediction and resuming its training require different
state. See [resume training](retry-restore-compare.md#resume-training-from-a-checkpoint)
for the restoration order.

The [pipeline's training declaration](../../examples/stages.py) imports the
quickstart's training function and connects it to the sorted CSV output.

## Evaluate against saved test data

An evaluation stage consumes a `model`, a `test` dataset, and at least one named
split. The test and splits must be artifacts from a completed run with data
role `test` or `benchmark`. The model can come from an earlier stage in the
current run or a completed run.

Run the complete [evaluation example](../../examples/evaluation.py) from the
repository root:

```bash
python -m examples.evaluation
```

It first seals training data, test data and split indices in a separate run, then
trains and evaluates the model, and finally executes the benchmark confirmation.
The printed `data`, `result`, and `benchmark` paths identify each saved result.

`evaluation_stage(training, test_data, test_split)` accepts the training stage
and two artifacts from a completed run: a CSV with an `x,y` header and a JSON
list of row indices such as `[0, 2]`. The complete
[evaluation example](../../examples/evaluation.py) creates these declarations
and calls this function.

The returned stage connects the model to its metric:

| Declaration | Connection |
| --- | --- |
| `training.outputs["model"]` in `inputs` | Supplies the training stage's model to `predict`. |
| `predictions` in the output mapping | Names the file where `predict` writes `[prediction, target]` pairs. |
| `computations=(rmse,)` | Attaches RMSE to this evaluation stage. |
| `name="predictions"` in `MetricDependency` | Binds this output to the metric’s `predictions` parameter. |

The variant contains both stages. Each has a `stage_id`; output names such as
`model` and `predictions` belong to their stage. The run identifies the execution
that produced the files.

```python
from viper.roles import DataRole

import json

from examples.workflow_functions import load_text
from viper import Artifact
from viper.authoring import StageDraft, input, stage
from viper.artifact_values import Readable
from viper.config import EvalConfig
from viper.metrics import (
    FloatComparator,
    MetricDependency,
    measure,
    min,
    metric,
)
from viper.outputs import output
from viper.stages import StageContext, eval


@eval(config=EvalConfig)
def predict(context: StageContext[EvalConfig]) -> None:
    model = json.loads(load_text(context.inputs["model"]))
    rows = [
        tuple(float(value) for value in row.split(","))
        for row in load_text(context.inputs["test"]).splitlines()[1:]
    ]
    indices = json.loads(load_text(context.inputs["holdout"]))
    pairs = [[model["weight"] * rows[index][0], rows[index][1]] for index in indices]
    destination = context.outputs["predictions"]
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(pairs), encoding="utf-8")


@metric
def root_mean_squared_error(predictions: Readable) -> float:
    """Read predict's saved [prediction, target] pairs and return their RMSE."""
    pairs = json.loads(load_text(predictions))
    if not pairs:
        raise ValueError("root_mean_squared_error requires at least one prediction")
    squared_errors = [(prediction - target) ** 2 for prediction, target in pairs]
    return (sum(squared_errors) / len(pairs)) ** 0.5


rmse = measure(
    root_mean_squared_error,
    dependencies=(
        MetricDependency(source="artifact", name="predictions", data_role=DataRole.BENCHMARK),
    ),
    comparator=FloatComparator(mode="absolute", tolerance=1e-12),
)


def evaluation_stage(
    training: StageDraft, test_data: Artifact, test_split: Artifact
) -> StageDraft:
    """Evaluate the trained model against saved test rows and split indices."""
    return stage(
        predict,
        stage_id="eval",
        file_access="declared",
        eval_id="holdout",
        inputs=(
            training.outputs["model"],
            input("test", source=test_data),
            input("holdout", source=test_split),
        ),
        split_inputs=("holdout",),
        outputs={
            'predictions': output(
                relative_path="predictions.json",
                loader=load_text,
                data_role=DataRole.BENCHMARK,
            )
        },
        computations=(rmse,),
        objective=min(rmse),
    )
```

For a benchmark, first seal the training data and use its artifact reference in
the training stage, as the complete example does. Then place the evaluation
after training in the variant's stages. VIPER computes `rmse`
after `predict` has written the predictions file. The metric reads that saved
file again during verification.
The split's data role must match the test dataset's role. Use a predictions
role compatible with those inputs; benchmark data remains `benchmark`.

Include the [benchmark declaration](metrics-and-benchmarks.md#add-benchmark-criteria)
in the plan, as the complete example does. For an evaluation-only run, use
stored test inputs and matching prediction and metric roles. A one-stage
evaluation can retain benchmark-role data, but does not confirm a benchmark.

## Add a diagnostic report

A diagnostic stage observes inputs and produces a report. Omit its objective.
Its outputs are terminal: another stage cannot consume them. A diagnostic
report can be the selected terminal artifact of an ordinary run; a benchmarked
run must still select its trained model.

```python
from viper.roles import DataRole

from examples.stages import prepared
from examples.workflow_functions import load_text
from viper.authoring import stage
from viper.config import DiagnosticConfig
from viper.outputs import output
from viper.stages import StageContext, diagnostic


@diagnostic(config=DiagnosticConfig)
def count_rows(context: StageContext[DiagnosticConfig]) -> None:
    rows = load_text(context.inputs["dataset"]).splitlines()[1:]
    destination = context.outputs["report"]
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(f"rows: {len(rows)}\n", encoding="utf-8")


report = stage(
    count_rows,
    stage_id="report",
    inputs=(prepared.outputs["dataset"],),
    outputs={
        'report': output(relative_path="rows.txt", loader=load_text, data_role=DataRole.TRAIN)
    },
)
```

## Reuse a verified stage result

The [complete recovery example](../../examples/recovery.py) demonstrates a
successful retry followed by reuse in a new run.

Workspace stages default to `reuse="verified"` in Python authoring and parsed
stage specifications. Set `reuse="never"` to execute the stage even when a matching
result is indexed. Existing specifications that record `reuse="never"` retain
that policy. After saving a successful verified run, VIPER automatically
adds its stages to the workspace catalog and retains earlier entries.
A later run discovers an identical stage through that automatic registration.

If a stage exposes certified results through an output, VIPER executes that
stage and each direct consumer of that output in the current attempt. This
also applies on retry, even if the consumer only reads the file. The plan
determines whether `context.result()` is available before any worker runs.
Other stages remain eligible for reuse.

The v6 bound-computation digest identifies the scientific binding independently
of the stage name and storage address. The catalog also requires a matching
stage name for reuse so measurement ownership remains explicit. A single-file
input contributes its byte count and SHA-256; a bundle contributes its exact
relative member names and content identities. Workspace config source bytes
also contribute to reuse identity, including helpers in the config module.
Earlier reuse keys require their producing version.
Runs completed before automatic registration, imported runs, and a deleted
catalog still need [a catalog rebuild](catalog-knowledge-mcp.md#build-the-local-catalog).

Run [the complete reuse program](../../examples/reuse.py) with:

```bash
python -m examples.reuse
```

It executes the CPU experiment twice with the default, then declares a training
stage with `reuse="never"` and executes it. It reads reuse keys from lineage,
verifies each result, restores each referenced model, and asserts that all three
model files have identical bytes. Reused artifacts are available through the
saved snapshot. Use `execution.restore()` with the returned reference when you
need a separately materialized file.
In a fresh workspace, the first and forced runs each execute training; the second
run reuses it. An existing matching candidate can make the first run reuse too.
These results demonstrate worker skipping and exact model parity for the example. Use fresh run IDs when forcing another execution of a saved plan.

Reused stages remain searchable as run evidence. Registration retains an existing
reuse target to avoid growing chains of reused runs. A successful retry can also
provide the first catalog candidate for a stage recovered from a failed attempt.
Registration uses the verification already performed at run completion. An
unavailable or busy catalog produces a warning and leaves the saved run
successful; index that result later with `catalog_rebuild`. Automatic registration
adds local indexing work. Its runtime cost and workload speedups remain
dependent on the stage's computation and artifact sizes; reused runs still
verify the source and restore its output files.

VIPER looks for a candidate with matching stage, config, inputs, runtime,
randomness, and metric identities. A matching candidate is verified and its
artifacts are copied into the new run's snapshot; otherwise the stage executes.
Each input contributes its declared name, data role, and verified content.
For a single file, changing its filename or storage location preserves the reuse
identity. Bundles also contribute their exact relative member names. The input
receipt separately records the original producer and exact selected references.
VIPER derives these identities automatically from the verified binding.
The new run records whether each stage executed or reused earlier work. A
benchmark confirmation executes the candidate stages independently.

Record every output-affecting input in the stage specification. Use
`reuse="never"` for a stage that must repeat an external action or read mutable
state outside its declared inputs: verified reuse skips the worker and its
side effects.
