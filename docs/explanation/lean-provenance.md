# What VIPER checks when a metric runs more than once

A model fit saved 19 gene programs. Each program is a list of numbers,
one weight per gene. Suppose you want to compare every pair of programs
eight times to see whether the scores change.

There are $19 \times 18 / 2 = 171$ pairs if you compare each pair once
and skip self-comparisons. One **call** scores one pair. One **repetition**
runs all 171 calls. The [plan](../../src/viper/_diagnostic.py) lists the
calls in the order you want the answers.

VIPER runs the plan in two separate Python processes, called **workers**.
One measures the scores and the other checks them by running the same
function independently. Each worker can prepare the 19 programs once, then
call the function $8 \times 171 = 1{,}368$ times. Reusing a score in place
of a call would hide any change in the function's answer.

## Which records belong to which run?

Start with one call from the [cosine example](architecture.md). The caller
asks for `pair_9`, the similarity between programs 13 and 9. The file
stores program 13 at row 0 and program 9 at row 5. The name `pair_9` is
just the caller's label for the result.

| What you want to find | Where to look |
| --- | --- |
| The numbers the function compared | Look up the two program IDs in the input file. The IDs serve as lookup keys. Rows 0 and 5 hold `(1, 0, 0)` and `(3, 4, 0)`. |
| The file for a particular repetition | Its **origin** records the run, attempt, stage and path of the results file. Each repetition gets its own file. |
| Which worker produced an answer | The measurement and verification each get a fresh **execution ID** for that repetition, even when the same processes stay alive. |
| The result of one call | Each worker saves an **observation** with the result name, position in the plan, program IDs, rows used and outcome. For `pair_9` the score is 0.6. |

The [batch check](../../lean/Batch.lean) rejects a repeated origin or a reused
execution ID. VIPER keeps both observations and
[displays the measurement](../../lean/Occurrence.lean).

In the five-call example, `pair_9` is fifth. Its [address](../../lean/MetricAddress.lean)
combines the origin with call number 4 because counting starts at zero.
Sorting the [chart](../../src/viper/visualization.py) can put the point first.
The address still leads to call 4. The [catalog](../../src/viper/catalog.py)
also assigns call numbers before filtering or dividing results into pages.

## What each worker does before calling Python

1. The [worker](../../src/viper/_workers/diagnostic.py) checks the saved file
   against the plan. The project's loader prepares the argument objects.
   VIPER [reads the same bytes independently](../../src/viper/_entity_resolution.py)
   to check the loader's work.
2. The [signature check](../../lean/MetricSignature.lean) checks the parameter
   order and any rule about repeating an ID. The [Lean checker](../../lean/FrameCodec.lean)
   checks every program against the file. For program 9 it expects row 5,
   the gene names in file order and the exact stored weights `(3, 4, 0)`.
3. The worker closes its checker and keeps the objects it checked. Each
   time it scores `pair_9`, it passes the object for program 13 as `left`
   and the object for program 9 as `right`.

[CertifiedEntry](../../lean/CertifiedEntry.lean) establishes when checking
the table once gives the same decision as checking every call. Python must
keep the objects unchanged, pass those exact objects to the function and
isolate the workers. The [execution tests](../../tests/test_bound_measurement.py)
check which objects reach the function.

## Why the second worker changes the order

A stateless metric uses only the inputs of the current call. Imagine a faulty
metric that returns its own call count.
Two workers running repetitions A, B and C in the same order would agree
on every answer. For clarity, give each repetition just one call.

| Repetition | First worker runs A, B, C | Second worker runs B, C, A |
| --- | ---: | ---: |
| A | 1 | 3 |
| B | 2 | 1 |
| C | 3 | 2 |

The second worker moves A to the end and then puts the results back in
the caller's order. Both workers keep the original call order **within**
each repetition. VIPER compares A with A. The `bitwise` policy requires exactly the
same bits in both answers. It rejects 1 versus 3.

[`rotation_iff`](../../lean/Batch.lean) explains the limit of the test.
If both workers produce the same sequence based only on execution order,
the rotation can pass an exact comparison only when each call gives a
constant answer across repetitions. A function that depends on other hidden
state can still pass. The caller must supply a stateless metric.

## When a session can reuse a result

Use [`execute_many`](../reference/api.md#verified-diagnostic-calls) when
all eight repetitions are ready together. If they arrive one at a time,
a [session](../../src/viper/_diagnostic_session.py) with `reuse_workers=True`
lets both processes keep their own checked inputs between requests.
Every repetition still gets a new origin and two execution IDs.
[`run_append`](../../lean/Batch.lean) states when splitting the repetitions
across requests preserves the sequence of calls.

With worker reuse and the `bitwise` policy, VIPER checks every later
result against the first repetition at the same call number. This catches
a change even if both workers now agree on a different value. The returned
reference stores the first measurement's execution ID and a SHA-256 hash
of its ordered answers. Keep that reference separately from the results.

To reproduce the hash, write each 64-bit answer as eight bytes, most
significant byte first. Use the encoding of positive infinity for an
undefined result. All numerical results must be finite, so the marker is
unambiguous. The check relies on SHA-256 collision resistance.

The [reuse proofs](../../lean/Batch.lean) distinguish four shortcuts.

| Work VIPER can skip | What VIPER still checks |
| --- | --- |
| Building another observation object (`reuse_observation`) | The worker calls the metric again. The call number, field, arguments and exact answer must match, including the sign of zero. |
| Decoding a predicted message (`prediction_iff`) | The parent copies the previous reply and substitutes the new origin and execution ID. It compares every byte with the actual reply. A difference triggers normal decoding. |
| Rechecking an identical list of observations (`body_reuse_iff`) | Both execution records must belong to this request. The [verifier](../../src/viper/_verification/diagnostic.py) requires the same plan, checked file, checker and immutable observations. |
| Decoding a previously read file (`decode_reuse`) | Reload reads the files and checks their identities first. Only identical bytes can reuse the previous decoding. A fresh process performs the full check. |

The parent process that started the workers independently looks up the
program IDs in the input file when checking a new set of observations.
It checks both workers' records before comparing their answers.
[`group_compare_iff`](../../lean/Occurrence.lean) justifies grouping
repeated numerical checks after the arguments have passed. A rejected
worker reply ends the session's worker pair.

## How the cosine check works

For `pair_9`, multiply the weights for each gene and add the products.
This **dot product** is $1 \times 3 + 0 \times 4 + 0 \times 0 = 3$.
The two vector lengths are 1 and $\sqrt{3^2+4^2}=5$. Dividing 3 by
the product of the lengths gives the cosine, $3/5$. If either length
is zero, the only acceptable outcome is `zero_norm`.

A length can involve a square root that a computer would have to round.
The [cosine checker](../../lean/Portable/Cosine.lean) avoids rounding
lengths by working with the **squared** cosine. In this example it can
compare $3^2/(1 \times 25)=9/25$ with the squared boundaries around the
reported answer. It keeps the sign of the dot product separately.

For arbitrary finite 32-bit weights, Lean first counts whole steps of
size $2^{-149}$ in each weight. The common scale cancels in the cosine.
Let $D$ be the dot product of the two lists of counts and $B$ the product
of their sums of squares. The squared cosine is $D^2/B$. Lean compares
that ratio with the squared midpoints between neighboring 64-bit numbers
using integer arithmetic.

The [implementation](../../lean/Portable.lean) computes the dot product in
one pass (`dot_eq_dotLoop`). Starting at 32 comparisons, the checker can
split the work in half, then split each eligible half again. It schedules
up to four groups. `checkRanges_eq` proves the same verdict for the split
and sequential checks, including groups of odd size.

For a fixed table and pair of valid program IDs, `certified_parity` establishes
one acceptable answer. `reuse_iff` lets VIPER compare a later answer with
that verified answer for the same inputs. [`Probe.portable_sound`](../../lean/Probe.lean)
connects a successful checker reply to the data Lean decoded. Python still
has to send the correct rows and scores and run the executable named in
the plan.

## Which work belongs to the host?

Python must deliver the data from the intended run to the checker. A
successful check of a message about another run would establish a fact
about the wrong file.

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

### Case study — stage reuse from frozen declarations

Two executions of `cluster` write the same marker file. Reversing the initial
centers changes the certified assignments from `[0, 0, 1, 1]` to `[1, 1, 0, 0]`.
The downstream stage `score` can read both the marker and the assignments.
Comparing only the marker would allow an obsolete answer. Even a fresh
consumer needs a producer that issued its results in this attempt.

#### Start with the declarations

[StageProvenance.lean](../../lean/StageProvenance.lean) models each declared
metric with its owner, stage kind, presence of dependencies, array signature
and specification. Each input identifies its consumer, the consumer's kind
and an optional local source. A stored pointer addresses an earlier run.
It has no local source even if its stage name matches a current stage.

`NeedsExecution` states the rule independently of the executable decision.
A direct input binds two computation stages. The producer must declare at
least one array metric with a specification and no file dependencies.
Both endpoints must execute. The rule applies to the whole frozen plan,
including a consumer that a failed attempt never reached.

| Stage | Frozen declaration | Effect of this rule |
| --- | --- | --- |
| prepare | Produces a plain file | No restriction |
| cluster | Reads that file and declares certified k-means | Execute and retain the k-means stream |
| score | Reads a stage artifact from cluster | Execute |
| report | Reads a plain file from score | No restriction |

Other checks still govern reuse, including the stage's own reuse setting,
the computation key and the evidence for the selected run.

#### Prove the rule and the representation

- `required_sound` gives a witness in the declarations for every selected stage.
- `required_complete` selects every stage with such a witness.
- `required_rename` preserves membership under any injective renaming.
- `resultPair_correct` proves the scalar export decodes to the same endpoints.
- `native_required_iff` connects all decoded calls over the indexed declarations
  to the independent specification.

[Python](../../src/viper/evidence.py) numbers the plan from one and indexes
declared metrics by owner. The index skips unrelated rows. The [native
binding](../../src/viper/_binaries.py) passes the raw fields of each matching
row to `viper_result_pair_v2`. A zero word emits nothing. Otherwise, the upper
32 bits identify the producer and the lower 32 bits identify the consumer.
IDs are local to the call and never enter receipts. The [runner](../../src/viper/execution/_attempt.py)
uses each emitted pair for execution and retains its exact metric stream.
The [verifier](../../src/viper/verification.py) checks both frozen plans.

#### Keep the trust boundary testable

The proofs assume complete, faithful rows. They do not verify Python parsing,
enumeration, dynamic linking or the compiler. Test each of those boundaries
separately. The [regression tests](../../tests/test_metric_stage_public.py)
vary every native flag, exercise large IDs and change assignments behind
identical files. The [wheel smoke test](../../tests/wheel_smoke.py) exercises
the packaged symbol without a local compiler.

For future decisions, start with a failing example. Write a predicate over
the original facts, then prove both directions for the executable rule.
Prove any indexing and encoding optimizations preserve that predicate.
Keep a test that starts before the Python projection and checks the user's
observable result. Passing preclassified producer and consumer masks to Lean
would leave the very classification under review outside the proof.

The [Python and Lean mapping](../reference/lean-python.md) shows how
VIPER generates observation fields. Future work includes generating the
records that assign execution IDs, checking references across runs in Lean
and preserving each original call number when a benchmark combines scores.
