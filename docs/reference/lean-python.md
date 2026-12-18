# How Lean definitions become Python classes

Suppose you have three points on a map and want the squared distance
from their average position to a fourth point. You can describe the
calculation in Python before the coordinates arrive. Lean defines the
operations and the types of values each operation accepts.

## Building a formula in Python

Call the table of points `A` and the fourth point `b`. Each point has
two coordinates, `x` followed by `y`. The row numbers identify the three
points in `A` that you want to average.

```python
from viper import compiler

columns = ("x", "y")
a = compiler.rows("A", columns, (4, 9, 12)).mean(axis=0)
b = compiler.input("b", columns)
delta = a - b
distance_squared = (delta ** 2).sum()
formula = distance_squared.to_bytes()
```

The [Python test](../../tests/test_array_primitives.py) checks the
formula that these calls build. To work out its value, try these inputs.

| Source | `x` | `y` |
| --- | ---: | ---: |
| Row 4 of `A` | 2 | 4 |
| Row 9 of `A` | 4 | 6 |
| Row 12 of `A` | 6 | 8 |
| Point `b` | 1 | 2 |

1. The selection records which rows to average. Their average position is
   `(4, 6)` because $(2+4+6)/3=4$ and $(4+6+8)/3=6$.
2. `input` names a point the caller will supply separately. Here `b` is
   `(1, 2)`.
3. Subtraction pairs the coordinates in order, giving `(3, 4)`.
4. The sum of the squared entries gives $3^2+4^2=25$.

The [builders](../../src/viper/_array_formula.py) emit a V2 formula for
advanced callers. Its bytes describe a scalar expression. They contain no
data or verification result. For ordinary metrics, write the arithmetic in
a Python function and pass it to `metrics.evaluate`. The NumPy, PyTorch
and JAX frontends use the [same lowering rules](../../src/viper/_array_algebra.py).

| Operands | Supported arithmetic |
| --- | --- |
| Scalars or aligned vectors of the same shape | `+`, `-`, `*`, `/`, signed integer powers |
| Aligned vectors | Dot product with `@`, coordinate access by a nonnegative index |
| One vector | `sum()`, `prod()`, `mean()` and population variance |
| Selected rows | `sum(axis=0)`, `prod(axis=0)` and `mean(axis=0)` |

Use `compiler.scalar(name)` for a scalar input and `compiler.literal(value)`
for an integer or `fractions.Fraction`. Vector `count()` is available in
explicit formulas. The array frontends require an explicit population
correction for PyTorch variance. They reject implicit broadcasting and
mismatched coordinate order. Every coordinate of a division must be
defined, even when the formula later selects just one coordinate.

## Why both points need the same column order

The name `axis` in the code means the ordered column names, here
`("x", "y")`. If `b` lists `y` first, subtraction would pair the mean
of the x coordinates with the y coordinate of `b`. Python rejects the
formula before it sees a single number.

## Reading historical V1 evidence

The remaining V1 examples document how older plans and their generated
classes are checked. Their wire tags and internal constructors remain
stable for replay. The current compiler builds V2 expressions.

Here is how [Lean defines a dot product](../../lean/Portable/Expression.lean).

```text
| dot {axis : List String}
    (left right : Expr (.vector axis)) : Expr .scalar
```

Read `Expr (.vector axis)` as “a calculation that returns one number per
column, in this order.” Both `left` and `right` use the same `axis`.
The braces tell Lean to infer the column names from the arguments.
`Expr .scalar` means that the result is a single number.

The [generated Python class](../../src/viper/_portable_expression.py)
`Dot` checks `left.axis == right.axis`. Reversing the columns raises
`vector axes differ`. [The tests](../../tests/test_portable_expression.py)
also check that `Dot` rejects a third argument named `axis`. The inputs
already determine the column order.

## What the build generates

Lean can inspect the declarations it has already checked. This feature is
called **reflection**. [GenerateSchema.lean](../../lean/GenerateSchema.lean)
reads the arguments and result of each operation. For `dot` it checks that
the two vector types refer to the same variable. Giving them separate
variables would let incompatible vectors through. Generation fails in that
case.

[The Python generator](../../tools/generate_lean_models.py) uses Lean's
description to write three files.

| File | What to look for |
| --- | --- |
| [Expression classes](../../src/viper/_portable_expression.py) | `Dot` builds a description of the operation. Its fields hold the left and right expressions. |
| [Operation list, version 1](../../tests/golden/portable_expression_v1.json) | Each entry records the Lean name, argument types, result and tag used in saved data. |
| [Observation class](../../src/viper/_occurrence.py) | The fields come from [`Diagnostic.Observation`](../../lean/Occurrence.lean). The [Python diagnostic code](../../src/viper/_diagnostic.py) supplies the type of the outcome. |

Run `make check-lean` to regenerate all three files in memory and compare
their bytes with the checked-in versions. A matching build tells us that
the files agree with the generator. [Tests of the models](../../tests/test_portable_expression.py)
check the behavior of the Python rules the generator chose.

## How Lean checks a Python formula

The [integration test](../../tests/test_portable_verification.py) supplies
`a = (4, 6)` directly, giving the same point as the average in our example.
It asks for one result named `distance`, the squared distance to `b = (1, 2)`.
Python sends the formula and coordinates in one file and the proposed answer
in a second file. Lean recomputes the answer and checks every bit.

```mermaid
flowchart TB
    A["Python builds formulas"] --> B["Save named formulas and input rows"]
    B --> C["Lean checks the names, types and column order"]
    C --> D["Calculate the exact results"]
    D --> E{"Do all names and rounded values match in order?"}
    F["Separate report file"] --> E
    E -->|Yes| G["Accept"]
    E -->|No| H["Reject"]
```

From the repository root, run `lake -d lean build verifyPortableOutput`.
Run the [program](../../lean/VerifyPortableOutput.lean) with zero arguments
to reproduce the [fixed restart example](../explanation/portable-metrics.md).
To check a request and report like the ones the tests write, use
`lean/.lake/build/bin/verifyPortableOutput --verify request.json report.json`.

The request has three fields. Set `version` to 1. List each requested
result in `fields` with a unique `name` and the formula from
`expression.model_dump(mode="json")` under `expression`. Supply the
coordinates in `inputs`. Here is how to read the input for point `a`.

| Input field | Value in the distance test | Meaning |
| --- | --- | --- |
| `role` | `"a"` | This row supplies the point named `a` in the formula. |
| `position` | `null` | The point stands alone. For a row in a collection such as `A`, supply its row number here. |
| `axis` | `["x","y"]` | The first number is the x coordinate, the second is y. |
| `words` | `[1082130432,1086324736]` | These integers hold the 32-bit floating-point encodings of 4 and 6. |

The report lists each name and answer in the requested order. For this test
the whole report is `[["distance",4627730092099895296]]`. The large integer
holds the 64 bits for **25.0**. Increasing it by one changes the last bit.
Lean rejects that answer even though the difference is tiny.

| Exit code | What happened |
| ---: | --- |
| 0 | Lean prints `true`. Every field matches. |
| 1 | Lean prints `false`. The report failed verification or the inputs failed evaluation. |
| 2 | Lean prints a diagnostic. Check the command arguments and file formats. The reader allows at most 64 operations along a path through a formula. |

### How Lean checks the formula itself

Swapping the arguments of a dot product leaves its value unchanged. The
[Python test](../../tests/test_portable_verification.py) sends both versions.
Both pass the numerical check. A [separate comparison](../../tests/PortableExamples.lean)
checks all six formulas against the original Lean definitions and detects
the swap.

The [decoder](../../lean/Portable/Decoder.lean) proves that the first input
to a dot product came from the JSON field `left` and the second from
`right`. Lean checks a similar rule for each operation.

| Theorem | What the proof establishes |
| --- | --- |
| `decode_correct` | A decoded formula preserves the operations, argument order, input names, columns, row numbers and fractions in the parsed JSON. |
| `readJob_correct` | Each named formula matches the file. The names appear in the requested order. |
| `verify_iff` | Given the decoded request, inputs and report, the checker accepts exactly the correctly rounded answers in order. |

The proofs rely on Lean's JSON parser and field readers. Python tests
check what the writer sends. A different formula could also give 25.
[PM-08](../../checklists/portable-metrics.md) covers how to establish which
request belonged to the original run.

## How a plan identifies the original rows

A formula can use one vector twice. For example, `dot(delta, delta)` uses
the same difference twice. If `delta` is B minus C, the [plan](../../src/viper/_portable_plan.py)
looks up B and C once each. A successful check returns four uses in order,
B, C, B, C. Each use records the field, argument name, vector ID and file row.

The [integration test](../../tests/test_portable_plan.py) averages rows
0, 1 and 2 from collection A. It asks for vector IDs 13, 15 and 21 in that
order. IDs 13 and 15 have equal weights. Swapping the IDs leaves the mean
unchanged. The first row still contains 13. Requesting 15 there fails.

The internal plan builder binds the producer, inventory, selected rows
and Lean executable to the formula. The owner keeps the plan identity
independently of both the report and serialized plan. Restoration checks
that identity before passing the original file and answers to Lean.

The caller establishes which inventory belongs to the producer and keeps
the plan identity safe. Verification uses a single NPZ file with one set
of column names. A successful check establishes the answers for the selected
rows.

## How two workers produce one checked record

The historical executor records the plan, both runs and the exact bytes
of the record. Its owner keeps the reference separate from observations.

1. VIPER reserves the run, attempt and stage. It starts two fresh processes
   with different execution IDs. Each receives the plan and file locations.
2. Each worker opens the original file, looks up the keys and constructs
   its own Lean request. [The executable](../../lean/VerifyPortableOutput.lean)
   runs `--evaluate` to compute each field as an exact fraction and round once.
3. [The parent](../../src/viper/_portable_execution.py) checks the owner,
   execution IDs, roles and plan. It compares every recorded use and every
   output bit. Then it reads the source itself and runs `--verify` on the
   common answer. If both workers round one third one bit too high, this
   last check catches it. A failed attempt consumes its ID and publishes
   no checked result.

Replaying a saved result checks the stored document and producer. A field
name selects the value inside its immutable owner. The plan retains the
ordered input rows needed to reproduce that value.

## Naming and types

The tag in the `op` field identifies an operation in saved data. For
example, the tag `vsub` means vector subtraction even if a future release
renames the Python class. A **constructor** is a way to build an expression.
`VectorExpr` describes a calculation that returns a vector. `ScalarExpr`
describes one that returns a single number.

| Lean constructor | Python class | Tag | Python fields in order | Output |
| --- | --- | --- | --- | --- |
| `Expr.input` | `Input` | `input` | `role`, `axis` | `VectorExpr` |
| `Expr.mean` | `Mean` | `mean` | `collection_name`, `axis`, `expected_positions` | `VectorExpr` |
| `Expr.vsub` | `VectorSub` | `vsub` | `left`, `right` | `VectorExpr` |
| `Expr.dot` | `Dot` | `dot` | `left`, `right` | `ScalarExpr` |
| `Expr.add` | `Add` | `add` | `left`, `right` | `ScalarExpr` |
| `Expr.sub` | `Sub` | `sub` | `left`, `right` | `ScalarExpr` |
| `Expr.scale` | `Scale` | `scale` | `factor`, `operand` | `ScalarExpr` |

Lean uses `collectionName` and `expectedPositions`. Python uses
`collection_name` and `expected_positions`. Keep qualifiers such as
`expected` because the request specifies which rows must appear. Follow
the [API naming conventions](api.md#naming-conventions) for public types.

## How a formula becomes a result

In the [restart example](../explanation/portable-metrics.md), the caller
compares two ways to pair four programs. Each program has one weight.
The names below appear in the code that takes the formula to a report.

| Term | What it means in the restart example |
| --- | --- |
| Shape | A mean produces a vector, even with just one column. A dot product produces a single number. |
| Expression | `Mean` specifies rows 4, 9 and 12 of table `A` and the column name `x`. |
| Binding | One input record supplies the actual weight 1 for column `x` at row 4 of `A`. Two more records supply 1 and 0 at rows 9 and 12. |
| Value | Averaging the three weights gives $2/3$. |
| Request | The caller asks for the score `separation`, then the four products `ac`, `bd`, `ad` and `bc`. |
| Plan | Compute the four products and use their exact values to calculate the score. |
| Outcome | The score $1/3$ rounds to the 64-bit pattern `0x3fd5555555555555`. |
| Report | All five names and outcomes appear in the requested order. |

## Which rules need handwritten code?

The type `List Nat` in Lean allows an empty list of row numbers. The mean of an empty
collection is undefined. The [Python field rules](../../src/viper/_portable_types.py)
require a nonempty list of distinct nonnegative row numbers and preserve the order.
The [Lean calculation](../../lean/Portable/Collection.lean) checks the actual
rows against the list in the request.

The multiplier in `Scale` is an exact fraction. For half, send
`{"numerator":1,"denominator":2}`. Python requires integer terms, a positive
denominator and a fraction in lowest terms. It rejects both `0.5` and
the unreduced pair `(2, 4)`. This gives each fraction a single spelling.

## How to add an operation

1. Define its arguments and result in [Expression.lean](../../lean/Portable/Expression.lean).
   Add its mathematical definition and [evaluation code](../../lean/Portable/Evaluation.lean).
   Extend the [correctness proof](../../lean/Portable/Correctness.lean)
   and review [plans](../../lean/Portable/Optimization.lean) that use the new operation.
2. Choose the saved tag and Python field names. Check how the generator
   handles each type. Unknown types and unsupported implicit arguments
   stop generation. Preserve the meaning of existing tags and follow the
   [versioning policy](versioning.md) for incompatible changes.
3. Run `python tools/generate_lean_models.py --write` from the repository
   root. Review the changes. Keep custom validators and the public API
   in separate files so regeneration preserves them.
4. Test one valid formula and one mistake the operation must catch.
   Run `make check-lean` and `python -m pytest -q tests/test_portable_expression.py`.
5. Update the table above and the [worked example](../explanation/portable-metrics.md).
   For changes to numerical behavior, compare the new executable on both
   target machines and record the results.

## Where to look next

The [component index](component-index.md#lean) maps every Lean file to its
job. The [architecture guide](../explanation/architecture.md) follows a
metric call from the input file to the saved score. Keep the generation
tools out of the runtime checker's imports. Give each executable its own
`main` so a library can import both sets of definitions.

## Scalar expressions and shared calls

The [expression proofs](../../lean/Ontology/Expressions.lean) group the
22 tree operations by their ordered, named operand types. The generator
uses those 13 layouts and preserves the opcode. For example, subtraction
and division both take two operands. Their common layout still records
which arithmetic to perform. A coordinate name and a sequence offset
require different lookup operations and different types.

Each entry in an expression plan assigns a name to either a selection or
an eager scalar binding. A selection supplies authenticated rows directly.
A binding evaluates a tree over ordered selections before running the
outer expression. An empty mean must fail even inside an empty map.
An index refers to the selected order. A source position refers to the
original row.

| Retired declaration | Representation |
| --- | --- |
| SourceBinding | Name and selection in the plan |
| IndexedBinding | Select, then index, then read the coordinate |
| VectorReduction | Select, then reduce |
| ReducedBinding | Read a coordinate after reduction |
| GeometryBinding | Compare two reduced vectors in a binary expression |
| KeyedSource | Source with an authenticated plan digest as its origin |

A projected source carries the producer pin and selection in place of
the plan digest. A node can be shared while each call retains its address
and operand path. Ordered reads pair positions with members at equal
length. Empty paths identify roots in caller order. The replay check
reconstructs each use against the authenticated request.

The layout bound assumes fixed named fields. The consumer examples
identify information the implementation must preserve. They leave the
choice of Python class representation open.

## From a plan to a verified computation

A single calculation can have several execution strategies. The
[computation proofs](../../lean/Ontology/Computation.lean) identify which
information each step needs to preserve.

| Step | Decision that remains observable |
| --- | --- |
| Plan | Which source, keys, formulas, output order and checker did the owner authorize? |
| Program | Which reachable graph nodes were rewritten, and in what order must the resulting instructions visit their operands? |
| Schedule | Which calls share a physical tile and a cache lifetime? |
| Prepared evaluation | Which exact scale and arithmetic bounds apply to the frozen operands? |
| Replay | Did the two authorized workers return matching exact values, rounded bits and ordered input uses? |

A plan stores keys in first-use order. For a mean over positions 2 and 0
followed by an input, the three keys bind to those two positions and the
single input in that order. The formula supplies their roles. Plan validation
checks the key count, and resolution checks each required position against
the original file. Repeating the mean in a formula repeats its input uses.

The planner accepts a sequence of graph node indices. It reconstructs the
coefficients and operand visits from the original graph. Each reachable
rewrite emits a guard instruction that checks operands in original order
before returning its last child. The [bilinear proof](../../lean/Portable/Certification/Bilinear.lean)
shows why order matters when two operands can fail. Selection retains the
reported winner so replay can reject a different choice on a tie.

The [planner](../../src/viper/_portable_planning.py) produces an instruction
table and roots. The [resident compiler](../../src/viper/_portable_resident.py)
binds executable functions to one worker. Both modules use the local name
`Program`. The [consumer examples](counterexamples.csv) use qualified names
to distinguish them.

The scheduler stores call positions with explicit padding. Each position
selects an authenticated caller ordinal and failure boundary. A cache
flush between two demands for a shared node can double the work while
preserving the answer. The [scheduling proof](../../lean/Portable/Certification/Scheduling.lean)
covers caller order and failure propagation.

The worker trace retains the execution, purpose and authorization digest.
A leaf visit selects its field, role and ordered key and row pairs. The
parent checks these observations against the original source and verifies
each trace independently. This allows consistent local renumbering while
rejecting reordered occurrences, even for equal values.

The proofs apply to the stated representations and admission conditions.
Python tests exercise decoding, worker processes, file identity checks,
native kernels and the correspondence between these implementations and
the Lean definitions.

## Execution, knowledge, metrics and transport

The [last 50 sources](../../lean/Ontology/Lifecycle.lean) in the original
[259-entry audit](passive-audit.csv) resolve to 47 distinct declarations.
The comparison receipt adds a 48th decision because it also lost a stored
flag. The [counterexamples](counterexamples.csv) give two inputs, the
specific consumer and the two outcomes for each surviving declaration.
The generator checks each named field or method against the emitted code.

For example, a build and a diagnostic can carry the same configuration.
Only the build can supply an intermediate result. Keeping the role in a
shared record lets the verifier make that decision. Erasing the role would
make those two inputs indistinguishable. The Lean coverage theorem extends
this argument to any encoding from which the specified decision can be
read. It establishes the need for each distinction. Other layouts can
carry the same information.

| Owner | Information retained | Reconstructed or checked |
| --- | --- | --- |
| Stage application | Explicit build or diagnostic kind and configuration | The kind selects the decoder and determines whether the stage can supply intermediate results. |
| Train and evaluation stages | Fixed names for model, checkpoint, test input and predictions | Each role checks its own required inputs and outputs. |
| Stage implementation and journal encoder | Snapshot members with digest, size and relative path | Each owner enforces its file restrictions. |
| Experiment | Ordered replicate ID and seed pairs | IDs and seeds are each unique. |
| Attempt and catalog | Previous terminal reference, recovery evidence and verified benchmark | The terminal pin controls replacement. Registration checks the reference against the verified result. |
| Journal passage | Original byte offset, text, section and fields | UTF-8 length gives the end offset. The heading and fields determine the category. |
| Benchmark | Two scores and optional criterion, or two artifact digests | Both scores must meet the inclusive bound. The digests determine artifact equality. |
| HTTP implementation and request | Ordered paths, declared tools and approval for each origin | Resolution checks tool identity. The request supplies the header and prefix for a transient credential. |

### Migration

Use [`@build` and `@diagnostic`](../../src/viper/stages.py) on the stage
functions. The decorator supplies the `kind` in the saved plan. This tag
selects the matching configuration and restricts diagnostic outputs to
terminal use. Encode replicates as pairs. Stage dependencies and encoder members use
`SnapshotFileRef` in canonical `sha256`, `bytes`, `path` order.
Regenerate affected frozen documents and their digests from source.
Benchmark writers supply the criterion directly and omit derived flags.
Use `meets_criterion` on the metric result and `passed` on the comparison
receipt. HTTP implementations receive the credential value on their
context and read its header policy from the request.

All 259 original sources have a recorded decision. The wider
[declaration inventory](reopened-audit.csv) records the decision for every emitted declaration.

## Decisions in the wider inventory

The [behavior proofs](../../lean/Ontology/Behavior.lean) give a consumer,
the projected inputs it can distinguish and a decision computed on each.
The theorem applies to every encoding sufficient for that specific decision.
The generator checks each named field, method or dispatch marker against
the library and pins the set of reviewed declarations. The
[counterexamples](counterexamples.csv) use module-qualified names.

A failure tag can control recovery even if its instance has no additional
fields. For example, a rejected publication retry maps to an invalid request,
while a provider failure during publication maps to a failed publication.
The ordered handlers in the [API](../../src/viper/api.py) preserve this
distinction. The tag could live in another representation. The same limit
applies to configuration bases used for callable dispatch.

Factor selection now returns a pair of factor ID and level ID. Matrix cells
contain those pairs in declaration order. A replicate is a name and seed
pair, and the experiment stores the seed once under the checked name.
Compilation returns the run and serialized files. The run determines the
terminal plan path. Both safe YAML backends use the same mapping constructor.
The duplicate-key proof assumes the parser supplies the same ordered keys.

### Worker replies and restoration

The [local worker protocol](../../src/viper/worker.py) accepts one success
value or one error. A metric worker must supply a metric receipt on success.
A loader worker returns the literal guarantee it established. Mixed and
empty replies are rejected. The channel determines the payload type.
The local backend is fixed, and the optional timeout belongs to the request.

Restoration keeps the ordered pairs of verified references and declared
member paths under the original selector. Planning resolves destinations
and checks conflicts before retrieval. Each exported bundle has one
manifest at `manifest.json`, so the bundle path determines its location.

### Ordered jobs and exact projections

The first submission and each resident submission carry one nonempty ordered
batch of authorizations. Verification can score the first owner last. The
worker restores the caller's order before replying. A stage metric binds
either accumulated state or a callable with its context.

A packed projection consumes a denominator and a supplier of numerators.
Only a planned direct layout can justify a tighter native bound. The
[projection laws](../../lean/Ontology/Behavior.lean) assume equality of
decoded integers. They cover ordered, repeated and out-of-range selections.
The [native differential tests](../../tests/test_packed_diagnostics.py)
exercise the implementation separately. A grouping stores the full bank
count once, in row zero of its validated counts array.

### Services, transactions and workspace ownership

Use `Records.transaction(store.registry, write=True)` for a publication.
Omit the write flag for a read. A transaction owns one cache of decoded
owners. An aborted write discards its staged records. The query catalog
now exposes `diagnostics`, `assertions` and `similar` directly.
The immutable knowledge publisher still owns publication.

Use `RunWorkspaceLock.for_run` across attempt allocation and execution.
Each `AttemptWorkspace` holds its root. That root determines its six
directories and terminal document. An export records each member path
and its key as an ordered pair, so the two lists always agree in length.

A proof walk checks an active owner before returning a cached proof.
A failed computation permits a retry. A completed proof is reusable
inside the same session under its own key. Structural, execution and
benchmark proofs retain separate scopes.

### Scope of the result

The 253 previously open declarations were reviewed in groups of 116, 61,
42 and 34. Twelve were retired and one generic worker outcome was added.
The 242 resulting declarations have individual behavior witnesses. Another
56 witnesses cover compiler and API additions. Two more cover saved
artifact selection and the completed run's output mapping. Ten cover
Lean specifications, their compiled plans, worker calls and replies,
stage bindings, observations and document claims. Seven cover registered
computations, plans, worker calls and replies, and the typed values and
selections exposed by `Result`. The [full inventory](reopened-audit.csv)
includes prior reviews and has a decision for each of the 539 emitted classes.
The generator rejects a declaration with no decision and detects drift in
the set of behavior witnesses. The [reduction table](ontology-reduction.csv)
records the destination of each original declaration.

For a specified consumer, the quotient by equal answers is a minimal
sufficient representation. Every sufficient encoding must distinguish
the exhibited pair. The class count itself has no such lower bound.
A different implementation can preserve a distinction using another
type, a value, or a function. The Lean laws apply to the modeled inputs.
Python, native arithmetic and storage implementations have separate
executable checks.
