# GPU implementation checklist

[GPU contract](../contracts/portable-gpu.md) · [Portable metrics](portable-metrics.md) · [Testing guide](../docs/development/testing.md)

Start with a list of comparisons. The user selects comparison 9 and then
comparison 4. Both give a [restart score](../docs/explanation/portable-metrics.md)
of one third. A test that compares just the scores would pass even if the
GPU returned the answers in reverse order. Check each call number together
with its complete list of named results.

The first three steps run on the CPU. The boxes below track
implementation. The [compiler checklist](portable-compiler.md) records formal
acceptance separately. GPU-04 through GPU-06 still need the full device tests.

## Implementation order

- [x] **[GPU-01 Define the batch result](../contracts/portable-gpu.md#gpu-01-define-the-batch-result)**.
  [Batch replay](../lean/Portable/Certification/Batch.lean) checks ordered replies
  against separate calls. [15ccada](../evidence/portable-compiler/owner-acceptance/tests/15ccada/summary.json)
  passed 15 CPU cases. See the [batch tests](../tests/test_portable_batch.py).
  Prove that the checker accepts exactly the list produced by running each
  call separately. Test a single call and two calls with equal answers.
  Reject an empty group, a duplicate number, missing or extra replies,
  a swapped pair, one changed bit and a failure on the last call.
  Test squared distance and both restart requests. Check the theorem in
  [the axiom audit](../lean/VerifyAxioms.lean). Run `lake build Portable.Certification.Batch`
  in the Lean project and `make check-lean` at the repository root.
- [x] **[GPU-02 Preserve meaning under scheduling and reuse](../contracts/portable-gpu.md#gpu-02-preserve-meaning-under-scheduling-and-reuse)**.
  [Scheduling](../lean/Portable/Certification/Scheduling.lean) restores the
  original order. [Reuse](../lean/Portable/Certification/Reuse.lean) checks
  the input identity. [46ad777](../evidence/portable-compiler/owner-acceptance/tests/46ad777/summary.json)
  passed 14 CPU cases. Both steps have [recorded acceptance](../evidence/portable-compiler/owner-acceptance/README.md).
  Prove that splitting and reordering work, then restoring call order,
  preserves all results and failures. Prove this for reuse of any checked
  intermediate with the same inputs and computation. Test a repeated mean
  and a repeated difference, changed rows or constants, equal values at
  distinct rows, and independent workers. Split 65 calls into 32, 32 and 1.
  Test single-call tiles, a failed middle tile, missing and repeated calls
  and swapped IDs with equal scores. Run `make check-lean`.
- [x] **[GPU-03 Select a plan independently of the device](../contracts/portable-gpu.md#gpu-03-select-a-plan-independently-of-the-device)**.
  [Planning](../lean/Portable/Certification/Planning.lean) selects among valid
  alternatives. [Independent replay](../lean/Portable/Certification/PlanReplay.lean)
  checks the costs and winner. The [CPU gate at 89bc0527](../evidence/portable-compiler/W1-PB-06/cpu-89bc0527/README.md)
  passed all 11 steps. The formal review remains open.
  Run `python -m pytest -q tests/test_portable_planning.py`.
  Force both proved plans for the score alone. Vary device costs and
  verify that the legal alternatives stay the same. Check all five fields
  when requested and test squared distance with the same planner.
  Reject reversed columns, a missing field and a changed multiplier.
  Try a valid calculation outside the GPU's supported range.
- [ ] **[GPU-04 Execute and reconstruct GPU proposals](../contracts/portable-gpu.md#gpu-04-execute-and-reconstruct-gpu-proposals)**.
  Extend the [device checks](../tests/test_portable_device_bounds.py) on a GPU.
  Compare separate GPU routines with a single routine (kernel) that
  combines them. Test one row and batches just below, at and just above
  the tile size. For a tile size of 32, use 31, 32 and 33 calls.
  Try a wrong input row, an unused slot returned as a real answer and a
  swap of equal scores between calls. Time transfers and kernels.
- [ ] **[GPU-05 Certify accelerated arithmetic](../contracts/portable-gpu.md#gpu-05-certify-accelerated-arithmetic)**.
  Run `make check-lean` and the [refinement tests](../tests/test_portable_adaptive_precision.py).
  Try nearly equal terms that cancel, means with odd row counts, tiny
  nonzero values in the subnormal range, both signs of zero, exact ties
  and overflow. Force the exact calculation to run. Corrupt an integer
  carry or a rounding bound.
  Give both workers the same answer one step too high. Record the proof
  and device tests for each method separately.
- [ ] **[GPU-06 Establish parity and measure cost](../contracts/portable-gpu.md#gpu-06-establish-parity-and-measure-cost)**.
  Extend the [device verification run](../tools/verify_device_bounds.py) to the full benchmark.
  Check a real GPU against exact CPU answers. Check which run owns each
  result and reload in a new process. Compare a few selected pairs with
  a full set of pairs. Include means and both restart reports. Time the
  first run and repeated runs separately, waiting for the device to finish.
  Use identical inputs and checks. Report incorrect answers, CPU retries,
  rejected attempts and skipped tests. Keep skipped cases open.

## Evidence

The [CPU regression log](../evidence/lean-ontology/cpu-tests.csv) records
8 batch, 14 scheduling, 20 reuse and 19 planning cases passing. The
[original CPU checks](../evidence/portable-compiler/owner-acceptance/tests/verify.sh)
include the Lean replay and axiom audit.

- [x] [L4 prototype](../evidence/portable-compiler/W1-PB-08/20261217-ce339f5d/verification.md)
  matched the exact CPU result bit for bit on 270 GPU-assisted distance and
  variance results. Managed dispatch, device integer retries, fresh-process
  replay and end-to-end timings remain open under GPU-04 through GPU-06.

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
