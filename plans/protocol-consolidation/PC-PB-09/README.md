# PC-PB-09 — Canonical graph compilation

## Step 1: Variant configuration ownership

Baseline: 073b0e1 (PB-08 ledger). The selected concrete stage specification
owns its configuration values. VariantSpec v3 keeps factor selections and
one canonical digest per computation stage, committing to both kind and
validated config. The binding is independent of run-specific paths and IDs.
Five duplicate variant-stage config models and their construction branches
are removed. The digest uses the same validated base configuration as the
frozen stage, including defaults when an authored subclass customizes
serialization. No reader or compatibility alias for the replaced v2 variant
format is added. Historical v2 variant records belong to their producing
protocol; no historical record was rewritten.

Evidence:
- Authoring, protocol, config contract, run-plan relationships and inspection:
  165 passed, 9 subtests (before final custom-serializer normalization).
- Final protocol and focused variant relationship/stability checks:
  76 passed, 11 subtests (overlaps the first selection).
- Actual documented variants.py workflow: 1 passed in 232.01s. Four runs
  across two variants and two replicates, with prepare and train stages;
  expected distinct model results preserved. The workflow began before the
  custom-serializer normalization correction. All four completed plan
  records were rechecked against the final digest implementation and matched.
- Pyrefly, Ruff and formatting checks passed.

Runtime reduction for this increment: 69 lines. Local audit of all four
real runs: .viper/audits/pb09-variant-config/variant-workflow.json.

This is not the complete canonical graph. Next remove duplicate embedded
stage specifications in completion records by binding each completion to its
exact frozen application, and consolidate realized same-run/prior-run result
relationships. Preserve all existing scientific validation and execution
evidence. Final graph compilation, representative benchmark/fan-out parity
and independent review remain outstanding.

## Step 2: Reference-only stage results

StageResult v3 records application: ResolvedFileRef instead of the full
StageSpec. Result parsing checks local fields without fetching a specification.
Scientific verification checks the exact application reference against the
selected run plan and applies the former cross-record validators to the
already loaded stage specification. No hidden hydrated specification and no
legacy embedded-spec reader. Execution and reuse reference the frozen plan
member; publication follows that reference; restore checks the application
and the output declarations before materialization. Inspection reports
configuration differences from the authoritative stage_specs view.

Validation:
- Broad working-tree selection: 213 passed, 15 subtests; one failure in the
  original mixed-storage test fixture, which relocated the plan reference
  without changing its stage application references. The corrected fixture
  authors the GCS plan at the outset and passed the targeted rerun.
- Targeted wrong-application and corrected mixed-storage checks: 5 passed.
  Rejects altered digest, size, address, and substituted application.
- Final focused protocol/relationship/diagnostic/API selection: 99 passed,
  13 subtests (overlapping the broad selection).
- Executable stages.py and evaluation.py: both passed (505.65s combined),
  including the independent benchmark confirmation.
- Saved real four-stage pipeline restoration: passed. All four result records
  have only their exact application reference; no embedded spec.
  Local audit: .viper/audits/pb09-application/pipeline.json.
- Pyrefly (0 errors), Ruff, docstrings, formatting and diff checks passed.

Runtime change for this increment: +35 lines; cumulative reduction since
4f402f9 is 870 lines. Cross-record checks were relocated, not discarded.
On the four-stage pipeline, equivalent re-encoding with embedded specs
totals 43,648 bytes, compared with 39,669 actual reference-only bytes.
This is a representation comparison, not a separate baseline execution.

Full-suite candidate-bound validation and independent review remain outstanding.

## Step 3: Unified resolved producer-result bindings

Baseline: a9274c4. StageResult schema v4 keeps the exact reference-only
application design. Both FutureInputRef and StoredInputRef now resolve to
ResolvedProducerInputRef, identifying the immutable producer result occurrence
and selected output. A prior-run binding additionally preserves the exact
resolved pointer file; a same-attempt binding must not carry a pointer.
ResolvedExternalInputRef remains the captured-file case. Planned input types
retain distinct selection and timing semantics. No v3 compatibility reader
or historical-record rewrite is introduced.

Execution shares producer artifact materialization, content identity, and
verified metric input references. Full verification checks exact producer
and output selection, planned pointer location and pinned pointer identity;
bounded attempt verification also checks same-attempt producer order and
identity. Download-root traversal shares producer selection verification
and the walk after selection, preserving the separate pointer evidence edge.
Publication follows the existing typed reference graph; restore retains its
application and artifact verification boundary, not full run verification.

Focused validation: all 9 new producer-binding roundtrip and substitution
cases passed in 59.12s. Ruff and Pyrefly (zero errors) passed. An earlier
working-tree revision passed 132 tests and 15 subtests; it is not a final
candidate receipt. Full unit/contract and executable fan-out/evaluation
checks have been initiated; their results and independent review are pending.

Runtime: +11 lines in this increment; 91 files, 39,824 lines, a cumulative
reduction of 859 lines against 4f402f9. Tests: 78 files, 39,003 lines,
counted separately. The explicit provenance checks are retained. The frozen
implementation/test/doc diff and raw gate logs are under
.viper/audits/pb09-producer/. Candidate diff SHA-256:
ccc29aa1c77e9cc38994e65e79d48d1c513bb4f2ebc57dede39014fb0aab2249.

Independent implementation review was submitted using the installed MAO
controller, job 021363922c2348cab7c902640bb3a3a5. No approval is established
by submission. PC-VR-09 observer binding and formal acceptance, and PC-PB-10
controlled performance comparison, complete release validation, JEP/RICO
integration and legacy identity retirement remain outstanding.

## Step 3 review repair

First candidate: 69f31c3 (frozen implementation diff identified above).
Independent GPT-6.2 Thinking Max reviewer returned request_changes: a nested
prior-run producer could contain an unchecked stored binding. Review receipt:
.viper/audits/pb09-producer/independent-review.json; native conversation
6b0ba0a4-ea60-83ea-b09f-f11291bdef62. Before editing, interrupted the old
candidate's broader gates: unit/contract 458 passed, 4 skipped, 256 deselected;
fan-out/evaluation selection 1 passed (fan-out), evaluation interrupted.
These are incomplete superseded-candidate results, not final passes.

The repair validates stored pointer selection metadata throughout the reachable
producer graph using the same occurrence selector as full verification. It
caches only completed proofs under the verification policy and rejects an
active-run cycle. It does not read artifact payloads or execute nested
benchmark verification; full consumption retains the existing benchmark and
payload checks. This preserves the bounded structural verification boundary.
The focused selection (nested valid/forged bindings, cache reuse, direct
binding checks and structural payload exclusion) passed 15 tests, 90 deselected
in 60.07s. The separate active-cycle observer passed. Ruff and Pyrefly passed
(zero errors). Repair diff SHA-256:
2d0bd09d5cb8d72305ac95a3f3a26472b03ad875e31b6923f2f14fed634d7338.
Runtime now 39,881 lines (91 files), net reduction 802 lines from original
baseline. Tests 39,120 lines (78 files). Final candidate review and full
validation remain open; the original reviewer has not approved the repair.


## Step 4a: Common graph operations checkpoint (end of PB-09a)

Baseline: b0741dc. Common producer output selection now lives in
bind_producer; full, bounded and same-attempt verification share the producer
input enumeration and verification operation. Download-source verification
and execution use the same output selection check. RecordResolver introduces
session-local immutable record decoding for run plans, stage specifications,
attempts and stage results. The distinct proof scopes remain unchanged.

This is a checkpoint requested by the owner before broader recursive graph
verification. No persisted format, computation identity algorithm or scheduler
change is included. Download ancestry traversal and structural proof traversal
still retain separate caches and walks; their consolidation is the next step.
The original narrow public verification operations remain callable.

Validation: Ruff lint/format passed; Pyrefly reported zero errors. The focused
six-module non-integration selection passed 132 tests and 15 subtests, with one
failure caused by an incomplete mocked attempt/run fixture. The fixture was
updated without changing production code and the single failing test passed
on rerun. Raw logs: .viper/audits/pb09-operations/checkpoint-focused.log and
checkpoint-fixture-rerun.log. Full integration and independent review remain
open. Runtime: 39,896 lines, 91 files (+15 from b0741dc; 787 fewer than the
original 40,683-line baseline). Net reduction for step 4 is not established.


## PB-09b: Recursive graph verification

Owner-approved implementation split: PB-09a ends at 822b056, including the
canonical representations, producer binding, and initial record resolver.
PB-09b begins from that exact commit. These are implementation increments
within the existing PC-PB-09 acceptance boundary, not new accepted contracts.

A single private proof-walk mechanism now memoizes successful recursive
proofs and detects active dependency cycles. The full reused-run proof,
bounded structural producer proof, and selected Download-root proof use
separate instances. They share immutable record decoding within the audit;
a decoded record is not itself a successful scientific proof. The bounded
proof still excludes unrelated artifact bodies, and full verification still
checks all recorded attempts and independently verifies reuse evidence.
Download-root traversal resolves reached stages lazily, without recursively
preloading a second copy of the selected ancestry. The existing application
and binding validators, exact producer selection, pointer evidence, reuse
relationships, and specialized benchmark checks remain in place.

No persisted graph or new identity algorithm was introduced. Computation,
provenance, and storage dependency graphs retain their different meanings.
This is recursive verification, not a recursive scheduler. Full verification
does not silently turn every stored-input edge into a full scientific audit
of every upstream run; it composes the existing proof obligations.

Runtime Python physical lines: 39,896 at the end of 09a; 39,745 after 09b
(151 fewer). PB-09 as a whole is down 102 lines from 39,847. The original IR
baseline was 40,683, making the cumulative reduction 938 lines. Counts use
the existing tracked src/viper Python files; tests are counted separately.

Validation: seven-module focused selection passed 146 tests and 15 subtests,
148 deselected (100.98 s); the shared-record observer was then expanded to
cover structural preverification plus Download-root traversal, and both
parameterizations passed (1.89 s). Ruff and Pyrefly passed (zero type errors).
The raw logs are under .viper/audits/pb09b/. No final acceptance claim:
independent implementation review, full integration and release gates, and
controlled baseline/candidate performance comparison remain outstanding.


## PB-09c: Semantic model naming

Owner-approved names distinguish the entire frozen stage application family
from its definitions and results. StageApplication, ComputationApplication,
and the six concrete Application types replace their Spec names.
StageApplicationUnion replaces Spec. RunPlan, RunResult, RunPlanRef,
RunResultRef and StageResultRef replace the corresponding earlier names.
The existing execution wrapper becomes RunExecutionResult to avoid an
ambiguous second RunResult class. StageId, StageResult, ComputationResult,
DownloadResult, and scientific identity semantics remain unchanged. No
compatibility aliases, persisted field changes, or protocol version changes.
Python imports and CLI/MCP schema lookup names change; the migration is
recorded in the unreleased notes. Historical records remain intact.

The pinned built-in config source file was left byte-identical to 710b910;
its legacy EvalSpec diagnostic wording remains intentionally unchanged.
An initial uncontrolled fixture regeneration yielded differing digests.
With identical hash seed and pinned source, a fresh fixture audit against
an exported 710b910 baseline yielded identical digests, sizes, and addresses
for 59 run and 76 benchmark fixture members, and identical terminal and
benchmark document digests. Evidence is retained in .viper/audits/pb09c/;
this is fixture parity, not live cross-version verification of every record.

Ruff and Pyrefly passed. The naming, authoring, schema, documentation and API
selection passed 229 tests and seven subtests before preservation of the
config source. The final verification, config, public API and benchmark
selection passed 92 tests and eight subtests (66 deselected, 96.24 s).
These selections overlap. Runtime source 39,755 physical lines across 91
files (+10 from 09b; net -92 over PB-09 and -928 over the original baseline).
This is semantic readability work rather than a runtime reduction. The
conditional session restructuring is not included in this commit; it must
justify its own size and readability impact. Independent review, full
integration, external consumer migration and PB-10 remain outstanding.


## PB-09d: Conditional verification session

Baseline: 34cc5e1. Retain the session because it removes 33 runtime lines,
replaces the four recursive closure definitions in full and producer proof
coordination with named methods, and reduces the private full verifier's
state parameters to one session. The record resolver and structural and full
proof caches retain separate roles. Download-specific traversal remains local
to its receipt builder; specialized scientific validators remain functions.
No wire format or policy changes. Focused regression selection: 146 passed,
149 deselected, 15 subtests passed (106.12 s); Pyrefly and Ruff passed.
Runtime: 39,722 lines, 91 files (-961 from the original baseline).
Independent review and full integration remain open for PB-10.
