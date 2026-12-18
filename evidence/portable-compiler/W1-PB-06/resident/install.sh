#!/usr/bin/env bash
# Verify the tested preview inputs before touching the live worktree.
set -euo pipefail
umask 077
cd "$HOME/projects/viper"
source ../env.sh
cd "$HOME/projects/viper-pb06"
ev="$HOME/evidence/viper/checks/W1-PB-06-resident-01"
case ${1:-} in
  --check|--apply) ;;
  *) echo "Use --check or --apply" >&2; exit 2 ;;
esac
test "$(agent-github git rev-parse HEAD)" = d0f8d65c218ee934f456ae89473902d6856c06e3
test "$(agent-github git branch --show-current)" = pair/W1-PB-06
(
  cd "$ev"
  echo '8f01f102a843708a0ce0eab728be872469aaabbcb2a1445998c59876aa00614e  SHA256SUMS' | sha256sum --check --quiet
  sha256sum --check --quiet SHA256SUMS
)
# Reject drift, including new files under the roots used in the preview.
hash=$(agent-github git ls-files -co --exclude-standard -z -- src tests lean pyproject.toml contracts/portable-compiler.toml |
       LC_ALL=C sort -zu | xargs -0 sha256sum | sha256sum)
test "${hash%% *}" = 0c93370c259e7dccef5531873c6fb986863da18975a01643970dba312d615f5b || { echo "Source changed. Preview again." >&2; exit 1; }
agent-github git apply --check "$ev/pb06-resident.patch"
export PYTHONPATH="$PWD/src:$PWD" PYTHONDONTWRITEBYTECODE=1
if [[ $1 == --apply ]]; then
  agent-github git apply "$ev/pb06-resident.patch"
  sha256sum --check --quiet "$ev/after.sha256"
  python - <<'PY'
from viper import _portable_resident as resident, _portable_gram as gram
assert callable(resident.session) and callable(gram.prepare_dots)
print("Installed W1-PB-06 resident preview. All 362 source hashes match.")
PY
else
  echo 'Preview matches the current checkout.'
fi
