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

The `viper.portable` functions under development let you describe a calculation
one line at a time. Suppose each vector has columns `("x", "y")`. You want
the squared distance from vector b to the mean of three rows in collection A.

| Python call | What the generated class records |
| --- | --- |
| `a = portable.mean("A", ("x", "y"), (4, 9, 12))` | `Mean` lists the three rows to average in each column. |
| `b = portable.input("b", ("x", "y"))` | `Input` names the vector to supply when the formula runs. |
| `delta = portable.vsub(a, b)` | `VectorSub` records which vector to subtract from which. |
| `distance_squared = portable.dot(delta, delta)` | `Dot` uses the difference twice. |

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

## Which pieces run today?

Solid arrows show working code. Dotted arrows show what remains to let a
user send a Python formula to Lean.

```mermaid
flowchart TB
    E["Lean operation definitions"] --> G["Read argument and result types"]
    G --> P["Generate Python classes"]
    G --> S["List the operation tags"]
    A["Functions in viper.portable"] -.-> P
    P -.-> R["Save the formula and requested outputs"]
    S -.-> R
    R -.-> D["Lean reads and checks the formula"]
    D -.-> V["Evaluate in Lean"]
    L["Built-in restart example"] --> V
```

A Python model can already save a formula and read it back. The
[planned Lean reader](../../checklists/portable-metrics.md) must reconstruct
the formula, recheck column names and verify the requested field order.
The [existing reader for metric signatures](../../lean/MetricSignature.lean)
checks argument assignments. A list of arguments alone leaves the formula
unspecified.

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
