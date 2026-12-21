# Field provenance execution checklist

The [contract](../contracts/field-provenance.md) governs this preview. Close
the preview when both projects reproduce the original cited results, reject
the listed substitutions and provide independent evidence for each acceptance
case and proof boundary. Publishing, merging and changing the installed
application require a separate review decision.

Start from VIPER `e916a29d376caa25edee35164bfd90d7ce0a8a5d` and BAMI
`49cddb780b0456d820887b1bb718d6acf9eb731d` on `dev/metric-api-1217`.
Both previews include working changes. The base commits alone cannot
reproduce the gates. Identify the actual tested patches in retained evidence.
The [decision record](../evidence/field-provenance/review/initial/decisions.md)
and [review inventory](../evidence/field-provenance/review/initial/review.json)
pin the original promises independently of test results.

## Baseline and sequencing

The prior preview supports selected K-means assignments and centers.
Its publication path assumes K-means parents. Scalar binding and
producer-independent replay remain the first integration checks. Start
with the BAMI fixture and preserve its independent selected-row count.
Lean, negative cases, API review and recovery work may run concurrently.
Gate 1 needs the two-field path through the stage verifier and publication.
Gate 2 broadens that path to every rejection boundary. Gate 3 checks
generalization, correspondence, overhead and refreshed artifacts. Each
requirement has one owning gate. Earlier gates may exercise a narrow
slice of a later requirement.

Use the matching project root for each command block. Check the activated
interpreter before running commands. All commands must exit successfully
and observe the stated conditions. Capture each gate's date, exact command,
revision and patch digest, inputs, host, toolchain, checker digest, outcome
and output digest in a fresh evidence directory. Mark a requirement
verified only after reviewing the complete proof and host evidence.
The independent reviewer must check the source mapping and reproduce the
decisive gates before closure.

## Gate 1 — Prove the smallest complete chain

| Requirement and owner | Prerequisite | State | Evidence needed |
|---|---|---|---|
| [FP-01 — Generalize field selection](../contracts/field-provenance.md#fp-01--generalize-field-selection) · Result API | Existing issued records | Tested, review open | Original field references and unchanged ordinary values, FP-T01, FP-T02, FP-T04, FP-T05 |
| [FP-02 — Establish one authoritative field resolver](../contracts/field-provenance.md#fp-02--establish-one-authoritative-field-resolver) · Evidence reader | FP-01 | Tested, review open | Exact recovery and incompatible type rejections, FP-T02, FP-T03, FP-T06 through FP-T09 |
| [FP-03 — Unify computation input binding](../contracts/field-provenance.md#fp-03--unify-computation-input-binding) · Compiler and BAMI | FP-02 | Tested, review open | Sealed policy, equal literal rejection, one-parent policy, two distinct argument edges and exact ratio, FP-T02 through FP-T04, FP-T06, FP-T09, FP-T10 |

From VIPER, run the focused selection checks.

```sh
source .venv/bin/activate
command -v python
export PYTHONPATH="$PWD/src"
python -m pytest -q --tb=short tests/test_store_records.py
```

From BAMI, use the adjacent source preview and the project proof exporter.
Here the rational receiver declares `requires` for each source field with
`same_result=("retention", "exclusion")`. The reader must have those trusted
project declarations. Copy the hidden `.viper` registry, source history,
run bundle and report files together. Exclude the writer's attempt cache.
Bundle-only integrity verification cannot establish bundle-only document recovery.
Capture both exact inputs, the exact output, persisted references, lineage
and publication verification after the writer has been removed. Expect
retention 2/3, exclusion 1/3, quotient 2, and two edges with the same
source occurrence and different receiving arguments.

```sh
source .venv/bin/activate
command -v python
export PYTHONPATH="$PWD/../viper-numpy/src:$PWD/src"
python scripts/export_metrics.py
python -m pytest -q --tb=short tests/programs/test_metric_document_transfer.py tests/programs/test_spec_stage.py
```

## Gate 2 — Try to break it

| Requirement and owner | Prerequisite | State | Evidence needed |
|---|---|---|---|
| [FP-04 — Generalize stage dependency verification](../contracts/field-provenance.md#fp-04--generalize-stage-dependency-verification) · Attempt verifier | FP-03 | Tested, review open | One successful stage attempt and its declarations, exact edge reconstruction, FP-T01, FP-T04, FP-T05, FP-T09 through FP-T13 |
| [FP-05 — Replace computation-specific publication replay](../contracts/field-provenance.md#fp-05--replace-computation-specific-publication-replay) · Publication and export | FP-04 | Tested, review open | Successful replay after relocation plus every missing or substituted evidence rejection, FP-T05, FP-T12, FP-T13, FP-T15, FP-T16 |

From VIPER, run the attempt and registered computation regressions.

```sh
source .venv/bin/activate
command -v python
export PYTHONPATH="$PWD/src"
python -m pytest -q --tb=short tests/test_verification.py -k 'stage_dependencies or trust_on_each_project_edge or direct_eval_measurements or stage_receipts_require_the_original_occurrences'
python -m pytest -q --tb=short tests/test_metric_stage_public.py -k 'registered or unused'
```

From VIPER, `test_publication_requires_trust_on_each_project_edge` verifies
each consumer independently of the order in which a shared parent appears.

From BAMI, run the receiving-argument attacks. Include
`test_invalid_argument_policies`, `test_required_sources`,
`test_mixed_occurrences` and `test_zero_exclusion`. Try equivalent
literals, a rounded third, forged or nested selectors, wrong sources,
changed argument order and a zero denominator. Check both evaluation
and subsequent replay of modified evidence.

```sh
source .venv/bin/activate
command -v python
export PYTHONPATH="$PWD/../viper-numpy/src:$PWD/src"
python -m pytest -q --tb=short tests/programs/test_field_provenance.py tests/programs/test_failed_attempt.py tests/programs/test_publication_evidence.py
```

## Gate 3 — Generalize and certify

| Requirement and owner | Prerequisite | State | Evidence needed |
|---|---|---|---|
| [FP-06 — Make verification efficient](../contracts/field-provenance.md#fp-06--make-verification-efficient) · Publication session | FP-05 | Tested, review open | FP-T14 and FP-T16 with replay counters, second request, and a separate timing report |
| [FP-07 — Synchronize Lean](../contracts/field-provenance.md#fp-07--synchronize-lean) · Proof and generator owners | FP-01 through FP-06 | Tested, review open | FP-T17, full host comparison, axiom and hypothesis review, source and package checks, review artifact revisions |

From VIPER, submit independent Lean modules together through the
parallel executor. Verify generator parity and the import boundary.
Review the counterexamples in the audit inventory.

```sh
source .venv/bin/activate
command -v python
export PYTHONPATH="$PWD/src"
python tools/verify_lean.py Methods.CheckResult Methods.CheckDependency Ontology.Library Ontology.Passive Ontology.Behavior Ontology.Publication
python tools/generate_lean_models.py
python tools/generate_library.py
python -m pytest -q --tb=short tests/test_validation_architecture.py::test_imports_are_module_level tests/test_diagnostic_imports.py
python -m pytest -q --tb=short tests/test_verification.py::test_field_dependency_correspondence
scratch=$(mktemp -d)
python -m pytest -q --basetemp="$scratch/pytest" tests/test_metric_stage_public.py::test_registered_computation_chain
python tools/benchmark_field_provenance.py "$scratch/pytest"
python tools/verify_field_provenance.py
python ~/.agents/skills/contract-traceability/scripts/audit.py evidence/field-provenance/review/initial/review.json --root .
```

Compare BAMI's `Bami.Metrics.PopulationRate.sample_retention_ratio`
and `Bami.Metrics.PopulationRate.no_exclusion` with the stage fixtures.
Measure independent verification requests using the same pinned inputs.
Record replay counts and elapsed time for a single producer, a chain and
a shared graph. Retain evidence for both the original run and the
relocated reader. Repeat the registered chain after generalization.
Check the refreshed VIPER and BAMI patches against the listed bases.
A review decision precedes any integration commit.

The Lean model checks that the full stage admits an order consistent with
each sealed stream and every scientific citation. A position in one stream
says nothing about the position in another. Only the cited edges appear
in scientific lineage. In the replay model, `replay_scope` and `replay_once`
cover discovery restricted to reachable nodes and a single traversal of
a valid schedule. The numerical replay oracle and source authentication
remain explicit premises.

To audit execution, add `--junitxml=/path/to/report.xml` to the targeted
pytest commands above. Give each invocation a unique report path. From
VIPER, run `python tools/verify_field_provenance.py --reports /path/to/*.xml`.
Every named test must appear in a passing report. The report audit checks
test coverage separately from the decision and proof review.

## Acceptance index

These are test obligations under the seven requirements. The links
above identify the owner for each obligation. The observations below
describe what evidence must demonstrate before closure.

| Case | Observation | Decisive check |
|---|---|---|
| FP-T01 | Existing K-means → silhouette workflow | `test_registered_computation_chain` keeps ordered points and the assignments-to-labels edge |
| FP-T02 | Exact scalar → rational computation | `test_exact_scalar_chain` recovers a scalar from a whole issued Result |
| FP-T03 | Boolean retention → rational computation | `test_spec_stage` and `test_document_workspace_transfer` produce exactly 2 |
| FP-T04 | Two named fields from one result | `test_stage_lineage` and `test_mixed_occurrences` distinguish fields from the same occurrence |
| FP-T05 | Two equal-valued results with distinct identities | `test_exact_field_selection_preserves_occurrences` and `test_replay_rejects_substitution` preserve separate citations |
| FP-T06 | Exact 1/3 forwarded downstream | `test_exact_scalar_chain` obtains exactly 3 for its reciprocal |
| FP-T07 | Rounded approximation presented as exact | `test_bounded_result_has_no_exact_scalar`, `test_required_sources` and `test_bounded_rational_input` reject precision upgrades |
| FP-T08 | Boolean substituted for integer | `test_exact_scalar_chain` rejects True and `test_bounded_rational_input` rejects a convergence flag |
| FP-T09 | Altered selected value | `test_registered_computation_chain` rejects swapped labels and shifted points. `test_changed_scalar_evidence_loses_issuance` rejects edited values and metadata. `test_replay_rejects_false_exact_values` also tests publication of altered copies |
| FP-T10 | Wrong field or receiving argument | `test_required_sources` rejects mismatched and forged selectors. `test_publication_requires_trust_on_each_project_edge` checks both traversal orders |
| FP-T11 | Missing declared computation | `test_registered_computation_must_run` rejects an unused declaration |
| FP-T12 | Detached or unsuccessful stage result | `test_stage_dependencies_reject_detached_and_ambiguous_edges`, `test_failed_stage_publication` and `test_real_failed_stage_publication` reject detached, simulated and real failed-stage evidence |
| FP-T13 | Dependency cycle | `test_stage_dependencies_reject_cycles` rejects self and multi-node cycles. `test_stage_dependencies_respect_order_within_one_stream` and `test_stage_dependencies_require_a_feasible_stream_interleaving` enforce compatible stream order. `test_stage_dependencies_match_all_two_stream_orders` checks all 1,944 small graph and storage-order combinations |
| FP-T14 | Shared ancestor in a diamond graph | `test_verify_shared_parent_once` counts two fields from one parent. `test_diamond_replay` checks one replay of a shared ancestor through two intermediate results on a synthetic run index |
| FP-T15 | Missing project proof during recovery | `test_missing_parent_proof` and `test_document_workspace_transfer` remove trusted proof material after a successful read |
| FP-T16 | Fresh-workspace document replay | `test_document_workspace_transfer` verifies the original result and rejects changed evidence |
| FP-T17 | Lean and Python adversarial fixtures | `test_field_dependency_correspondence` compares 53 Lean and Python decisions on types, required sources, selectors, groups, scope and graph order |

## Independent review on 18 December 2026

The review found two ways to misrepresent evidence. Editing the exact
fraction or recording metadata on a copy now invalidates issuance. A
shared parent must be trusted by each consumer. A third defect allowed
an impossible order in a multi-stream stage. The verifier combines
stream adjacency and citations only when checking order. The public graph
retains scientific edges alone. The Lean theorems `same_stream_prior`,
`stage_schedule`, `reject_stage_cycle` and `interleaved_cycle` document
the resulting obligations in [CheckDependency.lean](../lean/Methods/CheckDependency.lean).

- [x] FP-T01 through FP-T17 · The [paired preview](../evidence/field-provenance/FP-07/review-1218/results.json) maps 49 targeted tests to the 17 cases above.
- [ ] Close the [remaining proof obligations](../contracts/field-provenance.md) and record formal acceptance.

## Remaining evidence

Each row has targeted evidence and remains open for formal acceptance.
The closure proof assumes a complete authenticated stage index and a replay oracle. The separate
assignments lemma checks an edge against an ordered log. Dependency order
alone supplies no chronological guarantee for calls across streams.
General source requirements on registered and Boolean receivers lie outside
the current rational receiver declaration API. Keep the missing scope explicit
when assessing any broader scientific claim.
The [initial inventory](../evidence/field-provenance/review/initial/review.json)
covers design links. Host agreement on finite fixtures alone cannot
prove a universal correspondence theorem, a resource bound or an empirical
speedup. Record any missing proof or trusted premise explicitly. The [preview evidence](../evidence/field-provenance/FP-07/preview-1218/results.json)
records targeted checks. The [second review](../evidence/field-provenance/FP-07/review-1218/results.json)
links the individual pytest cases to all 17 checks. FP-T12 now also
recovers a certified result after its real stage omitted a declared output.
Publication must reject that occurrence. FP-T14 uses a synthetic run index with real numerical
replay. FP-T16 covers both an isolated local workspace and a Mac-to-Linux
transfer of three reports. Each host used its own checker. The Linux reader
verified the original citations and recorded a new receipt for each report.
The reports retained their original bytes. Full formal correspondence
remains open. Claim links identify the primary requirement behind a decision.
One acceptance check can exercise several requirements, including FP-07.
