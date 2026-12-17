# W1-PB-06 · Direct exact means on binary32 inputs

This is a guided CPU preview of one optimization in GPU-03. It leaves full output requests, worker integration and acceptance separate. Apply only pb06-direct.patch. The CPU VM has the matching installer in ~/evidence/viper/checks/W1-PB-06-direct-01. Run bash ~/evidence/viper/checks/W1-PB-06-direct-01/install.sh --apply in the VM to check the baseline, install, build and exercise both paths.

## What changes

The private prepare_mean entry point authenticates the request and checks for a full set of unordered pairs of distinct singleton sources. It can use a running sum or a grouped representation for repeated evaluations. The graph path still reads the explicitly supplied roots. The existing evaluator handles other eligible dot graphs and unsupported numerical ranges. Each run recomputes the exact fraction. The cost model uses the expected calls per prepared operand set and never caches a numerical answer.

Authenticated graph construction can reuse a comparison when every field of two resolved operators is the same object and their ordered child IDs match. Structural equality remains the fallback. The optimization leaves every projection, source and field check in place.

## Verification stages

Both machines started from the 352 source hashes in base.sha256. first.patch records the arithmetic stage for reproducibility. The cumulative pb06-direct.patch adds only changes to _portable_sharing.py and test_portable_sharing.py. Its after.sha256 binds eight files. The native binary is built locally and stays outside this archive.

The prepared and regression suites cover the first stage. The identity suite covers the final sharing delta, including collisions, strict types, reconstruction, admission, fallback and the authenticated request. The 87 test invocations include 74 distinct tests per host. Each machine also ran fuzz.py with 1244 exact matches, 364 expected range declines and eight invalid-word rejections. The target for eligible cases uses arbitrary-precision integers. The Lean module proves scaling, prefix accumulation, the panel identity and the conditional arithmetic bound. The code that enforces the conditions and the implementation in C and Python have empirical checks.

## How to read the numbers

timings.json contains medians derived from the raw samples in mac and linux. Times use nanoseconds in raw files. For a given size, each method gets the same seeded binary32 input. The benchmark sets BLAS, Accelerate and OpenMP thread limits to one. Each size has three warmup groups and 15 timed groups in shuffled order. No cache flushing or CPU isolation. Actual traffic and peak hardware throughput were not measured.

- first_us starts with a resident, contiguous binary32 matrix. It includes capture, bounds, preparation, one reduction and fraction reconstruction. NumPy f64 widens the same input in the timed call. NumPy f32 uses the original array. Both use the sum-of-squares identity. The read control is an ordinary NumPy sum.
- hot_us is the per-call median of eight calls per group. Each method reuses prepared data. The packed exact path precomputes column sums and groups coefficients. NumPy reuses a typed array and recomputes the column sums. The timings compare those execution plans. Caching the final constant scalar would make repeated calls a lookup.
- matched_us is a separate sweep on the final candidate. Both sides reuse the column sums and recompute two norms in each call. This is the strongest prepared NumPy comparison measured here. The CPU VM checksum for this extra comparison is separate from the installation manifest.
- tuple_us times five preparations from trusted Python word tuples. previous_tuple_us is a single diagnostic sample of the previous numerical stages, including scale removal and panel preparation. Neither includes graph construction. Crossover estimates use the measured difference in first-call times and the savings per repeat. Predictions are structural heuristics.
- before_ms and after_ms cover the same synthetic 19 by 2000 request with 171 explicit dot roots. Seven measurements alternate panel and direct calls in each stage, with fresh authentication each time and the request object built outside the timer. The panel before the sharing change runs the earlier full-output path through the refactored matcher. Direct after the sharing change runs the new scalar path. Timers are nested. The single auth measurements in the original sweep serve only as smoke checks.
- Exact equality compares the complete fraction with the prior exact evaluator on every benchmark input. Floating baselines provide timing and error comparisons only. The input digest and exact fraction match across the two hosts.

For reproduction use a disposable snapshot with the existing environment, Lean checker and the relevant patch. Copy the .py.txt scripts to their .py names at the snapshot root. preview.json lists the commands for each stage. Replace HOST with mac or linux and preserve the first observe.py result as before_auth.json before the sharing change. verify.py.txt is a reporting script run from this evidence directory in the controller checkout. Check archive integrity with shasum -a 256 -c SHA256SUMS.
