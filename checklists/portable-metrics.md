# Portable metrics checklist

[Contract](../contracts/portable-metrics.md) · [Testing guide](../docs/development/testing.md) · [File placement](#where-files-go)

Work in order. Retain the existing checker until the replacement has proofs, runtime correspondence tests and review. Each box covers a proposed capability.

## Lean language and proofs

- [x] **PM-01 · Typed expressions.** Start in the [Portable module directory](../lean/Portable/) with a new `Expression.lean`. Represent the expanded four-vector expression and squared distance using shared constructors. Reject a scalar as a dot operand and two equal-length vectors with different axes.
- [x] **PM-02 · Exact semantics.** Evaluate rational constants, signs and cancellation. For distinct basis vectors $a,b$, setting $(c,d)$ to $(a,b)$, $(b,a)$ and $(a,a)$ must yield 1, −1 and 0 respectively. Reject missing roles.
- [x] **PM-03 · Compositional correctness.** Prove evaluator agreement for all constructors. Replay both examples and inspect the proof axioms. Reversing subtraction must fail a signed example.
- [x] **PM-04 · Optimization.** Prove the four-dot rewrite for all aligned inputs. Compare scalar-only and multi-output requests. Reject the loss of a requested component.
- [x] **PM-05 · Collection means.** Extend the proof. Check singleton and unequal collection sizes, equal values with distinct identities and a mean with nonunit norm. Reject empty collections, duplicate source positions and reordered axes.
- [x] **PM-06 · Portable encoding.** Prove the acceptance rule, existence, uniqueness and parity. Exercise halfway ties, zero signs, subnormals, overflow and undefined reasons. Reject matching proposals one representable step away from the correct word. Compare accepted words on both target hosts.

## Authoring and verification

The [generated expression classes](../src/viper/_portable_expression.py)
cover the seven current constructors. Follow the [interoperability reference](../docs/reference/lean-python.md)
for schema changes and keep the [worked diagrams](../docs/explanation/portable-metrics.md)
current when a boundary changes. Python model round trips alone do not close PM-07.

- [ ] **PM-07 · Python authoring.** Compare extracted trees with the two Lean examples. Round-trip the versioned expression. Detect a changed role or constant. Reject unsupported operations. Use a single verifier for both examples.
- [ ] **PM-08 · Provenance.** Publish and reload in a fresh process. Reject swapped roles even at equal values, a changed expression, stale owner and substituted checker. Run the [cosine regression tests](../tests/test_portable_cosine.py) and verify compatibility with records from their writing version.

The [GPU execution checklist](portable-gpu.md) uses these same numerical
semantics. Batching can start with Lean requests. PM-07 supplies decoded
requests for the planner and PM-08 supplies authorization for publication.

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

## PM-07 schema verification

[Implementation 9d44ccc](https://github.com/pvd232/viper/commit/9d44ccce5b12a22a911ecc0053902e11277f9032)
derives the private models for all seven constructors. On Linux x86-64 with
Lean 4.37.0, `make check-lean` replayed 33 modules, passed the axiom audit and
matched all three generated files byte for byte. In an isolated copy, an edit
to the generated Python file failed the comparison. Reversing only the right
operand's axis in the Lean dot constructor failed reflection.

On macOS arm64, `python -m pytest -q tests/test_documentation.py tests/test_workflow_documentation.py tests/test_portable_expression.py --tb=short --maxfail=2`
passed 48 tests, including 17 expression tests. All six Mermaid diagrams
rendered in light and dark themes.

Running `python tools/verify_portable_output.py` on both hosts preserved the
[ordered five-field report](../evidence/portable-metrics/PM-07/20261216T045132Z-8cd6925f/comparison.json) and its PM-06 input and result
digests. This verifies the Lean example after naming its operands. The Python
authoring interface and the Lean request decoder remain open.

### Architecture and proof maintenance

[Revision 15ccb26](https://github.com/pvd232/viper/commit/15ccb26b6c7815895e4b8c0a97449af614a52f18)
separates [binary32 decoding](../lean/Portable/Binary32.lean) from cosine,
shares admission and rounding rules, and explains the proof steps.
The [architecture paper](../docs/explanation/architecture.md) traces the
claims across Python and Lean. The [component index](../docs/reference/component-index.md)
covers 236 Python files and 38 Lean files, each exactly once.

On Linux x86-64 and macOS arm64 with Lean 4.37.0, `make check-lean`
replayed 34 modules, audited 69 named theorems and checked three generated
files. On both hosts `python tools/verify_portable_output.py` reproduced
the same five ordered binary64 results as the schema check above.
The [comparison and test commands](../evidence/portable-metrics/PM-07/20261216T051214Z-b07cc715/comparison.json) record 182 passing
Linux integration and regression tests and 42 passing macOS documentation
and architecture tests. The three diagrams in the paper rendered in both
light and dark themes.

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
