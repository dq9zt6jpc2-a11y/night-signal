#!/usr/bin/env bash
# Recover the most advanced sealed checkpoint before editorial replay.
set -euo pipefail
audit="${1:?Missing operational audit}"
out="${2:?Missing output file}"
issue_date="$(jq -er '.issue_date | select(test("^20[0-9]{2}-[0-9]{2}-[0-9]{2}$"))' "$audit")"
today="$(TZ=Asia/Tokyo date +%F)"
now="$(TZ=Asia/Tokyo date +%H%M)"
same_day=true
if [[ "$issue_date" != "$today" ]]; then
  same_day=false
  [[ "$now" < "0500" && "$issue_date" == "$(TZ=Asia/Tokyo date -d yesterday +%F)" ]] || exit 0
fi
# Never replace a newer committed issue.
if [[ -f .night-signal-issue-date && "$issue_date" < "$(<.night-signal-issue-date)" ]]; then exit 0; fi
published="$(jq -r '.published' "$audit")"
complete="$(jq -r '.edition_complete' "$audit")"
if [[ "$published" == true && "$complete" == true ]]; then exit 0; fi
mark_handled() { echo "handled=true" >> "$out"; }
list_runs() {
  gh run list --workflow "$1" --branch main --created ">=${issue_date}T00:00:00+09:00" --limit 100 \
    --json databaseId,displayTitle,status,conclusion,event,headSha
}
publications="$(list_runs cloud-review-publish.yml)"
pages="$(list_runs pages.yml)"
# Only a verified publisher may ignore its own still-running workflow.
# The scheduled watchdog always sees the unfiltered list and cannot race it.
if jq -e 'length >= 100' <<< "$publications" >/dev/null; then
  mark_handled
  exit 0
fi
current_publication="${CURRENT_VERIFIED_PUBLICATION_ID:-}"
if [[ "$current_publication" =~ ^[0-9]+$ && "$published" == true && "$complete" != true ]] &&
   [[ "$(jq -r '.verified_publication_run_id // ""' "$audit")" == "$current_publication" ]]; then
  publications="$(jq -c --arg id "$current_publication" '[.[] | select((.databaseId|tostring) != $id)]' <<< "$publications")"
fi
if jq -e 'length >= 100 or any(.[]; .status != "completed")' <<< "$publications" >/dev/null ||
   jq -e 'length >= 100 or any(.[]; .status != "completed")' <<< "$pages" >/dev/null; then
  mark_handled
  echo "A release is already running or the run history is truncated."
  exit 0
fi
# A localized quality rejection can use one repair of the bound review.
failure="$(jq -r '.scoped_repair_run_id // ""' "$audit")"
if [[ "$published" != true && "$failure" =~ ^[0-9]+$ &&
      "${FREE_AI_VERIFIED:-}" == true && "${AUTO_PUBLISH_ENABLED:-}" == true ]]; then
  editors="$(list_runs independent-editor-trial.yml)"
  if jq -e 'length >= 100 or any(.[]; .status != "completed")' <<< "$editors" >/dev/null; then
    mark_handled
    exit 0
  fi
  repair_title="Independent editor quality repair $issue_date $failure"
  # One scoped editing run per issue, even if the later publisher fails again.
  repair_prefix="Independent editor quality repair $issue_date "
  if jq -e --arg prefix "$repair_prefix" --arg title "$repair_title"     'any(.[]; (.displayTitle | startswith($prefix)) and .displayTitle != $title)' <<< "$editors" >/dev/null; then
    mark_handled
    exit 0
  fi
  if jq -e --arg title "$repair_title" 'any(.[]; .displayTitle == $title)' <<< "$editors" >/dev/null; then
    # If a valid repaired review was produced but the handoff was lost, reuse it.
    repaired="$(jq -r --arg title "$repair_title" '[.[] | select(.displayTitle == $title and .conclusion == "success")] | first | .databaseId // empty' <<< "$editors")"
    mark_handled
    if [[ "$repaired" =~ ^[0-9]+$ ]]; then
      release_title="Publish reviewed NIGHT SIGNAL $issue_date recovery independent $repaired"
      if ! jq -e --arg title "$release_title" 'any(.[]; .displayTitle == $title)' <<< "$publications" >/dev/null; then
        gh workflow run cloud-review-publish.yml --ref main -f "issue_date=$issue_date" -f "independent_run_id=$repaired" -f recovery_attempt=1
      fi
    fi
    exit 0
  fi
  source_id="$(jq -r '.scoped_repair_editor_id // ""' "$audit")"
  if [[ "$source_id" =~ ^[0-9]+$ ]] &&
     jq -e --arg id "$source_id" 'any(.[]; (.databaseId|tostring) == $id and .conclusion == "success")' <<< "$editors" >/dev/null; then
    mark_handled
    gh workflow run independent-editor-trial.yml --ref main -f "issue_date=$issue_date" -f "resume_run_id=$source_id" -f quality_repair=true -f "repair_failure_run_id=$failure"
    exit 0
  fi
fi
# A known independent editorial failure must not fall through to replay of
# the same probe. Supported scoped corrections are handled above.
if [[ "$published" != true &&
      "$(jq -r '.independent_review_quality_failed // false' "$audit")" == true ]]; then
  mark_handled
  echo "Independent review needs a scoped editorial correction; refusing unchanged replay."
  exit 0
fi
# An incomplete reader-visible edition still requires bounded completion.
# Resume only the exact published independent artifact; never recollect.
if [[ "$published" == true && "$complete" != true &&
      "${FREE_AI_VERIFIED:-}" == true && "${AUTO_PUBLISH_ENABLED:-}" == true &&
      -f "state/$issue_date/issue.json" ]]; then
  editors="$(list_runs independent-editor-trial.yml)"
  if jq -e 'length >= 100 or any(.[]; .status != "completed")' <<< "$editors" >/dev/null; then
    mark_handled
    exit 0
  fi
  title="Independent editor supplement $issue_date"
  previous="$(jq -r --arg title "$title" '[.[] | select(.displayTitle == $title)] | length' <<< "$editors")"
  source="$(jq -r '.published_independent_run_id // ""' "$audit")"
  if [[ "$(jq -r '.operator_corrected // false' "$audit")" == true && ! "$source" =~ ^[0-9]+$ ]]; then
    mark_handled
    exit 0
  fi
  # Every further supplement requires actual reader-visible progress, not a
  # fixed event/run quota. The trial separately enforces actual resource and
  # time reservations. A failed or non-progressing run stops the chain.
  latest="$(jq -r --arg title "$title" '[.[] | select(.displayTitle == $title)] | sort_by(.databaseId) | last | .databaseId // empty' <<< "$editors")"
  # A completed newer supplement may have lost its publisher dispatch, even
  # after midnight or after reaching the inference cap. Recover only the newest
  # successful run, once; never dispatch another inference or an older artifact.
  if [[ "$source" =~ ^[0-9]+$ && "$latest" =~ ^[0-9]+$ ]] &&
     jq -en --arg latest "$latest" --arg source "$source" '($latest|tonumber) > ($source|tonumber)' >/dev/null &&
     jq -e --arg id "$latest" 'any(.[]; (.databaseId|tostring) == $id and .conclusion == "success")' <<< "$editors" >/dev/null; then
    mark_handled
    # A successful producer can have already dispatched or explicitly
    # acknowledged a retained edition. Either is a terminal handoff, not a
    # lost publisher request. Unknown job state also fails closed.
    if ! jobs="$(gh api "repos/${GH_REPO:-$GITHUB_REPOSITORY}/actions/runs/$latest/jobs?per_page=100")"; then
      echo "Could not verify the supplemental handoff; refusing a duplicate dispatch."
      exit 0
    fi
    if ! jq -e '.total_count | type == "number" and . < 100' <<< "$jobs" >/dev/null; then
      echo "Supplemental handoff job list is incomplete; refusing a duplicate dispatch."
      exit 0
    fi
    if jq -e 'any(.jobs[]; .name == "publish_review" and .conclusion == "success"
          and any(.steps[]?; .conclusion == "success" and
              (.name == "Acknowledge a retained edition without dispatching" or
               .name == "Dispatch validated publication directly")))' <<< "$jobs" >/dev/null; then
      # No-op is terminal unless this exact issue/attempt carries a real 429.
      # A second supplement consumes the entire exception, even if also throttled.
      if [[ "$previous" == 1 && ( "$same_day" == true && "$now" < "2045" ||
              "$same_day" != true && "$now" < "0430" ) ]] &&
         jq -e 'any(.jobs[]; .name == "publish_review" and .conclusion == "success"
             and any(.steps[]?; .name == "Acknowledge a retained edition without dispatching"
             and .conclusion == "success"))' <<< "$jobs" >/dev/null; then
        marker_dir="$(mktemp -d)"
        if gh run download "$latest" --name independent-editor-supplement-backoff --dir "$marker_dir" >/dev/null 2>&1; then
          sha="$(sha256sum "state/$issue_date/issue.json" | cut -d' ' -f1)"
          if retry_at="$(jq -er --arg date "$issue_date" --arg run "$latest" --arg sha "$sha" '
             select(.contract == "night-signal-bound-supplement-backoff-v1" and
               .status == 429 and .issue_date == $date and .run_id == $run and .base_issue_sha256 == $sha)
             | .retry_at | select(type == "number" and . > 0 and . < 4102444800 and . == floor)
             ' "$marker_dir/supplement-backoff.json")"; then
            rm -rf -- "$marker_dir"
            if (( $(date +%s) >= retry_at )); then
              echo "Provider cooldown elapsed; resuming the exact saved supplement once."
              gh workflow run independent-editor-trial.yml --ref main -f "issue_date=$issue_date" -f "resume_run_id=$latest" -f supplement=true
              exit 0
            fi
            echo "Provider Retry-After has not elapsed; no new inference."
            exit 0
          fi
        fi
        rm -rf -- "$marker_dir"
      fi
      echo "The newest supplement has a completed handoff disposition; no duplicate dispatch."
      exit 0
    fi
    recovery_title="Publish reviewed NIGHT SIGNAL $issue_date recovery independent $latest"
    if ! jq -e --arg title "$recovery_title" 'any(.[]; .displayTitle == $title)' <<< "$publications" >/dev/null; then
      gh workflow run cloud-review-publish.yml --ref main -f "issue_date=$issue_date" -f "independent_run_id=$latest" -f recovery_attempt=1
    fi
    exit 0
  fi
  if [[ ( "$same_day" != true || "$now" < "2045" ) && "$source" =~ ^[0-9]+$ &&
        ( "$previous" == 0 || "$source" == "$latest" ) ]] &&
     jq -e --arg id "$source" 'any(.[]; (.databaseId|tostring) == $id and .conclusion == "success")' <<< "$editors" >/dev/null; then
    mark_handled
    gh workflow run independent-editor-trial.yml --ref main -f "issue_date=$issue_date" -f "resume_run_id=$source" -f supplement=true
    exit 0
  fi
  # When the source is known, the exact newest-run decision above is final.
  # Legacy fallback below is only for a missing provenance receipt.
  if [[ "$source" =~ ^[0-9]+$ ]]; then
    mark_handled
    exit 0
  fi
fi
# Other recovery routes keep their existing same-day budgets.
[[ "$same_day" == true ]] || { echo "Overnight: leave missing drafts to the sealed replay gate."; exit 0; }
# A committed site must be redeployed, not collected or reviewed again.
if [[ "$published" != true && -f .night-signal-issue-date &&
      "$(<.night-signal-issue-date)" == "$issue_date" &&
      -f "state/$issue_date/issue.json" &&
      -f "state/$issue_date/plus_review_receipt.json" &&
      -f "site/$issue_date/index.html" ]]; then
  mark_handled
  [[ "$now" < "2210" ]] || { echo "No remaining Pages recovery budget."; exit 0; }
  tree="$(git rev-parse HEAD:site)"
  git fetch origin main
  [[ "$(git rev-parse FETCH_HEAD:site)" == "$tree" ]] || { echo "Site changed; wait for fresh checkout."; exit 0; }
  request_id="watchdog-$issue_date-$tree"
  title="Publish NIGHT SIGNAL $issue_date $request_id"
  if jq -e --arg title "$title" 'any(.[]; .displayTitle == $title)' <<< "$pages" >/dev/null; then
    echo "The one committed-tree Pages recovery was already attempted."
    exit 0
  fi
  # Even a completed Actions failure can leave an accepted deployment in flight.
  # Refuse ambiguous/queued previous requests for this exact committed tree.
  source "$(dirname "${BASH_SOURCE[0]}")/pages_retry_gate.sh"
  while IFS=$'\t' read -r prior_run prior_sha; do
    [[ -n "$prior_run" ]] || continue
    [[ "$prior_run" =~ ^[0-9]+$ && "$prior_sha" =~ ^[a-f0-9]{40}$ ]] || exit 0
    prior_tree="$(git rev-parse "$prior_sha:site")" || exit 0
    [[ "$prior_tree" == "$tree" ]] || continue
    if ! pages_retry_is_safe "$prior_run"; then
      echo "Previous same-tree Pages request is not conclusively safe to retry."
      exit 0
    fi
  done < <(jq -r '.[] | [.databaseId // "", .headSha // ""] | @tsv' <<< "$pages")
  gh workflow run pages.yml --ref main -f "issue_date=$issue_date" \
    -f deploy_edited_final_evidence=true -f "expected_site_tree=$tree" -f "request_id=$request_id"
  exit 0
fi
# Reuse a successful independent review if the publisher dispatch was lost.
[[ "$now" < "2130" ]] || exit 0
if [[ "${FREE_AI_VERIFIED:-}" != true || "${AUTO_PUBLISH_ENABLED:-}" != true ]]; then exit 0; fi
editors="$(list_runs independent-editor-trial.yml)"
if jq -e 'length >= 100 or any(.[]; .status != "completed")' <<< "$editors" >/dev/null; then
  mark_handled
  echo "Editor active or history truncated."
  exit 0
fi
probe="Independent editor watchdog probe $issue_date"
supplement="Independent editor supplement $issue_date"
if [[ "$published" == true ]]; then
  mark_handled
  # A completed supplement is more valuable than a new inference request.
  # If its direct publish dispatch was lost, retry this exact review only once.
  supplemented="$(jq -r --arg title "$supplement" '[.[] | select(.displayTitle == $title and .conclusion == "success")] | first | .databaseId // empty' <<< "$editors")"
  if [[ "$supplemented" =~ ^[0-9]+$ ]]; then
    # The currently published supplement is not a lost handoff. In
    # particular, do not republish it when the continuation cap was reached.
    if [[ "$supplemented" == "$(jq -r '.published_independent_run_id // ""' "$audit")" ]]; then
      echo "Latest supplement is already reader-visible; no lost handoff."
      exit 0
    fi
    recovery_title="Publish reviewed NIGHT SIGNAL $issue_date recovery independent $supplemented"
    if jq -e --arg title "$recovery_title" 'any(.[]; .displayTitle == $title)' <<< "$publications" >/dev/null; then
      echo "This supplement already received its bounded publication recovery."
      exit 0
    fi
    gh workflow run cloud-review-publish.yml --ref main -f "issue_date=$issue_date" \
      -f "independent_run_id=$supplemented" -f recovery_attempt=1
    exit 0
  fi
  [[ "$same_day" == true && "$now" < "2045" ]] || { echo "No remaining supplement budget."; exit 0; }
  if jq -e --arg title "$supplement" 'any(.[]; .displayTitle == $title)' <<< "$editors" >/dev/null; then
    echo "Bounded supplement already attempted."
    exit 0
  fi
  run_id="$(jq -r --arg title "$probe" '[.[] | select(.displayTitle == $title and .conclusion == "success")] | first | .databaseId // empty' <<< "$editors")"
  [[ "$run_id" =~ ^[0-9]+$ ]] || { echo "No validated independent checkpoint for pending events."; exit 0; }
  gh workflow run independent-editor-trial.yml --ref main -f "issue_date=$issue_date" \
    -f "resume_run_id=$run_id" -f supplement=true
  exit 0
fi
run_id="$(jq -r --arg probe "$probe" --arg supplement "$supplement" '[.[] | select((.displayTitle == $probe or .displayTitle == $supplement) and .conclusion == "success")] | first | .databaseId // empty' <<< "$editors")"
if [[ "$run_id" =~ ^[0-9]+$ ]]; then
  mark_handled
  title="Publish reviewed NIGHT SIGNAL $issue_date"
  count="$(jq -r --arg title "$title" '[.[] | select(.displayTitle == $title or (.displayTitle | startswith($title + " recovery independent ")))] | length' <<< "$publications")"
  [[ "$count" -lt 2 ]] || { echo "Bounded reviewed-publication retry exhausted."; exit 0; }
  gh workflow run cloud-review-publish.yml --ref main -f "issue_date=$issue_date" \
    -f "independent_run_id=$run_id" -f recovery_attempt=1
fi
