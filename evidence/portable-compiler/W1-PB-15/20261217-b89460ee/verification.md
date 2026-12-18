# Frontend correspondence and rejection on CPU

[Code b89460ee](https://github.com/pvd232/viper/commit/b89460ee3cdfe7b545d4cfbe10b0438ca629fdee) · [Array compiler 5eb7db1a](https://github.com/pvd232/viper/commit/5eb7db1ae1e1237d89ab8f6f9102d25911c5d97e) · [Checklist](../../../../checklists/portable-compiler.md#frontend-and-routing-review-progress)

These checks cover the admitted NumPy, PyTorch FX and JAX subset on Linux
x86-64 with CPython 3.14.6, NumPy 2.5.5, PyTorch 2.15.0, JAX 0.12.1 and
Lean 4.37.0. The CPU host had no CUDA device. This is a working checkout
verification record. Formal acceptance and release remain open.

## What the checker establishes

| Contract and verifier | Lean theorem | Production check |
|---|---|---|
| FE-01 · VR-CAPTURE | [admission_before_capture](../../../../lean/Portable/Certification/Admission.lean) | [Guard order, source identity, effects and frozen plans](../../../../tests/test_portable_capture.py) |
| FE-02 · VR-TORCH | [fx_translation_correct](../../../../lean/Portable/Certification/Frontends.lean) | [Ordered FX operations, operands, options and outputs](../../../../tests/test_portable_torch_frontend.py) |
| FE-03 · VR-NUMPY | [numpy_translation_correct](../../../../lean/Portable/Certification/Frontends.lean) | [Symbolic NumPy dispatch](../../../../tests/test_portable_numpy_frontend.py) |
| FE-04 · VR-JAX | [jax_translation_correct](../../../../lean/Portable/Certification/Frontends.lean) | [JAX primitives, literals, specialization and leaves](../../../../tests/test_portable_jax_frontend.py) |
| FE-05 · VR-PARITY | [frontend_agreement](../../../../lean/Portable/Certification/Frontends.lean) | [Common expressions with distinct traces](../../../../tests/test_portable_frontend_parity.py) |
| FE-06 · VR-SOURCE | [source_equivalence and release_iff](../../../../lean/Portable/Certification/Source.lean) | [Exact cancellation and altered trees](../../../../tests/test_portable_source_validation.py), [altered framework events](../../../../tests/test_portable_correspondence.py) |
| ROUTE-02 · VR-STOP | [no_downgrade, fail_closed and zero_native_events](../../../../lean/Portable/Certification/Fallback.lean) | [Native entry counts, faults and retry decisions](../../../../tests/test_portable_routing.py), [malformed refinement responses](../../../../tests/test_portable_adaptive_precision.py) |

The source interpreter and production V2 decoder evaluate the current
binding separately. A successful check requires the same ordered labels and
exact rational values before encoding. Both interpreters can fail on an
undefined expression. That agreement releases no answer. The translation
check also rejects lost uses on inputs where the wrong expression happens
to produce the same answer. Across different frameworks, the equivalence
premise is equality of normalized instructions.

The [runtime](../../../../src/viper/_metric_numpy.py) checks all roots before
launching either arithmetic worker. The results must agree with the Lean
reply. Python supplies the resolved callable, framework events and runtime
guards, authenticates input bytes and checker identity, and handles process
transport. The proofs assume these observations are faithful.

The routing test evaluates 152 Lean transition examples over eight authority
settings. The CPU tests also exercise genuine unsupported calls and count
zero entries into the original function on stale bindings, undefined
division, trace faults, invalid checker replies and failed workers.
A CPU-only run cannot establish the capable-GPU production case. To close
VR-STOP, exercise a valid inconclusive device bound, an invalid bound and a
launch failure on a live backend. Reconcile attempts and execution IDs and
check that only the valid inconclusive bound permits exact refinement.

## Replay

Use Bash in the activated checkout with the pinned Lean toolchain on PATH.
The kernel build uses the system Clang toolchain. The four focused test
runs passed 115, 18, 292 and 5 cases respectively during development.

```bash
export PYTHONPATH="$PWD/src"
PATH="$PWD/.venv/bin:/usr/bin:$PATH" python -m viper._portable_radix
(
  cd lean
  lake build Portable.Certification.Admission Portable.Certification.Fallback verifyPortableOutput verifyScreen verifyColumns32
  lake env leanchecker -v Portable.Certification.Admission Portable.Certification.Frontends Portable.Certification.Source Portable.Certification.Translation Portable.Certification.Routing Portable.Certification.Fallback Portable.Certification.AdaptivePrecision Portable.Certification.ExactColumns Portable.Certification.VectorPlanes VerifyPortableOutput
  lake -q lean VerifyAxioms.lean
)
python -m pytest -q --tb=short tests/test_portable_{metric_api,numpy_frontend,torch_frontend,jax_frontend,frontend_parity,source_validation,correspondence}.py
python -m pytest -q --tb=short tests/test_portable_routing.py
python -m pytest -q --tb=short tests/test_portable_{adaptive_precision,exact_columns,vector_planes,columns}.py
python -m pytest -q --tb=short tests/test_portable_capture.py
ruff check setup.py src/viper tests
ruff format --check setup.py src/viper tests
pyrefly check --python-interpreter-path "$(command -v python)"
python tools/generate_lean_models.py
(cd evidence/portable-compiler/array-precision-20261217 && python check.py)
```

The Lean build completed 154 jobs. Kernel replay succeeded for all ten
listed modules. The axiom audit passed. Ruff passed and found all 287 files
formatted. Pyrefly reported zero errors, 15 suppressed and 190 warnings
outside the displayed severity. The model generator check passed. The
[existing benchmark check](../../array-precision-20261217/check.py)
matched all 200 saved Linux and Mac output hashes. Timings belong to the
earlier compiler revision. This run makes no new performance claim.

### Combined replay at b89460ee

```bash
python -m pytest -q --tb=short tests/test_portable_{metric_api,numpy_frontend,torch_frontend,jax_frontend,frontend_parity,source_validation,correspondence,routing,adaptive_precision,exact_columns,vector_planes,columns,capture}.py
```

The combined run reported `430 passed in 106.31s (0:01:46)`.

### Local executable SHA-256 digests

```text
cf6b43f735cc093cffb181ef7c3fbd89d9865845534df6211753175953606d67  verifyPortableOutput
c31b0aab7c383dee8d4f1775f0cec12328a71c61060286a5977073dcba9990bf  verifyColumns32
8066fb32e1cb5cac3a53fb590e979fe8191f8538ba3ed6cf701986579020575c  verifyScreen
```
