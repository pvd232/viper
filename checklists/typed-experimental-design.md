# Typed experimental design checklist

[Contract](../contracts/typed-experimental-design.md) · VIPER and RICO · relaxed

The work closes when the reviewed VIPER interface and its locked RICO consumer
are integrated, all fourteen rows have current evidence, and the teacher design
reproduces six existing configurations and adds two learning-rate comparisons
across three matched seeds. No runs or scores are required.

## Starting points

- [VIPER main](https://github.com/pvd232/viper/tree/ef80dff0abc01483a09e856d41106f4581ac705f)
  contains typed mappings, tuple declarations and nested resolution. Work on
  `feature/ablation`. The planning commit owns only the contract and checklist.
- [RICO main](https://github.com/pvd232/rico-rebuild/tree/2331d5d307c6610354dd85751e3f7597d9256c29),
  [teacher source](https://github.com/pvd232/rico-rebuild/tree/af4b92bc89e374d61f4a53037cc7eb87e6f032ac)
  and [P7 source](https://github.com/pvd232/rico-rebuild/tree/dc77f3829e31fa304baf4e8f066dfba5bec32221)
  are separate revisions. Before TED-04, identify the active consumer branch,
  record its base and confirm the required model and plans are present. Resolve
  any missing prerequisite explicitly before changing the dependency.
  [P7](https://github.com/pvd232/rico-rebuild/blob/dc77f3829e31fa304baf4e8f066dfba5bec32221/src/rico/experiments/p7_process_ablation/design.py)
  must use `factor(levels=ARMS).declaration("process")` for manual selection
  when that caller is active.

## Implementation ledger

Start with ONT-01. Proceed in order once the preceding row is verified. Each
row owns the linked acceptance criteria and all related edits in one repository.
Theorem names are proposed. All certification and implementation evidence is open.

| PairBlock and requirement | Owner | Requires | State | Proposed theorem and production check | Full commit SHA | Evidence and review |
|---|---|---|---|---|---|---|
| [ONT-01 — Consolidate representation and sufficiency laws](../contracts/typed-experimental-design.md#ont-01) | VIPER | — | pending | `Representation.encode_injective`, `Minimal.sufficient_iff` · Replay citation, omission and registration proofs with both two-bit cases. | — | — |
| [ONT-02 — Audit theorem dependencies and required statements](../contracts/typed-experimental-design.md#ont-02) | VIPER | ONT-01 | pending | Compare replay and audit coverage. Reject missing claims, weakened types and forbidden dependencies. | — | — |
| [ONT-03 — Detect reuse across modules and retire redundant wrappers](../contracts/typed-experimental-design.md#ont-03) | VIPER | ONT-02 | pending | Detect all three delegations, migrate registrations and replay callers. | — | — |
| [ONT-04 — Verify ordered operands and schema validity](../contracts/typed-experimental-design.md#ont-04) | VIPER | ONT-03 | pending | `operand_order` and validity implies uniqueness · Reject reordered inputs and invalid schemas through Lean and Python. | — | — |
| [CFG-01 — Define observable configuration values](../contracts/typed-experimental-design.md#cfg-01) | VIPER | ONT-04 | pending | `keys_unique`, `nested_rejected` · Check recursive structure, model identity, scalar types, container kinds and signed zero. | — | — |
| [CFG-02 — Admit values that survive reconstruction](../contracts/typed-experimental-design.md#cfg-02) | VIPER | CFG-01 | pending | `Wire.Checked.admit_iff`, `Wire.Checked.restore` · Exercise both sources of one payload, parser failure, noncanonical bytes and the configuration specialization. | — | — |
| [CFG-03 — Check Python configuration correspondence](../contracts/typed-experimental-design.md#cfg-03) | VIPER | CFG-02 | pending | `admission_agrees` · Compare projected decisions with CFG-02. Check Python ownership, strict restoration and compatibility against the baseline. | — | — |
| [TED-01 — Bind choices once and discover named axes](../contracts/typed-experimental-design.md#ted-01) | VIPER | CFG-03 | pending | `bindingPartition` · Compare discovery and selection with the independent path partition, including shared and equal independent bindings. See the focused checks below. | — | — |
| [TED-02 — Generate one-factor ablations from inline references](../contracts/typed-experimental-design.md#ted-02) | VIPER | TED-01 | pending | `ablationExactlyOne` · Compare actual assignments, order and IDs with the independent enumeration. Reject reference-free axes, a separate reference argument and colliding names. | — | — |
| [TED-03 — Preserve draft types through nested resolution](../contracts/typed-experimental-design.md#ted-03) | VIPER | TED-02 | pending | `resolveConcrete` · Trace nested construction through resolution and serialization. Run the example and positive and negative Pyrefly fixtures. Check invalid unselected levels. | — | — |
| [TED-04 — Adopt the typed configuration boundary in RICO](../contracts/typed-experimental-design.md#ted-04) | RICO | TED-03 | pending | `concreteSettingsPreserved` · Verify the installed VIPER revision against the lock. Compare concrete settings before and after migration. Exercise P7 where active and check unresolved input rejection. | — | — |
| [TED-05 — Derive valid defaults for direct prediction](../contracts/typed-experimental-design.md#ted-05) | RICO | TED-04 | pending | `directDefaultsValid` · Compare direct construction and resolution across loss choices and resolution orders. Check rejection of incompatible explicit values. | — | — |
| [TED-06 — Declare the matched teacher study](../contracts/typed-experimental-design.md#ted-06) | RICO | TED-05 | pending | `matchedTeacherGraph` · Use the frozen inline declaration. Inspect stages, estimator, benchmark, roles, seeds and filtered selection. Inject swapped or leaked inputs and require rejection. | — | — |
| [TED-07 — Verify teacher parity and expansion](../contracts/typed-experimental-design.md#ted-07) | RICO | TED-06 | pending | `teacherExpansionExact` · Compare independent serialized configurations and the full set of variant–seed pairs. Verify filtered execution and detect a modified invariant or missing pair. | — | — |

## Ontology and configuration prerequisites

The [pre-amendment revision](https://github.com/pvd232/viper/tree/86ee34e3e4a359ee305730aa7a8eb0cedcd815b6)
is the comparison point for the typed example. Keep the four authoring forms,
historical identities and TED checks. Planning and exploratory proofs earn
no implementation credit.

- [ ] **ONT-01** · Move the two shared predicates into
  [Ontology](../lean/Ontology.lean) under their existing qualified names.
  Replace each retired citation predicate with the observation first and
  the code second. Reuse `Admitted` in `AuthorizedAt` and the new encoder theorem
  in `address_eq_iff`. Preserve both registration hypotheses.
  Prove recovery and omission in [Minimal](../lean/Ontology/Minimal.lean).
  Recover both former statements and specialize omission in `Minimal.derived`.
  Check for stale callers and import cycles. Add four two-bit and omission
  witnesses in [CheckCore](../lean/CheckCore.lean). Register these eight
  claims once there and reuse the audit in [VerifyAxioms](../lean/VerifyAxioms.lean).
  Compare the exact registration delta with the contract. Check all eight
  claims for zero axioms and retain the release requirements. Reject a
  duplicate, a non-theorem and an indirect forbidden dependency. Record the
  shared-list omission as the negative control for ONT-02.

  - `Representation.encode_injective`, `address_eq_iff`, `forget_injective_iff`
  - `Minimal.sufficient_iff`, `Minimal.omit_iff`
  - `Citation.selection_criterion`, `Citation.target_recovers_slot`, `Citation.two_uses`

- [ ] **ONT-02** · Compare the selected modules with completed audit results.
  Include isolated readers, new modules and the previously uncovered claims.
  Keep required statements independent of discovery. Run the positive and
  negative fixtures in [replay tests](../tests/test_lean_replay.py). Show that
  removing `Minimal.sufficient_iff` from the shared list now fails. Record
  module and declaration coverage, required statements and rejected mutations.
  Test universe and binder changes against harmless renaming. Verify the
  installed runner in a clean external project and check distribution
  contents if replay or packaging changes. Preserve this boundary in ONT-03.
- [ ] **ONT-03** · Run the scanner before and after the three retirements.
  Check references and independent requirements before editing the lists.
  Exercise cross-module matches and near misses in [drift tests](../tests/test_schema_drift.py).
  Review the replay inventory and disposition of every surviving candidate.
- [ ] **ONT-04** · Strengthen the positional proof and share the uniqueness
  rule. Check the release pins. Run the reversed-input and invalid-inventory
  fixtures plus independent host signature tests. Trace both `compare_runs`
  verification calls and reject a host-only alias swap and wire fetchers.
  Rebuild the library, compare generated signatures and confirm existing
  public names and defaults.

- [ ] **CFG-01** · Add `lean/Ontology/Configuration.lean` with `Value M`,
  `canonicalKeys`, recursive `WellFormed` and `Valid M`. Reuse
  `Admitted Diagnostic.finite` and ONT-01. Register `keys_unique` and
  `nested_rejected` in `CheckCore.claims`. Retain examples for ordered,
  reversed and duplicate keys, invalid descendants, repeated elements,
  fixed and ambiguous sequence kinds, numeric distinctions, both zeros,
  model identity and collisions. Check which fields the declaration covers.
- [ ] **CFG-02** · In [Wire](../lean/Ontology/Wire.lean), restrict admission
  through `Admitted`. Register both checked codec theorems above and replay
  `Wire.canonical_iff` and encoder injectivity. Instantiate on `Valid M`,
  supply executable equality, check structural validity and demonstrate
  at least one admitted value. Test both colliding inputs, a numeric change,
  a failed parse, malformed structure and noncanonical spelling. Preserve
  the existing result admission path.
- [ ] **CFG-03** · Compare independent Python observations before and after
  strict reconstruction with the modeled decision. Exercise all rejection
  paths, including invalid unselected values. Test non-ASCII key order,
  duplicate source pairs, level order and colliding Python class names.
  Mutate the original before binding, then mutate a direct read, a selection
  and one resolved config.
  Verify that later reads and sibling resolutions stay unchanged. Compare
  all four existing example payloads and stage digests with the baseline
  under the same environment. Check the source and schema verification
  paths. Record the exact Python boundary and any unproved assumptions.
  Keep the public factory edits in TED-01.

Run the focused replay for the current block, then the full gates below.
Include any other changed Lean modules. The complete Lean gate also checks
the full axiom inventory.

```sh
# ONT-01
make check-lean MODULES="Ontology Ontology.Minimal Ontology.Derived CheckCore"

# ONT-02
python -m pytest -q tests/test_lean_replay.py
make check-lean

# ONT-03
python -m pytest -q tests/test_schema_drift.py
make check-lean MODULES="Ontology.Computation CheckCore"
make check-lean

# ONT-04
make check-lean MODULES="Ontology.Operations Ontology.Mapping Ontology.Inventory CheckCore"
python tools/generate_library.py
python -m pytest -q tests/test_schema_drift.py tests/test_api.py

# CFG-01
make check-lean MODULES="Ontology.Configuration CheckCore"

# CFG-02
make check-lean MODULES="Ontology.Wire Ontology.Configuration CheckCore"

# CFG-03
python -m pytest -q tests/test_config_validation.py tests/test_authoring.py tests/test_factor_configs.py
python -m examples.typed_factors
```

## TED-01 change set

The [first planning revision](https://github.com/pvd232/viper/commit/3e497e291492c0bc0c0ca5e9ed9e01944f90fff3)
required an explicit factory name. The current contract supersedes that rule.
This amendment carries no implementation credit. Keep all the following work
together in the TED-01 implementation commit.

- [ ] In [authoring](../src/viper/authoring.py), keep declarations named with
  [FactorSpec](../src/viper/experiments.py) validation. Remove the positional
  ID from `factor()`. Test all four forms, reference membership, invalid
  combinations, aliases, tuple duplicates and a duplicate reference ID.
- [ ] Group occurrences by construction identity after nested validation.
  Exercise a shared binding, equal separate bindings, different leaf names,
  shortest distinguishing suffixes, ambiguous rendering, stable order and
  conflicting validated choices. Check exact assignments and token-free output.
- [ ] Migrate [authoring tests](../tests/test_authoring.py), both rank fixtures,
  the direct mapping-key check and matrix callers. Preserve all omissions,
  mismatches, duplicate IDs, invalid values and the 2 × 3 ordering check.
- [ ] Migrate [variants](../examples/variants.py) and its
  [executable guide](../docs/how-to/variants-and-replicates.md) together.
  Update [typed factors](../examples/typed_factors.py), the
  [API reference](../docs/reference/api.md) and the
  [Pyrefly cases](../tests/test_factor_configs.py). Check categorical literals,
  numeric values and phase separation. Keep `ablation()` implementation in TED-02.
- [ ] Update the [Lean inventory](../lean/Ontology/Library.lean) and
  [observations](../lean/Ontology/Behavior.lean). Replay the proof, audit its
  assumptions, verify the production correspondence and inspect generated diffs.
  Keep any required regenerated files in the same commit.
- [ ] Run the focused checks below, then the full gates and review. Stop if
  any test, proof, generated artifact, dependency or correspondence is missing.
  Record the issue and the exact candidate before continuing.

```sh
python -m pytest -q tests/test_authoring.py tests/test_factor_configs.py tests/test_documentation.py
python -m examples.typed_factors
python tools/generate_library.py
python tools/generate_lean_models.py
```

## Checks before committing

- Run focused acceptance and rejection checks for the row. Discover changed
  modules, definitions, tests and public fields under the owning source and
  test roots. Check documentation coverage and review descriptions for accuracy.
- In VIPER activate the project environment, run `make check`, then
  `python tools/generate_lean_models.py` for inventory changes and `make check-lean`
  for proofs. Run affected examples and integration tests. In RICO use the
  locked environment, Ruff lint and format checks, Pyrefly and the affected
  configuration, stage and experiment suites. Capture existing failures separately.
- Record commands, exact results, exclusions, environment, proof locations,
  replay, axiom and premise review and the link to production behavior.
  Keep the contract's full positive and negative checks. Link CI at the tested
  revision. Inspect the entire change for omissions and unrelated edits.
- Use `pending`, `active`, `blocked`, `verified` or `integrated`. A blocker needs
  an owner and next action. Verification requires all prerequisites, proof,
  checks and review at the identified revision. Check correspondence within
  each row's scope. Preserve the ONT-02 and ONT-03 audit results and the
  ONT-04 host comparison alongside the Lean witnesses.
  The connection to Python must be verified in CFG-03. Integration
  additionally requires authorized landing and the target revision. Preserve
  prior evidence and reopen affected claims when inputs change.

## One PairBlock per implementation commit

Git operations belong to the repository workflow outside the test gates.

1. Record the synchronized base. Stage only this block's complete change,
   including code, callers, tests, examples, documentation, proofs, generated
   changes and lockfile where applicable. Review untracked files, staged and
   unstaged diffs. No residual block edits, partial commits or mixed IDs.
2. Commit the reviewed tree once. Use the exact ID at the start of the subject
   and in one `PairBlock` trailer. Tag that commit in the owning repository.
   For the first block the publication commands are

   ```sh
   git diff --cached --check
   git commit -m "ONT-01 Consolidate representation and sufficiency laws" -m "PairBlock: ONT-01"
   git tag -a pairblock/ONT-01 -m "ONT-01 Consolidate representation and sufficiency laws" HEAD
   git push --atomic origin HEAD:refs/heads/feature/ablation refs/tags/pairblock/ONT-01
   ```

3. Verify the published branch tip and peeled tag equal the tested commit,
   confirm its tree matches the reviewed candidate and check that exactly
   one implementation commit carries that trailer. Preserve commits and tags
   through integration. Never squash, move published tags or rewrite a
   published block. Assign any later correction its own linked block.
4. In a separate VIPER checklist-only commit, log the full 40-character SHA,
   owning repository, commit and tag links, review, evidence and state in the
   row. Include RICO revisions here as well. Push and verify that update before
   starting the next block. Bookkeeping carries no PairBlock trailer or tag.
   Record later CI and integration evidence without modifying the tagged tree.
