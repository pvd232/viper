# Typed experimental design

execution_mode = "relaxed"

This contract freezes the Python authoring API in VIPER and its first
consumer, RICO's teacher study. [The checklist](../checklists/typed-experimental-design.md)
owns implementation order, commit identity, review and evidence. No implementation
is certified by this document. Each ONT, CFG or TED ID names one requirement and its owning
PairBlock.

## Scope and compatibility

This revision supersedes the [original naming and reference rules](https://github.com/pvd232/viper/blob/3e497e291492c0bc0c0ca5e9ed9e01944f90fff3/contracts/typed-experimental-design.md).
The researcher declares each choice and its reference together. VIPER enumerates assignments. RICO determines the computational
graph and the consequences of choosing a particular model. Bindings must resolve
before a stage receives its configuration.

This is an intentional source change at the Python authoring boundary. Preserve
the [matrix guarantee AUG-REQ-02](authoring-guardrails.md) and the wire formats
of experiment, variant, stage and run records. Existing publications retain
their original IDs. No historical run is renamed. This work excludes experiment
discovery, `PLAN.md`, CLI changes, training, scoring, publication and claims
about which model wins.

The [preceding revision](https://github.com/pvd232/viper/blob/bb6ffded05de51589025eaf8cef13573f0ccf259/contracts/typed-experimental-design.md)
records the earlier configuration design. This revision preserves all four
authoring forms and their acceptance cases. ONT-01 consolidates the shared
laws. CFG-01 defines values, CFG-02 checks reconstruction and CFG-03 connects
the model to Python before TED-01 starts.

<a id="ont-01"></a>

## ONT-01 — Consolidate representation and sufficiency laws

**Owner** · VIPER [Ontology](../lean/Ontology.lean),
[Minimal](../lean/Ontology/Minimal.lean) and
[Derived](../lean/Ontology/Derived.lean). **Depends on** · none.

Keep one definition each of `Minimal.Sufficient observe code` and
`Minimal.Minimal observe code` in the base module. Equal codes must imply
equal observations. Minimality also requires the converse. Preserve these
qualified names and the existing import direction. Retire `Citation.Determines`
and `Citation.Exact`. Reverse their arguments at every use. Preserve all four
citation theorems. Derive `Derived.omit_iff` from `Citation.extra_identifier`
by exchanging the two directions of minimality. Express `AuthorizedAt` through
`Admitted` while retaining the occurrence index.

**Acceptance.** Prove `Representation.encode_injective` from round-trip
alone. Reuse it in `address_eq_iff` with both original registration premises.
In `Minimal.sufficient_iff`, use `forget_injective_iff` to prove both
directions of the equivalence between sufficiency and unique recovery of
the observation from a reachable code. Quantify over every source that can
emit that code, including sources a deterministic decoder would discard.
Allow several sources to have the same observation. Require no specific
schema, wire format, decoder or equality procedure for this equivalence.

**Checks.** Test the same first-bit encoding against first-bit and second-bit
questions. Prove a constant slot can be omitted and an independent slot
cannot. Replay the affected claims in [CheckCore](../lean/CheckCore.lean)
and [VerifyAxioms](../lean/VerifyAxioms.lean). Preserve the axiom allowlist.
This block changes no Python code, data formats, identifiers or stored records.

<a id="cfg-01"></a>

## CFG-01 — Define observable configuration values

**Owner** · VIPER `lean/Ontology/Configuration.lean`. **Depends on** · ONT-01.

A configuration supplies a value to an existing computation. Use
`Configuration.Value M` for the recursive value under a fixed schema with
model identities `M`. Keep null, Boolean, integer, finite binary64, text,
ordered lists and tuples, string-keyed mappings and model fields distinct.
Use `Admitted Diagnostic.finite` from [Diagnostic](../lean/Diagnostic.lean)
for finite words, preserving signed zero. Exclude object addresses and
temporary binding tokens. Preserve sequence kind, order and multiplicity.
Ordinary mapping insertion order and model field enumeration order are
unobservable. Experimental level order remains observable separately.

**Structural validity.** Require `canonicalKeys` in strict pairwise Lean
string order for mappings and model fields. Require `WellFormed` recursively
for every child. Define `Valid M` through `Admitted` with this predicate.
A malformed child invalidates its parent. Validation neither sorts nor
discards entries. Prove `keys_unique` and `nested_rejected`.

**Model identity.** When identifiers carry model identity, require the
identifier function to be injective on the permitted domain. Reuse
`Citation.target_recovers_slot` or direct injectivity. A fixed model needs
no extra discriminator. Reuse [declared projections](../lean/Ontology/Mapping.lean)
where they cover effective fields. CFG-03 must account for workspace classes,
nested identities and extra fields beyond the library inventory.

**Acceptance.** Use ONT-01's sufficiency criterion, `Minimal.derived` and
`Minimal.role_required`. Preserve the proofs that a fixed container kind
is redundant and an ambiguous one is necessary, even for empty sequences.
Retain Lean examples for scalar distinctions, signed zero, identical fields
with distinct model identities and rejection of colliding names. Exercise
ordered, reversed and duplicate keys, malformed descendants and repeated
sequence elements. Reuse the existing application and observation machinery.

<a id="cfg-02"></a>

## CFG-02 — Admit values that survive reconstruction

**Owner** · VIPER [Wire](../lean/Ontology/Wire.lean) and
`lean/Ontology/Configuration.lean`. **Depends on** · CFG-01.

Define a generic checked codec in `Ontology.Wire.Checked` over an encodable
domain with decidable equality, an encoder into bytes and a partial parser.
Use `Admitted` to retain exactly values whose encoding parses as the original
value. This check requires no producer reference. Preserve the separate
producer-indexed `Wire.admit` for results. Instantiate the codec on
`Configuration.Valid M`. Supply executable type-sensitive equality and
check structural validity before admission and on parsed output. Reject
unsupported inputs and encoding failures at the boundary. State how the
fixed schema and validated value determine canonical bytes.

**Acceptance.** Prove `admit_iff` in both directions and `restore` on the
admitted domain. Build the existing `Representation` with `Wire.canonical`.
Use `Wire.canonical_iff` to show a read succeeds exactly at the admitted
value's encoding. Use ONT-01 to establish uniqueness on that restricted
domain. Require no universal round-trip premise for arbitrary serializers.

**Checks.** Demonstrate a nonempty domain. Test both sources of one
ambiguous payload, a changed numeric type, a valid read, parser failure,
malformed structure and an alternate byte spelling that parses to the
same value. Register new named claims in both axiom checks. Preserve the
existing wire format and leave actual Python correspondence to CFG-03.

<a id="cfg-03"></a>

## CFG-03 — Check Python configuration correspondence

**Owner** · VIPER [configuration validation](../src/viper/_config/validation.py)
and [authoring](../src/viper/authoring.py). **Depends on** · CFG-02.

Use the receiving schema to validate values before comparison. Project the
effective value and its strict reconstruction independently into CFG-01
observations. Reject unsupported values, nonfinite floats, changed observations
and noncanonical encodings. Check duplicate keys before building maps wherever
source pairs are available. Sort ordinary mapping keys and model fields using
the Lean order. Check ordering on non-ASCII keys, preserve level order and
treat order-sensitive user data as sequences. Reject colliding identifiers
across the permitted model classes when names encode identity. Check that
the projection distinguishes the actual classes before and after reconstruction.
Preserve the existing stage format, recorded configuration digests and source
checks for compatible examples.
Compare canonical payload bytes at the declared encoding boundary. YAML
formatting remains independent. Report incompatible historical cases before
changing policy.

**Acceptance.** Prove that the modeled decision on supported projections
agrees with CFG-02. Test each rejection path in the host. Document how the Python
encoder, decoder, projection and decision supply those inputs and outputs.
Test that connection independently. Reject cycles and unsupported objects
explicitly. Byte equality alone cannot detect a tuple reconstructed as a list. Python equality alone can conflate `True`,
`1` and `1.0`. Exercise signed zero, nested collections, model identity and
implicit defaults. Preserve valid normalization by comparing after the
receiving field has validated the input.

**Ownership.** Capture supported values as immutable, type-preserving
structures at declaration, before the receiving schema is known. Rebuild fresh
mutable containers on access without relying on `deepcopy()` or user copy hooks.
Isolate later edits to the original, direct level reads, selections and
resolved configurations. Preserve container
kinds, level order and shared binding identity. Validate every level on
binding, including unselected alternatives. Demonstrate this independently
of the mathematical value proof. Keep snapshots private to authoring.
Do not introduce a second persisted factor format or registry. TED-01 owns
the public factory migration and discovery. Broader consumer migration, validation
receipt caching and changes to run-plan copying are outside this amendment.

**Checks.** Use the [configuration tests](../tests/test_config_validation.py),
[authoring tests](../tests/test_authoring.py) and
[typed example](../examples/typed_factors.py). Compare every example cell
against its pre-change payload and digest. Require fresh reconstruction,
positive and negative correspondence cases and an explicit account of any
trusted Python behavior. Keep unsupported claims open.

<a id="ted-01"></a>

## TED-01 — Bind choices once and discover named axes

**Owner** · VIPER [authoring](../src/viper/authoring.py). **Depends on** · CFG-03.

The following four keyword-only forms are the complete public factory surface.
Each returns `Factor[T]`. The receiving `Param[T]` validates **every** value.
A field supplies its own path. Supplying a positional name is an error.

| Author input | Ordered IDs and values | Reference ID |
|---|---|---|
| `factor(levels=("full", "off"))` | `full → full`, `off → off` | none |
| `factor(levels={"small": 64, "large": 128})` | `small → 64`, `large → 128` | none |
| `factor(reference="full", alternatives=("off",))` | `full → full`, `off → off` | `full` |
| `factor(reference=("standard", 0.001), alternatives={"low": 0.0005, "high": 0.002})` | `standard → 0.001`, `low → 0.0005`, `high → 0.002` | `standard` |

**Binding.** Tuples contain string IDs that are also the values. Mappings
allow explicit labels, including aliases and numeric values. The named pair
in the last row is one label and its typed value. Insert an explicit reference
first, preserving alternative order. A matrix includes all levels even when a
reference is present. Preserve order and isolate the mapping from caller edits.
Reject mixed forms, missing arguments, invalid IDs, fewer than two levels,
non-string categorical entries, duplicate tuple entries and a repeated reference
ID before dictionary conversion can discard evidence. Reject unknown selections.
A mapping supplied by a caller can only be checked for keys still present.

**Identity.** One factory call creates one independent choice. Reusing the same
binding across fields couples all its occurrences. Equal values from separate
calls remain independent. Preserve that relationship across nested Pydantic
specialization even if it creates fresh wrappers. Reject incompatible shared
definitions, including differences in order, reference or typed values.
Traverse nested configuration fields in declaration order. The first occurrence
determines axis order. Discovery of a concrete configuration yields no axes.

**Names.** Keep a field path as a tuple of components until rendering. For an
axis whose occurrences have a common leaf, take the shortest common suffix
that distinguishes it from every other axis's paths. Join its components with
underscores. When no such suffix exists, join the sorted full paths for that
axis with `__`, using `_` within a path. Validate the final IDs and reject any
rendered collision. Never use memory addresses, object hashes, traversal
counters or implicit numeric suffixes as recorded IDs.

| Occurrences | Result |
|---|---|
| `teacher.objective` alone | `objective` |
| `teacher.batch_size` and `predictor.batch_size` sharing a binding | `batch_size` |
| Those two paths with separate bindings | `teacher_batch_size` and `predictor_batch_size` |
| `encoder.width` and `head.size` sharing a binding | `encoder_width__head_size` |

**Declarations and resolution.** Keep `FactorDraft` and `FactorSpec` named.
Manual matrix authors may call `binding.declaration("width")` and
`binding.select("wide")`. Inline experiment authors need neither.
`template.factors()` produces ordered declarations. `Owner.resolve(template,
levels)` selects by the discovered IDs and applies one assignment to every
occurrence of a shared choice. Reject missing, extra and invalid assignments,
duplicate declarations and conflicting mapping keys, including direct
`ExperimentDraft` construction. Preserve stage and variant naming, experiments
with zero factors, and the complete ordered 2 × 3 matrix with its rejection cases.

**Persistence.** Identity is transient. A draft is a live Python authoring
object. Resolve or expand before persistence. A plain draft JSON round trip
does not establish sharing. Freeze the discovered axes and complete assignments
in the existing experiment and variants, with concrete stage configurations.
Keep identity tokens out of serialized results, IDs, hashes and provenance.

**Checks.** Exercise the four forms, direct declarations, alias selection,
invalid unselected levels, equal independent and shared nested bindings,
conflicts, name collisions, stable reconstruction and concrete round trips.
Migrate the two rank fixtures, examples, API reference and Lean inventory in
the same commit. Check the declared model against production and replay
`bindingPartition` with the rejection and correspondence evidence below.

<a id="ted-02"></a>

## TED-02 — Generate one-factor ablations from inline references

**Owner** · VIPER `viper.authoring.ablation`. **Depends on** · TED-01.

`ablation(draft)` discovers all axes and reads each explicit reference from
its binding. Accept no parallel reference dictionary. Reject zero axes and
any reference-free axis before emitting a design. Never infer a baseline
from a field default or dictionary order. Preserve the original template.
Expose each ID with its complete assignment. Isolate assignments from one another.

**Acceptance.** Emit `reference` first. In axis order and then alternative
order, substitute each non-reference level on one independent axis, including
all coupled occurrences. Name each result `<factor_id>_<level_id>`. For axes
of sizes *kᵢ*, require exactly **1 + Σᵢ(kᵢ − 1)** variants. Reject collisions
before scheduling, including `a_b` with level `c` and `a` with level `b_c`.
Reject invalid designs atomically. Preserve Cartesian behavior for `matrix()`.

**Checks.** Compare with an independent Cartesian enumeration filtered to
Hamming distance at most one over axes. Reorder alternatives and repeat
`low` on different axes. Two coupled three-level batch fields produce three
arms. Independent copies produce five. Changing one independent axis must
leave every other assignment at its explicit reference.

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
numeric conversion. Dynamic identifiers and membership require runtime checks.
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
caller must replace positional factor names and use an explicit named
declaration for manual level selection in the same commit as the pin.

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

The proposed public declaration keeps the grouped six-field learned-G model,
historical sigmoid routing, 25 initial teacher epochs where applicable and TUNE
Pearson-Δ checkpoint selection. The grouped fallback seed and actual replicate
seed have distinct roles.

```python
DESIGN = ablation(
    MILTrainConfig(
        seed=123465,
        identity_encoder="learned_g",
        program_fields=6,
        program_routing="historical_sigmoid",
        process_representation="grouped",
        predictor_passes=32,
        minimum_passes=8,
        plateau_patience=5,
        replicate_seeds=(123464, 123465, 123466),
        key_source=factor(
            reference="alternating",
            alternatives=("frozen", "anchors", "direct"),
        ),
        teacher=TeacherUpdates(
            objective=factor(
                reference="full",
                alternatives=("no_direct", "no_retrieval"),
            ),
            learning_rate=factor(
                reference=("standard", 0.001),
                alternatives={"low": 0.0005, "high": 0.002},
            ),
        ),
    )
)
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

For ONT-01, CFG-01 and CFG-02, verification covers Lean theorems and
their witnesses.
CFG-03 must establish the connection to Python before TED-01 starts.
For CFG-03 and each TED block, the checklist names a proposed Lean theorem
and an executable correspondence check. No result is claimed here. Model the
accepted input domain and rejection cases explicitly. Record the theorem,
its source revision, replay command, transitive axioms, independently justified
premises and production correspondence. Do not assume the conclusion or use
`sorry`. Keep certification open when any link is missing. Pyrefly diagnostics,
Pydantic validation and observations about external artifacts require their
own executable evidence.
