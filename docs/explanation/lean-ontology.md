# Artifact identity and the Lean mapping

A reference names an immutable owner and a position within it. The empty
selector names the owner itself. Each selection extends the path and retains the
original digest. Two uses of the same result can therefore identify different
positions while resolving to a single producer.

| Publication | Citation | Value on resolution |
| --- | --- | --- |
| Completed stage | `stage.select("model")` | The reference bound to that output |
| Training history | `history.select(3)` | The fourth original observation |
| Observation published before sealing | `history.select(3)` | Its independently registered reference |
| Independent metric | `metric.select("separation")` | One binary64 word or an admitted missing outcome |
| Verification | Whole result | The producer and a verdict for its subject, scope and evidence |

The distinction matters when a stage points at an independent score. Resolve
`stage.select("score")` to recover the metric reference, then select a field on
that reference. A resolver follows each explicit step. Replacing a slot with
its target would erase where the score was used. A sealed history retains each
original index through filtering and pagination. A previously published row
occupies its original slot by reference. Sealing checks both the original
producer and the registry binding.

## Use and verification

- In the [run catalog](../../src/viper/catalog.py), read the `citation` of a
  verified output or measurement and pass it to `catalog().resolve(citation)`.
  Historical imports retain the verified assignment and its occurrence.
  Worker-start evidence is available only when recorded.
- For a [metric](../../src/viper/metrics.py), use
  `result = context.evaluate(loss, values)` with the decorated
  function `loss`. Read a scalar with `result.value` or a named field with
  `result["gap"]`. For an existing scalar, `context.metrics[loss].log(value)`
  saves a native result. Both stage calls and standalone
  `metrics.evaluate(loss, values)` return a `Result` exposing `result.ref`.
  Use `metrics.load(ref)` to reopen the result. Certified expressions expose
  their exact rational values through `result.exact("gap")`.
  `metrics.audit(ref)` replays an eligible expression and issues a fresh
  verification result. Native observations carry their execution reason.
- [Diagnostics](../../src/viper/diagnostics.py) expose their history through
  `ArtifactRef`. Use `diagnostics.receipt(ref, store=store)` to inspect
  execution evidence. The [routing tests](../../tests/test_portable_ontology_routing.py)
  cover a mixed history, two uses of one result, recovery after interruption
  and a deliberately colliding digest.

The [CPU quickstart](../../examples/cpu_quickstart.py) assigns its completed
run to `resolved_run`. Use `runs.resolve(resolved_run.path)`
to look up the saved manifest. A full `resolved_run.run_id` selects a
unique indexed run in the current workspace. A missing or ambiguous ID fails.
Supply a `Path` to select a file even when its name looks like a run ID.

The [artifact selector](../../src/viper/artifacts.py) accepts either lookup.
For example, `artifact(resolved_run.run_id, keys.MODEL, stage="train")`
identifies the training stage's model. Use the same selection for reading
and as an input to another run. The [reserved names](../../src/viper/keys.py)
supply the output key. Omitting the output name selects the declared estimator.

[SavedOutput](../../lean/Ontology/Behavior.lean) starts with an authenticated
producer, its declared estimator and its stage and output names. The model
requires exactly one match. It rejects an unknown name or a name shared
by several stages unless a stage identifies one match. When a read and an
input binding select the same output, `same_identity` shows that both preserve
the producer and the exact stage and output pair. Python verifies the producer
at selection and retrieves the payload when the reader opens it.

The [registry](../../src/viper/ontology.py) hashes versioned, tagged UTF-8 JSON
with sorted object keys and ordered arrays. It verifies a canonical re-encoding
on read and compares the stored bytes on repeat publication. A conflicting
binding aborts the transaction. Computing a candidate digest alone establishes
neither registration nor numerical correctness. The registry is a trust
boundary. An attacker with permission to replace the entire registry and its
trusted roots lies outside this model.

[Run export](../../src/viper/execution/_export.py) includes the definitions,
arguments, assignments, executions, results and checks needed to authenticate
the cited stage measurements. Verification checks the bundle manifest and
rebuilds these bindings in an isolated registry. Keep the manifest digest
from export and pass it as `expected_manifest_sha256` to
`bundles.verify` when moving a run between workspaces.

## What a representation must preserve

Two records can share a representation exactly when every required observation
agrees. [Minimal.lean](../../lean/Ontology/Minimal.lean) constructs the quotient
by that relation. It proves that any sufficient encoding factors through the
observable classes on its reachable image. For references, deleting the owner
conflates two publications. Deleting the selector conflates two occurrences.
For results, deleting the producer conflates independent executions with the
same value. A field determined by another field adds no distinction.

For cross-run comparisons, `selected_field_minimal` recovers the original
occurrence and the field from a selected path. `rebind_injective` preserves
distinct occurrences given an injective change of owner. `projection_parity`
requires equal resolutions at all corresponding references before it concludes
that the ordered views agree. The experiment checks those premises on its
actual result set.

This gives concrete rules for the Python schema.

- A signature stores the ordered references to metric fields. The last selection
  gives the metric name. A preceding position distinguishes repeated observations.
  The registered owner supplies the value. A catalog filter preserves that path.
- The internal measurement file stores ordered binary64 fields and training
  coordinates. Each stage recording cites its own result, even when two rows
  have the same value and step. `metrics.load(ref)` resolves that occurrence.
- A file location describes how to obtain authenticated bytes. Nine document
  roles share the same layout. The role remains observable where the receiver
  must distinguish a run, a plan or another document.
- Operations that take the same argument can share a request layout. Their
  handlers still perform the checks associated with the selected operation.

## Coverage

The [original inventory](../reference/ontology-legacy.csv) starts at `e3ac9674`.
The [expanded inventory](../reference/ontology-map.csv) includes the compiler
and reports in `1b7d8c06` and records their destinations in `02ffe779`.
The [current reduction](../reference/ontology-reduction.csv) lists every
declaration in that last revision, its ordered fields, its destination and
the rule used. These historical inventories are build inputs only.

| Population | Original | Expanded | Before reduction | Minimal branch | Derived branch |
| --- | ---: | ---: | ---: | ---: | ---: |
| Python classes including local declarations | 574 | 612 | 624 | 562 | 556 |
| Direct annotations across all classes | 1,865 | 2,007 | 2,036 | 1,929 | 1,899 |
| Registry and catalog tables | 19 | 19 | 21 | 21 | 21 |

[Reduction.lean](../../lean/Ontology/Reduction.lean) checks that every original
declaration has one destination, that each retired declaration has gone and that
its replacement exists. The converse check, `exact_inventory`, rejects
any emitted class outside the declared inventory. The 556-class column
describes the earlier derived branch. The current model links the 624
baseline declarations to 461 distinct primary destinations. Three more
declarations express the recording context and the `Result` and
`VerificationResult` specializations of the private `_Result` carrier.
Two views expose a selected `Artifact` and the outputs of a completed run.
A further 56 declarations cover the compiler,
Python operation signatures, metric access, publication, input readers and
source loading. Ten more connect Lean specifications to stage bindings,
compiled plans, worker calls and replies, observations and document claims.
Seven cover registered computations, their plans, worker calls and replies,
clustering and interval values, and selections that retain the parent
result reference.
The paper binding keeps the selected result field distinct from its formatted
display. Together these account for all 540 current Python classes.

The [library](../../lean/Ontology/Library.lean) gives each class a concept
and each field an ordered role. The [publication checks](../../lean/Ontology/Publication.lean)
distinguish named fields and verification producers even when the numeric
values or verdicts agree. The [SQL inventory](../reference/ontology-schema.csv)
tracks the original tables. Two further tables store canonical owners and
immutable bindings.

These proofs establish minimality relative to the chosen observations.
Choosing those observations and assigning each production operation to a
rule requires semantic review. The class count also includes error classes,
adapters and implementations. It has no theoretical lower bound in this model.

## Field-only declarations

The [audit](../reference/passive-audit.csv) covers the complete population at
`759a41ec`. A declaration qualifies when its body, after removing a docstring,
contains one or more annotated assignments and nothing else. This includes
generic classes, local records, constants and host types. These 259 declarations
are a subset of the 562 classes on that branch. Each row names the source,
its direct fields in order, an observation, a destination and a reason.

[Derived.lean](../../lean/Ontology/Derived.lean) gives the test for omission.
Fix the admitted inputs and every observation available to a consumer. A field
can be omitted exactly when any two admitted records agreeing on what remains
also agree on that field. Apply the test to each claim of redundancy. For
example, the empty list of changes determines equality only when comparison is
complete. A partial comparison must expose its scope before using that rule.

[Passive.lean](../../lean/Ontology/Passive.lean) checks 259 unique qualified
source names, direct ordered destination fields, and three inherited layouts.
The linker verifies each destination against the checked declarations and
generates data fields, defaults, bases and type specializations. To refresh
the editable copy after changing a field in Lean, run
`python tools/generate_library.py --write`, then
`python tools/generate_library.py`. The writer limits source replacement to
audited data declarations and named aliases. A mixed class with methods
requires a reviewed source edit. A fresh import tree comes from `--emit DIR`.

### Equal field names

Eleven groups share a direct field sequence in the input inventory. Comparing
the accepted domains, inherited fields and default behavior explains the decisions.

| Group | Distinguishing observation or reduction |
| --- | --- |
| Two binary expression nodes | The scalar grammar accepts add and subtract. The collection grammar also accepts products, division, dot products and squared distance. |
| Search and knowledge search | A catalog query can default to an empty filter. Knowledge search requires an explicit query. |
| Path request and snapshot member | The member inherits file size and digest and requires a relative path. |
| Plan diff, run comparison and lineage | The two comparisons share ordered changes. A lineage carries graph nodes and edges. |
| Verification and catalog sync | Verification inherits the document path and requires a nonempty repository set. Sync accepts an empty set. |
| Local run and local input | A workspace run path and a repository-relative input have different roots and discriminators. |
| Journal encoder file and stage dependency | The encoder permits an empty file. The stage requires positive size and a Python path. |
| CPU compute and local storage | The constant tags select different unions and carry no instance identity. |
| Two GCE environments | Specialize a single layout by the requested or resolved lock evidence. |
| Two local environments | Apply the same lock distinction to the smaller local settings. |
| Build and diagnostic applications | The discriminator determines which configuration validates. Both share the computation application base. |

### API changes

Protocol 3 gives single-payload responses a `result` field and publishes
stable operation schema names. Compare plans or runs through the shared
`Comparison` and `Change` records. In Python, equality, preflight readiness,
termination and next states are properties. Wire consumers derive them from
ordered changes, checks and the pinned attempt transition table. The status
path is `path`. The protocol rejects redundant answers in incoming payloads.

### A BAMI citation

For a restart pair, a metric publishes seven named binary64 outcomes. The
diagnostic retains an ordered reference to each occurrence. A reversal cites
the original position and the selected `same_minus_swapped` value. The report
resolves each citation against the producing result. `present_iff` preserves
the authored order, multiplicity and every source-value pair. The BAMI
reversal view further requires a unique position per reversal. Independent
executions receive fresh owners. Parity checks their links first, then compares
the ordered report after replacing owner references by matched positions.
The two numerical streams must agree byte for byte.

## Review a schema or proof change

Before authoring a Python schema, record the following in the existing
contract or change review. Keep one entry per concept.

1. Identify the observation the consumer needs to distinguish. Link the
   closest Lean declaration and theorem, with their hypotheses. Try reuse,
   specialization and a derived lemma in that order. For a new primitive,
   exhibit two cases the closest model conflates, or identify a missing
   operation or premise that prevents reuse.
2. Link each Python type and field to its formal owner. Use the generated
   inventory for structure. Cite the rule governing its meaning separately.
   For host-only behavior, name the responsible function, give the reason
   and include acceptance and rejection tests.
3. Run the checks below on the actual diff. Resolve every structural error.
   For each relevant review finding, record the reused symbol, the removal
   or the concrete distinction that warrants keeping both definitions.
   Pair programming uses the same evidence before proposing an edit and
   again before the corresponding commit.

For example, changing a width from an integer to a positive integer affects
which inputs are admitted. A matching annotation alone cannot establish
that zero is rejected. Identify the admission rule and exercise zero and
one through the receiving Python schema.

### Automated checks

- `make check-lean` runs the [redundancy audit](../../lean/VerifyRedundancy.lean)
  and the existing generation checks. After building the ontology, run
  `cd lean && lake env lean VerifyRedundancy.lean` for a focused scan.
  A failed self-test fails the gate. Candidate pairs are advisory.
- `python tools/generate_library.py` checks the complete current inventory.
  A missing or extra class, base mismatch, or difference in direct field
  names, order, types or defaults fails the check. Reconcile the formal
  source before regenerating. Use the ordinary check on the final tree.
- `python tools/generate_library.py --review-base origin/main` compares
  tracked working-tree changes against an explicit local revision. Use the
  actual base of the change. Pull-request CI compares the merge checkout
  with its first parent. This command runs separately from generation.
  It flags class headers and fields, common validator and serializer hooks,
  settings, conditional fields and selected schema factories. It highlights
  changes accompanied by zero Lean edits or only a Library.lean edit.
  A previous theorem may already cover the change. Cite it in the review.

The Lean audit compares elaborated theorem statements and parameterized
definition bodies in the public Ontology namespace. It numbers parameters
by first use and retains their types and unused assumptions. It exposes
selected predicate heads and compares both orders of a conjunction,
including on the left of an equivalence. For example, it can pair
`Citation.Determines key fact` with `Minimal.Sufficient fact key`.
Records with at least two fields are compared by field names and constructor
domains. The checker skips projections, auxiliary recursors and matchers.
Matches are candidates for reuse. They establish neither interchangeable
meaning nor arbitrary logical equivalence.

The Python comparison is syntactic. Indirect calls, computed decorators,
imports and dynamically mutated classes can escape review. A field inventory
cannot demonstrate implementation semantics or an author's review history.

## Build and proof boundary

With the [repository environment](../../CONTRIBUTING.md) active, run
`python tools/verify_lean.py` for kernel replay, the repository axiom
allowlist and generation checks. The build checks the pinned source inventory
and regenerates the current reduction table and projections from Lean.
Use `python tools/generate_library.py --emit build/import --wheel build/linked`
with fresh destinations to produce an importable tree and verified wheel.
The [release candidate job](../../.github/workflows/ci.yml) uses
`python tools/generate_library.py --dist dist`. It stages only the emitted
package plus tracked distribution inputs, builds the wheel from the source
archive and verifies all package files in both distributions.

The [linker](../../tools/generate_library.py) takes class bases, ordered
annotations, defaults and SQL from Lean, checks operation names, links
Python implementations and packages the native sources. It compares the
entire wheel package with the emitted tree. Editable installations use the checked-in source. The [proofs](../../lean/Ontology.lean) cover
registration, typed selection, replay, dependent results and verification
under stated premises. The [exact replay theorem](../../lean/Ontology/Replay.lean)
binds the exact ordered words to the original issued call and two checked
execution traces. These proofs depend on the correspondence of the concrete
decoders, dispatch, registry and kernels with the formal inputs. Handwritten
Python operations, validator bodies, SQLite and native kernels remain
outside the code generation and proof of implementation semantics.
