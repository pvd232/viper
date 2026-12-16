# A Lean core for VIPER

The [architecture specification](architecture.md) explains how the
checker, generated models and Python runtime work together. This page
details the evidence needed to reuse work across calls.

## What runs today

A [diagnostic plan](../reference/api.md#verified-diagnostic-calls) fixes
one source, loader, checker, metric, runtime, numerical policy and ordered
set of calls. A group adds a finite list of distinct owners. For example,
eight repetitions of 171 comparisons require two worker initializations.
Each worker still makes 1,368 metric calls. Each owner receives a separate
file, a measurement ID and an independent verification ID.

| Decision | Formal result | Runtime obligation |
|---|---|---|
| Which values may enter a metric? | [FrameCodec](../../lean/FrameCodec.lean) connects the packed bytes to ER-01. [CertifiedEntry](../../lean/CertifiedEntry.lean) and [MetricSignature](../../lean/MetricSignature.lean) establish entry for each allowed assignment. | Each [worker](../../src/viper/_workers/diagnostic.py) authenticates the input, checks the complete bank and all distinct assignments, then closes its checker before calling the metric. |
| Which work can repeat cheaply? | [Batch.reuse_eq](../../lean/Batch.lean) preserves ordered entries and execution IDs with fixed inputs. The modeled score may depend on the authorization and ordinal. | Reuse immutable arguments within a worker. Isolate the two processes. Run every occurrence and reject runtime drift. The metric must obey its stateless declaration. |
| When may a group be published? | [Batch.accept_iff](../../lean/Batch.lean) requires unique owners and execution IDs, ordered reports and valid outcomes. [group_compare_iff](../../lean/Occurrence.lean) permits one comparison per distinct observed triple after the binding checks. | The [verifier](../../src/viper/_verification/diagnostic.py) reconstructs every role, key and row independently. It keeps the binding with each pair of results before comparing. Every record must pass before the first write. |
| Which score supports a field? | [project_iff](../../lean/Occurrence.lean) identifies the original observation. [MetricAddress](../../lean/MetricAddress.lean) preserves its address through selection and reordering. | The [catalog](../../src/viper/catalog.py) numbers records before filtering and pagination. The [plot](../../src/viper/visualization.py) projects reloaded observations. Keep the verified file reference alongside the address. |
| Which stage can supply an artifact? | [StageProvenance](../../lean/StageProvenance.lean) requires an ordered prefix and an earlier producer with the exact stage reference and output. The invocation list covers executed computations in order, plus at most the next in-flight computation. | The [attempt verifier](../../src/viper/_verification/attempt.py) checks authenticated records. [Correspondence tests](../../tests/test_stage_provenance.py) exercise the Python and Lean decisions. Python owns storage, prior-run pointers and payload checks. |

The Lean declarations describe decisions over decoded values. Python still
owns process execution, truthful observation, file authentication and display.
A first successful comparison gives evidence for that occurrence. An
arithmetic replacement needs an equivalence argument or a per-result
reference check. Logging the environment alone cannot fix reduction order.

## Checker startup

The [wire reader](../../lean/Wire.lean) uses Lean's standard parser
combinators. It consumes one complete value per text channel. Arrays,
unsigned decimal integers, Unicode scalar strings and null cover the
signature, numerical comparison and missing-key messages. A path may
visit eight values including its leaf. The deepest fit observation
needs six. Packed frames still go through the proved binary decoder.

Importing even the compiler's JSON parser makes Lean initialize the
compiler in the standalone executable. Restricting the grammar keeps
that dependency out of the checker. The text parser is tested against
real frames and remains part of the trusted boundary. Its output feeds
the existing typed predicates. Pin the digest of the chosen build in
the plan. A previously pinned binary cannot be silently substituted.

## Check for hidden metric state

Suppose two processes both return a call counter. Running them in the
same order can give identical answers for every owner. The verification
worker runs the first owner last and returns whole executions to caller
order before comparison. Calls within each owner retain their frozen order.

[restore_order and rotation_iff](../../lean/Batch.lean) show why this works.
A pure function of the owner produces the same report after reordering.
For two workers with identical position-dependent histories, exact agreement
after a one-step rotation requires a constant outcome across owners at each
ordinal. This detects such counters in the bitwise profile. Other effects
can still escape detection. Attribution continues to allow different values.

## Successive requests

[Batch.run_append](../../lean/Batch.lean) shows that, for a fixed prepared plan
and a valid concatenated history of owners, splitting the history between
calls preserves the execution sequence. Each process keeps its own prepared
inputs. [The parent](../../src/viper/_diagnostic_session.py) requires distinct
owners and execution tokens throughout the session. The worker's first
request fixes the plan and purpose. Only authorizations can follow.

For the bitwise policy, `Batch.anchored_iff` combines pairwise agreement
with the first sweep's result at every ordinal. Replay checks the digest
kept in the trusted reference. Its input uses the original eight-byte words
in big-endian order. Positive infinity encodes undefinedness because measured
values are finite. As with file identities, digest binding assumes SHA-256
collision resistance. The theorem concerns exact values.

### Reusing evidence

The [session theorems](../../lean/Batch.lean) distinguish the changing
authorization from the ordered list of observations.

* `reuse_observation` preserves the ordinal, field, ordered bindings and
  exact outcome word. A worker always invokes the metric first. It can
  share the immutable observation when all four match, including zero signs.
* `prediction_iff` requires a round trip for the predicted message. The
  parent supplies the current owner and execution token, then compares the
  entire encoded prediction with each real worker reply. A mismatch runs
  the normal decoder and checks the actual evidence.
* `body_reuse_iff` preserves the decision for two identical observation
  lists under a fixed plan, authenticated source and checker. The
  [verifier](../../src/viper/_verification/diagnostic.py) checks every
  envelope independently and requires the identical frozen tuples for this
  shortcut. Changed tuples go through binding and outcome verification.
* `decode_reuse` permits sharing a previous decode for byte-identical input.
  Reload reads the authorization and measurement files and verifies the
  content identity before consulting the most recent published group.
  Independent readers use the full decoder and verifier.

Python still owes faithful serialization and round trips for the frozen
models, truthful file observations, immutable objects and stateless metrics.
A checker change invalidates reuse of an earlier decision. A rejected
worker reply closes the session's worker pair.

## Portable cosine

The [cosine checker](../../lean/Portable/Cosine.lean) represents finite
binary32 coordinates in units of 2⁻¹⁴⁹. For dot product D and product B of
squared norms, it compares D²/B to squared binary64 midpoints using integer
arithmetic. `Portable.numerical_iff` connects the local tests to the nearest
magnitude across the entire interval [0, 1], with even ties. A zero norm
has a unique undefined result.

The compiler uses `dot_eq_dotLoop` to accumulate exact integer products in
one pass. The [batch checker](../../lean/Portable.lean) splits a range of
at least 32 claims in half, up to two levels deep. Each task reads the
same prepared rows. `checkRanges_eq` proves that joining the answers gives
the same verdict as checking every claim in order, including odd splits.
The runtime schedules up to four ranges. The checker binary has its own
digest, so a consumer must pin its build before use.

[Portable.certified_parity](../../lean/Portable.lean) gives one accepted
outcome per admitted bank and ordered key pair. `Portable.reuse_iff`
permits comparing later proposals to a certified result for those inputs.
[Probe.portable_sound](../../lean/Probe.lean) links successful dispatch to
the decoded claims. VIPER binds the policy to the plan and checks both
workers before writing and during independent reload. The host must
authenticate the source, encode the intended bindings and words faithfully,
and run the pinned checker. The rational expression language shares one numerical verification theorem across supported formulas.

## One schema source

[Lean reflection](../../lean/GenerateSchema.lean) reads the
[structure used in the projection proof](../../lean/Occurrence.lean) and
[portable expression constructors](../../lean/Portable/Expression.lean).
The [renderer](../../tools/generate_lean_models.py) produces the
[observation model](../../src/viper/_occurrence.py), the
[expression models](../../src/viper/_portable_expression.py) and the
[operation inventory](../../tests/golden/portable_expression_v1.json).
CI checks all three byte for byte. The [interoperability reference](../reference/lean-python.md)
describes the supported declarations and the [worked example](portable-metrics.md)
shows how the compiler preserves each requested output. The [Python adapter](../../src/viper/_diagnostic.py)
validates identifiers, strict natural numbers, finite binary64 values and
zero-norm reasons. Diagnostic records store the two executions. The owning
execution and original ordinal recover the field without a third score copy.

## Next migrations

1. Extend the typed schema source to authorization and execution records.
   Require byte-level fixtures for accepted and rejected Python encodings.
2. Extend the stage model to named inputs from earlier runs, storage
   generations and interrupted publication. Retire overlapping checks only
   after replay and substitution tests agree on both outcomes.
3. Carry measurement addresses through benchmark selection and aggregation.
   Require the authorized set, aggregation rule and original observations
   for every reported quantity.

Keep storage, scheduling, device execution and rendering in their native
runtimes. Measure initialization, repeated scoring, peak memory, evidence
size, publication and reload separately. Each incompatible change belongs
to a distinct library release.
