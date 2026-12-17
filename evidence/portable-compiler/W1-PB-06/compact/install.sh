#!/usr/bin/env bash
# Verify the tested preview inputs before touching the live worktree.
set -euo pipefail
umask 077
cd "$HOME/projects/viper"
source ../env.sh
cd "$HOME/projects/viper-pb06"
ev="$HOME/evidence/viper/checks/W1-PB-06-compact-01"
case ${1:-} in
  --check|--apply) ;;
  *) echo "Use --check or --apply" >&2; exit 2 ;;
esac
test "$(agent-github git rev-parse HEAD)" = d0f8d65c218ee934f456ae89473902d6856c06e3
test "$(agent-github git branch --show-current)" = pair/W1-PB-06
(
  cd "$ev"
  echo 'eb84427b7a726eb7f072ab9e5f47c5dec232ca2910ea792e3783382b3151d7e5  SHA256SUMS' | sha256sum --check --quiet
  sha256sum --check --quiet SHA256SUMS
)
# Reject drift, including new files under the roots used in the preview.
hash=$(agent-github git ls-files -co --exclude-standard -z -- src tests lean pyproject.toml contracts/portable-compiler.toml |
       LC_ALL=C sort -zu | xargs -0 sha256sum | sha256sum)
case "${hash%% *}" in
  0c93370c259e7dccef5531873c6fb986863da18975a01643970dba312d615f5b)
    patch=pb06-combined.patch ;;
  8a818d89ed18958ab9e010f543a2485a2eff767f97d97b5ec8e8d768d8f99016)
    patch=pb06-compact.patch ;;
  b52128f6868783fc05af254785f419868b22cf984e425c72e40f89c7348cb149)
    patch="" ;;
  *) echo "Unexpected source changes. Preview again." >&2; exit 1 ;;
esac
if [[ -n "$patch" ]]; then
  agent-github git apply --check --whitespace=error "$ev/$patch"
fi
if [[ $1 == --check ]]; then
  echo "Preview verified. Selected ${patch:-already installed}."
  exit 0
fi
if [[ -n "$patch" ]]; then
  agent-github git apply "$ev/$patch"
fi
sha256sum --check --quiet "$ev/after.sha256"
export PYTHONPATH="$PWD/src:$PWD" PYTHONDONTWRITEBYTECODE=1
python -m viper._portable_energy
python - <<'PY'
from viper import _portable_resident as resident, _portable_energy as energy
dispatch=energy.prepare_products(((1,2),(-2,-3)))
assert dispatch is not None and dispatch(((0,1),))()==(-8,)
assert callable(resident.compiler)
print("W1-PB-06 compact compiler installed. All 364 source hashes and the native dot verified.")
PY
