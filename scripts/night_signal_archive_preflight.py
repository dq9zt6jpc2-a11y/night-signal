#!/usr/bin/env python3
"""Deterministic historical correction preflight in an exact trusted Git snapshot.

This command does not publish, modify the primary checkout or change refs.
An explicit archive publication route must separately verify the dated public
pages without moving the latest issue marker.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def run(repo, *args):
    return subprocess.run(args, cwd=repo, check=True, text=True, stdout=subprocess.PIPE).stdout


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def unchanged_articles(before, after):
    if before["issue_date"] != after["issue_date"]:
        raise ValueError("archive issue date changed")
    cards = lambda issue: {json.dumps(c, ensure_ascii=False, sort_keys=True) for c in issue["cards"]}
    if not cards(before) <= cards(after):
        raise ValueError("historical correction removed or altered already published articles")
    old = {(r["request_id"],r["event_id"]) for r in before.get("pending_editorial_events",[])}
    new = {(r["request_id"],r["event_id"]) for r in after.get("pending_editorial_events",[])}
    if not new < old:
        raise ValueError("historical correction did not reduce pending work")
    return {"previous_pending": len(old), "remaining_pending": len(new),
            "previous_cards": len(cards(before)), "corrected_cards": len(cards(after))}


def preflight(repo, commit, issue, patch, output, *, render=False):
    repo, patch, output = repo.resolve(), patch.resolve(), output.resolve()
    if not re.fullmatch(r"[a-f0-9]{40}", commit) or not re.fullmatch(r"20\d{2}-\d{2}-\d{2}", issue):
        raise ValueError("require full trusted commit and exact issue date")
    run(repo,"git","merge-base","--is-ancestor",commit,"HEAD")
    change = load(patch)
    if change.get("issue_date") != issue or any(r.get("previous_decision") != "pending_validation" for r in change["changes"]):
        raise ValueError("archive pending correction may not replace published articles")
    if output.exists():
        raise ValueError("output already exists")
    with tempfile.TemporaryDirectory(prefix="ns-archive-preflight-") as tmp:
        work = Path(tmp)/"snapshot"
        run(repo,"git","worktree","add","--detach",str(work),commit)
        try:
            state = work/"state"/issue
            if (work/".night-signal-issue-date").read_text().strip()!=issue:
                raise ValueError("source commit is not an original published version of this issue")
            base = load(state/"issue.json")
            # The current strict operator-patch shape is applied to exact frozen
            # review bytes; the original full configuration and history remain.
            review = Path(tmp)/"corrected_review.json"
            run(work,sys.executable,str(repo/"scripts"/"night_signal_operator_correction.py"),
                str(state/"editor_review.json"),str(patch),str(review),issue)
            run(work,sys.executable,"scripts/night_signal_plus_editor.py",issue,
                "--apply-review",str(review))
            result = unchanged_articles(base,load(state/"issue.json"))
            output.mkdir(parents=True)
            for name in ("issue.json","plus_review_receipt.json"):
                shutil.copy2(state/name,output/name)
            shutil.copy2(review,output/"editor_review.json")
            if render:
                run(work,sys.executable,"scripts/night_signal_state.py","--generate-issue",str(state/"issue.json"))
                run(work,sys.executable,"scripts/sync_site.py",issue)
                run(work,sys.executable,"scripts/current_issue_audit.py",issue)
                run(work,sys.executable,"scripts/coverage_audit.py",issue)
                run(work,sys.executable,"scripts/quality_gate.py",issue)
                run(work,sys.executable,"scripts/night_signal_eval.py",issue,
                    "--output",str(state/"eval_report.json"))
                shutil.copytree(work/"site"/issue,output/"site")
                shutil.copy2(state/"eval_report.json",output/"eval_report.json")
            result["archive_render_verified"] = render
            result.update({"issue_date":issue,"source_commit":commit,
                           "reader_publication_verified":False,"production_changed":False})
            (output/"preflight.json").write_text(json.dumps(result,indent=2)+"\n")
            print(json.dumps(result))
        finally:
            run(repo,"git","worktree","remove","--force",str(work))


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("repo",type=Path);p.add_argument("source_commit")
    p.add_argument("issue_date");p.add_argument("patch",type=Path);p.add_argument("output",type=Path)
    p.add_argument("--render",action="store_true")
    a=p.parse_args()
    preflight(a.repo,a.source_commit,a.issue_date,a.patch,a.output,render=a.render)
