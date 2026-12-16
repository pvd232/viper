# Portable metric expressions

**Proposed contract** · [Implementation checklist](../checklists/portable-metrics.md) · [Existing numerical checker](../lean/Portable/Cosine.lean)

## Guarantee

For a fixed expression, output policy and authenticated inputs, every supported execution environment must return identical binary64 bits for each requested scalar or the same declared reason for an undefined result. Two workers agreeing on an incorrect answer must fail verification.

Authors compose typed operations. VIPER specifies their meaning and checks the expression. Lean proves that each implementation and enabled rewrite preserves that meaning. Every formula built from supported operations uses the same verifier. Adding an operation extends the proof obligations.

## Acceptance rule

Let $e$ denote the frozen expression with its requested outputs, $x$ the ordered inputs including axes and multiplicities, $p$ the versioned output policy and $o$ a proposed encoded outcome. For each admitted request, prove

$$
\operatorname{accept}(e,x,p,o) \iff o = \operatorname{encode}_p(\operatorname{eval}(e,x)).
$$

Here $\operatorname{eval}$ gives the mathematical value and $\operatorname{encode}_p$ maps each requested result to its canonical word or reason. Prove existence and uniqueness separately. Uniqueness makes any two accepted results agree. Each supported backend must also produce an accepted result on valid requests. A timeout, crash or rejected answer counts as execution failure.

## Expression and arithmetic

- **PM-01** · Identify vector inputs by role. Support vector subtraction, dot product, scalar addition and subtraction, and scaling by a rational constant. Require the same ordered axis for coordinate operations. Equal lengths alone are insufficient.
- **PM-02** · Interpret finite binary32 coordinates as exact rationals. Evaluate over the entire axis without rounding intermediate expressions. Reject malformed inputs and invalid bindings before evaluation.
- **PM-03** · Define each operation independently of the executable algorithm. Prove by structural induction that the evaluator agrees with the definition for every well-typed expression.
- **PM-04** · Prove that each rewrite preserves every requested output. Retain the original expression and requested field identities even when the execution plan changes.
- **PM-05** · Add the componentwise mean of a nonempty collection of aligned vectors. Preserve each expected source occurrence. Equal vectors at distinct positions each count once. Reject missing, repeated or substituted positions. Extend evaluation and its proof to this constructor.
- **PM-06** · Round each requested exact scalar once to nearest binary64, ties to even. Exact zero encodes as positive zero. Preserve the sign of a nonzero value that rounds to zero. Support subnormals. Reject nonfinite inputs and binary64 overflow. Only a declared, input-derived condition may yield an undefined reason.

## Authoring and evidence

The [interoperability reference](../docs/reference/lean-python.md) defines
cross-language names and ownership. The [worked example](../docs/explanation/portable-metrics.md)
traces execution and separates the implemented and planned paths.

- **PM-07** · Capture supported Python expressions. Freeze the language version, ordered roles, operations, constants, requested outputs and numerical policy. Reject unsupported behavior during authoring. A name, signature or sample result alone cannot establish a formula.
- **PM-08** · Bind the expression and source interpretation to the trusted plan. Both workers independently resolve the authorized inputs. Check roles, keys, positions, multiplicities, owner and execution IDs before comparing values. Verify each proposal against the source and expression before publication and on independent reload. Retain each measurement address. Preserve the existing cosine policy and its version-bound records.

The [existing reuse proof](../lean/Portable.lean) covers cosine. For a fixed admitted request, exact comparison to an accepted outcome may replace numerical rechecking once uniqueness is proved. Each new occurrence still requires its own authorization and binding checks.

The proof covers decoded expressions and admitted values. Runtime checks must establish faithful Python extraction, wire encoding, source authentication and execution of the pinned checker. Initial targets are macOS arm64 and Linux x86-64. Validate each additional backend before claiming support.

## Two independent examples

For aligned vectors $a,b,c,d$, the initial optimization is the bilinear identity

$$
\frac{a^\top c + b^\top d - a^\top d - b^\top c}{2}
= \frac{(a-b)^\top(c-d)}{2}.
$$

A request for the scalar alone may use one dot product. A request for the four component products must retain those results as well. Round each output from its own exact value. A second formula, squared distance $(a-b)^\top(a-b)$, must use the same language and checker without a formula-specific dispatch branch.
