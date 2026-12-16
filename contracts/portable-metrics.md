# Portable metric expressions

**Proposed contract** · [Checklist and results](../checklists/portable-metrics.md) · [Cosine checker](../lean/Portable/Cosine.lean)

## Guarantee

Run the [restart example](../docs/explanation/portable-metrics.md) on two
supported computers. Both must encode one third as `0x3fd5555555555555`.
If both workers return the next larger number, the verifier must reject
both answers.

Apply this rule to every formula built from the supported operations.
Fix the input bits, column order, requested fields and rounding rules.
Require the same 64 bits for every field on every supported machine. Where
a metric allows an undefined result, require the same reason. For example,
cosine is undefined when either vector has length zero.

## Acceptance rule

Let $e$ describe the formula and its named outputs. Let $x$ specify the
ordered input values, including which rows contribute to a mean. Let $p$
specify the rounding and undefined-result rules. A worker returns a report
$o$. Prove the following equivalence for valid requests.

$$
\operatorname{accept}(e,x,p,o) \iff o = \operatorname{encode}_p(\operatorname{eval}(e,x)).
$$

Evaluate the formula exactly, then encode the requested answers. The
checker must accept precisely that report. Prove that an answer exists when
the result fits and that only one answer can pass. Each supported backend
must actually produce the report for valid, representable inputs. A crash,
timeout or rejected answer counts as execution failure.

## Expression and arithmetic

- **PM-01** · Name each input by its role, such as `left`. Support vector subtraction, dot products, scalar addition and subtraction, and multiplication by a fraction. Require identical column names in the same order for operations on vector pairs.
- **PM-02** · Decode every finite 32-bit weight as an exact fraction. Check input names and vector lengths before calculating. Keep all intermediate results exact.
- **PM-03** · State the mathematics of each operation separately from its implementation. Prove that the evaluator gives the specified answer for every formula, starting with inputs and extending the proof one operation at a time.
- **PM-04** · Keep the original formula. Prove that each faster calculation preserves the value, name and position of every requested field.
- **PM-05** · Average a nonempty set of rows one column at a time. Count equal rows at distinct positions separately. Reject missing, repeated, reordered or substituted row numbers. Extend the proof to means.
- **PM-06** · Round each requested answer once to the nearest binary64 value. At a tie choose the even code. Encode exact zero as positive zero. Preserve the sign of a tiny nonzero value that rounds to zero. Support subnormal numbers. Reject nonfinite inputs and overflow. Require a declared condition in the inputs for every undefined result.

## Authoring and evidence

- **PM-07** · Capture the [operations a user composes in Python](../docs/reference/lean-python.md). Save the language version, argument order, operations, constants, requested outputs and numerical rules. Reject unsupported operations. Functions with the same name or the same value on one example can implement different formulas, so retain the full expression.
- **PM-08** · Record the formula and how to read its inputs in the trusted plan. Both workers must independently find the requested rows. Verify the execution IDs and owner. Check which argument received each key, which row supplied it and how many times it counted. Verify the results against the original file and formula before saving and again on independent reload. Retain the original address of each measurement. Preserve existing cosine records and their version-specific rules.

Once Lean proves that only one result can pass, an exact comparison with
a verified answer can replace a repeat numerical check for identical inputs
and the same request. The [cosine proof](../lean/Portable.lean) covers this
case. Each new call still needs its own checks of the execution and inputs.

The proofs start with the data Lean receives. Python must preserve the
formula when it writes the message, authenticate the input file and run
the checker identified by the plan. Start with macOS arm64 and Linux x86-64.
Validate each new backend before claiming support.

## Two independent examples

For four vectors with matching columns, the first optimization uses

$$
\frac{a^\top c + b^\top d - a^\top d - b^\top c}{2}
= \frac{(a-b)^\top(c-d)}{2}.
$$

Calculate one dot product when only the score is requested. If the
caller wants the four products too, preserve them and round each field
from its own exact value. Use the same language and checker to evaluate
squared distance $(a-b)^\top(a-b)$. Dispatch on operations so that both
formulas follow the same code.
