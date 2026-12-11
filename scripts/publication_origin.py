#!/usr/bin/env python3
"""Bind completion audits to their actual originating issue, never the current clock."""
import json
import re
import sys
from datetime import date
from pathlib import Path

def resolve(event, temp):
    run = event["workflow_run"]
    name = run.get("name")
    dates = []
    path = run.get("path")
    producer_paths = {
        ".github/workflows/unattended-collection.yml": "NIGHT SIGNAL Evidence Collection",
        ".github/workflows/cloud-review-publish.yml": "Publish reviewed NIGHT SIGNAL",
    }
    # Actions can expose run-name in workflow_run.name as well as display_title;
    # the source workflow path, unlike the friendly name, is invariant.
    if path in producer_paths:
        name = producer_paths[path]
    artifact = {"NIGHT SIGNAL Evidence Collection": "originating-issue/collection-issue-date",
                "Publish reviewed NIGHT SIGNAL": "originating-review/reviewed-issue-date"}.get(name)
    if artifact:
        path = temp / artifact
        if path.is_file():
            dates.append(path.read_text().strip())
        elif name == "NIGHT SIGNAL Evidence Collection":
            raise ValueError("collector issue date unavailable")
    title = run.get("display_title", "")
    match = re.match(r"^(?:Publish reviewed NIGHT SIGNAL|Publish NIGHT SIGNAL|Independent editor (?:watchdog probe|supplement|quality repair|trial))\s+(20\d{2}-\d{2}-\d{2})(?:\s|$)", title)
    if match:
        dates.append(match.group(1))
    branch = re.fullmatch(r"night-signal-review-(20\d{2}-\d{2}-\d{2})", run.get("head_branch", ""))
    if branch:
        dates.append(branch.group(1))
    if not dates or len(set(dates)) != 1 or not re.fullmatch(r"20\d{2}-\d{2}-\d{2}", dates[0]):
        raise ValueError("missing or conflicting originating issue; refuse clock-based guess")
    return date.fromisoformat(dates[0]).isoformat()

if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            def run(name, title, branch="main"):
                return {"workflow_run":{"name":name,"display_title":title,"head_branch":branch}}
            review=root/"originating-review"/"reviewed-issue-date"
            review.parent.mkdir()
            review.write_text("2026-11-30\n")
            assert resolve(run("Publish reviewed NIGHT SIGNAL","Publish reviewed NIGHT SIGNAL main"),root)=="2026-11-30"
            assert resolve(run("Publish reviewed NIGHT SIGNAL","Publish reviewed NIGHT SIGNAL 2026-11-30"),root)=="2026-11-30"
            for event in (run("Publish reviewed NIGHT SIGNAL","Publish reviewed NIGHT SIGNAL 2026-12-01"),run("Publish reviewed NIGHT SIGNAL","Publish reviewed NIGHT SIGNAL main","night-signal-review-2026-12-01"),run("NIGHT SIGNAL Evidence Collection","NIGHT SIGNAL Evidence Collection")):
                try: resolve(event,root)
                except ValueError: pass
                else: raise AssertionError("ambiguous origin was accepted")
            incident = run("Publish reviewed NIGHT SIGNAL main", "Publish reviewed NIGHT SIGNAL main")
            incident["workflow_run"]["path"] = ".github/workflows/cloud-review-publish.yml"
            assert resolve(incident, root) == "2026-11-30"
            conflicting = run("Publish reviewed NIGHT SIGNAL main", "Publish reviewed NIGHT SIGNAL 2026-12-01")
            conflicting["workflow_run"]["path"] = ".github/workflows/cloud-review-publish.yml"
            try: resolve(conflicting, root)
            except ValueError: pass
            else: raise AssertionError("artifact disagreed with explicit date in a renamed run")
            review.unlink()
            assert resolve(run("Publish reviewed NIGHT SIGNAL","Publish reviewed NIGHT SIGNAL night-signal-review-2026-11-30","night-signal-review-2026-11-30"),root)=="2026-11-30"
            try: resolve(run("Publish reviewed NIGHT SIGNAL","Publish reviewed NIGHT SIGNAL main"),root)
            except ValueError: pass
            else: raise AssertionError("unbound origin was accepted")
        print("ORIGIN REGRESSION PASSED")
    else:
        print(resolve(json.loads(Path(sys.argv[1]).read_text()),Path(sys.argv[2])))
