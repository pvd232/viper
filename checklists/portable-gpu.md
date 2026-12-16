# GPU execution checklist

[Contract](../contracts/portable-gpu.md) · [Portable metrics](portable-metrics.md) · [Testing guide](../docs/development/testing.md)

**Goal** · Reproduce every authorized CPU report on an identified GPU and
measure the cost of independent verification. No GPU backend is qualified yet.
Keep PM-07 authoring device independent. The first two steps can use typed
Lean requests while PM-07 and PM-08 proceed.

## Implementation order

Each item links to its owner, prerequisites and acceptance rule. The commands
below are the intended checks for each implementation. Planned modules, tests
and tools become runnable as the corresponding changes land.

- [ ] **[GPU-01 · Batch semantics](../contracts/portable-gpu.md#gpu-01-define-the-batch-result)**.
  Define the [ordered reference](#first-pair-programming-block) and prove
  checker acceptance equivalent to that reference. Accept a singleton and
  identical values at distinct positions in unsorted order. Reject an empty
  group, duplicate positions, omitted or extra replies, swapped ordinals,
  a one-bit error and a failed final call. Include both restart requests
  and squared distance. Audit the theorem in [VerifyAxioms.lean](../lean/VerifyAxioms.lean).
  Run `lake build Portable.Batch` from the Lean project, then `make check-lean`
  from the repository root.
- [ ] **[GPU-02 · Scheduling and reuse](../contracts/portable-gpu.md#gpu-02-preserve-meaning-under-scheduling-and-reuse)**.
  Prove equivalence for a split and a validated permutation, then for shared
  intermediates. Exercise singleton and uneven tiles, a failed middle tile,
  swapped indices with equal scores, overlapping and omitted work, and a
  changed collection member. Replay and audit with `make check-lean`.
- [ ] **[GPU-03 · Planner](../contracts/portable-gpu.md#gpu-03-select-a-plan-independently-of-the-device)**.
  Run `python -m pytest -q tests/test_portable_planning.py`.
  Check the one-dot score, five-field report and squared distance against
  the same decoded requests. Reject reordered axes, missing fields and
  a changed rational scale. Exercise a valid request unsupported by the device.
- [ ] **[GPU-04 · Device execution](../contracts/portable-gpu.md#gpu-04-execute-and-reconstruct-gpu-proposals)**.
  Run `python -m pytest -q tests/test_portable_gpu.py -rs` on a GPU. Compare
  fused and unfused proposals for one row and for batches just below, at
  and above a tile boundary. Corrupt a gather index, return a padded row
  and swap equal-valued replies. Record transfer and kernel timings.
- [ ] **[GPU-05 · Arithmetic certification](../contracts/portable-gpu.md#gpu-05-certify-accelerated-arithmetic)**.
  Run `make check-lean` and `python -m pytest -q tests/test_portable_arithmetic.py`.
  Try cancellation, odd collection sizes, subnormals, both zero signs,
  halfway ties and overflow. Force exact fallback. Tamper with a carry or
  bound and test two workers proposing the same wrong adjacent word.
  Record separately which candidate paths have proofs and device evidence.
- [ ] **[GPU-06 · Parity and cost](../contracts/portable-gpu.md#gpu-06-establish-parity-and-measure-cost)**.
  Run `python tools/verify_portable_gpu.py` and `python tools/benchmark_portable_gpu.py`.
  Require a real device run, exact CPU comparison, owner checks and fresh-process
  reload. Include sparse comparisons, dense pairs, collection means and both
  output shapes. Report cold and warm timings with synchronized device work,
  identical inputs and matching verification obligations. Include misses,
  fallbacks and rejected attempts. Skips leave the relevant coverage open.

## First pair programming block

**GPU-01A** · The proposed file is `lean/Portable/Batch.lean`. Keep the existing
[diagnostic authorization module](../lean/Batch.lean) separate. This block defines
the reference calculation. The acceptance proof and checker follow in GPU-01B.

The first two calls deliberately share the [one-third example](../lean/Portable/Output.lean).
Their original ordinals are 9 and 4. A backend that sorts them or discards a
duplicate value would change the requested result.

```lean
import Portable.Output

/-!
# Batched portable metrics

A batch applies one request to several sets of inputs.
The reference result keeps the caller's order, even if a device
later processes the calls in a different order.
-/

namespace Portable.Batch

open Portable.Exact
open Portable.Optimization (Request)
open Portable.Output (Report canonical)

/-- One occurrence of the request in the original workload. -/
structure Call where
  /-- Original position before grouping calls for execution. -/
  ordinal : Nat
  /-- The input vectors and collection members for this occurrence. -/
  inputs : List Binding

/-- Keep the original position beside the complete numerical report. -/
abbrev Reply := Nat × Report

/-- Evaluate one call using the exact semantics from PM-06. -/
private def evaluateCall (request : Request) (call : Call) : Option Reply := do
  let report ← canonical request call.inputs
  return (call.ordinal, report)

/-- Reject an empty batch, repeated positions or any failed calculation. -/
def reference (request : Request) (calls : List Call) : Option (List Reply) := do
  guard (calls ≠ [])
  guard (calls.map Call.ordinal).Nodup
  calls.mapM (evaluateCall request)

open Portable.Output.Example

-- Identical vectors can belong to distinct calls. Keep both in input order.
private def first : Call := { ordinal := 9, inputs := inputs }
private def second : Call := { ordinal := 4, inputs := inputs }

#guard reference request [first, second] ==
  some [(9, expected), (4, expected)]

#guard (reference request []).isNone
#guard (reference request [first, first]).isNone

-- A valid prefix must not escape when the final call is incomplete.
private def incomplete : Call := { ordinal := 7, inputs := inputs.dropLast }

#guard (reference request [first, incomplete]).isNone

end Portable.Batch
```

Build with `lake build Portable.Batch` from the Lean project. Stop at the
first error. All four guards must pass. Register the new source in the
[component index](../docs/reference/component-index.md) when adding the file.
Once the module is tracked, replace this draft with a link to the source.

## Evidence

Use focused commits such as `[GPU-01]`. For each completed step append the
tested commit, command, result and link below its item. Keep small manifests
under `evidence/portable-gpu/<step>/<run-id>/`. A new run gets a new ID.
Keep large outputs in versioned storage and link their digests.

For each host record the source, compiler, device, driver, numerical options,
checker and kernel identities, request and binding digests, batch sizes,
ordered report digest, rejection and fallback counts. For benchmarks include
the warmup policy, repetitions, timing distribution and peak memory. Identify
which measurements include independent verification and publication.
