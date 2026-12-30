# How VIPER checks a metric result

Suppose you train a model to find patterns in gene expression data.
The model describes each pattern, or **gene program**, with one number
per gene. That number is the gene's **weight**. It tells you how strongly
the gene contributes to that pattern.

Cosine similarity measures how closely two programs agree on the relative
weights of the genes. The [cosine test](../../tests/test_portable_cosine.py)
compares programs **13** and **15**. Their similarity score is **1**. Comparing
program 15 with itself would also give **1**. To catch that mistake, VIPER
checks which programs the function received as well as the score it returned.

## 1. From a program ID to a vector

The code that fits the model assigns each program a number, its **ID**.
Imagine keeping only a few programs. Program 13 might end up first in
the saved file. It keeps its ID, and its **row number** is now 0 because
Python counts from zero. A different model fit can use ID 13 for a
different program.

The [test file](../../tests/test_portable_cosine.py) contains six made-up
programs. Each row gives the weights for the same three genes in the same
order.

| Row number | Program ID | Weight for gene 1 | Weight for gene 2 | Weight for gene 3 |
| ---: | ---: | ---: | ---: | ---: |
| 0 | 13 | 1 | 0 | 0 |
| 1 | 15 | $2^{-149}$ | 0 | 0 |
| 2 | 7 | −1 | 0 | 0 |
| 3 | 2 | 0 | 1 | 0 |
| 4 | 21 | 0 | 0 | 0 |
| 5 | 9 | 3 | 4 | 0 |

Read across the last row. Program 9 gives the first gene a weight of 3,
the second a weight of 4 and the third a weight of 0. Those three numbers,
in order, form the **vector** `(3, 4, 0)`. The term “vector ID” here
means the ID of the program those weights describe, in this case 9.
Only the three weights enter the calculation.

### Why the code calls a program ID a key

A **key** is a value you use to find a row. The program ID serves as the
key because it identifies exactly one program in this file. Two programs
can have identical weights and still have different IDs.

The [test saves three arrays](../../tests/test_entity_resolution.py).
`genes` lists the gene names once for the whole file. At position 5,
`keys[5]` holds the ID `9` and `rows[5]` holds the weights `(3, 4, 0)`.

Different projects can choose different array names. VIPER's
[`key_field` setting](../../src/viper/outputs.py) tells it where to read
the IDs. The [test](../../tests/test_bound_measurement.py) uses
`key_field="keys"`. A project that stores IDs in an array called
`program_ids` would use `key_field="program_ids"`. Either way, the
[Python lookup](../../src/viper/_entity_resolution.py) uses ID 9 to find
row 5. The ID stays 9.

### Ask for a comparison

The test fixes program 13 as the first argument and compares it with each
of the other five programs. Its first [request](../../src/viper/_diagnostic.py)
describes one call to `score(left, right)`.

```python
from viper.diagnostics import Invocation

call = Invocation(field="pair_15", request=(("left", 13), ("right", 15)))
```

Read `("left", 13)` as “give program 13 to the parameter named `left`.”
VIPER calls a parameter's name its **role**. The caller chooses `pair_15`
as the name for the result. Only `request` selects the inputs.

| Parameter | Requested program ID | Row found by Python | Weights the function reads |
| --- | ---: | ---: | --- |
| `left` | 13 | 0 | `left.weights` = $(1, 0, 0)$ |
| `right` | 15 | 1 | `right.weights` = $(2^{-149}, 0, 0)$ |

VIPER passes two objects to the [scoring function](../../tests/test_portable_cosine.py).
Each contains the gene names and the corresponding weights. VIPER separately
records `("left", 13, 0)` and `("right", 15, 1)`. A reader can now see
both the ID the caller requested and the row VIPER read.

### Why column order matters

Suppose one program lists genes `(A, B)` with weights `(3, 4)`. Another
lists `(B, A)` with weights `(1, 0)`. To calculate a **dot product**, multiply
the weights for each gene and add the products.

Multiplying by position would give $3 \times 1 + 4 \times 0 = 3$. That
pairs gene A with gene B. Write the second program in `(A, B)` order and
its weights become `(0, 1)`. Now the result is $3 \times 0 + 4 \times 1 = 4$.

VIPER calls the ordered list of gene names the **axis**. The
[Python expression builder](../../src/viper/_portable_expression.py) rejects
a dot product when the lists differ. The [Lean definition](../../lean/Portable/Expression.lean)
requires the same names in the same order.

## 2. How VIPER checks the inputs and the score

A [diagnostic plan](../../src/viper/_diagnostic.py) names the saved file,
the scoring function, the calls to make and the rule for checking the
results. [VIPER](../../src/viper/diagnostics.py) starts two Python processes
called workers. Each worker runs all five comparisons independently.

### Check the lookup before calling the function

Each [worker](../../src/viper/_workers/diagnostic.py) reads the file once
and interprets the bytes in two ways. The project's [loader](../../tests/test_bound_measurement.py)
prepares the programs for the metric. VIPER's [own reader](../../src/viper/_entity_resolution.py)
extracts the IDs, gene names and weights independently. The worker sends
both versions to a checking program written in Lean.

For program 13, Python reports row 0. The [Lean checker](../../lean/Artifact/Keyed.lean)
looks at row 0 in VIPER's copy, confirms the ID is 13 and compares the
gene names and the exact bits of each weight with the object the metric
will receive. Row 1 would fail because its ID is 15.

The row number is a **certificate** for the lookup. It tells the checker
where to verify the answer. To verify that an ID is missing, the checker
must examine the entire ID list. Each worker [checks all six rows](../../lean/Artifact/Coverage.lean)
once, then passes the same checked objects to the scoring function. All
five calls reuse program 13.

### Check the results before saving them

Each worker returns one **observation** per call. It records the call's
position in the plan, its result name, the ID and row for each argument,
and the outcome. The [parent process](../../src/viper/_verification/diagnostic.py)
that started the workers looks up the requested IDs independently and
checks both sets of observations.

```mermaid
flowchart TB
    P["Plan and saved file"] --> A["First worker scores each pair"]
    P --> B["Second worker scores each pair"]
    P --> C["Parent looks up the program IDs"]
    A --> D{"Do both workers report the requested pairs in order?"}
    B --> D
    C --> D
    D -->|No| R["Reject the group"]
    D -->|Yes| E{"Do the scores pass the chosen rule?"}
    E -->|Yes| W["Save both sets of observations"]
    E -->|No| R
```

The test uses `portable_cosine`. For two nonzero vectors, **cosine
similarity** divides their dot product by the product of their lengths.
Programs 13 and 15 both put all their weight on the first gene. The tiny
positive weight $2^{-149}$ appears in both the numerator and denominator,
so their score is exactly 1.

Here are all five [expected outcomes](../../tests/test_portable_cosine.py).
Program 13 is always on the left.

| Result name | Program on the right | Outcome | Why |
| --- | ---: | --- | --- |
| `pair_15` | 15 | 1 | Both vectors point in the same direction. |
| `pair_7` | 7 | −1 | The two vectors point in opposite directions. |
| `pair_2` | 2 | 0 | The programs put weight on different genes, so their dot product is zero. |
| `pair_21` | 21 | `zero_norm` | Program 21 has length zero, so the division is undefined. |
| `pair_9` | 9 | 0.6 | The dot product is 3. The lengths are 1 and 5, giving $3/5$. |

A chart should plot `pair_2` at zero and mark `pair_21` as undefined.

### What agreement between workers establishes

The plan's [comparison rule](../reference/api.md#portable-cosine) determines
what VIPER checks after confirming the inputs and whether a score is defined.

| Rule | Requirement for a numerical result |
| --- | --- |
| `attribution` | Both results belong to the requested call. The numbers may differ. |
| `absolute` | The numbers differ by at most $10^{-12}$. |
| `bitwise` | Both numbers have identical 64-bit representations, including the sign of zero. |
| `portable_cosine` | Both numbers equal the correctly rounded cosine of the original vectors. |

One [regression test](../../tests/test_portable_cosine.py) makes both
workers return the floating-point number immediately below 1 for `pair_15`.
The answers agree bit for bit. The [cosine checker](../../lean/Portable/Cosine.lean)
rejects both because the exact answer is 1.

## 3. What Lean checks and what Python must do

The [example metric](../../tests/test_bound_measurement.py) declares
`joint="distinct_keys"`. The [signature check](../../lean/MetricSignature.lean)
enforces that rule before the call. Asking for 15 twice fails here.
Asking for 13 and 15 passes. If a worker then reports row 1 for both
programs, the parent catches the substitution.

Lean proves properties of the data its checker receives. Python opens the
file named in the plan, sends the data to Lean and calls the metric with
the checked objects. The [worker tests](../../tests/test_bound_measurement.py)
check that the exact objects examined during verification reach the function.
The [message tests](../../tests/test_probe_session.py) change individual
fields and check how the compiled program responds.

The [stage reuse case study](lean-provenance.md#case-study--stage-reuse-from-frozen-declarations)
shows how VIPER applies the same principle to frozen declarations. Python
supplies metric and input fields to a compiled Lean function. The function
selects the stages that must execute and identifies the stream to capture.

### How Python calls the checker

The [Python client](../../src/viper/_entity_probe.py) runs the executable
named in the plan. In a session, four bytes give the message body length
and a fifth byte selects the check. The [Lean dispatcher](../../lean/Probe.lean)
rejects bodies over 8 MiB. On success, it echoes a random request identifier
called a *nonce* so Python can match the reply to its request.

| Operation byte | Question Lean answers |
| ---: | --- |
| 0 | Do the requested IDs, rows, gene names and weights agree with the source? |
| 1 | Do those checks pass and cover every ID in the file? |
| 2 | Does the request follow the function's parameter order and ID rules? |
| 3 | Do the two outcomes satisfy the selected comparison rule? |
| 4 | Is the requested ID missing from the file? |
| 5 | Do the rows match the requested IDs and are both cosine results correct? |

The [message format proof](../../lean/FrameCodec.lean) covers bytes written
by Lean's own encoder. Python writes its messages separately, which is
why the tests exercise the connection to the compiled checker.

## 4. How VIPER evaluates a new formula

For a portable formula, [two independent workers](../reference/lean-python.md#how-two-workers-produce-one-checked-record)
read the original rows and calculate the answer. The parent checks both
executions against the formula and input file before saving the result.

For an ordinary [Python metric](../../src/viper/metrics.py), VIPER can
[run the function again](../../src/viper/_verification/metrics.py) and
compare measurements. To check the arithmetic independently, Lean needs a
definition of the formula. The cosine checker has one built in.

The [portable expression library](../../src/viper/metrics.py) lets a
caller describe a formula by combining operations. For example, squared
distance subtracts two vectors and takes the dot product of the difference
with itself. [Lean defines each operation](../../lean/Portable/Expression.lean).
A [generator](../../tools/generate_lean_models.py) reads those
[definitions](../../lean/GenerateSchema.lean) to produce the Python classes.
The build checks that the generated files match. [Python tests](../../tests/test_portable_expression.py)
exercise the rules for column order and exact fractions.

The [restart example](portable-metrics.md#reproduce-the-restart-example-by-hand)
compares two ways of pairing four vectors. Its score is half the difference
between the two sums of dot products. The example shows why the outputs a
caller wants can change how VIPER computes the answer.

| Component | What it does in the restart example |
| --- | --- |
| [Request and calculation plan](../../lean/Portable/Optimization.lean) | Computing just the score takes one dot product after two vector subtractions. Asking for the four individual products as well requires the plan to return each one. |
| [Evaluator](../../lean/Portable/Evaluation.lean) | Computes with exact fractions. The score is $1/3$. |
| [Encoder](../../lean/Portable/Encoder.lean) | Rounds each requested result once. The nearest 64-bit floating-point representation of $1/3$ is `0x3fd5555555555555`. |
| [Verifier](../../lean/Portable/Output.lean) | Evaluates the original formula and checks the names, order and bits of every reported result. |

A **compiler** would choose a calculation plan from the formula and the
requested outputs. The two restart plans are handwritten in Lean. The
[standalone program](../../lean/VerifyPortableOutput.lean) runs the fixed
example. The [implementation checklist](../../checklists/portable-metrics.md)
tracks how Python supplies a formula and how VIPER connects its results
to a saved run.

### Why the size of the weights matters for the restart score

Program 15's first weight, $2^{-149}$, is the smallest positive value in
**binary32**, the 32-bit floating-point format used for the weights.
[Lean reads each weight](../../lean/Portable/Binary32.lean) as a whole number
of steps of that size. In the [cosine calculation](lean-provenance.md#how-the-cosine-check-works),
the common scale cancels when dividing by the lengths. In the restart score,
the scale affects the answer, so the evaluator keeps the exact fractions
until it rounds each requested output.

## 5. How to trace a plotted point back to the call

Find `pair_9` on the [chart](../../src/viper/visualization.py). The label
`left 13 (0) · right 9 (5)` means the worker used program 13 from row 0
and program 9 from row 5. The score is 0.6.

The [saved address](../../lean/MetricAddress.lean) identifies the results
file and the call's position in the plan, called its **ordinal**. The fifth
call has ordinal 4, even if you sort the chart and display it first. The
input row numbers 0 and 5 tell you where to find the two programs in the
model's file.

Keep the reference returned by `diagnostics.execute`. Use
[`diagnostics.reload`](../../src/viper/diagnostics.py) to check the saved
record, then `record.select("pair_9")` to inspect both workers' observations
for that call. The [guide to repeated runs](lean-provenance.md) explains
which checks VIPER repeats when workers reuse data.

## 6. Where to find the code

Use the [diagnostic API guide](../reference/api.md#verified-diagnostic-calls)
to run a comparison. The [Python and Lean guide](../reference/lean-python.md)
shows how to add an operation. The [component index](../reference/component-index.md)
lists the responsibilities of the Python and Lean files.

## 7. Batched GPU execution (proposed)

The [GPU design](../../contracts/portable-gpu.md) groups calls that use
the same formula. Suppose the caller requests calls 9 and 4 in that order
and both give one third. The GPU may finish call 4 first. Sorting by call
number would also put 4 first. The scores alone would hide the swap.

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
