# How VIPER checks a metric result

VIPER asks two questions before saving a cosine score. Did the metric receive
the two vectors the user asked for? Is the score correct for those vectors?

The [cosine test](../../tests/test_portable_cosine.py) shows why both checks
matter. It asks for the cosine of vectors **13** and **15**. The correct
answer is **1**. A program that accidentally compares vector 15 with itself
also returns **1**.

## 1. How VIPER finds the two vectors

Here are four rows from the test file. VIPER starts counting rows at zero.

| Row in the file | Vector ID | Three weights in file order |
| ---: | ---: | --- |
| 0 | 13 | $(1, 0, 0)$ |
| 1 | 15 | $(2^{-149}, 0, 0)$ |
| 4 | 21 | $(0, 0, 0)$ |
| 5 | 9 | $(3, 4, 0)$ |

The **key** is the ID stored in the file. The **row** is where the vector
sits in that file. The **role** is the name of the argument that receives
the vector. Here is the actual call the test asks VIPER to make.

```python
from viper.diagnostics import Invocation

call = Invocation(field="pair_15", request=(("left", 13), ("right", 15)))
```

The [Python lookup](../../src/viper/_entity_resolution.py) reads the ID
column and builds a dictionary. Looking up `13` returns `0`. That gives
Python a fast way to find the weights for `left`. The
[Lean checker](../../lean/Artifact/Keyed.lean) can check the answer directly
against the original table. It looks at row 0 and asks whether the ID is 13
and the weights match what Python supplied.

```mermaid
flowchart TB
    A["Call asks for left = 13"] --> B["Python looks up ID 13"]
    B --> C{"Which row did Python return?"}
    C -->|"Row 0"| D["File says ID 13"]
    C -->|"Row 1"| E["File says ID 15"]
    E --> F["Reject the lookup"]
    D --> G{"Do labels and weights match the file?"}
    G -->|Yes| H["Accept the left argument"]
    G -->|No| F
```

This is **certificate checking**. Python supplies a small piece of evidence
that another program can check. Here the evidence is a row number. To
check a claim that ID 13 is missing, Lean has to examine every key.
[Checking the whole table](../../lean/Artifact/Coverage.lean) also establishes
that the lookup includes every key in the file. VIPER rejects duplicate IDs
because a single ID must select exactly one row.

### Why column order matters

Each column has a name. VIPER calls the ordered list of names the **axis**.
In a gene program, the names identify the genes. The file stores the list
once because every row uses the same column order.

Consider two vectors with weights `(3, 4)` and `(1, 0)`.

| Column names on the first vector | Column names on the second | What the dot product would measure |
| --- | --- | --- |
| `(x, y)` | `(x, y)` | The 1 selects the weight for x, so the result is 3. |
| `(x, y)` | `(y, x)` | The 1 belongs to y. Multiplying by position would still give 3 even though the weight for y is 4. |

VIPER rejects the second pair. The caller must put the values and their
labels in matching order. The [Python model](../../src/viper/_portable_expression.py)
checks the labels when the expression is built. The
[Lean definition](../../lean/Portable/Expression.lean) requires both vectors
to carry the same list of names.

## 2. Who runs the metric and who checks it?

A [stage](../../src/viper/stages.py) writes an output file. A
[diagnostic plan](../../src/viper/_diagnostic.py) identifies that file and
specifies the function to run, the arguments for each call and the rule
for checking the answers. VIPER calls each named result an **observation**.
For the call above, the observation records `pair_15`, the two selected
rows and the outcome.

[VIPER](../../src/viper/diagnostics.py) starts two separate Python processes.
Each [worker](../../src/viper/_workers/diagnostic.py) checks the file, verifies
the rows and runs the metric. The parent process reads the file's ID column
itself so it can catch a mistake made by both workers.

```mermaid
flowchart TB
    P["Plan and saved file"] --> A["First worker scores the pair"]
    P --> B["Second worker scores the pair"]
    P --> C["Parent looks up the IDs again"]
    A --> D{"Do both workers report the expected rows?"}
    B --> D
    C --> D
    D -->|No| R["Reject the group"]
    D -->|Yes| E{"Do the scores pass the chosen rule?"}
    E -->|Yes| W["Write the records"]
    E -->|No| R
```

The [comparison rule](../reference/api.md#portable-cosine) determines what
the reader can conclude from two matching scores.

| Rule | What VIPER requires after it has checked the inputs |
| --- | --- |
| `bitwise` | The two numbers have identical 64-bit encodings, including the sign of zero. Both workers could make the same arithmetic mistake. |
| `absolute` | The two numbers differ by at most $10^{-12}$. |
| `attribution` | Each outcome belongs to the requested call. The numbers may differ. |
| `portable_cosine` | Lean checks both answers against the cosine of the original vectors. A zero vector requires the reason `zero_norm`. |

For IDs 13 and 9, the dot product is 3 and the lengths are 1 and 5. Their
cosine is $3/5$. For IDs 13 and 21, the second length is zero, so division
would be undefined. For IDs 13 and 15, both vectors point in the same
direction. Lean rejects even two matching answers one floating-point step
below 1. The [regression tests](../../tests/test_portable_cosine.py) exercise
all three cases.

## 3. What does Lean prove about Python?

A proof applies to the data and operations described in Lean. Three distinct
checks connect those proofs to the Python program.

| Question | What VIPER checks | What remains to check |
| --- | --- | --- |
| Do both languages describe a dot product the same way? | [Lean reads its own declarations](../../lean/GenerateSchema.lean). A [generator](../../tools/generate_lean_models.py) turns them into Python classes. The build compares the generated files byte for byte. | [Tests](../../tests/test_portable_expression.py) check the Python rules for rejecting reversed columns and inexact constants. |
| Did this call receive vector 13? | The compiled Lean program checks the supplied row against the table it decoded. | Python must read the intended file and pass the checked values to the actual function. |
| Did Python send the right data to Lean? | [Tests](../../tests/test_probe_session.py) send real messages to the compiled checker and corrupt individual fields. | Each test covers the messages it exercises. The [proof for Lean's encoder](../../lean/FrameCodec.lean) applies to the bytes Lean itself writes. |

Two Python functions can accept the same argument types and calculate
different formulas. The [signature check](../../lean/MetricSignature.lean)
establishes which keys may fill each argument. A numerical check such as
`portable_cosine` establishes what the answer must be.

### How Python calls the checker

The [Python client](../../src/viper/_entity_probe.py) runs the executable
identified in the plan. In a session, the first four bytes tell Lean how
many bytes to read. The fifth byte chooses the operation. The
[dispatcher](../../lean/Probe.lean) rejects bodies over 8 MiB. On success
it echoes the request's random identifier, called a *nonce*, so Python
can match the reply to the pending request.

| Operation byte | Question Lean answers |
| ---: | --- |
| 0 | Do the supplied rows match the requested keys and values? |
| 1 | Do those checks pass for a set that covers every key in the file? |
| 2 | Are the argument names in order and the key choices allowed? |
| 3 | Do the two recorded outcomes meet the comparison rule? |
| 4 | Is this key absent from the file? |
| 5 | Are these the requested rows, and are both cosine answers correct? |

## 4. How VIPER evaluates a new formula

For a portable formula, [two independent workers](../reference/lean-python.md#how-two-workers-produce-one-checked-record)
read the original rows and calculate the answer. The parent checks both
executions against the formula and input file before saving the result.

Users can already run ordinary [Python metrics](../../src/viper/metrics.py).
For those metrics, VIPER can [rerun the function](../../src/viper/_verification/metrics.py)
and compare measurements. The Python code defines the arithmetic.

The portable expression library takes a different approach. A formula is a
tree of operations. For squared distance, subtract the vectors and take the
dot product of the difference with itself. Lean defines what each operation
means. A proof for each way to build the tree covers every formula assembled
from those operations.

The [restart example](portable-metrics.md#reproduce-the-restart-example-by-hand)
shows how the pieces fit together. Its answer is exactly one third.

| Component | What it does in this example |
| --- | --- |
| [Expression](../../lean/Portable/Expression.lean) | Specifies the score using four dot products. |
| [Request and plan](../../lean/Portable/Optimization.lean) | A request lists the outputs to keep. A plan for the score alone can use one dot product. A request for all four products must return them too. |
| [Evaluator](../../lean/Portable/Evaluation.lean) | Calculates with fractions and keeps the exact value $1/3$. |
| [Encoder](../../lean/Portable/Encoder.lean) | Finds the nearest representable 64-bit number, `0x3fd5555555555555`. |
| [Verifier](../../lean/Portable/Output.lean) | Evaluates the original formula and checks the returned names, order and bits. The next number up fails. |

The word **compiler** here refers to turning a formula into a calculation
that preserves the requested results. Today the restart plans are written
explicitly in Lean. The [Python classes](../reference/lean-python.md) can
describe both formulas. The [standalone checker](../../lean/VerifyPortableOutput.lean)
evaluates each worker's request and checks their answers. [PM-08](../../checklists/portable-metrics.md)
ties that request to its original run.

### Why cosine and restart separation use different arithmetic

Both calculations start by [reading a 32-bit weight](../../lean/Portable/Binary32.lean)
as a whole number of steps of size $2^{-149}$. For example, the first
weight of vector 15 is exactly one step. In [cosine](lean-provenance.md#how-the-cosine-check-works),
the step size cancels when we divide by the lengths. For restart separation,
changing the size of the weights changes the score.

```mermaid
flowchart TB
    A["Read each 32-bit weight"] --> B["Count steps of size 2⁻¹⁴⁹"]
    B -->|"Cosine"| C["Cancel the common scale"]
    B -->|"Restart separation"| D["Keep the exact fractions"]
    C --> E["Check rounding using squared lengths"]
    D --> F["Round each requested result once"]
    E --> G["Check the reported bits"]
    F --> G
```

## 5. How to trace a plotted point back to the call

Suppose a chart displays `pair_15` after sorting the scores. Its place on the
chart can change. The [recorded address](../../lean/MetricAddress.lean)
still identifies the original file and the call's zero-based position in that
file. VIPER calls this position the **ordinal**. The ordinal counts calls.
The row number counts vectors in the input file.

The [plotter](../../src/viper/visualization.py) reads the saved measurements
after [reload](../../src/viper/diagnostics.py) verifies the records. Keep the
file reference with the chart so a reader can recover the original call.
See [how VIPER checks repeated runs](lean-provenance.md) for the checks that
still run when workers reuse data.

## 6. Where to find the code

The [component index](../reference/component-index.md) lists every Python
and Lean file. Start with the [Python and Lean mapping](../reference/lean-python.md)
to add an operation, or the [arithmetic walkthrough](portable-metrics.md) to
reproduce a score by hand.

## 7. Batched GPU execution (proposed)

The [GPU design](../../contracts/portable-gpu.md) starts with one formula and
many calls. Suppose a GPU processes calls 9 and 4 together. Both return
one third. If the driver sorts the answers by call number, the scores look
right even though it has swapped the calls. VIPER must return 9 first and 4
second because the caller requested that order.

```mermaid
flowchart TB
    A["Calls 9 and 4 in that order"] --> B["Assign rows to the GPU"]
    B --> C{"Did the GPU return both calls with the right rows?"}
    C -->|No| X["Reject this attempt"]
    C -->|Yes| D{"Can VIPER certify the arithmetic?"}
    D -->|Yes| E["Keep the checked answers"]
    D -->|"Uncertain rounding"| F["Recompute with exact fractions"]
    D -->|"Invalid evidence"| X
    F -->|Success| G["Return call 9 then call 4"]
    F -->|Failure| X
    E --> G
```

The current verifier computes the exact answer again. That work could cost
more than the GPU saves. The [benchmark plan](../../checklists/portable-gpu.md)
measures the time from reading the inputs to saving the checked results,
alongside the time the GPU spends on arithmetic alone.

### How 1,978 comparisons fit on a GPU

For one restart comparison, the user supplies four vectors and asks for

$$
S(a,b,c,d) = \frac{a^\top c + b^\top d - a^\top d - b^\top c}{2}
           = \frac{(a-b)^\top(c-d)}{2}.
$$

[Lean proves the equality](../../lean/Portable/Optimization.lean). If the
score is the only field requested, VIPER could use the right-hand formula
to replace four dot products with one. If the user also wants the four
products, VIPER must return them too.

Imagine stacking the 1,978 comparisons in four matrices, one for each of
$a,b,c,d$. Each matrix has 1,978 rows and 2,000 columns. Row $i$ in all
four matrices belongs to comparison $i$. With the matrices already on the
GPU, the PyTorch expression `((A - B) * (C - D)).sum(dim=1) / 2` performs
the two differences and multiplication at 3,956,000 positions. Summing
across each row and halving gives 1,978 scores. A user would write the
formula once. VIPER would generate the batched calculation.

This illustrates the parallel work. Floating-point subtraction, products
and sums can each round. Even a repeatable GPU result can differ by a bit
from the exact score rounded once. The initial implementation must check
each proposed answer against Lean and recompute an incorrectly rounded
score exactly. Invalid inputs or missing calls invalidate the batch.

### How other formulas use the same operations

Let $B$ be the number of compatible calls and $D$ the number of columns in
each vector. Each row of a vector result belongs to one call. Each scalar
operation returns one number per call.

| Lean operation | Work for the GPU | Result shape |
| --- | --- | --- |
| `Expr.input` | Gather the vector requested by each call. | $B \times D$ |
| `Expr.mean` | Sum each group's rows by column and divide by that group's size. | $B \times D$ |
| `Expr.vsub` | Subtract matching entries. | $B \times D$ |
| `Expr.dot` | Multiply matching entries and sum across each row. | $B$ |
| `Expr.add` | Add corresponding scores. | $B$ |
| `Expr.sub` | Subtract corresponding scores. | $B$ |
| `Expr.scale` | Multiply each score by the same rational constant. | $B$ |

The planner could batch compatible calls automatically. It could combine
several operations in one GPU kernel, compute a repeated expression once,
and keep checked vectors and means in device memory within each worker.
For all 171 unordered pairs of 19 vectors, it could form a matrix of dot
products with one matrix multiplication and gather the requested entries.
For just a few pairs, computing each pair directly may cost less. [GPU-06](../../contracts/portable-gpu.md#gpu-06-establish-parity-and-measure-cost)
requires measuring the cost of checking and saving the answers too.
