# CPU decision benchmark for W1-PB-06

The next useful experiment is a prepared, batched execution path with a checked precision condition and exact fallback. Preserve the original worker trace until it can describe that work. The benchmark leaves worker integration and acceptance open.

## Timing boundaries

Both diagnostics used 32 fresh process sessions per host, two warmups per route and five measured rounds in randomized order. Each process ran alone. BLAS thread limits were set to one before import. Summary values are medians of the 32 session medians. The p95 is order statistic 31 of 32. Ratios below divide the reported medians. Raw times are in nanoseconds, summary times in microseconds.

| Single gap, width 2,000 | Mac | CPU VM |
|---|---:|---:|
| VIPER reference, ms | 23.445 | 37.701 |
| VIPER automatic, ms | 21.520 | 34.789 |
| Prepared Python rational arithmetic only, ms | 3.360 | 5.360 |
| NumPy four dots starting with binary32 rows, µs | 17.688 | 50.690 |
| NumPy four dots on prepared binary64 rows, µs | 6.084 | 14.905 |
| NumPy one dot on prepared binary64 rows, µs | 11.604 | 33.055 |

See [scalar driver](compare.py.txt), [Mac samples](mac.jsonl) and [VM samples](linux.jsonl). The driver uses the same rows as the [cost preview](../cost/bench.py.txt). The accepted graph and the NumPy arrays were prepared before timing. VIPER runs include input word decoding, rational construction and scheduling, with selection in the automatic route. The prepared fraction route measures the last two differences, dot and scale without the scheduler. NumPy operates on the same values with binary64 arithmetic. Each output was compared to the verified fraction 102485/32768. The input operations consumed median shares of 78.5% and 78.2% of separately instrumented automatic calls. The comparison excludes input authentication, worker startup, publication and replay. Numeric agreement on these inputs does not establish an equivalent guarantee for arbitrary inputs.

| All 171 gaps, per sweep in µs | Mac | CPU VM |
|---|---:|---:|
| Scalar NumPy, four dots per pair | 609.208 | 1,000.760 |
| Scalar NumPy, shared differences and one dot per pair | 164.708 | 277.440 |
| Dense NumPy, four terms with transposed cross-products reused | 175.229 | 217.280 |
| Dense NumPy, shared differences and one Gram matrix | 84.584 | 90.900 |

See [batch driver](batch_gap.py.txt), [Mac samples](mac-batch.jsonl) and [VM samples](linux-batch.jsonl). This is a NumPy-only synthetic experiment with 19 pairs of prepared binary64 vectors. Each vector has 2,000 coordinates of the form k/128 for integers from −63 to 63. Every sweep recomputes differences and requested scores. For each unordered pair i,j the exact gap is one half of the dot product of differences i and j. The oracle subtracts the integer numerators, forms the integer Gram matrix and scales by 1/32768. Accumulation is bounded by 2,000 × 126², so signed 64-bit sums are sufficient. All 171 ordered output words were checked on every run. Ratios relative to the four-dot loop were 7.20× and 11.01×. Relative to vectorized four-term NumPy they were 2.07× and 2.39×. No timing here establishes a VIPER speed win, a production equivalence proof or a formal release result.

## Historical comparison

The [historical data](cosine.json) describes a different calculation. On the repeated cosine trial, 1,000 sweeps of 171 pairs took 1,272.9785 ms in the scalar NumPy loop and 99.2366 ms in the batched NumPy path. Paying for one worker certification raised this to 301.8079 ms. These are 12.83× and 4.22× respectively. Full verified publication and reload were excluded.

## Reproduction

Use the [tested source](../cost/preview.json) with the [cost patch](../cost/pb06-cost.patch) applied, its project environment and the built verifyPortableOutput checker. The applied input manifest is recorded in [inputs.sha256](inputs.sha256). From that snapshot, set D to this evidence folder and OUT to an empty scratch directory. Use the [summary driver](summarize.py.txt) after bringing both hosts' result files together.

```bash
export PYTHONPATH="$PWD/src:$PWD" OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
export OMP_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 BLIS_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
for f in compare batch_gap summarize; do cp "$D/$f.py.txt" "$OUT/$f.py"; done
cd "$OUT"
# Set HOST to mac or linux on its respective machine.
python compare.py > "$HOST.jsonl"
python batch_gap.py > "$HOST-batch.jsonl"
# After gathering both hosts' files
python summarize.py > summary.json
```

The [summary](summary.json) includes paired ratios, counts of faster sessions and the timing of individual operations. These are engineering diagnostics on synthetic data, outside the frozen multi-library acceptance matrix.
