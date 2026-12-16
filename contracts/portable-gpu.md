# Running portable metrics on a GPU

`execution_mode = "relaxed"`

**Proposed extension** · [Checklist](../checklists/portable-gpu.md) · [Metric requirements](portable-metrics.md) · [Worked example](../docs/explanation/architecture.md#7-batched-gpu-execution-proposed)

## Guarantee

Suppose a user selects two comparisons from a longer list and asks for
comparison 9 first, then comparison 4. Each comparison is one **call**
to the [restart formula](../docs/explanation/portable-metrics.md). Both
calls give one third. The numbers alone would hide a swap.

A GPU may finish call 4 first. VIPER must return call 9 first, with the
answer calculated from its own rows. If either call fails, reject the
whole group. A correct answer for call 9 alone would be incomplete.

The proposal covers one GPU and formulas built from operations on exact
fractions. Users choose the formula. VIPER chooses where to run it and
how to divide the work. For each requested result, every supported device
must match the name, position and 64-bit floating-point representation
from Lean's exact calculation, even if the GPU adds the numbers in a
different order.

Qualify each device only for the operations and input ranges tested on
it. Keep the existing [cosine checker](../lean/Portable/Cosine.lean)
and its rule for zero vectors separate.

## GPU-01 Define the batch result

**Owner** · VIPER's proposed `Portable.Batch` module. **Requires** · PM-01 through PM-06.

A **batch** is a nonempty list of calls to the same formula. Each
call's **ordinal** records its position in the original list. Preserve
the order of the user's selection. For the example, the two replies
must carry ordinals `[9, 4]`. Gaps are allowed. Duplicate ordinals fail.

All calls in a batch must agree on the formula, constants, ordered
column names and requested fields. For example, a call asking for
`separation` alone belongs in a different batch from a call asking for
the four products too. If a formula averages rows 4, 9 and 12, every
call must request those same positions in its own input table. These
positions identify rows **within a call**. The ordinal identifies the
call itself.

For each call, run [`Portable.Output.canonical`](../lean/Portable/Output.lean)
on its own inputs. Pair the call number with the full result. If any input
is invalid, any calculation fails or any field overflows, reject the batch.
Prove the checker accepts exactly that list of answers, in order and at its
original length. [Execution records](../lean/Batch.lean) and PM-08 establish
which run and input file each call belongs to.

## GPU-02 Preserve meaning under scheduling and reuse

**Owner** · VIPER's batch and [plan proofs](../lean/Portable/Optimization.lean). **Requires** · GPU-01.

Divide 65 calls into groups of up to 32. Each group, called a **tile**,
goes to one unit of GPU work. The first two tiles have 32 calls each.
The last has one. If the GPU routine fills the other 31 spaces with
zeros, discard those spaces when assembling the results.

Prove that the tiles cover each call exactly once. Return each answer to
the caller's original position and prove the result equals GPU-01. Reject
the entire batch if any tile fails.

A worker may reuse any intermediate result when it has checked that both
calls require the same computation on the same immutable inputs. Check the
source file, row identities, column order, values, operations and constants.
Prove that reuse preserves every requested field, each input's position and
multiplicity, and every rejection. Each worker must check its own inputs
and compute its own results. Keep separate execution records for each owner.

For example, two calls may use the same mean. If rows 4, 9 and 12 contain
1, 1 and 0, both ones count. Computing the mean once still gives $2/3$.
Dropping row 9 because it matches row 4 would give $1/2$.

## GPU-03 Select a plan independently of the device

**Owner** · VIPER's proposed planner. **Requires** · GPU-02 and the PM-07 reader.

Keep the original formula and record which call each piece of work serves.
Define the valid calculations and prove their equivalence independently of
the device. The planner may use device costs to choose among those proved
alternatives, group calls, arrange memory, select kernels and schedule work.

For example, when the user asks only for restart separation, the planner
may choose the [one-dot calculation](../docs/explanation/portable-metrics.md#why-the-requested-fields-change-the-calculation)
or the original four products. If the user also requests the four products,
return all four and the score. Compute the score from exact quantities
before rounding each field once. Apply the same planning rules to squared
distance and other supported formulas.

Reject malformed requests before selecting a device. Check which fields
the caller wants, where each vector comes from and how its columns are
ordered. For a valid operation outside the device's supported range,
calculate exactly on the CPU or report that the device lacks support.

## GPU-04 Execute and reconstruct GPU proposals

**Owner** · VIPER's proposed GPU executor and the host code that reads its results. **Requires** · GPU-03.

Copy the selected rows into the requested order. For a dot product, multiply
corresponding entries and sum them within each row. Compare running those
steps separately with a single GPU routine, called a **kernel**, that combines
them. Test a mean over each group of rows, including groups of unequal size.

With 19 vectors there are $19 \times 18 / 2 = 171$ pairs after skipping
self-comparisons and counting each pair once. When the user asks
for all of them, try computing the full table of dot products. When the user
asks for a few, try computing just those pairs. Measure both and return only
the requested pairs, in order.

Initially check each GPU answer with the existing [exact verifier](../lean/Portable/Output.lean).
If a GPU result rounds incorrectly, record the error, discard that answer
and recalculate it exactly. Reject malformed messages, replies for the wrong calls
and device failures. Keep those failures distinct from a rounding error.

## GPU-05 Certify accelerated arithmetic

**Owner** · VIPER's [numerical library](../lean/Portable/) and device tests. **Requires** · GPU-04 for device tests. Arithmetic experiments can start after GPU-01.

The current verifier repeats the exact calculation. That can erase the
time saved on the GPU. Compare two ways to check an answer with less work.
Each must give the same answer as running every call separately in GPU-01.

| Technique | What to prove | When to use exact evaluation |
| --- | --- | --- |
| Add integer products | Count each input in [steps of 2⁻¹⁴⁹](../lean/Portable/Binary32.lean). Prove there is room for every product, carry and partial sum in every permitted order. Keep the denominators from means and scale factors. | Switch before starting if an intermediate result might exceed the available bits. |
| Bound the rounding error | Independently check an interval that contains the exact answer for the operations the GPU actually executed. Every point in the interval, including both ends, must [round to the same bits](../lean/Portable/Rounding.lean), including ties and signed zero. | Recompute if the interval permits two rounded answers. Reject false evidence. |

An implementation needs a checked calculation for each answer or a proof
that the running code implements the arithmetic model. Keep exact checking
until one of those conditions holds. Require independent verification of
any error estimate supplied by the GPU. Round each requested field once.

## GPU-06 Establish parity and measure cost

**Owner** · VIPER's verification and benchmark tools. **Requires** · GPU-05 and PM-08 for saving and reloading results.

Run the same formulas with the same input bits on the exact CPU calculation
and on every GPU configuration under consideration. Require zero differences
in verified bits, field order, call identity or decisions to reject. Count
wrong GPU answers, uncertain rounding and exact recomputations separately.
Record how much work the GPU actually performed. A run that sends every call
to the CPU establishes only CPU behavior.

Time the GPU calculation alone and the full run from reading the file to
publishing the checked results. Include both workers, transfers, checking
and recomputation. Report where the GPU saves time and where it costs more.
BAMI keeps the private data and interprets its 1,978 comparisons. VIPER
maintains the reusable tests and benchmarks.
