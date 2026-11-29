# PC-PB-10 — Final cleanup and release validation

09d was accepted for implementation on measured reduction (33 runtime lines),
reduced nesting, and passing focused checks. Its formal review remains open.

PB-10 removes v1 reuse keys, v2 invocation contexts, provider-neutral cloud
references, and declared-path materialization; retains required semantic source,
lockfile, exact producer, independent confirmation, and recovery checks. Historical
records are not rewritten. Explicit cloud operations are supported operations,
not legacy-only compatibility branches.

Candidate version: 0.4.0, because the protocol and public Python names change
incompatibly. The release has not been published. All active compatibility claims
are documented in docs/releases/0.4.0.md.

Focused observations before final release preparation (same local .venv):
- Cleanup: 296 tests and 15 subtests passed, 139 deselected, 133.46 s.
- Attempt isolation: 130 tests and 15 subtests passed, 76 deselected, 41.82 s.
- Pyrefly: zero errors; Ruff check and format passed.

PC-VR-09 and PC-VR-10 replace planned nonexistent tests with actual workflow,
producer-binding, graph rejection, variant, recovery and legacy-format observers.
The tests are not substitutes for the contract's independent review, repeated
performance observations, external integrations, and final gate receipts.
