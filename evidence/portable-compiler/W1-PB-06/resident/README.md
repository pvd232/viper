# W1-PB-06 · Reusable numerical preparation

This CPU preview runs changing v1 fields over authenticated inputs and means within a single worker. The [walkthrough](resident-walkthrough.md) includes the complete code. Apply only [pb06-resident.patch](pb06-resident.patch). The earlier candidates in this directory document the verification history and share the same base.

## Measured result

The [measurements](timings.json) report medians in milliseconds on a synthetic 19 × 2,000 binary32 source. The baseline is the previous bank implementation with preissued proof and pin. The candidate admits the first 18 fields and all 19 roles before serving new field sets. All timings exclude interpreter startup, source issuance, network transfer and publication. The session measurements include proof verification, preparation, expression checks, compilation, arithmetic and ordered delivery unless labeled warm. Every warm evaluation computes a new result.

| Eight changing sets of 18 outputs | Mac | Linux VM |
|---|---:|---:|
| Previous bank, eight independent calls | 288.970 | 450.177 |
| Resident session, including opening | 26.873 | 28.985 |
| Resident session, already open and using the same input objects | 1.382 | 2.708 |
| Reconstructing every input object and formula inside the timed loop | 33.130 | 36.165 |
| NumPy binary64, eight matrix products and gathers | 0.580 | 0.493 |

| All 144 outputs requested together | Mac | Linux VM |
|---|---:|---:|
| Previous bank, one call | 98.428 | 151.499 |
| Resident session, including opening | 26.096 | 26.590 |
| Resident session, already open | 0.903 | 2.088 |
| Prepared exact numerical kernel only | 0.187 | 0.307 |
| NumPy binary64 numerical kernel and gather | 0.074 | 0.061 |

The grouped session opens with the first request’s declarations, then evaluates the union. These are synthetic single-thread CPU measurements. The benchmark uses five baseline samples, seven session samples and eleven warm samples. Old and new runs are sequential. The saved earlier measurements illustrate system load variation. The 128 additional 18-output sets consist of new formulas built from shared checked input objects. Median and nearest-rank p95 measure individual latency. The script checks all 2,304 values and their output names in order. NumPy is a numerical control with precomputed indices. Its binary64 comparison to correctly rounded exact outputs is separate from its comparison to the unrounded rational answer.

## Boundaries

A session fixes one authorized scope, worker, thread, call positions, ordinals, batches and typed role vocabulary. Each call gets a nonempty tuple of freshly checked fields. A request may reorder and repeat roles, select a subset and change the formula. A new authority, source, assignment or role declaration requires a new session. The session holds an immutable numerical snapshot. It does not poll an external revocation service. The dispatch guards assume an ordinary trusted runtime. They do not defend against arbitrary code execution within that runtime.

For singleton rows, an admitted finite binary32 value with exponent e and significand m is the signed integer m times two raised to max(e, 1) minus 150. The vectorized path first removes a common exponent and then cancels a power of two shared with the denominator. The 24-bit significand and maximum 38-bit positive shift stay strictly below 2^62. Multi-member means and wider spans use the prior integer decoder. Dot products restore the common rational unit twice. Direct products reuse checked operands. Vector differences use exact integers and composite fields retain recursive validation. Freshly constructed axes still require inspection. No claim of constant preparation cost for arbitrary untrusted input is implied.

The Lean results establish arithmetic after authorized role resolution, a bound on shifted significands, equality for arbitrary typed vector differences and scalar trees including missing roles, preservation of field order and compact row reindexing. Correct Python parsing, source resolution, selected common factors, runtime isolation, numerical library behavior and correspondence with the deployed worker remain implementation obligations.

## Verification

[preview.json](preview.json) records commands, source identities, per-test names, declared verifier coverage and work still open. Use a disposable base snapshot with the existing project environment, Lean 4.37, verifyPortableOutput and the native energy library. Copy the [benchmark](measure.py.txt) to measure.py in the candidate checkout. Set old to the directory verified against [base.sha256](base.sha256). Build the native helper in each appropriate snapshot before regression testing. From the repository evidence directory, run agent-github python verify.py.txt and then shasum -a 256 --check --quiet SHA256SUMS.

The initial Mac regression attempt lacked its scratch native library. After building it, all 86 regression cases passed on both hosts. The shared modules and tests match the final hashes. A final change to the new private module tightened axis checks and corrected its generator annotation. All 20 resident tests, type checks, lint and benchmarks ran on the final candidate. The Lean sources in the final candidate passed compilation, kernel replay and the axiom audit on each host. No release or production replay suite was run.

Mac call profiles are retained for the [baseline](mac/profile-old.log), [updated standalone preparation](mac/profile-new.log) and [session](mac/profile-resident.log). Profiling times include instrumentation overhead. The call counts provide the useful comparison.
