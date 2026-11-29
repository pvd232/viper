# PC-PB-08 — Storage-independent identity

## Step 1: Synchronous single-run promotion

Baseline: 8605145 (PC-PB-07 follow-up). Replace the three-argument
promotion path with exact snapshot publication through the native
publication journal, original inventory bindings, portable receipts, and
independent verification of imported copies. The returned cloud reference
retains the source terminal document's size and digest. The portable receipt
is required on a machine without the original registry. No eviction is
requested and no historical immutable records are rewritten.

The new publisher was exercised with a saved, real two-run evaluation
workflow: prior data and split artifacts, reused candidate training,
evaluation, and independently executed confirmation. All 26 exact copies
(70 members) were restored and the benchmark verified with its original
workspace unavailable. The public single-run promotion entry point also
preserved the candidate's terminal hash. These tests used an in-memory
cloud provider and actual VIPER computation and verification.

Focused pytest checks: 2 passed (download-rooted failed-attempt recovery and
promotion/restoration; rejection of an absent original binding despite
identical resident bytes). Pyrefly: zero errors. Ruff and docstring checks
passed. Previous audit: 123 storage tests and 17 promotion tests passed;
those are pre-change results, not post-change qualification.

This is an intermediate implementation, not PB-08 acceptance. The bounded
multi-host worker still uses the prior graph rewriting and comparison path.
It must be switched to the exact publication path with its resource limits
and recovery checks before deleting the obsolete rewriting machinery.
Full-suite and independent implementation review remain outstanding.

## Step 2: Unified bounded and single-run exact publication

Both public paths use the same graph publisher and exact-copy journal.
The bounded worker checks transfer budgets and validates imported copies in a
fresh temporary store. Portable publication receipts preserve original file
and collection membership, including pinned Git membership. Successful
publication registers verified destination bindings; the old graph rewriting
and graph comparison implementation and non-exact journal mode are removed.
Mixed local/cloud addresses are now checked for actual reachability rather
than rejected solely for mixing address types.

Evidence from the saved, actually executed evaluation workflow: two simulated
target hosts (GCS and Hugging Face), 26 exact snapshot copies and 70 members
per host, original run/benchmark bytes preserved, independent confirmation
and reuse verified after the original workspace was made unavailable.
Completed publication was rechecked without additional uploads. Peak
staging/cache usage reported by the bounded worker was 543,798 bytes per host.
The saved audit script and result are in the local ignored
`.viper/audits/pb08-20261128/` directory; the test used local simulated cloud
services, not live provider credentials.

Focused validation (working tree, no full-suite or independent review claim):
- Final cloud service, offload recovery, storage registry, offload cleanup,
  supporting-root round-trip, changed-snapshot rejection and mixed-storage
  reachability selection: 122 passed in 71.57s.
- Actual numerical-model interrupted publication, resumption, fresh-process
  recovery and negative cases: 1 passed in 184.37s.
- Three mixed-backend publication/resource-limit cases passed on replay of
  saved actual execution fixtures after removal of the mixed-address
  heuristic. Earlier integration failures were investigated; supporting
  root deserialization was corrected and the full numerical recovery test
  was rerun with a fresh fixture.
- Both-host saved benchmark check: 1 passed in 188.42s before the final
  supporting-root union-order correction (typed benchmark round-trip and
  final plain/typed supporting-root round-trip both passed).
- Ruff, docstrings, formatting, diff whitespace and Pyrefly passed.

Reproduction of the final focused selection:

```sh
python -m pytest -q -p no:cacheprovider --tb=short \
  tests/test_cloud_service.py tests/test_offload_recovery.py \
  tests/test_storage_registry.py tests/test_offload_cleanup.py \
  tests/test_run_execution.py::test_promotion_inventory_preserves_supporting_root_types \
  tests/test_run_execution.py::test_republication_rejects_changed_snapshot \
  tests/test_verification_acceptance.py::test_mixed_storage_verification_requires_reachable_attempt
python -m pytest -q tests/test_run_execution.py::test_copy_worker_resumes_and_restores_a_model
```

Runtime source: 526 fewer lines across PB-08 relative to 8605145;
836 fewer relative to 4f402f9 (39,847 lines across 91 Python files).
This does not yet eliminate address-qualified collection identifiers.
Full-suite validation, independent implementation review, and integrated
PB-10 acceptance remain outstanding.
