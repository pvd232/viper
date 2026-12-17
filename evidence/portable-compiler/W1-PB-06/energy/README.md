# W1-PB-06 · Exact sums of squares

Run the guided installer in the CPU VM. It verifies the current branch, parent, 349 source files and evidence checksums, applies the patch, builds the optional local library and checks a signed difference. The build uses the existing Clang installation. Source imports never invoke a compiler.

```bash
bash ~/evidence/viper/checks/W1-PB-06-energy-02/install.sh --apply
```

## Domain and units

The primitive computes the sum of squared integer entries in a NumPy int64 array of any shape. A second entry point subtracts two such sums in one call. The arrays can have different shapes, lengths and representations. The caller supplies the units and an authenticated request. If inputs are numerators over a common denominator D, squared quantities use D².

The compiled implementation checks sizes and magnitudes before conversion. An unavailable accelerator, an empty operand, a different dtype, a magnitude of at least 2⁶², or a conservative squared-sum bound reaching 2¹²⁸ leaves the pre-existing path available. The complete-pair caller also checks the column sums for signed 64-bit range. Pair count, uniqueness, and the absence of diagonals establish complete coverage before using the identity. All other demands use the existing exact panel reduction. The ordinary evaluator remains responsible for unsupported expressions.

Compact mode groups magnitudes by the exponent of their lowest set bit. It retains a single 32-bit coefficient per entry and a scale per group. Fused mode uses two unsigned components, accumulating high squares, low squares and mixed products together. The maximum component sets a safe 64-bit batch length. Every group contributes a nonnegative integer bounded by the full sum. Two unsigned 64-bit output limbs encode each exact result. Python performs signed subtraction. The reduction planner prices representation work, folds and native dispatch separately from panel extraction. Ties keep the first option. Repricing leaves the guards unchanged.

## Verification and portability

The Mac and CPU VM used the same source checksums. Each ran 40 focused cases and 2,080 additional differential and guard checks on the final patch. The 29 planning and sharing regressions were run in the first preview of this step. Lean kernel replay and axiom audit cover the final unchanged proof sources. The proof covers integer identities and bounds. Compiled machine instructions, calling conventions and correspondence with the Python frontend were exercised empirically. Worker dispatch, release packaging, GPU execution and acceptance remain separate work.

The explicit build creates a platform-specific library in the ignored build directory. It is local to this source checkout. It requires Clang with unsigned 128-bit integer support and a compatible linker. Code generation uses AVX2 when advertised on Linux x86-64. The source hash, host and flags select the filename. Rebuild after changing the source. The exact portable route remains available without a locally built binary.

## Reading the measurements

Both hosts used seed 241717, widths of 2,000 and all distinct unordered pairs. Each route recalculates every product, with the column sums and operands prepared. VIPER returns a reduced Fraction. NumPy returns floating-point approximations. Old uses the previous adaptive version. Separate computes two independently selected energies with two calls. Exact combines them in one call. Fused forces the two-component formula on both operands. The NumPy controls include prepared binary64 and binary32 dot products and binary64 einsum. Copy moves the flattened binary64 input into an allocated destination. The timing file gives effective operand traffic and the copy reference. Cache reuse and vector execution affect these numbers, so they are not DRAM limits.

The medians come from 21 groups of eight calls per method after three warmup groups, with order shuffled each round. Host JSON files include the group samples. Every size checks the prior calculation and Python integer squares. At 19 and 128 rows an independent loop also verifies all pair contributions. Five extra shapes check other integer widths. Timing claims cover only the benchmarked distribution. The native library and all processes are already initialized for the timed loop. Preparation is one observation per method, starting with scaled integer rows and addresses or the ready binary64 array. The break-even counts are estimates from those measurements, excluding authentication, conversion and worker launch time.

## Reproduction

Use an isolated checkout of 7c92a434bea660d093498f52aea241e076044c03 with the project environment active. Set E to this evidence directory.

```bash
set -eu
cp src/viper/_portable_gram.py previous.py
agent-github git apply --check "$E/pb06-energy.patch"
agent-github git apply "$E/pb06-energy.patch"
export PYTHONPATH="$PWD/src:$PWD" OPENBLAS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1
export MKL_NUM_THREADS=1 OMP_NUM_THREADS=1 BLIS_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
python -m viper._portable_energy
python "$E/fuzz.py.txt"
python "$E/bench.py.txt" replay.json
```
