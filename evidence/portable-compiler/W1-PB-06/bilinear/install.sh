#!/usr/bin/env bash
# Install only the two Lean sources whose proof and hash checks passed.
set -euo pipefail
umask 077
cd "$HOME/projects/viper"
source ../env.sh
cd "$HOME/projects/viper-pb06"
ev="$HOME/evidence/viper/checks/W1-PB-06-cacc1549"
if [[ ${1:-} != --check && ${1:-} != --apply ]]; then
  echo 'Pass --check or --apply' >&2
  exit 2
fi
# Pin the published source, declaration and verified snapshot.
test "$(agent-github git rev-parse HEAD)" = d0f8d65c218ee934f456ae89473902d6856c06e3
test "$(agent-github git branch --show-current)" = pair/W1-PB-06
echo 'd6aaeec69cc7b735fe25c4365d1a1428ab4e7f7dd539388853e2fdbf421ede11  contracts/portable-compiler.toml' | sha256sum --check --quiet
(
  cd "$ev"
  echo 'd2afaabcfea0a12f72dd774e3fc30ae97983b3a22a2bf493275b2eaa172e5467  SHA256SUMS' | sha256sum --check --quiet
  sha256sum --check --quiet SHA256SUMS
)
# Abort on an edited, missing or newly added Lean input.
test -z "$(agent-github git status --porcelain --untracked-files=all -- lean)"
sha256sum --check --quiet "$ev/base.sha256"
agent-github git apply --check "$ev/pb06-bilinear.patch"
if [[ $1 == --apply ]]; then
  agent-github git apply "$ev/pb06-bilinear.patch"
  sha256sum --check "$ev/after.sha256"
else
  echo 'Verified source and proof logs. Ready to apply.'
fi
