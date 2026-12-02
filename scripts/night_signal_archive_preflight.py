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


def preflight(repo, commit, issue, patch, output, *, render=False, supplements=()):
    repo, patch, output = repo.resolve(), patch.resolve(), output.resolve()
    if not re.fullmatch(r"[a-f0-9]{40}", commit) or not re.fullmatch(r"20\d{2}-\d{2}-\d{2}", issue):
        raise ValueError("require full trusted commit and exact issue date")
    run(repo,"git","merge-base","--is-ancestor",commit,"HEAD")
    change = load(patch)
    published=[r for r in change["changes"] if r.get("previous_decision")=="publish"]
    if change.get("issue_date") != issue or any(r.get("previous_decision") not in ("pending_validation","publish") for r in change["changes"]):
        raise ValueError("archive correction target invalid")
    if published and (change.get("manual_published_defect_replay") is not True or any(
            r.get("decision") not in ("wrong_entity_or_category","background_or_navigation","duplicate_previous_event","duplicate_current_issue_event","no_material_update")
            or not r.get("previous_title") for r in published)):
        raise ValueError("archive pending correction may not replace published articles")
    if len(set(supplements))!=len(supplements) or any(not re.fullmatch(r"[a-z0-9-]+",s) for s in supplements):
        raise ValueError("invalid or duplicate historical supplement")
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
            if published:
                # Manual explicit published defect replay is still checked
                # against exact original cards and pending identities.
                from night_signal_frozen_operator_replay import verify_changes
                verify_changes(base,load(state/"issue.json"),change)
            for supplement in supplements:
                spec=repo/"archive-recovery"/"supplements"/issue/(supplement+".json")
                capture=repo/"archive-recovery"/"source-captures"/issue/supplement
                source_request=repo/"archive-source-requests"/issue/(supplement+".json")
                run(work,sys.executable,str(repo/"scripts"/"night_signal_archive_supplement.py"),
                    issue,str(spec),str(capture),str(source_request))
            after=load(state/"issue.json")
            if published:
                expected={r["previous_title"] for r in published}
                protected=dict(base,cards=[c for c in base["cards"] if c["title"] not in expected])
                result=unchanged_articles(protected,after)
                result["previous_cards"]=len(base["cards"])
                result["explicit_published_defects"]=len(published)
            else:
                result=unchanged_articles(base,after)
            output.mkdir(parents=True)
            for name in ("issue.json","plus_review_receipt.json"):
                shutil.copy2(state/name,output/name)
            shutil.copy2(review,output/"editor_review.json")
            if supplements:
                for name in ("evidence.json","archive_source_supplement_receipt.json"):
                    shutil.copy2(state/name,output/name)
                result["historical_source_supplements"]=list(supplements)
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
    p.add_argument("--supplement",action="append",default=[])
    a=p.parse_args()
    preflight(a.repo,a.source_commit,a.issue_date,a.patch,a.output,render=a.render,supplements=a.supplement)
