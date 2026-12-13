# Numerical runtime implementation review

This change starts from VIPER 0.7.4 commit
`0093cbcd61b56a82b06e656bdd229bc364371b1d`. Its implementation and compatibility
contract are described in [numerical runtime enforcement](numerical-runtime-enforcement.md).
The assignment keeps release publication and downstream dependency updates as
separate work.

## Reproduced baseline defects

Four fresh CPU processes used the installed VIPER 0.7.4 package, CPython 3.14.6,
and Torch 2.15.0+cu132. Each process called the existing startup verifier with
its original startup receipt after performing the indicated calculation.

| Case | Measured result with the baseline verifier |
| --- | --- |
| Permanent precision change | Captured `highest`, switched to `high`, performed matrix multiplication, and verification accepted the original receipt. |
| Temporary autocast | Captured disabled CPU autocast, calculated a BF16 matrix result inside autocast, restored the original state, and verification accepted. |
| Linear algebra preference | Changed the CUDA library preference to cuSOLVER and performed CPU pseudoinverse work; verification accepted a receipt that lacked the preference. |
| Undeclared Torch work | A NumPy declaration performed Torch CPU matrix operations and verification accepted a NumPy receipt with zero Torch generator receipts. |

These measurements establish CPU execution and CUDA preference observation.
They executed zero CUDA kernels. The reproducer used the BAMI environment as a
read-only baseline; its source and dependencies remained unchanged.

## Review findings and corrections

An independent reviewer inspected the implementation and ran counterexamples
outside the implementers' focused tests. Concrete findings determined the added
controls and observer cases.

| Finding | Correction and regression owner |
| --- | --- |
| Scientific import calculations preceded the scope | Stage and metric observation now starts before scientific definitions and configuration load. [Fresh worker tests](../../tests/test_numerical_execution.py) cover module-level numerical work. |
| Stable controls could claim `unavailable` in matching entry/terminal maps | The verifier requires stable readings, validates domains, and binds version-dependent API availability to frozen Python distributions. [Settings tests](../../tests/test_torch_numerical_settings.py) corrupt both maps together. |
| Legacy aggregate precision could hide a different modern backend selector | Modern choices use their own setter family. Effective inherited selectors are validated independently, including the CPU MKLDNN path. |
| Named NumPy receipt hashes could admit a cloned generator | Observation binds the actual initialized Generator and BitGenerator objects and checks continuity around draws. |
| Raw BitGenerator draws could conceal state replacement and restoration | Raw draws participate in the same continuity checks; state replacement and advancing outside declared consumption fail. |
| Native callable adapters and direct native thread targets concealed mutations | Scoped monitoring checks supported adapters and numerical thread ownership. [Observer tests](../../tests/test_numerical_runtime.py) cover caught violations and restored settings. |
| A Torch denormal setter changed NumPy arithmetic under a NumPy declaration | Scientific use of Torch numerical-control setters requires the Torch runtime contract. Mere imports remain valid. |
| Einsum contraction settings affected floating-point results | Capture includes opt-einsum enablement and strategy. The measured temporary disable changed one result by 0.000244140625. |
| NNPACK selection affected CPU convolution | Capture includes NNPACK enablement. With MKLDNN disabled, the measured temporary NNPACK change altered output by approximately 0.00024128. |
| Quantization backend selection affected relaxed-policy results | Capture includes the quantization engine. A temporary x86-to-qnnpack change altered a quantized output by 78 integer levels in the review probe. |
| Primary and supplemental autocast evidence could contradict each other | Selected-device enablement and active dtype are cross-checked; active autocast requires the established disabled weight cache. |
| Observer introspection entered a compiler proxy graph | Callable metadata inspection is restricted to concrete supported callable types, preserving compiler graph construction. |
| CUDA compiler and checkpoint preservation used additional state-restoration wrappers | Exact defining CUDA wrapper frames, including checkpoint `set_device_states`, lead into the existing immediate restoration-owner check; direct scientific restoration and callback reseeding still fail. |
| Valid CUDA backward entered Torch's native engine thread | An active owner-thread backward frame and a native graph-task identity establish the bounded allowance. A real CPU reentrant-backward regression reaches the same engine-thread transition. |
| A shared observer-recursion flag could suppress another engine thread | Recursion membership is tracked per thread; numerical calls in other threads retain their checks. |
| A direct native autograd-engine call bypassed the Python wrapper admission check | One canonical engine-identity check now covers public, bound-native, descriptor, and supported adapter entry forms. It records a sticky violation before an unrelated thread creates its task. |
| Keyword-bearing native method callers used a second reduction form | One shared argument decoder handles both forms for existing mutation, environment, and engine checks; a positive tensor call verifies compatibility. |
| A plain frozen dataclass inherited a descriptor also present in Tensor's MRO | Generic `object` descriptors are excluded from Tensor-owner classification; actual Tensor receivers retain their checks. Fresh NumPy workers can import Torch and construct their configuration. |
| Native environment setters bypassed the Python environment mapping | Existing startup keys and six external CUDA overrides receive direct setter observation. CUDA also protects `CUBLAS_WORKSPACE_CONFIG` when relaxed startup leaves it absent. |
| Delayed scientific exit callbacks could overwrite accepted outputs | Scientific exit registration fails inside the scope; runtime-owned import cleanup remains available. |
| Deterministic uninitialized-memory filling could change temporarily | The supplemental map records the flag and its changes receive enforcement. |

Typed checkpoint restoration through VIPER's public restoration API remains an
explicit scientific-state contract. Its state argument is part of frozen
scientific code or captured inputs. Direct reseeding remains governed by the
startup policy. Framework-owned compiler and activation-checkpoint restoration
receive narrow owner checks; scientific callbacks retain their checks.

## Minimal design and defaults

The implementation extends the existing startup receipt, policy, worker scope,
and verifier. Two private modules own distinct work: framework setting readback
and scoped execution observation. One optional authoring field,
`TorchPrecisionSpec.overrides`, defaults to an empty dictionary. Existing policy
constructors supply the remaining controls. Researchers continue using the
existing execution interface; the framework collects and verifies evidence.

An entry-only receipt loses changes during execution. Entry/exit comparison also
loses a changed-and-restored setting. Setter-only interception misses demonstrated
native callable and direct backend-attribute cases. Scoped monitoring plus
numerical entry checks is the smallest candidate that closes those examples
while preserving normal framework calls. Runtime-owned compiler and checkpoint
exceptions match their defining functions; arbitrary ancestor exceptions would
also excuse scientific callbacks.

Review removed three redundancies: duplicate precision-default expansion,
a weaker repeated entry-receipt validation, and a full control reread after
every eager operation. The remaining pre-operation, setter, and final checks
preserve the supported invariant. The initializer and verifier share the pure
policy calculation; actual readback remains independent. Backend properties,
setter names, and verifier value domains retain separate roles without a
broader registry or additional policy object.

The final audit also covered external CUDA environment overrides. A bounded
six-name tuple drives fresh-child normalization and enforcement of their
continued absence. Existing startup environment evidence records unexpected
presence, and native environment setter observation closes the direct
`os.putenv` path. This adds zero authoring parameters. Ordinary CPU-only use
of CUDA-specific environment keys remains available.

## Validation record

The final frozen-source gates, compatibility counts, and CUDA result are being
collected for this candidate. The [test inventory](../../tests/README.md) links
the focused observer, settings, and fresh-worker tests. Existing startup,
execution-policy, resume, independent-metric, and reuse verification tests cover
the retained guarantees.

## Performance method

The [CPU benchmark](../../tests/numerical_runtime_benchmark.py) compares identical
seeded FP32 inputs under the same worker precision context. It alternates five
ordinary and observed samples, checks exact outputs for each mode, and reports
median time per operation. Workloads are a 16-by-16 matrix product, eight
128-by-128 products in one batch, a 1024-by-1024 matrix product, and a reused
Inductor graph combining a 256-by-256 product with elementwise work. Compilation
is measured separately; the graph count must remain one.

The benchmark adds no synthetic CUDA timing. CUDA performance claims require
measured hardware results. Eager observer overhead remains relevant for short
operations; batching and compilation preserve their mathematical input shapes
and computation paths.

## Compatibility and limits

CPython 3.12 is the supported floor. The user explicitly approved retiring
3.11. The legacy-dependency gate exercises CPython 3.12 with Torch 2.6 and NumPy
1.26; the primary environment uses CPython 3.14 with Torch 2.15 and NumPy 2.5.
Older Torch versions lacking the supported dispatcher compile hook keep eager
execution and reject compilation with a clear boundary error.

Historical serialized receipts retain their parsing and omission behavior.
Current successful-run acceptance requires complete execution evidence.
Historical success claims remain readable through their producing release;
fresh execution creates current evidence. Legacy reuse candidates are
recomputed, while retry histories containing legacy successful completions
require a fresh plan or the producing release.

The observer is a cooperative provenance mechanism. Its supported boundary is
ordinary monitored Python framework entry points in the scientific worker.
Custom native extensions, deliberately altered interpreter machinery, and
numerical work wholly outside those entry points require separate validation.
The [contract](numerical-runtime-enforcement.md) identifies restrictions and the
required-versus-configurable choices.
