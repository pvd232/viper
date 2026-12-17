#!/usr/bin/env bash
# Verify the tested preview inputs before touching the live worktree.
set -euo pipefail
umask 077
cd "$HOME/projects/viper"
source ../env.sh
cd "$HOME/projects/viper-pb06"
ev="$HOME/evidence/viper/checks/W1-PB-06-energy-02"
case ${1:-} in
  --check|--apply) ;;
  *) echo "Use --check or --apply" >&2; exit 2 ;;
esac
test "$(agent-github git rev-parse HEAD)" = d0f8d65c218ee934f456ae89473902d6856c06e3
test "$(agent-github git branch --show-current)" = pair/W1-PB-06
(
  cd "$ev"
  echo '97e5a220db11a8ca565f68d56d813828bdefa880d65d949ef543260f7f977e0a  SHA256SUMS' | sha256sum --check --quiet
  sha256sum --check --quiet SHA256SUMS
)
# Reject drift, including new files under the roots used in the preview.
hash=$(agent-github git ls-files -co --exclude-standard -z -- src tests lean pyproject.toml contracts/portable-compiler.toml |
       LC_ALL=C sort -zu | xargs -0 sha256sum | sha256sum)
test "${hash%% *}" = 58cdcf8ebd50d3dec3dcd51888fee8dd09786da094befa325ef4e403a87426e9 || { echo "Source changed. Preview again." >&2; exit 1; }
agent-github git apply --check "$ev/pb06-energy.patch"
command -v clang >/dev/null
export PYTHONPATH="$PWD/src:$PWD" PYTHONDONTWRITEBYTECODE=1
if [[ $1 == --apply ]]; then
  agent-github git apply "$ev/pb06-energy.patch"
  sha256sum --check "$ev/after.sha256"
  python -m viper._portable_energy
  python - <<'PY'
import numpy as np
from viper import _portable_energy as energy
a = np.array([-3, -2, 5],dtype=np.int64)
b = np.array([(1 << 43) + 1, -17],dtype=np.int64)
plan = energy.difference(a,b,1,4)
if plan is None or plan[2]() != 38 - ((1 << 43) + 1)**2 - 289:
    raise SystemExit("Energy smoke test failed")
print("Verified the installed exact reduction on two independent inputs.")
PY
else
  echo 'Preview matches the current checkout.'
fi
