# VIPER compiler decisions and performance requirements

**Review draft · 16 December 2026**  
A researcher writes a familiar formula. For a verified measurement, VIPER promises the correctly rounded mathematical result on authenticated inputs. Optimizations must preserve that promise. Speed is a separate, measured condition of acceptance.

## 1. What crosses each interface

| Boundary | Producer | What the receiver checks |
|---|---|---|
| Python source → admitted formula | A small parser and binding resolver | Immutable code and helper identities, supported syntax, resolved functions, explicit operands and parameters, all shape and dtype assumptions |
| Framework capture → typed request | PyTorch FX, NumPy dispatch or JAX Jaxpr adapter | A Lean checker matches each source operation, its options and every use to the proposed translation |
| Request → execution graph | Shared optimizer | Expansion and proved rewrites reproduce the requested outputs in order, including every domain failure |
| Graph → execution plan | Device-independent planner, then a device scheduler | No changed bindings, missing calls, unauthorized reuse or unproved arithmetic assumptions |
| Execution → observation | Two isolated workers, independent parent checker and fresh reader | Authenticated inputs, ordered fields, certified result bits, exact decisions, provenance and actual execution evidence |

Lean defines the mathematical language, accepted encodings, proofs and checkers. Generate the shared Python data models from that schema. Handwrite the small adapters that understand each framework. There is one compiler and one backend interface. Adding JAX support must never require a JAX-specific rewrite of a CUDA kernel.

### What a researcher writes

```python
import torch

def restart_separation(a, b, c, d):
    return (torch.dot(a, c) + torch.dot(b, d)
            - torch.dot(a, d) - torch.dot(b, c)) / 2
```

The example takes four vectors. An author may instead take four groups and compute each mean over dimension zero first. The usual metric decorator registers the function. A direct Python call retains the framework's behavior. Managed measurement uses the checked route whenever the entire request qualifies. StageContext manages run resources. A new mathematical function, including one bound to saved artifacts, receives its values explicitly. A hidden context lookup could change a score without changing the recorded arguments. Keep existing recorded calling conventions readable and handle genuine context-dependent code under the legacy or native rules.

## 2. Establish what the author asked for · FE-06

Read the restricted Python source before tracing. Admit straight-line, side-effect-free expressions, immutable locals and approved helpers only. Bind the actual callable, its executable code, resolved library functions, versions, defaults, constants, closure values, shapes, types, labels and output structure. Require source correspondence to the loaded code under the pinned interpreter. Refuse speculative execution of arbitrary Python. Snapshot mutable inputs under the existing authentication rules and recheck guards on use.

Build two descriptions independently. The source parser records syntax, argument positions and actual options. The library adapter records the operations it captured. The adapter supplies a mapping between them. A separate Lean checker reconstructs meaning from the admitted source description and validates the mapping. It must account for implicit defaults, every operand occurrence, introduced operations, constants and every output. Require proved local expansions for a many-to-one or one-to-many translation. Reject unexplained operations and omissions.

| Author wrote | What can go wrong | Required check |
|---|---|---|
| `a.mean(dim=0)` | A trace reduces dimension 1 of a square array | Check the original dimension, selected members and denominator even if every entry equals 1 |
| `x - x` | A simplifier keeps zero and discards an invalid input | Retain both uses and the input's validity condition |
| A JAX mean | A reduction becomes a sum and division | Match the divisor to the original count, including shape guards and type conversions |
| Two named outputs | A mapping reorders equal values | Match field names and original positions independently of values |

**Proof obligation.** For every binding satisfying the recorded guards, acceptance implies that interpreting the admitted source and evaluating the checked request yield the same ordered mathematical results or the same specified failure. Recheck actual production decoder and checker builds with changed constants, dimensions, defaults, bindings and field names. Inspect proof axioms. Tests on a few arrays cannot establish the universal claim.

The trusted boundary includes how Python recovers the source, identifies the loaded function and observes framework dispatch. The proof begins with that restricted, bound description. It says nothing about arbitrary Python or the rounding sequence of a direct eager call. A supported formula with an inconsistent capture fails. Valid code outside the admitted subset runs once through the original library with a visible native label. A failed authentication or certificate cannot become a native success.

## 3. One GPU implementation · BE-02

Start with NVIDIA CUDA C++ compiled by `nvcc` into a fixed set of reviewed device binaries. Use explicit 32-bit limbs for the exact path. Use cuBLAS for dense matrix proposals. This gives us direct control of carries, reduction order, fusion and the buffers that remain on the device. Bind the executed binary, target architecture, compiler and flags, driver, library and math mode, chosen algorithm, launch dimensions and buffer ranges to the execution record. Disallow unmodeled arithmetic transformations. Require evidence of the code actually dispatched. For a vendor library record its build and selected algorithm separately.

Lean models the integer operations, carries, ranges, permitted reduction trees, collection denominators and rounding. A raw length-2,000 finite binary32 dot needs up to 566 signed bits in units of 2⁻²⁹⁸. Start with 18 × 32 = 576 bits. Prove a bound for each intermediate before dispatch. A difference, an accumulated group, a rational factor or a temporary carry can require a wider representation. Widen or take the exact safe alternative before executing an unsafe operation.

Compare each compiled variant with the model on adversarial inputs and multiple schedules. Record first divergent intermediate values. Neither those tests nor a binary digest constitutes a proof of generated machine code. Independent result checks remain mandatory. An unmodeled reduction order in a vendor routine disqualifies a device error bound that assumes that order.

| Optimization | Planner must supply | Backend must return |
|---|---|---|
| Common subexpression elimination | Equal operations, parameters and verified operands, every original occurrence | One computation per reusable node per authorized process, with all uses and any recomputation recorded |
| Batching | Compatible structure and shapes, independent argument identities | Permutation and inverse, ordered results, partial-batch failure tests |
| Fusion | Proved group of operations and admissible arithmetic | Actual fused launch, before/after launch counts and synchronized timings |
| Buffer reuse | Authorized lifetimes, shape, device and immutable input identity | Transfers, allocations, resident bytes, eviction and stale-buffer tests |
| Matrix multiplication | Recognized dense contraction, row and pair mappings | One logical GEMM per forced worker, checked entries, order restoration and separate normalization where requested |

Discover sharing before batching. Each switch must be independently forceable in tests. The compiler derives alternatives using general typed rules. Its legal choices are invariant under consistent renaming. The scalar and multi-output examples test whether a resident profile selects one dot or four shared dots. Each worker retains the checked derivation and actual operations. See [automatic selection](../../contracts/portable-compiler.md#rewrite-and-selection-obligations). A raw Gram entry cannot substitute for a cosine.

## 4. Reduce verification cost · CERT-01

**First implementation.** Keep both isolated executions. In the parent and independently at reload, rebuild the checked graph from the authenticated request. Start with exact integers and common denominators. Decode every distinct input once, compute each distinct group sum and norm once and check each required dot once per authorization and checker. Use the proved graph expansion to account for every occurrence. Keep the full canonical evaluator as the differential test oracle and safe recovery for uncovered cases. Never accept a result just because the workers agree.

For example, if groups A and B contain m and n binary32 rows, let S and T be the coordinate-wise sums of their integer representations in units of 2⁻¹⁴⁹. Their mean dot is exactly

```text
dot(S, T) / (m × n × 2²⁹⁸).
```

The checker can work with this numerator and denominator directly. It avoids constructing a rational for each coordinate of every repeated mean. Preserve membership, order and multiplicity. Reuse stays within one authorization and one checking process.

**Certified shortcut.** Independently enclose a dot with bounded-width arithmetic. For an integer coordinate x and block scale h = 2ᵏ with an integer k ≥ 0, write x = hq + r with q = floor(x/h) and 0 ≤ r < h. Each coordinate lies between hq and hq + h − 1. Take the minimum and maximum of the four products of each pair of endpoints, then sum the bounds exactly with proven widths. Use tighter blocks or more bits if beneficial. Preserve rational denominators. Propagate bounds through proved operations only. A denominator interval containing zero requires refinement or exact evaluation. This checker uses the authenticated values, never an unverified device interval.

Accept a proposed binary64 field only when the entire independent enclosure falls inside its rounding cell, including the correct tie boundaries, zero and overflow rules. Certify each requested sign separately. For an ambiguous cell or sign, recompute the affected dependency chain exactly. Reject a contradictory certificate or wrong final answer. Verify normalized cosine with its separate exact checker. Keep the GPU fast-path proof and actual accept/retry tests as additional obligations.

The parent still reads the inputs and may still do linear work per distinct dot. No sublinear verification claim follows. Count exact retries, interval widths, unique operations, bytes read, checker wall time and CPU time. Compare the parent and fresh reader against full canonical verification with identical proposals. Demonstrate lower checking cost on repeated workloads, including all failed shortcuts. Keep all costs in the end-to-end result.

## 5. Two performance obligations · PERF-01 through PERF-03

Freeze the benchmark manifest, machines, repetition counts, hypotheses and budgets before tuning. Give every comparison a stable ID. Record an unchanged, correct first implementation. Keep the fastest existing verified cosine service and every relevant native implementation as independent opponents through the last run.

| Timed comparison | What counts |
|---|---|
| Previous verified cosine service | Same 171 pairs, both executions, publication, verified reload and in-memory plot. Match exactly the historical setup exclusions. Also time the complete new workflow separately. |
| Native numeric computation | Same prepared data, dtype, requested fields and output destination. Include synchronization. Report kernels separately from Python dispatch. |
| Time to usable result | From the same ready inputs to all requested outputs available to the caller. Charge VIPER for required binding, dispatch, both workers and verification. Charge native code for its actual work. |
| Full study | Time source preparation through persistence, fresh reload and report. Compare against a study with the same deliverables. List any assurance difference. |

**The native target is deliberately demanding.** A speed win requires beating each eligible library independently on both computation and time to usable results. Keep timing even if native arithmetic differs. Report changed words, largest error, decision changes and precision next to the ratio. A speed comparison across different answers conveys elapsed time only. Never count native discrepancies as an automatic win. A separate study comparison cannot erase a loss to a direct call.

- Include prepared and vectorized NumPy with optimized BLAS on CPU. Include eager and compiled PyTorch and JAX on CPU and CUDA where supported, including `torch.compile` and `jax.jit`. Test an idiomatic scalar loop, vectorized expressions and the strongest applicable batched or dense baseline. Compare to each applicable contender. Include native and higher-precision controls.
- Cover cosine, squared distance, restart score, seven fields, population variance and a guarded quotient. Include one call, a small batch, dense pairs, the full repeated workload, disjoint inputs and an unseen workload. Cross ordinary data with cancellation, mixed group sizes and exact retries where defined. Report domain errors and native pass-through overhead separately.
- Use the same machine and resource budget, pinned source, inputs, output order, thread policy, data placement and cache opportunities. Report cold process and first compilation separately from warm steady state. Include host-resident and device-resident starts where supported. Synchronize before stopping a timer. Record transfers, peak memory, CPU time, device time, retries and retained evidence. Avoid precomputing answers or using a warm cache on only one side.
- Predeclare applicable combinations and structural exclusions. Standard CPU NumPy has no native CUDA comparison. Still exercise NumPy-authored VIPER on GPU and measure transfer-inclusive time against CPU NumPy separately. Missing hardware or an unrun required case stays open. A CPU fallback cannot earn a GPU win.

**Decision rule.** For each mandatory comparison, predeclare at least 32 independent paired sessions with randomized order, equal work and a fixed warm-up schedule. Count one paired observation per session. Require exactly one first-call elapsed time per cold session. Use the session median for warm latency. Record one completed group duration per group-latency session, with independent fixed-work sessions for throughput. Record total group latency and per-owner throughput separately. Retain raw samples and all ties. Require a candidate median below the baseline median, a one-sided paired sign test for a win with p ≤ 0.05/M over M frozen comparisons, and no increase in observed p95. Count ties as non-wins. Also require all correctness checks and resource budgets to pass. Choose enough sessions that the threshold is attainable. No early stopping, pooling or picking the fastest run.

Report the paired median speedup and p95 even on a miss. Use independent session summaries for inference. Also require a lower pooled individual-request median for warm latency. For throughput time equal fixed workloads to completion in separate sessions and require lower aggregate wall time as well as the paired tests. Also retain individual-request p95 for the historical service. For that service enforce its p95 on the same individual-request basis. Keep cold, warm, throughput and isolated checker results separate. A tie, regression, unresolved noise or missing comparison leaves the speed requirement open. A correct slower path may continue through engineering review. It cannot be called faster. No finite benchmark establishes speed on every future program.

## 6. Four rounds after correctness · OPT-01 through OPT-04

| Round | First question to test | Evidence |
|---|---|---|
| 1. Host | How much time goes to imports, process startup, serialization and publication? | Cold and warm profiles, bytes, process counts and complete request times |
| 2. Workload | How much work survives sharing, plan reuse and batching? | Original uses, distinct nodes, copies, occupancy of batches and cache eviction |
| 3. Device | Do fusion, resident buffers, dense dispatch or different integer widths help? | Real launch traces, exact and certified paths, memory, fallback counts and device time |
| 4. Verification | What still dominates after the first three rounds? | Parent, reload and total elapsed times with the canonical control and a fresh holdout |

Each round starts from the current best correct revision. Profile first. Allow the measured bottleneck to change the experiment and record why. Make one attributable change at a time. Retest equivalence, rejection and required resource limits. Pair against the previous best and the original baselines. Retain misses and revert regressions. A round may conclude with no retained change. The final frozen comparison uses untouched data and fresh sessions after all tuning. Preserve the first implementation and the full history of accepted and rejected experiments.

## Implementation references

- [NVIDIA compiler driver and device binary options](https://docs.nvidia.com/cuda/cuda-compiler-driver-nvcc/index.html)
- [cuBLAS numerical behavior and reproducibility](https://docs.nvidia.com/cuda/cublas/index.html)
- [JAX benchmark timing and synchronization](https://docs.jax.dev/en/latest/benchmarking.html)
