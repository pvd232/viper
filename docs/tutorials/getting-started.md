# Build your first VIPER experiment

This tutorial runs one small training experiment on your CPU. You will create a verified
run, inspect its output, and learn which parts of the workflow belong to your code and
which parts VIPER records.

## Install the repository

VIPER requires Python 3.11 or newer.

```bash
git clone --branch v0.7.1 https://github.com/pvd232/viper.git
cd viper
python -m venv .venv
source .venv/bin/activate
python -m pip install --editable '.[test]'
```

## Run the example

```bash
python examples/cpu_quickstart.py
```

The command fits a linear model, `y = weight * x`, to
[`examples/data/tiny.csv`](../../examples/data/tiny.csv) and prints:

```text
status: succeeded
model: {"weight": 1.999...}
result: /path/to/viper/experiments/cpu_quickstart/runs/baseline/<run-id>/resolved.yaml
```

Each execution receives a new run ID and writes its own result directory.

## Read the complete program

These four blocks form [cpu_quickstart.py](../../examples/cpu_quickstart.py).
The stage fits a linear model and records mean squared error from predictions
and targets.

### 1. Define the metric and output loaders

Every metric function must accept a `MetricContext` first. VIPER supplies it
with the metric's settings and immutable file values; a metric that reads
saved predictions opens those values. Here the training function passes predictions
and targets through `.record()`, and MSE needs only those numbers. `_context`
marks the required context argument as unused. The output loaders read the
files the training function will write.

```python
"""Run one complete VIPER training plan on the local CPU."""

from __future__ import annotations

import json
from pathlib import Path

from viper import execution
from viper.artifact_values import FileObject
from viper.authoring import experiment, input, plan, replicate, stage, variant
from viper.config import MetricConfig, TrainConfig
from viper.metrics import MetricContext, measure, metric, min
from viper.outputs import output
from viper.randomness import capture_main_process_rng
from viper.references import GitFileRef
from viper.repository import read_source
from viper.restoration import ArtifactRestoreSelector
from viper.resume import (
    DataLoaderConfiguration,
    DataLoaderResumeState,
    ResumeState,
    load_resume_state,
    save_resume_state,
)
from viper.roles import DataRole
from viper.runtime import LocalEnvSpec, observe_python_env
from viper.stages import StageContext, train


def load_json(path: FileObject) -> dict[str, float | int]:
    """Load one model or checkpoint written by the training stage."""
    return json.loads(path.read_text(encoding="utf-8"))


def load_state(path: FileObject) -> ResumeState:
    """Load and validate the terminal training state."""
    with path.open() as stream:
        return load_resume_state(stream)


@metric(metric_id="mean_squared_error", mode="stateless")
def mean_squared_error(
    _context: MetricContext[MetricConfig],
    predictions: tuple[float, ...],
    targets: tuple[float, ...],
) -> float:
    """Compute mean squared error over matching predictions and targets."""
    if not targets:
        raise ValueError("mean_squared_error requires at least one target")
    return sum(
        (prediction - target) ** 2
        for prediction, target in zip(predictions, targets, strict=True)
    ) / len(targets)
```

### 2. Train the model and write its outputs

VIPER constructs a `StageContext[TrainConfig]` and passes it to `fit` when the
stage runs. The declaration in step 3 supplies the names used here:

- `context.inputs["dataset"]` is the immutable value of the declared CSV input.
- `context.outputs["model"]` and `context.outputs["resume_state"]` are the
  destinations for the two output files.
- `context.metrics["mean_squared_error"]` is the handle for the attached
  metric. Its `record()` method calls the metric with predictions and targets,
  saves the measurement, and returns a `Measurement` object. Its `.value`
  contains the computed mean squared error.
- `context.numpy_generators` contains the initialized generators whose state
  the checkpoint saves for resuming training.

`context.config` contains the validated training settings. See
[the stage context reference](../how-to/stages.md#use-the-stage-context) for
all attributes and their declaration sources.

```python
@train(config=TrainConfig)
def fit(context: StageContext[TrainConfig]) -> None:
    """Fit ``y = weight * x`` with gradient descent on the local CPU."""
    dataset = context.inputs["dataset"]
    assert isinstance(dataset, FileObject)
    rows = [
        tuple(float(value) for value in line.split(","))
        for line in dataset.read_text(encoding="utf-8").splitlines()[1:]
    ]
    targets = tuple(y for _, y in rows)
    weight = 0.0
    loss = 0.0
    epoch = 0
    for epoch in range(1, 21):
        predictions = tuple(weight * x for x, _ in rows)
        measurement = context.metrics["mean_squared_error"].record(
            predictions, targets, epoch=epoch, step=epoch
        )
        loss = measurement.value
        errors = tuple(
            prediction - target for prediction, target in zip(predictions, targets)
        )
        gradient = 2 * sum(error * x for error, (x, _) in zip(errors, rows)) / len(rows)
        weight -= 0.05 * gradient

    model = context.outputs["model"]
    model.parent.mkdir(parents=True, exist_ok=True)
    model.write_text(json.dumps({"weight": weight}) + "\n", encoding="utf-8")
    save_resume_state(
        context.outputs["resume_state"],
        ResumeState(
            optimizer_state={"weight": weight, "loss": loss},
            main_process_rng=capture_main_process_rng(
                context.numpy_generators,
                capture_legacy_global=True,
            ),
            dataloader=DataLoaderResumeState(
                configuration=DataLoaderConfiguration(workers=0),
                state_dict={"epoch": epoch},
            ),
        ),
    )
```

### 3. Declare the experiment

```python
mse = measure(mean_squared_error)
training = stage(
    fit,
    stage_id="train",
    file_access="declared",
    inputs=(input("dataset", path="examples/data/tiny.csv", data_role=DataRole.TRAIN),),
    outputs={
        'model': output(
            path="model.json",
            loader=load_json,
            data_role=DataRole.TRAIN,
        ),
        'resume_state': output(
            path="resume_state.pt",
            loader=load_state,
            data_role=DataRole.TRAIN,
        ),
    },
    metrics=(mse,),
    objective=min(mse),
)
study = experiment(
    experiment_id="cpu_quickstart",
    variants=(
        variant(
            "baseline",
            stages=(training,),
            estimator=training.outputs["model"],
        ),
    ),
    replicates=(replicate(seed=7),),
)
```

### 4. Identify the source and run the experiment

This experiment has one variant and one replicate, so `plan()` selects them
automatically. Experiments with several choices require their names.

`read_source()` returns the checked-out commit and the `origin` repository URL.
Omitting `reproducibility` selects reproducible execution.

```python
def main() -> None:
    """Run the training experiment with the default reproducible policy."""
    source = read_source()
    environment = LocalEnvSpec(
        lockfile=GitFileRef(
            repository=source.repository, commit=source.commit, path="pyproject.toml"
        ),
        python_env=observe_python_env(),
    )
    draft = plan(
        experiment=study,
        source=source,
        env=environment,
    )
    resolved_run = execution.run(draft)
    restored = execution.restore(
        Path.cwd(),
        resolved_run.reference,
        artifacts=(ArtifactRestoreSelector(stage_id="train", artifact_name="model"),),
        output=Path.cwd() / "restored" / f"{draft.run_id}.json",
    )
    model_path = restored.artifacts[0].files[0].path
    print(f"status: {resolved_run.status}")
    print(f"model: {model_path.read_text(encoding='utf-8').strip()}")
    print(f"result: {resolved_run.path}")


if __name__ == "__main__":
    main()
```

Run the [policy example](../../examples/execution_policies.py) to select a policy
for the same training computation:

```bash
python examples/execution_policies.py reproducible
python examples/execution_policies.py relaxed
python examples/execution_policies.py custom
```

Only custom mode constructs the complete numerical settings. Its example uses
two intra-operation CPU threads and permits nondeterministic algorithms.

## Inspect the result

Open the printed `resolved.yaml` to inspect the run status and follow the
references to its plan and outputs. The model's logical snapshot member is:

```text
experiments/cpu_quickstart/runs/baseline/<run-id>/artifacts/train/model/model.json
```

The quickstart writes a separate restored copy for inspection. For managed
read-only access, pass the printed YAML path to `viper.artifacts.artifact()`.
The frozen plan selects the estimator. VIPER finds its current verified bytes
and handles the reader lifetime. Reused outputs may share an earlier run's
physical file.

Continue with the [complete cloud training and inference workflow](../how-to/cloud-storage.md#execute-with-cloud-publication)
to publish the same experiment and retrieve its model in another process.

## Make it yours

Change one thing at a time, then commit the changed source or data before running the
example again. VIPER checks the files against the selected commit.

1. Add a row to [`examples/data/tiny.csv`](../../examples/data/tiny.csv).
2. Change the learning rate or epoch count inside `fit()`.
3. Add another `variant()` with a different training stage or config.
4. Add another `replicate()` with a different seed. This example uses fixed inputs
   and a fixed initial weight, so a seed change alone preserves its result. Use a generator from
   `context.numpy_generators` when adding random sampling to your stage.

Then continue with [metrics and benchmarks](../how-to/metrics-and-benchmarks.md) or
[variants and replicates](../how-to/variants-and-replicates.md).
