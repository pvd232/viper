# Portable metric expressions

**Proposed contract** · [Checklist and results](../checklists/portable-metrics.md) · [Cosine checker](../lean/Portable/Cosine.lean)

## Guarantee

A portable metric must give the same answer on every supported computer.
For example, a model fitted twice can produce two programs in each fit.
Each program lists one weight per gene. The [restart score](../docs/explanation/portable-metrics.md)
compares the two ways to pair those programs. In the example, one pairing
wins by exactly $1/3$.

That fraction falls between two numbers in the 64-bit floating-point
format, **binary64**. Every supported computer must choose the closer
number, encoded as `0x3fd5555555555555`. A verifier must reject the next
larger number even when both workers return it.

Apply the same rule to every supported formula. Fix the original input
bits, column order, requested outputs and numerical rules. Every output
must have the same name, position and 64 bits on each machine. If the
metric permits an undefined result, the reason must match too. For
example, either vector having length zero makes cosine undefined.

## Acceptance rule

The caller supplies a formula with named outputs $e$, the ordered inputs
$x$ and the numerical rules $p$. The inputs include the positions of all
rows contributing to a mean. A worker returns a **report** $o$, an ordered
list of output names paired with their answers.

For a valid request, prove that the checker accepts exactly the report
obtained by evaluating the formula exactly and rounding each requested
answer once.

$$
\operatorname{accept}(e,x,p,o) \iff o = \operatorname{encode}_p(\operatorname{eval}(e,x)).
$$

For example, a request for the score and its four component products
requires all five fields. A report containing only the correct score fails.

Prove that an accepted report exists when the results fit and that at
most one report can pass. Every supported implementation must also produce
the report for valid, representable inputs. Count a crash, timeout or
rejected answer as an execution failure.

## Expression and arithmetic

- **PM-01** · Name each input after the parameter it supplies, such as `left`. Support vector subtraction, dot products, scalar addition and subtraction, and multiplication by a fraction. Require identical column names in the same order for operations on vector pairs.
- **PM-02** · Decode every finite 32-bit weight as an exact fraction. Check input names and vector lengths before calculating. Keep all intermediate results exact.
- **PM-03** · State the mathematics of each operation separately from its implementation. Prove that the evaluator gives the specified answer for every formula, starting with inputs and extending the proof one operation at a time.
- **PM-04** · Keep the original formula. Prove that each faster calculation preserves the value, name and position of every requested field.
- **PM-05** · Average a nonempty set of rows one column at a time. Count equal rows at distinct positions separately. Reject missing, repeated, reordered or substituted row numbers. Extend the proof to means.
- **PM-06** · Round each requested answer once to the nearest binary64 value. At an exact tie choose the number whose last bit is zero. Encode exact zero as positive zero. Preserve the sign of a tiny nonzero value that rounds to zero. Support subnormal numbers, the tiny nonzero values below the smallest normal magnitude. Reject nonfinite inputs and overflow. Require a declared condition in the inputs for every undefined result.

## Authoring and evidence

- **PM-07** · Capture the [operations a user composes in Python](../docs/reference/lean-python.md). Save the language version, argument order, operations, constants, requested outputs and numerical rules. Reject unsupported operations. Functions with the same name or the same value on one example can implement different formulas, so retain the full expression.
- **PM-08** · Record the formula and how to read its inputs in the trusted plan. Both workers must independently find the requested rows. Check which run, attempt, stage and file each execution ID belongs to. For each argument, verify the requested program ID, the source row and how many times the calculation used it. Verify the results against the original file and formula before saving and again on independent reload. Retain the original address of each measurement. Preserve existing cosine records and their version-specific rules.

Once Lean proves that only one result can pass, an exact comparison with
a verified answer can replace a repeat numerical check for identical inputs
and the same request. The [cosine proof](../lean/Portable.lean) covers this
case. Each new call still needs its own checks of the execution and inputs.

The proofs start with the data Lean receives. Python must preserve the
formula when it writes the message, authenticate the input file and run
the checker identified by the plan. Start with macOS arm64 and Linux x86-64.
Validate each new backend before claiming support.

## Two independent examples

Let $a,b$ be two programs from one fit and $c,d$ two from another, all with
genes in the same order. A dot product such as $a^\top c$ multiplies the two
weights for each gene and adds the products. The left side below subtracts
the average for the crossed pairs from the average for the original pairs.
The right side calculates the same score with one dot product.

$$
\frac{a^\top c + b^\top d - a^\top d - b^\top c}{2}
= \frac{(a-b)^\top(c-d)}{2}.
$$

Calculate one dot product when only the score is requested. If the
caller wants the four products too, preserve them and round each field
from its own exact value. Use the same language and checker to evaluate
squared distance $(a-b)^\top(a-b)$. Dispatch on operations so that both
formulas follow the same code.
