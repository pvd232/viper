# What VIPER checks when a metric runs more than once

Suppose a run compares 171 pairs of vectors. You want to repeat that
calculation eight times. VIPER can read and check the input file once per
worker. Each of the two workers still calls the metric $8 \times 171 = 1{,}368$ times.
Reusing the file saves setup time. Calling the function again lets VIPER
catch answers that change between runs.

The [API guide](../reference/api.md#verified-diagnostic-calls) shows how
to run the group. The [architecture guide](architecture.md) follows one
pair of vectors through the checks below.

## Which records belong to which run?

Each repetition needs its own destination file. VIPER calls the record
that specifies the run, attempt, stage and file the **origin**. It
identifies the owner of the results. For that origin VIPER assigns one
execution ID to the process taking the measurement and a different ID to
the process checking it. The [batch check](../../lean/Batch.lean) rejects
a repeated origin or any execution ID used twice.

An **observation** records one call. It includes the name of the result
and the call's position in the plan, starting at zero. For each argument
it records the requested key and the row the worker used. VIPER keeps both
workers' observations. When a reader asks for the measured score, VIPER
[selects the first worker's observation](../../lean/Occurrence.lean).

A [measurement address](../../lean/MetricAddress.lean) stores the original
file location and call number. Suppose a reader selects call 17 and places
it first on a [chart](../../src/viper/visualization.py). Its address still
says 17. The [catalog](../../src/viper/catalog.py) assigns these numbers
before it filters or splits a result list into pages.

## What each worker does before calling Python

1. The [worker](../../src/viper/_workers/diagnostic.py) checks that the file
   matches the file named in the plan. It reads the vector IDs, column names
   and weights, and checks the rows returned by the Python loader.
2. The [Lean program](../../lean/FrameCodec.lean) checks the data sent by
   that worker. For example, if key 13 names the first row, the argument
   for key 13 must carry the weights from row 0 in the original column order.
   The [signature check](../../lean/MetricSignature.lean) also enforces the
   function's argument order and any rules about repeating a key.
3. The worker keeps the checked Python objects, closes its checker and
   calls the metric with those objects. [CertifiedEntry](../../lean/CertifiedEntry.lean)
   states when using the prepared arguments gives the same decision as
   checking the arguments for each call.

The proof assumes the worker actually passes the objects it checked.
Python must keep the objects immutable and the two processes isolated.
The [execution tests](../../tests/test_bound_measurement.py) exercise those
assumptions with the compiled checker.

## Why the second worker changes the order

Suppose a function returns a counter that goes up each time the function
runs. Two workers running the same calls in lockstep could agree on every
wrong answer. Here is what happens with one call per repetition.

| Repetition | First worker runs A, B, C | Second worker runs B, C, A |
| --- | ---: | ---: |
| A | 1 | 3 |
| B | 2 | 1 |
| C | 3 | 2 |

The second worker moves A to the end and then puts the results back in
the caller's order. Both workers keep the original call order **within**
each repetition. VIPER compares A with A. The bitwise check fails on
1 versus 3.

[`rotation_iff`](../../lean/Batch.lean) explains the limit of the test.
If both workers produce the same sequence based only on execution order,
the rotation can pass an exact comparison only when each call gives a
constant answer across repetitions. A function that depends on other hidden
state can still pass. The caller must supply a stateless metric.

## When a session can reuse a result

A [session](../../src/viper/_diagnostic_session.py) keeps the same plan
and inputs for successive groups. With `reuse_workers=True` each worker
keeps its own prepared objects. Later requests supply fresh origins and
execution IDs. [`run_append`](../../lean/Batch.lean) shows when splitting
a sequence of repetitions across requests preserves the sequence of calls.

With the `bitwise` policy, VIPER also checks every later result against the
first result at the same call number. The saved reference includes the first
execution ID and a SHA-256 digest of the first results. For that digest
VIPER writes each 64-bit value as eight bytes in big-endian order. It uses
positive infinity as a marker for an undefined result because ordinary
measurements must be finite. The check relies on SHA-256 collision resistance.

The [reuse proofs](../../lean/Batch.lean) distinguish four shortcuts.

| Work VIPER can skip | What VIPER still checks |
| --- | --- |
| Building another observation object (`reuse_observation`) | The worker calls the metric again. The call number, field, arguments and exact answer must match, including the sign of zero. |
| Decoding a predicted message (`prediction_iff`) | The parent inserts the current origin and execution ID into the prediction. It compares every byte with the actual reply. A difference triggers normal decoding. |
| Rechecking an identical list of observations (`body_reuse_iff`) | Both execution records must belong to this request. The [verifier](../../src/viper/_verification/diagnostic.py) requires the same plan, checked file, checker and immutable observations. |
| Decoding a previously read file (`decode_reuse`) | Reload reads the files and checks their identities first. Only identical bytes can reuse the previous decoding. A fresh process performs the full check. |

The parent reconstructs the row for each argument from the file's ID column.
It checks both workers' records before comparing their answers.
[`group_compare_iff`](../../lean/Occurrence.lean) justifies grouping
repeated numerical checks after the arguments have passed. A rejected
worker reply ends the session's worker pair.

## How the cosine check works

For two nonzero vectors, cosine is the dot product divided by the product
of the two lengths. The [cosine checker](../../lean/Portable/Cosine.lean)
writes each 32-bit input as an integer times $2^{-149}$. The common scale
cancels in the ratio.

Let $D$ be the dot product of those integers and $B$ the product of the
two sums of squares. Then $D^2/B$ is the squared cosine. Lean compares it
with squared halfway points between neighboring 64-bit numbers and uses
the sign of $D$ for the result. Squaring lets Lean check the magnitude
using integers even when a vector's length involves an irrational square
root. A zero length requires the reason `zero_norm`.

The [implementation](../../lean/Portable.lean) computes the dot product in
one pass (`dot_eq_dotLoop`). Starting at 32 comparisons, the checker can
split the work in half, then split each eligible half again. It schedules
up to four groups. `checkRanges_eq` proves the same verdict for the split
and sequential checks, including groups of odd size.

For a fixed table and pair of valid keys, `certified_parity` establishes
one acceptable answer. `reuse_iff` lets VIPER compare a later answer with
that verified answer for the same inputs. [`Probe.portable_sound`](../../lean/Probe.lean)
connects a successful checker reply to the data Lean decoded. Python still
has to send the correct rows and scores and run the executable named in
the plan.

## Which work belongs to the host?

The [text reader](../../lean/Wire.lean) accepts arrays, unsigned decimal
integers, Unicode strings and `null`. It reads one complete value per
channel and allows up to eight nested values along a path. This small
grammar keeps the Lean compiler's JSON parser out of the executable.
[Transport tests](../../tests/test_probe_session.py) exercise the reader.
Binary messages use the [packed decoder](../../lean/FrameCodec.lean).

For a result that comes from an earlier stage, [StageProvenance](../../lean/StageProvenance.lean)
checks that the producer finished earlier in the same attempt and wrote
the requested output. The list of recorded calls must cover completed
computations in order and may include the next computation in progress.
[Python](../../src/viper/_verification/attempt.py) checks the stored files
and references to earlier runs. [Tests](../../tests/test_stage_provenance.py)
compare Python and Lean on concrete histories.

The [Python and Lean mapping](../reference/lean-python.md) shows how
VIPER generates observation fields. Future work includes generating the
records that assign execution IDs, checking references across runs in Lean
and preserving each original call number when a benchmark combines scores.
