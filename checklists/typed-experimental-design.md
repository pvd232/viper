# Typed experimental design checklist

[Contract](../contracts/typed-experimental-design.md) · VIPER and RICO · relaxed

The work closes when the reviewed VIPER interface and its locked RICO consumer
are integrated, all seven rows have current evidence, and the teacher design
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
  already names its factor. Use a declaration wherever it calls `.level()`.

## Implementation ledger

Start with TED-01. Proceed in order once the preceding row is verified. Each
row owns the linked acceptance criteria and all related edits in one repository.
Theorem names are proposed. All certification and implementation evidence is open.

| PairBlock and requirement | Owner | Requires | State | Proposed theorem and production check | Full commit SHA | Evidence and review |
|---|---|---|---|---|---|---|
| [TED-01 — Require named factors and support categorical tuples](../contracts/typed-experimental-design.md#ted-01) | VIPER | — | pending | `namedBinding` · Compare the public factory with ordered identity and explicit mappings. Check omission, duplicate levels, `.select()`, `.declaration()` and matrix rejection. | — | — |
| [TED-02 — Generate one-factor ablations from an explicit reference](../contracts/typed-experimental-design.md#ted-02) | VIPER | TED-01 | pending | `ablationExactlyOne` · Compare actual assignments, order and IDs with the independent enumeration. Reject incomplete references, conflicting definitions and colliding names. | — | — |
| [TED-03 — Preserve draft types through nested resolution](../contracts/typed-experimental-design.md#ted-03) | VIPER | TED-02 | pending | `resolveConcrete` · Trace nested construction through resolution and serialization. Run the example and positive and negative Pyrefly fixtures. Check invalid unselected levels. | — | — |
| [TED-04 — Adopt the typed configuration boundary in RICO](../contracts/typed-experimental-design.md#ted-04) | RICO | TED-03 | pending | `concreteSettingsPreserved` · Verify the installed VIPER revision against the lock. Compare concrete settings before and after migration. Exercise P7 where active and check unresolved input rejection. | — | — |
| [TED-05 — Derive valid defaults for direct prediction](../contracts/typed-experimental-design.md#ted-05) | RICO | TED-04 | pending | `directDefaultsValid` · Compare direct construction and resolution across loss choices and resolution orders. Check rejection of incompatible explicit values. | — | — |
| [TED-06 — Declare the matched teacher study](../contracts/typed-experimental-design.md#ted-06) | RICO | TED-05 | pending | `matchedTeacherGraph` · Inspect the built stages, estimator, benchmark, roles, seeds and filtered selection. Inject swapped or leaked inputs and require rejection. | — | — |
| [TED-07 — Verify teacher parity and expansion](../contracts/typed-experimental-design.md#ted-07) | RICO | TED-06 | pending | `teacherExpansionExact` · Compare independent serialized configurations and the full set of variant–seed pairs. Verify filtered execution and detect a modified invariant or missing pair. | — | — |

## First change set

- [Authoring](../src/viper/authoring.py) must require `factor_id` on both
  construction paths and on `FactorDraft`. Check duplicates before building
  the identity mapping. Keep `_named_drafts()` for dictionary consistency and
  for stage and variant naming.
- In [authoring tests](../tests/test_authoring.py), migrate both unnamed rank
  declarations to `factors=(factor("rank", levels=("full", "low")).declaration(),)`.
  Check omission at construction for both forms and a direct draft. Migrate
  named consumers using `.level()`, `matrix()` and `experiment()` to declarations.
- In the [variants example](../examples/variants.py) and
  [guide](../docs/how-to/variants-and-replicates.md), bind `levels=row_counts`,
  select the numeric value and pass the declaration to the design. Update the
  [API reference](../docs/reference/api.md), [typed example](../examples/typed_factors.py)
  where affected, [type checks](../tests/test_factor_configs.py) and
  [Lean inventory](../lean/Ontology/Library.lean). Recheck every caller.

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
  correspondence, checks and review at the identified revision. Integration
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
   git commit -m "TED-01 Require named factors and support categorical tuples" -m "PairBlock: TED-01"
   git tag -a pairblock/TED-01 -m "TED-01 Require named factors and support categorical tuples" HEAD
   git push --atomic origin HEAD:refs/heads/feature/ablation refs/tags/pairblock/TED-01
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
