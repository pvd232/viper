# Protocol Consolidation — Work Queue

Original baseline: `4f402f91d62e6c388f2d9de199e963aac7b63e79`.
Separate baseline type-check repair: `75e2e239aed71558c2d00b6d4b357023ce632e1f`.

PC-PB-01 through PC-PB-06 have reconstructed implementation commits. These
commits recover review boundaries from accumulated changes; they are not
historical acceptance receipts. Formal gate and implementation-review
records remain pending. PC-PB-07 has its own implementation commit and
[focused validation record](PC-PB-07/README.md). PC-PB-08 unifies exact publication; PC-PB-09 variant configuration, reference-only results and unified producer bindings are implemented; PC-PB-10 retires transitional readers and prepares release validation; formal acceptance is pending.

| Block | Work | Implementation commit | Status |
| --- | --- | --- | --- |
| PC-PB-01 | Single worker implementation | `48f65ed235e121d6c67f2f98c3990323a8b13401` | Reconstructed; review pending |
| PC-PB-02 | Snapshot member reference construction | `5319d2f90f1d75ece6b2afad2ef648d1e11d479e` | Reconstructed; review pending |
| PC-PB-03 | Retire legacy artifact declarations | `88a171388d70e06709ca6d0346c86a544f31eed1` | Reconstructed; review pending |
| PC-PB-04 | Canonical content and callable identity | `1fb88f064a67b80b29c0ae8338f610988c82b380` | Reconstructed; review pending |
| PC-PB-05 | Verification consolidation and cost | `cd65b244e32df5dade4c800b77a554d827a12d3a` | Reconstructed; review pending |
| PC-PB-06 | Bound computation identity | `425d890ef98ab501711b5c72ff08a490c0eb719f` | Reconstructed; review pending |
| PC-PB-07 | Completion and provenance | `8aa3e49`, `8605145` | Implemented; focused checks passed; review pending |
| PC-PB-08 | Storage-independent scientific identity | `e839f0a`, `af635c4` | Implemented; focused checks passed; review pending |
| PC-PB-09 | Canonical graph compilation | 09a: through `822b056`; 09b: `710b910`; 09c: `34cc5e1`; 09d: `0c32ead` | Focused checks passed; independent review and full gates pending |
| [PC-PB-11](PC-PB-11/README.md) | Scoped immutable artifact access | `df88a5a` | Focused 97 tests, Pyrefly and Ruff passed; formal review pending |
| [PC-PB-12](PC-PB-12/README.md) | Scientific object interface and identity | `dc917fb` | Focused and real-workflow checks passed; formal review pending |
| [PC-PB-13](PC-PB-13/README.md) | On-demand stage materialization | `2807113`; 13a: parsimony | Focused checks passed; formal review pending |
| [PC-PB-14](PC-PB-14/README.md) | Benchmark proof consolidation | `db7b465` | Focused and explicit regression checks passed; formal review pending |
| PC-PB-10 | End-to-end reduction and parity | Cleanup and candidate preparation | Final acceptance depends on 13 and 14; rerun integrated gates |

## Current reduction — exact graph publication

Additional cloud publication now checks the original scientific graph and
each exact destination copy, using a shared verification session and the
existing copy journal. Previously completed destination copies are checked
again on graph publication. The separate temporary import, imported-only
reader, and repeated scientific verification are removed. Exact byte identity
and complete membership remain requirements; a cold restore using ordinary
readers remains an independent acceptance test, not a mandatory second
verification on every publication. The active RGP requirements and observers were amended on 2026-12-01 to
describe these exact copies. Historical requirements and receipts remain
preserved, and formal acceptance is still pending.

## Current reduction — shared interfaces and transfers

The typed API and catalog queries are the remaining discovery and execution
surface for MCP; the duplicate resource browser and fixed prompt presets are
retired. CLI output is the same typed result in compact or indented JSON.
Comparison summaries remain available. Catalog synchronization reports the
digest of the observed database without a separate resource-head API.

GCS parallel transfers use the Google SDK with a pinned generation, bounded
workers, and final SHA-256 verification. Hugging Face reads, verification,
and materialization share one streaming integrity check. Both providers share
the temporary-file installation procedure. The artifact store resolves local
and foreign inventories; the run fetcher delegates to it. Explicit foreign
references are available only when the store permits foreign access.

No scientific operation is retired in this pass. Existing verification
requirements still apply; SDK-specific performance and compatibility across
the supported dependency range need release validation. The user-facing
interface changes must be recorded before publishing a release.

## Current reduction — shared validation and execution paths

This pass reduces production Python from 39,161 to 38,161 physical lines
under `src/viper` (1,000 removed), excluding tests and documentation.
Positive additions and moved code are included in these totals.

API failures and exported operation names now have shared owners.
Workspace imports, artifact resolution, runtime verification, cloud
reference construction, locking, and durable file installation reuse
existing implementations. Run, promotion, and portable-export adapters
no longer maintain duplicate representations or forwarding paths.

Draft declarations retain copy isolation while nested draft values remain
editable until saved. Config preflight now validates in the caller process
and working directory, with scoped workspace imports; stage execution
workers remain isolated. API error wording and categories are standardized,
and the cache-only `ArtifactStore.cached_read` helper is retired. Source
retrieval shares the verified file cache instead of maintaining a second
64 MiB byte cache; repeated reads may reread the cached file but do not need
another remote transfer while the verified copy remains available.

All 35 typed operations and their request schemas remain. Scientific
journaling, knowledge capture and retrieval, benchmark verification, and
portable export are preserved. The knowledge-adoption work below remains
a secondary priority.

Validation on 2026-12-01: Ruff, formatting and Pyrefly passed. Eight native
shards ran on Columbia with four concurrent workers, covering all 1,347 selected
unit, contract and non-live integration cases. The initial outcomes were 1,340
passed, four CUDA-dependent skips and three obsolete observer/message failures.
The original receipts retain those outcomes.

The test cleanup removes the source-shape custody observer, the empty-root
worker-diagnostic case, a weak 20-command CLI smoke matrix and duplicate executions
of identical quickstart documentation. It removes 136 test lines while keeping
actual capture, corruption, publication, journaling, knowledge and recovery checks.
The retained stage-selection observer keeps its error-code, byte-identity and
symlink checks without pinning the incidental message wording.

Ten focused checks passed after cleanup, including all changed surviving tests
and documentation/source consistency. The final 1,342-case collection reconciles
exactly with those results and the unchanged successful broad-run cases: 1,338
passed and four CUDA-dependent skips. Every production byte is unchanged from
the full sharded run. The Mac sandbox recovery observer also passed. Release
packaging and live-CUDA gates were not run in this non-release change.

Broad gates now default to the 16 GB Columbia-VM with bounded multi-core sharding.
Audit manifests are stored separately from test workspaces, whose own manifest
files must not enter the shard-coverage audit.

## Current test reduction — 2026-12-01

Baseline `10f8813` contains 44,598 test Python lines. This test-only pass
reduces that to 38,759: 5,839 lines removed (13.1%). Production remains
38,161 lines with identical bytes. Counts include additions and moved helpers,
blank lines and comments; documentation and historical mirrors are excluded.

| Test ownership | Net Python lines removed |
| --- | ---: |
| API, protocol and documentation observers | 1,982 |
| Execution, authoring, runtime and generated projects | 2,157 |
| Storage, provenance and benchmark fixtures | 1,537 |
| HTTP, release metadata and collection maps | 163 |
| Total | 5,839 |

The pass removes duplicate generated-project and execution harnesses, repeated
adapter matrices, obsolete public-name and vocabulary inventories, private
call-count assertions, and repeated cache tests. One recovery test retains
coordinator-loss handling, persisted terminal-verification failure and successful
retry. Canonical cloud publication retains input identity and output publication
checks. Four distinct invocation-evidence mutations survive in a compact verifier
observer. Six benchmark-fixture scenarios produce the same result models and
stored document digests before and after fixture consolidation.

Scientific journaling, knowledge publication and retrieval, independent benchmark
confirmation, corruption rejection, capture, recovery and portable export retain
observers. The knowledge workflow now publishes through the real CLI before
comparing Python, CLI and MCP retrieval. Source/test inventories and incidental
private helper counts are not independent public guarantees. Current contract
bindings point to retained observers; historical generated receipts are unchanged.

The additional audit did not establish a defensible 10,000-line deletion in this
pass. The remaining large execution and verification tests predominantly observe
distinct scientific or recovery behavior rather than the retired duplication.

Validation passed on Columbia: all eight native shards succeeded with four
concurrent workers, heaviest estimated shards first, and isolated audit
manifests. The 1,013 fresh cases finished in 503.216 seconds: 1,009 passed and
four CUDA-dependent cases skipped. Ruff, formatting, Pyrefly and the exact
shard-coverage audit passed. The current 1,201-case CPU selection reconciles to
1,197 passed and four skips after reusing the 188 unchanged successful cases.
Their test bodies, common helpers and module values were checked against the
committed baseline before reuse. Production and test bytes match the validated
candidate. Release packaging and live-CUDA gates were not run in this test-only
change. The [validation receipt](../../evidence/test-pruning-20261201.json)
records counts, source/test digest and individual shard-result hashes.

## Current production reduction — 2026-12-01

Baseline `7c22ca5` contains 38,161 production Python lines. This pass reduces
that to 37,145: **1,016 net lines removed (2.66%)**. The diff removes 1,507
lines and adds 491. Test Python separately falls from 38,759 to 38,324
(**435 net lines removed**). Counts include blank lines, comments, additions
and moved code. Documentation and historical mirrors are separate.

| Implementation ownership | Net production lines removed |
| --- | ---: |
| Shared immutable-plan preflight | 350 |
| Runtime, path and scientific verification | 245 |
| GCS publication and storage observers | 159 |
| Execution coordination and publication journal | 176 |
| API serialization and authoring adapters | 86 |
| Total | 1,016 |

Preflight shares the existing plan verifier. Runtime and metric consistency
checks have shared owners; downstream verification consumes already established
plan/attempt relationships. Direct attempt execution replaces the forwarding
module. Stage workers own launch-time byte and input-binding checks. The
publication journal has one inventory-based resumable path and shares file
locking. GCS complete publication owns upload and manifest assembly; the
orphaned low-level copy/upload/seal routes are retired.

Scientific journaling, knowledge capture/search, independent benchmark
confirmation, provenance, recovery, portable export and verified artifact access
remain. Independent reviews traced removed checks to their retained upstream
owners, including full versus structural proof and exact producer occurrence.
The [unreleased notes](../../docs/releases/unreleased.md) record diagnostic,
JSON-format, path-resolution and private progress-file changes.

Columbia validation covers all 1,196 current CPU-eligible cases with fresh
results: **1,192 passed and four CUDA-dependent cases skipped**. Eight native
shards ran with four concurrent workers in 1,483.253 seconds, averaging 3.66
CPU cores. Ruff, formatting, Pyrefly and exact shard coverage passed.

The initial run recorded 1,189 passes, four skips and three failures caused by
two retired diagnostic expectations. All three observers passed after those
expectations were updated; the configuration observer retains all four of its
tampering subtests. Every production byte matches the full run. A retired GCS
observer binding and two current contract references were also refreshed.
The [validation receipt](../../evidence/production-pruning-20261201.json) retains
the original outcomes, focused replacements, candidate hashes and result hashes.
Release packaging, live CUDA and live remote-provider gates remain outside this
maintenance pass.

## Current follow-up — independent cloud interfaces

Baseline `238a0f2` retains cloud helpers after a consumer audit. This follow-up
assesses each interface by its distinct VIPER capability and maintenance cost.
Downstream callers supply migration evidence; they impose no separate retention
requirement.

The publication journal and saved-copy rechecks use `ViperCloud.verify_copy()`
as the shared owner of complete destination and payload validation.
`manifest_matches()` owns destination identity and inventory comparison, and
`verify_file()` retains integrity-only access to one exact file. The duplicate
journal verification methods are retired. Forwarding `resolved_files()`,
`for_snapshot()` and `file_ref()` helpers give way to `publish()` plus the
existing reference constructors. The [API reference](../../docs/reference/api.md#vipercloud)
records the migration paths.

This follow-up removes **78 production Python lines**, from 37,145 to 37,067,
and **24 test Python lines**, from 38,324 to 38,300. Columbia validation covers
907 selected cases: **903 passed and four CUDA-dependent cases skipped**.
The complete fast gate and affected cloud integrations ran in eight native
shards with four concurrent workers; the strengthened recovery observers and
eight additional fixture consumers passed in four follow-up shards. Ruff,
formatting, Pyrefly and exact shard coverage passed. The
[validation receipt](../../evidence/cloud-consolidation-20261201.json) records
the frozen byte identity, commands and results. Remaining unrelated integration,
live-provider, live-CUDA, packaging and hosted-CI gates are outside this follow-up.

## Deferred — knowledge adoption (2026-12-01)

Keep this secondary to reducing duplicate implementation paths. Preserve
scientific journaling, knowledge search, and their evidence requirements.

- Establish a library-owned capture and retrieval baseline with the existing
  [journal example](../../examples/journal_search.py) and
  [knowledge example](../../examples/knowledge_search.py). Record hypotheses
  and controls before execution, publish reviewed notes against the correct
  completed run afterward, and retrieve relevant evidence before the next
  experimental decision. Backfill earlier notes only where their evidence and
  run associations can be established. Consumer adoption can follow this baseline.
- Automatic capture and the explicit `publish_run_journal` operation currently
  both read `experiments/<experiment_id>/JOURNAL.md`. First consider adding an
  optional workspace-confined document path to that operation, including its
  Python, CLI, and MCP interfaces, rather than introducing another ingestion
  implementation. Retain the exact source bytes, passage offsets, and linked
  evidence. `publish_knowledge` already accepts manually structured records;
  `knowledge_refresh` indexes published records rather than ingesting files.
  For documentation independent of a run, assess the existing evidence types
  before designing a separate endpoint; never fabricate a run association.
- Establish a baseline with saved decisions, retrieved passages, and verified
  outcomes. Compare decisions made with and without retrieval against the same
  criteria. Keep generated claims proposed until reviewed, and validate their
  scientific content separately from semantic similarity. This baseline measures
  iterative research improvement; any model self-improvement claim needs separate
  evidence.

No endpoint or ingestion changes are approved by this bookmark alone.
