# Benchmark publication execution

The terminal outcome is an explicit, recoverable selection of a verified single or grouped result. The approved [contract](../contracts/benchmark-selection.md) owns the scope, owners and dependencies. The order below follows those dependencies. Implementation and focused validation ran against VIPER 0.7.6b5 in an isolated worktree at `dc3bfee84c49c7eaa9c9fc332315762731261ad6`.

[Replay commands and execution evidence](../evidence/benchmark-selection/BP-06/dc3bfee/README.md) apply to all rows. [Regression cases](../tests/test_benchmark_selection.py), [proofs](../lean/BenchmarkSelection.lean), [arithmetic parity](../tools/verify_benchmark_selection.py) and [receipt substitution](../tools/verify_benchmark_receipt.py) observe different boundaries.

**Status for every row** — Implemented and tested on the stated baseline. Lean certifies the decoded model. Runtime correspondence has test evidence. Universal refinement of the Python implementation, the external verifier and filesystem behavior remains unproved. The [upstream integration checks](#upstream-integration) cover the review branch. Merge and release require separate decisions.

## BP-03 — Configurable defaults

[Contract](../contracts/benchmark-selection.md#bp-03--configurable-defaults) · The storage module resolves [benchmarks] and the caller's optional name. `test_layout`, `test_paths`, `test_reject_layout` and `test_existing_project_selection` exercise defaults, isolated heads and rejection of forbidden overrides or path collisions. Lean checks `resolve_default`, `resolve_override`, `layout_defaults` and `layout_overrides` after input validation.

## BP-01 — Directory structure

[Contract](../contracts/benchmark-selection.md#bp-01--directory-structure) · The storage module writes one synced specification and publication per content identity. The original declaration stays in place. `test_immutable_publication`, `test_interrupted_publication` and `test_tamper` exercise successful writes, retries, conflicts and torn writes. Lean checks `publication_preserves` and `publish_new`.

## BP-05 — Guarantees

[Contract](../contracts/benchmark-selection.md#bp-05--guarantees) · The verifier, publication store and public module enforce these requirements. `test_explicit_selection`, `test_tamper`, `test_interruption`, `test_concurrent_writers`, `test_wrong_selection_and_missing_history` and the single receipt check cover a lower score, digest corruption, interrupted replacement, writers, broken links and a substituted native confirmation. Lean checks `admit_iff`, `reject_unverified`, `reject_incompatible`, `promote_requires_published`, `preserves_history`, `promoted_head`, `independent_name` and `interrupted_promotion`.

## BP-02 — Public API

[Contract](../contracts/benchmark-selection.md#bp-02--public-api) · The public module admits native confirmations, aggregates and paths. `test_exact_group`, `test_reject_group`, `test_mutated_aggregate_at_new_address`, `test_repeat_selection_is_history` and the live single receipt replay cover mean arithmetic, original identities, rejection, recovery and idempotent publication. Lean checks `aggregate_members` and `mean_exact`. The arithmetic replay includes cancellation, subnormal values and the three recorded G scores.

## BP-04 — CLI

[Contract](../contracts/benchmark-selection.md#bp-04--cli) · The CLI routes five actions to the public module. `test_cli` checks data, missing results and failures. The live replay checks JSON across separate processes, including a second explicit promotion. The previous singular execution command's help remains reachable. Lean checks `dispatch_matches` and `dispatch_sound` on decoded commands.

## BP-06 — Lean guarantees

[Contract](../contracts/benchmark-selection.md#bp-06--lean-guarantees) · The Lean module also proves `initial_sound`, `published_stays_valid`, `unique_current`, `referential_integrity`, `resolved_selection` and `refused_substitution`. Transitive axiom reports cover all 24 named theorems. Each uses only a subset of propext, Quot.sound and Classical.choice. No proof placeholders. Positive, duplicate, unverified, incompatible and substituted cases exercise acceptance and refusal. The verifier script compares the Lean rule against the Python implementation on 13 vectors.

## Upstream integration

The review branch applies the six sections above to VIPER main at `f0c65977cef1361e977e27b47e273f3ed9de613a`. The isolated Linux replay above remains the source for the private three-run example. The upstream checks use the locked development environment on macOS and the repository's [pinned Lean toolchain](../lean/lean-toolchain).

- BP-01 and BP-05 use the existing [workspace file lock](../src/viper/_storage_locks.py). The concurrent writer and failure tests cover this implementation.
- BP-02 through BP-04 use the [public module](../src/viper/benchmarks.py) and [standard command parser](../src/viper/cli.py). The [guide](../docs/how-to/benchmark-selections.md) has executable examples for Python, the CLI and configuration.
- BP-06 registers the proof in [Lake](../lean/lakefile.toml) and the [axiom audit](../lean/VerifyAxioms.lean). The [module declarations](../lean/Ontology/Library.lean) and [consumer examples](../lean/Ontology/Behavior.lean) cover the benchmark classes and the durability exception. The [inventory test](../tests/test_portable_ontology_routing.py) checks the corresponding records.

Run these commands from an activated checkout to reproduce the focused checks. The synthetic parity cases use no private data.

```sh
python -m pytest -q tests/test_benchmark_selection.py tests/test_portable_ontology_routing.py
python -m pytest -q tests/test_benchmark_execution.py tests/test_cli.py tests/test_cli_render.py tests/test_public_api.py
make check-lean MODULES="BenchmarkSelection Ontology.Library Ontology.Inventory Ontology.Behavior"
python tools/verify_benchmark_selection.py
python tools/generate_library.py
pyrefly check --python-interpreter-path "$(command -v python)"
```

## Review regressions

The earlier Linux evidence above describes the initial implementation. The review adds the following checks to the upstream branch.

- BP-01 and BP-05 use `test_retry_directory_sync` and `test_installed_sync_failure` for directory initialization, pre-commit failure and the installed-but-unsynced outcome. The latter returns the event ID.
- BP-02 and BP-04 use `test_trust_boundary` and the [native execution test](../tests/test_benchmark_execution.py) for actual terminal recovery, source approval, rejected substitutions and the verified metric definition.
- BP-03 uses `test_default_switch_and_case` for renaming the default and separate uppercase and lowercase names.
- BP-06 uses `test_replay_selected_metric` and `test_single_replay` for replay order and reduction semantics. The three additional theorems `recheck_valid`, `verified_history` and `checked_pin_valid` bind the decoded result and the affected history to current evidence. The standalone replay includes 14 synthetic comparisons and audits 27 named theorems.
