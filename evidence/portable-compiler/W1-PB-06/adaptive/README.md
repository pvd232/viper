# W1-PB-06 · Adaptive exact Gram evaluation

The CPU VM installer checks the branch, parent, the 348-file input manifest and the evidence checksums before applying the tested patch. It verifies all four output digests afterward.

```bash
bash ~/evidence/viper/checks/W1-PB-06-adaptive-02/install.sh --apply
```

## How to read the decision

For a dense panel, the integer implementation always participates. A single safe binary64 plane or a pair of centered planes ends the search for machine layouts. When neither works, the search tries separating columns by their common power of two, the first safe partition into 2, 4 or 8 consecutive tiles, and a stack of bounded signed digits. Requests with sparse demand or peaks of at least 2⁶² retain the original arbitrary-precision implementation. The search is bounded. Its first minimum is relative to this checked inventory and the declared prices.

Each block records width, exponent removed, digit shift, plane count, squared norm bound and whether the complete-pair sum needs Python integer arithmetic. Every bounded plane uses a squared norm at most 2⁵³. Multiplication of two rescaled inputs requires twice the removed exponent on each dot. Recombine dot numerators before squaring for variance. A multi-block result has no single shift. Inspect the decision on the prepared numerator kernel for the full layout.

Prices charge for dense plane products, ordered gathers, extra planes and launches, coordinate regrouping and widening of a complete-pair sum. They model relative work for the panel and its reduction. The same guarded sum operands used to price widening are retained for evaluation. Repricing tests cover every available route and the zero-price tie. The model has no hardware-specific timing guarantee.

## What was checked

Both snapshots used the same source manifest. Each ran 35 arithmetic tests on the final version. The 29 planning and sharing tests passed on both machines during the first preview. The final change refined the Python price calculation, sum preparation, extraction and tests. The Lean source hashes stayed identical after kernel replay and an axiom audit. The four new theorems cover the centered step, product of digit sequences, norm guard and regrouped dots. The numerical backend and Python correspondence are empirically checked. Formal acceptance, independent workers and GPU integration remain open.

## Benchmark

Generate a fresh prefix of seed 241717 for each size. Cast to binary32 before exact scaling or promotion to binary64. Test all unordered pairs. Direct Python integer dots cover every entry at 19 and 128, and a fixed sample of 64 elsewhere. All sizes check the total against the prior implementation, the streamed sum and the other host. The two alternative machine routes also check every numerator at 128. See timings.json for medians and the host files for all samples.

Timed means use prepared inputs and recalculate the products on every call. The three NumPy controls use a Python pair loop, a dense matrix product with upper-triangle gather, and the squared-norm identity with a retained sum vector. NumPy returns binary64. VIPER returns a reduced Fraction. Panel timings measure an ordered tuple of exact integer numerators versus floating-point entries. Each benchmark has two warmups and 15 shuffled single-call rounds per method. Compilation observations start with scaled rows and pairs. Authentication, decoding and worker setup are outside the timings.

## Reproduce the timing runs

Start from an isolated checkout of 27e6126b46fce29afebf078c1a3f7b5fde61b463 with the project environment active. Set E to the absolute evidence directory.

```bash
set -eu
cp src/viper/_portable_gram.py previous.py
agent-github git apply --check "$E/pb06-adaptive.patch"
agent-github git apply "$E/pb06-adaptive.patch"
export PYTHONPATH="$PWD/src:$PWD" OPENBLAS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1
export MKL_NUM_THREADS=1 OMP_NUM_THREADS=1 BLIS_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
cp "$E/bench.py.txt" bench.py
python bench.py replay.json
python "$E/fuzz.py.txt"
```
