# PC-PB-13 — On-demand stage materialization

Approved design; implementation and observing tests are planned, not passed.

See the [contract package](../../../contracts/protocol-consolidation.toml) for the authoritative requirement, dependencies and verifier.

Bind immutable input identities and exact source selections before execution or reuse. For produced inputs, defer payload materialization to actual access wherever required provenance, integrity, loader and verification obligations permit. Do not create a second stage-specific copy of a resident file, assemble an unused bundle, or require unused payload transfers merely to build a callable context. External inputs must still be captured and sealed when required; independently verifying a complete run may read payloads not consumed by the callable. Use the existing shared cache and reader/retention lifecycle, including error cleanup, cross-process protection, and durable cloud proof before eviction. Do not silently change default offload settings. Record operation counts for a controlled cache-miss, shared-reader and unused-input workflow.

## Observing checks

- `tests/test_run_execution.py::test_stage_does_not_materialize_unused_bound_input`
- `tests/test_offload_workflow.py::test_object_open_rejects_corrupt_payload`
- `tests/test_storage_readers.py::test_overlapping_workflows_keep_independent_reader_holds`
- `tests/test_offload_cleanup.py::test_every_target_needs_final_and_data_proof`

No formal acceptance receipt is claimed. Use the exact integrated revision and the existing PairBlock protocol when eligible.
