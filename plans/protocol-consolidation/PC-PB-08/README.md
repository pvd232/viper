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
