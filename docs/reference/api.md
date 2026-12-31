# VIPER Python API

Use the domain modules to declare and execute experiments. Import the saved
artifact selector and its result type with `from viper import artifact, Artifact`.
For inspection, `api.search_runs()`
returns a page, `api.lineage(run=run_id)` returns a graph, and
`api.compare_runs(left=first.path, right=second.path)` returns a comparison.

Tools that need operation status and structured failures use `api.dispatch()`.
Its response preserves the protocol envelope. Python properties derive
`identical` from the ordered changes, `ready` from the checks, and `terminal`
and `next_states` from the recorded attempt state. JSON carries their inputs.
The [schema audit](../explanation/lean-ontology.md#field-only-declarations)
explains the reductions and the generation checks.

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
immutable bytes. Use `.output` for the declared estimator and `.outputs["name"]`
for a named output. See [execution results](../how-to/execution.md).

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

Omit `root=` to use the active workflow, a scoped workspace, or the nearest
ancestor with a `viper.toml`, in that order. A saved manifest path can identify
its own workspace. Paths starting with `experiments/` resolve from the workspace
even when you run Python in a subdirectory.

`read_source()` returns the checked-out commit and normalized repository
identity of `origin`. Select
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
| `stage()` | `StageDraft` | Connect a decorated function to config, inputs, outputs, metrics, an objective, and an optional input-root policy. |
| `factor(levels=("small", "large"))` | `FactorDraft` | Declare the ordered levels of one experimental factor. |
| `factor("width", levels={"small": 64, "large": 128})` | `Factor[int]` | Bind values to levels. Pass `.declaration()` to the matrix and use `.select(levels)` to read the selected value. |
| `Param[T]` | Field annotation | Accept a concrete value or bind a factor whose levels all validate against `T`. |
| `template.factors()` | `tuple[FactorDraft, ...]` | Collect axes in field order. Repeated IDs must agree on level order, types and values. |
| `Job.resolve(template, levels)` | `Job` | Select one value per factor and revalidate the concrete configuration. |
| `FactorDraft.level()` | `tuple[FactorId, LevelId]` | Select a permitted level while retaining its factor's name. |
| `matrix()` | `tuple[VariantDraft, ...]` | Build one variant for every factor-level combination. |
| `variant()` | `VariantDraft` | Declare one reusable stage graph and estimator artifact. |
| `replicate()` | `ReplicateDraft` | Declare one reproducible seed. |
| `experiment()` | `ExperimentDraft` | Group factors, variants, and replicates. |
| `plan()` | `RunPlanDraft` | Select one variant-replicate pair or author a complete single-stage run. |
| `freeze_stage_plan()` | `FrozenPlanFiles` | Freeze a saved stage with explicit authored inputs and output selection. |
| `expand()` | `tuple[RunPlanDraft, ...]` | Generate plans for selected variant-replicate pairs. |

These constructors are defined in [`viper.authoring`](../../src/viper/authoring.py).

The [typed factors example](../../examples/typed_factors.py) builds four cells
from batch size and a Boolean switch. Run `python -m examples.typed_factors`
from the repository root to print each resolved configuration.

Use `FactorConfig[Phase]` as the first base of each configurable model.
Annotate nested models with the same phase, as in `teacher: Teacher[Phase]`.
A factor in a named field makes the enclosing model a draft. Discovery follows
nested `FactorConfig` fields in declaration order. Keep bindings out of lists
and dictionaries. A concrete field may itself contain a collection.

Pass `template.factors()` to both `matrix()` and `experiment()`. In the variant
factory, call `Job.resolve(template, levels)` before passing the result to
`stage()`. Pyrefly rejects `Job[Draft]` at a function expecting `Job`. The
general `stage()` interface checks the decorated stage's exact config class
at runtime.

`plan()` and `expand()` assign new run IDs. `expand()` also accepts a `run_ids`
mapping when callers already have IDs for the selected pairs; see
[batch execution](../how-to/variants-and-replicates.md).

`plan()` and `expand()` select PyTorch and reproducible execution by default.
Choose a framework with `framework="numpy"`, `framework="jax"` or
`framework="torch"`. For example, `plan(stage=prepare, framework="numpy")`
selects CPU execution for a NumPy stage without importing PyTorch.

Use `reproducibility="relaxed"` to permit nondeterministic algorithms in
PyTorch or JAX. The NumPy preset supports only `"reproducible"`.
PyTorch presets also accept `parallelism=ParallelismSpec(...)`.

For custom controls, pass a complete [runtime specification](../../src/viper/runtime.py)
as `runtime=`. VIPER infers the framework from the specification. If you name
a framework too, it must match. Omit `reproducibility` and `parallelism` when
supplying `runtime`. See the [framework settings](configuration.md#reproducibility).

The returned draft stores the selected mode in `execution_policy` and concrete
settings in `reproducibility`. Expansion resolves defaults once for the batch.
Saved `RunPlan` records require both fields. The verifier checks that the
selected policy agrees with the saved settings and the worker observations.

For JAX execution, install `viper-provenance[jax]` and pass `framework="jax"`.
To request a named key, use
`runtime=JaxReproducibilitySpec(jax_keys={"training": "threefry2x32"})`.
The defaults use highest matmul precision and deterministic GPU compiler options.
For CUDA, install the matching JAX CUDA dependencies and select one device in
the environment. Named keys remain available in `ReproducibilitySpec.jax_keys`
for ordinary mixed-framework workloads. Benchmarks with declared JAX keys
require `JaxReproducibilitySpec`. Stage workers supply the initialized keys
through `StageContext.jax_keys` and record each key name, implementation, seed,
and initial-state digest.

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

For a complete factorial experiment, `matrix(factors, factory)` calls the
factory once per combination in factor and level declaration order. The
factory receives a read-only mapping of factor names to levels. Read each
choice by name, e.g. `levels["training_rows"]`, and pass `levels=levels` to
`variant()`. Return a uniquely named variant for every combination.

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
| `Context` | Values and paths supplied to a running function. | `StageContext` |
| `Receipt` | A stored record of an operation. | `StageInvocationReceipt` |
| `Result` | The outcome of an operation. Execution wrappers also expose local paths. | `RunResult`, `RunExecutionResult` |

`plan()` and `expand()` deep-copy their declarations. A draft retains its
own values when you edit the original. Model fields, including the run ID,
remain read-only. You can edit nested mappings and lists before execution.
Compilation validates and saves the protocol graph. VIPER rejects changes
to the saved bytes. In
`viper.stages`, `StageApplicationUnion` selects the concrete stage application and
`StageResultUnion` selects `DownloadResult` or `ComputationResult`.
A stage result references its exact frozen specification through `application`
(a `ResolvedFileRef`) and records the artifacts and execution evidence.
The application reference replaces the embedded specification.
`validate_resolved_stage` validates the result record at the schema boundary.
Full run verification checks
the reference against the frozen plan and verifies the result's relationships
to the declared stage. Both `StageArtifactRef` and `StoredInputRef` resolve to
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

When calling `verify_download_source_closure()` directly, pass the consuming
stage ID as the first argument. Use `run_id=run.run_id` and `attempt_id` to
identify the attempt. Supply `declared_inputs=stage.inputs` from the plan and
`resolved_inputs` from that attempt. The verifier checks that the input names
match before tracing each binding to its source.

The [download-and-training program](../../examples/download_training.py) enables
this policy. [Declared file access](../how-to/stages.md#enforce-declared-file-access)
is a separate stage setting that observes supported Python open calls.
Input-root verification establishes provenance origin.

## Metrics and benchmarks

Apply `@metric` to a function or a `StatefulMetric` subclass. VIPER infers
the lifecycle. The function name supplies the default saved ID. Set
`@metric(metric_id="stable_id")` when a rename should preserve that ID.

`measure()` supplies configuration and optional recomputation dependencies.
Pass the resulting draft to `stage(computations=...)`. Inside the stage, select
the metric with its decorated function or class.

- `context.evaluate(loss, *args, epoch=epoch, step=step)` computes
  and saves the result. The default `require_certified=False` allows native
  results. Set `require_certified=True` to reject uncertifiable calls.
- `context.metrics[loss].log(value, epoch=epoch, step=step)` saves a finite
  floating-point scalar as a native observation without invoking the metric.
  It carries no certificate for the calculation. You can pass a Python float
  or a floating-point scalar from NumPy, PyTorch or JAX.
- For an accumulator, call `context.metrics[Average].update(value)` for each
  input, then `context.evaluate(Average)` to save its current value
  and retain the accumulated state.

Both stage and standalone `evaluate()` calls and stage `log()` return a
`Result`. Use `result.value` for
a scalar or `result["name"]` for a named field. Keep `result.ref` to reopen
the same occurrence later with `metrics.load(ref)`.
`result.bits` returns the scalar’s original binary64 encoding, preserving
the sign of zero. Both scalar properties reject multiple fields. Use
`result.exact("name")` for a certified field’s exact rational value.

For a stage recording, `result.metric_id` identifies the declaration, even
when its output has another name. `result.epoch` and `result.step` preserve
the supplied training coordinates. Unspecified coordinates and identifiers
unavailable outside a stage return `None`.

The catalog keeps the original zero-based position within
each stage metric stream, including when the epoch and step repeat.

A metric that needs settings accepts `config` as a keyword-only argument.
Recomputed metrics accept the named files selected by their dependencies.
See [metrics and benchmarks](../how-to/metrics-and-benchmarks.md) for examples.

`min()` and `max()` select an objective direction. `benchmark()`, `at_least()`
and `at_most()` declare independent benchmark confirmation and criteria.

Version 2 of [MetricSpec](../../src/viper/metrics.py) records the signature.
VIPER rejects earlier records that omit it.

### Verify a measurement and its document

Use `@metric(specification=...)` to bind a calculation to a Lean definition.
Standalone calls support exploration. Publication requires the exact occurrence
in a successful stage. Declare each direct measurement you intend to use and
evaluate it at least once. An evaluation stage requires exactly one per declaration.
A bare `@metric` can track training history without a publication claim.
Start from a trusted project and a local Lean 4.37 toolchain. The preview
wheel includes the checker and its compiled definitions. For a source checkout,
run `lake build verifyPortableOutput` in VIPER's `lean` directory.
The project supplies a typed [Lean reference](../../src/viper/specifications.py)
whose fingerprint covers the declaration, source dependencies and build settings.

For a project supplying `PopulationRate.rate` as a rational specification, the
following example checks the mathematical definition before using any data.

```python
from fractions import Fraction
from pathlib import Path

from bami.proofs import PopulationRate
from viper import metrics, publication


@metrics.metric(specification=PopulationRate.rate)
def population_rate(kept: Fraction, total: Fraction) -> Fraction:
    return kept / total


plan = metrics.compile(population_rate)
sample = metrics.evaluate(plan, 2, 3)
assert sample.exact("value") == Fraction(2, 3)
```

Save the declared function in a Python source file. Select the expected metric and
the original result reference independently of the submitted document. The
[publication API](../../src/viper/publication.py) replays stored inputs, checks
exact fractions and produces the table, figure and method citation from the same
occurrence. Verification reconstructs the entire HTML byte sequence. Generic
diagnostic views and arbitrary HTML are outside this guarantee.

The [Lean compiler](../../lean/Portable/Certification/Specification.lean)
checks two families of expressions.

- A scalar rational function accepts integers or fractions. Use a single
  return expression with named inputs, integer literals, unary minus, addition,
  subtraction, multiplication and division. VIPER converts arguments to
  `Fraction` before calling the function. At least one operand of each division
  must evaluate as a fraction. For example, `x / 2` is supported and `x * (1 / 2)`
  is rejected because the inner division produces a float.
  The [scalar frontend](../../lean/Portable/Certification/PythonScalar.lean)
  proves that lowering the projected Python expression preserves its exact value
  and definedness for every input. The generated proof composes this result with
  the project specification. Python parsing, authentication of the live function
  and projection of its return expression into tagged syntax remain trusted.
  VIPER compares the live result with Lean on every defined evaluation.
- Two Boolean means consume aligned one-dimensional NumPy Boolean arrays.
  Use pointwise inversion, AND, OR or XOR followed by named means and an
  explicit empty-input guard. Lean checks all four row states against the
  reviewed project adapter. Execution also checks the actual NumPy result
  against exact counts.

For several declarations, call `metrics.compile_many(cell_retention, population_rate)`.
VIPER batches project modules through its parallel Lean kernel executor and
returns the plans in argument order. Stage authoring groups them automatically.
An unsupported expression or failed proof stops compilation.
An undefined result yields `None` from `plan.evaluate(...)`.
`metrics.evaluate(...)` requires a defined value and raises for that case.
Project Lean modules may use the standard library.

Declare `computations=(metrics.measure(population_rate),)` on the stage. Inside its
implementation, evaluate the declared function once and use the returned value.

```python
result = context.evaluate(
    population_rate, kept, total, epoch=epoch, step=step, require_certified=True
)
rate = result.exact("value")
```

The stage binds the compiled plan and specification before evaluation. Calling
`.log()` on this declaration raises `MetricError`. A later reader can load the
same occurrence with `metrics.load(result.ref)` and use it for publication.

After the run succeeds, select its result from the public lineage graph.
Use the exact citation to distinguish repeated measurements of the same value.

```python
from viper import api

graph = api.lineage(run=run_id)
node, = (n for n in graph.nodes
         if n.kind == "metric_result" and n.metric_id == "population_rate")
ref = node.citation
result = metrics.load(ref)
report = publication.document(computation=population_rate, result=result)
Path("rate.html").write_bytes(report)
publication.verify(Path("rate.html").read_bytes(), computation=population_rate, result=result)
```

This example assumes one occurrence. For a second host, transfer the document,
the evidence store and the verified run or exported bundle under
`.viper/bundles/<run_id>`. Use the same project sources and an
independently trusted result reference. The reader compiles the metric locally,
replays the saved inputs, and compares every byte of the document. If the local
checker differs, a successful `publication.verify` writes a separate receipt
on the result, so the reader needs a writable store. The original checker,
verification and HTML stay intact.

For a paper with your own layout, verify the data independently of any renderer.

```python
verified = publication.verify_result(computation=population_rate, result=metrics.load(ref))
ratio = verified.exact("value")
```

The returned result supplies the exact values for LaTeX, plotting libraries or
any other renderer. This verdict covers the result. A custom renderer is
responsible for the displayed values, transformations, axes and labels.

### Cite a verified result in LaTeX

Place a trusted Python script at `paper/bindings.py`. Import `Paper` from
`viper.publication` and the computation from your project. Declare
`paper = Paper("paper/latex/main.tex")` and call
`paper.bind("RestartCoverage", computation=population_rate, result=ref, format=".1%")`.
Pin `ref` to the original stage result digest in this script. A whole result or
its reference also works. Use `field="retention"` for a named field. The
default field is `value`. Omitting the format preserves an exact integer or
fraction. Decimal and percent formats round the exact value to nearest,
breaking ties toward the even digit.

Include `\input{metrics.tex}` in the preamble and write `\RestartCoverage{}`
in the text. Keep the TeX sources and figures together in a dedicated
directory. Run `viper paper build` locally with `latexmk` and pdfLaTeX installed.
VIPER replays the cited computations, creates the macros and checks that TeX
read the generated file. A successful build publishes `metrics.tex`,
`main.pdf` and `main.viper.json` beside the source. Reserve these paths for VIPER.

For a bibliography entry, use `\viperitem{KEY}` inside `thebibliography`
and `\cite{KEY}` in the text. Prefer a paper-specific semantic key. Bind
one exported numerical result by its exact run, metric and field:

```python
paper.cite(
    "p7.hold.pearson_delta",
    run_id=run_id,
    metric_id="pearson_delta",
    field="mean_hold",
)
```

This writes `citations.toml` beside the results ledger; it contains only
the authored key, full immutable digest and selector. Use `field=None`
to bind the method definition instead. Repeat the identical binding safely;
a conflicting name or ambiguous match is rejected. A paper author must
explicitly edit a binding to select different evidence. Generated hash keys
remain available for unlabelled results. Include `\input{citations.tex}` in the
preamble. The compiler derives citations from the results ledger at
`paper/evidence/results.json` (or `Paper(source, results=path)`), verifies
each requested reference, and renders compact `\bibitem` entries. `Paper.build()`
and `Paper.verify()` cover the generated file and selected citation records in
the PDF receipt. `Paper.compile_citations()` can regenerate `citations.tex`
independently when editing a manuscript; it does not publish a verified PDF.
In the text, `\vpcite{KEY}{.4f}` renders the authenticated numerical value
rounded to four decimal places and its ordinary citation. Use `exact` for
the round-trip recorded value or `.2p` for a percentage. The format and
rendered value are bound to the receipt; a method citation or missing
`\viperitem` is rejected. The citation check authenticates the recorded
value and producer, not a new numerical replay.

New builds require Poppler's `pdfinfo` and embed the VIPER version and a
SHA-256 digest of the ordered result bindings in the PDF information dictionary.
Use `paper.build(logo=True)` or `viper paper build --logo` to add a 16 mm high
vector coil (`#DC2912`) to the last page. Reserve 12 mm margins and space for the logo at
the bottom right. The logo is decorative and off by default. The receipt
covers the complete PDF in either mode.

Run `viper paper verify` to replay the claims and compare the current local
sources, generated commands and PDF with the receipt. Both commands execute
the trusted bindings script. Verification checks the embedded digest against
the replayed bindings for version 2 receipts. Version 1 receipts retain their
original checks. Keep the receipt in independently trusted
version history. The recorder establishes that TeX opened the file. Authors
remain responsible for macro placement, captions and interpretation.

### Run a registered computation

Import `Computation` and `Result` from `viper.computations` for type annotations.
Use the registered callable directly to explore data in memory.

```python
from fractions import Fraction
from viper import methods, metrics

points = [[0], [1], [4], [5]]
initial_centers = [[0], [5]]
fit = methods.kmeans(points, initial_centers, max_iterations=3)
score = metrics.silhouette_score(points, fit.assignments)
assert score.value == Fraction(47, 63)
```

Inspect `methods.kmeans.specification`, `.version`, `.source` and `.sha256` to
identify the [Lean implementation](../../lean/Methods/KMeans.lean). The first
center wins a tie. Empty clusters keep their centers. The reported labels and
inertia refer to the final centers, including at the iteration limit.

For a citable result declare `computations=(methods.kmeans, metrics.silhouette_score)`
on the stage. Inside the stage use the same ordered points for both calls.

```python
fit = context.evaluate(methods.kmeans, points, initial_centers, max_iterations=3)
score = context.evaluate(metrics.silhouette_score, points, fit.assignments)
assert fit.assignments.ref == fit.ref.select("assignments")
```

A stage issues a distinct result reference for each call. The selected
assignments retain the producer and field name. The lineage graph records a
`consumes` edge from that result to the score with `field="assignments"` and
`argument="labels"`. Passing a plain tuple supplies new literal data and loses
the selection. Scalar projections such as `fit.inertia` yield ordinary numbers.
After success, `publication.verify_result(computation=metrics.silhouette_score,
result=score)` checks the score and replays the cited clustering.

[Euclidean silhouette](../../lean/Methods/Metrics.lean) requires at least two
occupied clusters and fewer occupied clusters than rows. Singleton scores are
zero. For an irrational distance, VIPER refines rational bounds and accepts a
binary64 value when both endpoints round to it. Read `score.bounds` for an
interval result. Only exact results support `score.exact("value")`. An unresolved
rounding decision raises an error.

```python
@metrics.metric(specification=metrics.mean_squared_error)
def prediction_error(predictions, targets):
    return ((predictions - targets) ** 2).mean()
```

The compiler checks this specific expression against the registered vector MSE
form and evaluates it in Lean on aligned, nonempty vectors. Native array library
rounding and arbitrary Python operators remain outside that guarantee.

### Compare programs from one saved file

In the [cosine example](../explanation/architecture.md), a model saves a
table of gene programs. One row describes one program. Each column holds
that program's weight for one gene. The row's **key** is the program ID
you use to look it up. Program 13 sits at row 0 and program 9 at row 5.

A function such as `cosine_similarity(left: GeneProgram, right: GeneProgram) -> float`
receives two objects, each containing the gene names and weights for one
program. `left` and `right` are the **roles**, the parameter names in call
order. Use a synchronous, stateless function with required positional
arguments of the same concrete class. Define that class beside the
function or import it directly by name. VIPER records the class source,
parameter order, which parameters are positional-only and the 64-bit
floating-point result type.

The [signature checker](../../lean/MetricSignature.lean) checks program IDs.
Two programs can have identical weights and still satisfy `distinct_keys`.

| Argument to `metric()` | Rule for `(left, right)` | Example |
| --- | --- | --- |
| `joint="allow_aliases"` (default for these inputs) | An ID can appear twice. | `(13, 13)` passes. |
| `joint="distinct_keys"` | All IDs must differ. | `(13, 9)` passes and `(13, 13)` fails. |
| `joint="increasing_keys"` | Each ID must exceed the previous one. | `(9, 13)` passes and `(13, 9)` fails even though row 0 precedes row 5. |

### Verified diagnostic calls

When writing a data adapter, use [`viper.diagnostics`](../../src/viper/diagnostics.py) for metrics
that take entities from a saved file. The diagnostic planner binds the chosen
row keys to the declared roles and checks the joint rule before execution.

Import `diagnostics` from `viper` and `Invocation` from `viper.diagnostics`.
Keep a read-only local copy of the model output. The [cosine test](../../tests/test_portable_cosine.py) and
its [setup](../../tests/test_bound_measurement.py) show the complete call.

1. **Identify the input file.** Check the saved list of outputs (the
   inventory) against the producing run, attempt and stage. Pass those
   identifiers, run directory, output name, output
   declaration and the approved file as `artifact=path` or `artifact=data`
   to `diagnostics.source`. VIPER checks the file again before execution.
2. **Specify the calculation.** Pass the source, `measure(...)`
   draft and calls to `diagnostics.plan`. Supply the approved inventory as a
   path or bytes and the checker as an executable path. VIPER binds their
   contents when it creates the plan. Keep any independently approved
   digests in the study adapter and verify them before execution.
   The call `Invocation(field="pair_9", request=(("left", 13), ("right", 9)))`
   gives program 13 to `left` and program 9 to `right`. `pair_9` names
   the result. Each call needs a unique name, even for a repeated pair.
3. **Run both workers.** Create `origin = diagnostics.new_origin(stage)`
   to name the destination for this run. Call
   `ref = diagnostics.execute(plan, origin=origin, **paths)` using the
   paths below. VIPER reserves the destination before the workers start.
   Each worker reads the file, checks the arguments and runs the metric.
   Store the returned `ArtifactRef` with the run. Preserve the store's
   `.viper/store/registry.sqlite3` together with the observation files.
   Use a fresh origin for a retry.
4. **Read the result.** Run `record = diagnostics.reload(plan, ref, **paths)`
   using the VIPER version and checker recorded in the plan. Reload checks
   the saved records and scores. Only execution calls the metric.
   `record.select("pair_9")` returns its published field reference.
   Its `citation` selects the original ordinal and the named field. Read the
   verification receipt with `diagnostics.receipt(ref, store=paths["store"])`.
5. **Plot the measurements.** Pass the full `record` to
   [`diagnostic_svg`](../../src/viper/visualization.py) to display every
   measurement, including undefined results.

VIPER finds the workspace containing the metric and loader code from the active
workflow or the nearest `viper.toml` above the working directory. To work from
outside that workspace, pass `root=workspace` as a keyword to `source`, `plan`,
`execute` or `reload`. Keep the artifact, binary and destination explicit.

Batch operations use the same workspace by default. Use `issue_batch(...)`,
`publish_batch(execution, ...)` and `read_batch()` together. To publish into a
separate report workspace, pass the same `root=destination` to all three calls.

Both `execute` and `reload` take the following three paths. In the examples,
`paths` is a dictionary mapping each argument name to a `pathlib.Path`.

| Argument | What it points to |
| --- | --- |
| `artifact` | The saved input file with the programs |
| `binary` | The compiled Lean checker named in the plan |
| `store` | The directory in which VIPER saves and reads diagnostic records |

To write the chart from the reloaded record, run the following code.

```python
from pathlib import Path
from viper.visualization import diagnostic_svg

Path("diagnostic.svg").write_text(diagnostic_svg(record), encoding="utf-8")
```

### Run the same plan several times

For eight repetitions, call `diagnostics.new_origin(stage)` eight times
and collect the results in a tuple named `owners`. Use
`references = diagnostics.execute_many(plan, origins=owners, **paths)`.
Each worker prepares the arguments once and runs every call eight times.
The second worker moves the first repetition to the end to
[expose a dependence on earlier calls](../explanation/lean-provenance.md#why-the-second-worker-changes-the-order).
VIPER returns the references in the order of `owners`.

VIPER verifies the entire group before saving the first result. A disk
error during writing can leave some verified files on disk. Retry the
group with new origins. Size the group so each worker can return its
results in memory within 300 seconds. Both workers exit after the group
by default.

Use `diagnostics.reload_many(plan, references, **paths)` to check all
files together. Each reference also works with `diagnostics.reload`.

### Keep workers for successive requests

Use `diagnostics.session()` to reuse the checker's file hash. A change to
the device, inode or file timestamps triggers a fresh hash.

If repetitions arrive one at a time, `reuse_workers=True` also keeps both
workers alive. Each prepares the inputs on first use and calls the metric
again for every repetition. In this example `plan` and `paths` are the
same as in [the single-run instructions](#verified-diagnostic-calls).
`owner` is the new origin for each repetition.

```python
import viper.diagnostics as diagnostics

with diagnostics.session(reuse_workers=True):
    for stage in ("first", "second"):
        owner = diagnostics.new_origin(stage)
        ref = diagnostics.execute(plan, origin=owner, **paths)
        result = diagnostics.reload(plan, ref, **paths)
        print(result.measurement.observations[0].outcome)
```

Keep the caller, plan, input paths and store fixed throughout the session.
Start a new session when one changes or a worker fails. VIPER rechecks the
runtime, code, source file and arguments on each request. With `bitwise`,
every repetition must match the first one at each call number. Keep the
returned reference with its record of the first execution ID and a hash
of the ordered answers. The other policies use their own comparison rules.

A session can reuse the last successful comparison when the plan, checker,
arguments, zero-vector flags and answer bits match. VIPER still checks which
worker produced each record and where it belongs. With worker reuse enabled,
the parent keeps the most recent group and its encoded bytes in memory.
Allow room for two groups at once. [Session checks](../explanation/lean-provenance.md#when-a-session-can-reuse-a-result)
explain when VIPER can reuse an earlier message. Closing the session
releases those records and stops the workers.

The measurement and verification workers each retain an ordered sequence of
observations. Select a field on a reloaded record to obtain its ArtifactRef.
The reference retains the history digest, the original position and the field name.

### What the metric receives

The [file declaration](../../src/viper/outputs.py) names the three arrays
that the [reader](../../src/viper/_entity_resolution.py) expects in the
control-fit file. The names in this table come from the test.

| Setting | Array contents | Example |
| --- | --- | --- |
| `shared_field="genes"` | Gene names in the order used by every row | The first name identifies the gene for the first weight. |
| `key_field="keys"` | One unique, nonnegative 32-bit signed integer ID per row | `keys[5]` is 9. |
| `row_field="rows"` | One row of 32-bit floating-point weights per program | `rows[5]` contains `(3, 4, 0)`. |

The function receives a frozen, slotted object for each argument.
`gene_ids` is a tuple of names. Each access to `weights` returns a new
NumPy view over immutable bytes. Use the default metric configuration.
A missing file, invalid row or failed execution prevents VIPER from
saving a result.

Choose a comparison policy when you make the plan. With `domain="zero_norm"`,
the metric must raise `diagnostics.ZeroNorm` when a checked input has
length zero. Both workers must report that reason.

| Policy | What VIPER requires after checking the arguments |
|---|---|
| `bitwise` (default) | The two finite 64-bit answers match bit for bit, including the sign of zero. |
| `checked_cosine` | Lean checks both scores against the cosine of the original vectors or confirms that a vector has length zero. |
| `absolute` | The absolute value of the exact difference between the two answers is at most 10⁻¹². |
| `attribution` | VIPER checks that both outcomes belong to the requested call and permits different values. |

### Portable cosine

Choose `policy="checked_cosine"` and `domain="zero_norm"` for a two-argument
control-fit metric. Both workers must report the nearest 64-bit floating-point value to
the exact cosine. At a tie, choose the value whose last bit is zero. Report
exact zero as +0.0. For an input of length zero, raise `diagnostics.ZeroNorm`.

Even if both workers use the same numerical library, they can agree on the
wrong answer. The [cosine test](../../tests/test_portable_cosine.py) makes
both workers return the number immediately below 1 for two vectors that
point in the same direction. VIPER rejects the group before publication.
An independent reload repeats the check against the original file. The
portability guarantee covers the answer. File bytes, run IDs and charts
may differ between machines.

### Diagnostic proof boundaries

* Each worker runs a private [Lean checker](../../lean/Probe.lean). Before
  calling the metric, it checks the whole table once and every distinct
  argument assignment. It closes the checker and passes the objects it
  checked to the function. A message body larger than 8 MiB fails.
* [Delivery](../../lean/Delivery.lean), [Bridge](../../lean/Bridge.lean)
  and [CertifiedEntry](../../lean/CertifiedEntry.lean) describe which
  arguments may reach the function. The host must preserve the data when
  encoding it, keep worker memory separate and pass the checked objects.
* [Diagnostic](../../lean/Diagnostic.lean) distinguishes repeating the
  same calculation (`repeat_eq`) from replacing it with another algorithm
  (`replacement_iff`). The replacement needs its own justification that
  it preserves the result. Recording the environment only identifies where
  the program ran.
* `first_iff` explains when an earlier score comparison applies again.
  VIPER still checks the execution IDs and rows for every call. Different
  inputs or result bits need a fresh comparison. Lean compares finite
  64-bit floating-point values by counting steps of size 2⁻¹⁰⁷⁴.

Keep the approved plan, checker hash and original file reference separate
from the returned record.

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

### Reopen a run or select a saved output

Use `from viper import artifact`. The selector returns one `Artifact` for
reading or reuse in a later stage. For instance, `model = artifact(run_id)`
lets you read the model with `model.open()` and pass it to a prediction
stage with `inputs={"model": model}`. VIPER selects the output without loading
its contents.

`artifact()` accepts the same run keys as `runs.resolve()`, plus a selected
catalog row or an `ArtifactPointer`. The type alias `viper.references.RunKey`
covers the run keys.

| Run key | How VIPER finds the result |
| --- | --- |
| `result.path` or its string form | Opens the run's canonical `resolved.yaml`. |
| `result.run_id` | Looks up the full ID in the workspace catalog. |
| `result.reference` | Uses the immutable reference returned with the run. |
| A supported cloud URI | Resolves the saved publication through the configured provider. |

An ID must select exactly one publication. Use the manifest path when the ID
has several matches or lacks an index entry. Supply `root=workspace` for an
ID in another workspace. A `Path` always denotes a file, even if its name
looks like an ID.

| Call | Selection |
| --- | --- |
| `result.output` or `artifact(result.run_id)` | The run's declared estimator. |
| `result.outputs["resume_state"]` or `artifact(result.path, "resume_state")` | The unique output with that name. |
| `artifact(result.run_id, "model", stage="train")` | The model from the training stage. |
| `artifact(selected_catalog_row)` | The exact output identified by a catalog row. |
| `artifact(model.pointer)` | The exact output identified by a saved pointer. |

If a name occurs in several stages, specify `stage=` to disambiguate it.
The output's `.name`, `.stage_id`, `.run_id` and `.data_role` come from the saved
producer. Renaming an input in the consuming stage preserves these values.
For a single file, use `model.open()` as a context manager or read its
contents with `model.read_bytes()` or `model.read_text()`. For a bundle, open
an exact member with `bundle.members["weights.bin"].open()`. VIPER restores
missing payloads when the reader opens them.

For a named, Git-versioned selection, serialize the verified pointer in a
project configuration file. Reload the native type when selecting the output:

```python
import json
from pathlib import Path

from viper import artifact
from viper.artifact_values import ArtifactPointer

path = Path("config/models.json")
model = artifact(run_id, "model", stage="train")
path.write_text(json.dumps({"primary": model.pointer.model_dump(mode="json")}, indent=2))

selection = json.loads(path.read_text())
model = artifact(ArtifactPointer.model_validate(selection["primary"]))
```

The equivalent CLI export is `viper export pointer RUN_ID train.model`. Both
call `artifact()` and emit the same native pointer. See the
[CLI pointer export](cli.md#export-an-artifact-pointer).

The pointer preserves the producer identity. VIPER verifies it again on
selection and retrieves the payload on demand. Use saved cloud run references
for cross-workspace retrieval.

To reuse a benchmarked estimator, supply confirmation for the same run.
VIPER accepts `verified` when the benchmark checks reproducibility alone and
`passed` when the benchmark also specifies performance criteria.
Missing or failed confirmation prevents reuse. VIPER discovers
the registered canonical result when available. You can also supply its exact
reference with `benchmark_result=`. Diagnostic outputs remain terminal.

The advanced `artifact_reference()` and `artifact_path()` helpers live in
`viper.artifacts`. The path helper requires an active storage workflow.

See the [complete training, publication, and inference programs](../how-to/cloud-storage.md#execute-with-cloud-publication)
for the source of every input and the storage lifetime.

See [Load local and HTTP inputs](../how-to/inputs.md).

## Catalog and knowledge

`viper.catalog.catalog()` opens the derived local catalog. Its `runs()`, `artifacts()`,
`measurements()`, and `benchmarks()` methods accept typed query models.
Successful execution automatically registers its verified result with
`Catalog.index_run(CatalogRunSource(...))`, preserving other indexed records.
`Catalog.rebuild()` rebuilds the index from the explicitly supplied sources.
`Catalog.scan()` verifies and indexes terminal references from local publication journals.
See [automatic registration and refresh](../how-to/catalog-knowledge-mcp.md#build-the-local-catalog).
Resolve the required citation of every output or measurement with
`catalog().resolve(row.citation)`. The selector preserves the position
in the sealed history before filtering or pagination. Reuse preserves the
producer. See [artifact identity and the Lean mapping](../explanation/lean-ontology.md).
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
`catalog()` provides `diagnostics()`, `assertions()` and `similar()` for indexed records.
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
| `viper.runs` | Run plans, attempts, terminal records, run lookup and publication registration |
| `viper.artifacts` | Saved-run artifact selection, storage observation, and managed retrieval |
| `viper.artifact_values` | Immutable file values, resolved artifacts, and pointers |
| `viper.roles` | Scientific data-use roles |
| `viper.references` | Hash-bound references to separately stored values |
| `viper.metrics` | Callable declarations, row selection, evaluation, result loading and audit |
| `viper.compiler` | Typed array operations and exact expression plans |
| `viper.diagnostics` | Diagnostic selection, batch publication and checked results |
| `viper.visualization` | Saved report views and their diagnostic references |
| `viper.benchmark` | Benchmark specifications, criteria, comparisons, and results |
| `viper.benchmarks` | [Publish verified results, aggregate scores and pin a selection](../how-to/benchmark-selections.md) |
| `viper.http` | Requests, policies, implementations, retrievals, and HTTP context |
| `viper.runtime` | Environments, startup controls, and observed runtime context |
| `viper.randomness` | Python, NumPy, PyTorch, and optional JAX randomness state |
| `viper.resume` | Optimizer, DataLoader, and combined resume-state records |
| `viper.execution` | Run, retry, batch, benchmark, restore and export operations |
| `viper.bundles` | Verification of exported runs and their supporting evidence |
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

### Custom readers for verification

The default reader in `viper.api.verify_run()` supplies verified local paths.
Custom fetchers can return bytes for metadata. When verification reaches a
stage artifact or a captured input, the fetcher must also implement
`path(reference: ResolvedFileRef) -> Path`. Verify the file's digest and size
against the reference before returning the path. Keep that file available for
the lifetime of any returned verification evidence.

## ViperCloud

Select the repository once in `viper.toml`. VIPER constructs `ViperCloud` internally
and keeps provider construction out of run, retry, restore, benchmark, export,
authoring, preflight, and retention calls. Repository configuration requires an explicit storage destination. Setting `[storage].destination` to a `viper://` workspace selects cloud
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
`verify_file()` checks one file directly in storage.
`storage.import_publication_copies()` restores files and registers
backing proofs for future access.

Native cloud runs durably queue original snapshots and return locally verified,
unchanged references. `publication_path` in freeze/run/retry/benchmark results locates
pending, complete or failed publication. `storage.workflow(root)` owns related actions;
native children borrow it. `storage.offload` controls automatic local retention and
defaults to false, independently of publication destinations. The shared resolver uses
resident originals or cache before restoring missing bytes from verified backing.

For a saved run, import `cloud` and `runs` from `viper`. Both operations
accept a [run key](#reopen-a-run-or-select-a-saved-output).

- `runs.register_for_publication(run)` verifies the saved run and registers
  its required snapshots with the current workflow. If none is active, VIPER
  opens one with the workspace settings. The returned `RunRegistration`
  identifies the operation in `operation_path` and the snapshots in `sources`.
  Publication can still be pending when this call returns.
- `cloud.publish(run, destination)` copies the completed run to the chosen
  destination and waits for verification. The returned `RunFile` identifies
  the cloud copy and preserves the original byte count and SHA-256.

The copy journal is saved under `.viper/promotion/<operation-digest>/`.
Older synchronous cloud publications may retain `resolved.ref.yaml` beside their
terminal record.
The destination discovery namespace contains verified copy records and original
dependency evidence. A receiving workspace configured for that destination
resolves missing original references automatically, including Git membership
proofs. Publication independently verifies the graph in a temporary workspace;
it preserves the source workspace and retention settings. To verify and import
complete copies explicitly, use `storage.import_publication_copies()`.

`artifact()` accepts the same [run keys](#reopen-a-run-or-select-a-saved-output) for cloud-backed runs. `catalog().pull()` verifies and indexes newly discovered runs
and benchmarks, preserving existing entries. The CLI equivalent is
`catalog pull`; MCP exposes `catalog_pull` in execute mode.
New native cloud-managed runs use direct queued publication.

For extensions that work with ontology records, `store = ArtifactStore()`
uses the same workspace discovery as the rest of VIPER. Use
`store.publish(record)` for a data object, definition or bound application.
`store.read_record(ref, expected, producer=producer)` checks the requested
type and optional producer. For a metric’s numerical evidence, use
`metrics.load(ref)`.

When a group must commit together, use `with store.transaction(write=True) as records:`
and perform every read and publication in the group through `records`.
An exception leaving the block rolls back the group. The default
`store.transaction()` opens a read-only snapshot.

For standalone files, `ArtifactStore().write(files)` publishes the mapping's
exact logical keys and returns immutable references. Use `read(reference)`,
`read("inputs/file.ref.json")`, or `read("datasets/file.bin")` to retrieve bytes.
`reference()` returns only the file reference for the same selectors.
Logical keys are exact workspace-scoped matches; multiple distinct original
references require explicit selection. `resolve()` returns a verified local path.


`cloud.publish()` also accepts `hosts=(host, ...)`
and `limits=TransferLimits(...)`. Supply the additional repositories in
publication order. The limits from `viper.storage` supply
`staging_bytes`, `cache_bytes`, and `connections`. This form accepts one source
run or a tuple of source runs and returns a tuple of additional `RunFile`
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
publication, direct copies, restoration and explicitly requested local eviction.
The [run export example](../../examples/export_run.py) demonstrates
the local `execution.export()` and `bundles.verify()` workflow. Bundled
stage metrics carry their own verification evidence. Use the [transfer
instructions](../how-to/retry-restore-compare.md) to verify a run with a
fresh checkout.

## Select observing tests

`viper.test_impact.select_tests()` follows application-supplied declaration
relationships and returns `TestSelection.tests` and `TestSelection.unresolved`.
The [test-selection guide](../how-to/test-selection.md) includes a complete
accepted and unresolved example and distinguishes the wheel API from the
checkout-owned CodeQL adapters.

## Typed operations

Direct Python calls accept keyword arguments and return the domain value.
For example, `api.search_runs().items` reads the current page and
`api.status(run_id=run_id).state` reads the latest attempt state.
Python emits warnings for payloads with protocol warnings.

`api.verify_run(run=...)`, `api.lineage(run=...)`, `api.export_run(run=..., output=...)`
and `api.restore_artifacts(run=...)` accept the same [run keys](#reopen-a-run-or-select-a-saved-output).
Use `api.compare_runs(left=first.run_id, right=second.path)` to mix keys.
Verification uses the caller’s local Git history by default. A manifest
selects evidence without granting trust to its source. Use `root=`, or
`left_root=` and `right_root=` for comparisons, to select other checkouts.
Supply `trusted_source_repositories=` to explicitly authorize repositories
for retrieval. An empty set grants no source trust.

The table describes protocol version 4. CLI, MCP and `dispatch()` receive
typed requests and return the full response. Lean defines the transport
operands and the mapping to Python run keys. Python fetchers stay local.
The terminal run path and attempt number determine `resolved_attempt`,
which Python computes on access.

| Operation | Request | Success | CLI |
| --- | --- | --- | --- |
| `validate_stage` | `validate_stage.request` | `ValidateStageSuccess` | `validate stage` |
| `validate_resolved_stage` | `validate_resolved_stage.request` | `ValidateResolvedStageSuccess` | `validate resolved-stage` |
| `validate_run_spec` | `validate_run_spec.request` | `ValidateRunSpecSuccess` | `validate run` |
| `preflight` | `preflight.request` | `PreflightSuccess` | `plan check` |
| `freeze_stage_plan` | `freeze_stage_plan.request` | `FreezeStagePlanSuccess` | `stage freeze` |
| `execute_stage` | `execute_stage.request` | `ExecuteStageSuccess` | `stage` |
| `run` | `run.request` | `RunSuccess` | `run` |
| `run_many` | `run_many.request` | `RunManySuccess` | `run many` |
| `retry` | `retry.request` | `RetrySuccess` | `retry` |
| `finalize_run` | `finalize_run.request` | `FinalizeRunSuccess` | `run finalize` |
| `execute_benchmark` | `execute_benchmark.request` | `ExecuteBenchmarkSuccess` | `benchmark execute` |
| `export_run` | `export_run.request` | `ExportRunSuccess` | `run export` |
| `build_paper` | `build_paper.request` | `BuildPaperSuccess` | `paper build` |
| `verify_paper` | `verify_paper.request` | `VerifyPaperSuccess` | `paper verify` |
| `env_doctor` | `env_doctor.request` | `EnvDoctorSuccess` | `env check` |
| `restore` | `restore.request` | `RestoreSuccess` | `catalog restore` |
| `save` | `save.request` | `SaveSuccess` | `save` |
| `workspace_status` | `workspace_status.request` | `WorkspaceStatusSuccess` | `workspace summary` |
| `artifact_policy` | `artifact_policy.request` | `ArtifactPolicySuccess` | `catalog retention` |
| `artifact_status` | `artifact_status.request` | `ArtifactStatusSuccess` | `catalog locate` |
| `export_pointer` | `export_pointer.request` | `ExportPointerSuccess` | `export pointer` |
| `plan_diff` | `plan_diff.request` | `PlanDiffSuccess` | `plan diff` |
| `lineage` | `lineage.request` | `LineageSuccess` | `run trace` |
| `status` | `status.request` | `StatusSuccess` | `run progress` |
| `publication_status` | `publication_status.request` | `PublicationStatusSuccess` | `publication progress` |
| `retry_publication` | `retry_publication.request` | `RetryPublicationSuccess` | `publication retry` |
| `compare_runs` | `compare_runs.request` | `CompareRunsSuccess` | `run compare` |
| `verify_run` | `verify_run.request` | `VerifyRunSuccess` | `verify run` |
| `verify_benchmark` | `verify_benchmark.request` | `VerifyBenchmarkSuccess` | `verify benchmark` |
| `verify_pointer` | `verify_pointer.request` | `VerifyPointerSuccess` | `verify pointer` |
| `get_schema` | `get_schema.request` | `SchemaSuccess` | `schema` |
| `get_capabilities` | `get_capabilities.request` | `CapabilitiesSuccess` | `capabilities` |
| `init_workspace` | `init_workspace.request` | `InitWorkspaceSuccess` | `init` |
| `catalog_rebuild` | `catalog_rebuild.request` | `CatalogRebuildSuccess` | `catalog rebuild` |
| `catalog_pull` | `catalog_pull.request` | `CatalogPullSuccess` | `catalog pull` |
| `catalog_scan` | `catalog_scan.request` | `CatalogScanSuccess` | `catalog scan` |
| `catalog_tags` | `catalog_tags.request` | `CatalogTagsSuccess` | `catalog tags` |
| `catalog_tag` | `catalog_tag.request` | `CatalogTagSuccess` | `catalog tag` |
| `search_runs` | `search_runs.request` | `SearchRunsSuccess` | `catalog runs` |
| `search_results` | `search_results.request` | `SearchResultsSuccess` | `catalog results` |
| `search_artifacts` | `search_artifacts.request` | `SearchArtifactsSuccess` | `catalog artifacts` |
| `search_measurements` | `search_measurements.request` | `SearchMeasurementsSuccess` | `catalog measurements` |
| `search_benchmarks` | `search_benchmarks.request` | `SearchBenchmarksSuccess` | `catalog benchmarks` |
| `knowledge_refresh` | `knowledge_refresh.request` | `KnowledgeRefreshSuccess` | `knowledge rebuild` |
| `publish_run_journal` | `publish_run_journal.request` | `PublishRunJournalSuccess` | `knowledge journal` |
| `search_knowledge` | `search_knowledge.request` | `KnowledgeSearchSuccess` | `knowledge search` |
| `publish_knowledge` | `publish_knowledge.request` | `PublishKnowledgeSuccess` | `knowledge publish` |

Python callers may invoke an operation directly or send untyped input through
`dispatch()`:

```python
from viper.api import dispatch, validate_stage
from pathlib import Path

result = validate_stage(path=Path("stage/spec.yaml"))
discovery = dispatch("get_capabilities", {})
```

`dispatch()` validates the input through `REQUEST_REGISTRY`, invokes the registered
handler, and returns one typed success or `ViperFailure`.

## Failures and discovery

Every protocol success contains `status="ok"`, its operation name, and warnings. Expected
operation failures use `ViperFailure` with an origin, stable code, public message,
redacted details, and warnings.

Expected failures share one classification across operations. Missing files use
`not_found`; input/output errors use `io_failed`; malformed documents
use `invalid_document`; verification and publication failures retain their own
codes. This replaces earlier endpoint-specific classifications that sometimes
reported file access errors as verification or publication failures. Public message text
can change. Callers should use `operation`, `code`, and structured details. Execution failures still retain durable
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
