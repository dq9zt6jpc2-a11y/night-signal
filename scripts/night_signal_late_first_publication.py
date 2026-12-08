#!/usr/bin/env python3
"""Stage a first, late edition without changing the reader's current issue.

This command is deliberately not a publisher. It cannot confer trusted
producer provenance, push to GitHub, dispatch Pages, or attest reader delivery.
The separate production caller must verify those authorities and use a
base/tree compare-and-swap under the existing publisher's writer lock.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from zoneinfo import ZoneInfo

from night_signal_edition_chain import ARTIFACT_NAMES, report

SCHEMA = "night-signal-late-first-stage-v1"
DATE = re.compile(r"20\d{2}-\d{2}-\d{2}\Z")
SHA = re.compile(r"[a-f0-9]{64}\Z")
MARKER = ".night-signal-issue-date"


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def issue_day(value: str) -> date:
    if not DATE.fullmatch(value):
        raise ValueError("require an exact ISO issue date")
    return date.fromisoformat(value)


def require_ready(report_data: dict, issue: str, review_sha: str, issue_sha: str) -> None:
    bound = report_data.get("artifact_binding") or {}
    hashes = bound.get("sha256") or {}
    if (report_data.get("issue_date") != issue or report_data.get("artifact_state") != "bound"
            or not SHA.fullmatch(review_sha) or not SHA.fullmatch(issue_sha)
            or hashes.get("editor_review.json") != review_sha or hashes.get("issue.json") != issue_sha):
        raise ValueError("exact sealed edition and review binding required")
    pending = report_data.get("pending_editorial_events")
    if type(pending) is not int or pending != 0:
        raise ValueError(f"first late publication requires zero pending ({pending!r})")
    if report_data.get("coverage", {}).get("state") != "no_internal_gaps_reported":
        raise ValueError("first late publication has unresolved coverage or unknown coverage")


def check_base(root: Path, issue: str, reader_root: bytes, reader_target_missing: bool,
               now: datetime) -> tuple[str, bytes, bytes]:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("local time must include timezone")
    local = now.astimezone(ZoneInfo("Asia/Tokyo"))
    day = issue_day(issue)
    if day >= local.date() or ((local.date() - day).days == 1 and local.hour < 6):
        raise ValueError("outside late-first publication stage")
    latest = root.joinpath(MARKER).read_text(encoding="utf-8").strip()
    issue_day(latest)
    if latest == issue or (root / "site" / issue).exists():
        raise ValueError("existing or current edition must use its own recovery route")
    if reader_target_missing is not True:
        raise ValueError("need a verified missing dated reader URL, not unknown status")
    root_html = (root / "site/index.html").read_bytes()
    latest_html = (root / "site" / latest / "index.html").read_bytes()
    title = f"<title>NIGHT SIGNAL | {latest}".encode()
    if not (root_html == reader_root and title in root_html and title in latest_html):
        raise ValueError("live latest differs from the exact local baseline")
    return latest, root_html, latest_html


def add_archive_link(archive: bytes, issue: str) -> bytes:
    issue_day(issue)
    text = archive.decode("utf-8")
    anchor = "  <ul>\n"
    target = f'href="{issue}/index.html"'
    if text.count(anchor) != 1 or target in text:
        raise ValueError("archive anchor missing/ambiguous, or issue already indexed")
    link = f'    <li><a {target}>{issue}</a> <span>遅延公開</span></li>\n'
    return text.replace(anchor, anchor + link, 1).encode()


def add_late_notice(index: bytes) -> bytes:
    text = index.decode("utf-8")
    m = re.search(r"<body\b[^>]*>", text, re.I)
    if not m or len(re.findall(r"<body\b", text, re.I)) != 1:
        raise ValueError("dated issue does not have one body")
    note = ('\n<p class="late-first-notice">遅延公開。これは過去号です。'
            '当日の定刻公開実績には含めません。 <a href="../index.html">最新号へ</a></p>\n')
    return (text[:m.end()] + note + text[m.end():]).encode()


def run_gate(work: Path, script: str, *args: str) -> None:
    done = subprocess.run([sys.executable, f"scripts/{script}", *args], cwd=work,
                          check=False, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if done.returncode:
        raise ValueError(f"{script} rejected dated edition: {done.stdout[-750:]}")


def stage(repo: Path, edition: Path, issue: str, output: Path, review_sha: str, issue_sha: str,
          reader_root: bytes, reader_target_missing: bool, now: datetime) -> dict:
    issue_day(issue)
    repo, edition, output = repo.resolve(), edition.resolve(), output.resolve()
    if output.exists() or any(parent == output or parent in output.parents
                              for parent in (repo, edition)):
        raise ValueError("use a new output directory outside the source and checkout")
    # Reject partial or mixed editions before any rendering or production prerequisites.
    inspected = report(edition, issue)
    require_ready(inspected, issue, review_sha, issue_sha)
    latest, root_html, latest_html = check_base(repo, issue, reader_root, reader_target_missing, now)
    archive = (repo / "site/archive.html").read_bytes()
    archive_next = add_archive_link(archive, issue)
    with tempfile.TemporaryDirectory(prefix="ns-late-first-") as tmp:
        work = Path(tmp) / "verify"
        work.mkdir()
        for name in ("scripts", "config"):
            shutil.copytree(repo / name, work / name)
        (work / "details").mkdir()
        for name in ("policy.html", "_style.css"):
            p = repo / "details" / name
            if p.is_file():
                shutil.copy2(p, work / "details" / name)
        state = work / "state" / issue
        state.mkdir(parents=True)
        for name in (*ARTIFACT_NAMES, "plus_review_receipt.json"):
            shutil.copy2(edition / name, state / name)
        copied = report(state, issue)
        require_ready(copied, issue, review_sha, issue_sha)
        if copied != inspected:
            raise ValueError("edition changed during staging")
        run_gate(work, "night_signal_state.py", "--date", issue, "--generate-issue",
                 str(state / "issue.json"))
        run_gate(work, "sync_site.py", issue)
        dated = work / "site" / issue
        index = dated / "index.html"
        index.write_bytes(add_late_notice(index.read_bytes()))
        run_gate(work, "current_issue_audit.py", issue)
        run_gate(work, "coverage_audit.py", issue)
        run_gate(work, "quality_gate.py", issue)
        run_gate(work, "night_signal_eval.py", issue, "--output", str(state / "eval.json"))
        if json.loads((state / "eval.json").read_text()).get("passed") is not True:
            raise ValueError("evaluation did not report success")
        if (check_base(repo, issue, reader_root, reader_target_missing, now)
                != (latest, root_html, latest_html)
                or (repo / "site/archive.html").read_bytes() != archive):
            raise ValueError("baseline changed during staging")
        files = {p.relative_to(dated).as_posix(): digest(p.read_bytes())
                 for p in sorted(dated.rglob("*")) if p.is_file()}
        receipt = {
            "schema": SCHEMA, "issue_date": issue, "latest_date": latest,
            "artifact_binding": copied["artifact_binding"], "files": files,
            "reader_root_sha256": digest(root_html), "local_latest_sha256": digest(latest_html),
            "original_archive_sha256": digest(archive), "archive_sha256": digest(archive_next),
            "publication_authorized": False, "reader_verified": False, "on_time": False,
        }
        output.mkdir()
        try:
            dest = output / "site"
            dest.mkdir()
            shutil.copytree(dated, dest / issue)
            (dest / "archive.html").write_bytes(archive_next)
            (output / "stage-receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        except BaseException:
            shutil.rmtree(output)
            raise
    return receipt


def verify_reader(stage_receipt: dict, fetch) -> dict:
    """Re-read exact staged bytes, preserving latest; never count as on time."""
    if stage_receipt.get("schema") != SCHEMA:
        raise ValueError("not a late-first stage receipt")
    issue, latest = stage_receipt["issue_date"], stage_receipt["latest_date"]
    issue_day(issue)
    issue_day(latest)
    if latest == issue or stage_receipt.get("on_time") is not False:
        raise ValueError("invalid late first reader identity")
    files = stage_receipt["files"]
    if (not isinstance(files, dict) or "index.html" not in files
            or any(name != "index.html" and not re.fullmatch(r"details/[A-Za-z0-9_.-]+\.(?:html|css)", name)
                   for name in files)):
        raise ValueError("stage manifest contains invalid reader paths")
    expected = {
        "index.html": stage_receipt["reader_root_sha256"],
        f"{latest}/index.html": stage_receipt["local_latest_sha256"],
        "archive.html": stage_receipt["archive_sha256"],
        **{f"{issue}/{name}": h for name, h in files.items()},
    }
    if any(not isinstance(h, str) or not SHA.fullmatch(h) for h in expected.values()):
        raise ValueError("invalid reader digests")
    observed = {}
    for name, wanted in expected.items():
        result = fetch(name)
        if not isinstance(result, bytes) or digest(result) != wanted:
            raise ValueError(f"reader version or availability did not match: {name}")
        observed[name] = wanted
    return {"schema": "night-signal-late-first-reader-v1", "issue_date": issue,
            "latest_date": latest, "reader_verified": True, "on_time": False,
            "sha256": observed}



def main() -> None:
    if len(sys.argv) == 3 and sys.argv[1] == "--verify-staged":
        from publication_audit import PUBLIC_ROOT, read_public
        receipt = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
        checked = verify_reader(receipt, lambda path: read_public(PUBLIC_ROOT + path).encode("utf-8"))
        print(json.dumps(checked, indent=2))
        return
    ap = argparse.ArgumentParser(description=__doc__)
    for k in ("repo", "edition", "output", "reader_root"):
        ap.add_argument("--" + k.replace("_", "-"), required=True, type=Path)
    for k in ("issue", "review-sha", "issue-sha"):
        ap.add_argument("--" + k, required=True)
    ap.add_argument("--reader-dated-http-status", required=True, type=int)
    args = ap.parse_args()
    result = stage(args.repo, args.edition, args.issue, args.output, args.review_sha,
                   args.issue_sha, args.reader_root.read_bytes(),
                   args.reader_dated_http_status == 404, datetime.now(ZoneInfo("Asia/Tokyo")))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
