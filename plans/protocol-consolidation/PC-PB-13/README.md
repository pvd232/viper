# PC-PB-13 — On-demand stage materialization

Implemented; focused observing checks passed. Integrated acceptance and independent review remain pending.

See the [contract package](../../../contracts/protocol-consolidation.toml) for the authoritative requirement, dependencies and verifier.

Bind immutable input identities and exact source selections before execution or reuse. For produced inputs, defer payload materialization to actual access wherever required provenance, integrity, loader and verification obligations permit. Do not create a second stage-specific copy of a resident file, assemble an unused bundle, or require unused payload transfers merely to build a callable context. External inputs must still be captured and sealed when required; independently verifying a complete run may read payloads not consumed by the callable. Use the existing shared cache and reader/retention lifecycle, including error cleanup, cross-process protection, and durable cloud proof before eviction. Do not silently change default offload settings. Record operation counts for a controlled cache-miss, shared-reader and unused-input workflow.

## Observing checks

- `tests/test_run_execution.py::test_stage_does_not_materialize_unused_bound_input`
- `tests/test_offload_workflow.py::test_object_open_rejects_corrupt_payload`
- `tests/test_storage_readers.py::test_overlapping_workflows_keep_independent_reader_holds`
- `tests/test_offload_cleanup.py::test_every_target_needs_final_and_data_proof`

No formal acceptance receipt is claimed. Use the exact integrated revision and the existing PairBlock protocol when eligible.

## Implementation evidence

The focused checks listed above passed, as did both existing eager-materialization regressions (six tests total). The unused-input observer binds two sealed values with one payload unavailable, observes zero resolver-path calls during binding, and observes exactly one call when reading the selected value. Opening the unavailable value fails. Pyrefly reported zero errors; Ruff lint and formatting checks passed.

Prior-run evidence preflight, declared-file observation, and recomputed-metric path dependencies retain eager access where required. Final verification can inspect unused payloads. No default offload policy changed. Full comparative operation-count and timing gates remain pending.

## PB-13a — Object-access parsimony

Baseline: 2807113. Consolidate artifact member projection and object construction
for external access, stage and metric workers, and reuse identity. Remove the
metric-only materialization requirement, directory-path handoff and private
logical-path fallback. Recomputed metrics retain exact dependency receipts and
verify every dependency in each independent subprocess. Existing declared-file
observation retains its physical access mapping; external capture and prior-run
preflight retain their verification obligations. Child resolvers inherit the
existing publication-target configuration. No persistent protocol or offload
setting changes.

Measured runtime diff: +157/-206, net -49 (39,687 lines, -996 against 4f402f9).
Focused tests: 135 passed and 7 subtests passed (94.83 s). Both real worker
regressions passed (141.10 s): cloud recomputed metric and destination-independent
input objects. Pyrefly, Ruff and format checks passed. Full integrated validation,
controlled I/O measurements and independent
review remain required before release.
