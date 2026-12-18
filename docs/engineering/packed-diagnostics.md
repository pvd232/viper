# Packed exact diagnostics

This internal CPU path consumes an ordered bank of integer dot numerators with one positive denominator. It returns ordered rows of linear expressions, decisions, stable order and exact grouped statistics. All data remain integers until a consumer asks for a display value. The example workload lives in the separate BAMI replay bundle.

## Algebra and layout

Let a dot have value x[j] / D. Write the rational coefficient matrix as integer A divided by a common positive k. Clear rational denominators once, using the least common multiple for a compact scale. For observation i and output f, gather indices J[i,t] and store

    N[i,f] = sum_t A[f,t] * x[J[i,t]]
    Q = k * D

The value is N[i,f] / Q. A row may repeat an input, order it arbitrarily or use a zero or negative coefficient. Validation still checks each supplied index. Overlapping groups, singleton and empty groups, repeated observations and ties are valid. Fields use one rational linear map across ordered rows. Nonlinear expressions and arbitrary changes to the admitted domain need their own semantics and validation.

Choose at least one signed 64-bit limb. The projection width covers B times the largest absolute row sum of A, where B bounds every input magnitude. Only the trusted radix planner's unshifted direct layout supplies a tighter bound. Other native inputs use the entire signed interval of their physical storage. An arbitrary-size integer coefficient exceeding the native signed 64-bit range or an unbounded input tuple selects the Python integer path, then repacks the results. The current native library requires little-endian 64-bit hosts and a C11 compiler with unsigned 128-bit intermediates.

To compare or rank, compare the high word as signed, then every lower word as unsigned in descending significance. Equal values retain original order. For a group with n members, s = sum N, and h = sum N², store eligible, negative and tied counts, s, and v = n h − s². A caller can read these exact ratios lazily.

| Quantity | Numerator | Denominator |
|---|---|---|
| Mean | s | n Q |
| Reversal fraction | Negative count | n |
| Population variance | v | (n Q)² |

If n is zero, each ratio is undefined. A zero numerator in an empty accumulator carries no statistical conclusion. Ties count toward n. For dense membership, subtract excluded counts, sums and second moments from the corresponding global totals before computing v. Never subtract variances. With fewer than 2⁶⁴ observations, adding one limb for s and using twice that extended width for v suffices, including the most negative input.

## Internal use

Build the C library explicitly in a private build directory. On Linux use the following command. On macOS replace `-shared` with `-dynamiclib`.

```sh
mkdir -p build/packed
cc -std=c11 -O3 -fPIC -shared -Wall -Wextra -Werror src/viper/_packed_words.c -o build/packed/words.so
```

```python
from viper import _packed_diagnostics as packed

lib = packed._load("build/packed/words.so")
grouping = packed.Grouping(inclusion_mask)
scale, project = packed.projection(lib, admitted_batch, indices, coefficients, divisor)
table = project()
signs, order, counts, sums, centered = packed.summarize(lib, grouping, table, field)
```

Here indices is an int64 matrix with one row per observation and the mask is a Boolean matrix with one row per requested group. The result arrays include a leading global summary. The application owns the row identities and binds their order to an authenticated source. Keep the trusted batch, grouping and metadata private inside the admitting worker. Expose immutable records.

For a live compact compiler, `project_shared(lib, program, scope, indices, coefficients, divisor)` calls `program.shared(scope)` and packs the resulting tuple. It returns the scale and a fresh table. The direct packed path avoids that intermediate tuple. The two routes have different preparation costs.

## Admission and trust

`resident(scope, admit)` retains one private plan per worker. The trusted admission callback checks the source, roles and permitted requests. It returns a callable which derives fresh values for every request. The handle checks scope object, immutable fields, process, thread and dynamic context before and after dispatch, disables itself on evaluation failure and expires on exit. A different worker establishes its own admission. A copied record, checksum or scope object grants no authority. Local file writes in the replay are scratch operations. Publication requires the surrounding worker and validator.

The proof module covers the linear map, signed storage given sufficient width, order and ties, complements, moments, exact reporting and conditional reuse. The reuse theorem assumes that admission established equivalence for permitted queries. It does not verify the issuer, filesystem, C implementation, machine code, Python runtime or worker isolation. Those boundaries require correspondence checks and application-level validation.

## Validation

In a checkout with the radix prerequisite, run the following commands with the VIPER development environment active.

```sh
(cd lean && lake build Portable.Certification.PackedDiagnostic && lake env leanchecker Portable.Certification.PackedDiagnostic && lake env lean VerifyAxioms.lean)
python -m pytest -q tests/test_packed_diagnostics.py tests/test_portable_radix.py
```

The diagnostic tests compile a private native image unless PACKED_LIB points to a prebuilt image. They compare signed widths of 1, 2, 3, 4, 6 and 9 limbs to arbitrary-precision integers, exercise unbounded coefficients, and test the lifetime guard.
