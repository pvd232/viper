#!/usr/bin/env bash
# Verify the tested preview inputs before touching the live worktree.
set -euo pipefail
umask 077
cd "$HOME/projects/viper"
source ../env.sh
cd "$HOME/projects/viper-pb06"
ev="$HOME/evidence/viper/checks/W1-PB-06-direct-01"
case ${1:-} in
  --check|--apply) ;;
  *) echo "Use --check or --apply" >&2; exit 2 ;;
esac
test "$(agent-github git rev-parse HEAD)" = d0f8d65c218ee934f456ae89473902d6856c06e3
test "$(agent-github git branch --show-current)" = pair/W1-PB-06
(
  cd "$ev"
  echo '3edf2a2bcb2e82d40bf1dfc166483e0820fd7fe28a2512d999da137c9f07f758  SHA256SUMS' | sha256sum --check --quiet
  sha256sum --check --quiet SHA256SUMS
)
# Reject drift, including new files under the roots used in the preview.
hash=$(agent-github git ls-files -co --exclude-standard -z -- src tests lean pyproject.toml contracts/portable-compiler.toml |
       LC_ALL=C sort -zu | xargs -0 sha256sum | sha256sum)
test "${hash%% *}" = 9d27e5e37e8f8488b5f254da1ae4f097b9feb24463841d1a96d8ff27031d9fb2 || { echo "Source changed. Preview again." >&2; exit 1; }
agent-github git apply --check "$ev/pb06-direct.patch"
command -v clang >/dev/null
export PYTHONPATH="$PWD/src:$PWD" PYTHONDONTWRITEBYTECODE=1
if [[ $1 == --apply ]]; then
  agent-github git apply "$ev/pb06-direct.patch"
  sha256sum --check "$ev/after.sha256"
  python -m viper._portable_energy
  python - <<'PY'
import numpy as np
from viper import _portable_energy as energy
from fractions import Fraction
a = np.array([[1,2],[-3,4],[5,0]],dtype='f4').view('u4')
for uses, mode in ((1, "prefix"), (1000, "packed")):
    plan = energy.prepare32(a, uses)
    if plan is None or plan.mode != mode or plan.run() != Fraction(-5,3):
        raise SystemExit(f"{mode} smoke test failed")
print("Verified both installed reductions on a signed fractional mean.")
PY
else
  echo 'Preview matches the current checkout.'
fi
