# Checking the proposed GPU implementation

[GPU contract](../contracts/portable-gpu.md) · [Portable metrics](portable-metrics.md) · [Testing guide](../docs/development/testing.md)

Start with a list of comparisons. The user selects comparison 9 and then
comparison 4. Both give a [restart score](../docs/explanation/portable-metrics.md)
of one third. A test that compares just the scores would pass even if the
GPU returned the answers in reverse order. Check each call number together
with its complete list of named results.

The six steps below are open. The commands specify the checks to run as
the implementations become available. The [first Lean example](#first-pair-programming-block)
defines the expected answers on the CPU. The last step measures how long
it takes to produce, verify and save the same answers on a GPU.

## Implementation order

- [ ] **[GPU-01 Define the batch result](../contracts/portable-gpu.md#gpu-01-define-the-batch-result)**.
  Prove that the checker accepts exactly the list produced by running each
  call separately. Test a single call and two calls with equal answers.
  Reject an empty group, a duplicate number, missing or extra replies,
  a swapped pair, one changed bit and a failure on the last call.
  Test squared distance and both restart requests. Add the theorem to
  [the axiom audit](../lean/VerifyAxioms.lean). Run `lake build Portable.Batch`
  in the Lean project and `make check-lean` at the repository root.
- [ ] **[GPU-02 Preserve meaning under scheduling and reuse](../contracts/portable-gpu.md#gpu-02-preserve-meaning-under-scheduling-and-reuse)**.
  Prove that splitting and reordering work, then restoring call order,
  preserves all results and failures. Prove this for reuse of any checked
  intermediate with the same inputs and computation. Test a repeated mean
  and a repeated difference, changed rows or constants, equal values at
  distinct rows, and independent workers. Split 65 calls into 32, 32 and 1.
  Test single-call tiles, a failed middle tile, missing and repeated calls
  and swapped IDs with equal scores. Run `make check-lean`.
- [ ] **[GPU-03 Select a plan independently of the device](../contracts/portable-gpu.md#gpu-03-select-a-plan-independently-of-the-device)**.
  Run `python -m pytest -q tests/test_portable_planning.py`.
  Force both proved plans for the score alone. Vary device costs and
  verify that the legal alternatives stay the same. Check all five fields
  when requested and test squared distance with the same planner.
  Reject reversed columns, a missing field and a changed multiplier.
  Try a valid calculation outside the GPU's supported range.
- [ ] **[GPU-04 Execute and reconstruct GPU proposals](../contracts/portable-gpu.md#gpu-04-execute-and-reconstruct-gpu-proposals)**.
  Run `python -m pytest -q tests/test_portable_gpu.py -rs` on a GPU.
  Compare separate GPU routines with a single routine (kernel) that
  combines them. Test one row and batches just below, at and just above
  the tile size. For a tile size of 32, use 31, 32 and 33 calls.
  Try a wrong input row, an unused slot returned as a real answer and a
  swap of equal scores between calls. Time transfers and kernels.
- [ ] **[GPU-05 Certify accelerated arithmetic](../contracts/portable-gpu.md#gpu-05-certify-accelerated-arithmetic)**.
  Run `make check-lean` and `python -m pytest -q tests/test_portable_arithmetic.py`.
  Try nearly equal terms that cancel, means with odd row counts, tiny
  nonzero values in the subnormal range, both signs of zero, exact ties
  and overflow. Force the exact calculation to run. Corrupt an integer
  carry or a rounding bound.
  Give both workers the same answer one step too high. Record the proof
  and device tests for each method separately.
- [ ] **[GPU-06 Establish parity and measure cost](../contracts/portable-gpu.md#gpu-06-establish-parity-and-measure-cost)**.
  Run `python tools/verify_portable_gpu.py` and `python tools/benchmark_portable_gpu.py`.
  Check a real GPU against exact CPU answers. Check which run owns each
  result and reload in a new process. Compare a few selected pairs with
  a full set of pairs. Include means and both restart reports. Time the
  first run and repeated runs separately, waiting for the device to finish.
  Use identical inputs and checks. Report incorrect answers, CPU retries,
  rejected attempts and skipped tests. Keep skipped cases open.

## First pair programming block

**GPU-01A** · Create `lean/Portable/Batch.lean` to define the expected
answers for a list of calls. The [existing Batch module](../lean/Batch.lean)
checks which run and execution produced a record. GPU-01B will add the
numerical checker and prove that it accepts exactly the expected answers.

In the example, `ordinal` is a call's number in the original list.
`inputs` supplies the values for that call. `evaluateCall` pairs the
original number with the [five-field report](../lean/Portable/Output.lean).
`mapM` visits the calls in the order the user selected them.

The four `#guard` checks expect calls 9 and 4 to succeed in that order,
an empty list to fail, two copies of call 9 to fail and a final call with
a missing input to fail. A single failure returns `none` for the whole list,
which prevents a partial report from reaching the caller.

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

For each host, identify the source revision, compiler, device, driver,
numerical settings, checker and kernel. Record hashes of the request,
input records and ordered results. Give the batch sizes and count the
rejections and exact recomputations. For benchmarks include
the warmup policy, repetitions, timing distribution and peak memory. Identify
which measurements include independent verification and publication.
