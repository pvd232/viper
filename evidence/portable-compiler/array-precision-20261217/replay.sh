#!/usr/bin/env bash
# Activate the VIPER environment with NumPy, Clang and Lean 4.37 available.
set -euo pipefail
suite="$(cd "$(dirname "$0")" && pwd)"
repo="$(git -C "$suite" rev-parse --show-toplevel)"
work="$(mktemp -d "${TMPDIR:-/tmp}/viper-precision.XXXXXXXX")"
echo "Replay workspace $work"
export OLD="$work/previous" CANDIDATE="$work/new"
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1
export PYTHONDONTWRITEBYTECODE=1
mkdir -p "$OLD" "$CANDIDATE" "$work/out"
git -C "$repo" archive 7ff5580bc599b350e85cf2730bc71b231d9764ea | tar -xf - -C "$OLD"
git -C "$repo" archive 1cb5feca1a5ef219b77e484a4185adb971d785a0 | tar -xf - -C "$CANDIDATE"
for root in "$OLD" "$CANDIDATE"; do
  (cd "$root" && PYTHONPATH="$root/src" python -m viper._portable_radix)
done
export PYTHONPATH="$CANDIDATE/src"
(cd "$CANDIDATE/lean" && lake build verifyScreen)
mkdir -p "$OLD/lean/.lake/build/bin"
cp "$CANDIDATE/lean/.lake/build/bin/verifyScreen" "$OLD/lean/.lake/build/bin/"
cd "$work/out"
for seed in 8101 8102 8103 8104 8105; do
  python "$suite/suite/compare.py" "$seed"
done
python "$suite/summarize.py" . | tee results.md
python "$suite/check.py" "$work/out"
