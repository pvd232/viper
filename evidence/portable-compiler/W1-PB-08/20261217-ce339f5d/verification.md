# L4 execution and selective exact retry

[Code ce339f5d](https://github.com/pvd232/viper/commit/ce339f5d440e8e09a762350b08fa81b6ca47f28d) · [Attempt records](attempts.json) · [Build identities](build.txt) · [Checklist](../../../../checklists/portable-compiler.md#frontend-and-routing-review-progress)

The [binary32 column compiler](../../../../src/viper/_portable_columns.py)
ran two typed operations using the [CUDA kernel](../../../../src/viper/_portable_moments.cu)
on one Spot NVIDIA L4 in asia-east1-a. The Mac verified each proposal in
Lean before choosing rows for exact host evaluation. It then checked all
final words with VSC2. The caller supplied a launcher over SSH that verified
the chosen executable against the recorded SHA-256 before each invocation.
Only synthetic inputs went to the device.

## Observations

| Case | Result |
|---|---|
| Squared distance, six rows | Five rows finished from the screen. Only zero-based row 1 required exact CPU evaluation. |
| Population variance, six rows | All six rows finished from the screen. |
| Capability miss | The harness supplied an unavailable launcher before dispatch. One exact CPU attempt handled all six rows. |
| False bound | The harness replaced the second interval with [0, 0.5] and matching endpoint casts. Lean rejected it before a retry. |
| Launch failure | The control binary requested 1,025 threads in a block. CUDA returned an invalid configuration error and no reply. |
| CPU retry disabled | The real two-cell proposal stopped without a second attempt. |
| Squared distance, 129 × 33 | Only row 128, the first row in the second block, required exact CPU evaluation. |
| Population variance, 129 × 33 | All rows finished from the screen. |

All 270 successful GPU-assisted results matched the exact CPU reference
bit for bit, including the two refined rows. The six additional host-only
results also matched. The three rejection cases each recorded only one
attempt. The [driver](../../../../tools/verify_device_bounds.py) checks a
common owner within each invocation and distinct execution IDs across
attempts. The small fixtures retain actual request and response bytes.
The larger fixtures use a seeded generator and retain hashes.

For the decisive distance, use the vector `[1, 2^-12, 2^-30, 0]` and the
zero vector. The squared distance is `1 + 2^-24 + 2^-60`. Its lower bound
`0x1.0000010000000p+0` lands on a binary32 midpoint. Its upper bound
`0x1.0000010000001p+0` lies in the next cell. The lower endpoint casts
to `0x3f800000` and the upper to `0x3f800001`. Exact evaluation preserved
the small final term and returned `0x3f800001`. The neighboring fixture
without that term returned the even tie `0x3f800000`.

## Scope

This is evidence for ROUTE-02 in the opt-in moment path. The
[proposal proof](../../../../lean/Portable/Certification/DeviceBounds.lean)
establishes enclosure and nearest-even endpoint casts for each accepted
row. The [release proof](../../../../lean/Portable/Certification/Screen.lean)
covers the final result. The checker treats CUDA proposals as untrusted.
The host supplies authenticated operands, the capability decision,
checker identity and the transport. The column API accepts typed trees
and has no callback to an original metric. The separate
[managed routing tests](../../../../tests/test_portable_routing.py)
count native entries at that higher boundary.

This run leaves general CUDA coverage, a device integer retry implementation,
managed frontend dispatch, full worker and reload evidence, performance
measurements and formal acceptance open.

## Replay

The worker used the CUDA 12.9 image `common-cu129-ubuntu-2404-nvidia-580-v20261208`.
The host compiler required the Ubuntu `g++` package. Run the following
in Bash with the checkout on a capable Linux GPU host, or copy the source
to the worker and run the two binaries through binary-safe launchers.

```bash
cp src/viper/_portable_moments.cu moments.cu
nvcc -O2 -std=c++17 -arch=sm_89 --fmad=false -o moments moments.cu
sed 's/128, 128>>>/128, 1025>>>/' moments.cu > invalid.cu
nvcc -O2 -std=c++17 -arch=sm_89 --fmad=false -o invalid invalid.cu
sha256sum moments.cu moments invalid.cu invalid
```

The Mac used CPython 3.14.10, NumPy 2.5.5 and Lean 4.37.0. The environment
sync omitted the platform-incompatible aria2 package. The following commands
use local executable paths for replay. For a remote run, supply the paths
to the two checked launchers instead.

```bash
uv sync --locked --no-install-package aria2 --extra test --extra release --extra mcp --python 3.14
source .venv/bin/activate
export PYTHONPATH="$PWD/src"
(
  cd lean
  lake build verifyScreen
  lake env leanchecker -v Portable.Certification.DeviceBounds VerifyScreen
  lake build Portable.Certification.Admission Portable.Certification.Fallback verifyPortableOutput verifyColumns32
  lake -q lean VerifyAxioms.lean
)
python -m viper._portable_radix
python tools/verify_device_bounds.py ./moments ./invalid
python -m pytest -q --tb=short tests/test_portable_{device_bounds,adaptive_precision,columns,exact_columns,vector_planes}.py
ruff check setup.py src/viper tests tools/verify_device_bounds.py
ruff format --check setup.py src/viper tests tools/verify_device_bounds.py
python tools/generate_lean_models.py
pyrefly check --python-interpreter-path "$(command -v python)"
```

The device driver passed eight cases. The focused pytest run passed 306
tests. The builds, two-module kernel replay, axiom audit, model check and
Ruff checks passed. Pyrefly reported zero errors, 15 suppressed and 190
warnings outside the displayed severity. This run used synthetic inputs only.
