# Define metrics and benchmarks

A metric defines the quantity being measured, such as mean squared error or
classification accuracy. An objective selects a metric and the direction to
optimize. A measurement records its value in a particular stage and run.
Benchmarks independently evaluate artifacts from a completed run.

Choose the operation that matches where your value comes from.

| Use case | How the metric gets its inputs | Complete program |
| --- | --- | --- |
| Compute MSE during training | Pass predictions and targets to `evaluate()`. | [CPU quickstart](../../examples/cpu_quickstart.py) |
| Save a loss you already computed | Pass the native scalar to `log()`. | [JAX training](../../examples/jax_training.py) |
| Recompute RMSE after evaluation | VIPER binds the saved prediction file to `predictions`. | [Evaluation and benchmark](../../examples/evaluation.py) |

## Declare a metric

Use `@metric` on a Python function or a `StatefulMetric` subclass.
The original `@observation` spelling is an alias. Each declared direct
measurement must produce a result.

For a stateless function, VIPER tries to compile the calculation with its
inputs. A supported expression can receive an exact certificate. For an
unsupported call, VIPER records the native result and the reason. Use
`require_certified=True` to reject native execution.

Add `@metric(specification=...)` to bind a particular mathematical definition.
For a project [Lean definition](../reference/api.md#evaluate-a-project-lean-definition)
over integer scalars and vectors, a Python body requests a comparison on each
unsupported call. An ellipsis delegates the calculation directly to Lean. The
[publication workflow](../reference/api.md#verify-a-measurement-and-its-document)
requires a supported specification and a verified stage result.

VIPER infers the lifecycle from the declaration. The function name supplies
the default ID in saved results. An explicit `metric_id` keeps that ID stable
across a rename.

Attach the configured metric with `stage(computations=...)`. Inside the stage,
select the metric with the decorated function or class itself. For example,
`context.metrics[training_mse]` selects the function defined below.
The [stage context](stages.md#use-the-stage-context) keeps track of the run,
attempt and stage for each recorded value.

When a calculation needs settings, declare a keyword-only `config` parameter
with the corresponding `MetricConfig` subclass. For [recomputation](#recompute-a-stateless-metric),
name each file argument after its declared `MetricDependency`. VIPER resolves
the original producing references and supplies the verified file values.
The storage resolver can serve the same bytes locally or from cloud storage.

## Record a stateless metric

The training function passes predictions and targets to `evaluate()`.
The same metric function accepts those two arguments in an ordinary Python call.

```python
from viper.metrics import measure, min, max, metric


@metric
def training_mse(
    predictions: tuple[float, ...],
    targets: tuple[float, ...],
) -> float:
    if not targets:
        raise ValueError("training_mse requires at least one target")
    return sum(
        (prediction - target) ** 2
        for prediction, target in zip(predictions, targets, strict=True)
    ) / len(targets)


mse = measure(training_mse)
```

Set `computations=(mse,)` in the stage declaration, as in the
[complete training example](../../examples/cpu_quickstart.py). Inside that
stage's function, use the decorated function to choose the metric.

```python
result = context.evaluate(
    training_mse, predictions=(1.0, 3.0),
    targets=(2.0, 5.0),
    epoch=1,
    step=1,
)
print(result.value)  # 2.5
ref = result.ref
```

`evaluate()` computes and saves a `Result`. Here the squared errors
are 1 and 4, so their mean is 2.5. The function rejects empty inputs and
unequal sequence lengths. The `epoch` and `step` arguments label the saved
measurement. Read `result.value` immediately or reload the same measurement
later with `metrics.load(ref)`. For named outputs, use `result["name"]`.

If the training loop already computed the loss, use
`context.metrics[training_mse].log(loss, step=step)`. For a scalar
PyTorch tensor, use `context.metrics[training_mse].log(loss.detach(), step=step)`.
This saves the supplied value as a native observation without calling the
metric again. The returned `Result` also has `.value` and `.ref`.
Logging a value supplies no certificate for its calculation.

To require a certified calculation, pass `require_certified=True` to
`evaluate()` with supported inputs and a verifiable source. VIPER rejects
a call that cannot be certified. For independent checks from saved files,
configure [recomputation](#recompute-a-stateless-metric).

Use `min(mse)` or `max(score)` to select the direction of the stage objective.

Name the metric for its calculation. Mean squared error can serve as a training
loss or an evaluation score; the stage records where it was measured, and the
objective records how it is used. VIPER uses “metric” for scalar measures,
including scores that lack the mathematical properties of a distance metric.

## Recompute a stateless metric

The [evaluation stage](stages.md#evaluate-against-saved-test-data) includes
`training.outputs["model"]` in its inputs. Its `predict` function writes
`[prediction, target]` pairs to the stage's `predictions` output.

Attach the metric below to that stage. `MetricDependency` selects its
`predictions` output. VIPER supplies its immutable file value to the
`predictions` argument. For example, `[[2.0, 3.0], [6.0, 7.0]]` gives RMSE `1.0`.

```python
from viper.roles import DataRole

import json

from viper.artifact_values import Readable
from viper.metrics import (
    FloatComparator,
    MetricDependency,
    measure,
    observation,
)


@observation
def root_mean_squared_error(predictions: Readable) -> float:
    """Read predict's saved [prediction, target] pairs and return their RMSE."""
    pairs = json.loads(predictions.read_text(encoding="utf-8"))
    if not pairs:
        raise ValueError("root_mean_squared_error requires at least one prediction")
    squared_errors = [(prediction - target) ** 2 for prediction, target in pairs]
    return (sum(squared_errors) / len(pairs)) ** 0.5


rmse = measure(
    root_mean_squared_error,
    dependencies=(
        MetricDependency(
            source="artifact",
            name="predictions",
            data_role=DataRole.BENCHMARK,
        ),
    ),
    comparator=FloatComparator(mode="absolute", tolerance=1e-12),
)
```

Set `computations=(rmse,)` on the evaluation stage. VIPER computes RMSE after
`predict` returns and repeats it from the saved file during verification.

Supply `dependencies` and `comparator` together. The dependency name must match
its parameter and the data role must match the output. This comparator
allows an absolute difference of `1e-12`; `exact` requires equality, and
`relative` applies a positive relative tolerance.

This declaration matches the benchmark-role predictions in the linked evaluation
example. For ordinary held-out evaluation, use the `test` role consistently.
An independent one-stage evaluation may retain the `benchmark` role of frozen
inputs, predictions and metric dependencies without claiming confirmation.
For bit-exact score checks, use `FloatComparator(mode="exact")`. A tolerance is an
explicit acceptance threshold for approximate parity.

## Add benchmark criteria

[`benchmark()`](../../src/viper/benchmark.py) declares a benchmark;
`execution.benchmark()` runs it. Continue in the entry-point block of the complete
[evaluation example](../../examples/evaluation.py), which defines
`test_data`, `test_split`, `evaluation`, and the recomputed `rmse` metric.
That example uses `data_role=DataRole.BENCHMARK` for the test data, split, predictions,
and metric dependency.
Use `test` for held-out evaluation and `benchmark` for benchmark criteria.
Only a standalone evaluation can use benchmark-role data without a benchmark
declaration; its result is not a benchmark confirmation.

`at_most(rmse, 0.1)` requires root mean squared error to be at most 0.1:

```python
from viper.benchmark import at_most, benchmark

criteria = benchmark(
    benchmark_id="holdout_v1",
    eval_id="holdout",
    test=test_data,
    splits={"holdout": test_split},
    metrics=(rmse,),
    criteria=(at_most(rmse, 0.1),),
)
```

The experiment must contain one evaluation stage with the same test input and split
selections. All external data roots must already have immutable identities:
use stored artifact references. Live downloads, including hash-pinned downloads,
and local-file captures belong in a separate data preparation run. Same-run
intermediates and verified cloud artifact materialization remain supported. Benchmark numerical settings must seed NumPy's legacy global
state; PyTorch must enforce deterministic algorithms without warning-only
fallback or cuDNN benchmarking, with a cuBLAS workspace setting on CUDA.
NumPy and JAX must use single-thread numerical settings, and JAX must enforce
deterministic algorithms. Declared JAX keys require the JAX runtime in a
benchmark. Custom configurations qualify based on their controls,
not their preset label. Set `file_access="declared"` on every computation stage in the
benchmarked plan. The verifier requires matching file-access evidence for the
original producing invocations, including reused stages. This cooperative
Python-level check covers observed file opens; hermetic execution requires
separate operating-system isolation. Add an evaluation stage when extending the
CPU training-only quickstart.
Pass `benchmark=criteria` to `plan()` to include the declaration in the frozen plan.
`execution.run(draft)` saves the benchmark specification at
`benchmarks/holdout_v1/spec.yaml` along with the plan.
In the complete example, `root = resolve_root()` selects the workspace directory
and `resolved_run = execution.run(draft)` completes training and evaluation.
Execute the confirmation against that result:

```python
from viper import execution

confirmation = execution.benchmark(resolved_run.path)
print(confirmation.status)
print(confirmation.path)
```

VIPER finds the benchmark from the frozen plan and verifies the saved
specification. The result records the independently resolved inputs, metric
values, criteria, and final status. It lives beside the candidate's
`resolved.yaml` as `benchmark.result.yaml`.

Use the catalog to compare candidates from different experiments against
the same benchmark:

```python
from viper.catalog import BenchmarkQuery, catalog

page = catalog().benchmarks(
    BenchmarkQuery(benchmark_ids=("holdout_v1",))
)
for row in page.items:
    print(row.run, row.status, row.metrics)
```

The catalog registers verified benchmark results as confirmation completes.
Follow `page.next_cursor` to paginate. The
[workspace layout](../reference/protocol.md#workspace-and-cloud-paths)
shows where VIPER stores specifications and run evidence.

## Accumulate a stateful metric

Use a stateful metric when the metric itself must retain observations between updates.
Decorate a `StatefulMetric` subclass and implement `update()` and `compute()`.
The metric instance owns its state during the stage. File
dependencies and comparators apply only to stateless metrics.

```python
from viper.config import MetricConfig
from viper.metrics import StatefulMetric, measure, observation


@observation(metric_id="mean_absolute_error")
class MeanAbsoluteError(StatefulMetric[MetricConfig]):
    def __init__(self) -> None:
        self.total = 0.0
        self.count = 0

    def update(self, prediction: float, target: float) -> None:
        self.total += abs(prediction - target)
        self.count += 1

    def compute(self) -> float:
        if self.count == 0:
            raise ValueError("mean_absolute_error requires at least one observation")
        return self.total / self.count


mae = measure(MeanAbsoluteError)
```

Attach `mae` to the stage. Call
`context.metrics[MeanAbsoluteError].update(prediction, target)` for each pair,
then call `result = context.evaluate(MeanAbsoluteError, step=step)`.
Read the mean absolute error from `result.value`. Evaluation saves the current
value and leaves the accumulated state intact for the next update.

## Configure a distance metric

Set `config` on the metric draft. VIPER passes it to the keyword-only
argument when the stage records a value. Here `order=1` sums absolute
coordinate differences and `order=2` computes Euclidean distance.

```python
from typing import Literal

from viper.config import MetricConfig
from viper.metrics import measure, observation


class DistanceConfig(MetricConfig):
    """Choose the norm used to compare vectors."""

    order: Literal[1, 2] = 2


@observation
def vector_distance(
    left: tuple[float, ...],
    right: tuple[float, ...],
    *,
    config: DistanceConfig,
) -> float:
    """Compute L1 or L2 distance between nonempty, equally sized vectors."""
    if not left:
        raise ValueError("vector_distance requires nonempty vectors")
    order = config.order
    total = sum(abs(a - b) ** order for a, b in zip(left, right, strict=True))
    return total ** (1 / order)


distance = measure(vector_distance, config=DistanceConfig(order=2))
```

Attach `distance` with `stage(computations=(distance,))`. Inside that stage,
`context.evaluate(vector_distance, (0.0, 0.0), (3.0, 4.0)).value`
is `5.0`. Changing the configured order to `1` gives `7.0` for the same vectors.
