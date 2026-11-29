# PC-PB-11 — Scoped immutable artifact access

Implementation commit: `df88a5ab7b9b060d0c729083cf522a5795c55d73`.
Focused tests: 97 passed; Pyrefly and Ruff passed. Formal implementation review and exact-revision gate remain open.

See the [contract package](../../../contracts/protocol-consolidation.toml) for the authoritative requirement, dependencies and verifier.

Expose FileObject and immutable bundle-member mappings through the existing resolver. A file's scientific identity is its byte count and SHA-256, distinct from exact occurrence provenance and storage location. Binding a saved artifact checks exact producer, role where applicable, inventory and benchmark requirements without fetching its selected payload solely to create a handle. Opening resolves and verifies bytes with existing reader protection and returns a seekable read-only stream without a filesystem pathname. Closing the stream must not release protections held by another reader or enclosing workflow. Retention and successful verified publication still govern eviction. No separate store or URI registry.

## Observing checks

- `tests/test_shared_storage.py::test_scoped_stream_restores_cloud_payload_once`
- `tests/test_offload_workflow.py::test_artifact_object_binds_before_opening_selected_payload`
- `tests/test_offload_workflow.py::test_reference_selection_keeps_the_benchmark_estimator_guard`
- `tests/test_shared_storage.py::test_corrupt_registered_original_is_reported`

No formal acceptance receipt is claimed. Use the exact integrated revision and the existing PairBlock protocol when eligible.

PB-13a consolidates external and worker object construction into the common artifact member/value helpers. See [PB-13](../PC-PB-13/README.md).
