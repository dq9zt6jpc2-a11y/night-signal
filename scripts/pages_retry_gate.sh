#!/usr/bin/env bash
# A finished Actions job does not prove that the Pages service has stopped.
# Source this read-only helper before a recovery dispatch; never POST here.
pages_recovery_route() {
  local run_id="$1" result sha status steps
  [[ "$run_id" =~ ^[0-9]+$ ]] || return 1
  result="$(gh run view "$run_id" --json status,conclusion,headSha,jobs)" || return 1
  [[ "$(jq -r .status <<< "$result")" == completed ]] || return 1
  # Even a successful Actions run still needs the exact reader audit.
  if [[ "$(jq -r .conclusion <<< "$result")" == success ]]; then echo reader; return 0; fi
  [[ "$(jq -r .conclusion <<< "$result")" =~ ^(failure|cancelled|timed_out)$ ]] || return 1
  steps="$(jq -ce '[.jobs[].steps[] | select(.name == "Deploy to GitHub Pages" or .name == "Deploy manually with the GitHub Pages action") | .conclusion] | select(length == 2)' <<< "$result")" || return 1
  if jq -e 'all(.[]; . == "skipped")' <<< "$steps" >/dev/null; then echo retry; return 0; fi
  # A POST may have been accepted even if the Actions runner timed out.
  sha="$(jq -er '.headSha | select(test("^[a-f0-9]{40}$"))' <<< "$result")" || return 1
  [[ -n "${GITHUB_REPOSITORY:-}" ]] || return 1
  status="$(gh api "repos/$GITHUB_REPOSITORY/pages/deployments/$sha" --jq .status)" || return 1
  echo "Existing Pages request $sha for run $run_id: $status" >&2
  case "$status" in
    deployment_failed|deployment_content_failed|deployment_cancelled|deployment_lost|deployment_perms_error) echo retry ;;
    succeed) echo reader ;;
    *) echo wait ;;
  esac
}

pages_retry_is_safe() {
  [[ "$(pages_recovery_route "$1")" == retry ]]
}
