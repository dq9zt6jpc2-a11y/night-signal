"""Require authenticated Actions metadata before unpacking a late review."""
from __future__ import annotations

import argparse
import json
import re
import subprocess

from night_signal_late_first_publication import issue_day


def validate_run(run: dict, issue: str, run_id: str, repository: str) -> str:
    issue_day(issue)
    if not re.fullmatch(r"[1-9][0-9]*", run_id):
        raise ValueError("invalid independent producer run")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
        raise ValueError("invalid repository")
    title = run.get("display_title")
    matching_title = (title in {f"Independent editor trial {issue}",
                               f"Independent editor watchdog probe {issue}"}
                      or isinstance(title, str) and re.fullmatch(
                          rf"Independent editor quality repair {issue} [1-9][0-9]*", title))
    if (str(run.get("id")) != run_id
            or run.get("path") != ".github/workflows/independent-editor-trial.yml"
            or run.get("event") != "workflow_dispatch" or run.get("head_branch") != "main"
            or run.get("status") != "completed" or run.get("conclusion") != "success"
            or (run.get("head_repository") or {}).get("full_name") != repository
            or (run.get("repository") or {}).get("full_name") != repository
            or not matching_title):
        raise ValueError("not a successful trusted independent producer for this edition")
    head = run.get("head_sha")
    if not isinstance(head, str) or not re.fullmatch(r"[a-f0-9]{40}", head):
        raise ValueError("independent producer revision missing")
    return head


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("issue")
    p.add_argument("run_id")
    p.add_argument("repository")
    a = p.parse_args()
    # Deliberately no flag to accept user-supplied local run metadata. The
    # provenance comes only from the authenticated repository Actions API.
    issue_day(a.issue)
    if not re.fullmatch(r"[1-9][0-9]*", a.run_id) or not re.fullmatch(
            r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", a.repository):
        p.error("invalid repository or run identifier")
    raw = subprocess.check_output(["gh", "api", f"repos/{a.repository}/actions/runs/{a.run_id}"])
    head = validate_run(json.loads(raw), a.issue, a.run_id, a.repository)
    subprocess.run(["git", "merge-base", "--is-ancestor", head, "HEAD"], check=True)
    print(head)


if __name__ == "__main__":
    main()
