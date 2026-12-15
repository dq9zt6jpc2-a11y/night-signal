#!/usr/bin/env python3
"""Revalidate a correction in the exact published snapshot, never old production code."""
from __future__ import annotations
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from night_signal_operator_correction import corrected_review

NAMES = ("editor_review.json", "editor_packet.json", "evidence.json", "issue.json")

def verify_changes(before, after, patch):
    """Only explicitly reviewed old cards or pending IDs may change."""
    def cards(issue):
        return {json.dumps(c, ensure_ascii=False, sort_keys=True) for c in issue["cards"]}
    def pending(issue):
        return {(r["request_id"],r["event_id"]) for r in issue.get("pending_editorial_events",[])}
    if before["issue_date"] != after["issue_date"] or before["coverage_manifest"]["evidence_sha256"] != after["coverage_manifest"]["evidence_sha256"]:
        raise ValueError("frozen correction changed issue date or evidence")
    explicit = {r["previous_title"] for r in patch["changes"] if r["previous_decision"] == "publish"}
    if any(sum(c["title"] == t for c in before["cards"]) != 1 for t in explicit):
        raise ValueError("explicit published title is ambiguous or absent")
    expected = {json.dumps(c, ensure_ascii=False, sort_keys=True) for c in before["cards"] if c["title"] not in explicit}
    if not expected <= cards(after):
        raise ValueError("frozen correction changed an accepted card outside the explicit patch")
    for row in patch["changes"]:
        if row["previous_decision"] != "publish":
            continue
        if any(c["title"] == row["previous_title"] for c in after["cards"]):
            raise ValueError("explicitly corrected published title still present")
    allowed_new_titles = []
    for row in patch["changes"]:
        if row["decision"] != "publish":
            continue
        if row["previous_decision"] == "publish":
            allowed_new_titles.append(row["replacement_title"])
        else:
            allowed_new_titles.extend(item["title"] for item in row["replacement_items"])
    new_cards = [c for c in after["cards"]
                 if json.dumps(c, ensure_ascii=False, sort_keys=True) not in expected]
    if sorted(c["title"] for c in new_cards) != sorted(allowed_new_titles):
        raise ValueError("frozen correction must remove exactly the declared cards and add exactly the declared replacements; unrelated new card or declared replacement missing")
    old, new = pending(before), pending(after)
    automated = patch.get("automated_pending_recovery", False)
    if not isinstance(automated, bool):
        raise ValueError("invalid automated recovery flag")
    if automated:
        if any(r["previous_decision"] != "pending_validation" or
               r["decision"] == "pending_validation" for r in patch["changes"]):
            raise ValueError("automated recovery can only resolve originally pending candidates")
        if not cards(before) <= cards(after) or not new < old:
            raise ValueError("automated recovery must preserve every accepted card and strictly reduce pending")
    resolved = {(r["request_id"],r["event_id"]) for r in patch["changes"] if r["previous_decision"] == "pending_validation"}
    reopened = {(r["request_id"],r["event_id"]) for r in patch["changes"] if r["decision"] == "pending_validation"}
    if new != (old - resolved) | reopened:
        raise ValueError("pending ledger changed outside the explicit patch")

def replay(root, issue, patch_path):
    root = Path(root).resolve()
    patch = json.loads(Path(patch_path).read_text())
    commit = patch.get("source_commit", "")
    if not re.fullmatch(r"[a-f0-9]{40}", commit) or not re.fullmatch(r"20\d{2}-\d{2}-\d{2}", issue):
        raise ValueError("require exact trusted publication commit and issue date")
    if (root/".night-signal-issue-date").read_text().strip()!=issue:
        raise ValueError("not the presently committed issue")
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=root)
    git("merge-base","--is-ancestor",commit,"HEAD")
    state=root/"state"/issue
    # Exact byte equality binds the current issue and sealed packet after the
    # original restore. A different or newer issue is not eligible.
    if git("show",f"{commit}:.night-signal-issue-date").decode().strip()!=issue:
        raise ValueError("source commit is not a published issue snapshot")
    for name in NAMES:
        if (state/name).read_bytes()!=git("show",f"{commit}:state/{issue}/{name}"):
            raise ValueError("frozen base changed: "+name)
    # A later committed correction can have newer repository code than the
    # immutable packet creator. Keep the currently accepted review as the
    # patch base while using exact original validator/history when pinned.
    validator=patch.get("validator_commit",commit)
    if not re.fullmatch(r"[a-f0-9]{40}",validator):
        raise ValueError("invalid frozen validator commit")
    git("merge-base","--is-ancestor",validator,commit)
    if git("show",f"{validator}:.night-signal-issue-date").decode().strip()!=issue:
        raise ValueError("validator is not an original issue snapshot")
    for name in ("editor_packet.json","evidence.json"):
        if (state/name).read_bytes()!=git("show",f"{validator}:state/{issue}/{name}"):
            raise ValueError("validator commit does not bind the same immutable packet")
    before=json.loads((state/"issue.json").read_bytes())
    review=corrected_review((state/"editor_review.json").read_bytes(),patch,issue)
    with tempfile.TemporaryDirectory(prefix="ns-operator-replay-") as directory:
        work=Path(directory)/"snapshot"
        git("worktree","add","--detach",str(work),validator)
        try:
            target=Path(directory)/"review.json"
            target.write_text(json.dumps(review,ensure_ascii=False,indent=2)+"\n")
            subprocess.run([sys.executable,"scripts/night_signal_plus_editor.py",issue,"--apply-review",str(target)],cwd=work,check=True)
            generated=work/"state"/issue
            after=json.loads((generated/"issue.json").read_bytes())
            verify_changes(before,after,patch)
            # No old source or site files installed; current publisher still
            # performs all rendering, quality and reader-side gates.
            for name in ("issue.json","plus_review_receipt.json"):
                shutil.copyfile(generated/name,state/name)
            shutil.copyfile(target,state/"editor_review.json")
        finally:
            git("worktree","remove","--force",str(work))

if __name__=="__main__":
    replay(*sys.argv[1:])
