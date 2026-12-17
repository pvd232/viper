# Verified binary32 CPU candidate · December 17, 2026

Runtime commit `471232d42e9be48f83446124665ac2dfec612319` compared with the unmodified v2 candidate `b04c5f2d5fcac870a0680ee83d788818ce84197c`. The v2 starting point is `67e032439f93c6b0bb145268af7463e288f5fcf2` plus the cumulative handoff patch. Review these changes against the pinned compiler line. The branch has separate history from main.

**Result.** The candidate beat both NumPy controls on prepared population variance on both hosts. Squared distance, dot and cube beat ordinary NumPy on both hosts. The calibrated alternatives remained faster on those three operations. Eight-factor products improved substantially over v2. Several compound expressions still cost more than NumPy. First-use cost remains material for the Lean-checked moments.

## Timing evidence

All entries below are binary32. Rows cover 65,536 scalar results, 256 vectors of length 1,024, or 256 products of eight inputs. The first-use column includes preparation and initial execution. Warm times include numerical execution, fresh outputs and the moment trace comparison. The [full table](paired.csv) includes first-use timings for both compilers, selections, paired gains and win counts for all 20 cases per host.

### Linux

| Operation | New first ms | v2 µs | New µs | Ordinary NumPy µs | Tuned NumPy µs | v2 / new | Ordinary / new | Tuned / new |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| add | 0.37 | 14.60 | 15.98 | 15.60 | 14.88 | 1.00× | 0.97× | 0.99× |
| affine | 0.61 | 198.03 | 50.01 | 42.31 | 48.00 | 3.97× | 0.82× | 0.93× |
| coordinate | 0.99 | 1.24 | 1.23 | 1.28 | 1.29 | 1.01× | 1.05× | 1.05× |
| count | 12.26 | 2.22 | 2.18 | 1.22 | 1.21 | 1.01× | 0.56× | 0.56× |
| cube | 2.33 | 2,359.90 | 308.84 | 686.89 | 62.48 | 8.67× | 2.24× | 0.20× |
| distance | 306.31 | 445.24 | 187.32 | 211.26 | 104.29 | 2.49× | 1.13× | 0.65× |
| div | 0.52 | 16.25 | 17.28 | 16.31 | 15.99 | 0.90× | 0.89× | 0.91× |
| dot | 2.34 | 823.72 | 126.76 | 156.34 | 53.84 | 6.45× | 1.23× | 0.44× |
| factor | 6.02 | 1,192.62 | 543.83 | 78.96 | 48.64 | 2.15× | 0.14× | 0.08× |
| literal_shift | 2.35 | 851.32 | 246.19 | 13.12 | 13.16 | 3.41× | 0.05× | 0.05× |
| mean | 1.94 | 745.97 | 91.54 | 88.45 | 66.03 | 8.13× | 0.92× | 0.69× |
| mul | 0.37 | 15.73 | 15.40 | 16.01 | 16.19 | 1.05× | 1.03× | 1.05× |
| product8 | 0.33 | 345.25 | 9.50 | 9.09 | 8.91 | 35.74× | 0.97× | 0.96× |
| ratio | 8.70 | 1,433.92 | 852.16 | 95.07 | 99.75 | 1.69× | 0.12× | 0.12× |
| reciprocal | 0.31 | 12.79 | 13.74 | 18.74 | 18.76 | 0.97× | 1.38× | 1.37× |
| self_ratio | 0.37 | 10.11 | 10.10 | 10.83 | 8.69 | 1.00× | 1.07× | 0.85× |
| square | 0.33 | 8.86 | 9.49 | 8.31 | 8.19 | 0.96× | 0.87× | 0.93× |
| sub | 0.36 | 17.79 | 15.83 | 16.69 | 16.19 | 1.08× | 1.05× | 0.98× |
| sum | 1.47 | 735.21 | 103.99 | 80.42 | 39.24 | 7.09× | 0.82× | 0.43× |
| variance | 210.11 | 270.05 | 148.31 | 258.31 | 242.54 | 1.80× | 1.77× | 1.68× |

Median paired gains across 20 cases were 1.74× against v2, 0.97× against ordinary NumPy and 0.88× against the calibrated control.

### Mac

| Operation | New first ms | v2 µs | New µs | Ordinary NumPy µs | Tuned NumPy µs | v2 / new | Ordinary / new | Tuned / new |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| add | 0.32 | 12.93 | 12.90 | 11.68 | 11.66 | 1.01× | 0.92× | 0.91× |
| affine | 0.82 | 56.79 | 56.62 | 25.73 | 25.62 | 0.87× | 0.58× | 0.58× |
| coordinate | 0.70 | 0.78 | 0.78 | 0.81 | 0.81 | 0.99× | 1.03× | 1.03× |
| count | 6.38 | 1.88 | 1.88 | 0.92 | 0.92 | 1.01× | 0.49× | 0.49× |
| cube | 1.57 | 1,442.88 | 211.79 | 754.75 | 26.62 | 8.56× | 3.72× | 0.13× |
| distance | 546.66 | 389.17 | 111.25 | 151.25 | 79.54 | 3.41× | 1.27× | 0.68× |
| div | 0.37 | 12.86 | 12.89 | 11.57 | 11.58 | 1.00× | 0.94× | 0.96× |
| dot | 2.46 | 156.79 | 109.29 | 122.46 | 49.71 | 1.44× | 1.57× | 0.62× |
| factor | 3.62 | 313.96 | 289.46 | 39.38 | 26.50 | 1.13× | 0.13× | 0.10× |
| literal_shift | 1.36 | 179.29 | 137.00 | 8.81 | 8.93 | 1.25× | 0.06× | 0.06× |
| mean | 1.57 | 105.38 | 59.42 | 74.33 | 67.04 | 1.66× | 1.10× | 1.09× |
| mul | 0.32 | 12.85 | 12.89 | 11.33 | 12.86 | 1.00× | 0.93× | 0.93× |
| product8 | 0.20 | 314.38 | 7.28 | 4.49 | 4.44 | 44.77× | 0.63× | 0.64× |
| ratio | 4.37 | 335.29 | 320.54 | 53.17 | 53.00 | 1.12× | 0.16× | 0.17× |
| reciprocal | 0.28 | 10.53 | 10.56 | 8.60 | 8.58 | 1.00× | 0.81× | 0.81× |
| self_ratio | 0.29 | 8.95 | 8.91 | 8.75 | 5.73 | 1.00× | 0.96× | 0.63× |
| square | 0.25 | 9.01 | 9.04 | 8.48 | 8.47 | 1.00× | 0.94× | 0.93× |
| sub | 0.24 | 12.93 | 12.90 | 11.92 | 11.79 | 1.00× | 0.91× | 0.91× |
| sum | 1.35 | 125.54 | 61.79 | 69.92 | 22.29 | 1.75× | 1.16× | 0.36× |
| variance | 400.02 | 255.75 | 108.00 | 225.62 | 203.25 | 2.37× | 2.10× | 1.88× |

Median paired gains across 20 cases were 1.07× against v2, 0.93× against ordinary NumPy and 0.66× against the calibrated control.

## Method and limitations

Each host ran five sequential fresh processes, seeds 8101 through 8105, with NumPy 2.5.5. Within each process the harness randomized compiler order, calibrated NumPy alternatives with three blocks and took the median of nine randomized warm blocks per method. The table gives medians of the five times and separately the medians of five paired ratios. Gains above one favor the candidate. Calibration can select a slower method on a later sample. These are host observations, with no guarantee about other machines.

Ordinary NumPy uses row-wise sum of products for dot, sum of squared differences for distance, var for variance, power for cube and direct expressions elsewhere. The calibrated controls also consider vecdot, einsum, batched matmul where applicable, a centered contraction for variance and repeated multiplication for cube. Both policies use vectorized NumPy. NumPy can round intermediate operations. The compiler targets one rounding of the exact expression. Per-seed records include word differences.

## Verification

The Mac and Linux builds each passed 405 targeted tests across four shards with zero skips, failures or errors. Each replayed 95 Lean modules and passed the axiom and generated-schema checks. See the [Mac tests](mac/tests.json), [Linux tests](linux/tests.json), [Mac Lean log](mac/lean.log) and [Linux Lean log](linux/lean.log). Both hosts used the existing release predicate for screened moments.

Each host compared 3,942,400 output positions with independent integer arithmetic and v2. All 100 per-case output hashes and 45 signed audit packet hashes matched across hosts. The offline Lean audit covered 1,643,520 words per host for nine expression families. Its theorem establishes the signed nearest-even result for each accepted row of the decoded packet. It provides evidence for these executions. It leaves compiler correctness on arbitrary inputs and machine behavior outside the theorem.

The [broader Mac run](mac/broad.log) compared 313 cases per seed over 36,215,045 positions and added 19,992 stress positions. Coverage overlaps with the timing corpus. The native and interpreted VSC2 checks agreed on the [six moment packets](mac/correspondence.json), including rejection of four corruptions.

## Reproduction

Use separate exports of the two commits and their project environments. From each export, build the required binaries with the following commands after activation.

```sh
export PYTHONPATH="$PWD/src"
python -B tools/verify_lean.py
python -m viper._portable_radix
python -m viper._portable_energy
```

Use the original handoff kit with ZIP SHA-256 `8494a6ab689baf0dbca2aae4b0921118b3e59aa8578fb9e49ed4cc8da54e094e`. Set KIT to the extracted viper-column-replay directory, OLD and CANDIDATE to the two built exports, and REVIEW to this evidence directory. Use fresh output directories. The original kit supplies the deterministic fixtures and arithmetic oracle. The [driver](replay.py) loads both native libraries through their own ABIs.

```sh
export PYTHONPATH="$CANDIDATE/src"
cd "$CANDIDATE"
CC=clang bash "$KIT/check-tests.sh" "$TEST_OUTPUT"
cd "$TIMING_OUTPUT"
for seed in 8101 8102 8103 8104 8105
do
  python -B "$REVIEW/replay.py" "$seed"
done
```

To recompute the paired table from these archived results, run `python -B summarize.py` here. The script checks both sets of output and packet hashes. See the [execution and proof boundaries](../../docs/engineering/column-plans.md) for the difference between the production checks and the offline audit.
