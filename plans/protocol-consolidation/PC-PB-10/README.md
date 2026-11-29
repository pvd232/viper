# PC-PB-10 — Final cleanup and release validation

09d was accepted for implementation on measured reduction (33 runtime lines),
reduced nesting, and passing focused checks. Its formal review remains open.

PB-10 removes v1 and v2 reuse keys, v2 invocation contexts, provider-neutral cloud
references, and declared-path materialization; retains required semantic source,
lockfile, exact producer, independent confirmation, and recovery checks. Historical
records are not rewritten. Explicit cloud operations are supported operations,
not legacy-only compatibility branches.

Candidate version: 0.4.0, because the protocol and public Python names change
incompatibly. The release has not been published. All active compatibility claims
are documented in docs/releases/0.4.0.md.

Focused observations before final release preparation (same local .venv):
- Cleanup: 296 tests and 15 subtests passed, 139 deselected, 133.46 s.
- Attempt isolation: 130 tests and 15 subtests passed, 76 deselected, 41.82 s.
- Pyrefly: zero errors; Ruff check and format passed.

PC-VR-09 and PC-VR-10 replace planned nonexistent tests with actual workflow,
producer-binding, graph rejection, variant, recovery and legacy-format observers.
The tests are not substitutes for the contract's independent review, repeated
performance observations, external integrations, and final gate receipts.

## Independent review and repair

Independent review of `768874e` requested changes: reuse identity omitted logical
input paths; benchmark confirmation could accept reused computation and omit
attempt-evidence checks; exact copies of benchmark-certified terminal records
were rejected by storage-address equality. Two additional fast-gate findings
were fixed in `62525b7` and `1629e8a`.

The review repair versions StageReuseKey to v3, retains logical input paths,
shares candidate/confirmation attempt-evidence verification, prohibits reuse in
confirmation, and checks exact certified terminal bytes across locations.
Historical v1 and v2 reuse keys are rejected. The updated protocol and release
notes describe the change.

Repair observations: 15 identity tests passed; 14 benchmark tests passed in
54.33 s; Ruff and Pyrefly passed; wheel and sdist built. An overlapping build
introduced duplicate distribution metadata into the local environment and
invalidated the broad reuse test invocation (43 passed, 10 environment failures).
The generated metadata was moved out of the source tree and the benchmark
selection was rerun cleanly. The complete integration suite and independent
re-review of the repair are still required.

Prior fast-gate attempt: 830 passed, four skipped, two failed, with the two
failures corrected and targeted regressions passing. CPU quickstart, README
program and getting-started tutorial passed across separate invocations.
The controlled synthetic benchmark fixture comparison preserved the outputs
and measurements, with 129 storage fetches and 34 snapshot reads on each
revision; SHA-256 constructor calls 176 to 181; median verification 0.577 s
to 0.404 s (limited fixture evidence, not a general speedup). JEP and RICO
collection against the candidate fails on retired imports and requires
consumer migration; no external integration pass is claimed.

Runtime count after review repairs: 39,448 physical Python lines against
40,683 original (-1,235, approximately 3.04%). Release is not accepted,
tagged or published. Draft PR #26 preserves the candidate for exact-revision
validation, downstream compatibility work and fresh independent review.


## Test retirement and consolidation

The final test cleanup removes the duplicate complete-resident inventory case,
the weaker duplicate partial-residency case, the vacuous checked-in schema
inventory assertion (there are no checked-in schemas), and repeated package
imports, workspace-vocabulary, generated-path and API smoke assertions.
It retains direct current-schema rejection and replaces the version-1 migration
diagnostics with normal schema validation. Shared import and workspace generator
checks retain the useful assertions in their existing owners. The v3 identity
suite now uses one fixture, retaining pointer relocation invariance and the
separate changed-argument cases. The current storage adoption, tampering,
recovery, and independent-confirmation tests remain.

Compared with c26008f: 290 fewer tracked test Python lines and 22 fewer runtime
Python lines (before documentation). Focused cleanup selection: 182 passed,
7 subtests passed, 25.14 seconds; Ruff and Pyrefly passed. Final independent
review and full gate results remain to be recorded.

## Expanded release boundary

Owner-approved PB-11–14 now precede final acceptance of PB-10. Prior focused and full gate observations retain their original scope. Do not publish a separate pre-object candidate. Recheck the integrated runtime reduction, scientific parity, complete gates, review and consumer migration.

## Final parsimony wave and support boundary

Five MAO implementation packages were integrated against 96d9697. Their original reports and candidate hashes are retained in the local audit packet. The first integrated fast gate reported 901 passing tests, 4 skips and three failures; seven targeted tests passed after fixing the import placement, catalog diagnostic and vocabulary violations. The integrated correctness selection passed 25 tests. The owner approved exact logical metric dependency binding with transparent verified-copy resolution; four targeted regression tests passed. The owner subsequently approved retiring unregistered inventory adoption, the five shadow reuse typing protocols and redundant computation draft subclasses. Keep registered original and verified-copy recovery, one public stage() authoring constructor, distinct frozen applications, and independent proof boundaries. Final integrated validation and measured acceptance remain pending.
