#!/usr/bin/env bash
# This check runs inside the serialized Pages workflow before any service POST.
set -euo pipefail
issue="${ISSUE_DATE:?}"
tree="${EXPECTED_SITE_TREE:?}"
current_id="${GITHUB_RUN_ID:?}"
[[ "$issue" =~ ^20[0-9]{2}-[0-9]{2}-[0-9]{2}$ && "$tree" =~ ^[a-f0-9]{40}$ && "$current_id" =~ ^[1-9][0-9]*$ ]]
source "$(dirname "${BASH_SOURCE[0]}")/pages_retry_gate.sh"

inventory="$(gh api -X GET "repos/${GITHUB_REPOSITORY:?}/actions/workflows/pages.yml/runs" \
  -f branch=main -f event=workflow_dispatch -f "created=>=${issue}T00:00:00+09:00" -f per_page=100)"
prior_rows="$(jq -er --argjson id "$current_id" '
  .workflow_runs as $rows |
  select(.total_count == ($rows | length) and .total_count < 100) |
  select(all($rows[]; (.id | type == "number") and (.run_attempt | type == "number") and
     (.head_sha | test("^[a-f0-9]{40}$")) and (.status | type == "string"))) |
  select(any($rows[]; .id == $id)) |
  $rows | map(select(.id != $id)) | sort_by(.id) | reverse |
  map([.id,.head_sha,.status,.run_attempt] | @tsv) | join("\n")
' <<< "$inventory")"
# The Actions lock is exclusive but does not guarantee dispatch order. Pending
# first attempts have not submitted a deployment. A queued rerun can have.
if [[ "${GITHUB_RUN_ATTEMPT:?}" -gt 1 ]]; then
  endpoint="repos/${GITHUB_REPOSITORY:?}/pages/deployments/${GITHUB_SHA:?}"
  status="$(gh api "$endpoint" --jq .status)"
  case "$status" in
    succeed) echo verify; exit 0 ;;
    deployment_failed|deployment_content_failed|deployment_cancelled|deployment_lost|deployment_perms_error) ;;
    *) echo "Prior attempt is not conclusively terminal for $tree." >&2; exit 1 ;;
  esac
fi
while IFS=$'\t' read -r run_id sha run_status run_attempt; do
  [[ -n "$run_id" ]] || continue
  prior_tree="$(git rev-parse "$sha:site")"
  [[ "$prior_tree" == "$tree" ]] || continue
  if [[ "$run_attempt" == 1 && "$run_status" =~ ^(queued|pending)$ ]]; then continue; fi
  case "$(pages_recovery_route "$run_id")" in
    reader) echo verify; exit 0 ;;
    retry) ;;
    *) echo "Prior same-tree Pages deployment is unresolved ($run_id)." >&2; exit 1 ;;
  esac
done <<< "$prior_rows"
echo deploy
