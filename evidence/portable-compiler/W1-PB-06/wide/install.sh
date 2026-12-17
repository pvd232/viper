#!/usr/bin/env bash
# Verify the tested preview inputs before touching the live worktree.
set -euo pipefail
umask 077
cd "$HOME/projects/viper"
source ../env.sh
cd "$HOME/projects/viper-pb06"
ev="$HOME/evidence/viper/checks/W1-PB-06-wide-01"
case ${1:-} in
  --check|--apply) ;;
  *) echo "Use --check or --apply" >&2; exit 2 ;;
esac
test "$(agent-github git rev-parse HEAD)" = d0f8d65c218ee934f456ae89473902d6856c06e3
test "$(agent-github git branch --show-current)" = pair/W1-PB-06
(
  cd "$ev"
  echo 'b10fcc9e44911ce0677f5de809a44b7b4645188f058df3bca86737f51bf440b1  SHA256SUMS' | sha256sum --check --quiet
  sha256sum --check --quiet SHA256SUMS
)
# Reject drift, including new files under the roots used in the preview.
hash=$(agent-github git ls-files -co --exclude-standard -z -- src tests lean pyproject.toml contracts/portable-compiler.toml |
       LC_ALL=C sort -zu | xargs -0 sha256sum | sha256sum)
test "${hash%% *}" = d343770ab7febb4713b46c3fbf656876e78d527613feda113964a5bb11651f7c || { echo "Source changed. Preview again." >&2; exit 1; }
agent-github git apply --check "$ev/pb06-wide.patch"
if [[ $1 == --apply ]]; then
  agent-github git apply "$ev/pb06-wide.patch"
  sha256sum --check "$ev/after.sha256"
else
  echo 'Preview matches the current checkout.'
fi
