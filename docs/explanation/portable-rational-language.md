# A typed language for exact rational metrics

**Approved mathematics · implementation pending** · [Compiler requirements](../../contracts/portable-compiler.md) · [Existing Lean grammar](../../lean/Portable/Expression.lean) · [Existing operation schema](../../tests/golden/portable_expression_v1.json)

A caller can ask for the mean of three observations with values 1, 1 and 0.
VIPER checks the three source positions. Their sum is 2 and their count is 3.
The answer stays exactly 2/3 until the caller asks for a binary64 result.
The two ones have different identities. Both count.

## 1. What users can write

Use one versioned language with two levels of mathematical description.
The public expression records what the author wrote. Each named operation
has a definition in a small set of exact operations. A proof relates the two.
The compiler can keep a named operation intact to use an efficient kernel.

| Layer | Vocabulary | What must be established |
|---|---|---|
| Scalar arithmetic | Exact constants, authenticated scalar inputs, add, subtract, multiply, divide | Each operation returns the exact rational answer or fails on its specified domain. |
| Collections | Select, index, tabulate, map, zip, sum, product, count | Keep each selected position and its order. Check membership, labels, length and bounds. |
| Derived mathematics | Mean, dot product, integer power, population variance, squared distance | Prove agreement with the definition, including every rejection. |
| Algebraic transformations | Factoring, distribution, conditional cancellation | Prove that all requested fields and failures survive each transformation. |
| Execution choices | Sharing, batching, fusion, buffer reuse, matrix multiplication | Verify the chosen implementation against the same request. |

Only the first three rows describe formulas a user writes. The last two
describe decisions that VIPER can change without changing a user's formula.

## 2. Types and expressions

Let Q denote an exact rational. V[A] denotes a vector with one rational
coordinate for each name in the ordered list A. In v2 these names must be unique, including in a literal-only vector. Reject duplicate names at construction, decoding and binding. For example, [height, width]
and [width, height] require an explicit checked rearrangement before they
can be compared. S[T] is a finite ordered sequence of values of one type T.
Here T can be Q or V[A]. Member positions travel with a selection. A position
is an index, never a weight.

The following signatures are mathematical notation. The [authoring contract](portable-compiler-api.md) specifies the user API.
Generate the versioned encoding from the checked Lean definitions and freeze the wire fixtures before integration.

```text
literal(numerator, positiveDenominator)        → Q
scalarInput(binding)                          → Q
vectorInput(binding, A)                       → V[A]
add, subtract, multiply, divide                : Q × Q → Q
select(verifiedSource[T], orderedPositions)    → S[T]
index(S[T], position)                         → T
coordinate(V[A], name in A)                    → Q
coordinates(V[A])                             → S[Q]
tabulate(A, one scalar expression per name)    → V[A]
map(S[T], typed expression T → U)             → S[U]
zipWith(S[T], S[U], typed expression T × U → W) → S[W]
sum, product                                  : S[T] → T
count                                         : S[T] → Q
power                                         : Q × integer literal → Q
```

Each arrow gives the type on success. Every operation can propagate failure.
Here U and W range over the same types as T. A map or zip body is itself a
typed expression with local variables. It cannot invoke arbitrary Python.
A zip requires equal lengths and matching named coordinates where applicable.
For a dot product, establish that the two vectors have the same ordered
names **before** extracting their coordinates. Retain those labels when
a sequence originates from a vector. Vector reductions work coordinate by
coordinate on a fixed, known list A.

Use reduced fractions with a positive denominator and one spelling of zero
on the wire. Decode finite binary32 source values exactly. Authenticate a
scalar's type, source and identity as for a vector. Allow a v2
request consisting entirely of literals with no external input bindings.
Preserve the existing requirements on the v1 [plan](../../src/viper/_portable_plan.py).
All report fields are scalars. Vector and sequence outputs remain internal
to a formula in this version.

## 3. How named operations acquire their meaning

| Expression | Exact definition | Preconditions |
|---|---|---|
| mean(X) | sum(X) / count(X), coordinate by coordinate for vectors | Nonempty X with its verified members |
| dot(u, v) | Sum of u[i] × v[i] for each coordinate i | Same ordered coordinate names |
| vsub(u, v) | Vector with coordinate u[i] − v[i] | Same ordered coordinate names |
| scale(c, x) | c × x | Exact constant c |
| power(x, k) | Product of k copies for k ≥ 0. Reciprocal of the product of −k copies for k < 0 | Integer literal k. For k < 0 require x ≠ 0. |
| populationVariance(X) | mean of (x − mean(X))² over x in X | Nonempty scalar sequence. Divide by n. |
| squaredDistance(u, v) | dot(vsub(u, v), vsub(u, v)) | Same ordered coordinate names |

Coordinatewise division of a vector by n means tabulating each coordinate
divided by n. The same rule constructs a vector of differences. A dot product
and a mean remain useful public operations even though neither needs a new
axiom of arithmetic.

**Worked expression.** For X = [1, 2, 3], its mean is 2. The squared
deviations are [1, 0, 1]. Their mean is exactly 2/3. The expression for
population variance requests the same mean inside each deviation. One graph
node supplies all three uses. Each input still has its own position.
When local variables differ, the compiler must compare their resolved
bindings before sharing a calculation that depends on them.

## 4. Domain rules

| Input | Result |
|---|---|
| Empty typed collection | Sum and count give 0. Product gives 1. For vectors use a vector of zeros or ones on the declared coordinates. |
| Empty mean or population variance | Reject the calculation. |
| Singleton population variance | 0 |
| x divided by zero, including 0/0 | Reject the calculation. |
| Valid x raised to zero, including 0⁰ | 1, the empty product |
| Zero raised to a negative power | Reject the calculation. |
| An invalid base raised to zero | Reject the calculation. The base must be valid first. |
| Repeated position inside one source selection | Reject it. Repeated uses of a valid selection and equal values at distinct positions are allowed. |
| Invalid key, mismatched labels, out-of-range index or malformed value | Reject before using the affected expression. |

Type-check each map and zip body and authenticate all external bindings even for an empty sequence. Evaluate the body only for actual applications. In the typed language a well-formed `count(map([], x ↦ 1/0))` gives zero. With one member the same expression fails. A missing external binding or a failure in a strict argument computed outside the body still fails on an empty sequence.

Evaluate all supplied operands under the original domain rules, including the
inputs to count and both sides of multiplication. A failure propagates even if
an optimization would discard the offending operand. Lower division to an
explicit zero check followed by rational division. Lean's arithmetic alone
cannot specify the desired rejection behavior.

For every legal rewrite from e to f, require exact agreement on every binding
environment, with failure treated as a distinct result. Thus x/x may become
1 when VIPER proves that x exists and is nonzero. The expression 0 × (1/0)
must still fail. Independent input verification remains mandatory even when
the mathematical answer is constant.

## 5. Numerical and compatibility boundaries

The rational source interpretation takes each admitted float input or precomputed host constant at the exact value represented by its bits. Integer literals are exact. For binary32 x = 16,777,216 the mathematical expression (x + 1) − x gives 1 even when direct eager arithmetic gives 0. Keep ordinary operations exact until each final output. An explicit conversion that changes a value requires its own modeled rounding boundary and proof. Until then that conversion makes the call native. Never erase a conversion from a claimed translation.

Preserve the existing seven operations and their original versioned encoding.
Require the [Lean decoder](../../lean/Portable/Decoder.lean) and generated
Python descriptions to agree on the new constructors. Replay the old golden
messages and records using their original version. Reject unknown versions,
unexpected fields and type-invalid trees.

Round each requested exact field once under the existing
[output contract](../../lean/Portable/Output.lean). If a report also requests
the difference between two scores, subtract the exact scores before rounding
the difference. Determine any winner from the exact sign.

Integer powers remain rational wherever defined. Arbitrary roots, fractional
powers, logarithms and exponentials can produce irrational results and need a
separate numerical specification. Preserve [cosine](../../lean/Portable/Cosine.lean)
and its zero-norm outcome as a separately checked operation. The tensor
adapter supplies vectors and member lists. It introduces no general tensor
algebra or arbitrary Python execution.
