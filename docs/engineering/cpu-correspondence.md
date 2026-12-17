# What CPU verification establishes

VIPER recomputes the mathematical answer from the original expression and
the input selected by the owner. The optimizer may change the physical
graph. A verified result must keep every requested name and position, each
required exact value and the final rounded bits.

## Verification entry points

| Entry | Evidence checked | Boundary |
| --- | --- | --- |
| [Typed v1 plans](../../src/viper/_portable_execution.py) | The parent resolves the pinned input, checks both worker identities, reconstructs alternatives, prices, visits and roots, and invokes Lean on the original request and both replies. | A fresh audit repeats the checks. An authenticated load reads a previously pinned publication. |
| [Rational v2](../../src/viper/_portable_rational_replay.py) | Both workers reconstruct bindings and execute the graph. Lean checks the original tree against both exact fractions, mathematical signs and binary64 words. The parent also reconstructs occurrences and cache misses. | An undefined expression, malformed binding, unauthorized GPU route or disagreement stops publication. |
| [Array frontends](../../src/viper/_metric_numpy.py) | A restricted NumPy, PyTorch or JAX call has a captured program, observed operations, ordered roots and selected source words. Lean compares source evaluation with lowering. Two workers use shared and reference execution. | Python capture, framework events and file authentication remain host responsibilities. An unsupported operation has a separate native outcome. |
| [Prepared columns](../../src/viper/_portable_columns.py) | The opt-in `checked_run` entry snapshots operands, closes the original expression over each row and verifies every returned binary32 or binary64 word in batches of up to 64. | This checks a single kernel. The caller supplies trusted inputs and checker identity. The lower-level `prepare(...).run()` path retains its original performance and guarantees. |

## The release predicate

[OutputCheck](../../lean/Portable/Certification/OutputCheck.lean) relates
each input position to exactly one output. The checker evaluates the named
operations. The proof transfers the result to the expanded rational semantics.
The requested width comes from the input. An exact request also checks the
reduced numerator, positive denominator and exact negativity. An answer
rounded to negative zero can therefore retain the sign of a nonzero value.
For binary32 the proof compares distances to every competing magnitude,
including the virtual overflow successor. For binary64 it uses the existing
[encoder equivalence](../../lean/Portable/Encoder.lean).

[Arithmetic](../../lean/Portable/Certification/Arithmetic.lean) checks
the v1 job, the two reports, every named rational, its sign and rounding,
and the first minimum of a reconstructed cost vector. The theorem
`original_correct` identifies the released result with the canonical
evaluation of the decoded job. The [parent](../../src/viper/_portable_trace.py)
expands each proposed bilinear product and compares every coefficient and
ordered operand visit with the original node. It rebuilds the candidate
programs and their prices without invoking the selector. Candidate discovery
and graph construction still share host code with the worker.

## Independent bounds and replay

The [independent pass](../../src/viper/_portable_independent.py) treats
binary32 coordinates as signed integers in units of two to the power
negative 149. For shift k, it rounds down to a multiple of two to the
power k and uses the last integer in that block as the upper bound. Shift
zero yields a singleton. Negative shifts fail. The default shift is 64.
Means require positive group sizes. Multiplication checks all four endpoint
products, including mixed signs. Each original graph node receives one
interval per audit. When the endpoints disagree on sign or rounded word,
the pass recomputes the affected dependencies exactly with a local cache.

The saved record carries the shift, distinct bounded and refined node counts,
and ordered field intervals and retry flags. A fresh audit reconstructs them.
The separate Lean gate always checks the full exact result, including fields
whose endpoints agreed. This adds verification work to the prepared-kernel
costs reported in earlier benchmarks. Existing publications without this
evidence require their original checker and reader for historical replay.

## Trust boundary and controls

The proofs start at decoded expressions, selected inputs and submitted
evidence. The host still supplies file identity checks, capture, authorization,
physical traces and persistent storage. These checks do not establish a
machine-code refinement theorem or universal device certification. The
[adversarial suite](../../tests/test_portable_independent_verification.py)
exercises resealed forgeries, repeated operands, stale sources, negative
underflow, denominator failures, incorrect minima and altered native words.
