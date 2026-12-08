#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")"/.. && pwd)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cd "$work"
git init -q
mkdir site
printf 'verified fixture\n' > site/index.html
git add site
git -c user.name=Test -c user.email=test@example.com commit -qm fixture
tree="$(git rev-parse HEAD:site)"
blob="$(git rev-parse HEAD:site/index.html)"
check() {
  local rc="$1" reason="$2" input="$3" out actual=0
  out="$(bash "$ROOT/scripts/preflight_night_signal_site.sh" "$input" 2>&1)" || actual=$?
  [[ "$actual" -eq "$rc" && "$out" == *"$reason"* ]] || { echo "$out" >&2; exit 1; }
}
check 0 "stage=preflight_bound site_tree=$tree" "$tree"
check 2 "reason=missing_or_invalid_site_tree" ""
check 2 "reason=missing_or_invalid_site_tree" "not-a-tree"
check 3 "reason=site_tree_mismatch" "$blob"
check 3 "reason=site_tree_mismatch" "$(git rev-parse HEAD^{tree})"
printf 'uncommitted edit\n' >> site/index.html
check 4 "reason=site_worktree_dirty" "$tree"
git checkout -q -- site/index.html
touch site/not-approved.html
check 4 "reason=site_worktree_dirty" "$tree"
printf '7 preflight cases passed\n'
