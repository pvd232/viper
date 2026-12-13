# Numerical runtime enforcement

VIPER requires successful numerical enforcement evidence for every computation
stage and independent metric worker. The observation scope starts before the
worker imports scientific definitions and constructs scientific configuration.
The coordinator requires the completed receipt before accepting outputs.
Independent verification repeats the receipt checks, including reused
producers. The defining paths are the [stage worker](../../src/viper/_workers/stages.py),
[metric worker](../../src/viper/_workers/metrics.py), and
[runtime verifier](../../src/viper/_verification/runtime.py).

## Fixed workflow and guarantee

Consider one declared Torch stage that constructs a seeded matrix, performs
batched matrix multiplication, and writes a result. Its plan already fixes the
implementation, package versions, inputs, seed, backend, determinism, and
precision choices. Previously, its worker captured runtime controls once before
calling the scientific function. A temporary precision change during the
calculation could disappear before that function returned, while verification
still accepted the entry snapshot.

The [numerical observer](../../src/viper/_numerical_runtime.py) now monitors
supported numerical entry points and mutable runtime APIs during scientific
imports and execution. It retains the first violation observed at those boundaries. Restoring a setting or
catching an operation's exception leaves that violation intact. Successful scope
completion produces a `RuntimeExecutionReceipt`; failed or incomplete observation
produces a failed worker result. [Focused observers](../../tests/test_numerical_runtime.py)
exercise these transitions.

This behavior is mandatory for reproducible, relaxed, and custom execution
policies. Relaxed policy still supplies declared settings; its numerical controls
remain governed by that declaration. Researchers supply a different declared
policy when they require another runtime choice. Existing policy constructors
supply defaults, and `precision.overrides` defaults to an empty dictionary.
The worker owns observer installation, evidence collection, and acceptance checks.

## Captured Torch controls

The existing startup controls, child environment, initialized-generator
identities, and Python environment evidence remain required. The
[additional settings reader](../../src/viper/_torch_settings.py) independently
reads 43 named values, represented by
[`TorchNumericalSetting`](../../src/viper/runtime.py).

| Group | Additional evidence |
| --- | --- |
| FP32 precision | Global, CUDA matmul, cuDNN, cuDNN convolution/RNN, MKLDNN, and MKLDNN matmul/convolution/RNN selectors |
| CUDA linear algebra | Preferred linear algebra and BLAS libraries; cuBLAS and cuBLASLt workspace sizes |
| Reduced precision | FP16/BF16 reduction and split-K permissions; FP16 accumulation |
| Attention | Flash, memory-efficient, math, and cuDNN selection; reduced-precision math accumulation |
| CPU and convolution | cuDNN enablement and benchmark limit; MKLDNN enablement and determinism; NNPACK enablement; quantization engine; current-thread denormal behavior |
| Contraction order | opt-einsum enablement and strategy |
| Tensor defaults | Default dtype, default device, and deterministic filling of uninitialized memory |
| Autocast | Both CPU and CUDA enablement and dtype; cache state |
| Default generators | CPU and selected CUDA initial seed |
| Startup environment | The selected CUDA worker's cuBLAS workspace configuration |

An absent optional API is recorded as `unavailable`. CUDA-only observations in a
CPU worker use `inactive`, avoiding CUDA initialization. The verifier requires
the complete key set and the expected value types. Entry and terminal readings
must agree. A missing key in both readings still fails verification.
[Capture and verifier tests](../../tests/test_torch_numerical_settings.py)
cover these requirements.

Torch's modern FP32 selectors are recorded independently of its legacy aggregate
getters. A modern setting can differ from the legacy getter, and mixed modern
choices can make an aggregate getter undefined. In that case the aggregate
receipt field is null; the declared modern choices and independent per-backend
readings carry the precision evidence. The verifier resolves inherited
`none` values through their broader scope and validates the applicable declared
choice. PyTorch documents the precision hierarchy in its
[2.15 CUDA semantics](https://docs.pytorch.org/docs/2.15/notes/cuda.html)
and the backend preference/workspace controls in its
[2.15 backend reference](https://docs.pytorch.org/docs/2.15/backends.html).

## Declaring precision and backend choices

A custom `ReproducibilitySpec` can supply `precision.overrides`. The dictionary
uses the supported names above, such as `cuda_linalg_library`,
`cuda_blas_library`, `cuda_matmul_fp32_precision`, or
`cuda_matmul_allow_fp16_reduced_precision_reduction`. VIPER applies the declared
choices at startup, reads them back, and verifies the values against the plan.
Selecting modern FP32 overrides uses the modern setter family throughout startup;
legacy-only policies retain their existing setter family.
Broad precision selectors are applied before their more specific overrides.
An unavailable requested API fails with `startup.controls`.

CUDA children clear six inherited external overrides before Python starts:
`NVIDIA_TF32_OVERRIDE`, `TORCH_ALLOW_TF32_CUBLAS_OVERRIDE`,
`TORCH_CUDNN_V8_API_DISABLED`, `CUDNN_CONV_WSCAP_DBG`,
`CUDNN_ERRATA_JSON_FILE`, and `CUBLASLT_WORKSPACE_SIZE`. These variables can
bypass precision selectors or select backend algorithms and workspace limits
outside sufficient readback on the supported versions. The observer requires
their continued absence during CUDA work, including direct native environment
setters. The same native-call protection covers `CUBLAS_WORKSPACE_CONFIG` even
when relaxed policy starts with that variable absent. Modern workspace choices
use the existing optional overrides dictionary.
The [PyTorch CUDA environment reference](https://docs.pytorch.org/docs/2.15/cuda_environment_variables.html)
describes their effects. CPU-only environment usage remains available.

Seed, autocast, and startup-environment choices belong to their existing
dedicated fields. Attempting to configure them through precision overrides
fails with a message directing the caller to its dedicated run policy.
Explicit dtype arguments, tensor shapes, and algorithm arguments remain part
of the frozen scientific implementation and captured inputs. For example,
`torch.linalg.pinv` arguments `atol`, `rtol`, and `hermitian` need a separate
startup field only if the declared scientific interface requires one.

The [precision tests](../../tests/test_torch_numerical_settings.py) demonstrate
explicit backend choices, modern precision choices, and mismatched evidence.
The existing [policy example](../../examples/execution_policies.py) shows the
custom-policy authoring route.

## Actual framework use

Importing a numerical library alone creates no numerical-use claim. Torch
observation is installed when an already-loaded framework enters the scope, or
when a later Torch import completes. A NumPy-declared worker that executes a
supported Torch numerical operation fails with `execution.framework`.
A Torch or JAX policy supplies its own required controls. JAX compiled-call
entry points and configuration scopes are observed separately.

A CPU declaration also rejects CUDA tensor/device work because its CUDA startup
evidence is absent. The scope includes scientific module-level calculations. A module global
computed during import therefore receives the same framework check as a value
computed inside the stage function. Runtime-owned initialization and evidence
serialization run through their identified owners.

## Randomness and restoration

Ordinary draws advance their generators and remain valid. Direct reseeding or raw default-state replacement during scientific work
requires the declared startup policy. Typed checkpoint restoration through
VIPER's public restoration API is a separate explicit scientific-state
contract: its state argument comes from frozen scientific code or captured
inputs, and its stream identities remain checked. The observer records violations even when a caller conceals a
setter in a native callable adapter. Named NumPy generators are bound to the actual initialized Generator and
BitGenerator objects. They and the captured global stream receive state
continuity checks around observed draws.

Checkpoint restoration through VIPER's defining restoration functions remains
an identified runtime operation. Torch compiler and activation-checkpoint
preservation of their own RNG state receive narrow owner exceptions.
Direct and partial named NumPy draws remain supported. Native mapped draws
require recognized immutable arguments; executable input iterators receive a
clear rejection because they can conceal mutations around native calls. A general ancestor-frame exception
would also excuse scientific callbacks and is deliberately absent.
[Resume coverage](../../tests/test_resume.py) and the
[numerical observer tests](../../tests/test_numerical_runtime.py) observe these
boundaries.

## Compilation, batching, and cost

The observer preserves each numerical operation's arguments and tensor shapes.
It preserves asynchronous device execution and introduces no scientific tensor
copy or per-element calculation. NumPy RNG continuity checks serialize small
generator states around draws. Eager Torch work passes through a scoped dispatcher
mode. Supported compiled graphs use the framework's compile-compatible mode,
with checks at their Python launch boundary and observation of visible mutable
host controls.

Compiled graph-local casts and explicit compile options remain part of the
frozen program. The observer checks compiled launch boundaries; its scope
excludes individual fused kernels. Framework-internal native work is represented
by its defining package version, captured controls, inputs, and scientific source.
Older Torch versions lacking the supported dispatch compile hook retain eager
execution and reject compilation with an explicit boundary error.

CPU control reads and Python monitoring callbacks add runtime cost. Small eager
operations are the most sensitive case. Batched numerical work amortizes this
cost, while compiled graphs retain their fused computation where the installed
Torch hooks support that path. The
[validation record](numerical-runtime-review.md) reports the fixed workload,
measured timings, graph counts, and hardware availability for this change.

## Compatibility and supported boundary

The new execution contract requires **CPython 3.12 or newer**.
[Python's monitoring API](https://docs.python.org/3.12/library/sys.monitoring.html)
was introduced in 3.12. A setter-only profiler misses ordinary NumPy Cython
setters and native callable adapters; accepting its weaker receipt would leave
the demonstrated seed-policy holes open. Package metadata, generated projects,
and CI use the same supported Python floor.

Existing serialized startup records still parse, and omitted optional fields
remain omitted during serialization. Current successful-run acceptance requires
the new completed execution receipt. Historical success claims require their
producing VIPER release, while a fresh execution creates current evidence.
Legacy reused results are rejected and recomputed. Retrying a history containing
legacy successful completions requires a fresh plan or the producing release.
The [versioning policy](../reference/versioning.md) permits explicitly documented
incompatible changes during the 0.x series.

This observer supplies cooperative evidence for ordinary supported Python
framework entry points. It leaves the process's scientific thread as the owned
execution boundary. Project Python callbacks and observed numerical entry points
in unrelated Python threads fail. Torch autograd callbacks receive an allowance
only while the owning thread is inside the defining backward function and the
callback has a native graph-task identity. Numerical-control and seed checks
still apply inside those callbacks. The canonical native-engine entry records a
sticky violation before an unrelated user thread creates its graph task. That
native call can finish before scope exit rejects acceptance. Observation
recursion is tracked per thread. Framework-managed native parallelism and
asynchronous CUDA kernels retain their normal implementation. Scientific exit
callbacks must execute explicitly before the scientific function returns; registration for later interpreter teardown
fails while runtime-owned import cleanup remains available.

An inert direct-attribute change followed by restoration between numerical
operations can remain invisible. The observer rejects numerical work under that
changed setting and rejects a changed terminal setting. This boundary avoids
instrumenting every Python attribute assignment.

Custom native extensions that change controls or consume RNG entirely outside
the observed entry points require their own validation. Deliberate interpreter,
observer, or receipt tampering also falls outside this cooperative provenance
boundary. The guard checks its own observation lifecycle and rejects detected
interference. Exact native algorithm behavior and CUDA determinism remain
hardware acceptance obligations; simulated API tests establish only their
stated software boundary.
