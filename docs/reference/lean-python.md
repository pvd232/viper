# Lean and Python interoperability

A change to a mathematical operation starts with its Lean declaration.
VIPER generates the Python representation of the declaration. Python authors
will compose those representations through a separate public interface.
The [worked example](../explanation/portable-metrics.md) follows one score from
binary32 inputs to an accepted binary64 result.

See the [architecture specification](../explanation/architecture.md) for
the runtime path and the [component index](component-index.md) to locate
the Python and Lean sources behind each check.

## Who owns each decision?

| Decision | Source of truth | Correspondence check |
| --- | --- | --- |
| Constructors, operand order, shapes and shared axes | [Portable.Expr](../../lean/Portable/Expression.lean) | [Lean reflection](../../lean/GenerateSchema.lean) visits every constructor and checks index identity. |
| Observation field order and domain aliases | [Diagnostic.Observation](../../lean/Occurrence.lean) | The same reflection command reads the structure projections. |
| Operation spelling in Python, field descriptions and supported type mappings | [Python renderer](../../tools/generate_lean_models.py) | Regenerate the two private modules and compare their bytes. |
| Admissible host values | [Python field types](../../src/viper/_portable_types.py) | [Contract tests](../../tests/test_portable_expression.py) exercise accepted and rejected trees. The planned Lean request decoder must independently validate incoming expressions. |
| Mathematical meaning, rewrites and rounding | [Exact semantics](../../lean/Portable/Correctness.lean), [plans](../../lean/Portable/Optimization.lean) and [output verification](../../lean/Portable/Output.lean) | Replay the proofs and audit the declarations. |
| Source identity, faithful transport and checker selection | VIPER runtime | [PM-07 and PM-08](../../checklists/portable-metrics.md) track the remaining integration work. |

### From declarations to execution

Solid edges show implemented connections. Dotted edges mark the remaining
portable authoring and decoding work. The generated schema describes operations.
A metric request will also need roles, requested outputs and a numerical policy.

```mermaid
flowchart TB
    E["Lean · Portable.Expr"] -->|reflect| G["Schema generator"]
    G --> P["Python models"]
    G --> S["Operation schema v1"]
    A["Python authoring API"] -.->|compose| P
    P -.->|freeze| R["Versioned request"]
    S -.->|defines tags| R
    R -.-> D["Lean request decoder"]
    D -.-> T["Typed Lean expression"]
    L["Lean example"] --> T
    T --> V["Verified evaluation"]
```

The [observation adapter](../../src/viper/_diagnostic.py) supplies the concrete
outcome type for the [generated record](../../src/viper/_occurrence.py).
[Metric signatures](../../src/viper/_metric_signature.py) already have an
independent versioned [Lean reader](../../lean/MetricSignature.lean). Preserve
existing records and discriminators when extending either interface.

## Naming and types

Use the same domain noun across languages. Keep Python classes in PascalCase.
Convert Lean lowerCamelCase binders to snake_case. Preserve their meaning,
including qualifiers such as `expected`. Only the operation tag identifies
a constructor in serialized data. A class name can change independently.
Use the [existing suffix conventions](api.md#naming-conventions) for public
drafts, specifications, plans, receipts and results.

| Lean constructor | Python class | Tag | Python fields in order | Output |
| --- | --- | --- | --- | --- |
| `Expr.input` | `Input` | `input` | `role`, `axis` | `VectorExpr` |
| `Expr.mean` | `Mean` | `mean` | `collection_name`, `axis`, `expected_positions` | `VectorExpr` |
| `Expr.vsub` | `VectorSub` | `vsub` | `left`, `right` | `VectorExpr` |
| `Expr.dot` | `Dot` | `dot` | `left`, `right` | `ScalarExpr` |
| `Expr.add` | `Add` | `add` | `left`, `right` | `ScalarExpr` |
| `Expr.sub` | `Sub` | `sub` | `left`, `right` | `ScalarExpr` |
| `Expr.scale` | `Scale` | `scale` | `factor`, `operand` | `ScalarExpr` |

For example, Lean's `collectionName` and `expectedPositions` become
`collection_name` and `expected_positions`. The [operation inventory](../../tests/golden/portable_expression_v1.json)
records the original Lean names. The [Python classes](../../src/viper/_portable_expression.py)
expose the converted names. Package users should wait for the public authoring
API before depending on Python call syntax.

| Term | Meaning in VIPER |
| --- | --- |
| Shape | A scalar or a vector indexed by an ordered coordinate axis. |
| Expression | A symbolic tree. A vector expression can occur inside a scalar expression. |
| Binding | One input role, its axis and its binary32 coordinate bits. A collection member also carries its source position. |
| Value | The exact rational scalar or vector obtained during evaluation. |
| Request | Ordered, named scalar expressions whose results must be preserved. |
| Plan | An implementation with a proof that it produces the requested values. |
| Outcome | One binary64 encoding or an expressly permitted undefined reason. |
| Report | Ordered pairs of field names and outcomes. |

### What reflection can establish

Lean exposes the field names and types of a structure. For an indexed family
the generator opens each constructor's argument list, keeping references to
the actual bound variables. The result index determines the Python union.
An explicit `axis` on an input is data. The implicit `{axis}` in a dot product
binds *one* variable used by both operands. The generator checks that identity
before emitting a Python equality check. A vector difference inherits the
validated axis. Neither operation accepts a separate axis from the caller.

This implementation recognizes scalar and vector indices, named operands,
one ordered axis, and the field types used by the seven operations. Unknown
types, unsupported implicit arguments and unreviewed operations fail generation.
A new dependent family requires a reviewed translation for its indices.
The generator cannot derive semantic conditions such as nonempty collections
from a `List Nat` declaration alone.

The Python adapter requires distinct, nonnegative integer positions in their
original order. For the expression $x/2$, the factor is
`{"numerator":1,"denominator":2}`. Both terms are integers, the denominator
is positive and the terms are coprime. Python rejects floating-point spellings,
including `0.5`, and noncanonical fractions such as `2/4`.

A Python round trip checks the model representation. The future Lean decoder
must reconstruct the typed tree, recheck shared indices and reject malformed
requests. The existing proof starts at a typed expression. It does not certify
an arbitrary Python function or the bytes of a future request.

## Extending the language

1. Name the operands in [Expression.lean](../../lean/Portable/Expression.lean).
   Extend the evaluator, denotation and induction proofs. Review every plan
   that handles the new case.
2. Review the operation tag, field types, result index and Python spelling.
   Preserve existing tag meanings. For a breaking change, version the schema,
   retain older fixtures and define the reader compatibility policy before
   accepting persisted results. Follow the [versioning policy](versioning.md).
3. Run `python tools/generate_lean_models.py --write` from the repository root.
   Inspect the generated diff. Keep public operators, runtime behavior and
   handwritten validators outside generated files.
4. Add a positive composition and a case where the wrong role, field, axis,
   constant or shape must fail. Run `make check-lean` and
   `python -m pytest -q tests/test_portable_expression.py`.
5. Update this mapping and the affected diagram in the [worked example](../explanation/portable-metrics.md).
   Distinguish proposed connections from checks exercised by the current build.
   Add native execution evidence for any change to numerical behavior.

## Lean source layout

Keep the public checker and its proofs free of schema-generation imports.
Put reusable definitions in the family that owns their meaning. Give each
executable its own root module and keep `main` out of library imports.

| Source family | Responsibility |
| --- | --- |
| [Artifact](../../lean/Artifact.lean), [Resolution](../../lean/Resolution.lean), [Profiles](../../lean/Profiles/ControlFit.lean) | Identify and resolve entities. |
| [Wire](../../lean/Wire.lean), [PackedFit](../../lean/PackedFit.lean), [FrameCodec](../../lean/FrameCodec.lean) | Decode text and packed inputs. |
| [Delivery](../../lean/Delivery.lean), [Diagnostic](../../lean/Diagnostic.lean), [Occurrence](../../lean/Occurrence.lean), [Batch](../../lean/Batch.lean) | Check entry, observations and authorized reuse. |
| [Portable](../../lean/Portable.lean) | Integrate cosine with the existing bank and checker. |
| [Binary32](../../lean/Portable/Binary32.lean) and [Rounding](../../lean/Portable/Rounding.lean) | Share input units and the midpoint comparison between cosine and rational expressions. |
| [Portable modules](../../lean/Portable/) | Define expressions, evaluation, collection means, rewrites and numerical certification. |
| [Main](../../lean/Main.lean), [VerifyPortableOutput](../../lean/VerifyPortableOutput.lean) | Run the production probe and the standalone restart example respectively. |
| [GenerateSchema](../../lean/GenerateSchema.lean), [VerifyAxioms](../../lean/VerifyAxioms.lean) | Reflect declarations at development time and audit proof dependencies. |
