# Exact ordered dot products

VIPER can return a sequence of signed integers with a common scale. The caller can compare values, inspect signs and reduce the sequence in integers. Conversion to rational objects is a separate operation. This is particularly useful when a source has a few very small binary32 values that force a wide common denominator.

## Scope and entry points

Use [prepare_ordered](../../src/viper/_portable_gram.py) for an authenticated v1 request containing a single coordinate axis, nonempty finite inputs or means, and ordered dot products. A dot operand may be a source or the difference of two sources. The adapter accepts a rational multiplier per output and uses the existing [factor discovery](../../src/viper/_portable_planning.py) for eligible sums and differences. It calls discovery before inspecting the numerical layout. Unsupported expressions return `None` for the ordinary evaluator. Invalid authentication propagates as an error. Each accepted root has an address, an exact multiplier and a position in the output.

```python
from viper import _portable_gram as gram

# request is the worker's existing, authorized sharing.Request.
ordered = gram.prepare_ordered(request, uses=64)
if ordered is not None:
    selection = ordered.batch.decision
    results = ordered.evaluate()  # ordered (address, Fraction) pairs
```

This internal entry point leaves the scalar-only and complete-panel mean paths intact. It adds no public metric syntax. The caller retains responsibility for worker isolation, request freshness, verification, publication and fallback on an unsupported graph. Keep the prepared object inside the worker's admitted request lifetime. Rebuild from a new snapshot when inputs or authorization change.

The lower-level [prepare32](../../src/viper/_portable_radix.py) accepts a native binary32 matrix, mean-group indices and a signed int64 matrix of ordered pair indices. Use this numerical interface only after admission. It cannot establish provenance. For example, the following calculation involves unequal group sizes, a repeated member and a reversed request.

```python
from fractions import Fraction
import numpy as np
from viper import _portable_radix as radix

source = np.array([[1, 2], [3, 4], [5, 1]], dtype=np.float32)
rows = (((0, 1), (2,)), ((1, 1, 2), None))
queries = np.array([[0, 1], [1, 0], [0, 0]], dtype=np.int64)
batch = radix.prepare32(source, rows, queries, uses=8)
assert tuple(batch.values()) == (Fraction(-5), Fraction(-5), Fraction(13))
print(batch.decision.selected.mode, batch.decision.costs)
```

Each call to `batch.run()` recomputes the ordered numerators into fresh storage. In the native case the array has one row per requested result and least-significant uint64 word first. Treat each row as one signed two's-complement integer. The portable path returns a tuple of Python integers. `batch.numerators()` hides this distinction. The value of output j is the numerator times its outer weight divided by `batch.denominator`. Different layouts may cancel different common powers of two. Compare values by cross multiplication. For a negative outer weight reverse the sign, and for unequal weights compare the fully weighted values.

## Exact preparation

For a finite binary32 value with raw exponent e and fraction f, use the integer significand m equal to f for subnormals and 2²³ + f for normals. The value is the signed significand times 2 raised to max(e, 1) − 150. Zero needs no exponent. The native scan computes an absolute maximum word and the smallest exponent per coordinate. Exponent 255 fails validation. Choose k ≥ 0 so every source multiplied by 2ᵏ is integral. Both signs of zero represent rational zero.

For a group g of size n, let L be the least common multiple of all group sizes and let D = L · 2ᵏ. A group numerator is the sum of its scaled signed integers multiplied by L/n. Repeated observations contribute repeatedly. Each output row is either one group numerator or a difference. Both operands of each dot carry D, so the result carries D². Multipliers remain outside the dot kernel.

The scan bounds every numerator by H = L · max |2ᵏx|, doubled when a difference occurs. The common bound can be conservative. For example, outliers in unused columns may force fallback. This costs time and preserves the answer. Python integers calculate the guard before the first native shift. The general reference uses k = 149, even for the smallest subnormal. It handles large least common multiples, extreme exponent spreads, empty job lists and zero-width rows.

### Why radix helps

A signed integer v splits into a centered low digit and an integer quotient. With B = 2ᵇ and h = B/2, choose low = (v + h) mod B − h and high = (v − low)/B. Then −h ≤ low < h and v = low + B · high, including negative ties. Iterate to obtain more digits. A digit plane contains one digit position for every row and coordinate.

For any collection of signed weights and digits, the product of two weighted sums is the sum of the diagonal products plus the weighted cross terms. For positions i and j the cross term is

```math
(x_i+x_j)(y_i+y_j)-x_i y_i-x_j y_j.
```

Summation over coordinates preserves this identity. Each pair needs one new dot because both diagonals have already been computed. Three products suffice for two digits. Recovering three independent coefficients by fixed linear combinations requires at least three scalar results. That lower bound is scoped to coefficient reconstruction.

The native encoder computes each exact mean once and emits the winning layout directly from the difference. It avoids a Python integer per coordinate, repeated Python shifts and repeated conversion of lists to arrays. The same algebra implemented in Python can spend most of its time moving and allocating digits.

## Candidate inventory

| Mode | Representation | Eligibility and reconstruction |
|---|---|---|
| `python` | Arbitrary precision | Always retained. Uses the same member multiplicities and exact signed scale. |
| `direct` | Signed 64-bit inputs and signed 128-bit accumulation | Choose the smallest common right shift that satisfies both capacity bounds. Restore twice the shift after each dot. |
| `sparse` | Signed quotient and indexed nonzero remainders | One dense quotient dot and two sparse walks, with low-low overlap counted once. |
| `two` | Two balanced digits and their sum | Three widening 32-by-32-bit dots into signed 64-bit accumulators. Subtract the diagonals in 128 bits. |
| `wide` | Signed magnitude low digit, signed byte high digit and their sum | Two signed 128-bit dots and one signed 32-bit dot. High magnitudes must be ≤127 and the full high dot must fit. |
| `toom` | Three digits interpreted as a quadratic polynomial | Five widening dots at 0, 1, −1, 2 and infinity. Reconstruct by exact interpolation. |
| `matrix` | One to four balanced digits, with polarized pair sums | Dense requests only. Each binary64 product and partial sum must be exact. Gather ordered entries before integer reconstruction. |

### Exceptional coordinates

Suppose all sources of a coordinate are divisible by 2ˢ in the chosen integer unit. Integer group multipliers, summation and subtraction preserve that factor. Move every such coordinate into the bulk group. Divide both operands by 2ˢ there and restore 2²ˢ on the partial dot. Evaluate the remaining coordinates independently with four signed 58-bit digit products. The test checks the exponent of every source, so it can miss additional divisibility from trailing zeros or cancellation. Every coordinate visits exactly one side. A partition with no usable bulk is discarded.

See [sparse corrections](sparse-residual.md) when the exceptional positions are scattered across many columns. The selector can reuse the same group sums and price the exact residual support of the requested rows.

### Interpolation

For products A, B, C, D and E at the five Toom points above, E is the product of the leading coefficients. The following identities work for arbitrary vector lengths.

```text
even  = (B + C) / 2 − A − E
odd   = (B − C) / 2
third = (D − A − 4 · even − 16 · E − 2 · odd) / 6
coefficients = [A, odd − third, even, third, E]
```

All divisions are exact. The interpolation uses signed 128-bit temporaries for five signed 64-bit dot results. Their constant multipliers fit comfortably in that width. Final reconstruction uses unsigned carry propagation with sign extension into a word count chosen from the bound nH². The final signed range establishes uniqueness after modular arithmetic.

### Machine arithmetic and portability

For n coordinates bounded by a and b, n · a · b bounds every partial sum under arbitrary ordering. This covers each independent SIMD lane. The implementation checks all combined digit magnitudes before narrowing. It uses ARM NEON widening multiply-accumulate on AArch64 and a portable widening loop elsewhere. Apple platforms use synchronous dispatch. Other supported hosts use bounded POSIX threads and run a lane locally if thread creation fails.

The dense route requires every component magnitude to fit int32 and the dot envelope to be strictly below 2⁵³. The argument assumes ordinary binary64 products and sums or fused multiply-adds, with no reduced-precision arithmetic or algebraic transformation outside the model. A BLAS implementation with different arithmetic needs separate validation. The fixed-width routes assume a supported little-endian 64-bit target, Clang signed 128-bit arithmetic and arithmetic signed right shift. Missing native support selects the reference.

## What the selector optimizes

The ordinary inventory is priced first. An eligible residual survey can add one layout before the final pricing pass. For each eligible layout it estimates setup plus expected uses times execution. Ties select the earliest generated entry. The reference comes first. All prices are deterministic integer heuristics. They use operand count, width, bulk size, residual count, number of jobs and possible matrix density. The caller supplies an expected reuse count, defaulting to one. The selector reads no dataset name, labels, measured answers, timing data or benchmark IDs.

[The pricing function](../../src/viper/_portable_radix.py) is intentionally small. A direct bulk multiplication costs 100 relative units. A two-digit SIMD computation costs 90 and a five-point computation costs 155. Exceptional coordinates cost 400. Extra planes are charged for preparation and per-output reconstruction. A full Gram matrix is considered only if its area is at most four times the number of ordered jobs. These values are starting estimates. Recalibration on held-out CPUs and workloads may change winners without changing eligibility. The model establishes an estimated minimum among the enumerated candidates. It offers no guarantee of a global runtime minimum.

The default 512 MiB limit covers the native mean bank, encoded operands, output words and estimated matrix temporaries. It excludes input storage, index arrays, the Python fallback and library-private workspaces. Use a smaller limit to force the reference if native buffers would be excessive. The worker count is bounded to 1–32 lanes. When the calling application already runs multiple workers, account for their combined thread budgets.

## Trust and verification

| Obligation | Evidence |
|---|---|
| Arbitrary-precision dot bound and bit-vector model | [Accumulation.lean](../../lean/Portable/Certification/Accumulation.lean) proves magnitude, partial safety, permutation and exact accumulation. |
| Signed split, grouped scales, arbitrary weights | [Radix.lean](../../lean/Portable/Certification/Radix.lean) proves balance, mean_difference, matrix_digits and partition. |
| Reconstruction and operator ordering | The same module proves Two.three_machine, Two.subtraction_safe, toom3, vectorize and packed. |
| Sparse decomposition | [SparseResidual.lean](../../lean/Portable/Certification/SparseResidual.lean) proves the shift choice, support, capacity and ordered reconstruction claims. |
| Rounding | The gemm theorem is conditional on its nearest-rounding and reduction-tree hypotheses. |
| Selection | The automatic theorem applies [selection_preserves](../../lean/Portable/Certification/Cost.lean) to alternatives already known to implement the same answer. |
| C and Python correspondence | [Tests](../../tests/test_portable_radix.py) force eligible routes, compare to an independent Fraction oracle and cover invalid inputs, aliasing, concurrency and graph admission. |
| Audit | [VerifyAxioms.lean](../../lean/VerifyAxioms.lean) registers the new claims. |

These are mathematical model proofs. Correspondence of generated C, ctypes, CPU instructions, BLAS and memory ownership is tested empirically. The native implementation is [here](../../src/viper/_portable_radix.c). The tests can exercise both the ordinary native and generic POSIX branches on a Mac. A Linux build and Linux replay are still separate evidence.

## Build and check

From the activated VIPER checkout, use a fresh Python process after building. Production imports never invoke a compiler.

```bash
export PYTHONPATH="$PWD/src:$PWD"
python -m viper._portable_radix
python -m pytest -q tests/test_portable_radix.py
(
    cd lean
    lake build Portable.Certification.Radix
    lake env leanchecker Portable.Certification.Accumulation
    lake env leanchecker Portable.Certification.Radix
    lake env lean VerifyAxioms.lean
)
```

The full audit expects the repository's other imported modules to be built. Run the ordinary Lean project build first in a fresh checkout. The optional shared library lives in the ignored build directory under a source- and platform-specific name. Ship the C source with the package. Rebuild native code separately on each host. Keep the tested candidate inventory and the selected mode in performance evidence.
