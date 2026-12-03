#!/usr/bin/env bash
set -euo pipefail

issue_date="${1:?Missing issue date}"
phase="${2:?Missing dispatch phase}"
[[ "$issue_date" =~ ^20[0-9]{2}-[0-9]{2}-[0-9]{2}$ && "$phase" =~ ^(first|retry)$ ]] || exit 1
site_tree="$(git rev-parse HEAD:site)"
[[ "$site_tree" =~ ^[a-f0-9]{40}$ ]] || exit 1
# Tree+phase is stable across trusted publisher retries. The caller must
# independently confirm a terminal failure before choosing the retry phase.
request_id="review-$site_tree-$phase"
title="Publish NIGHT SIGNAL $issue_date $request_id"
read_run_id() {
    local runs matches
    runs="$(gh run list --workflow pages.yml --branch main --event workflow_dispatch \
        --created ">=${issue_date}T00:00:00+09:00" --limit 100 --json databaseId,displayTitle)" || return 1
    jq -e 'type=="array" and length<100' <<< "$runs" >/dev/null || return 1
    matches="$(jq -r --arg title "$title" '.[] | select(.displayTitle == $title) | .databaseId' <<< "$runs")" || return 1
    if [[ -n "$matches" && ! "$matches" =~ ^[0-9]+$ ]]; then
        echo "Multiple or invalid Pages runs claim $request_id." >&2
        return 1
    fi
    printf '%s' "$matches"
}
# A known request is always reused, including on rerun or lost handoff.
# An unreadable/ambiguous inventory is not evidence that this is a first send.
if ! existing="$(read_run_id)"; then
    echo "Cannot safely establish Pages request history for $request_id." >&2
    exit 1
fi
if [[ -n "$existing" ]]; then
    printf '%s\n' "$existing"
    exit 0
fi

# A failed response does not establish that GitHub rejected the dispatch.
# Reconcile the exact key and never dispatch twice from this invocation.
if ! gh workflow run pages.yml --ref main \
    -f "issue_date=$issue_date" \
    -f deploy_edited_final_evidence=true \
    -f "request_id=$request_id" \
    -f "expected_site_tree=$site_tree" >&2; then
  echo "Dispatch result uncertain for $request_id; checking for the run." >&2
fi

for attempt in $(seq 1 24); do
  if existing="$(read_run_id)" && [[ -n "$existing" ]]; then
    printf '%s\n' "$existing"
    exit 0
  fi
  sleep 5
done

echo "No Pages run observed for $request_id." >&2
exit 1
