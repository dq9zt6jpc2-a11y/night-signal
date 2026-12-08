#!/usr/bin/env bash
# Validates the release identity before any artifact or remote Pages operation.
set -euo pipefail
expected="${1:-}"
if [[ ! "$expected" =~ ^[0-9a-f]{40}$ ]]; then
  echo "stage=preflight_not_sent reason=missing_or_invalid_site_tree" >&2
  exit 2
fi
if ! actual="$(git rev-parse --verify HEAD:site)" ||
   [[ "$(git cat-file -t "$actual")" != "tree" || "$actual" != "$expected" ]]; then
  echo "stage=preflight_not_sent reason=site_tree_mismatch" >&2
  exit 3
fi
if ! git diff --quiet HEAD -- site || [[ -n "$(git ls-files --others --exclude-standard -- site)" ]]; then
  echo "stage=preflight_not_sent reason=site_worktree_dirty" >&2
  exit 4
fi
printf 'stage=preflight_bound site_tree=%s\n' "$actual"
