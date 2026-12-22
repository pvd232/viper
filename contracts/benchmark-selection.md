# VIPER benchmark publication and selection

execution_mode = "relaxed"

Approved scope is the six sections of the December 22 design in this thread. One project may endorse any verified result explicitly. Selecting the scientific winner, changing historical experiments, cloud publication, model deployment and release management remain separate decisions. Existing execution records retain their location and identity. All paths below are relative to the selected Git workspace. The contract applies to a local filesystem supporting advisory locking, same-directory atomic replacement, hard links and directory sync. Writers use this API and share the lock. Filesystem administrators, hostile concurrent path replacement and rollback of a whole workspace are outside this storage model.

## BP-01 — Directory structure

Owner — viper.benchmarks storage. Depends on BP-03.
Acceptance — Default to benchmarks/results/ for immutable content-addressed publications, benchmarks/specifications/ for exact verified evaluation rules and benchmarks/current.json for the default head. Leave declarations and original experiment evidence where VIPER wrote them. Equal content is idempotent. Reject conflicting or altered bytes at a reserved address.
Checks — Inspect paths, digests, repeated and conflicting writes and unchanged original records. Lean models append-only publication with publication_preserves and publish_new.

## BP-02 — Public API

Owner — viper.benchmarks. Depends on BP-01 and BP-05.
Acceptance — Support publish(result), pin(result), current(), history(), verify() and aggregate(confirmations, metric=..., reduction="mean"). Accept native execution confirmations and canonical receipt paths. Return durable identities reusable across processes. Retain every run, seed, receipt digest, selected metric and score. Compute the exact rational mean of finite candidate binary64 values and round once for display. Reject empty, duplicate, failed, inconsistent, missing-metric and unsupported reductions. Allow independent named selections and recovery of previous selections.
Checks — Exercise single publications, multi-seed aggregation, independent arithmetic, invalid input, history and repinning. Lean aggregate_members and mean_exact cover the member sequence and arithmetic.

## BP-03 — Configurable defaults

Owner — settings in viper.benchmarks. Depends on none.
Acceptance — Read optional [benchmarks] directory, results, current and name from viper.toml. Default to benchmarks, results, current.json and current. Allow a per-call selection name. Resolve overrides deterministically. Keep paths within the workspace and distinct. Reject unsafe names, reserved collisions and unknown keys, including attempts to disable verification, immutability or history.
Checks — Test defaults and each override, isolation, traversal, symlinks and prohibited switches. Lean resolve_default and resolve_override establish precedence on validated settings.

## BP-04 — CLI

Owner — viper.cli and viper._benchmark_cli. Depends on BP-02.
Acceptance — Expose viper benchmarks publish, pin, current, history and verify. Use the same checks as Python. Accept a workspace, names and multiple receipt paths for a mean. Return machine-readable identities and nonzero failures. Existing singular benchmark execution remains intact.
Checks — Execute all five commands across processes, including rejected publications and missing pins. Lean dispatch_matches relates each command to its corresponding operation on decoded inputs.

## BP-05 — Guarantees

Owner — viper.benchmarks with VIPER verification. Depends on BP-01.
Acceptance — Re-establish original independent evidence before admitting or resolving records. Only verified and passed receipts qualify. Reject substituted bytes, incompatible benchmark specifications and mismatched selected metric definitions. Never promote on score alone. Only a published result may be pinned. Serialize promotions, atomically replace one named pointer, retain the previous immutable event chain, keep other selections untouched and reject corrupt references. A failed head replacement leaves the old selection readable.
Checks — Test forged results, damaged evidence, mismatched specifications, concurrency, interrupted publication, interrupted promotion and deliberate selection of a lower score. Lean admit_iff, reject_unverified, reject_incompatible, promote_requires_published, promoted_head, independent_name and preserves_history cover these transitions.

## BP-06 — Lean guarantees

Owner — lean/BenchmarkSelection.lean and the Python correspondence checks. Depends on BP-01 through BP-05.
Acceptance — Prove publication immutability, uniqueness per name, referential integrity, promotion history preservation, membership and arithmetic, and rejection of unverified substitutions. Include accepted and rejected witnesses and audit transitive axioms. Connect the abstract transition rules to real verification, serialization and filesystem tests. Identify assumptions and distinguish proof from empirical evidence.
Checks — Replay Lean, run the executable correspondence cases and production tests, audit theorems and record the exact revision and outputs. Theorems unique_current, referential_integrity, published_stays_valid and the BP-01 through BP-05 theorems cover this section. Atomic filesystem primitives, authentication of inputs by the existing verifier, digest integrity, decoding and Python execution are tested boundaries, outside the Lean kernel.

## Review amendments

- BP-01 and BP-05 require directory entries to be synced on retry, including entries left by an earlier interrupted operation. A failure after pointer installation reports the installed event ID and uncertain durability. Detecting replacement of a pointer by an older valid pointer requires an external record of the expected event.
- BP-02 and BP-04 constrain implicit source approval to the active checkout's Git history. Explicit approval lists the origin and each additional repository. Recheck a native receipt through the real verification session.
- BP-03 keeps per-name addresses stable across changes to the default name. Selection names remain distinct on case-insensitive volumes.
- BP-06 binds the replay to the selected metric ID and reduction. Verification and promotion check the current evidence for every affected history entry. Receipt verification, filesystem durability and local source access remain runtime obligations.
