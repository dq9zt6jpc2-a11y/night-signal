#!/usr/bin/env python3
"""Bind a historical installation commit to the exact request and reviewed tree.

The checkpoint permits recovery of only the same interrupted workflow run at
its immediate installed commit. It never writes a reader receipt, changes a
Git ref, or certifies publication. A later unrelated main commit blocks resume.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path


def git(repo, *args):
    return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def context(repo, trigger, run_id, issue, *, tree):
    if not re.fullmatch(r"[0-9a-f]{40}", trigger) or not re.fullmatch(r"[0-9]+", run_id):
        raise ValueError("invalid workflow identity")
    if not re.fullmatch(r"20\d{2}-\d{2}-\d{2}", issue):
        raise ValueError("invalid issue date")
    latest = (repo/".night-signal-issue-date").read_text().strip()
    if issue >= latest:
        raise ValueError("historical issue must precede latest")
    request = repo/"archive-corrections"/issue/"request.json"
    dest = repo/"archive-recovery"/"corrected"/issue
    pre = json.loads((dest/"preflight.json").read_text())
    if pre.get("issue_date") != issue or pre.get("archive_render_verified") is not True:
        raise ValueError("missing strict archive preflight")
    if (dest/"reader-verification.json").exists():
        raise ValueError("already has reader verification; no installation resume")
    return dest, {"contract":"night-signal-archive-installed-v1", "issue_date":issue,
                  "trigger_sha":trigger, "install_run_id":run_id,
                  "latest_issue":latest, "request_sha256":sha(request),
                  "issue_sha256":sha(dest/"issue.json"),
                  "site_tree":git(repo,"rev-parse",f"{tree}:site")}


def record(repo, trigger, run_id, issue):
    repo=Path(repo).resolve()
    if git(repo,"rev-parse","HEAD") != trigger:
        raise ValueError("installation must be based on the exact trigger SHA")
    dest, data=context(repo,trigger,run_id,issue,tree=git(repo,"write-tree"))
    # This local marker does not change the site subtree it binds.
    path=dest/"installation.json"
    path.write_text(json.dumps(data,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(data))


def verify(repo, trigger, run_id, issue):
    repo=Path(repo).resolve()
    head=git(repo,"rev-parse","HEAD")
    if git(repo,"rev-list","--parents","-n","1",head).split() != [head,trigger]:
        raise ValueError("main moved beyond this exact interrupted installation")
    dest, expected=context(repo,trigger,run_id,issue,tree=head)
    saved=json.loads((dest/"installation.json").read_text())
    if saved != expected:
        raise ValueError("installation checkpoint mismatch")
    before=git(repo,"diff","--name-only",trigger,head).splitlines()
    allowed_prefix=("site/corrections/",f"site/{issue}/",f"archive-recovery/corrected/{issue}/")
    if not before or any(p!="site/archive.html" and not p.startswith(allowed_prefix) for p in before):
        raise ValueError("installed commit contains unrelated paths")
    latest=expected["latest_issue"]
    if git(repo,"diff","--name-only",trigger,head,"--",".night-signal-issue-date",
           "site/index.html",f"site/{latest}"):
        raise ValueError("current publication changed")
    if git(repo,"status","--porcelain"):
        raise ValueError("installation recovery requires a clean checkout")
    print(json.dumps(expected))
    return expected


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=("record","verify"))
    p.add_argument("repo",type=Path);p.add_argument("trigger");p.add_argument("run_id");p.add_argument("issue")
    a=p.parse_args()
    (record if a.action=="record" else verify)(a.repo,a.trigger,a.run_id,a.issue)
