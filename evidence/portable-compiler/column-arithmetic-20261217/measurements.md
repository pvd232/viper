# Matched-width CPU checks on December 17, 2026

The [compiler](../../../src/viper/_portable_columns.py) is a private CPU candidate. Its [design](../../../docs/explanation/portable-columns.md) describes the native assumptions and exact fallback. Measurements use one Apple silicon Mac, CPython 3.14.10 and NumPy 2.5.5. The source revision starts at 52b851b19ecc10894cd015a07f36c36ab3bd433a.

## Correctness

With V set to the candidate checkout, I ran the [validation commands](ci.sh) and [isolated follow-up](retest.sh) below from this directory. The [initial log](checks.log) substitutes VIPER_CHECKOUT for the absolute path. Ruff, formatting and Pyrefly passed. The 44 focused tests passed. Of 301 related tests, 300 passed on this run and the projection checker stopped one test after a file observation changed during hashing. The cause of that observation remains unresolved. The affected case passed in isolation and all 27 planning tests then passed. The [follow-up log](retest.log) shows the same pinned digest, inode and clocks before and after these reruns. Each of 345 distinct tests has a passing result.

```sh
bash ci.sh
bash retest.sh
```

From the activated environment in the supplementary experiment archive I ran the additional commands below. The [differential checks](validation.log) cover 101,528 exact and rounded results across 392 formulas, 5,188 additional cases, and a second generator with 1,656 defined and 1,344 undefined expressions. The [undefined-behavior sanitizer rerun](san.log) repeated the first two sets with trapping enabled. The tests provide empirical correspondence. Native certification and other hosts remain open.

```sh
python check_circuit.py
python check_native.py
python fuzz.py
bash sanitize.sh
bash bench.sh
python report.py
```

## Timing scope

Each row uses six fresh processes with three warmups and 31 random-order timed repetitions per implementation in each process. The [summary](results.json) reports medians of process medians. Preparation covers snapshotting and compilation of an already constructed expression. Repeated calls use identical inputs and recompute the output. Each float primitive uses the target NumPy ufunc. Fused operations, reductions and compound ratios round the mathematical result once. Standard NumPy expressions can round at intermediate steps. Internal precisions and parallelism differ. Native paths may dispatch up to eight lanes. The measurements exclude source authentication, persistence and process startup.

Each elementwise case has 65,536 rows. The affine expression multiplies two arrays and adds a third. The ratio divides that expression by the sum of its first two inputs. Exact ratios use signed integer arrays with common input denominator four and output pairs of the same width. The NumPy control uses the same positive-denominator convention. Every exact ratio was compared as a reduced fraction. Widths for integer operations were chosen so the reference intermediate values fit. Sums and row dots use 256 rows of width 1,024. For dots each process takes the fastest of einsum, vecdot and batched matmul. Lower time ratios indicate less elapsed time.

| Format | Operation | Prepare (µs) | VIPER (µs) | NumPy (µs) | VIPER / NumPy |
| --- | --- | ---: | ---: | ---: | ---: |
| float32 | add | 409.9 | 13.4 | 13.0 | 1.03 |
| float32 | sub | 273.1 | 13.1 | 12.4 | 1.06 |
| float32 | mul | 400.8 | 14.1 | 13.7 | 1.03 |
| float32 | div | 363.5 | 12.9 | 12.3 | 1.05 |
| float32 | affine | 631.7 | 42.9 | 25.2 | 1.70 |
| float32 | ratio | 4245.3 | 387.0 | 54.5 | 7.10 |
| float32 | sum | 1265.0 | 113.7 | 72.5 | 1.57 |
| float32 | dot | 2396.5 | 130.5 | 47.9 | 2.73 |
| float64 | add | 358.6 | 26.1 | 26.9 | 0.97 |
| float64 | sub | 338.0 | 27.9 | 27.1 | 1.03 |
| float64 | mul | 483.2 | 27.8 | 27.3 | 1.02 |
| float64 | div | 476.3 | 28.1 | 27.3 | 1.03 |
| float64 | affine | 879.0 | 74.7 | 54.3 | 1.38 |
| float64 | ratio | 28188.5 | 1028.5 | 123.3 | 8.34 |
| float64 | sum | 1642.6 | 138.8 | 84.2 | 1.65 |
| float64 | dot | 3117.9 | 166.3 | 98.4 | 1.69 |
| int32 | add | 216.9 | 15.6 | 14.0 | 1.12 |
| int32 | sub | 159.8 | 15.0 | 13.9 | 1.08 |
| int32 | mul | 181.9 | 16.1 | 13.9 | 1.16 |
| int32 | affine | 214.5 | 31.7 | 27.5 | 1.15 |
| int32 | sum | 640.4 | 28.7 | 26.3 | 1.09 |
| int32 | dot | 1071.8 | 55.2 | 52.9 | 1.04 |
| int64 | add | 220.4 | 29.4 | 27.5 | 1.07 |
| int64 | sub | 207.8 | 30.0 | 29.2 | 1.03 |
| int64 | mul | 225.3 | 48.5 | 47.6 | 1.02 |
| int64 | affine | 711.1 | 82.0 | 80.6 | 1.02 |
| int64 | sum | 836.9 | 51.0 | 48.6 | 1.05 |
| int64 | dot | 1314.7 | 156.4 | 153.5 | 1.02 |
| int32 | exact-ratio | 565.7 | 172.2 | 161.1 | 1.07 |
| int64 | exact-ratio | 809.1 | 378.5 | 323.1 | 1.17 |
