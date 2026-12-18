# Retry, restore, and compare runs

Use saved run files for the operations below. The
[inspection tutorial](../tutorials/inspect-results.md) also shows them together
in one complete program.

## Retry a failed run

Run [the recovery example](../../examples/recovery.py) with
`python -m examples.recovery`. It deliberately imposes a short worker deadline
on its first attempt, then retries the same plan with the deadline removed, indexes
the successful result, and uses verified reuse in a second experiment. The
first study forces execution so an existing catalog candidate is skipped. The scientific function is
unchanged across attempts.

A retry creates another attempt of the saved plan. It preserves earlier
attempt records. Use it after a transient failure has been resolved. Changes
to code, inputs, or settings require a new plan.

```python
from pathlib import Path
from viper import execution
from viper.repository import resolve_root

root = resolve_root()
plan_path = Path("experiments/cpu_quickstart/runs/baseline/<YOUR_RUN_ID>/spec.yaml")
retried = execution.retry(plan_path)
print(retried.status)
```

The plan is saved before its
stages execute. The [execution guide](execution.md#handle-a-failed-operation)
explains failure handling.

## Restore verified artifacts

Use the `result:` path printed by the CPU quickstart:

```python
from viper import execution
from viper.repository import resolve_root
from viper.artifact_values import StageArtifactRef

root = resolve_root()
run_path = root / "experiments/cpu_quickstart/runs/baseline/<YOUR_RUN_ID>/resolved.yaml"
restored = execution.restore(
    run_path,
    root=root,
    artifacts=(StageArtifactRef(stage_id="train", artifact_name="model"),),
)
for artifact in restored.artifacts:
    for file in artifact.files:
        print(file.status, file.path)
```

Each file reports `restored` or `already_present`. A bundle reports one entry
per member. For one selected file, `output=destination_path` names that file.
For several selected artifacts or one bundle, `output=destination_directory`
places each file beneath that directory at the path declared by its output.
The frozen artifact record retains this declared path separately from the
immutable storage reference. Restoration therefore remains independent of the
local or cloud storage layout.

When a new plan consumes artifacts from the completed run, call
`execution.resolve_run_reference(run_path, root=root)` after defining `root` and
`run_path` as above. Pass the resulting immutable reference to the prior-run
input.

VIPER checks every selected source and existing destination before writing; it
rejects overlapping paths or different existing bytes. Payloads are copied in
bounded chunks and each completed file is published atomically. Newly restored
copies are registered as externally owned, so automatic offloading preserves
them. An already-present registered copy keeps its existing ownership and
retention policy.

## Inspect status and lineage

Use the saved result path and the journal path returned in `RunExecutionResult.journal_path`:

```python
from pathlib import Path

from viper import api
from viper.inspection import attempt_status
from viper.repository import read_source, resolve_root

root = resolve_root()
run_path = root / "experiments/cpu_quickstart/runs/baseline/<YOUR_RUN_ID>/resolved.yaml"
journal_path = Path("<JOURNAL_PATH>")
trusted = frozenset({str(read_source(root).repository)})
print(attempt_status(journal_path).state)
graph = api.lineage(
    root=root, path=run_path, trusted_source_repositories=trusted
)
for edge in graph.result.edges:
    print(edge)
```

The journal reports attempt progress. Lineage verifies the run and identifies
its stage, artifact, and reuse relationships.

## Compare two runs

Select the two saved results to compare:

```python
from viper import api
from viper.repository import read_source, resolve_root

root = resolve_root()
baseline_path = (
    root / "experiments/cpu_quickstart/runs/baseline/<FIRST_RUN_ID>/resolved.yaml"
)
candidate_path = (
    root / "experiments/cpu_quickstart/runs/baseline/<SECOND_RUN_ID>/resolved.yaml"
)
trusted = frozenset({str(read_source(root).repository)})
comparison = api.compare_runs(
    left_root=root,
    right_root=root,
    left_path=baseline_path,
    right_path=candidate_path,
    trusted_source_repositories=trusted,
)
for change in comparison.result.changes:
    print(change)
```

Comparison reports differences in the saved records. Separate executions have
different IDs and timestamps even when their artifact bytes match. Inspect the
artifact digests when comparing the produced files.

The [CLI reference](../reference/cli.md) documents equivalent terminal commands.

## Export run evidence

Run the complete [export program](../../examples/export_run.py):

```bash
python -m examples.export_run
```

The program trains once, calls `execution.export_run()` with the saved result
path, then calls `execution.verify_run_bundle()` with
the returned `bundle_path` and `expected_manifest_sha256=exported.manifest_sha256`.
Keep the digest separately from the bundle so the recipient can check the
entire exported history.

For recorded metrics, the bundle carries each result, its original call,
the worker assignments and the ordered verification evidence. Verification
uses a temporary read-only registry built from that evidence. The producing
workspace can be offline. Executable source still requires its original Git
history. By default, VIPER verifies the pinned source against the active
workspace’s Git history. Use `root=checkout` to select a different local
checkout. For external sources, pass `trusted_source_repositories` with the
complete set of approved repositories. An explicit empty set approves none.

The export result exposes `bundle_path`, `manifest_path`, `manifest_sha256`,
`file_count`, and `total_bytes`. Use `bundle_path` to locate the exported directory.

## Resume training from a checkpoint

Retrying a failed run and continuing training from a saved checkpoint are
separate operations. A retry executes another attempt of the original plan.
To continue from a completed training stage, author a new stage with both
`model` and `resume_state` inputs from the same producer.

For two training stages in one run, start with the `training` declaration in
the [CPU quickstart](../../examples/cpu_quickstart.py) and select both output handles:

```python
checkpoint_inputs = (training.outputs["model"], training.outputs["resume_state"])
```

For a completed run, select both files with `run_artifact()` and pass them under
those same input names. Include the dataset and any other inputs your function
uses in the new stage's `inputs` tuple.

This complete PyTorch example performs one update, saves a checkpoint, and
restores it into a new model, optimizer, and loader. It verifies that the next
batch and model values match. Run it in the environment where VIPER is installed:

```python
from pathlib import Path
from tempfile import TemporaryDirectory

import torch
from torch.utils.data import TensorDataset
from torchdata.stateful_dataloader import StatefulDataLoader

from viper.resume import (
    capture_resume_state,
    load_resume_state,
    restore_resume_state,
    save_resume_state,
)


def make_loader() -> StatefulDataLoader:
    return StatefulDataLoader(
        TensorDataset(torch.arange(6, dtype=torch.float32).reshape(-1, 1)),
        batch_size=2,
        shuffle=False,
        num_workers=0,
    )


torch.manual_seed(7)
model = torch.nn.Linear(1, 1)
optimizer = torch.optim.Adam(model.parameters(), lr=0.01)
loader = make_loader()
iterator = iter(loader)
values = next(iterator)[0]
optimizer.zero_grad()
loss = torch.nn.functional.mse_loss(model(values), 2 * values)
loss.backward()
optimizer.step()

with TemporaryDirectory() as directory:
    model_path = Path(directory) / "model.pt"
    state_path = Path(directory) / "resume_state.pt"
    torch.save(model.state_dict(), model_path)
    save_resume_state(
        state_path,
        capture_resume_state(optimizer, loader, {}, capture_legacy_global=True),
    )
    expected_batch = next(iterator)[0]

    resumed_model = torch.nn.Linear(1, 1)
    resumed_optimizer = torch.optim.Adam(resumed_model.parameters(), lr=0.01)
    resumed_loader = make_loader()
    resumed_model.load_state_dict(torch.load(model_path, weights_only=True))
    restore_resume_state(
        load_resume_state(state_path),
        resumed_optimizer,
        resumed_loader,
        {},
    )
    actual_batch = next(iter(resumed_loader))[0]
    assert torch.equal(actual_batch, expected_batch)
    assert torch.equal(resumed_model(actual_batch), model(expected_batch))
    print("Restored model and next batch match.")
```

Within a VIPER stage, write the checkpoint to `context.outputs["model"]` and
`context.outputs["resume_state"]`; a resumed stage reads the corresponding
`context.inputs` file values. For PyTorch weights, open the file value and pass
the binary stream to `torch.load(..., weights_only=True)`. For saved VIPER resume
state, open the file value and load the checkpoint inside the stream scope:

```python
from viper.artifact_values import Readable
from viper.resume import load_resume_state

state = context.inputs["resume_state"]
assert isinstance(state, Readable)
with state.open() as stream:
    resume_state = load_resume_state(stream)
```

Pass `context.numpy_generators` to capture and restore
when the plan declares named NumPy generators. Construct the matching model,
optimizer, and loader before restoring, and restore before creating the next
loader iterator. This example uses PyTorch state dictionaries; the introductory
CPU model uses its own JSON representation.

The loader-configuration checks are defined in
[`viper.resume`](../../src/viper/resume.py).

### JAX training

Install the JAX extra and run the [complete example](../../examples/jax_training.py)
from a committed checkout. PyTorch is not required.

```bash
python -m pip install '.[jax]'
python -m examples.jax_training
```

Select `JaxReproducibilitySpec(jax_keys={"training": "threefry2x32"})`
as the plan's `reproducibility`. Workers initialize named keys from the
replicate seed and record their identities, along with JAX configuration,
compiler startup flags and runtime versions. Highest matmul precision is
the default. For CUDA, install compatible JAX CUDA dependencies, specify
a single CUDA device in the environment, and run with the matching hardware.

Read keys from `context.jax_keys`. Retain the next unused key after splitting
and capture it with `capture_main_process_rng(..., capture_torch=False,
jax_keys=keys)`. Restore with `restore_main_process_rng(..., jax_keys=keys)`
using a mutable key mapping. VIPER checks the saved names and implementations.
Mixed-framework PyTorch training retains its existing resume helpers.

The example serializes application-owned parameters, momentum, sampler
position and a `ResumeState` in JSON, with `data_state` instead of a
PyTorch DataLoader. VIPER validates the resume record; the application
owns serialization and restoration of its numerical state. The example
compares eight uninterrupted updates, a fresh-process replay and a
three-plus-five-update checkpoint continuation.

CPU and single-device NVIDIA CUDA acceptance compare these outcomes
and compiled matrix training exactly under matching execution conditions.
The runtime captures startup controls; it does not promise identical
results across different hardware or arbitrary user-defined kernels.
