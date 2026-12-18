# Portable metrics checklist

[Contract](../contracts/portable-metrics.md) · [Testing guide](../docs/development/testing.md) · [Where files go](#where-files-go)

Use two calculations to check that VIPER can verify a formula supplied by
a caller. Both go through the [same Lean program](../lean/VerifyPortableOutput.lean).

| Example | Inputs | Expected answer |
| --- | --- | --- |
| [Restart separation](../docs/explanation/portable-metrics.md#reproduce-the-restart-example-by-hand) | Compare two ways to pair four programs. The first program averages rows 4, 9 and 12, whose values are 1, 1 and 0. The others have values 0, 1 and 0. | The first pairing wins by $1/3$. The detailed report also returns all four products. |
| [Squared distance](../docs/reference/lean-python.md#how-lean-checks-a-python-formula) | Subtract the point `(1, 2)` from `(4, 6)`. | The difference is `(3, 4)`, so the answer is $3^2+4^2=25$. |

The [Python tests](../tests/test_portable_verification.py) send each
formula and its inputs to Lean alongside a separate report to check.
Keep the existing checker until the replacement passes the proof checks,
tests with real messages and review.

## Lean language and proofs

- [x] **PM-01 · Expressions.** Build restart separation and squared distance from the same [operations](../lean/Portable/Expression.lean). Reject a number used as a vector and vectors whose column names appear in different orders.
- [x] **PM-02 · Exact calculation.** Check fractions, signs and cancellation. For the first two programs use $a=(1,0)$ and $b=(0,1)$. Use those programs in the same order for the second pair to get 1, reverse the order to get −1, and use $a$ twice to get 0. Reject missing arguments.
- [x] **PM-03 · Correctness.** Prove the evaluator agrees with the formula for every operation. Replay both examples and audit the proof assumptions. A reversed subtraction must fail a test that checks the sign.
- [x] **PM-04 · Faster plans.** Prove that one dot product gives the same restart score as four. When all four products are requested, reject a report that omits any of them.
- [x] **PM-05 · Means.** Extend the proof to the average of a collection. Check a single row, groups of different sizes, identical values at distinct rows and a mean whose vector length differs from one. Reject empty groups, repeated rows and reordered columns.
- [x] **PM-06 · Rounding.** Prove that every representable result has exactly one accepted encoding and that different valid plans agree. Test ties, both signs of zero, subnormals, overflow and undefined results. Reject two matching answers one step away from the correct number. Compare the bits on both target machines.

## Authoring and verification

The [Python classes](../src/viper/_portable_expression.py) describe
seven operations. Three produce vectors (input, mean and subtraction).
Four produce single numbers (dot product, addition, subtraction and
multiplication by a fraction). The [Python and Lean guide](../docs/reference/lean-python.md)
shows how to regenerate the classes. Update the
[worked diagrams](../docs/explanation/portable-metrics.md) when the
calculation changes.

- [x] **PM-07 · Python authoring.** Save a formula with its version, then have Lean read it. Compare the reconstructed operations with both Lean examples. Detect a changed argument or constant and reject unsupported operations. Verify both formulas with the same checker.
- [x] **PM-08 · Trace results to inputs.** Save and reload in a fresh process. Swap two arguments with equal values, change the formula, reuse a previous execution ID and substitute a different checker. Reject each change. Run the [cosine tests](../tests/test_portable_cosine.py) and check that existing records work with the version that wrote them.

[PM-08A](../docs/reference/lean-python.md#how-a-plan-identifies-the-original-rows)
saves the formulas, producer, inventory, key assignments and checker identity.
A fresh process can rebuild the request from a single original file.

[PM-08B](../docs/reference/lean-python.md#how-two-workers-produce-one-checked-record)
records two independent executions. The [tests](../tests/test_portable_plan.py)
recheck the answers in a fresh process and reject matching wrong answers,
swapped keys with equal values, lost input uses and substituted execution IDs.
Run `python -m pytest -q tests/test_portable_plan.py tests/test_portable_cosine.py`
and `python tools/verify_lean.py`.

[Revision c3121cd](https://github.com/pvd232/viper/commit/c3121cd1f9a17918a5b15499a65c3389ac4a118a) passed
165 focused tests on each host and 59 more diagnostic tests on Linux.
Lean 4.37.0 replayed the proofs on both hosts. The [comparison](../evidence/portable-metrics/PM-08/20261216T071124Z-c3121cd1/comparison.json)
records the commands and hashes. The same six-row example produced identical
bits for separation and squared distance on macOS arm64 and Linux x86-64.

The [GPU checklist](portable-gpu.md) starts with calls defined directly in
Lean. PM-07 supplies formulas from Python. PM-08 links each answer
to the file and execution that produced it.

## PM-01 through PM-05 verification

The [PM-05 implementation](https://github.com/pvd232/viper/commit/e6da2185768934c391eb474e40d40f30d64db3ca) passed all five modules on Linux x86-64 with Lean 4.37.0. The build completed 16 jobs. The axiom audit checked 49 declarations and exited successfully. These checks cover the exact rational results before binary64 encoding.

Run the following commands from the [Lean project](../lean/).

```bash
lake build Portable.Optimization
lake env lean Portable/Expression.lean
lake env lean Portable/Collection.lean
lake env lean Portable/Evaluation.lean
lake env lean Portable/Correctness.lean
lake env lean Portable/Optimization.lean
lake -q lean VerifyAxioms.lean
```

## PM-06 verification

[Implementation 3f564d5](https://github.com/pvd232/viper/commit/3f564d5a68546c9d11831074f008d953f3085092)
passed the [restart comparison](../evidence/portable-metrics/PM-06/20261216T042506Z-1ab491b4/comparison.json) on Linux x86-64 and macOS arm64
with Lean 4.37.0. Both clean builds accepted the same five named binary64
results. The separation was `0x3fd5555555555555` (one third, rounded once).
The input and result digests also match the [earlier inline probe](../evidence/portable-metrics/PM-06/20261216T042116Z-12340b59/comparison.json).

Run `python3 tools/verify_portable_output.py` from the repository root on each host.
The [runner](../tools/verify_portable_output.py) builds and runs the
[Lean executable](../lean/VerifyPortableOutput.lean). Compare the source, input
and result digests and the ordered results. Each checker digest identifies
the native executable on its host. The earlier probe recorded a Lean module digest.

On Linux, `lake -q lean VerifyAxioms.lean` from the [Lean project](../lean/)
passed for 64 declarations. From the repository root,
`python -m pytest -q tests/test_portable_cosine.py --disable-warnings --maxfail=1`
passed all five tests.

## PM-07 formula verification

The [decoder proofs](../lean/Portable/Decoder.lean) cover the operation tree
for each result, including exact fractions and the order of the arguments.
The [structural test](../tests/PortableExamples.lean) compares the five restart
formulas and squared distance with their Lean definitions. It catches an
exchange of two arguments that leaves the score unchanged.

On Lean 4.37.0, `python tools/verify_lean.py` replayed the proofs, checked
their axioms and verified the generated Python models. The 37 tests in
`python -m pytest -q tests/test_portable_expression.py tests/test_portable_verification.py`
passed on Linux and macOS. PM-08 will tie the request to its original run.

## PM-07 schema verification

[Implementation 9d44ccc](https://github.com/pvd232/viper/commit/9d44ccce5b12a22a911ecc0053902e11277f9032)
derives the private models for all seven constructors. On Linux x86-64 with
Lean 4.37.0, `make check-lean` replayed 33 modules, passed the axiom audit and
matched all three generated files byte for byte. In an isolated copy, an edit
to the generated Python file failed the comparison. Changing the Lean definition so that the right vector used a
different list of column names caused generation to fail.

On macOS arm64, `python -m pytest -q tests/test_documentation.py tests/test_workflow_documentation.py tests/test_portable_expression.py --tb=short --maxfail=2`
passed 48 tests, including 17 expression tests. All six Mermaid diagrams
rendered in light and dark themes.

Running `python tools/verify_portable_output.py` on both hosts preserved the
[ordered five-field report](../evidence/portable-metrics/PM-07/20261216T045132Z-8cd6925f/comparison.json) and its PM-06 input and result
digests. This verifies the Lean example after naming its operands. At the time of that run, the Python
interface and Lean decoder were still under development.

### Architecture and proof maintenance

[Revision 15ccb26](https://github.com/pvd232/viper/commit/15ccb26b6c7815895e4b8c0a97449af614a52f18)
separates [binary32 decoding](../lean/Portable/Binary32.lean) from cosine,
reuses the input checks and rounding rules, and explains the proof steps.
The [architecture guide](../docs/explanation/architecture.md) follows the
rows and scores from Python to Lean. At that revision, the
[component index](../docs/reference/component-index.md) covered 236 Python
files and 38 Lean files, each exactly once.

On Linux x86-64 and macOS arm64 with Lean 4.37.0, `make check-lean`
replayed 34 modules, audited 69 named theorems and checked three generated
files. On both hosts `python tools/verify_portable_output.py` reproduced
the same five ordered binary64 results as the schema check above.
The [comparison and test commands](../evidence/portable-metrics/PM-07/20261216T051214Z-b07cc715/comparison.json) record 182 passing
Linux integration and regression tests and 42 passing macOS documentation
and architecture tests. The three diagrams at that revision rendered in
both light and dark themes.

## Where files go

These conventions apply to portable metrics. Keep shared library guarantees here. Applications own their input selection, private data and acceptance results.

| Purpose | Location and naming |
|---|---|
| Specification and progress | [Contract](../contracts/portable-metrics.md) and [this checklist](portable-metrics.md). Both use the slug `portable-metrics`. |
| Executable definitions and proofs | [Lean sources](../lean/Portable/). Keep each proof with the definition or transformation it justifies. |
| Regression tests and fixed inputs | [Tests](../tests/), named `test_<behavior>.py`. Register each module’s cost tier and domain in [conftest](../tests/conftest.py). Use [test data](../tests/data/) for small inputs and [golden files](../tests/golden/) for reviewed expected answers. |
| Repeatable standalone checks | [Tools](../tools/), named `verify_<behavior>.py` or `benchmark_<behavior>.py`. Keep the assertions that prevent regressions in tests. |
| Retained verification results | `evidence/portable-metrics/<step>/<run-id>/` for a small summary or manifest when a checklist link alone is insufficient. Use the existing run or CI job ID, with a host or attempt suffix when needed. |
| Generated output | Keep raw logs, builds and caches in temporary or CI storage. Put durable bulk results in versioned artifact storage. Record the immutable reference and digest alongside the check result. |

## Commit and close a step

Use the ID in the commit subject, for example `[PM-04] Prove the bilinear rewrite`. For combined changes, use one `PairBlock: PM-04` style trailer per step. Preserve IDs when squashing. Use descriptive test names independent of step numbering.

Check a box after its listed checks pass. Append the tested commit, command and result or a link to those details. For a cross-host claim include the environment, input identity, checker digest and result digest per host. Write a fresh record for a rerun. Reopen a step if its evidence becomes invalid.

This checklist uses ordinary Git review and focused proofs and tests. Formal gate plans, generated receipts and per-step release tags are outside this workflow.
