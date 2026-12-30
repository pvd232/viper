# Field provenance execution plan

Preview implementation record, 18 December 2026. A check marks targeted
evidence. The [contract](../../contracts/field-provenance.toml) and
[execution checklist](../../checklists/field-provenance.toml) track formal
acceptance separately. See [the recorded runs](../../evidence/field-provenance/FP-07/review-1218/results.json)
for commands, source digests, replay counts and timing.

## Contract

A proof-bound receiving argument can require a specific producer and field.
Bind that requirement into the plan identity. Enforce it at evaluation, stage
verification and publication replay. A literal, even an equal exact fraction,
cannot discharge it. Keep ordinary literals for unconstrained parameters.
The producer identity, original result occurrence, selected field and receiving
argument must survive storage, transfer and verification. A policy specifies
eligible sources. The sealed application fixes the particular occurrence.

Use the existing selected artifact reference and application argument. Recover
scientific quantities from authenticated exact evidence. Binary64 summaries
serve indexing. A rounded interval cannot supply an exact value. Preserve
ordered row identity for silhouette. Accept earlier issued results within a
stage and direct producer results in the same run attempt. Require sealed
successful stage membership at publication.
Derive dependency order from frozen references. User steps and epochs may repeat.

## Initial engineering confidence

These estimates were recorded before implementation. They express judgment,
separate from pass rates or measured probability.

| Area | Estimate | Main concern |
| --- | ---: | --- |
| Field selection API | 98% | Direct, unambiguous selection |
| Existing identity reuse | 95% | Reuse original occurrence and selector |
| Exact scalar propagation | 95% | Preserve exact rational evidence |
| Compiler integration | 90% | Multiple binding paths |
| Transitive verification | 85% | Shared ancestors and graph closure |
| Offline reconstruction | 80% | Trusted project definitions on a fresh reader |
| Lean correspondence | 80% | Match host behavior and proof assumptions |

Overall design confidence was 90%, with 75% confidence in the detailed
specification before implementation.

## Gate 1 — smallest complete chain

- [x] Introduce named selection and single exact scalar Result shorthand.
- [x] Bind mandatory producer and field requirements to receiving arguments.
- [x] Evaluate BAMI cell retention, then compute retention divided by exclusion.
      Require exact inputs 2/3 and 1/3, exact output 2 and both distinct edges.
      Preserve the independent selected-row count check.
- [x] Reload the occurrence, verify publication, export, and verify again in
      an isolated reader after removing only the test’s temporary writer directory. Require trusted project code.

## Gate 2 — adversarial checks

- [x] Reject a required literal, rounded 1/3, incorrect field, wrong producer,
      stale evidence and substitution against a sealed equal-valued occurrence.
- [x] Reject missing parents, foreign or failed stage attempts, cycles and zero
      denominators. Check one replay per distinct ancestor in a shared graph.

## Gate 3 — generalization and review

- [x] Replace producer-specific replay with typed dependency resolution for
      registered and project computations. Retain exactness and shape checks.
- [x] Check the reachable graph in dependency order with request-local reuse.
- [x] Synchronize Lean and the generated Python contract. Use the parallel
      executor for focused Lean checks and matching adversarial Python tests.
- [x] Recheck K-means and silhouette, mandatory stage invocation, publication,
      fresh-reader verification and import boundaries. Measure verification cost.
- [x] Refresh the VIPER and BAMI review artifacts with evidence and residual limits.

## Second review

A consumer could inherit another branch’s trust in an undeclared project
parent. Publication now checks each consumer separately before replay.
Four tests vary traversal order and reuse of the same result or definition.
The audit also identified missing references in the checklist. FP-T12,
FP-T14 and FP-T17 now identify their tests by name.

A copied result loses its citation when its exact value or recording
metadata changes. The stage verifier rejects citations that contradict
stream order. An exhaustive two-stream fixture covers 81 graphs across
24 storage orders. The Lean and Python fixtures agree on 53 decisions.
The six focused Lean modules passed replay. The field audit covers 25
theorems. General host correspondence remains open.

A real worker produced a certified value before failing a declared output
check. Publication rejected it. A warm reader rejected removal of either
the project theorem or its export adapter. A separate Linux reader verified
all three Mac-generated documents and retained their original bytes. The
diamond uses a synthetic run index with real scientific replay.

## Selecting a result across stages

Connect the consumer to an output of the producing stage through the usual
`inputs=(cluster.outputs["model"],)` declaration. In the consuming stage use

```python
fit = context.result("model", methods.kmeans)
score = context.evaluate(metrics.silhouette_score, points, fit.assignments)
```

The input name identifies a direct producing stage. The callable identifies
its verified computation. If it ran repeatedly, pass `position=0` for the
first occurrence or another explicit zero-based stream position. Use
`fit.field("iterations")` for a named scalar. The artifact supplies the
stage relationship. Its bytes do not establish a mapping to a result field.

A reused stage retains its original history and cannot supply a new occurrence
in the current attempt. VIPER therefore runs both stages whenever the frozen
input binding exposes a certified result to the consumer, even on retries.
Ordinary file dependencies remain eligible for reuse.

The runner captures the certified stream identities after the producer exits
successfully. The worker imports their evidence before restricting file access.
It can cite direct inputs only. A grandparent reachable through a parent's
proof also needs a direct input declaration to supply a new argument.
The verifier reconstructs the permitted pairs from the frozen plan and
completed stages. It checks the original occurrence, selector, receiving
argument and stream order across the entire attempt. Publication requires
the successful attempt and replays the reachable computation graph.

The cross-stage test selects the second of two equal fits, feeds its centers
and iteration count to a second fit, then scores the new assignments in a
third worker. It rejects a direct citation of the first stage from the third,
checks the exact score of 47/63 and verifies the bundle in a clean reader.
The parallel Lean check covers 26 theorems and adds four cross-stage cases
to the Python correspondence fixture. These are preview checks, separate
from the original contract acceptance record.

## Scope boundaries

Arbitrary Python transformations, cross-run field selection and new array
specifications remain separate projects. The BAMI example authenticates
the supplied masks and ratios. It leaves row identity and normalization as
distinct claims. Keep rendered values separate from references. Add no compatibility
shim, global value cache, implicit scalar tracing or nested imports.
