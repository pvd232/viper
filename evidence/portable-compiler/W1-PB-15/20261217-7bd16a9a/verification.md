# Array source validation on CPU

[Implementation 7bd16a9a](https://github.com/pvd232/viper/commit/7bd16a9ab95f0874efa13b8a12fc524faa85499f) · [Scope](../../../../docs/engineering/numpy-capture.md#how-viper-checks-the-translation) · [Checklist](../../../../checklists/portable-compiler.md#w1-pb-15--fe-06-review-progress)

The two disjoint pytest runs passed 112 cases. The first ran 17 source
validation cases, eight parity cases and two managed stages. The second
ran the other 85 cases. The two deselections in the second command ran
in the first. Tests used the working checkout on Linux x86-64 with
Python 3.14.6, NumPy 2.5.5, PyTorch 2.15.0, JAX 0.12.1 and Lean 4.37.0.
The shared CPU machine also ran other workloads. The durations below
describe verification only.

The rebuilt checker matched the executable used in the tests. Its SHA-256
was `770fcc32c069f6db182d8adfe027ece6596c31659eecfa574bc1812b49776ead`.

The [new tests](../../../../tests/test_portable_source_validation.py)
compare the exact unit at the binary32 cancellation boundary in all three
libraries. They also corrupt a lowering in both planning and execution
on a zero input, where comparing values alone would miss the lost use.
The test requires rejection before either worker starts.

The proof scope begins with the resolved calls. General correspondence
between source semantics and reconstruction, application integration
and formal acceptance remain open. This record covers a focused CPU run.

## Commands

Run in the activated checkout with the pinned Lean toolchain on the path.

```bash
(cd lean && lake build verifyPortableOutput && lake env leanchecker -v Portable.Certification.Translation VerifyPortableOutput && lake -q lean VerifyAxioms.lean)
python tools/generate_lean_models.py
ruff check setup.py src/viper tests
ruff format --check setup.py src/viper tests
pyrefly check --python-interpreter-path "$(command -v python)"
python -m pytest -q --tb=short tests/test_portable_{source_validation,frontend_parity}.py tests/test_portable_metric_api.py::test_numpy_execution_run
python -m pytest -q --tb=short tests/test_portable_{metric_api,routing,numpy_frontend,torch_frontend,jax_frontend}.py -k 'not test_numpy_execution_run'
```

## Observed results

```text
Build completed successfully (115 jobs).
replaying VerifyPortableOutput
replaying Portable.Certification.Translation
Axiom audit passed.
Generated models match.
All checks passed!
282 files already formatted
 INFO 0 errors (15 suppressed, 190 warnings not shown, use `--min-severity=warn` to see them)
...........................                                              [100%]
27 passed in 198.59s (0:03:18)
........................................................................ [ 84%]
.............                                                            [100%]
85 passed, 2 deselected in 129.32s (0:02:09)
```
