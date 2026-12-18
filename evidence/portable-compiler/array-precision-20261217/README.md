# VIPER array compiler · December 17, 2026

The [integrated compiler](https://github.com/pvd232/viper/commit/1cb5feca1a5ef219b77e484a4185adb971d785a0)
descends from the [NumPy, JAX and PyTorch frontend branch](https://github.com/pvd232/viper/commit/a26de7f47023a2d98c405ea969ec388c47ed19fb).
The [comparison build](https://github.com/pvd232/viper/commit/7ff5580bc599b350e85cf2730bc71b231d9764ea)
already includes vectorized reductions, rational constant folding, wide digit
products and exact column results in the shared evaluator. The measured
increment adds adaptive short products, rational shifts and fused quotients.
See [column plans](../../../docs/engineering/column-plans.md) for the dispatch
rules, bounds and fallback behavior.

## Measurements

[Apple Silicon results](mac/results.md) and [Linux x86-64 results](linux/results.md)
list all 20 operations for both floating widths. Each host ran five fresh
processes, each with one seed and 40 cases. The independent
[integer evaluator](suite/audit.py) computed one exact fraction per output
and rounded once using quotient, remainder and ties to even. Each build
had to match every output bit. The reported comparisons use identical inputs on both hosts.
The 200 arrays per host contain 7,884,800 positions.

Each scalar batch has 65,536 rows. Reductions use 256 rows of width 1,024,
except for the product of eight, which has 256 rows of width eight. Inputs
are finite synthetic arrays. Most entries follow a normal distribution.
The short product uses uniform values between 0.875 and 1.125. These are
compiler microbenchmarks. Authentication, frontend capture, full worker
replay, publication and the BAMI scientific workload are outside the timing.

**First** includes VIPER binding construction, snapshots, planning and one
execution, including any required first-use checks. **Warm** measures a
prepared call producing a fresh result. Ratios compare warm times only.
A ratio above one favors VIPER. Within each seed divide the median baseline
time by the median integrated time over 17 shuffled rounds, then take the
median of the five ratios. Summary rows weight the 20 operations equally.

Ordinary NumPy already uses array operations. Tuned NumPy chooses a control
in seven separate calibration rounds, including the ordinary expression.
For the product this includes a contiguous transposed array prepared before
timing. NumPy uses the requested floating width and may round intermediate
results. Each seed file records which control won, the per-round timings in
nanoseconds, source and binary digests, result hashes and counts of NumPy
bit differences. A bit difference alone gives no measure of practical error.

## Cross-host fixture check

The initial comparison differed on the binary64 sum and mean for seed 8103.
Both hosts had matched their own integer oracle. A byte comparison of the
regenerated fixtures identified two normal draws with a one-unit change in
the last place. Replacing just these two words reconstructed the other host's
input hashes. No numerical result or compiler branch was changed.

| Seed | First reduction matrix, flat index | Linux input bits | Mac input bits used for replay |
|---|---:|---|---|
| 8101 | 215532 | 0xc00f1c4be480080d | 0xc00f1c4be480080e |
| 8103 | 13157 | 0x400f0630a32d0fcc | 0x400f0630a32d0fcd |

The [fixture generator](suite/cases.py) fixes these two values before
execution. It checks [all 60 input digests](suite/inputs.json) before each
corresponding measurement. We verified every input digest on both machines,
repeated the two affected seeds and used the matching Linux runs in the
table. The original Mac fixtures already contained the selected values.
The [initial comparison](fixture-check.json) records the original input and
output discrepancies separately from the timings.

## Replay

Use a checkout with both revisions, the VIPER Python environment, NumPy
2.5.5, system Clang and Lean 4.37.0. Put system Clang before Lean's bundled
Clang on PATH for the native build. From this directory run the following.

```bash
python check.py
python summarize.py mac
python summarize.py linux
bash replay.sh
```

The replay exports both revisions to a temporary directory and prints its
path. It builds the two native libraries separately. Both revisions use
the same unchanged Lean screen executable. Each run requires active native
libraries, verifies the selected routes and checks the integer oracle.
The last step compares the replay's output hashes with both retained runs.
Timings can vary across runs and hosts.

## Validation

The Mac passed 336 compiler and native tests, 41 frontend tests and 88
worker, routing and replay tests. Linux passed the 246-test subset covering
adaptive arithmetic, exact columns, vector planes and radix execution with
the native kernel loaded. Both hosts replayed all three Lean modules.
The Mac passed the project axiom audit. These results cover the arithmetic
models and the tested implementations. The proofs assume local numerical
bounds and leave compiler lowering and hardware behavior in the trusted base.

From the repository root, with the project environment and optional JAX
and PyTorch dependencies active, the following commands reproduce the scoped
checks. Start fresh Python processes after building the native library.

```bash
export PYTHONPATH="$PWD/src"
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1
python -m viper._portable_radix
python -c 'from viper import _portable_radix as r; assert r._LIB.adaptive_ready()'
(
  cd lean
  modules=(Portable.Certification.{VectorPlanes,ExactColumns,AdaptivePrecision})
  lake build verifyScreen verifyColumns32 verifyPortableOutput \
    $(awk '/^import / && $2 != "Lean" {print $2}' VerifyAxioms.lean)
  lake env leanchecker -v "${modules[@]}"
  lake -q lean VerifyAxioms.lean
)
python -m pytest -q tests/test_portable_{adaptive_precision,exact_columns,vector_planes,radix}.py
python -m pytest -q tests/test_portable_columns.py
python -m pytest -q tests/test_portable_{torch_frontend,jax_frontend,frontend_parity,numpy_frontend}.py
python -m pytest -q tests/test_portable_{routing,rational_replay,metric_api,graph_trace}.py
```
