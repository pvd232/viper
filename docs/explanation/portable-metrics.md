# How VIPER gets the same score on two computers

Train the same model twice from different starting values. Each fresh
start is a **restart**. Suppose each fit gives you two gene programs, each
described by a list of weights in gene order. Which program in the second
fit best matches each program in the first?

There are two ways to pair them. The **restart separation** score compares
the average similarity of those two pairings. A positive score favors the
first pairing, a negative score favors the second and zero means they tie.
Here similarity is the **dot product**. Multiply the two weights for each
gene, then add the products. Larger weights can change this score even when
the [cosine similarity](lean-provenance.md#how-the-cosine-check-works) stays
the same.

The [fixed Lean example](../../lean/Portable/Output.lean) gives a score of
exactly $1/3$. A 64-bit floating-point number can only approximate that
fraction. The [Linux and macOS runs](../../evidence/portable-metrics/PM-06/20261216T042506Z-1ab491b4/comparison.json)
chose the same number for the score and agreed on all four products.

To reproduce the example, run `python tools/verify_portable_output.py`
from the repository root. The [script](../../tools/verify_portable_output.py)
builds a [Lean program](../../lean/VerifyPortableOutput.lean) that uses a
fixed set of inputs. The [Python and Lean guide](../reference/lean-python.md)
shows how to send a formula and inputs to the same program for checking.

## Reproduce the restart example by hand

Call the two programs from the first fit $a$ and $b$, and the two from
the second $c$ and $d$. To make the calculation easy to check, the example
uses a single column named `x`. Imagine keeping just one gene. Its weight
is the only entry in each program, so each dot product is ordinary
multiplication.

| Program | Where its number comes from | Value in column `x` |
| --- | --- | ---: |
| $a$ | Average rows 4, 9 and 12 in the input table named `A`. Those rows contain 1, 1 and 0. | $(1+1+0)/3=2/3$ |
| $b$ | Input `B` | 0 |
| $c$ | Input `C` | 1 |
| $d$ | Input `D` | 0 |

Here 4, 9 and 12 are positions in table `A`. The [mean](../../lean/Portable/Collection.lean)
counts both ones because they come from different rows. Supplying row 4
twice would give exactly the same number. VIPER rejects `(4, 4, 12)`
because the caller requested `(4, 9, 12)`.

The first pairing keeps the order of the two programs, pairing $a$ with
$c$ and $b$ with $d$. The second exchanges $c$ and $d$.

| Pairing | First product | Second product | Sum |
| --- | --- | --- | --- |
| Matching | $ac=(2/3)\cdot 1$ | $bd=0\cdot 0$ | $2/3$ |
| Crossed | $ad=(2/3)\cdot 0$ | $bc=0\cdot 1$ | $0$ |

Each pairing contains two pairs, so divide each sum by two to get its
average. Subtracting the two averages gives $(2/3-0)/2=1/3$. The first
pairing wins by one third.

The caller can ask for just `separation` or for a report that also includes
the four dot products. The last column shows each rounded number as 16
hexadecimal digits. Each digit represents four bits, so the digits specify
all 64 bits of the stored number (**binary64**).

| Output field | Exact value | Binary64 bits in the report |
| --- | ---: | --- |
| `separation` | $1/3$ | `0x3fd5555555555555` |
| `ac` | $2/3$ | `0x3fe5555555555555` |
| `bd` | $0$ | `0x0000000000000000` |
| `ad` | $0$ | `0x0000000000000000` |
| `bc` | $0$ | `0x0000000000000000` |

## Why the requested fields change the calculation

A **request** lists the results the caller wants. A **plan** specifies how
to compute them. For the score alone, subtract $b$ from $a$ and $d$ from
$c$, multiply the differences, then halve the product. In the example this
gives $(2/3-0)(1-0)/2=1/3$.

For programs with several genes, write $a^\top c$ for the dot product of
$a$ and $c$. Expanding the right side of this equation gives the left side.

$$
\frac{(a^\top c+b^\top d)-(a^\top d+b^\top c)}{2}
=\frac{(a-b)^\top(c-d)}{2}.
$$

The [optimization proof](../../lean/Portable/Optimization.lean) justifies
using the shorter formula when the user wants only the score. The shorter
formula skips the individual $a^\top c$ calculation. A request for `ac`
therefore needs a different plan. The second plan calculates the four products once
and uses their exact values to form the score.

```mermaid
flowchart TB
    Q{"Which fields did the caller request?"}
    Q -->|"Score only"| D["Subtract a − b and c − d"]
    D --> P["Take one dot product"]
    P --> H["Divide by two"]
    H --> S["Return the score"]
    Q -->|"All five"| F["Calculate ac, bd, ad and bc"]
    F --> E["Subtract the crossed sum from the matching sum"]
    E --> T["Divide by two"]
    F --> R["Return the score and the four products"]
    T --> R
```

Lean requires each plan to preserve every requested field's name, position
and value. The [two restart plans](../../lean/Portable/Optimization.lean)
are handwritten. Automatically choosing a plan for a Python formula is
future compiler work.

## How the same operations express squared distance

For a separate example, consider two points with coordinates `(x, y)`.
Take $a=(4,6)$ and $b=(1,2)$. Their difference is $(3,4)$, so the squared
distance is $3^2+4^2=25$. The [expression](../../lean/Portable/Expression.lean)
uses that difference for both arguments of a dot product.

```mermaid
flowchart LR
    A["a = (4, 6)"] --> S["a − b = (3, 4)"]
    B["b = (1, 2)"] --> S
    S -->|left| D["Dot product = 25"]
    S -->|right| D
```

Both vectors must list their column names in the same order. If $a$ labels
its entries `(x, y)` and $b$ labels them `(y, x)`, the first subtraction
would pair different quantities. VIPER rejects the expression. See the
[worked column example](architecture.md#why-column-order-matters).

## Where rounding happens

The numbers in the input file use **binary32**, a 32-bit floating-point
format. Every finite value in this format is an integer multiple of
$2^{-149}$. For example, [decoding](../../lean/Portable/Binary32.lean)
`0x3f000000` gives $2^{148}/2^{149}=1/2$ exactly.

The [evaluator](../../lean/Portable/Evaluation.lean) checks the supplied
inputs and calculates with fractions. The [correctness proof](../../lean/Portable/Correctness.lean)
starts with a single input. For each operation it proves that correct answers
for the smaller expressions give the correct answer for the larger one.
That argument applies at every depth of a formula.

```mermaid
flowchart TB
    I["File values and column names"] --> A{"Do the inputs match the request?"}
    A -->|No| R["Reject"]
    A -->|Yes| E["Decode the numbers as fractions"]
    E --> P["Run the selected plan"]
    E --> V["Evaluate the original formula"]
    P --> B["Round each requested answer once"]
    B --> Q{"Do the fields and bits match the exact answers?"}
    V --> Q
    Q -->|Yes| S["Accept the report"]
    Q -->|No| R
```

The **encoder** converts each exact fraction into the nearest binary64
number. For example, VIPER calculates `separation` from the exact value
$2/3$ for `ac`. The rounded copy of `ac` goes into the report. It stays out
of the calculation of `separation`. [Both workers](../reference/lean-python.md#how-two-workers-produce-one-checked-record)
check the original file and look up the requested rows independently.

## How the encoder chooses one binary64 value

The [encoder](../../lean/Portable/Encoder.lean) first searches for the
absolute value of the answer. Starting at zero, the bit patterns for
nonnegative finite numbers follow numerical order. Each pattern is a
possible code for the result. Lean reserves one extra code after the
largest finite value to signal overflow. A binary search cuts the range in
half each time, so at most 63 steps leave a single code.

At each step the encoder compares the exact magnitude with the point halfway
between two neighbors. If the answer falls exactly halfway, the code whose
last bit is zero wins. This rule is called **ties to even**.

```mermaid
flowchart TB
    C["Choose two neighbors near the middle"] --> Q{"Where is the exact magnitude?"}
    Q -->|"Below halfway"| L["Keep the lower half"]
    Q -->|"Above halfway"| U["Keep the upper half"]
    Q -->|"Exactly halfway"| T{"Is the lower code even?"}
    T -->|Yes| L
    T -->|No| U
    L --> S{"One code left?"}
    U --> S
    S -->|No| C
    S -->|Yes| F{"Overflow code?"}
    F -->|Yes| R["Reject the report"]
    F -->|No| B["Apply the sign"]
```

Exact zero becomes positive zero. A tiny negative value that rounds to
zero retains its negative sign. Overflow in any field rejects the report.

### Why the comparison uses integers

Write the exact magnitude as $|p|/q$, with $q>0$. Measure each neighboring
binary64 magnitude in steps of $2^{-1074}$. Call the two integer counts
$u_i$ and $u_{i+1}$. Their midpoint is
$(u_i+u_{i+1})2^{-1074}/2$. Multiplying both sides by the positive
denominators and squaring gives the two integers used in
[the Lean comparison](../../lean/Portable/Rounding.lean).

$$
T = 4p^2\,2^{2148}, \qquad B_i = q^2(u_i+u_{i+1})^2.
$$

When $T < B_i$, the exact magnitude lies below the midpoint. Integer
arithmetic lets the program decide even a tie exactly.

## Why two matching answers can still fail

Suppose both workers return `0x3fd5555555555556` for one third. The
correct encoding ends in `5`. Both workers picked the next number up. The
[verifier](../../lean/Portable/Binary64.lean) compares the exact value with
the two rounding boundaries around the first answer and rejects it.

```mermaid
flowchart TB
    F["First report"] --> V{"Does every field round correctly?"}
    I["Original formula and inputs"] --> V
    V -->|No| R["Reject"]
    V -->|Yes| C{"Do both reports match exactly?"}
    S["Second report"] --> C
    C -->|No| R
    C -->|Yes| A["Accept both reports"]
```

[Lean proves](../../lean/Portable/Output.lean) that every successfully
evaluated request whose results fit has an accepted report (`accepted_exists`).
Only one report can pass for those inputs (`accepted_unique`). That is why
checking the first report and comparing the second with it is enough
(`verifyPair_iff`). The host still checks which execution produced each report.
