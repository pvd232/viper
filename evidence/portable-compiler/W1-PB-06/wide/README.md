# W1-PB-06 · Exact wide arithmetic

The guided change is pb06-wide.patch. The VM installer checks the branch, revision,
342 input hashes, preview manifest and patch applicability. Run the installer on the
CPU VM in its existing evidence directory. The installation leaves Git approval and
worker integration open.

```bash
bash ~/evidence/viper/checks/W1-PB-06-wide-01/install.sh --apply
```

## Reading the measurements

The 2,000-coordinate scalar is (a − b) · (c − d) / 2. Its prior evaluator uses
Python integers. The candidate computes one coarse integer dot and the residue
modulo 2^64. The error fits a signed word, so centering the difference gives the
exact correction. A single direct dot remains available when all products and
partial sums fit. The planner counts bounded reductions. Machine latency can
change the preferred representation.

The scalar runs include 32 paired fresh processes on each host. Read full.fast
and full.old for prepared calls including both vector subtractions and an exact
fraction. Read kernel for isolated dot times on differences. The two, three and
four routes retain shifted or split operands. The shift route includes both shifts
per call. The native controls bind pointers to validated arrays before timing.
All timings exclude process startup. The reported p95 is the 31st of 32 ordered
session medians. Setup and admission have separate measurements.

The bank uses synthetic binary32 inputs with seed 241717. It has 19 rows,
2,000 coordinates and 171 distinct pairs. All exact routes agree with a Python
integer oracle. Preprocessing selects a centered base 2^21. For each of H, L and
H+L, the maximum row squared norm is at most 2^53. Cauchy–Schwarz bounds the sum
of absolute products in any dot by this maximum. Every multiplication and partial
sum fits the integer range of binary64 for ordinary multiply-add accumulation.
The Gram reconstruction is 2^(2k) HHᵀ + 2^k ((H+L)(H+L)ᵀ − HHᵀ − LLᵀ) + LLᵀ.
The benchmark checks all three matrix products against integer reference arrays.
Each bank timing uses 32 shuffled groups in one process. The three and native
measurements return 171 integer numerators at the same implicit scale. The NumPy
comparisons return rounded floats. Repeated runs the scalar planner separately
for every pair using one shared plan. Cold includes shift selection and splitting
on an already scaled integer bank.

## Reproducing timings

Use an isolated snapshot of the recorded VIPER parent with its environment active.
The benchmark uses local files relative to the snapshot. Keep output in scratch.
Place the evidence path in E before running these commands.

```bash
set -eu
cp src/viper/_portable_prepared.py old.py
agent-github git apply --check "$E/pb06-wide.patch"
agent-github git apply "$E/pb06-wide.patch"
for name in bench baseline batch; do cp "$E/$name.py.txt" "$name.py"; done
cp "$E/probe.c" "$E/bank.c" .
for name in probe bank; do
  if [ "$(uname -s)" = Darwin ]; then
    cc -dynamiclib -O3 -fPIC "$name.c" -o "$name.so"
  else
    clang -O3 -fPIC -shared -nostdlib -fuse-ld=lld "$name.c" -o "$name.so"
  fi
done
export PYTHONPATH="$PWD/src:$PWD" OPENBLAS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1
export MKL_NUM_THREADS=1 OMP_NUM_THREADS=1 BLIS_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
python bench.py replay.jsonl
python batch.py replay-bank.json
```

The C files and batched implementation are comparison experiments only.
The Lean file proves mathematical statements about integer arithmetic.
The production calls into NumPy are checked empirically. Formal PB-06 acceptance,
worker integration and GPU execution remain open.
