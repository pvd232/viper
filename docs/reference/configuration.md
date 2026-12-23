# Configuration and schemas

Stage config describes your computation. Environment and reproducibility records
describe how VIPER should execute it. Storage settings choose where VIPER saves the
evidence.

## Workspace root

A workspace is your Git repository containing `viper.toml`. Commands that use a
workspace accept `--root`; Python execution functions accept a `Path`.
[`resolve_root()`](../../src/viper/repository.py) locates the marker and checks the Git
work-tree root.

## Stage and metric config

Subclass the config class for the operation you are defining. Declare fields with types
and defaults, then pass an instance to `stage()`.

This build stage keeps a configured number of CSV data rows and preserves the
header. VIPER supplies the running function's `StageContext`: `config` contains
`RowLimit`, `inputs` contains immutable input values, and `outputs` contains
writable destination paths. Save the code in an importable workspace module:

```python
from viper.roles import DataRole

from pathlib import Path

from pydantic import Field

from viper.artifact_values import InputValue, Readable
from viper.authoring import input, stage
from viper.config import BuildConfig
from viper.outputs import output
from viper.stages import StageContext, build


class RowLimit(BuildConfig):
    rows: int = Field(default=2, ge=1)


def load_text(value: InputValue) -> str:
    if isinstance(value, Readable):
        return value.read_text(encoding="utf-8")
    raise TypeError("expected a single-file artifact")


@build(config=RowLimit)
def limit_rows(context: StageContext[RowLimit]) -> None:
    header, *rows = load_text(context.inputs["dataset"]).splitlines()
    destination = context.outputs["dataset"]
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        "\n".join([header, *rows[: context.config.rows]]) + "\n",
        encoding="utf-8",
    )


limited = stage(
    limit_rows,
    stage_id="prepare",
    config=RowLimit(rows=2),
    inputs=(input("dataset", path="examples/data/tiny.csv", data_role=DataRole.TRAIN),),
    outputs={
        'dataset': output(relative_path="limited.csv", loader=load_text, data_role=DataRole.TRAIN)
    },
)
```

With the tutorial's CSV input, this writes `x,y`, `1,2`, and `2,4` on separate
lines. `RowLimit(rows=1)` keeps only the first data row; zero and negative limits
are rejected when constructing the config. Add `limited` before training in the
variant's stages and select `limited.outputs["dataset"]` as the training input.
Commit the module before creating a plan.

[`viper.config`](../../src/viper/config.py) defines `BuildConfig`, `EmbedConfig`,
`TrainConfig`, `EvalConfig`, `DiagnosticConfig`, `MetricConfig`, and `HttpConfig`. Use
`MetricConfig` subclasses with `measure()` and `HttpConfig` subclasses with a custom
HTTP implementation. Evaluation metric IDs and split inputs belong to the stage
declaration, outside `EvalConfig`.

## Local environment

`plan()` and `expand()` infer a local CPU environment from the committed root
`uv.lock` and the active Python environment. Install the locked dependencies
before authoring a plan. The [CPU example](../../examples/cpu_quickstart.py) uses
these defaults.

Pass `compute=CUDAComputeSpec(model="NVIDIA L4", count=1)` to `plan()` or
`expand()` to select CUDA while retaining the inferred lockfile and Python
environment. The device model and count are checked during execution.

Supply `env=LocalEnvSpec(...)` when selecting another dependency file. Its
`lockfile` identifies the committed dependency file, and `python_env` records
the installed Python and package versions. Explicit environments carry their
own compute specification; choose either `env=` or `compute=`.
`observe_python_env()` supplies that observation for an explicit environment.
Run `viper env check` when observation reports conflicting distributions; its
JSON output names the interpreter, search paths, versions, and installation roots
used to locate the conflict.

`CUDAComputeSpec` selects a CUDA device model. The runtime models and observation
functions are defined in [`viper.runtime`](../../src/viper/runtime.py).

## Reproducibility

Scientific journal publication uses an independent post-run encoder process.
Configure its default-on capture, attribution, and timeout under `[journals]`
in `viper.toml`; see [journal configuration](../how-to/journals.md#opt-out-or-adjust-the-timeout).
The experiment's reproducibility controls remain separate.

In `plan()` and `expand()`, choose the numerical framework with `framework=`.
The default policy is `reproducibility="reproducible"`. For example,
`plan(stage=prepare, framework="numpy")` selects CPU NumPy with one thread.

| Framework | Reproducible settings | Effect of `reproducibility="relaxed"` |
| --- | --- | --- |
| `"torch"` (default) | Requires deterministic algorithms and deterministic cuDNN execution. Disables cuDNN benchmarking and TF32. | Permits nondeterministic algorithms and cuDNN benchmarking. Retains the same precision settings. |
| `"numpy"` | Uses one CPU thread and captures the legacy NumPy generator state. | Rejected because the NumPy runtime has no algorithm determinism switch. |
| `"jax"` | Uses highest matmul precision. On CUDA, excludes nondeterministic operations and disables autotuning. | Lifts the two CUDA restrictions. CPU compiler settings stay the same. |

Use `parallelism=` with a PyTorch preset to specify thread counts and data-loader
settings. For full control, pass one specification from
[`viper.runtime`](../../src/viper/runtime.py) as `runtime=`. The specification
selects the framework and supplies the complete `custom` policy. Omit
`reproducibility` and `parallelism` in that case.

| Framework | Custom setting |
| --- | --- |
| PyTorch | `runtime=ReproducibilitySpec(...)` |
| NumPy | `runtime=NumPyReproducibilitySpec(threads=2)` |
| JAX | `runtime=JaxReproducibilitySpec(jax_keys={"training": "threefry2x32"})` |

Run the [complete policy example](../../examples/execution_policies.py) with
one selection:

```bash
python examples/execution_policies.py reproducible
python examples/execution_policies.py relaxed
python examples/execution_policies.py custom
```

The custom PyTorch example shows every required setting. Worker startup records
the active controls. Verification compares them with the plan. See
[reproducibility guarantees](../explanation/guarantees.md#reproducibility) for
what that comparison establishes.

## Storage

Every workspace must explicitly declare its publication destination in
`viper.toml` before execution or publication. For a local-only workspace:

```toml
[storage]
destination = "local"
offload = false
```

There is no implicit local destination. A missing declaration is a configuration error.
Viper keeps immutable inventories and shared payload storage beneath `.viper/store`.
Completed native outputs can remain at their original managed paths while uploading.
`offload` controls automatic local retention; it is independent of the publication
destination. Exact artifact overrides follow the current default or select keep/offload.
The destination is recorded for each run and remains fixed during retries.
Completed publication registers verified cloud locations in the discovery index
and preserves original references. The supported destination types and configuration parser are in
[`viper.storage`](../../src/viper/storage.py).

## Inspect a schema

List the available schema names with `viper --json capabilities`, then request one
schema:

```bash
viper --json schema RunPlan
```

The [protocol reference](protocol.md) explains the relationships among records. The
installed schema gives each record's fields, types, defaults, and validation
constraints.

## Select a GPU

On a host with CUDA, select the device model in the environment declaration:

```python
import torch

from viper.references import GitFileRef
from viper.repository import read_source
from viper.runtime import CUDAComputeSpec, LocalEnvSpec, observe_python_env

source = read_source()
lockfile_reference = GitFileRef(
    repository=source.repository, commit=source.commit, path="uv.lock"
)
device_model = torch.cuda.get_device_name(0)
gpu_environment = LocalEnvSpec(
    lockfile=lockfile_reference,
    python_env=observe_python_env(),
    compute=CUDAComputeSpec(model=device_model, count=1),
)
```

`lockfile_reference` is the committed dependency file's `GitFileRef`;
`device_model` must match the model reported by CUDA on the execution host.
Pass `env=gpu_environment` to `plan()` to select it for the run, or to `stage()`
to override the run environment for one stage. The current preflight check
accepts one CUDA device and rejects other requested counts.

`GCEEnvSpec` identifies the Google Compute Engine host and its
provisioning image. It describes the host where execution occurs. Provision
and configure the machine before running VIPER there.

## Check the host before execution

After saving the plan, inspect its preflight result:

```bash
viper --json plan check path/to/spec.yaml --root .
```

Read `ready` and the individual `checks` in the response. A failed check names
its target and reason. Execution performs these checks as well; calling
preflight separately lets you inspect them before starting the work.

Preflight runs approved workspace code, including configuration validators, in the
calling process. Workspace imports are scoped to the selected repository and
restored afterward; the caller's working directory is unchanged. Validators should
check declared values and use explicit absolute paths when they intentionally
access files. Preflight no longer launches a separate configuration worker or
implicitly changes its working directory to the workspace. Stage computation
continues to run in its existing worker process.
