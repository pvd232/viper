# W1-PB-06 · Exact CPU Gram preparation

The guided source change is pb06-gram.patch. The existing CPU VM has the verified installer.

```bash
bash ~/evidence/viper/checks/W1-PB-06-gram-01/install.sh --apply
```

The installer checks the branch, revision, manifest of 344 source inputs and verified patch. The main preview manifest on the VM covers both focused suites, the proof logs and the 19-row benchmark. The separate size sweep is pinned by the Mac evidence verifier. The installer leaves the user's source unchanged until --apply.

## Method

The private preparation function authenticates a request and matches direct input or mean dot roots sharing one ordered axis. It retains caller addresses. Unsupported expressions return None for the existing evaluator. Sparse demand and unrepresentable integer rows use Python integers. The density cutoff of one quarter of the square is a storage heuristic. It is independent of the arithmetic proof.

If all squared row norms are at most 2^53, integers go directly to a binary64 matrix. Otherwise a centered split Z = 2^k H + L yields a stacked operand with H over L. One multiplication returns HHᵀ, HLᵀ, LHᵀ and LLᵀ. Each product and ordinary partial sum is bounded by the maximum squared row norm. The proof uses 2|xy| ≤ x² + y² and covers any reordered subset. Cross terms are combined after conversion to integers. Integer numerators share a squared denominator. The bound saved in the results can be conservative.

The checks compare 1,444 raw block entries to bounded integer products, 361 reconstructed entries to Python integers and 171 ordered rational outputs to an independent reference. Production worker and GPU wiring remain open. The native C and three-product controls are experiments only.

## Measurements

The seed is 241717. All fixtures are synthetic binary32 rows, 2,000 coordinates each. Each host ran three warmups and 32 randomized groups of 16 invocations per method. A separate sweep used two warmups and 15 groups of five. All timings are warm, single-process measurements. Admission and preparation were observed separately once. The exact comparison reports 171 Python integers at shared scale. The addresses route also constructs 171 Fractions and pairs them with original addresses. NumPy returns floating-point values. The transpose control prepares a second contiguous copy. The Pareto comparison uses median, empirical p95 of group means and numerical operand bytes. Memory counts exclude outputs, scratch, index vectors and object overhead. The sweep times are rounded medians.

## Reproduction

Use an isolated snapshot of the recorded parent with the project environment active and the Lean projection checker built. Set E to this evidence directory. The patch is already included in the verified installer.

```bash
set -eu
agent-github git apply --check "$E/pb06-gram.patch"
agent-github git apply "$E/pb06-gram.patch"
cp "$E/probe.c" "$E/bank.c" .
cp "$E/bench.py.txt" bench.py
cp "$E/sweep.py.txt" sweep.py
if [ "$(uname -s)" = Darwin ]; then
  cc -dynamiclib -O3 -fPIC bank.c -o bank.so
else
  clang -O3 -fPIC -shared -nostdlib -fuse-ld=lld bank.c -o bank.so
fi
export PYTHONPATH="$PWD/src:$PWD" OPENBLAS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1
export MKL_NUM_THREADS=1 OMP_NUM_THREADS=1 BLIS_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
python bench.py replay.json
python sweep.py replay-sweep.json
```

The exact focused verification commands and covered test names appear in preview.json. Run verify.py.txt only inside the original repository evidence directory with the controller environment active.
