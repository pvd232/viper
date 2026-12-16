# How Lean definitions become Python classes

To find the Python class for a dot product, start with
[`Expr.dot` in Lean](../../lean/Portable/Expression.lean). It takes two
vectors and returns one number. Both vectors must have the same column
names in the same order. Here is the relevant part of the declaration.

```text
| dot {axis : List String}
    (left right : Expr (.vector axis)) : Expr .scalar
```

Read `axis` as the list of column names, for example `["x", "y"]`. Both
arguments mention the **same variable**. Once `left` sets the order to x
then y, `right` must use x then y too. The braces tell Lean to infer the
list from the arguments. The caller supplies just the two vectors.

In Python the [generated class](../../src/viper/_portable_expression.py)
is called `Dot`. It compares `left.axis` with `right.axis` and raises
`vector axes differ` if the lists disagree. The
[test](../../tests/test_portable_expression.py) reverses the two names
on one side and checks that the operation fails. It also tries to pass
a third argument called `axis`. The class rejects that argument because
the two vectors already specify the order.

## Building a formula in Python

Use [viper.portable](../../src/viper/portable.py) to build a formula one
operation at a time. This example describes the squared distance from
vector b to the mean of three rows in collection A.

```python
from viper import portable

columns = ("x", "y")
a = portable.mean("A", columns, (4, 9, 12))
b = portable.input("b", columns)
delta = portable.vsub(a, b)
distance_squared = portable.dot(delta, delta)
```

`mean` records which rows to average in each column. `input` records
the name of the vector the caller must supply. `vsub` subtracts b from
the mean. `dot` uses that difference twice.

If the mean is `(4, 6)` and b is `(1, 2)`, the difference is `(3, 4)`.
The squared distance is $3^2 + 4^2 = 25$. At this point Python holds the
formula. Calculating 25 requires supplying the rows and running the evaluator.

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

The [integration tests](../../tests/test_portable_verification.py) send the
restart formula and squared distance through the same executable. For
squared distance, Python asks for the squared length of `(4, 6) − (1, 2)`.
Lean calculates $3^2 + 4^2 = 25$ and accepts the 64 bits for 25. Changing
the last bit makes the check fail.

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

Build with `lake -d lean build verifyPortableOutput`. Run
`lean/.lake/build/bin/verifyPortableOutput --verify request.json report.json`.
With zero arguments the [program](../../lean/VerifyPortableOutput.lean)
still runs the [fixed restart example](../explanation/portable-metrics.md).

| File | Contents |
| --- | --- |
| Request | Set `version` to 1. Each entry in `fields` has a unique `name` and the `expression` from `model_dump(mode="json")`. Supply the input rows in `inputs`. |
| Input row | Set `role` to the vector or collection name. Use `position: null` for one vector or a row number for a collection member. Supply column names in `axis` and their binary32 bits as integers in `words`. |
| Report | A list of pairs in the requested order. For a single result of one third the file contains `[["separation",4599676419421066581]]`. The integer holds the binary64 bits. |

The command prints `true` and exits with 0 on success. A wrong answer or
an invalid set of input rows gives `false` and exit code 1. A decoding error
gives a diagnostic and exit code 2. The command allows 64 nested operations
along a path through the formula.

### How we check the formula itself

Changing a dot product from $a^T c$ to $c^T a$ leaves the result unchanged.
The [test](../../tests/test_portable_verification.py) sends both formulas
through the same checker. Both pass the numerical check. A separate
[comparison in Lean](../../tests/PortableExamples.lean) checks the operations
and their arguments against the original definitions of restart separation
and squared distance. It detects the swap.

The [decoder](../../lean/Portable/Decoder.lean) builds a proof as it reads
each operation. For a dot product, the proof for the first vector must
refer to the JSON field named `left`. The second must refer to `right`.

| Theorem | What it guarantees |
| --- | --- |
| `decode_correct` | A successfully decoded formula preserves the operations, operand order, input names, columns, row numbers and exact fractions in the parsed JSON. |
| `readJob_correct` | This holds for every requested formula. The output names and their order also match the file. |
| `verify_iff` | Given the decoded request, input rows and report, the checker accepts exactly the correctly rounded answers in order. |

These proofs start with Lean's JSON parser and field readers. Python tests
exercise the writer. The caller must supply the intended request file.
[PM-08](../../checklists/portable-metrics.md) connects it to the saved run.

## How a plan identifies the original rows

A formula can use one vector twice. For example, `dot(delta, delta)` uses
the same difference twice. If `delta` is B minus C, the [plan](../../src/viper/_portable_plan.py)
looks up B and C once each. A successful check returns four uses in order,
B, C, B, C. Each use records the field, argument name, vector ID and file row.

The [integration test](../../tests/test_portable_plan.py) averages rows
0, 1 and 2 from collection A. It asks for vector IDs 13, 15 and 21 in that
order. IDs 13 and 15 have equal weights. Swapping the IDs leaves the mean
unchanged. The first row still contains 13. Requesting 15 there fails.

1. Pass the approved producer from `diagnostics.source`, its inventory
   identity and the identity of the Lean executable to `portable.plan`.
   Supply named scalar formulas in `fields`. The `keys` mapping gives one
   ID for a vector and a tuple of IDs for a mean, in the requested row order.
2. Save `plan.to_bytes()`. Retain `FileIdentity.from_bytes(data)` with the
   owner of the run, separately from the report and the saved plan.
3. Use `portable.Plan.restore(data, expected=identity)` to check the saved
   bytes against the identity the owner retained.
4. Call `portable.verify(plan, report, artifact=path, checker=binary)` with
   the JSON report as bytes. VIPER checks the file and executable, reads
   the IDs and weights from the file, and asks Lean to verify the answers.

The caller establishes which inventory belongs to the producer and keeps
the plan identity safe. Verification uses a single NPZ file with one set
of column names. A successful check establishes the answers for the selected
rows.

## How two workers produce one checked record

Create an owner with `diagnostics.new_origin("restart")`. Call
`portable.execute(plan, artifact=path, checker=binary, origin=owner, store=store)`.
Keep the returned reference with the owner, separate from the observations.
It identifies the plan, both executions and the exact bytes of the record.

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

Use `portable.reload(plan, reference, artifact=path, checker=binary, store=store)`
to check the saved bytes and repeat the parent's checks. A new process can
restore the plan first using its separately retained identity. Use the same
checker build that the plan identifies.

In the [test](../../tests/test_portable_plan.py), `record.measurement.report`
contains separation followed by squared distance. `record.address("distance")`
points to result 1 in the original file because counting starts at zero.
The input rows for that field are 3, 4, 3, 4. The output position tells you
where to find the answer. The input rows tell you how to recompute it.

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

| Term | Example from the [restart calculation](../explanation/portable-metrics.md) |
| --- | --- |
| Shape | A mean takes several vectors and returns one vector. A dot product takes two vectors and returns one number. |
| Expression | `Mean` describes taking the average of rows 4, 9 and 12 from collection A. |
| Binding | The input record for row 4 supplies the collection name, row number, column names and 32-bit weights. |
| Value | The average of 1, 1 and 0 is the exact fraction $2/3$. |
| Request | The caller asks for `separation` followed by `ac`, `bd`, `ad` and `bc`. |
| Plan | Calculate the four products once and reuse them to compute the score. |
| Outcome | The score $1/3$ rounds to `0x3fd5555555555555`. |
| Report | All five names and outcomes appear in the requested order. |

## Which rules need handwritten code?

A list of natural numbers in Lean can be empty. The mean of an empty
collection is undefined. The [Python field rules](../../src/viper/_portable_types.py)
require a nonempty list of distinct nonnegative row numbers and preserve the order.
The [Lean calculation](../../lean/Portable/Collection.lean) checks the actual
rows against the list in the request.

The multiplier in `Scale` is an exact fraction. For half, send
`{"numerator":1,"denominator":2}`. Python requires integer terms, a positive
denominator and a fraction in lowest terms. It rejects `0.5` and `2/4`.
This gives each fraction a single spelling.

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
