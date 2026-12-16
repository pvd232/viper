# How VIPER evaluates a portable metric

A restart comparison can produce exactly $1/3$. A binary64 number cannot
represent that fraction exactly. VIPER keeps the fraction through evaluation
and rounds it once when it produces the requested field. On Linux x86-64 and
macOS arm64 the [same restart example](../../evidence/portable-metrics/PM-06/20261216T042506Z-1ab491b4/comparison.json)
returned `0x3fd5555555555555` for that field.

The example runs end to end in Lean. The [interoperability reference](../reference/lean-python.md)
shows how VIPER derives Python expression classes, which parts of the authoring
API remain open and where the future request decoder will connect.

## What the compiler preserves

An expression describes the calculation. A request names the results a caller
wants to keep. A plan chooses how to compute them. The compiler work here
consists of typed expressions, exact evaluation and proved transformations.
The current [plans](../../lean/Portable/Optimization.lean) are explicit.
PM-07 will capture expressions built from supported operations. A Python
function that happens to return the same score on one input gives no such
guarantee.

### From bits to an accepted report

```mermaid
flowchart TB
    X["Ordered binary32 inputs"] --> B{"Valid bindings?"}
    B -->|No| F["Reject input"]
    B -->|Yes| D["Exact rational coordinates"]
    D --> P["Certified plan"]
    D --> R["Original expression"]
    Q["Named outputs"] --> P
    Q --> R
    P --> E["Round each scalar once"]
    E -->|Finite| W["Proposed binary64 report"]
    E -->|Overflow| O["Reject report"]
    R -->|Exact values| C{"Check names, order and bits"}
    W --> C
    C -->|Yes| A["Accept report"]
    C -->|No| N["Reject proposal"]
```

1. [Decode](../../lean/Portable/Binary32.lean) each finite binary32
   coordinate as a signed integer divided by $2^{149}$. For example, the
   bits `0x3f000000` give $2^{148}/2^{149}=1/2$.
   [Input validation](../../lean/Portable/Evaluation.lean) rejects infinities,
   NaNs, oversized inputs, duplicate roles and invalid bindings.
2. [Evaluate](../../lean/Portable/Correctness.lean) the expression over exact
   rationals. The structural induction proof covers the meaning of each
   constructor, including expressions nested inside other expressions.
3. [Encode](../../lean/Portable/Encoder.lean) each requested scalar and
   [verify](../../lean/Portable/Output.lean) the proposal against the exact
   values of the original request. Each field keeps its name and position.

The proofs assume the intended inputs reach Lean. Authenticating their source
and tying each execution to its owner are separate [PM-08 obligations](../../contracts/portable-metrics.md).

## One tree, two uses of a difference

Squared distance is $(a-b)^\top(a-b)$. It uses two constructors on top of
the input nodes. Both operands of the dot product refer to the same vector
difference in the [Lean definition](../../lean/Portable/Expression.lean).
The JSON tree repeats the subexpression. Sharing in this diagram expresses
mathematical reuse, with no promise about caching.

```mermaid
flowchart LR
    A["Input a"] -->|left| S["Vector subtraction"]
    B["Input b"] -->|right| S
    S -->|left| D["Dot product"]
    S -->|right| D
    D --> R["Squared distance"]
```

The ordered axes must agree. A coordinate sequence of `(x,y)` and one of
`(y,x)` have the same length but identify different operands. The generated
Python model checks the order when constructing the tree. Lean requires the
same axis index on both sides of either operation.

## Why the requested fields change the plan

For restart separation the four input vectors may themselves be means.
The [mean](../../lean/Portable/Collection.lean) consumes the expected positions
in order. Two equal vectors from positions 4 and 9 each contribute once.
Repeating position 4 or omitting position 9 invalidates the collection.

Bilinearity gives the [verified rewrite](../../lean/Portable/Optimization.lean)

$$
s=\frac{(a^\top c + b^\top d)-(a^\top d + b^\top c)}{2}
=\frac{(a-b)^\top(c-d)}{2}.
$$

```mermaid
flowchart TB
    Q{"Requested fields"}
    Q -->|Score only| V["Compute a − b and c − d"]
    V --> S["One dot product"]
    S --> H["Scale by 1/2"]
    H --> R["separation"]
    Q -->|With components| D["Compute ac, bd, ad, bc once"]
    D --> G["Group corresponding and crossed pairs"]
    G --> T["Subtract and scale by 1/2"]
    D -->|Keep exact components| M["separation, ac, bd, ad, bc"]
    T --> M
```

Both plans preserve the score. Their complete reports differ because the
requests differ. Plan parity applies to two plans for the **same request**.

### Reproduce the restart example by hand

The [test bindings](../../lean/Portable/Output.lean) have one coordinate.
Collection A holds $1,1,0$ at positions $4,9,12$. Its mean $a$ is $2/3$.
The remaining inputs are $b=0$, $c=1$ and $d=0$. Thus $ac=2/3$, all other
products are zero, and $s=(2/3)/2=1/3$.

| Output field | Exact value | Accepted binary64 bits |
| --- | ---: | --- |
| `separation` | $1/3$ | `0x3fd5555555555555` |
| `ac` | $2/3$ | `0x3fe5555555555555` |
| `bd` | $0$ | `0x0000000000000000` |
| `ad` | $0$ | `0x0000000000000000` |
| `bc` | $0$ | `0x0000000000000000` |

The score comes from exact products. Computing it from previously rounded
components would change the specified arithmetic.

## How the encoder chooses one binary64 value

The [encoder](../../lean/Portable/Encoder.lean) searches the ordered magnitude
codes from zero through a sentinel one step past the largest finite number.
Its interval contains the winning code throughout the search. At most 63
halvings leave one candidate.

```mermaid
flowchart TB
    I["All magnitudes including overflow"] --> P["Choose central code i"]
    P --> C{"Magnitude vs. midpoint of i and i + 1"}
    C -->|Below| L["Keep codes through i"]
    C -->|Tie| T{"Is i even?"}
    C -->|Above| U["Keep codes from i + 1"]
    T -->|Yes| L
    T -->|No| U
    L --> S{"One candidate left?"}
    U --> S
    S -->|No| P
    S -->|Yes| F{"Overflow sentinel?"}
    F -->|Yes| R["Reject report"]
    F -->|No| B["Apply sign of the exact value"]
```

For magnitude $|p|/q$ and adjacent binary64 magnitudes $u_i 2^{-1074}$
and $u_{i+1} 2^{-1074}$, [the comparison](../../lean/Portable/Rounding.lean)
uses two nonnegative integers.

$$
T = 4p^2\,2^{2148}, \qquad B_i = q^2(u_i+u_{i+1})^2.
$$

$T < B_i$ keeps the lower half. At equality the even code wins. This also
covers the boundary between subnormal and normal numbers. Exact zero gets
a positive sign. A negative, nonzero value that rounds to zero keeps its
negative sign. Overflow rejects the report. The separate cosine policy
admits `zeroNorm` only when an input norm is zero.

## Why two matching answers can still fail

The [acceptance test](../../lean/Portable/Binary64.lean) checks the candidate
against its adjacent rounding boundaries. It can verify a proposed encoding
without repeating the encoder's binary search. The proof `encode_correct`
connects those two procedures.

```mermaid
flowchart TB
    X["Original request and inputs"] --> V{"First report valid?"}
    A["First report"] --> V
    V -->|No| R["Reject"]
    V -->|Yes| C{"Second report identical?"}
    B["Second report"] --> C
    C -->|No| R
    C -->|Yes| P["Accept both numerical reports"]
```

Two workers could both return `0x3fd5555555555556` for $1/3$. The first check
rejects that value, which is one representable step too high. For valid
representable requests, `accepted_exists` gives an accepted report.
`accepted_unique` forces all accepted reports to agree. `verifyPair_iff`
therefore permits one numerical check plus exact comparison for the same
request and bindings. Each worker still needs its own authorization.

Run `python tools/verify_portable_output.py` from the repository root to build
the [standalone Lean verifier](../../lean/VerifyPortableOutput.lean) and
inspect the results on your machine. See the [checklist](../../checklists/portable-metrics.md)
for the two-host comparison and evidence.
