# Protocol Consolidation

## Current test amendment — 2026-12-01

The active verifier bindings now point to shared storage, complete provenance
and independent benchmark observers. Exact helper-call counts, private cache
layout, schema wording and duplicate adapter tests are retired. Scientific
identity and rejection behavior remain covered. Historical acceptance receipts
are unchanged; current validation is recorded in the
[work queue](../plans/protocol-consolidation/QUEUE.md).

## Claim

VIPER represents content, computational identity, execution evidence and
scientific provenance through canonical, nonredundant abstractions while
preserving its scientific guarantees and reducing maintained implementation
complexity.

[Canonical package](protocol-consolidation.toml) owns requirements, verifiers
and block dependencies. [Checklist](../checklists/protocol-consolidation.toml)
owns placement and checkout bindings. This document states the accepted design
and scope. Implementation status is recorded in the queue; formal acceptance remains pending. New observing tests for PB-12 through PB-14 are proposed until implemented. Existing meaningful observers remain authoritative.

## Baseline

Implementation baseline: `4f402f91d62e6c388f2d9de199e963aac7b63e79`. Static counts of tracked Python files:
runtime `src/viper` = 93 files, 40,683 physical lines; tests = 78 files,
38,426 physical lines. Count raw lines, including blanks and comments, with the
same roots and method at final acceptance. Exclude planning, evidence,
documentation and generated copies. Tests are counted separately; meaningful
checks cannot be sacrificed for reduction. Runtime performance baseline is
pending: measure representative controlled workflows before PC-PB-05 using the
same environment, inputs, policy and cache conditions; report repeated timings
and counts of hashes, retrievals, traversals and worker launches.

## Design boundary

- Byte identity is independent of scientific role and storage location.
- A callable reference pins a source path, symbol and byte identity. Stage
  dependencies and loader defaults remain distinct where required.
- A bound computation identifies declared scientific arguments, logical
  materialization and effective execution requirements. Stage, run and attempt
  IDs remain graph/provenance metadata, not scientific arguments. Change the
  identity algorithm only under a new version. Transitional readers are
  removed at the final new release; earlier formats belong to their producing
  versions.
- A result occurrence distinguishes actual execution from reuse. Content
  equality is neither provenance equivalence nor evidence of independent
  execution. Preserve distinct attempt and benchmark evidence.
- Integrity and trust checks may share work only within the appropriate
  immutable identity, policy and freshness boundaries. Preserve Git membership,
  safe publication/retention, source closure and independent verification.
- No symbolic shape system, recursive scheduler, or unrelated new capability
  is in scope.

## Requirements and ownership

| Requirement | PairBlock | Contribution |
| --- | --- | --- |
| PC-REQ-01 | PC-PB-01 | Single worker implementation |
| PC-REQ-02 | PC-PB-02 | Snapshot member reference construction |
| PC-REQ-03 | PC-PB-03 | Retire legacy artifact declarations |
| PC-REQ-04 | PC-PB-04 | Canonical content and callable identity |
| PC-REQ-05 | PC-PB-05 | Verification consolidation and cost |
| PC-REQ-06 | PC-PB-06 | Bound computation identity |
| PC-REQ-07 | PC-PB-07 | Completion and provenance |
| PC-REQ-08 | PC-PB-08 | Storage-independent scientific identity |
| PC-REQ-09 | PC-PB-09 | Canonical graph compilation |
| PC-REQ-11 | PC-PB-11 | Scoped immutable artifact access |
| PC-REQ-12 | PC-PB-12 | Scientific object interface and identity |
| PC-REQ-13 | PC-PB-13 | On-demand stage materialization |
| PC-REQ-14 | PC-PB-14 | Benchmark proof consolidation |
| PC-REQ-10 | PC-PB-10 | End-to-end reduction and parity |

PC-REQ-04 amendment (owner approved): consolidate loader, metric and HTTP
references directly into CallableRef, require explicit symbols and simplify
scalar names without weakening validators. This retires the three former
public type names; records that already specify symbols retain their wire
representation. Omitted-symbol historical records belong to the earlier protocol.

## Roadmap alignment

The canonical IR audit remains the architectural direction. PB-01–03 remove
local duplication; PB-04–05 consolidate content, callable identity and
verification; PB-06 establishes bound computation identity; PB-07 consolidates
completions and provenance; PB-08 separates retrieval location from immutable
scientific content; PB-09 makes the application graph authoritative. PB-10
measures the integrated result, removes superseded protocol paths and checks
scientific parity. Generalized symbolic contracts are outside this refactor.

PB-08 preserves original snapshot coordinates as provenance and resolves
additional locations through verified bindings. It does not yet replace
address-qualified collection references with a universal collection ID.
PB-09 must address duplicate application declarations and realized dependency
bindings, not simply rename their models. Planned same-run and prior-run
references retain their different timing; realized relationships should share
the same producer-result structure where their guarantees agree. Metrics use
common callable identity and computation requirements, but independent metric
execution, measurement and benchmark verification remain distinct.

No separate IR object hierarchy should be introduced merely to reproduce
existing validated records. Consolidation must remove actual construction,
translation or verification duplication.


## Immutable scientific inputs and confirmation (owner-approved extension)

PC-PB-11 through PC-PB-14 extend the existing consolidation contract, not a
separate release. They are prerequisites of final PC-PB-10 acceptance. The
accessor implementation is already in Git; its focused checks are not formal
acceptance. The remaining interfaces and observing tests are planned.

- A file value is its verified byte identity; a bundle is its named relative
  members and their verified content. Exact producer and storage references
  remain independent evidence. A URI is optional syntax, not a new identity.
  Independent metric receipts retain the exact original dependency references.
  The existing resolver locates verified backing copies automatically; the
  user does not manage physical coordinates, copy proofs or verification flags.
- Scientific readers receive objects, not filesystem paths. A single-file name
  and arbitrary materialization directory stop contributing to reuse identity
  only after the stage and metric interface migration. This refines the logical
  structure obligation of PC-REQ-06; bundle member names remain significant.
  Path-dependent Python behavior outside the declared value interface is not
  supported by the cooperative reproducibility contract.
- Bind identities before execution, resolve bytes only as necessary. Opening
  provides a read-only stream and acquires reader protection; closing releases
  access without releasing other readers. Existing workflow and offload policy
  decide eviction. Full scientific verification can still require unread bytes.
- Keep independent confirmation replay of the benchmarked computational graph
  on fixed verified inputs. Share completed proof work inside the existing
  verification session, not independent execution evidence. Preserve policy,
  exact occurrence, freshness, and proof-scope boundaries.

No new storage backend, persistent verification certificate, or unrestricted
public filesystem accessor is authorized. Existing output write sinks and
trusted path-dependent loaders remain internal/explicitly bounded mechanisms.
Retire obsolete identity formats only when the replacement is implemented.
Final validation covers the integrated revision; previous validation remains
regression evidence for its own scope.

## Final pre-release cleanup

The owner approved retirement of automatic unregistered local inventory adoption, five shadow reuse typing protocols, and redundant computation draft subclasses. Publication and verified import establish registered inventories; historical resident directories are not an inventory authority. Concrete reuse-key and candidate builders use the existing evidence module, avoiding circular imports. The stage() constructor still selects its kind from the decorated callable; one computation draft preserves kind-specific config and objective/split constraints, and the canonical decoder produces the existing distinct frozen applications. Download declarations remain separate. These changes do not require users to manage provenance or copy identities.

## Completion

Use the existing protocol, one dependency-ready block at a time. Keep
implementation in Git; no speculative source mirrors. Retain actual focused
gate output, exact tested revision, diff and implementation review. A passing
test is not approval. Final acceptance requires net runtime reduction,
preserved scientific behavior and recorded performance comparison. A size
exception requires the owner's explicit approval, not an altered count.
