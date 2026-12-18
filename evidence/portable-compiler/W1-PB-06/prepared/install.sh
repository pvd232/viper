#!/usr/bin/env bash
# Verify the tested preview inputs before touching the live worktree.
set -euo pipefail
umask 077
cd "$HOME/projects/viper"
source ../env.sh
cd "$HOME/projects/viper-pb06"
ev="$HOME/evidence/viper/checks/W1-PB-06-prepared-01"
case ${1:-} in
  --check|--apply) ;;
  *) echo "Use --check or --apply" >&2; exit 2 ;;
esac
test "$(agent-github git rev-parse HEAD)" = d0f8d65c218ee934f456ae89473902d6856c06e3
test "$(agent-github git branch --show-current)" = pair/W1-PB-06
(
  cd "$ev"
  echo 'e7d492d8b2185c516e8e6cfd6b9edee7472ed5e9f050af6bb7477bc6620d97c2  SHA256SUMS' | sha256sum --check --quiet
  sha256sum --check --quiet SHA256SUMS
)
# Reject drift, including new files under the roots used in the preview.
hash=$(agent-github git ls-files -co --exclude-standard -z -- src tests lean pyproject.toml contracts/portable-compiler.toml |
       LC_ALL=C sort -zu | xargs -0 sha256sum | sha256sum)
test "${hash%% *}" = 9ee0207fc135ff057e9e0984f003541102ed7d07464075d2d9db1187436f4823 || { echo "Source changed. Preview again." >&2; exit 1; }
agent-github git apply --check "$ev/pb06-prepared.patch"
if [[ $1 == --apply ]]; then
  agent-github git apply "$ev/pb06-prepared.patch"
  sha256sum --check "$ev/after.sha256"
else
  echo 'Preview matches the current checkout.'
fi
