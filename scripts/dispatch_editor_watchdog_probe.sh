#!/usr/bin/env bash
set -euo pipefail
audit="${1:?Missing operational audit}"
requested="$(jq -er .issue_date "$audit")"
mode=()
if [[ "$requested" != "$(TZ=Asia/Tokyo date +%F)" ]]; then
  mode=(--saved-only)
  [[ -f .night-signal-issue-date && "$requested" > "$(<.night-signal-issue-date)" ]] || exit 0
fi
decision="$(python3 scripts/night_signal_editor_recovery_decision.py "$audit" "${mode[@]}")"
eligible() { jq -e '.reason == "eligible_for_independent_editor" or .reason == "eligible_for_late_recovery"' >/dev/null; }
if ! eligible <<< "$decision"; then
  exit 0
fi

issue_date="$(jq -er .issue_date <<< "$decision")"
title="Independent editor watchdog probe $issue_date"
runs="$(gh run list --workflow independent-editor-trial.yml --branch main \
  --created ">=${issue_date}T00:00:00+09:00" --limit 100 --json displayTitle,status,conclusion,databaseId,headSha)"
if jq -e --arg title "$title" \
  'length >= 100 or any(.[]; .status != "completed")' <<< "$runs" > /dev/null; then
  echo "An editor run is active, this issue was already probed, or the run query may be truncated."
  exit 0
fi

dispatch_args=(-f "issue_date=$issue_date" -f watchdog_probe=true)
finalization_only=false
previous="$(jq --arg title "$title" '[.[] | select(.displayTitle == $title)]' <<< "$runs")"
# A queued preflight rejection consumed no editorial attempt. Permit one
# corrected handoff only when both model usage and generation were skipped.
if jq -e 'length == 3 and all(.[]; .conclusion == "failure")' <<< "$previous" >/dev/null; then
  rejected="$(jq -er 'max_by(.databaseId).databaseId' <<< "$previous")"
  rejected_head="$(jq -er 'max_by(.databaseId).headSha' <<< "$previous")"
  [[ "$rejected" =~ ^[0-9]+$ && "$rejected_head" =~ ^[a-f0-9]{40}$ ]] || exit 0
  git merge-base --is-ancestor "$rejected_head" HEAD || exit 0
  [[ "$(git rev-parse "$rejected_head:scripts/night_signal_independent_editor.py")" != "$(git rev-parse HEAD:scripts/night_signal_independent_editor.py)" ]] || exit 0
  gh api "repos/${GITHUB_REPOSITORY:?}/actions/runs/$rejected/jobs" | jq -e '
    .total_count == (.jobs|length) and
    ([.jobs[].steps[]? | select(.conclusion=="failure") | .name] == ["Verify an explicitly requested saved-collision recovery"]) and
    ([.jobs[].steps[]? | select(.name=="Generate and validate the independent review") | .conclusion] == ["skipped"]) and
    ([.jobs[].steps[]? | select(.name=="Reconcile actual previous inference usage before reserving more") | .conclusion] == ["skipped"])' >/dev/null || exit 0
  previous="$(jq --arg id "$rejected" '[.[] | select((.databaseId|tostring)!=$id)]' <<< "$previous")"
fi
if jq -e 'length == 2 and all(.[]; .conclusion == "failure") and ([.[].headSha] | unique | length == 1)' <<< "$previous" >/dev/null; then
  # A changed validator may recover any sealed draft that passes the full
  # offline importer. Never classify eligibility by a past error string.
  # A third executed probe prevents any further dispatches.
  latest="$(jq -c 'max_by(.databaseId)' <<< "$previous")"
  run_id="$(jq -er '.databaseId' <<< "$latest")"
  old_head="$(jq -er '.headSha' <<< "$latest")"
  [[ "$run_id" =~ ^[0-9]+$ && "$old_head" =~ ^[a-f0-9]{40}$ ]] || exit 0
  git merge-base --is-ancestor "$old_head" HEAD || exit 0
  if git diff --quiet "$old_head" HEAD -- scripts/night_signal_{independent_editor,plus_editor,core,reader_events,claim_boundaries,reader_claim_binding_v1,event_contract}.py; then
    exit 0
  else
    [[ $? == 1 ]] || exit 0
  fi
  repo="${GITHUB_REPOSITORY:?Missing repository}"
  artifacts="$(gh api "repos/$repo/actions/runs/$run_id/artifacts")"
  jq -e 'any(.artifacts[]; .name == "independent-editor-trial" and (.expired | not))' <<< "$artifacts" >/dev/null || exit 0
  marker_dir="$(mktemp -d)"
  if ! gh run download "$run_id" --name independent-editor-trial --dir "$marker_dir"; then
    rm -rf -- "$marker_dir"
    exit 0
  fi
  if ! python3 scripts/night_signal_review_artifact.py "$issue_date" --restore-only --state-root "$marker_dir/restored" ||
     ! python3 scripts/night_signal_replay_gate.py "$marker_dir" "$issue_date" "$run_id" "$marker_dir/restored"; then
    echo "Saved editorial decisions did not pass isolated replay. Dispatch suppressed."
    rm -rf -- "$marker_dir"
    exit 0
  fi
  rm -rf -- "$marker_dir"
  finalization_only=true
  dispatch_args+=(-f "resume_run_id=$run_id" -f finalization_only=true)
elif (( ${#mode[@]} )); then
  exit 0  # Never start fresh work, retry a provider, or spend inference overnight.
elif [[ "$previous" != '[]' ]]; then
  # Only a first attempt explicitly deferred by the provider can be resumed here.
  run_id="$(jq -r 'if length == 1 and .[0].conclusion == "failure" then .[0].databaseId else empty end' <<< "$previous")"
  [[ "$run_id" =~ ^[0-9]+$ ]] || exit 0
  repo="${GITHUB_REPOSITORY:?Missing repository}"
  artifacts="$(gh api "repos/$repo/actions/runs/$run_id/artifacts")"
  jq -e 'any(.artifacts[]; .name == "independent-editor-backoff" and (.expired | not))' <<< "$artifacts" >/dev/null || exit 0
  marker_dir="$(mktemp -d)"
  gh run download "$run_id" --name independent-editor-backoff --dir "$marker_dir"
  retry_at="$(jq -er 'select(.status == 429) | .retry_at | select(type == "number" and . == floor)' "$marker_dir/provider_backoff.json")"
  (( $(date +%s) >= retry_at )) || exit 0
  dispatch_args+=(-f "resume_run_id=$run_id")
fi

fresh_audit="$(mktemp)"
trap 'unlink "$fresh_audit"' EXIT
python3 scripts/night_signal_operational_audit.py "$issue_date" --report-only > "$fresh_audit"
decision="$(python3 scripts/night_signal_editor_recovery_decision.py "$fresh_audit" "${mode[@]}")"
[[ "$(jq -er .issue_date <<< "$decision")" == "$issue_date" ]] || exit 0
if eligible <<< "$decision"; then
  [[ "$finalization_only" == true || "$issue_date" == "$(TZ=Asia/Tokyo date +%F)" ]] || exit 0
  if [[ "$finalization_only" == true ]]; then
    # Refuse a changed main or ledger. The queued trial also rechecks its
    # ordinary owner/deadline eligibility and has a hard no-inference mode.
    git fetch origin main
    [[ "$(git rev-parse HEAD)" == "$(git rev-parse FETCH_HEAD)" ]] || exit 0
    fresh_runs="$(gh run list --workflow independent-editor-trial.yml --branch main \
      --created ">=${issue_date}T00:00:00+09:00" --limit 100 --json displayTitle,status,conclusion,databaseId,headSha)"
    [[ "$(jq -cS 'sort_by(.databaseId)' <<< "$fresh_runs")" == "$(jq -cS 'sort_by(.databaseId)' <<< "$runs")" ]] || exit 0
  fi
  # The watchdog is serialized. Do not repeat a failed dispatch here, since the
  # server may have accepted the first request before the response was lost.
  gh workflow run independent-editor-trial.yml --ref main \
    "${dispatch_args[@]}"
fi
