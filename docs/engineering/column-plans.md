# Prepared column plans

The private [column compiler](../../src/viper/_portable_columns.py) consumes one
typed expression and an already resolved set of columns. The caller owns source
authentication, authorization lifetime, independent execution, traces and
publication. Each prepared plan keeps a private snapshot and returns fresh
outputs. Prepare again for changed bindings. The application schema is unchanged.

## Dispatch

1. Validate the schema, all column layouts, denominators and batch lengths.
2. Rewrite a square of a scalar input as a multiplication. Fuse a sum of mapped
   squares or a sum of coordinatewise products as a dot only for the exact local
   variables and identical named vector axes. Retain the original tree for
   graph evidence. Other collection expressions continue through the interpreter.
3. Use direct arithmetic for safe single-round operations. Check a reciprocal's
   input for zero before evaluation. A named projection copies the chosen column.
4. For an unscaled floating reduction at its source width, try a scaled sum,
   a binary32 rounding interval or a bounded digit plan. Fall back to the general
   rational compiler when a guard declines the plan. Exact fraction outputs
   retain their integer representation.
5. Evaluate the original divisor guards before using the positivity of a
   denominator. A positive scalar, strictly positive read, or sum or product of
   proven positive arguments admits omission of sign normalization. An unknown
   sign keeps the original branch.

## Fused binary64 reductions

For each row of width n, take s = ceil(log2 n). Finite nonzero inputs have
binary exponents e with 2^(e−1) ≤ |x| < 2^e. Let top and emin be the extreme
exponents, ignoring zeros. The native split requires 4 ≤ n ≤ 2^20, exponents
in [−400, 400] and top−emin+2s ≤ 52. The all-zero row uses e = 1. One
ineligible row keeps the batch on the prior path. A mean additionally requires
a power-of-two width so scaling stays exact.

With B = 1.5 × 2^(top+s), round x+B once, subtract B and call the result h.
The entire interval stays in one binade. The subtraction is exact, and h is
a nearest multiple of u = 2^(top+s−52). The residual x−h has magnitude at
most u/2 and lies on the v = 2^(emin−53) grid. Each high digit in units of u
has magnitude ≤ 2^(52−s), and each residual in units of v has magnitude
≤ 2^(top−emin+s). Every partial sum therefore fits in 53 significant bits.
Scale both sums by 1 or 1/n before the final rounded add. A worker that detects
a different rounding mode rejects execution.

The shared circuit evaluator processes independent rows in tiles. Its binary64
projection computes a candidate and a retry mask together. Magnitudes use the
previous positive encoding to obtain the inward spacing. Invalid denominators
always trigger the original integer evaluator. On x86-64 the library checks AVX2,
FMA and enabled XMM/YMM state before dispatch. Portable builds retain scalar
tails and the existing fallback.

[VectorPlanes.lean](../../lean/Portable/Certification/VectorPlanes.lean) proves
the grid bounds, reconstruction, reduction-tree and lane-order results, and
the equivalence of the projection decisions. It assumes the stated arithmetic
model. The C compiler, hardware instruction semantics and the original circuit
error bounds remain separate trust assumptions.

## Exact intermediates and rational shifts

The shared evaluator retains a member's original binary32 words until a
consumer requires scalar coordinates. For direct coordinate sums, means and
population variance with at least 64 coordinates it requests an exact column
result. Dot products and squared distances use the same boundary. The parent
receives a fraction. The reference interpreter, graph visits, admission and
verification stay independent.

The integer compiler folds chains of constants into (a x + b) / d with a
positive denominator, reducing by the common divisor of all three coefficients.
The compiler registers source divisor checks before simplification, including
when the coefficient becomes zero.

Wide exact products split each aligned input into at most six signed digit
planes. For width n and s = ceil(log2 n), use k = floor((52 − s)/2) − 1 bits.
Subtracted digits have magnitude at most 2^(k+1), so each partial dot fits
inside 2^52. Sums use k = 51 − s. Wider inputs, unsupported scales and small
vectors retain the previous arithmetic. The existing rounded moment route has
its own strict 2^53 bound.

The [native kernel](../../src/viper/_portable_radix.c) evaluates the digit
products for each row, doubles mirrored entries of a square after conversion
to integers and combines equal radix powers in signed 64-bit coefficients.
The [moment planner](../../src/viper/_portable_moments.py) reconstructs the
numerator in unbounded integers using Horner's rule. NumPy provides a fallback
when the native library is absent.

For a rounded scalar shift x + p/q, the compiler retains p and q. Write h
for the nearest binary64 constant and l for the nearest binary64 residual.
The binary32 path widens the sum around x + h. The binary64 path uses TwoSum
to obtain s + e = x + h, then encloses e + l before the final add to s.
With u = 2^-53, the radius is 16u times the sum of operand magnitudes in the
corresponding step. This covers the rounded constant or tail, the sum and
endpoint arithmetic under nearest rounding. Nonzero input and constant
magnitudes must be in [2^-100, 2^100] and a nonzero residual must be at least
2^-300. Equal eligible endpoint encodings release a result. Ambiguous rows
use the original integer ratio, and unsupported inputs use the general engine.

[ExactColumns.lean](../../lean/Portable/Certification/ExactColumns.lean)
proves affine normalization, conditional endpoint agreement, digit capacity,
bilinear contraction, diagonal reconstruction and composition. The machine
bounds for the literal enclosure and the native implementation remain
assumptions at the Lean boundary.

## Adaptive precision

Build the optional [native library](../../src/viper/_portable_radix.c) with
`python -m viper._portable_radix` before starting the interpreter that will
prepare plans. Its source digest selects the build. The
[column compiler](../../src/viper/_portable_columns.py) owns immutable inputs,
validates the typed tree and checks the output contract before choosing a route.

| Eligible expression | Selected arithmetic | Refinement |
|---|---|---|
| Product over 1–16 floating coordinates | Separate signs and exponents. Multiply normalized magnitudes in pairs of independent rows. | Multiply all significands in 64-bit limbs when the rounded endpoints differ. Use exact fractions outside the normal scaling range. |
| Exact product or shared product feeding another expression | Return all product limbs and restore a common binary denominator. | Keep the result rational through the next node. |
| Scalar plus or minus a rational literal | Skip per-row screening when a common binary grid excludes all nearby target midpoints. | Retain endpoint tests and exact integer retries for ineligible shifts. |
| A scalar multiply-add divided by a scalar sum | Check all original divisors and use a compensated quotient. The five leaves may be distinct or shared. | Reevaluate uncertain rows from the original input fractions. |

The [shared evaluator](../../src/viper/_portable_rational_graph.py) uses the
exact route for eligible coordinate products. The early rounding routes apply
only at a requested binary32 or binary64 output. The compiler retains the
existing general paths when a shape, bound or native capability is unavailable.
A changed floating-point environment can invalidate a prepared screen. The
native call then reports failure before exposing results.

The [Lean model](../../lean/Portable/Certification/AdaptivePrecision.lean)
proves the composition of local error enclosures, guarded division, the
fixed-width carry bounds, product selection and a sufficient grid separation
condition. If the grid is 1/T and the reduced denominator q does not divide
pT, every relevant midpoint is at least 1/(qT) away from x + p/q. A strict
error bound below that gap permits the whole batch to skip the screen.
The [axiom audit](../../lean/VerifyAxioms.lean) includes these claims.
The numerical proofs assume the specified local rounding bounds. Hardware
modes, compiler lowering, input decoding and the emitted instructions still
require implementation tests.

## Exact moments

Let the input have width n. Use a common power of two S such that Sx has
integer coordinates. Write A for their sum and Q for the sum of their squares.
The mean is A/(nS). Population variance is (nQ−A²)/(n²S²). For a distance, use
the difference of two aligned sets of digit planes and return Q/S². A negative
scale exponent moves the remaining power of two to the numerator.

The [digit planner](../../src/viper/_portable_moments.py) extracts signed
digits by subtracting the nearest integer and scaling the residual by a power
of two. Both operations are exact within the guarded exponent range. A digit
has magnitude at most 2ᵇ. A difference needs one additional bit. Choose b so
that n times the maximum magnitude of a single term stays strictly below 2⁵³.
This bounds every partial sum, including sums in a different order. NumPy
contracts these integer planes in binary64. Each cross product is doubled only
after conversion to arbitrary-precision integers. Preparation includes the
digit decomposition and, for squared distance, subtraction of digit planes.
Each evaluation computes all requested contractions again.

For a power-of-two mean the native rounded sum can be scaled once if every
nonzero input lies between 2⁻⁷⁰ and 2⁷⁰ in magnitude and n is at most 2²⁰.
In binary32 the smallest possible nonzero scaled exact sum is then at least
2⁻¹¹³ and the largest unscaled magnitude at most 2⁹⁰. The analogous binary64
bounds also stay normal. Binary scaling preserves midpoint parity in this range.

## Executable binary32 screening

The two guarded operations are population variance and squared distance on
unscaled, finite binary32 vectors. The planner currently limits the width to
2²⁰. The proofs are independent of this limit, the row count, the exponent
distribution, the reduction tree, the CPU and the choice of numerical library.

The binary64 calculation proposes an interval. It widens the operands, uses
32(n+8)·2⁻⁵³ times the raw second moment or sum of squared differences as a
radius, moves the endpoints outward by one binary64 step and clamps to zero.
Equal finite binary32 casts nominate a screened result. Other rows take the
digit or rational refinement route. The radius is a performance heuristic.
Even a faulty reduction or an incorrect cast must pass the same release check.

### What Lean verifies

The [executable](../../lean/VerifyScreen.lean) runs the same
[packet predicate](../../lean/Portable/Certification/Screen.lean) as the kernel
proof. It consumes the original binary32 words and the actual trace bytes from
the [prepared plan](../../src/viper/_portable_screen.py). No floating-point
instruction is needed to interpret this evidence.

1. Decode each finite binary32 coordinate as an integer in units of 2⁻¹⁴⁹.
   For distance, subtract the two decoded integers before taking squares.
   Let A and Q be the resulting sum and sum of squares. The target is
   N/(d·2²⁹⁸), using (N,d) = (Q,1) for distance or (nQ−A²,n²) for variance.
   The variance equation links to the language's mean of squared deviations.
2. Use units of 2⁻¹⁰⁷⁴/d. The target is N·2⁷⁷⁶. A positive binary64 word
   contributes d times its decoded count of binary64 subnormal units. A
   binary32 word contributes d·2⁹²⁵ times its binary32 count.
3. A screened row must have two finite nonnegative binary64 endpoints that
   enclose the target. Both must belong to the output word's nearest-even
   rounding cell. A refined row checks the word against the target directly.
4. Compare twice the target with sums of adjacent values. Only an even word
   can win a tie. Zero has no lower neighbor. The virtual successor of the
   largest finite value is 2¹²⁸, which rejects a finite answer at the overflow
   midpoint. Negative zero, infinity and NaN cannot be accepted as results.
5. The theorem `packet_sound` covers every position of a well-formed accepted
   packet. `packet_rounding` proves the global minimum of the absolute error
   against all competitors after clearing the common denominator. The
   `stable` theorem gives bit-identical words for equal decoded rows even if
   two executions produced different intervals or chose different branches.

### The execution boundary

Build with `cd lean && lake build verifyScreen` or run the repository's
`python tools/verify_lean.py` from the repository root. The checker is an
explicit source-build dependency of the fast screen. In a distribution
without this executable the planner declines screening and tries the existing
digit or general rational path. No build or download runs at import time.

The plan copies the input bytes into immutable buffers. Both the calculation
and the verifier consume those same buffers. Each call recomputes every output.
The first call submits the source buffers, dimensions, operation, endpoint
bits, result bits and screening flags to the compiled checker. A changed trace
triggers a fresh check. A matching trace reuses the earlier successful verdict
on that plan under a lock. Comparison covers every byte, with no hashes or
row sampling. An unsuccessful check cannot replace a prior success. Failure
to start the checker or receive its exact success token aborts that call.
The caller gets a fresh array copied from the current checked trace.

The wire format starts with ASCII `VSC2` and three little-endian unsigned
32-bit integers for operation (0 variance, 1 distance), row count and width.
One or two row-major binary32 matrices follow. The tail has four contiguous
columns of binary64 low, binary64 high, binary32 result and an unsigned byte
(1 screen, 0 refinement). The checker rejects a length mismatch. For m rows
the tail is exactly 21m bytes. The check is local to one prepared plan.
Fresh authorization and independent worker duties remain with their callers.

### Scope and cost

The kernel proves soundness of accepted packets. It leaves the Lean compiler
and runtime, OS pipes, checker binary identity, Python serialization and the
link between the plan and authenticated bindings in the trusted base. The
proof makes no universal forward-error claim about NumPy. Other native
screens and the conditional digit-tree lemma have their original scope.
A failed or overflowing execution has no successful packet. The implication
gives no guarantee of completeness or of availability.

First use includes an independent exact pass, a process launch and source
transfer. Repeated use still computes the numerical result and compares the
21-byte trace per row. Benchmark these costs separately. The
[tests](../../tests/test_portable_columns.py) cover false enclosures despite
identical casts, corrupted warm calculations, midpoint parity, subnormal
ties, mismatched rows, bad framing, checker absence and parallel reuse.

## Fused binary32 paths

The [CPU kernel](../../src/viper/_portable_radix.c) widens source words before
arithmetic. Eight sums consume adjacent coordinates, including a tail of one
to seven entries. Distance accumulates squared differences in registers.
Variance accumulates the first and second moments together. The estimates
remain proposals for the same VSC2 checker. Tiny batches and installations
without the native library use the previous NumPy producer.

For sum and dot, the compiler bounds each term by a power of two B. A
binary32 product has at most 48 significand bits and fits exactly in
binary64. Each addend sees at most ceil(width / 8) additions and seven
merges. For width at most 2²⁰ the usual nearest-rounding sum bound is below
twice this depth times 2⁻⁵³ × width × B. The first pass uses four times
2⁻⁵³ × (ceil(width / 8) + 16) × width × B, including slack for the endpoint
operations. Ambiguity takes the original compensated pass, then integer
refinement. The guarded power-of-two mean uses the same sum.

An unscaled product of 1–64 binary32 values can use a single widened pass
when the magnitude of every nonzero factor lies between 2⁻ᵏ and 2ᵏ for
k = min(100, floor(900 / width)). Every nonzero partial product stays
normal. The radius is 8 × width × 2⁻⁵³ times the absolute computed product.
A true zero returns positive zero. Uncertain, very small and overflow
candidates go through the integer evaluator.

The circuit evaluator uses zero error for integer subgraphs bounded by
2⁵³ throughout. For a product tree with m expanded multiplies it can use
2m × 2⁻⁵³ times the computed magnitude. Addition and subtraction retain the
absolute error budget. For a quotient, the denominator estimate must exceed
twice its uncertainty in magnitude. The kernel includes numerator,
denominator, reciprocal, multiplication and endpoint error in the interval.
Only matching nonzero casts in range pass. All other rows use exact integers.
These bounds rely on the documented floating environment and compiler flags.

## Exact retries and rejection

A valid screen that leaves the sign or rounding cell uncertain requires
exact evaluation. The [column runner](../../src/viper/_portable_columns.py)
initializes retry flags to an invalid value and requires a zero or one for
each row. The quotient kernel returns a count and strictly increasing
in-range row indices. For an odd row count the last index is mandatory
because the paired kernel leaves that row for exact evaluation.

An absent optional kernel can select an exact implementation before
dispatch. A broken selected binary or malformed reply stops evaluation.
The [refinement tests](../../tests/test_portable_adaptive_precision.py)
exercise these failures. The [routing proofs](../../lean/Portable/Certification/Fallback.lean)
cover authorization, exact retry and rejection given the observed signals.
The numerical validity of a reported bound remains a separate obligation.

## Optional CUDA moment proposals

The [column compiler](../../src/viper/_portable_columns.py) accepts an explicit
[device policy](../../src/viper/_portable_screen.py) for binary32 squared
distance and population variance. The caller checks capability before
preparation and supplies a launcher and exact CPU authorization. A missing
launcher denotes a pre-dispatch miss. An explicit device request for an
unsupported expression fails. Existing callers keep their CPU behavior.

The [CUDA producer](../../src/viper/_portable_moments.cu) computes directed
binary64 bounds from finite binary32 inputs. Each invocation sends a fresh
16-byte execution ID, the VSC2 header and the source words. The reply echoes
the ID and supplies four columns in row order. The two binary64 endpoints
precede their two nearest-even binary32 casts. All fields use little-endian
encoding. A launch, copy or synchronization error ends the attempt.

Before any retry, the [Lean proposal checker](../../lean/Portable/Certification/DeviceBounds.lean)
reconstructs the exact value from the host's saved input bytes. It checks
both bounds and both casts. Equal casts determine the unique rounded answer.
Different casts require an authorized exact retry for that row. Failure of
the enclosure check rejects the batch, even when a retry would produce
the right answer. Both endpoint casts must be finite. The usual VSC2 check
then verifies every final word. The host assigns separate execution IDs
to the proposal and refinement under one owner.

The [L4 replay](../../evidence/portable-compiler/W1-PB-08/20261217-ce339f5d/verification.md)
covers both operations. This path sits below the managed metric API and
issues no managed measurement receipt.

## Independent signed audit

The [offline checker](../../lean/Portable/Certification/ColumnAudit.lean)
accepts a VCA1 packet consisting of magic, opcode, rows and words per row
as four little-endian uint32 fields. Row-major finite binary32 source words
precede one binary32 output word per row. For dot, concatenate equal-length
vectors within each row. Opcodes 0 through 8 select sum, mean, dot, product,
cube, (a×b+c)/(a+b), a×b+a×c, a+1/3 and a×b+c respectively.

The checker evaluates signed integer fractions from the original words.
A denominator of zero fails. A valid word has the mathematical sign,
including signed underflow and positive exact zero. Its magnitude must lie
in the nearest-even cell. The theorem `packet_correct` covers every row of
a successful packet. This audit validates the submitted examples. The
general machine implementation, Python binding, source authentication and
worker independence have separate obligations. VCA1 stays outside the
timed loop. VSC2 remains mandatory on the prepared moment screening route.
