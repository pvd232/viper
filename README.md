# VIPER

VIPER is a Python library for reproducible ML experiments.

Declare an experiment in Python, then run it from a saved plan. VIPER checks the
completed run against that plan and keeps the evidence so you can inspect or
repeat the experiment later.

```text
Python experiment
      |
      v
immutable plan
      |
      v
execute on CPU or GPU
      |
      v
verified run evidence
      |
      +-- restore artifacts
      +-- compare and search runs
      +-- query through the CLI or MCP
```

## Install VIPER

Install `viper-provenance==0.7.6b5` from the
[preview release](https://github.com/pvd232/viper/releases/tag/preview-0.7.6b5).
Each wheel includes both Lean verifiers and the exact CPU kernels. The
installation needs Python 3.11 or newer. The packaged binaries run without
a compiler, a Lean installation or a VIPER checkout.

On Linux x86-64 with glibc 2.34 or newer, run

```bash
python -m pip install 'https://github.com/pvd232/viper/releases/download/preview-0.7.6b5/viper_provenance-0.7.6b5-py3-none-manylinux_2_34_x86_64.whl'
```

On Apple silicon with macOS 14 or newer, run

```bash
python -m pip install 'https://github.com/pvd232/viper/releases/download/preview-0.7.6b5/viper_provenance-0.7.6b5-py3-none-macosx_14_0_arm64.whl'
```

You can also pass the matching wheel URL to `uv add`. For the optional
aria2 transport on macOS, install `aria2` with Homebrew.

The base installation supports local artifact management, provenance inspection
and CPU computation with `plan(stage=fit, framework="numpy")`. Set
`framework="jax"` for JAX. Plans default to `framework="torch"` and
`reproducibility="reproducible"`. Torch and JAX also support
`reproducibility="relaxed"`. Pass `runtime=` for custom controls.
The default PyTorch execution
policy requires `viper-provenance[torch]`. PyTorch training checkpoints require
the `resume` extra; CPU NumPy and [JAX](docs/how-to/retry-restore-compare.md#jax-training)
use application-owned checkpoints. The `gcs`, `hf`, `journal`, `jax`, and
`mcp` extras install their respective integrations.

## Run the CPU quickstart

VIPER requires Python 3.11 or newer. Install [uv](https://docs.astral.sh/uv/getting-started/installation/),
then clone the current examples and install their locked dependencies:

```bash
git clone https://github.com/pvd232/viper.git
cd viper
uv sync --locked --extra test
source .venv/bin/activate
python examples/cpu_quickstart.py
```

The example prints the run status, learned weight, and result path:

```text
status: succeeded
model: {"weight": 1.999...}
result: /path/to/viper/experiments/cpu_quickstart/runs/baseline/<run-id>/resolved.yaml
```

## Follow the execution

The following blocks form the complete [CPU quickstart](examples/cpu_quickstart.py).
The module-level declarations connect the computation to its inputs, outputs, and
metric. The entry point creates and executes one plan. Save the blocks together
as `examples/cpu_quickstart.py`, commit the file, and run it.

### Define the metric and training stage

VIPER passes a `StageContext` to the training function. Use
`context.input_file("dataset")` to read the CSV and `context.outputs` to write
the model and checkpoint. See [the stage context guide](docs/how-to/stages.md#use-the-stage-context).

The metric takes predictions and targets directly. Use the function itself
as the key in `context.metrics[training_mse]`. After each weight update,
`evaluate()` computes and saves the loss. Read `result.value` immediately
and keep `result.ref` to reload it later with `metrics.load(ref)`. When
your training loop already computed the loss, use `log(loss, step=step)`.
The [metric guide](docs/how-to/metrics-and-benchmarks.md) covers both
workflows and recomputation from saved predictions.

```python
"""Run one complete VIPER training plan on the local CPU."""

from __future__ import annotations

import json

from viper import execution
from viper.artifact_values import Readable
from viper.authoring import experiment, input, plan, replicate, stage, variant
from viper.config import TrainConfig
from viper.metrics import measure, min, metric
from viper.outputs import output
from viper.randomness import capture_main_process_rng
from viper.resume import (
    DataLoaderConfiguration,
    DataLoaderResumeState,
    ResumeState,
    load_resume_state,
    save_resume_state,
)
from viper.roles import DataRole
from viper.stages import StageContext, train


def load_json(path: Readable) -> dict[str, float | int]:
    """Load one model or checkpoint written by the training stage."""
    return json.loads(path.read_text(encoding="utf-8"))


def load_state(path: Readable) -> ResumeState:
    """Load and validate the terminal training state."""
    with path.open() as stream:
        return load_resume_state(stream)


@metric
def training_mse(
    predictions: tuple[float, ...],
    targets: tuple[float, ...],
) -> float:
    """Compute mean squared error over matching predictions and targets."""
    if not targets:
        raise ValueError("training_mse requires at least one target")
    return sum(
        (prediction - target) ** 2
        for prediction, target in zip(predictions, targets, strict=True)
    ) / len(targets)


@train(config=TrainConfig)
def fit(context: StageContext[TrainConfig]) -> None:
    """Fit ``y = weight * x`` with gradient descent on the local CPU."""
    dataset = context.input_file("dataset")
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
        errors = tuple(
            prediction - target for prediction, target in zip(predictions, targets)
        )
        gradient = 2 * sum(error * x for error, (x, _) in zip(errors, rows)) / len(rows)
        weight -= 0.05 * gradient
        # Measure the weights saved in the checkpoint.
        updated = tuple(weight * x for x, _ in rows)
        result = context.evaluate(
            training_mse, updated, targets, epoch=epoch, step=epoch
        )
        loss = result.value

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

### Declare the experiment

```python
mse = measure(training_mse)
training = stage(
    fit,
    stage_id="train",
    file_access="declared",
    inputs=(input("dataset", path="examples/data/tiny.csv", data_role=DataRole.TRAIN),),
    outputs={
        "model": output(
            relative_path="model.json",
            loader=load_json,
            data_role=DataRole.TRAIN,
        ),
        "resume_state": output(
            relative_path="resume_state.pt",
            loader=load_state,
            data_role=DataRole.TRAIN,
        ),
    },
    computations=(mse,),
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

### Run the experiment

`plan(experiment=study)` captures the current workspace, Git commit, committed
`uv.lock`, and installed Python environment. The declarations above describe the
experiment; the entry point creates and executes one plan. The default execution
policy is reproducible.

```python
if __name__ == "__main__":
    draft = plan(experiment=study)
    resolved_run = execution.run(draft)
    print(f"status: {resolved_run.status}")
    print(f"model: {resolved_run.output.read_text().strip()}")
    print(f"result: {resolved_run.path}")
```

The run's declared estimator is `resolved_run.output`. Select its checkpoint
with `resolved_run.outputs["resume_state"]`. You can pass either artifact to
a later stage or open it directly.

To reopen an output later, use `from viper import artifact`. Pass a manifest
to `artifact(resolved_run.path)` or a unique ID to `artifact(resolved_run.run_id)`.
Use `artifact(run_id, "model", stage="train")` when several stages produced
an output called `model`.
The [catalog guide](docs/how-to/catalog-knowledge-mcp.md#inspect-artifact-storage)
covers lookup by ID and reuse in another experiment.

The [policy example](examples/execution_policies.py) runs the same
experiment with reproducible, relaxed and custom settings. Relaxed permits
nondeterministic algorithms. Verification checks each run against its own plan;
comparing artifacts from two runs is a separate operation.

## Monitor progress

The Python runner and CLI print stage transitions and timed progress on
interactive stderr. Downloads show measured bytes and speed, with an ETA
when the total is known. Use `VIPER_PROGRESS=1` for redirected logs or
`VIPER_PROGRESS=0` for quiet runs. See [progress and output modes](docs/reference/cli.md#follow-a-run)
for cloud publication, status checks and machine-readable output.

## What the run preserves

Each run saves its plan and the files produced by its stages. The records identify
which source commit and input data were used. They also record the runtime
settings requested by the plan and read from the workers.

VIPER checks saved files against their recorded hashes when verifying or
restoring a run. See [How VIPER works](docs/explanation/how-viper-works.md) for
how the plan, execution, and result fit together.

## Keep artifacts in the cloud

Choose a cloud destination in your workspace configuration. Native experiment
calls queue publication while later computation continues. Set
`storage.offload = true` to permit automatic removal of managed local payloads
after successful workflow completion and verified cloud publication. The default
`false` retains local files while still publishing to the configured destination.

After training, copy the printed `resolved.yaml` path. The
[cloud training and inference workflow](docs/how-to/cloud-storage.md#execute-with-cloud-publication)
shows complete programs for publishing a model and opening it later with
`viper.artifact(run_path).open()`. The catalog provides another
selection route. VIPER restores missing payloads and automatically offloads
eligible local copies. The saved YAML and catalog keep the identities required
for later access.

## Start your own workspace

Use the [repository environment](#run-the-cpu-quickstart) to generate the
current starter outside VIPER's checkout. The generated project pins
the VIPER 0.7.6b5 preview wheel. uv locks and installs its dependencies.

```bash
viper init ../my-workspace
cd ../my-workspace
uv sync --extra test
source .venv/bin/activate
python -m pytest -q
git init
git remote add origin https://github.com/YOUR_ACCOUNT/my-workspace.git
git add .
git commit -m "Initialize VIPER workspace"
python run.py
python inspect_model.py "<printed Run YAML path>"
```

Run `viper init` or `viper init .` from the intended workspace root.
An explicit directory, such as `viper init my-workspace`, selects that
directory instead. VIPER infers `my_workspace` under `src/` and accepts
`--package` as an explicit override. Existing project metadata, README,
Git ignore rules, virtual environments, and unrelated files remain intact.
An existing README receives a separate `VIPER.md` guide. Existing
`pyproject.toml` and `.gitignore` files remain the user's responsibility;
the generated guide explains the local Python import path and required
ignore rules. Conflicting scaffold files cause initialization to stop before
writing new files.

Replace the remote URL with your workspace's HTTPS or
[supported SSH URL](docs/reference/api.md#author-and-execute-an-experiment),
such as `git@github.com:YOUR_ACCOUNT/my-workspace.git`.
Replace the reader's path argument with the actual `Run YAML:` path
printed by the training driver. The starter prepares fixed held-out data,
fits a numerical model, saves its checkpoint and predictions, and independently
confirms the benchmark. The generated `run.py` declares its stages directly, seals the holdout once,
and prepares the current training data for each candidate.
The scaffold pins the installed VIPER version. Commit `uv.lock` with the
experiment so source and environment inference can bind the plan to that commit.
The sample journal's learned indexing is disabled for offline execution. Replace the stage computations with your model's implementation and
commit changes before execution.

## Continue a workflow

Continue from a saved plan or run result:

| Goal | Public interface | Guide |
| --- | --- | --- |
| Author and execute a plan | `viper.authoring.plan()` and `viper.execution.run()` | [Get started](docs/tutorials/getting-started.md) |
| Connect stage inputs and outputs | `viper.authoring.stage()` | [Compose stages](docs/how-to/stages.md) |
| Execute one saved stage independently | `viper.execution.stage()` | [Independent stage execution](docs/how-to/execution.md#execute-one-stage-independently) |
| Execute a batch and handle failures | `viper.execution.run_many()` | [Execution outcomes](docs/how-to/execution.md) |
| Retry a failed run | `viper.execution.retry()` | [Retry, restore, and compare](docs/how-to/retry-restore-compare.md) |
| Finalize a persisted successful attempt | `viper.execution.finalize()`, `viper run finalize` | [Terminal recovery](docs/how-to/retry-restore-compare.md#finalize-a-persisted-successful-attempt) |
| Confirm a benchmark | `viper.execution.benchmark()` | [Metrics and benchmarks](docs/how-to/metrics-and-benchmarks.md) |
| Restore verified artifacts | `viper.execution.restore()` | [Retry, restore, and compare](docs/how-to/retry-restore-compare.md) |
| Resolve a saved run | `viper.runs.resolve()` | [Retry, restore, and compare](docs/how-to/retry-restore-compare.md) |
| Inspect lineage or compare runs | `viper.api.lineage()` and `viper.api.compare_runs()` | [Retry, restore, and compare](docs/how-to/retry-restore-compare.md) |
| Browse recent artifacts and provenance | `viper catalog --since 24h`; `viper catalog RUN_ID` | [Catalog, knowledge, and MCP](docs/how-to/catalog-knowledge-mcp.md) |
| Search completed measurements | `catalog().sync()` for cloud results; `catalog().measurements()` | [Catalog, knowledge, and MCP](docs/how-to/catalog-knowledge-mcp.md) |
| Reuse verified stages or force computation | `stage(reuse="never")` overrides default verified reuse | [Reuse example](examples/reuse.py) |
| Publish and search measured knowledge | `knowledge()` and `catalog().similar()` | [Measured vector search](docs/tutorials/knowledge-search.md) |
| Capture structured journals and learned vectors | Default-on `JOURNAL.md` capture; `api.publish_run_journal()` for later edits | [Complete journal workflow](docs/how-to/journals.md) |
| Export and verify a run bundle | `execution.export()` and `bundles.verify()` | [Export example](examples/export_run.py) |
| Register a saved run for publication | `runs.register_for_publication()` | [Workspace publication](docs/how-to/cloud-storage.md#register-a-saved-run-for-publication) |
| Publish a verified copy to a chosen destination | `cloud.publish()` | [Cloud copy](docs/how-to/cloud-storage.md#publish-a-copy-of-a-saved-run) |
| Publish, restore, and retain artifacts | `storage.workflow()` and `storage.offload` configuration | [Cloud storage](docs/how-to/cloud-storage.md) |
| Give an agent typed access | `viper mcp --root .` | [Agent interface](docs/reference/agents.md) |

Place `--json` before a CLI command when another program needs one typed result
document:

```bash
viper --json verify run path/to/resolved.yaml \
  --trust https://github.com/example/my-workspace
```

## Documentation

Use the [documentation home](docs/README.md) to choose a tutorial, a task-focused guide,
an explanation, or reference material.

- New to VIPER: [build and run the CPU quickstart](docs/tutorials/getting-started.md).
- Solving a specific task: open the [how-to guides](docs/README.md#how-to-guides).
- Understanding the evidence model: read [how VIPER works](docs/explanation/how-viper-works.md).
- Looking up an interface: open the [reference index](docs/reference/README.md).
- Connecting an agent: read the [agent interface](docs/reference/agents.md) or [navigation index](llms.txt).
- Changing VIPER itself: read [Contributing](CONTRIBUTING.md).

## License

VIPER is licensed under the [Apache License 2.0](LICENSE).
