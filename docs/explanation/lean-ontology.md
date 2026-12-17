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
- For a [portable metric](../../src/viper/portable.py), `Plan.measure`
  returns the whole result reference. Use `portable.load(ref)` for its
  registered result and `portable.value(ref.select(name))` for a finite
  scalar. `portable.evidence(ref)` checks the backing document and producer.
  `portable.audit(ref)` replays the dependencies. Each successful metric
  audit has a separate check reference. A process error propagates to the
  caller. The wire format also admits explicit failed and inconclusive verdicts.
- [Diagnostics](../../src/viper/diagnostics.py) expose their history through
  `ArtifactRef`. Use `diagnostics.receipt(ref, store=store)` to inspect
  execution evidence. The [routing tests](../../tests/test_portable_ontology_routing.py)
  cover a mixed history, two uses of one result, recovery after interruption
  and a deliberately colliding digest.

The [registry](../../src/viper/ontology.py) hashes versioned, tagged UTF-8 JSON
with sorted object keys and ordered arrays. It verifies a canonical re-encoding
on read and compares the stored bytes on repeat publication. A conflicting
binding aborts the transaction. Computing a candidate digest alone establishes
neither registration nor numerical correctness. The registry is a trust
boundary. An attacker with permission to replace the entire registry and its
trusted roots lies outside this model.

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
- A native `RecordedMetric` specializes `Result` to a recording context and one
  named binary64 field. `recorded_value(row)` decodes all 64 bits, including
  negative zero. A worker receipt cites the result and retains both checks.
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

| Population | Original | Expanded | Before reduction | Reduced baseline |
| --- | ---: | ---: | ---: | ---: |
| Python classes including local declarations | 574 | 612 | 624 | 562 |
| Direct annotations across all classes | 1,865 | 2,007 | 2,036 | 1,929 |
| Pydantic model declarations | 432 | 442 | 451 | 390 |
| Direct annotations on models, including private attributes | 1,643 | 1,679 | 1,708 | 1,606 |
| Registry and catalog tables | 19 | 19 | 21 | 21 |

[Reduction.lean](../../lean/Ontology/Reduction.lean) checks that every original
declaration has one destination, that each retired declaration has gone and that
its replacement exists. The converse check, `exact_inventory`, rejects
any emitted class outside the image of the reduction. The 624 source
declarations contribute 561 distinct primary destinations. A native measurement
also contributes the `Recording` context of its shared `Result`, bringing the
baseline to 562. The compiler integration enumerates 42 further declarations in
a separate list. The [generator](../../lean/GenerateLibrary.lean) checks
disjointness and bidirectional coverage against the combined inventory. The
result has 604 classes and 2,109 directly declared fields. The reduction also specifies typed document slots and result
specializations. The [library](../../lean/Ontology/Library.lean) gives each
class a concept and each field an ordered role. The [SQL inventory](../reference/ontology-schema.csv)
tracks the original tables. Two further tables store canonical owners and
immutable bindings.

These proofs establish minimality relative to the chosen observations.
Choosing those observations and assigning each production operation to a
rule requires semantic review. The class count also includes error classes,
adapters and implementations. It has no theoretical lower bound in this model.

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
under stated premises. The [portable replay theorem](../../lean/Ontology/Replay.lean)
binds the exact ordered words to the original issued call and two checked
execution traces. These proofs depend on the correspondence of the concrete
decoders, dispatch, registry and kernels with the formal inputs. Handwritten
Python operations, validator bodies, SQLite and native kernels remain
outside the code generation and proof of implementation semantics.
