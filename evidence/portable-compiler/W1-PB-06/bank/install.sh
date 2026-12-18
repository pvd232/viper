#!/usr/bin/env bash
# Verify the tested preview inputs before touching the live worktree.
set -euo pipefail
umask 077
cd "$HOME/projects/viper"
source ../env.sh
cd "$HOME/projects/viper-pb06"
ev="$HOME/evidence/viper/checks/W1-PB-06-bank-02"
case ${1:-} in
  --check|--apply) ;;
  *) echo "Use --check or --apply" >&2; exit 2 ;;
esac
test "$(agent-github git rev-parse HEAD)" = d0f8d65c218ee934f456ae89473902d6856c06e3
test "$(agent-github git branch --show-current)" = pair/W1-PB-06
(
  cd "$ev"
  echo '617c7d7570b2401841aafb9922a2f62d2804baf6f186d4db387fe0ccc7d85dc8  SHA256SUMS' | sha256sum --check --quiet
  sha256sum --check --quiet SHA256SUMS
)
# Reject drift, including new files under the roots used in the preview.
hash=$(agent-github git ls-files -co --exclude-standard -z -- src tests lean pyproject.toml contracts/portable-compiler.toml |
       LC_ALL=C sort -zu | xargs -0 sha256sum | sha256sum)
test "${hash%% *}" = 6640c73ac60fe6406ae2d66fab5806d6a3edc4999327f1137f8841bf127a21f8 || { echo "Source changed. Preview again." >&2; exit 1; }
agent-github git apply --check "$ev/pb06-bank.patch"
export PYTHONPATH="$PWD/src:$PWD" PYTHONDONTWRITEBYTECODE=1
if [[ $1 == --apply ]]; then
  agent-github git apply "$ev/pb06-bank.patch"
  sha256sum --check --quiet "$ev/after.sha256"
  python - <<'PY'
from viper import _portable_bank as bank, _portable_gram as gram
assert all(callable(fn) for fn in (bank.issue,bank.verify,gram.prepare_bank))
print("Installed W1-PB-06 bank preview. All 359 source hashes match.")
PY
else
  echo 'Preview matches the current checkout.'
fi
