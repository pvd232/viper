# PC-PB-14 — Benchmark proof consolidation

Approved design; implementation and observing tests are planned, not passed.

See the [contract package](../../../contracts/protocol-consolidation.toml) for the authoritative requirement, dependencies and verifier.

Retain simple independent full replay of every computational stage of the benchmarked run and selected model/prediction/metric parity. Fixed verified inputs are the boundary of the claim; do not recursively rerun their historical producers. Reuse of computation cannot count as independent confirmation. Share the existing verification session across candidate, confirmation, and benchmark-certified artifact selection where exact references, proof scope, trust policy and freshness permit. Verify shared immutable dependencies once per applicable scope; retain distinct structural, payload and independent execution proofs. Verify exact occurrence, measurement and journal evidence, external captures and required Download closure; do not introduce persisted trust certificates or weaken verification across sessions. Compare operation counts and timings with fixed scientific outputs; reject machinery that merely relocates redundant work.

## Observing checks

- `tests/test_verification_acceptance.py::test_benchmark_verification_shares_immutable_proofs`
- `tests/test_verification_acceptance.py::CompleteProvenanceAcceptanceTests.test_strict_benchmark_rejects_reused_confirmation_computation`
- `tests/test_verification_acceptance.py::CompleteProvenanceAcceptanceTests.test_strict_benchmark_rejects_corrupt_confirmation_journal`
- `tests/test_verification_acceptance.py::CompleteProvenanceAcceptanceTests.test_strict_benchmark_rejects_a_metric_receipt_mismatch`

No formal acceptance receipt is claimed. Use the exact integrated revision and the existing PairBlock protocol when eligible.

## Implementation observations

One verification session now supplies the candidate, independent confirmation,
shared structural producers, and benchmark-certified pointer checks. The
session caches completed benchmark proofs by exact result reference and rejects
active proof cycles; public entry points still establish a fresh audit. The
existing independent confirmation execution path and acceptance criteria remain
unchanged. The new regression observes one full candidate traversal and unique
structural producer traversals when verifying a benchmark-certified artifact,
then confirms that a separate audit rejects a corrupted benchmark record.

Validation: 54 tests and 8 subtests passed (70 deselected), 122.66 s, in the
contract-tier benchmark/verification selection. Three explicit proof-sharing,
execution-assembly and fresh-audit observers passed in 52.58 s. Pyrefly, Ruff,
and formatting passed. Runtime diff: +83/-72 lines. Retain separate proof scopes;
controlled timings, full integrated gates and formal review remain pending.
