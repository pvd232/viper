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
- For a [portable metric](../../src/viper/portable.py), `Metric.measure`
  returns the whole result reference. Use `portable.load(ref)` for its
  registered result and `portable.value(ref.select(name))` for a finite
  scalar. `portable.evidence(ref)` checks the backing document and producer.
  `portable.audit(ref)` replays the dependencies. Each successful metric
  audit has a separate check reference. A process error propagates to the
  caller. The wire format also admits explicit failed and inconclusive verdicts.
- [Diagnostics](../../src/viper/diagnostics.py) expose their history through
  `ArtifactRef`. Use `diagnostics.receipt(ref, store=store)` to inspect
  execution evidence. The [routing tests](../../tests/test_portable_routing.py)
  cover a mixed history, two uses of one result, recovery after interruption
  and a deliberately colliding digest.

The [registry](../../src/viper/ontology.py) hashes versioned, tagged UTF-8 JSON
with sorted object keys and ordered arrays. It verifies a canonical re-encoding
on read and compares the stored bytes on repeat publication. A conflicting
binding aborts the transaction. Computing a candidate digest alone establishes
neither registration nor numerical correctness. The registry is a trust
boundary. An attacker with permission to replace the entire registry and its
trusted roots lies outside this model.

## Coverage

The [original migration](../reference/ontology-legacy.csv) starts at
`e3ac9674`. The [expanded migration](../reference/ontology-map.csv) includes
the compiler and scientific report code in `1b7d8c06`. A blank original name
denotes a later addition. Counts include local class declarations. Model
annotations include directly declared private attributes. Runtime projection
uses public model fields, including inherited fields, and never restores
private trust state.

| Population | Original | Expanded | Emitted |
| --- | ---: | ---: | ---: |
| Python classes | 574 | 612 | 624 |
| Direct annotations across all classes | 1,865 | 2,007 | 2,036 |
| Pydantic model declarations | 432 | 442 | 451 |
| Direct annotations on models | 1,643 | 1,679 | 1,708 |
| Registry and catalog tables | 19 | 19 | 21 |

The [formal and SQL mapping](../reference/ontology-schema.csv) includes all
56 original structures, 22 inductive types and the 16 later compiler types.
The check compares the defining source for each retained Lean module and
the normalized DDL for every original SQL table. The two additional tables
store canonical records and immutable bindings.

The [library](../../lean/Ontology/Library.lean) assigns each declaration one
concept and each field an ordered role. The [migration](../../lean/Ontology/Migration.lean)
checks the Git inventory against this library. The kernel proves that accepted
layouts retain every source declaration and recover its ordered projection.
The Git extractor and the semantic classification of a field remain reviewable
inputs. Equal field spellings alone give no evidence that two computations
implement the same function.

The two renamings separate evidence from results. The former portable
`MetricResult` becomes `MetricEvidence`, and `DiagnosticRef` becomes
`DiagnosticReceipt`. The shared result is `Result[Producer, Fields]`.
The [wire schema](../../lean/Ontology/Wire.lean) instantiates its payload
with ordered metric fields, ordered target references or a verdict.
Native measurement rows, file locators and historical addresses remain
available for existing persisted evidence. Class coverage and removal of
older storage interfaces are separate properties.

## Build and proof boundary

With the [repository environment](../../CONTRIBUTING.md) active, run
`python tools/verify_lean.py` for kernel replay, the repository axiom
allowlist, and generation checks. Run
`python tools/generate_library.py --verify-history` in a full Git clone
to compare both original trees with the published tables.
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
