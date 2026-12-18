# Scientific field provenance

Revision 1 · 18 December 2026 · `execution_mode = "relaxed"`

A supported scientific claim must be reproducible from the original sealed
result and the exact fields consumed by each computation. Every edge preserves
the producer occurrence, selected field, consumer occurrence and receiving
argument. Two equal numbers alone establish no such edge.

The [decision excerpts](../evidence/field-provenance/review/initial/decisions.md)
supply the scope. The [execution checklist](../checklists/field-provenance.md)
owns status, commands and evidence. The
[three-gate plan](../docs/engineering/field-provenance.md) records initial
confidence judgments separately from verification results.

## Boundary and premises

The scope is one successful, non-reused stage attempt, its frozen definitions,
its complete measurement streams and the corresponding publication. Direct
exploration, ordinary Python arithmetic and copies converted to plain data
carry no scientific lineage. A literal remains legal for an unconstrained
argument. If the receiver requires a source, any detached literal fails.
The design reuses existing references. It adds no compatibility shim,
retrospective attribution, persistent identifier or cross-request trust cache.

Separate work covers cross-stage scientific selectors, tracing arbitrary
Python transformations, new array specifications and authenticating the QC
threshold decisions, selected row identities or normalization matrix. The
BAMI ratio tests apply to supplied masks. Keep the independent count check.

Lean references below use [Methods.CheckResult](../lean/Methods/CheckResult.lean)
and [Methods.CheckDependency](../lean/Methods/CheckDependency.lean). Their model
assumes an authenticated index of successful stage occurrences, frozen policies,
decoded fields and a replay oracle. Production must separately establish those
premises, check the pinned program, compare each observation and verify replay.
The transitive dependency model covers exact rational arguments. The
`Methods.CheckDependency.accepts_iff` lemma addresses an assignments edge in
a supplied ordered log separately. A topological order establishes dependency
precedence only. Chronological execution order, a universal host correspondence
theorem and the full interval enclosure proof for silhouette remain open.
Every row remains open until proof scope, axiom audit, production correspondence,
positive and rejection checks and retained results cover the entire claim at the
same revision. A passing link audit alone establishes structural coverage.

## FP-01 — Generalize field selection

- Owner — `src/viper/_metric_access.py` and `src/viper/_result.py`.
- Depends on — existing issued Result and ArtifactRef.
- Acceptance — `result.field(name)` selects a unique declared field of an issued certified stage occurrence. Whole-result shorthand requires one exact scalar. Ordinary scalar properties retain their native values. Preserve automatic assignments and centers and keep distinct identities for equal outputs.
- Verifier — FP-T01, FP-T02, FP-T04, FP-T05 and the store tests.
- Success — each selected reference equals the original whole reference extended by its field name.
- Rejection — refuse unissued or changed results, missing names, ambiguous whole results, clustering summaries and bounded scalar shorthand.
- Lean — `Methods.CheckResult.unique_selection` and `Methods.CheckResult.unique_result` address uniqueness under the model premises.
- Production — check returned selectors, occurrence identities, detached copies and unchanged public values in `tests/test_store_records.py` and the registered chain.

## FP-02 — Establish one authoritative field resolver

- Owner — `src/viper/_rational_spec.py` (`resolve_inputs`), `_registered.py` (`_inputs`) and `_metric_records.py` (`_specification_record`).
- Depends on — FP-01.
- Acceptance — resolve the whole parent, authenticate its original execution and recover scientific data from the proof payload. Keep the low-level binary64 wire lookup intact. Preserve exact fractions and natural numbers. Admit a natural into a rational argument exactly. A bounded score keeps its bounds and rounded bits. Boolean rates consume aligned one-dimensional Boolean columns only.
- Verifier — FP-T02, FP-T03, FP-T06, FP-T07, FP-T08 and FP-T09.
- Success — the reciprocal of the recorded exact third is exactly three, even when the displayed value has a different binary64 expansion.
- Rejection — fail on a rounded approximation, a Boolean masquerading as an integer, a changed payload, an unsupported selector or unavailable evidence.
- Lean — `Methods.CheckResult.asRat_iff` distinguishes exact rational and natural inputs from inadmissible kinds.
- Production — compare the authenticated value with the encoded argument and exercise exact, altered, missing and bounded cases through the real plan binders.

## FP-03 — Unify computation input binding

- Owner — `metrics.py`, `_registered.py`, `_rational_spec.py` and the shared input path in `src/viper`.
- Depends on — FP-02.
- Acceptance — bind each argument once to the numerical input and its frozen application argument. Pin every required producer plan and field to the receiving argument in the computation identity. Enforce the policy during evaluation, stage verification and publication. The preview exposes `requires` and `same_result` on `RationalSpec` receivers. Registered computations keep their own typed argument checks. A rational declaration may group named arguments with `same_result` to require one originating occurrence, as in the BAMI ratio. Ungrouped inputs may cite different occurrences. The example requires `same_result=("retention", "exclusion")` so equal-valued distinct producer occurrences cannot be mixed. Free parameters may remain literals. Reject undefined division.
- Verifier — FP-T02, FP-T03, FP-T04, FP-T06, FP-T09, FP-T10 and the required-source and zero-exclusion attacks.
- Success — both named fields from one selection feed distinct ratio arguments. The exact ratio of 2/3 to 1/3 is 2. The stage may still accept literal iteration limits.
- Rejection — reject even an equal fraction when a reference is required. Reject wrong producer, swapped fields, altered policy, mixed occurrences within one group, forged selector, mismatched points or division by zero.
- Lean — `Methods.CheckDependency.required_source`, `Methods.CheckDependency.same_result` and BAMI's `Bami.Metrics.PopulationRate.no_exclusion` address provenance and definedness.
- Production — inspect the sealed argument references, compare the plan identity after changing the receiver policy and replay both selected inputs against the independent BAMI calculation.

## FP-04 — Generalize stage dependency verification

- Owner — `_metric_records.py`, `_measurement.py`, `_verification/attempt.py` and `inspection.py`.
- Depends on — FP-03.
- Acceptance — require every declared stream to produce its required measurements, exactly one for each evaluation stream. Match each dependency to an earlier issued result in the same run, attempt and stage. Validate producer eligibility, field, argument, type, value and ordered point identity. Reconstruct edges from authenticated applications and compare with the sealed observation. Derive a topological order independently of stream order, epoch and step.
- Verifier — FP-T01, FP-T04, FP-T05 and FP-T09 through FP-T13.
- Success — a valid graph with a shared ancestor retains every edge regardless of measurement stream ordering.
- Rejection — reject absent, failed or foreign producers, missing streams, ambiguous argument bindings, repeated citations standing in for distinct results, self-dependencies and longer cycles.
- Lean — `Methods.CheckDependency.checked_iff` and `Methods.CheckDependency.strict_descent` constrain every accepted edge and its dependency order.
- Production — test reordered streams and cycles in the attempt verifier. Inspect exact source, target, field and argument in public lineage.

## FP-05 — Replace computation-specific publication replay

- Owner — `publication.py`, `_metric_records.py` and `execution/_export.py`.
- Depends on — FP-04.
- Acceptance — use each parent's pinned registered or trusted project definition. Project-defined parents need an explicit trusted declaration in the consumer plan. A supplied scalar Result alone grants no publication authority. Check the original receipt, successful sealed membership, input identity, selected output and replayed evidence at every reachable node. Keep evidence available throughout recovery. Execute only trusted source. A name in a bundle grants no execution authority.
- Verifier — FP-T05, FP-T12, FP-T13, FP-T15 and FP-T16.
- Success — remove the writer workspace, recover saved occurrences in an isolated reader and verify the original document without running a new stage. Transfer the project history, hidden `.viper` store, run bundle and reports together. A standalone bundle integrity check is separate from this document replay.
- Rejection — fail on detached or substituted results, a changed manifest or document, missing ancestor, missing proof source or an unsuccessful stage attempt.
- Lean — `Methods.CheckDependency.closure` establishes reachability of checked nodes assuming the trusted index and replay oracle.
- Production — verify both local and relocated reports. Check missing proof material on the reader. Recorded inputs and outputs must agree across the transfer.

## FP-06 — Make verification efficient

- Owner — publication session and stage membership index in `src/viper`.
- Depends on — FP-05.
- Acceptance — within one verification, share the authenticated run and stage index, verify each distinct result once, compile each distinct pinned definition once and validate every edge. Target linear graph bookkeeping in nodes plus edges, excluding scientific work and storage. Measure wall time and call counts separately. Start a fresh verification session for each request.
- Verifier — FP-T14, FP-T16 and the verification cost measurement.
- Success — the shared producer in a diamond runs one replay per request while each consuming edge receives an independent check.
- Rejection — reject an incorrect second edge even after a cached first edge succeeds. Treat reuse across independent requests, missed rechecks or duplicate replay as failures.
- Lean — `Methods.CheckDependency.closure` addresses coverage of the shared ancestor. A proof of the runtime call bound and its host correspondence remains separate.
- Production — count actual replay and compilation calls for one request and an independent repeat. Record the fixture, revision, host, elapsed time and number of nodes and edges. Record performance without imposing a new latency threshold.

## FP-07 — Synchronize Lean

- Owner — `lean/Methods/CheckResult.lean`, `lean/Methods/CheckDependency.lean`, `lean/Ontology/Library.lean`, the VIPER generators and BAMI's project specifications.
- Depends on — FP-01 through FP-06 for final correspondence. Model development may proceed independently.
- Acceptance — prove unique typed selection, producer and argument identity, exactness of admitted conversion, rejection of missing and cyclic dependencies, and transitive verification under stated premises. Reconcile the actual Python bindings, schemas and rejection paths with those claims. Retain both preview revisions and the initial confidence estimates separately from measured outcomes.
- Verifier — FP-T17 and the shared positive and rejection checks in FP-T01 through FP-T16.
- Success — the focused parallel Lean executor and both generation checks pass, and corresponding host and Lean fixtures agree.
- Rejection — fail on an unsupported axiom, placeholder, stale generated declaration, unauthorized change of trust assumptions or host acceptance of a rejected witness.
- Lean — `Methods.CheckResult.unique_selection`, `Methods.CheckResult.asRat_iff`, `Methods.CheckDependency.required_source`, `Methods.CheckDependency.same_result`, `Methods.CheckDependency.checked_iff`, `Methods.CheckDependency.strict_descent` and `Methods.CheckDependency.closure` supply the model obligations.
- Production — compare exact source and argument identities in the two runtimes, inspect the generation diff and exercise matching tamper cases. Run the targeted import checks. Retain the axiom report, checker digest, revisions and scope gaps for independent review.
