# Typed experimental design

execution_mode = "relaxed"

This contract governs the proposed Python authoring API in VIPER and its first
consumer, RICO's teacher study. [The checklist](../checklists/typed-experimental-design.md)
owns implementation order, commit identity, review and evidence. No implementation
is certified by this document. Each TED ID names one requirement and its owning
PairBlock.

## Scope and compatibility

The researcher declares one typed configuration and chooses a reference for
each ablation. VIPER enumerates assignments. RICO determines the computational
graph and the consequences of choosing a particular model. Bindings must resolve
before a stage receives its configuration.

This is an intentional source change at the Python authoring boundary. Preserve
the [matrix guarantee AUG-REQ-02](authoring-guardrails.md) and the wire formats
of experiment, variant, stage and run records. Existing publications retain
their original IDs. No historical run is renamed. This work excludes experiment
discovery, `PLAN.md`, CLI changes, training, scoring, publication and claims
about which model wins.

<a id="ted-01"></a>

## TED-01 — Require named factors and support categorical tuples

**Owner** · VIPER [authoring](../src/viper/authoring.py). **Depends on** · none.

At the planning revision, `_named_drafts()` indexes an unnamed factor by
its enclosing dictionary key. The draft itself still has no ID. Tuple declarations and `FactorDraft.level()` need the name
earlier. Require it at construction. Keep `FactorDraft` as the named declaration
used by `matrix()` and `experiment()`. Keep the existing naming rules for stages
and variants.

| Author input | Result |
|---|---|
| `factor("objective", levels=("full", "no_direct"))` | Ordered identity binding. Selecting `no_direct` yields `"no_direct"`. |
| `factor("learning_rate", levels={"low": 0.0005, "standard": 0.001})` | Ordered typed binding. Selecting `low` yields a float. |
| `binding.declaration()` | Named `FactorDraft` containing ordered level IDs. |
| `factor(levels=("a", "b"))` or a draft missing its ID | Rejected. A dictionary key cannot supply a missing factor name. |

**Acceptance.** Both named forms produce `Factor[T]`. String tuples are shorthand
only when IDs and values coincide. Explicit mappings may also express aliases.
Preserve order and type, isolate the binding from edits to the source collection
and require valid IDs and at least two distinct levels. Reject duplicate tuple
entries before converting to a mapping, including `("a", "a", "b")`. Reject
duplicate IDs, unknown selections and mismatched dictionary keys. An experiment
with zero factors remains valid. A missing required argument fails at the
factory call. A missing draft ID fails model validation.

**Checks.** Compare tuple and identity-map selection and declaration. Exercise
a numeric mapping, direct draft construction, unnamed calls, the two rank
fixtures and a complete 2 × 3 matrix. Pass the same named declaration into
`matrix()` and `experiment()`. Update examples, guides and the Lean inventory
in this commit.

<a id="ted-02"></a>

## TED-02 — Generate one-factor ablations from an explicit reference

**Owner** · VIPER `viper.authoring.ablation`. **Depends on** · TED-01.

`ablation(draft, *, reference=...)` discovers factors recursively. The reference
maps every distinct factor ID to one declared **level ID**, including for numeric
values. Neither declaration order nor an implicit default chooses the baseline.
Preserve the original typed template. Snapshot the reference and prevent mutations
of any assignment from changing another. Repeated bindings with identical ordered
typed definitions count once. Reject conflicting bindings.

**Acceptance.** Expose each variant ID with its full assignment so that
the draft can resolve into the existing variant builder. Emit `reference` first. In discovery order and then level order,
substitute each non-reference level of each factor exactly once. Name each result
`<factor_id>_<level_id>`. Its assignment differs from the reference at exactly
that factor. For nonempty axes with sizes *kᵢ*, the count is **1 + Σᵢ(kᵢ − 1)**.
Return the complete design or fail before scheduling. Reject zero axes, missing
or extra keys, invalid levels and any generated ID collision. For example,
`a_b` with level `c` and `a` with level `b_c` both produce `a_b_c`. Never silently
overwrite or auto-suffix a variant.

**Checks.** Move the baseline to a middle level, reorder input keys, repeat
`low` on different axes and exercise the collision above. Compare against an
independent enumeration filtered to Hamming distance at most one. Retain
Cartesian behavior for `matrix()`.

<a id="ted-03"></a>

## TED-03 — Preserve draft types through nested resolution

**Owner** · VIPER [typed example](../examples/typed_factors.py) and
[type tests](../tests/test_factor_configs.py). **Depends on** · TED-02.

**Acceptance.** A nested symbolic child makes the parent a draft. Preserve its
configuration type through ablation. Resolution validates all concrete fields
and returns the concrete owner. Pyrefly rejects draft use at a concrete training
boundary and invalid inline literal choices. Show a separately declared literal
factor with an explicit `Factor[Literal[...]]` annotation when inference widens
to `Factor[str]`. No casts, generated stubs or weaker diagnostics in author code.

**Checks.** Assert inferred types, exercise a runnable mixed categorical and
numeric example and reject an invalid unselected level. Require runtime rejection
of Boolean and nonpositive learning rates even if a checker accepts a Python
numeric conversion. Dynamic reference keys and membership are runtime checks.
Check both successful stage construction and rejection of unresolved inputs.

<a id="ted-04"></a>

## TED-04 — Adopt the typed configuration boundary in RICO

**Owner** · RICO [pyproject.toml](https://github.com/pvd232/rico-rebuild/blob/af4b92bc89e374d61f4a53037cc7eb87e6f032ac/pyproject.toml), [uv.lock](https://github.com/pvd232/rico-rebuild/blob/af4b92bc89e374d61f4a53037cc7eb87e6f032ac/uv.lock), [settings.py](https://github.com/pvd232/rico-rebuild/blob/af4b92bc89e374d61f4a53037cc7eb87e6f032ac/src/rico/domain/mil/settings.py)
and [config.py](https://github.com/pvd232/rico-rebuild/blob/af4b92bc89e374d61f4a53037cc7eb87e6f032ac/src/rico/stages/mil/config.py). **Depends on** · TED-03.

**Acceptance.** Pin the tested immutable VIPER revision and regenerate the lock.
Use `FactorConfig[Phase]` on the relevant classes, `Param[KeySource]` on
`key_source`, `Param` over the objective literal union and `Param[PositiveFloat]` on
the teacher settings, and `TeacherUpdates[Phase]` on the parent field. Preserve
existing concrete defaults, serialized settings and validation. Any active P7
caller needing a declaration must migrate in the same commit as the pin.

**Checks.** Exercise the locked dependency without a sibling VIPER checkout
shadowing it. Type-check inline factors, nested and resolved values. Round-trip
concrete configs and reject invalid objectives, rates and unresolved stage
configs. Defer only rules that actually require a resolved choice.

<a id="ted-05"></a>

## TED-05 — Derive valid defaults for direct prediction

**Owner** · RICO MIL configuration and loss validation. **Depends on** · TED-04.

**Acceptance.** Derive defaults from the resolved model choice, independent of
variant names. A direct student requires learned identity and zero alignment,
region alignment and metric regularization. If loss settings are omitted,
provide those defaults. Reject explicitly incompatible settings without silently
rewriting them. Other arms retain their declared losses. A direct configuration
and the corresponding resolved draft must agree.

**Checks.** Exercise both construction paths with omitted, compatible and
incompatible losses. Resolve the same template in different orders. Confirm
that the direct arm cannot mutate the reference or another arm.

<a id="ted-06"></a>

## TED-06 — Declare the matched teacher study

**Owner** · RICO [mil.py](https://github.com/pvd232/rico-rebuild/blob/af4b92bc89e374d61f4a53037cc7eb87e6f032ac/src/rico/plans/mil.py) and
the proposed teacher study declaration. **Depends on** · TED-05.

Proposed study location

```text
experiments/teacher_retrieval/design.py
```

These bindings specify the experimental choices. The adapter binds
reviewed inputs, the common estimator selection rule and the matched seeds.
The study uses the grouped six-field learned-G model with historical sigmoid
routing, a 25-epoch initial teacher where applicable, a 32-pass budget, a minimum of eight passes
and patience five. TUNE Pearson-Δ selects the checkpoint.

```python
key_source: Factor[KeySource] = factor(
    "key_source", levels=("alternating", "frozen", "anchors", "direct")
)
objective: Factor[Literal["full", "no_direct", "no_retrieval"]] = factor(
    "objective", levels=("full", "no_direct", "no_retrieval")
)
learning_rate = factor(
    "learning_rate", levels={"low": 0.0005, "standard": 0.001, "high": 0.002}
)
```

Inline bindings can use the field type for context. Pass this reference to
`ablation(CONFIG, reference=...)`.

```python
{"key_source": "alternating", "objective": "full", "learning_rate": "standard"}
```

**Acceptance.** Require the reviewed FIT/TUNE bank and priors, disjoint HOLD
bindings, one identical benchmark across all arms and seeds 123464, 123465 and
123466. Bind the selected training model as estimator. Only evaluation receives
HOLD split and truth. Anchors and direct prediction omit teacher initialization
and the cell pool. Frozen initializes once without refresh. Retain the existing
teacher study checks for the actual seed, objective, update counts, TUNE
selection and exclusion of HOLD outcomes from training. Preserve the grouped
fallback seed separately from the actual replicate seed.

**Checks.** Verify input roles, expected identities, graph edges, loss choice,
estimator and benchmark equality. Reject swapped roles and mismatched benchmark
inputs. A worker filter selects a subset of runs while preserving the full study.

<a id="ted-07"></a>

## TED-07 — Verify teacher parity and expansion

**Owner** · RICO teacher acceptance tests. **Depends on** · TED-06.

Use the [original teacher implementation](https://github.com/pvd232/rico-rebuild/blob/af4b92bc89e374d61f4a53037cc7eb87e6f032ac/src/rico/experiments/teacher_retrieval.py)
as an independent oracle. Compare the entire serialized training configuration
by variant using this correspondence. The old names appear only in historical
records and the parity test.

| Generated variant ID | Expected configuration |
|---|---|
| `reference` | Original `reference` |
| `key_source_frozen` | Original `frozen` |
| `key_source_anchors` | Original `anchors` |
| `key_source_direct` | Original `direct_student` with the existing `direct` model value |
| `objective_no_direct` | Original `no_direct` |
| `objective_no_retrieval` | Original `no_retrieval` |
| `learning_rate_low` | Reference with only `teacher.learning_rate` changed to 0.0005 |
| `learning_rate_high` | Reference with only `teacher.learning_rate` changed to 0.002 |

**Acceptance.** Require exact equality, eight distinct variants and exactly
24 distinct variant–replicate pairs. Teacherless cells retain the reference
teacher fields as inactive values. These two learning-rate arms extend the draft
six-arm study. They are additional planned comparisons, with no implied result
or authorization to train.

**Checks.** Reject a changed invariant, a missing or duplicate pair and HOLD
leakage. Reproduce the six historical expectations independently of the new
builder. Check the full pair set and one filtered pair. Synthetic references
can establish graph structure only. Record live verification separately.

## Proof and evidence boundary

For each ID, the checklist names a proposed Lean theorem and an executable
correspondence check. No proof or runtime result is claimed here. Model the
accepted input domain and rejection cases explicitly. Record the theorem,
its source revision, replay command, transitive axioms, independently justified
premises and production correspondence. Do not assume the conclusion or use
`sorry`. Keep certification open when any link is missing. Pyrefly diagnostics,
Pydantic validation and observations about external artifacts require their
own executable evidence.
