# Field provenance decision excerpts

Source: VIPER and BAMI design conversation, 18 December 2026. These are
verbatim excerpts in discussion order. The headings identify speakers and
the stage of the discussion. Table layout is normalized for Markdown.
The user's directions authorize work and review. The assistant's estimates
record uncertainty. They supply no performance or correctness evidence.

## User scope

> ok agreed. implement the unified Computation and Result API exactly as proposed, including field provenance. no back compat. max subagents in parallel, targeted tests only, keep Lean synchronized. lets MOVE

> no nested imports

> ok. write out exactly how you will do it, have subagents critique it, and present it to me for approval

## Assistant proposal reviewed by the user

> Every certified computation should preserve the identity of each scientific result it consumes, the particular field selected, and the argument receiving that field.

> Allow a `Result` to be passed directly into another compatible computation.

> Introduce one method on `Result`.

```python
result.field("name")
```

> These continue returning ordinary numerical or Boolean values.

> Patch 1 — Generalize field selection

> The selection object is an ephemeral Python convenience. It introduces zero additional persistent identities.

> Patch 2 — Establish one authoritative field resolver

> The scientific resolver must retrieve the original exact fraction whenever available.

> The existing low-level binary64 storage interface remains intact.

> A rounded silhouette score must retain its numerical qualification throughout the graph.

> Patch 3 — Unify computation input binding

> The compiler receives the mathematical values. The provenance system receives the corresponding authenticated references.

> Boolean-rate consumers still require aligned Boolean arrays. VIPER should reject incompatible scalar or integer-vector substitutions.

> Patch 4 — Generalize stage dependency verification

> The producing result exists.

> The producing computation was declared by the stage.

> The result belongs to the same run, attempt and stage.

> The selected field exists.

> The receiving argument accepts its type.

> The supplied value agrees with the authenticated selection.

> The dependency graph is acyclic.

> Preserve the existing requirement that every declared computation produces its required measurements.

> Patch 5 — Replace computation-specific publication replay

> Reject missing dependencies and cycles.

> Resolve each computation against its pinned specification.

> Project-defined specifications must resolve through trusted, pinned source. Missing definitions or proof material cause verification to fail.

> No arbitrary bundled Python should execute solely because a record names it.

> Patch 6 — Make verification efficient

> One shared verification session per publication request.

> The K-means result should be authenticated and replayed once.

> The verification cache exists only for the lifetime of the authenticated read session. Each independent verification request establishes fresh trust.

> The implementation must also keep relocated bundle evidence available throughout replay.

> Patch 7 — Synchronize Lean

> Unique field resolution.

> Preservation of producer identity.

> Preservation of argument identity.

> Type-compatible selection.

> Exact-value preservation.

> Rejection of missing dependencies.

> Rejection of cyclic dependencies.

> Transitive verification over an authenticated dependency graph.

> We should derive a topological order from authenticated argument references.

> The theorem will explicitly identify its assumptions about authenticated storage and replay. Python correspondence tests will exercise those assumptions.

### Proposed acceptance cases

| Test | Expected outcome |
|---|---|
| Existing K-means → silhouette workflow | Pass |
| Exact scalar → rational computation | Pass |
| Boolean retention → rational computation | Pass |
| Two named fields from one result | Pass |
| Two equal-valued results with distinct identities | Preserve both |
| Exact \(1/3\) forwarded downstream | Preserve \(1/3\) |
| Rounded approximation presented as exact | Reject |
| Boolean substituted for integer | Reject |
| Altered selected value | Reject |
| Wrong field or receiving argument | Reject |
| Missing declared computation | Reject |
| Detached or unsuccessful stage result | Reject |
| Dependency cycle | Reject |
| Shared ancestor in a diamond graph | Replay once |
| Missing project proof during recovery | Reject |
| Fresh-workspace document replay | Pass |
| Lean and Python adversarial fixtures | Agree |

### Proposed boundaries

> Arithmetic or NumPy operations performed outside a registered computation will continue producing ordinary values.

> Cross-stage scientific field selection.

> QC masks, selected row identities and normalization matrices require additional supported result types and Lean definitions.

## Assistant pressure test selected by the user

> I'm approximately 90% confident in the architecture and 75% confident in the exact implementation specification.

| Area | Confidence | Concern |
|---|---:|---|
| Field selection API | 98% | Straightforward |
| Existing identity reuse | 95% | Already supported by the ontology |
| Exact scalar propagation | 95% | Existing rational arithmetic |
| Compiler integration | 90% | Multiple input-binding paths |
| Transitive verification | 85% | Shared ancestors and dependency closure |
| Offline reconstruction | 80% | Availability of project-defined specifications |
| Lean correspondence | 80% | Matching production semantics precisely |

> If the specification requires scientific ancestry, VIPER must enforce that requirement at the receiving argument. Otherwise, a researcher could bypass the provenance guarantee by supplying an equivalent literal.

> Literal parameters such as constants and iteration limits remain legitimate inputs.

> Gate 1 — Prove the smallest complete chain

```python
selection = context.evaluate(
    cell_retention,
    controls,
    passed,
)

ratio = context.evaluate(
    retention_ratio,
    selection.field("retention"),
    selection.field("exclusion"),
)
```

> Exact result of \(2\).

> Both dependency edges preserved.

> Successful persistence and reload.

> Successful publication verification.

> Successful reconstruction from an isolated workspace.

> Gate 2 — Try to break it

| Attack | Expected |
|---|---|
| Substitute an equal-valued result | Reject against the original citation |
| Replace a required reference with a literal | Reject |
| Substitute rounded \(1/3\) for exact \(1/3\) | Reject |
| Remove an ancestor | Reject |
| Substitute a failed stage attempt | Reject |
| Forge a field selector | Reject |
| Introduce a dependency cycle | Reject |
| Divide by zero | Reject |
| Reuse a shared ancestor | Verify once |

> Gate 3 — Generalize and certify

> Generalize across supported computation types.

> Synchronize Lean and Python.

> Run targeted regression tests.

> Confirm existing K-means and silhouette behavior.

> Measure verification overhead.

> Refresh both previews.

> Implement the smallest end-to-end chain first, while independent subagents work on Lean proofs, adversarial fixtures, offline reconstruction and API review.

## User decision on the pressure test

The receiver annotation is 5279e1b8-8911-4fdf-86b6-3bdda4317dc2.

> yes, absolutely, so lets lock this down right now

The estimate annotation is 5d8572ab-5042-4e77-804d-ccfd1531a616.

> this should be documented

The accompanying request covers the selected three-gate plan.

> yes. but you should write down this plan so we are sure we faithfully execute it.
