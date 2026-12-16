# GPU execution of portable metrics

`execution_mode = "relaxed"`

**Proposed extension** · [Checklist](../checklists/portable-gpu.md) · [Numerical contract](portable-metrics.md) · [Architecture](../docs/explanation/architecture.md#7-batched-gpu-execution-proposed)

## Guarantee

Changing the device, tile size, grouping or reduction order must preserve the
complete ordered report of every authorized call. For each requested field,
require the same name, position and binary64 bits as the exact evaluation.
A failure cannot become a number, an undefined reason or a shorter batch.

Authors describe expressions. Device choice, tensor layout, precision,
workspace and scheduling belong to the execution plan. The first target is
the rational expression language on a single GPU. The existing cosine policy
and its zero-norm rule remain separate. A backend earns support only for the
operations, input ranges and environments covered by its evidence.

## GPU-01 Define the batch result

**Owner** · VIPER, proposed `Portable.Batch` in [the numerical library](../lean/Portable/). **Depends on** · [PM-01 through PM-06](portable-metrics.md).

Start with one [request](../lean/Portable/Optimization.lean) and a nonempty
ordered list of calls. Each call has a distinct original ordinal and its own
bindings. Ordinals may be sparse. The input list determines reply order.
Every call uses the same expression, including axes, expected collection
positions, exact constants and requested fields. Partition different
requests before applying this rule.

For each call, pair its ordinal with the result of
[`Portable.Output.canonical`](../lean/Portable/Output.lean) on its own inputs.
Keep equal-valued occurrences separate. If admission, evaluation or encoding
fails anywhere, reject the whole batch. Require a proof that a batch checker
accepts exactly this sequence, including its length. The ordinal identifies
a position within the workload. [Authorization](../lean/Batch.lean) and PM-08
must establish who owns that position and which source rows belong there.

## GPU-02 Preserve meaning under scheduling and reuse

**Owner** · VIPER, batch proofs and [plan semantics](../lean/Portable/Optimization.lean). **Depends on** · GPU-01.

Prove that splitting, reordering work and restoring the original positions
preserves the batch result. Validate the schedule against the original
calls. Require complete coverage, no overlapping assignments and no
padding in the report. A failed tile invalidates the group.

A worker may reuse a checked intermediate only under the same immutable
input interpretation and computation. For a mean, preserve the exact member
identities, positions and multiplicities. Do not share worker decisions or
merge authorization records. Reuse must preserve rejection as well as every
successful field.

## GPU-03 Select a plan independently of the device

**Owner** · VIPER, proposed portable planner. **Depends on** · GPU-02 and PM-07 for the decoded request.

Carry the original request and the mapping from planned work to calls.
A score-only restart may use the proved one-dot rewrite. A detailed restart
must retain all four components and compute the score from exact intermediates.
Use the same operation dispatch for squared distance. Validate the output
schema, axis order and binding layout before dispatch. Route unsupported
device work to exact execution or report an unsupported plan explicitly.
Reject malformed requests before backend selection.

## GPU-04 Execute and reconstruct GPU proposals

**Owner** · VIPER, proposed GPU executor and host adapter. **Depends on** · GPU-03.

Start with aligned gathers, elementwise operations and row reductions.
Compare a fused implementation with the unfused operations. Exercise a
partial final tile and a segmented mean. When many pairs share a vector
bank, compare sparse pair selection with a dense matrix of products.
Keep the authorized row and pair order through gathering and reconstruction.

A device returns proposals. Initially use the existing
[exact verifier](../lean/Portable/Output.lean) on every call. If an ordinary
floating-point proposal misses the canonical result, discard it and compute
the exact result. Record the miss. A malformed response, wrong identity or
device failure must fail that attempt explicitly.

## GPU-05 Certify accelerated arithmetic

**Owner** · VIPER, [numerical proofs](../lean/Portable/) and backend correspondence checks. **Depends on** · GPU-04 for device validation. Arithmetic prototypes may begin after GPU-01.

Compare two ways to reduce verification cost. Qualify each enabled path
independently against the same canonical result.

| Candidate | Required evidence | When it cannot decide |
| --- | --- | --- |
| Exact integer accumulation | Derive product and partial-sum widths from [binary32 units](../lean/Portable/Binary32.lean), dimension and scales. Prove signed carries, denominator handling and overflow bounds for every permitted reduction order. | Route unsupported ranges to exact evaluation before accumulation. |
| Certified enclosure | Independently establish an interval containing the exact result under the actual kernel operations and rounding modes. Prove the entire interval selects one [binary64 outcome](../lean/Portable/Rounding.lean), including midpoint ownership and signed zero. | Recompute exactly if the bound is inconclusive. Reject invalid evidence. |

Never trust a device's self-reported error bound. An abstract arithmetic
proof must be connected to the executed code by a checked witness or an
established implementation correspondence. Retain exact verification wherever
that connection is missing. Round each requested output once. The scalar
score cannot be derived from already rounded component fields.

## GPU-06 Establish parity and measure cost

**Owner** · VIPER, backend verification and benchmarks. **Depends on** · GPU-05 and PM-08 for publication and independent reload.

Replay the same frozen inputs on the exact CPU reference and each candidate
GPU configuration. Require zero bit, field, occurrence or rejection
mismatches in the verified results. Retain the counts of wrong proposals,
inconclusive certificates and exact fallbacks separately. Demonstrate actual
device execution. A CPU-only fallback run cannot establish GPU support.

Measure both kernel time and end-to-end time including independent workers,
transfer, verification, fallback and publication. Report the workload range
where a speedup is observed, if any. Correctness and speed are separate
claims. BAMI owns its private 1,978-comparison replay and scientific
interpretation. VIPER owns reusable fixtures and the verification procedure.
