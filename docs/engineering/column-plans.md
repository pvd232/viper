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
