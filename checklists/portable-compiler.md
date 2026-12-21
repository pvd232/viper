# Portable metric compiler verification

[Contract](../contracts/portable-compiler.md) · [User code and compiler diagrams](../docs/explanation/portable-compiler-api.md) · [Language decisions](../docs/explanation/portable-rational-language.md) · [Workspace](portable-compiler.toml)

The owner approved compiler revision `e5bc4457`. [Commit evidence](../evidence/portable-compiler/owner-acceptance/README.md) records the original PB-01 acceptance and the owner’s override for PB-02 through PB-04. [PB-05 owner acceptance](../evidence/portable-compiler/W1-PB-05/owner-acceptance.json) covers the exact arithmetic implementation and the [isolated retry](../evidence/portable-compiler/W1-PB-05/README.md). The original timeout remains in the automated receipt. Work resumes at PB-06.

[Compiler decisions, numerical checking and comparison protocol](../docs/explanation/portable-compiler-decisions.md)

## Implemented and tested

These boxes record the scope tested at the linked revisions. The generated
table below tracks formal acceptance.

- [x] GPU-01 and GPU-02 · [Batch semantics, scheduling and reuse](../evidence/portable-compiler/owner-acceptance/README.md).
- [x] GPU-03 and RAT-03 · [CPU plan selection and rational replay](../evidence/portable-compiler/W1-PB-06/cpu-89bc0527/README.md).
- [x] FE-01 through FE-06 · [Capture, translation and cross-framework agreement](../evidence/portable-compiler/W1-PB-15/20261217-b89460ee/verification.md) for the admitted CPU subset.
- [x] ROUTE-02 · [CPU rejection and retry](#frontend-and-routing-review-progress) and [opt-in L4 moment checks](../evidence/portable-compiler/W1-PB-08/20261217-ce339f5d/verification.md).
- [ ] Verify managed device dispatch and saved-run replay for the full GPU path.

## Review history and baseline procedure

The original review sequence below applied to v4. For the v4.1 certification amendment, the owner selected six independent subagents only. Bind all six verdicts to the same new snapshot. Preserve the v4 decisions separately. This exception applies only to review of this amendment.

1. Keep the approved [domain rules](../docs/explanation/portable-rational-language.md#4-domain-rules). Review the user examples, adapter boundaries, pass-through rules and private application package together. Preserve the six GPU headings.
2. Identify the exact candidate with repository revisions and hashes of the typed packages, workspace, authored documents, review inputs and example data specifications. Bind all reviewers to that same candidate. Share private material only within its existing access boundary.
3. Once the contract text is finalized, request **five independent native MAO reviews plus the maximum available independent subagents**. Dispatch both groups separately. Record native request IDs, launch receipts, conversation identities, subagent IDs, actual available capacity and returned verdicts. A request or partial response cannot count as a finished review.
4. Resolve findings by requirement ID. Keep the smallest counterexample, affected claim, proposed repair, disposition and evidence. Repeat affected checks and review changed wording against the new digest. Preserve unresolved disagreements. A majority alone cannot establish correctness.
5. Freeze the accepted requirements, typed dependencies, input and trace fixtures, paths, tests and evidence rules. Bind real implementation worktrees and their executable environments before constructing the first implementation plan. Keep substantive scope changes and release decisions separate from routine engineering judgment.

### Independent review assignments

| MAO reviewer | Question to answer against the same snapshot |
|---|---|
| 1 · Coverage | Does every approved user decision, including native execution and the three frontends, have an owner, observable success, decisive rejection and retained evidence? Include the application and reporting handoffs. |
| 2 · Consistency | Do the v1 and v2 definitions, GPU rules, dependencies, checklist, ownership and failure boundaries agree? |
| 3 · Specificity | Could a stub, unobserved fallback, weak test or unproved claim pass a requirement as written? |
| 4 · Semantics and provenance | Can sharing, projection, scheduling, an invalid operand or a repeated member change meaning or silently lose evidence? |
| 5 · Arithmetic and execution | Are the integer bounds, GPU correspondence, rounding, Gram matrix, cosine and benchmark requirements decisive? |

Give the subagents separate adversarial examples covering input identity,
capture fidelity, native execution, reconstruction, domain errors, exact rounding, forced device execution,
private application parity and reporting, and the contract's own consistency.
Split or combine these topics according to the capacity at review time.
Each reviewer returns ACCEPT, AMEND or REJECT, the candidate digest, clause IDs,
the smallest failing example or strongest supporting check, and residual risks.
Collect independent first passes before sharing findings. The controller
checks every claimed defect and records disagreements and missing coverage.

## Original overnight delegation

The controller may adjust scheduling, isolate a failing test, repair tooling, retry the same gate, reassign a single writer and continue unrelated blocks. Record each decision and affected evidence. Use the delegated authority for routine implementation and candidate commits within frozen scope. Pause only work that depends on missing authority, evidence or a substantive specification change. Keep integration, release and changes to accepted semantics for owner review.

## Current work order

1. W1-PB-04 owns independent execution, authenticated loads, explicit audits and tampering controls.
2. W1-PB-05 owns exact rational and collection semantics.
3. W1-PB-06 proves the rules, derives candidates and verifies the selected execution before end-to-end v2 certification. Keep the full-request identity separate from the label-independent optimizer.

[Automatic planning obligations](../contracts/portable-compiler.md#rewrite-and-selection-obligations) · [Unrelated application tests](../contracts/portable-compiler.md#automatic-discovery-for-an-unfamiliar-metric)

## Implementation evidence

Require a focused runnable check per block and the [repository checks](../Makefile).
Before a code gate, record the actual candidate revision, toolchain, scope,
implementation files, dependency evidence and complete observing test names.

| Phase | Evidence required before closure |
|---|---|
| 1 | Lean batch and projection equivalence, rejection fixtures and checked source identities |
| 2 | Reconstructed original trees and uses, independent CSE and batching controls, ordered results and failure propagation |
| 3 | CSE-05 on the reference route, two isolated executions, checked publication, ten authenticated loads with zero evaluations, fresh audit and tampering tests |
| 4 | RAT-01 and RAT-02, general rewrite proofs, automatic derivation and cost selection, GPU-03 dispatch on unrelated expressions and the three acceptance fixtures, then RAT-03 replay with v1 and v2 golden cases |
| 5 | Actual GPU launches, forced controls, device correspondence, two arithmetic paths, cold and warm parity, cost and fresh replay |
| 6 | Existing stages, ordinary direct calls, optional bound plans and native execution with the correct invocation count |
| 7 | Independent source correspondence, capability limits, failure checks, plan identity and mixed-run status through reload |
| 8 | Real FX, NumPy dispatch and Jaxpr capture, five common fixtures, invalid variants, matching expressions and bits. Observe the raw restart graph and zero tensor arithmetic during FX capture, with a direct tensor control. |
| 9 | All three frontends through both backends, fallback controls and a complete clean-checkout study with saved records. Count native calls, checked executions, training forward passes and gradients independently. Detect discarded graph execution outside capture and reconcile every scheduled field on reload. |
| 10 | Immutable working reference, complete comparison manifest and first profile. Require private baseline attestation before round one. |
| 11 | Four sequential, independently reviewed experiments with changed and retained builds, negative controls and rollback decisions |
| 12 | Paired holdout vs verified cosine and every native contender. Include all misses and the private closing attestation in the joint decision. |

Run `make check-lean`, the declared pytest cases and `make check` for
applicable source changes. Exercise `make check-integration` for worker and
persistence changes. For device claims run `make check-live` plus the planned
`tools/verify_portable_gpu.py` and `tools/benchmark_portable_gpu.py`. Run all
required device cases with actual hardware. Record skips and incomplete claims.
Missing tests, stale evidence and CPU-only measurements cannot close a device
claim. Label commits with the affected requirement IDs. Preserve each
reviewed diff and receipt. Keep private data and scientific results in the
application's authorized store.

### Acceptance after the first implementation

Close phase 5 only after checking the actual binary and the independent verifier. Require the translation proof in phase 8. The generic artifacts live under `evidence/portable-compiler/<step>/<run-id>/`. Use `tools/benchmark_portable_comparisons.py` for the comparison runner and `tools/verify_portable_comparisons.py` for its independent decision check. Keep large traces in versioned VIPER storage. The controller locks the benchmark manifest, source, environments and private input receipts before tuning. Each experiment includes a single owner, commit, profile, correctness rerun, comparison with the previous best and explicit retention decision. If a bottleneck belongs to another worker, the controller coordinates the file assignment before edits. Do not train on the reserved run.

### Certification evidence

Follow each linked requirement to its target and verifier IDs in the [contract table](../contracts/portable-compiler.md#1-status). Apply the [proof, production and replay checks](../contracts/portable-compiler.md#lean-certification) to every row. Use the existing receipt for each linked rule. All certification targets start open. A missing proof, unresolved premise, incomplete correspondence, stale dependency or missing runtime result blocks closure. Identify affected downstream rows and revalidate them through the same checks. Keep prior approvals bound to their original revision.

<a id="w1-pb-15--fe-06-review-progress"></a>

### Frontend and routing review progress

[CPU evidence for b89460ee](../evidence/portable-compiler/W1-PB-15/20261217-b89460ee/verification.md)
covers the array compiler from `5eb7db1a` and the three managed frontends.

| Requirements | Checked on CPU |
|---|---|
| FE-01 | [Guarded entry](../lean/Portable/Certification/Admission.lean) and rejection of conflicting capture evidence |
| FE-02 through FE-05 | [NumPy dispatch, PyTorch FX, JAX primitives and cross-framework agreement](../lean/Portable/Certification/Frontends.lean) for admitted traces |
| FE-06 | [Independent source evaluation](../lean/Portable/Certification/Source.lean) against the production V2 decoder for each checked binding |
| ROUTE-02 | [Authorized exact retries and zero native re-entry](../lean/Portable/Certification/Fallback.lean), with [fault tests](../tests/test_portable_routing.py) |

These checks assume [faithful runtime observations](../docs/engineering/numpy-capture.md#scope-of-certification).
The [L4 run](../evidence/portable-compiler/W1-PB-08/20261217-ce339f5d/verification.md)
covers binary32 distance and variance proposals, a forced exact CPU retry,
a capability miss, a false bound and a failed device launch. The column path
is opt-in. Managed metrics still need device dispatch and saved-run replay.
The generated statuses below retain the existing acceptance records.
Formal acceptance and integration with the evolving schema remain open.

## W1-PB-06 CPU verification

The [CPU gate report](../evidence/portable-compiler/W1-PB-06/cpu-89bc0527/README.md)
links the 200 passing tests, proof replay, observed execution assumptions
and failed attempts for GPU-03 and RAT-03. The generated table below tracks
the owner's decision separately from the gate result.

## Evidence-derived checklist

The declaration workspace is bound to the Mac review worktree. The generated
selection indicates which block is eligible for planning. Implementation
requires a separate candidate and verified records.

<!-- contract-protocol:generated:start -->
**Resume here:** [Resume at W1-PB-06](../contracts/portable-compiler.md#w1-pb-06)


### Phase 1: Source interpretation and batch semantics

| Requirement | Status | Contract | PairBlocks | Dependencies |
|---|---|---|---|---|
| <nobr><code>PROJ-01</code></nobr> | complete | [portable-compiler](../contracts/portable-compiler.md#proj-01) | <nobr><code>W1-PB-01</code></nobr> | None |
| <nobr><code>GPU-01</code></nobr> | complete | [portable-compiler](../contracts/portable-compiler.md#gpu-01) | <nobr><code>W1-PB-01</code></nobr> | None |

### Phase 2: Shared expressions and scheduling

| Requirement | Status | Contract | PairBlocks | Dependencies |
|---|---|---|---|---|
| <nobr><code>CSE-01</code></nobr> | complete | [portable-compiler](../contracts/portable-compiler.md#cse-01) | <nobr><code>W1-PB-02</code></nobr> | <nobr><code>PROJ-01</code></nobr> |
| <nobr><code>CSE-02</code></nobr> | complete | [portable-compiler](../contracts/portable-compiler.md#cse-02) | <nobr><code>W1-PB-02</code></nobr> | <nobr><code>CSE-01</code></nobr> |
| <nobr><code>CSE-03</code></nobr> | complete | [portable-compiler](../contracts/portable-compiler.md#cse-03) | <nobr><code>W1-PB-02</code></nobr> | <nobr><code>CSE-02</code></nobr> |
| <nobr><code>CSE-04</code></nobr> | complete | [portable-compiler](../contracts/portable-compiler.md#cse-04) | <nobr><code>W1-PB-03</code></nobr> | <nobr><code>CSE-03</code></nobr>, <nobr><code>GPU-01</code></nobr> |
| <nobr><code>GPU-02</code></nobr> | complete | [portable-compiler](../contracts/portable-compiler.md#gpu-02) | <nobr><code>W1-PB-03</code></nobr> | <nobr><code>GPU-01</code></nobr>, <nobr><code>CSE-04</code></nobr> |

### Phase 3: Independent workers, verified scientific results and explicit audits

| Requirement | Status | Contract | PairBlocks | Dependencies |
|---|---|---|---|---|
| <nobr><code>CSE-05</code></nobr> | complete | [portable-compiler](../contracts/portable-compiler.md#cse-05) | <nobr><code>W1-PB-04</code></nobr> | <nobr><code>GPU-02</code></nobr> |
| <nobr><code>MR-01</code></nobr> | in_progress | [portable-compiler](../contracts/portable-compiler.md#mr-01) | <nobr><code>W1-PB-21</code></nobr> | <nobr><code>CSE-05</code></nobr> |
| <nobr><code>DIAG-01</code></nobr> | in_progress | [portable-compiler](../contracts/portable-compiler.md#diag-01) | <nobr><code>W1-PB-21</code></nobr> | <nobr><code>MR-01</code></nobr> |
| <nobr><code>DIAG-02</code></nobr> | in_progress | [portable-compiler](../contracts/portable-compiler.md#diag-02) | <nobr><code>W1-PB-21</code></nobr> | <nobr><code>DIAG-01</code></nobr> |
| <nobr><code>RPT-01</code></nobr> | in_progress | [portable-compiler](../contracts/portable-compiler.md#rpt-01) | <nobr><code>W1-PB-21</code></nobr> | <nobr><code>DIAG-02</code></nobr> |

### Phase 4: Rational primitives, automatic planning and certification

| Requirement | Status | Contract | PairBlocks | Dependencies |
|---|---|---|---|---|
| <nobr><code>RAT-01</code></nobr> | complete | [portable-compiler](../contracts/portable-compiler.md#rat-01) | <nobr><code>W1-PB-05</code></nobr> | None |
| <nobr><code>RAT-02</code></nobr> | complete | [portable-compiler](../contracts/portable-compiler.md#rat-02) | <nobr><code>W1-PB-05</code></nobr> | <nobr><code>RAT-01</code></nobr>, <nobr><code>PROJ-01</code></nobr> |
| <nobr><code>GPU-03</code></nobr> | in_progress | [portable-compiler](../contracts/portable-compiler.md#gpu-03) | <nobr><code>W1-PB-06</code></nobr> | <nobr><code>GPU-02</code></nobr>, <nobr><code>CSE-05</code></nobr>, <nobr><code>RAT-02</code></nobr> |
| <nobr><code>RAT-03</code></nobr> | in_progress | [portable-compiler](../contracts/portable-compiler.md#rat-03) | <nobr><code>W1-PB-06</code></nobr> | <nobr><code>RAT-02</code></nobr>, <nobr><code>CSE-05</code></nobr>, <nobr><code>GPU-03</code></nobr> |

### Phase 5: Device execution and evidence

| Requirement | Status | Contract | PairBlocks | Dependencies |
|---|---|---|---|---|
| <nobr><code>GPU-04</code></nobr> | planned | [portable-compiler](../contracts/portable-compiler.md#gpu-04) | <nobr><code>W2-PB-01</code></nobr> | <nobr><code>GPU-03</code></nobr> |
| <nobr><code>GPU-05</code></nobr> | planned | [portable-compiler](../contracts/portable-compiler.md#gpu-05) | <nobr><code>W2-PB-02</code></nobr> | <nobr><code>GPU-04</code></nobr> |
| <nobr><code>GPU-06</code></nobr> | planned | [portable-compiler](../contracts/portable-compiler.md#gpu-06) | <nobr><code>W2-PB-03</code></nobr> | <nobr><code>GPU-05</code></nobr>, <nobr><code>RAT-03</code></nobr>, <nobr><code>BE-02</code></nobr>, <nobr><code>CERT-01</code></nobr> |
| <nobr><code>BE-02</code></nobr> | planned | [portable-compiler](../contracts/portable-compiler.md#be-02) | <nobr><code>W2-PB-05</code></nobr> | <nobr><code>GPU-05</code></nobr> |
| <nobr><code>CERT-01</code></nobr> | planned | [portable-compiler](../contracts/portable-compiler.md#cert-01) | <nobr><code>W1-PB-14</code></nobr> | <nobr><code>BE-02</code></nobr>, <nobr><code>RAT-03</code></nobr>, <nobr><code>CSE-05</code></nobr> |

### Phase 6: User API and native execution

| Requirement | Status | Contract | PairBlocks | Dependencies |
|---|---|---|---|---|
| <nobr><code>API-01</code></nobr> | in_progress | [portable-compiler](../contracts/portable-compiler.md#api-01) | <nobr><code>W1-PB-07</code></nobr> | None |
| <nobr><code>API-02</code></nobr> | in_progress | [portable-compiler](../contracts/portable-compiler.md#api-02) | <nobr><code>W1-PB-07</code></nobr> | <nobr><code>API-01</code></nobr> |
| <nobr><code>ROUTE-01</code></nobr> | in_progress | [portable-compiler](../contracts/portable-compiler.md#route-01) | <nobr><code>W1-PB-07</code></nobr> | <nobr><code>API-01</code></nobr> |

### Phase 7: Capture and result integrity

| Requirement | Status | Contract | PairBlocks | Dependencies |
|---|---|---|---|---|
| <nobr><code>FE-01</code></nobr> | planned | [portable-compiler](../contracts/portable-compiler.md#fe-01) | <nobr><code>W1-PB-08</code></nobr> | <nobr><code>API-01</code></nobr>, <nobr><code>PROJ-01</code></nobr> |
| <nobr><code>ROUTE-02</code></nobr> | planned | [portable-compiler](../contracts/portable-compiler.md#route-02) | <nobr><code>W1-PB-08</code></nobr> | <nobr><code>ROUTE-01</code></nobr>, <nobr><code>FE-01</code></nobr> |
| <nobr><code>ROUTE-03</code></nobr> | planned | [portable-compiler](../contracts/portable-compiler.md#route-03) | <nobr><code>W1-PB-08</code></nobr> | <nobr><code>ROUTE-02</code></nobr>, <nobr><code>API-02</code></nobr> |

### Phase 8: Three frontend implementations

| Requirement | Status | Contract | PairBlocks | Dependencies |
|---|---|---|---|---|
| <nobr><code>FE-02</code></nobr> | planned | [portable-compiler](../contracts/portable-compiler.md#fe-02) | <nobr><code>W1-PB-09</code></nobr> | <nobr><code>FE-01</code></nobr> |
| <nobr><code>FE-03</code></nobr> | planned | [portable-compiler](../contracts/portable-compiler.md#fe-03) | <nobr><code>W1-PB-10</code></nobr> | <nobr><code>FE-01</code></nobr> |
| <nobr><code>FE-04</code></nobr> | planned | [portable-compiler](../contracts/portable-compiler.md#fe-04) | <nobr><code>W1-PB-11</code></nobr> | <nobr><code>FE-01</code></nobr> |
| <nobr><code>FE-05</code></nobr> | planned | [portable-compiler](../contracts/portable-compiler.md#fe-05) | <nobr><code>W1-PB-12</code></nobr> | <nobr><code>FE-02</code></nobr>, <nobr><code>FE-03</code></nobr>, <nobr><code>FE-04</code></nobr>, <nobr><code>RAT-03</code></nobr> |
| <nobr><code>FE-06</code></nobr> | planned | [portable-compiler](../contracts/portable-compiler.md#fe-06) | <nobr><code>W1-PB-15</code></nobr> | <nobr><code>FE-05</code></nobr> |

### Phase 9: Backend and user acceptance

| Requirement | Status | Contract | PairBlocks | Dependencies |
|---|---|---|---|---|
| <nobr><code>BE-01</code></nobr> | planned | [portable-compiler](../contracts/portable-compiler.md#be-01) | <nobr><code>W2-PB-04</code></nobr> | <nobr><code>FE-05</code></nobr>, <nobr><code>GPU-06</code></nobr>, <nobr><code>ROUTE-03</code></nobr>, <nobr><code>FE-06</code></nobr> |
| <nobr><code>API-03</code></nobr> | planned | [portable-compiler](../contracts/portable-compiler.md#api-03) | <nobr><code>W1-PB-13</code></nobr> | <nobr><code>BE-01</code></nobr> |

### Phase 10: Stable reference and benchmark manifest

| Requirement | Status | Contract | PairBlocks | Dependencies |
|---|---|---|---|---|
| <nobr><code>PERF-01</code></nobr> | planned | [portable-compiler](../contracts/portable-compiler.md#perf-01) | <nobr><code>W1-PB-16</code></nobr> | <nobr><code>API-03</code></nobr> |

### Phase 11: Four controlled optimization rounds

| Requirement | Status | Contract | PairBlocks | Dependencies |
|---|---|---|---|---|
| <nobr><code>OPT-01</code></nobr> | planned | [portable-compiler](../contracts/portable-compiler.md#opt-01) | <nobr><code>W1-PB-17</code></nobr> | <nobr><code>PERF-01</code></nobr> |
| <nobr><code>OPT-02</code></nobr> | planned | [portable-compiler](../contracts/portable-compiler.md#opt-02) | <nobr><code>W1-PB-18</code></nobr> | <nobr><code>OPT-01</code></nobr> |
| <nobr><code>OPT-03</code></nobr> | planned | [portable-compiler](../contracts/portable-compiler.md#opt-03) | <nobr><code>W2-PB-06</code></nobr> | <nobr><code>OPT-02</code></nobr> |
| <nobr><code>OPT-04</code></nobr> | planned | [portable-compiler](../contracts/portable-compiler.md#opt-04) | <nobr><code>W1-PB-19</code></nobr> | <nobr><code>OPT-03</code></nobr> |

### Phase 12: Holdout comparison and speed decisions

| Requirement | Status | Contract | PairBlocks | Dependencies |
|---|---|---|---|---|
| <nobr><code>PERF-02</code></nobr> | planned | [portable-compiler](../contracts/portable-compiler.md#perf-02) | <nobr><code>W1-PB-20</code></nobr> | <nobr><code>OPT-04</code></nobr> |
| <nobr><code>PERF-03</code></nobr> | planned | [portable-compiler](../contracts/portable-compiler.md#perf-03) | <nobr><code>W2-PB-07</code></nobr> | <nobr><code>OPT-04</code></nobr> |
<!-- contract-protocol:generated:end -->

## Amendment A · W1-PB-21

| Requirement | Branch checks | Remaining acceptance |
|---|---|---|
| MR-01 | Seven-field round trip, explicit selection, negative underflow, wrong exact operand | Replay the integrated compiler's ordered outputs |
| DIAG-01 | Independent policies, excluded inputs, rejected substitutions | Check the producing run's authorized comparison map |
| DIAG-02 | Exact mean and rate, ties, empty groups, wrong denominator | Compare all paper groups with the independent oracle |
| RPT-01 | Offline table and figure, recursive replay, missing inputs | Reopen the paper panel and verify each displayed address |

Keep this work on the feature branch until PB-06 catches up. Recheck the combined tree before deciding acceptance. PB-07 retains ownership of the callable interfaces.
