# Sparse corrections for exact ordered dot products

A small value in every source column can force a wide integer representation even when almost all prepared coordinates are aligned. Measuring precision at the level of whole columns loses that information. The sparse candidate measures the individual remainders of the **prepared rows**, then charges for the rows actually used in the ordered request. Its public entry points and result representation are identical to [the other radix candidates](radix.md).

## One worked example

Take signed integer numerators x = (−9, 8, 3) and y = (4, −7, 5). Use B = 4 for illustration.

| Part | x | y |
|---|---|---|
| Floor quotient | (−3, 2, 0) | (1, −2, 1) |
| Nonnegative remainder | (3, 0, 3) | (0, 1, 1) |
| Positions of nonzero remainders, numbered from zero | 0, 2 | 1, 2 |

The dense quotient dot is −7. Walking x’s index list gives 3·1 + 3·1 = 6 for the first mixed dot. Walking y’s list gives 1·2 + 1·0 = 2 for the second. On the first walk, the low-plane lookups in y are 0 and 1. The overlap contribution is 3·0 + 3·1 = 3. The final numerator is 16·(−7) + 4·(6 + 2) + 3 = −77. The original computation gives −36 − 56 + 15 = −77. Discarding the shared position would give −80.

## General identity and units

Every finite binary32 source is decoded as a signed integer in a common unit. Let D = L · 2ᵏ where L is the least common multiple of the nonempty group sizes. Each group sum is multiplied by L divided by its size. Subtract the right group if present. This gives integer rows x and y with physical values x/D and y/D. Group membership order, duplicate members and unequal sizes survive the conversion.

For every integer v, set q(v) = floor(v/B) and r(v) = v − B q(v), where B = 2ˢ. Thus 0 ≤ r(v) < B, including when v is negative. Apply this decomposition at every position.

$$
x^T y =
 B^2 q(x)^T q(y) +
 B\left[r(x)^T q(y) + r(y)^T q(x)\right] +
 r(x)^T r(y).
$$

One dense reduction visits n coordinates. The two mixed reductions visit |Sₓ| + |Sᵧ| indices, where S contains the positions with nonzero remainder. Either side suffices for the final term. The kernel also reads the other low plane on the shorter walk. Each overlap is counted once even for a self dot. Reversal changes which operand is visited first and leaves the result unchanged. The output slot always belongs to the original ordered pair.

The returned denominator is D². A requested rational weight is applied at the existing consumer boundary. For the separation score the outer weight is 1/2. All three contributions are added as signed shifts into the existing multiword result. Their sum represents the exact numerator. Each run recomputes it from the prepared operands.

## Why the minimum shift is sufficient

Let H bound every absolute input numerator *after* forming the differences. Write M = 2¹²⁷ − 1. For n > 0 define

$$
C=\min\left(2^{63}-1,\left\lfloor\sqrt{\lfloor M/n\rfloor}\right\rfloor\right).
$$

The sparse branch considers H > C. Choose s as the bit length of floor((H − 1)/C). This is the least integer satisfying H ≤ 2ˢ C. Subtracting one matters at exact powers of two. Negative division requires Q = ceil(H/B), since a floor quotient can have larger magnitude than a truncation toward zero. Let R = B − 1.

| Checked quantity | Limit | Reason |
|---|---|---|
| Q | 2⁶³ − 1 | Each stored quotient fits a signed word |
| n Q² | M | Every partial quotient reduction fits |
| 2 n Q R | M | Both signed mixed reductions share one accumulator |
| n R² | M | The overlap reduction fits even for a self dot |
| n H² | Signed output range | The final numerator fits after modular shifted addition |

The original common envelope, input checks and arbitrary-precision fallback remain in effect. Shifts above 62 and peaks at or above 2¹¹⁶ decline this implementation. These are implementation limits. When the shift grows, every existing nonzero remainder stays nonzero, because divisibility by a larger power of two implies divisibility by every smaller power. Larger shifts cannot shorten a support list or narrow the low plane. That dominance result applies within this representation and cost model. Different kernels may benefit from different shifts.

## Implementation and selection

1. Validate all source data and pair indices. Use immutable private storage or a read-only bytes owner. Generate the existing legal layouts and retain the reference.
2. Skip the extra survey if a direct layout already handles all but at most 1/32 of the columns in its bulk. This is a performance heuristic. A sufficient peak bound, a preliminary memory check and safe arithmetic are required before entering the survey.
3. Form the mean bank once. For each prepared row, subtract the low words modulo 2⁶⁴ and mask the low s bits. This counts the exact support after cancellation. No numerical approximation or density sampling is involved.
4. Use total support N for storage. Use V = sum over ordered pairs (i, j) of (|Sᵢ| + |Sⱼ|) for execution cost. Repeats count again. A self pair contributes twice. Changing which rows are requested can change the winner without changing N.
5. Price the sparse candidate at 270·rows·n + uses·(jobs·(102·n + 900) + 220·V) integer work units. The coefficients approximate preparation, dense products, dispatch and gathers. They are calibration choices for this implementation. The selector takes the stable minimum among the generated candidates. Correctness depends on the width and coverage checks, independently of these prices.
6. Pack only the selected layout. In sparse mode, store signed 64-bit quotients, a low plane at 1, 2, 4 or 8 bytes per coordinate, and sorted 64-bit column lists with row offsets. Only nonzero positions are visited in the correction loops. Constant-time indexed low reads avoid a separate intersection search. The low plane is dense in memory. For r rows and low width d bytes, the additional workspace charged after the common bank and output is (8+d)rn + 8(r+1+N) + 9r bytes, including temporary counts and mismatch flags. The temporary visit gather is checked against the budget separately.
7. Before any indexed write, check its reserved end offset. After packing, compare each final position with the surveyed count. A discrepancy raises an internal error. Every lane owns its rows or result slots. Fresh output buffers permit concurrent reuse.

Two existing encoders also have short paths. Unshifted direct rows cover columns in their original order, so they can use contiguous loads. The balanced two-digit layout always has three planes. It writes low, high and their sum in one pass. Matrix and Toom encoders keep the general loop.

## Verification and limits

[The Lean development](../../lean/Portable/Certification/SparseResidual.lean) imports the [radix model](../../lean/Portable/Certification/Radix.lean). [The axiom auditor](../../lean/VerifyAxioms.lean) includes all thirteen public statements.

| Claim | Lean declarations |
|---|---|
| Minimal shift and monotone support | `shift_guard`, `minimal_shift`, `support_mono` |
| Arithmetic shift, low bits, modular survey, negative inputs | `split_bits`, `survey`, `parts` |
| Pruning, disjointness, arbitrary overlap, operand reversal | `trim_exact`, `disjoint`, `reconstruct`, `shorter_side` |
| Signed accumulator capacity, packed output and ordered batches | `guards`, `exact`, `ordered` |

The model treats each sparse index list as the ordered filter of its full coordinate sequence. Its exactness theorem assumes the checked accumulator bounds and final output interval. It covers arbitrary lengths, signed integers and support patterns. The [correspondence tests](../../tests/test_portable_radix.py) compare the actual C layout to direct rational arithmetic, force prices after eligibility, perturb a survey count in each direction and exercise mutable backing storage, concurrent execution, guard boundaries and uneven tails. The model leaves C pointer layout, compiler behavior, native scheduling, allocation, Python bindings and library implementations to inspection and runtime testing.

Use the existing explicit native build and start a fresh interpreter. The native packing ABI changed. The source digest selects the matching binary. Keep preparation inside the worker’s admitted request lifetime. Arithmetic layout selection confers no authority to reuse a changed request.
