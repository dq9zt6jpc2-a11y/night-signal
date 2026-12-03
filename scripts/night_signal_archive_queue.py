"""Select one explicitly queued, older correction without mutating Git or Pages."""
import argparse
import hashlib
import json
import re
from pathlib import Path


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def ready(repo, latest):
    if not re.fullmatch(r"20\d{2}-\d{2}-\d{2}", latest):
        raise ValueError("missing latest issue identity")
    for request_path in sorted((repo / "archive-corrections").glob("*/request.json")):
        request = load(request_path)
        if request.get("delivery") != "next_archive_window":
            continue
        issue = request_path.parent.name
        if (request.get("issue_date") != issue or not re.fullmatch(r"20\d{2}-\d{2}-\d{2}", issue)
                or request.get("contract") != "night-signal-archive-correction-v1"):
            raise ValueError(f"invalid queued archive request {request_path}")
        if issue >= latest:
            continue
        corrected = repo / "archive-recovery" / "corrected" / issue
        marker = corrected / "installation.json"
        if marker.is_file() and load(marker).get("request_sha256") == sha(request_path):
            # An installed but reader-unverified artifact belongs to the
            # original workflow's recovery path, not a second installation.
            continue
        previous = request.get("expected_previous_issue_sha256")
        accepted = corrected / "issue.json"
        if accepted.is_file():
            receipt_path = corrected / "reader-verification.json"
            if previous != sha(accepted) or not receipt_path.is_file():
                continue
            receipt = load(receipt_path)
            if (receipt.get("issue_date") != issue or receipt.get("issue_sha256") != previous
                    or receipt.get("reader_publication_verified") is not True):
                continue
        elif previous is not None:
            continue
        yield request_path.relative_to(repo).as_posix()


def resume(repo, run_id):
    matches = []
    if not re.fullmatch(r"[1-9][0-9]*", run_id):
        raise ValueError("invalid install run for archive recovery")
    for marker in (repo / "archive-recovery" / "corrected").glob("*/installation.json"):
        checkpoint = load(marker)
        if checkpoint.get("install_run_id") != run_id:
            continue
        issue = marker.parent.name
        request = repo / "archive-corrections" / issue / "request.json"
        if ((marker.parent / "reader-verification.json").exists() or not request.is_file()
                or load(request).get("delivery") != "next_archive_window"):
            continue
        trigger = checkpoint.get("trigger_sha", "")
        if not re.fullmatch(r"[0-9a-f]{40}", trigger):
            raise ValueError("invalid origin commit in archive checkpoint")
        matches.append((request.relative_to(repo).as_posix(), trigger))
    if len(matches) > 1:
        raise ValueError("ambiguous archived installation run")
    return matches[0] if matches else ("", "")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("--resume-run")
    args = cli.parse_args()
    if args.resume_run:
        print("\t".join(resume(args.root, args.resume_run)))
    else:
        latest = (args.root / ".night-signal-issue-date").read_text().strip()
        print(next(ready(args.root, latest), ""))
