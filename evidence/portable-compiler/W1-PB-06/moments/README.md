# W1-PB-06 · Shared-denominator statistics

Run the verified installer on the CPU VM.

```bash
bash ~/evidence/viper/checks/W1-PB-06-moments-03/install.sh --apply
```

The patch extends the private CPU Gram path. The user can still retrieve every exact score. For summaries the prepared bank retains the common denominator and reconstructs only the values required by each reduction. Request admission, ownership and order follow the existing graph implementation.

## Computations and guards

For a shared denominator D, count N, sum S of integer numerators and sum Q of their squares, the population variance is (NQ − S²)/(ND)². The mean is S/(ND). A single traversal produces both moments. Repeated occurrences are retained. Only the demanded final fractions are constructed. The method still creates temporary arrays for the requested Gram entries and streams reconstructed Python integers.

Linear reductions use separate quadrant sums whenever the whole set of pairs cannot be simplified. The accumulator check counts occurrences, including repeats. Exceeding the signed bound sends the subtotal through Python integers. The complete-pair optimization requires exactly one occurrence of each unordered pair without a diagonal. It uses twice the sum of pair dots equals the squared norm of the row sum minus the sum of individual squared norms. Preparation retains the sum vector. Products are evaluated again on every call. The sum vector has its own norm guard, allowing a small int64 product when the rest of the bank can use binary64. If necessary the same formula uses Python integers throughout.

## Verification

The approved parent is 373b4f202453c58b06dfc70aa53c74dce2222b9a. The preview pins 347 source files. Each host checked the final patch against 28 prepared and Gram tests. The independent 29 planning and sharing regressions ran on the first preview of the same baseline. Their inputs did not change during the later private optimization. Lean replay and axiom checks cover both final Lean files. The claims concern integer and rational models. Hardware behavior is exercised empirically. Worker dispatch, GPU integration and formal acceptance remain open. The commands, selected test names and remaining verifier cases are in preview.json.

## Reading timings

The workload uses synthetic binary32 values, seed 241717, width 2000 and all unique unordered pairs. The independent oracle uses exact integer ratios and centered Fraction deviations. Each machine ran one process with numerical thread counts set to one. Benchmarks shuffle the order of methods within each round. The main run uses three warmups followed by 32 rounds of eight calls. The p95 is the 31st sorted group mean. Admission and preparation are reported separately as one observation each.

The applied baseline constructs addressed fractions with the parent evaluator. Shared uses its integer tuple and a common scale. Plane disables the complete-pair optimization to isolate the quadrant method. Fused uses the full new implementation. The statistics comparison requests total, mean and population variance together. The NumPy controls produce approximate binary64 outputs. The main identity control recalculates the column sum on each invocation.

The additional mean sweeps allow NumPy to retain the column sum and use flattened operands for a second dot. This control and VIPER both recalculate the remaining products each time. The small sweep covers 8–32 rows with 32 groups of 16 calls after three warmups. The larger sweep covers 40–128 rows with 15 groups of four calls after two warmups. Sweep files retain medians. The 128-row workload changes the common scale and triggers a slower Python integer fallback. Timings apply only to these inputs and machines.

## Reproduction

Use an isolated copy of the parent with its environment active and the Lean projection checker built. Set E to the absolute evidence directory.

```bash
set -eu
cp src/viper/_portable_gram.py previous.py
agent-github git apply --check "$E/pb06-moments.patch"
agent-github git apply "$E/pb06-moments.patch"
export PYTHONPATH="$PWD/src:$PWD" OPENBLAS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1
export MKL_NUM_THREADS=1 OMP_NUM_THREADS=1 BLIS_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
for name in bench sweep larger; do
  cp "$E/$name.py.txt" "$name.py"
  python "$name.py" "replay-$name.json"
done
```

The controller verifier in verify.py.txt depends on the original repository evidence path. Its manifest covers each script, the source patch, the installer and both machines' recorded results.
