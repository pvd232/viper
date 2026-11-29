# PC-PB-12 — Scientific object interface and identity

Approved design; implementation and observing tests are planned, not passed.

See the [contract package](../../../contracts/protocol-consolidation.toml) for the authoritative requirement, dependencies and verifier.

Replace paths exposed as scientific input values with FileObject and immutable exact-member bundle mappings, including stage and metric input access. Keep writable output sinks and internal filesystem access separate. No public path() or PathLike conversion for scientific input objects. Treat path, host, descriptor and incidental execution metadata dependence as outside the cooperative scientific callable contract; do not claim a sandbox. Resolve the complete named input binding before execution and preserve producing occurrences separately. Only after all affected scientific read boundaries obey that contract, version StageReuseKey to remove arbitrary consumer directories, single-file names and physical locations from input identity. Include input names, roles, exact content identities and bundle-relative membership and structure. Retire prior identity algorithms without rewriting evidence. Preserve loader trust, metric semantics, exact producer selection, and explicit output specifications. Adapt path-dependent libraries only inside their trusted loader or access boundary; no general public escape hatch.

## Observing checks

- `tests/test_worker.py::test_stage_inputs_are_read_only_objects`
- `tests/test_worker.py::test_scientific_input_rejects_path_coercion`
- `tests/test_protocol.py::test_bound_computation_identity_rejects_changed_argument`
- `tests/test_verification_acceptance.py::test_stage_reuse_rejects_each_severed_relationship`

No formal acceptance receipt is claimed. Use the exact integrated revision and the existing PairBlock protocol when eligible.
