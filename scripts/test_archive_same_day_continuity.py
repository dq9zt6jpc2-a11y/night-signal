#!/usr/bin/env python3
"""The actual Dec 2 same-day correction must survive later archive replay."""
import json
import subprocess
import tempfile
import sys
from pathlib import Path
import night_signal_archive_publish as archive

root=Path(__file__).resolve().parents[1]
original="59f60c59dded18559666d566c8a274ca53b5d353"
corrected="ee84fb6b069f5c3b14b6749558975970f15e3f0c"
issue="2026-12-02"
with tempfile.TemporaryDirectory() as tmp:
    root_tmp=Path(tmp)
    repo=root_tmp/"snapshot"
    subprocess.run(["git","worktree","add","--detach",str(repo),corrected],cwd=root,check=True,stdout=subprocess.DEVNULL)
    try:
        staged=root_tmp/"staged"; staged.mkdir()
        for name in ("issue.json","editor_review.json"):
            (staged/name).write_bytes(subprocess.check_output(["git","show",f"{original}:state/{issue}/{name}"],cwd=root))
        try:
            archive.preserve_same_day_corrections(repo,issue,staged)
        except ValueError as e:
            assert "regress" in str(e)
        else:
            raise AssertionError("original pending decisions were resurrected")
        for name in ("issue.json","editor_review.json"):
            (staged/name).write_bytes((repo/"state"/issue/name).read_bytes())
        archive.preserve_same_day_corrections(repo,issue,staged)
        # A stale or changed review may not republish an excluded event even
        # with an otherwise monotonic pending list.
        p=staged/"editor_review.json"; review=json.loads(p.read_text())
        for row in review["responses"]:
            if row["request_id"]=="spacex-05-0e8d48b525a4a26e":
                for e in row["response"]["events"]:
                    if e["event_id"]=="g005":
                        e["decision"]="no_material_update"
        p.write_text(json.dumps(review))
        try:
            archive.preserve_same_day_corrections(repo,issue,staged)
        except ValueError as e:
            assert "undo" in str(e)
        else:
            raise AssertionError("frozen exclusion changed")
        if len(sys.argv) == 2:
            staged = Path(sys.argv[1])
            patch=json.loads((root/"archive-recovery/fixtures/2026-12-02-cumulative-archive-patch.json").read_text())
            archive.preserve_same_day_corrections(repo,issue,staged,patch)
            try:
                archive.preserve_same_day_corrections(repo,issue,staged)
            except ValueError as e:
                assert "regress" in str(e)
            else:
                raise AssertionError("unapproved published modifications passed")
            wrong=json.loads(json.dumps(patch))
            next(r for r in wrong["changes"] if r["previous_decision"]=="publish")["previous_title"]="wrong title"
            try:
                archive.preserve_same_day_corrections(repo,issue,staged,wrong)
            except ValueError as e:
                assert "manual correction" in str(e)
            else:
                raise AssertionError("wrong published title passed")
    finally:
        subprocess.run(["git","worktree","remove","--force",str(repo)],cwd=root,check=True)
print("actual same-day correction preserved; original stale issue rejected")
