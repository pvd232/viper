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
